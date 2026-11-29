"""Shadow cold-start retrain: train from DB readings, store without activating.

B5 rollout steps 1-2 (user approval 2026-11-29). ``B5`` makes a checkpoint
carry its training ``normalisation_ranges``; a model trained before it has
none, so B5 changes nothing for it. This module trains a NEW cold-start model
from a tenant's stored readings and stores it where no selection rule can
reach it. Activation (step 3) is not approved and nothing here activates.

How production selects a model (the rule the safety argument rests on):
``ModelRegistry.get_active_model(tenant)`` reads the ``model_deployment`` row
with ``customer_id == tenant`` and ``is_current`` True, then that row's
``model_version.checkpoint_path``. Every scoring path (upload, live, API,
backfill, retrain worker) goes through it. ``model_version.status`` is never
read by selection, and the greenhouse plays no part.

So the shadow model:

* is written ONLY to ``model_artifacts``, under a version-scoped key
  ``<SHADOW_ARTIFACT_PREFIX>/<tenant>/<greenhouse>/<run_id>``, with a plain
  INSERT (``put_new_checkpoint``), never the ``put_checkpoint`` upsert;
* gets NO ``model_version`` and NO ``model_deployment`` row. A registered row
  with a non-active status would still be one step from activation:
  ``ModelRegistry.delete_model`` of the active version auto-activates the
  newest version whatever its status, and the dashboard offers "Activate" on
  every non-active version;
* is refused before any write when its key equals a key any
  ``model_version`` row points at, starts with a production prefix, or
  already exists with other bytes.

``ProtectedState`` snapshots the tenant's registry rows and the digest of
every artifact they point at, so a caller can assert they are unchanged.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import torch
from sqlalchemy import or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import (
    PRODUCTION_ARTIFACT_PREFIXES,
    SHADOW_ARTIFACT_PREFIX,
    SHADOW_METADATA_KEY,
    SHADOW_READINGS_PAGE_ROWS,
    SHADOW_RUN_ID_FORMAT,
)
from src.db.models import ModelDeployment, ModelVersion, SensorReading
from src.models.artifact_store import (
    artifact_key,
    get_artifact_digest,
    is_artifact_path,
    put_new_checkpoint,
)
from src.models.bootstrap import (
    BootstrapPass1Result,
    ColdStartBootstrap,
    Pass2BootstrapDetector,
)
from src.models.checkpoint_ranges import ranges_from_checkpoint
from src.models.shadow_report import seed_everything
from src.vendors.csv_adapter import SENSOR_DEFAULTS, TIMESTAMP_COL

logger = logging.getLogger(__name__)

#: Canonical channel order of ``sensor_readings`` and of the model input.
CANONICAL_CHANNELS: Tuple[str, ...] = ("temperature", "humidity", "co2", "light")

#: ``sensor_readings.source`` of a CSV upload row (ADR-010).
CSV_UPLOAD_SOURCE: Optional[str] = None
#: ``sensor_readings.source`` of a live row.
LIVE_SOURCE: str = "live"

_KEY_PART = re.compile(r"^[A-Za-z0-9_.\-]+$")


class ShadowWriteRefused(RuntimeError):
    """A shadow write could touch a production model; nothing was written."""


# ---------------------------------------------------------------------------
# Protected state: what must be identical before and after a shadow run
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ProtectedState:
    """The tenant's registry rows and the digest of every artifact they use.

    Attributes:
        tenant_id: The tenant.
        active_model_id: ``model_version.id`` of the current deployment, or
            ``None``.
        active_checkpoint_path: Its ``checkpoint_path``, or ``None``.
        versions: ``(id, status, model_type, checkpoint_path)`` per
            ``model_version`` row, sorted.
        deployments: ``(id, model_id, is_current)`` per ``model_deployment``
            row, sorted.
        artifacts: ``key -> [sha256, size_bytes]`` for every ``db://`` key the
            versions point at (``None`` when the row is missing).
    """

    tenant_id: str
    active_model_id: Optional[str]
    active_checkpoint_path: Optional[str]
    versions: Tuple[Tuple[str, str, str, str], ...]
    deployments: Tuple[Tuple[str, str, bool], ...]
    artifacts: Dict[str, Optional[Tuple[str, int]]] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        """JSON-ready form."""
        data = asdict(self)
        data["digest"] = self.digest()
        return data

    def digest(self) -> str:
        """SHA-256 over a canonical JSON form of every field."""
        payload = asdict(self)
        blob = json.dumps(payload, sort_keys=True, default=list).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()


async def snapshot_protected_state(db: AsyncSession, tenant_id: str) -> ProtectedState:
    """Read the tenant's registry rows and artifact digests (read only).

    Args:
        db: An open session.
        tenant_id: The tenant.

    Returns:
        The snapshot.
    """
    version_rows = (
        await db.execute(
            select(
                ModelVersion.id,
                ModelVersion.status,
                ModelVersion.model_type,
                ModelVersion.checkpoint_path,
            ).where(ModelVersion.customer_id == tenant_id)
        )
    ).all()
    deployment_rows = (
        await db.execute(
            select(
                ModelDeployment.id, ModelDeployment.model_id, ModelDeployment.is_current
            ).where(ModelDeployment.customer_id == tenant_id)
        )
    ).all()
    versions = tuple(sorted((str(a), str(b), str(c), str(d)) for a, b, c, d in version_rows))
    deployments = tuple(sorted((str(a), str(b), bool(c)) for a, b, c in deployment_rows))

    current = [model_id for _dep, model_id, is_current in deployments if is_current]
    active_model_id = current[0] if current else None
    active_path = next((v[3] for v in versions if v[0] == active_model_id), None)

    artifacts: Dict[str, Optional[Tuple[str, int]]] = {}
    for _vid, _status, _type, path in versions:
        if is_artifact_path(path):
            key = artifact_key(path)
            if key not in artifacts:
                artifacts[key] = await get_artifact_digest(db, key)
    return ProtectedState(
        tenant_id=tenant_id,
        active_model_id=active_model_id,
        active_checkpoint_path=active_path,
        versions=versions,
        deployments=deployments,
        artifacts=artifacts,
    )


async def referenced_artifact_keys(db: AsyncSession) -> frozenset[str]:
    """Every artifact key any ``model_version`` row points at, all tenants."""
    rows = (await db.execute(select(ModelVersion.checkpoint_path))).scalars().all()
    return frozenset(artifact_key(p) for p in rows if is_artifact_path(p))


# ---------------------------------------------------------------------------
# Key naming and the write guard
# ---------------------------------------------------------------------------


def default_run_id(now: Optional[datetime] = None) -> str:
    """UTC timestamp run id, e.g. ``20261129T101500Z``."""
    moment = now or datetime.now(timezone.utc)
    return moment.astimezone(timezone.utc).strftime(SHADOW_RUN_ID_FORMAT)


def shadow_artifact_key(tenant_id: str, greenhouse_id: str, run_id: str) -> str:
    """Return ``<SHADOW_ARTIFACT_PREFIX>/<tenant>/<greenhouse>/<run_id>``.

    Raises:
        ValueError: A part is empty or holds a character other than letters,
            digits, ``_``, ``.`` and ``-`` (a ``/`` would let a part escape
            its slot).
    """
    for name, part in (("tenant", tenant_id), ("greenhouse", greenhouse_id), ("run_id", run_id)):
        if not part or not _KEY_PART.match(part):
            raise ValueError(f"{name} {part!r} is not a safe artifact key part")
    return f"{SHADOW_ARTIFACT_PREFIX}/{tenant_id}/{greenhouse_id}/{run_id}"


async def assert_shadow_write_safe(
    db: AsyncSession, key: str, local_sha256: Optional[str] = None
) -> str:
    """Refuse any shadow write that could overwrite or demote a production model.

    Args:
        db: An open session.
        key: The shadow artifact key about to be written.
        local_sha256: SHA-256 of the file to write, when known.

    Returns:
        ``"new"`` when the key is free, ``"identical"`` when it already holds
        exactly these bytes (an idempotent re-run: nothing to write).

    Raises:
        ShadowWriteRefused: The key is outside the shadow prefix, starts with
            a production prefix, is the key of any ``model_version`` row, or
            already holds other bytes.
    """
    if not key.startswith(f"{SHADOW_ARTIFACT_PREFIX}/"):
        raise ShadowWriteRefused(f"key {key!r} is not under {SHADOW_ARTIFACT_PREFIX!r}/")
    for prefix in PRODUCTION_ARTIFACT_PREFIXES:
        if key.startswith(prefix):
            raise ShadowWriteRefused(f"key {key!r} starts with production prefix {prefix!r}")
    if key in await referenced_artifact_keys(db):
        raise ShadowWriteRefused(
            f"key {key!r} is the checkpoint of a model_version row; writing it "
            "would change a registered (possibly active) model"
        )
    existing = await get_artifact_digest(db, key)
    if existing is None:
        return "new"
    if local_sha256 is not None and existing[0] == local_sha256:
        return "identical"
    detail = "already exists" if local_sha256 is None else "already exists with other bytes"
    raise ShadowWriteRefused(f"key {key!r} {detail}; refusing to overwrite")


async def store_shadow_artifact(db: AsyncSession, key: str, local_path: str) -> str:
    """Guard, then insert the checkpoint under *key*. Returns the ``db://`` path.

    No ``model_version`` or ``model_deployment`` row is written.

    Raises:
        ShadowWriteRefused: See ``assert_shadow_write_safe``.
    """
    sha = file_sha256(local_path)
    verdict = await assert_shadow_write_safe(db, key, sha)
    if verdict == "identical":
        logger.info("Shadow artifact %s already holds these bytes; nothing written", key)
        return f"db://model_artifacts/{key}"
    return await put_new_checkpoint(db, key, local_path)


def file_sha256(path: str) -> str:
    """SHA-256 of a file's bytes."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Readings
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TenantReadings:
    """A tenant greenhouse's canonical readings from ``sensor_readings``.

    Attributes:
        frame: Columns ``timestamp`` (UTC) + ``CANONICAL_CHANNELS``, sorted.
        source_counts: Row count per ``source`` value in the greenhouse,
            including the rows the filter left out.
        sources_used: The ``source`` values that were kept.
    """

    frame: pd.DataFrame
    source_counts: Dict[str, int]
    sources_used: Tuple[str, ...]


async def list_greenhouses(db: AsyncSession, tenant_id: str) -> Dict[str, int]:
    """Row count per greenhouse for a tenant."""
    from sqlalchemy import func

    rows = (
        await db.execute(
            select(SensorReading.greenhouse_id, func.count())
            .where(SensorReading.tenant_id == tenant_id)
            .group_by(SensorReading.greenhouse_id)
        )
    ).all()
    return {str(gh): int(n) for gh, n in rows}


async def _source_counts(db: AsyncSession, tenant_id: str, greenhouse_id: str) -> Dict[str, int]:
    from sqlalchemy import func

    rows = (
        await db.execute(
            select(SensorReading.source, func.count())
            .where(
                SensorReading.tenant_id == tenant_id,
                SensorReading.greenhouse_id == greenhouse_id,
            )
            .group_by(SensorReading.source)
        )
    ).all()
    return {("NULL (csv upload)" if s is None else str(s)): int(n) for s, n in rows}


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def load_tenant_readings(
    db: AsyncSession,
    tenant_id: str,
    greenhouse_id: str,
    *,
    include_live: bool = False,
    page_rows: int = SHADOW_READINGS_PAGE_ROWS,
) -> TenantReadings:
    """Read a greenhouse's readings with keyset pagination (read only).

    Synthetic rows (``source`` ``synthetic:*``) are always left out: they are
    injected faults. Live rows are left out unless *include_live*: their
    cadence differs from an upload's.

    Args:
        db: An open session.
        tenant_id: The tenant.
        greenhouse_id: The greenhouse.
        include_live: Keep ``source == 'live'`` rows too.
        page_rows: Rows per statement.

    Returns:
        The readings.
    """
    counts = await _source_counts(db, tenant_id, greenhouse_id)
    source_filter = [SensorReading.source.is_(None)]
    used = ["NULL (csv upload)"]
    if include_live:
        source_filter.append(SensorReading.source == LIVE_SOURCE)
        used.append(LIVE_SOURCE)

    records: List[Tuple[Any, ...]] = []
    last_key: Optional[Tuple[Any, int]] = None
    while True:
        stmt = (
            select(
                SensorReading.timestamp,
                SensorReading.id,
                SensorReading.temperature,
                SensorReading.humidity,
                SensorReading.co2,
                SensorReading.light,
            )
            .where(
                SensorReading.tenant_id == tenant_id,
                SensorReading.greenhouse_id == greenhouse_id,
                or_(*source_filter),
            )
            .order_by(SensorReading.timestamp.asc(), SensorReading.id.asc())
            .limit(page_rows)
        )
        if last_key is not None:
            stmt = stmt.where(tuple_(SensorReading.timestamp, SensorReading.id) > last_key)
        rows = (await db.execute(stmt)).all()
        if not rows:
            break
        last_key = (rows[-1][0], rows[-1][1])
        records.extend((_as_utc(r[0]), r[2], r[3], r[4], r[5]) for r in rows)

    frame = pd.DataFrame(records, columns=[TIMESTAMP_COL, *CANONICAL_CHANNELS])
    if not frame.empty:
        frame[TIMESTAMP_COL] = pd.to_datetime(frame[TIMESTAMP_COL], utc=True)
        frame = frame.drop_duplicates(TIMESTAMP_COL, keep="last").reset_index(drop=True)
    return TenantReadings(frame=frame, source_counts=counts, sources_used=tuple(used))


def imputed_channels(frame: pd.DataFrame) -> List[str]:
    """Optional channels whose every value is the CSV adapter's fill default.

    Such a channel was absent from the uploaded file and imputed by
    ``CSVAdapter.normalize``. Writing it back as a column would make the
    upload path treat it as a present sensor; leaving it out reproduces the
    original upload.
    """
    result = []
    for channel, default in SENSOR_DEFAULTS.items():
        values = frame[channel].to_numpy(dtype=float)
        if len(values) and np.all(values == default):
            result.append(channel)
    return result


def write_readings_csv(frame: pd.DataFrame, path: str) -> List[str]:
    """Write canonical readings as a CSV the CSV adapter reads back unchanged.

    Imputed optional channels are left out (see ``imputed_channels``), so the
    adapter imputes them again exactly as on the original upload. The light
    header carries no unit marker, so the adapter keeps W/m² (the stored
    unit) without conversion.

    Returns:
        The channels left out.
    """
    omitted = imputed_channels(frame)
    columns = [TIMESTAMP_COL] + [c for c in CANONICAL_CHANNELS if c not in omitted]
    out = frame.loc[:, columns].copy()
    out[TIMESTAMP_COL] = out[TIMESTAMP_COL].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    out.to_csv(path, index=False)
    return omitted


# ---------------------------------------------------------------------------
# Training and the checkpoint
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ShadowTrainResult:
    """One shadow training run.

    Attributes:
        detector: The trained Pass-2 detector.
        pass1: The Pass-1 result.
        calibration_threshold: P-th percentile of training loss.
        ranges: The adaptive training ranges, one ``(min, max)`` per channel.
    """

    detector: Pass2BootstrapDetector
    pass1: BootstrapPass1Result
    calibration_threshold: float
    ranges: List[Tuple[float, float]]


def train_shadow_model(csv_path: str, work_dir: str, seed: int) -> ShadowTrainResult:
    """Production cold-start training (Pass 1 + Pass 2) on *csv_path*.

    The same two classes ``train_cold_start_from_csv`` runs; only the
    registration and the artifact write are left out.

    Args:
        csv_path: Readings CSV (``write_readings_csv``).
        work_dir: Where Pass 1 writes its clean/anomaly CSVs.
        seed: Seeds numpy and torch (Pass 2 noise; BACKLOG-24).

    Returns:
        The result.

    Raises:
        ValueError: Pass 1 or Pass 2 could not produce a model
            (``InsufficientDataError`` is ``ValueError``).
    """
    seed_everything(seed)
    clean_path = os.path.join(work_dir, "pass1_clean.csv")
    anomaly_path = os.path.join(work_dir, "pass1_anomaly.csv")
    pass1 = ColdStartBootstrap(clean_path=clean_path, anomaly_path=anomaly_path).run(csv_path)
    detector = Pass2BootstrapDetector()
    detector.train(clean_path)
    if detector.trained_model is None:
        raise ValueError("Cold-start training produced no model")
    return ShadowTrainResult(
        detector=detector,
        pass1=pass1,
        calibration_threshold=detector.calibration_threshold,
        ranges=detector.sensor_ranges,
    )


def save_shadow_checkpoint(
    detector: Pass2BootstrapDetector, path: str, metadata: Dict[str, Any]
) -> List[Tuple[float, float]]:
    """Save the checkpoint with its ranges and *metadata*; verify on reload.

    Args:
        detector: A trained detector.
        path: Destination file.
        metadata: JSON-ready provenance, stored under ``SHADOW_METADATA_KEY``.

    Returns:
        The ranges read back from the saved file.

    Raises:
        ValueError: The saved file carries no ranges (would be a legacy
            checkpoint, which defeats the purpose).
    """
    detector.save_checkpoint(path)
    checkpoint = torch.load(path, map_location="cpu", weights_only=False)
    checkpoint[SHADOW_METADATA_KEY] = json.loads(json.dumps(metadata, default=str))
    torch.save(checkpoint, path)
    reloaded = torch.load(path, map_location="cpu", weights_only=False)
    ranges = ranges_from_checkpoint(reloaded, source=path)
    if ranges is None:
        raise ValueError(f"shadow checkpoint {path} carries no normalisation ranges")
    return ranges


def pass1_summary(pass1: BootstrapPass1Result) -> Dict[str, Any]:
    """Compact, JSON-ready Pass-1 figures for the manifest."""
    return {
        "clean_rows": int(len(pass1.clean_df)),
        "anomaly_rows": int(len(pass1.anomaly_df)),
        "if_flag_fraction": float(pass1.if_flag_fraction),
        "discard_status": pass1.discard_stats.status,
        "data_discard_fraction": float(pass1.discard_stats.data_discard_fraction),
        "warnings": [w.code for w in pass1.warnings],
    }


def ranges_as_lists(ranges: Sequence[Tuple[float, float]]) -> List[List[float]]:
    """``[(lo, hi), ...]`` as JSON lists."""
    return [[float(lo), float(hi)] for lo, hi in ranges]


__all__ = [
    "CANONICAL_CHANNELS",
    "ProtectedState",
    "ShadowTrainResult",
    "ShadowWriteRefused",
    "TenantReadings",
    "assert_shadow_write_safe",
    "default_run_id",
    "file_sha256",
    "imputed_channels",
    "list_greenhouses",
    "load_tenant_readings",
    "pass1_summary",
    "ranges_as_lists",
    "referenced_artifact_keys",
    "save_shadow_checkpoint",
    "shadow_artifact_key",
    "snapshot_protected_state",
    "store_shadow_artifact",
    "train_shadow_model",
    "write_readings_csv",
]
