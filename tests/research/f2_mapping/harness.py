"""F2 accuracy eval harness (ADR-041 §7): hold out known-role channels, score answers.

At tenant_1 no channel is unclassified (ADR-041 §1.3), so accuracy is measured by
leave-one-out against ``declare_interim`` (``src/vendors/channel_roles.py:150-185``):

1. ``build_inventory`` runs each CSV through the production path,
   ``run_cold_run_upload`` with ``persist_db`` into a scratch in-memory SQLite. The
   upload calls ``refresh_site_inventory``; the ``site_channels`` rows it writes are
   returned. All CSVs go to one scratch site (one tenant, one greenhouse), as
   successive uploads of one site would.
2. ``truth(key)`` is ``declare_interim([key])[0]``.
3. ``holdout_packs`` builds one ``MappingEvidencePack`` per known-role channel with
   status ``measured`` or ``suspect``: that channel is the only target, its descriptor
   nulled and its status shown as ``unclassified``; the context is the other such
   channels in the F2-6 order and cap. Variant ``named`` keeps the key and the
   inventory's ``vendor_field``; ``opaque`` replaces the key with ``col_<n>`` and
   nulls ``vendor_field`` (context keys stay).
4. ``score`` passes every answer through ``validate_f2`` first, then counts.

Caveat for readers of the numbers (code review N4): context keys stay real in the
``opaque`` variant, so a model can infer the target by elimination (which familiar key
is missing from the context). Opaque agreement is an upper bound on "statistics and
context only", not a measure of it.

The stats copying of ``build_mapping_pack`` (``src/api/services/llm/f2_evidence.py``)
lives in private helpers (``_stats``, ``_vendor_field``, ``_declared_by``) and the
context order in private constants. They are not imported; only the field copying
and the ordering are replicated here, and nothing else. A parity test in
``test_f2_harness.py`` pins the copy to the public ``build_mapping_pack``.

No numbers are expected here: the harness reports what it measures.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from unittest.mock import MagicMock

import numpy as np
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.services.cold_run_upload import run_cold_run_upload
from src.api.services.llm.f2 import UNGROUNDED_PREFIX, F2ValidationResult, validate_f2
from src.api.services.llm.types import (
    VENDOR_FIELD_MAX,
    ChannelStats,
    MappingChannel,
    MappingEvidencePack,
)
from src.api.services.site_inventory import list_site_channels
from src.config import LATENT_DIM
from src.db.models import Base, SiteChannel
from src.vendors.channel_roles import ChannelDescriptor, declare_interim
from src.vendors.csv_adapter import CSVAdapter

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CSV = REPO_ROOT / "tests" / "fixtures" / "native_july_clearsky.csv"

# Scratch ids of the eval site's inventory DB. They are never sent to a provider: the
# live run passes the real tenant and greenhouse ids to check_egress instead (run_eval).
SCRATCH_TENANT = "f2_eval_scratch_tenant"
SCRATCH_GREENHOUSE = "f2_eval_scratch_greenhouse"

Variant = Literal["named", "opaque"]
VARIANTS: tuple[Variant, ...] = ("named", "opaque")

# Replicated from f2_evidence (private there): context statuses and role order.
CONTEXT_STATUSES = frozenset({"measured", "suspect"})
_CONTEXT_ROLE_ORDER = {"exogenous_weather": 0, "indoor_sensor": 1}
_NO_ROLE = "unclassified"
_CONFIDENT = frozenset({"high", "medium"})
_STATS_FIELDS: tuple[str, ...] = tuple(ChannelStats.model_fields)
_RAW_PROPOSAL_FIELDS = ("status", "role", "quantity", "unit", "location", "confidence")
_RAW_VALUE_MAX = 64


# --------------------------------------------------------------------------- #
# Inventory (production path)
# --------------------------------------------------------------------------- #


def _mock_detector() -> MagicMock:
    """Constant sub-threshold LSTM score: the inventory does not depend on the model."""
    detector = MagicMock()
    detector.predict_batch_enriched.side_effect = lambda seqs: (
        np.full(len(seqs), 0.05, dtype=np.float32),
        np.zeros((len(seqs), LATENT_DIM), dtype=np.float32),
        np.zeros(len(seqs), dtype=np.float32),
    )
    return detector


async def abuild_inventory(csv_paths: Sequence[str | Path]) -> list[SiteChannel]:
    """``site_channels`` rows of the scratch site after uploading every CSV in order."""
    if not csv_paths:
        raise ValueError("build_inventory needs at least one CSV")
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        for path in csv_paths:
            adapter = CSVAdapter({"filepath": str(path)})
            adapter.connect()
            try:
                async with factory() as db:
                    response, _ = await run_cold_run_upload(
                        tmp_path=str(path),
                        adapter=adapter,
                        detector=_mock_detector(),
                        tenant_id=SCRATCH_TENANT,
                        greenhouse_id=SCRATCH_GREENHOUSE,
                        persist_db=db,
                    )
                    await db.commit()
            finally:
                adapter.disconnect()
            if not response.data_persisted:
                raise RuntimeError(f"upload of {Path(path).name} persisted no data")
        async with factory() as db:
            rows = await list_site_channels(db, tenant_id=SCRATCH_TENANT, greenhouse_id=SCRATCH_GREENHOUSE)
            for r in rows:
                db.expunge(r)
    finally:
        await engine.dispose()
    if not rows:
        raise RuntimeError("refresh_site_inventory wrote no site_channels rows")
    return rows


def build_inventory(csv_paths: Sequence[str | Path]) -> list[SiteChannel]:
    """Synchronous ``abuild_inventory`` (for the CLI and sync tests)."""
    return asyncio.run(abuild_inventory(csv_paths))


# --------------------------------------------------------------------------- #
# Truth and hold-out packs
# --------------------------------------------------------------------------- #


def truth(key: str) -> ChannelDescriptor:
    """Ground truth of one key: the interim channel_roles map (ADR-034/035/038)."""
    return declare_interim([key])[0]


def known_role_rows(rows: Iterable[SiteChannel]) -> list[SiteChannel]:
    """Rows with a known role and status measured or suspect, by key."""
    return sorted(
        (r for r in rows if r.role != _NO_ROLE and r.status in CONTEXT_STATUSES), key=lambda r: r.channel_key
    )


def _num(x: Any) -> float | int | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def _stats(metrics: Any) -> ChannelStats:
    m = metrics if isinstance(metrics, dict) else {}
    return ChannelStats(**{name: _num(m.get(name)) for name in _STATS_FIELDS})


def _vendor_field(value: str | None) -> str | None:
    return None if value is None else value[:VENDOR_FIELD_MAX]


def _declared_by(value: str | None) -> str:
    return "operator" if value == "operator" else "adapter"


def opaque_keys(keys: Iterable[str]) -> dict[str, str]:
    """``col_<n>`` per key; n follows a hash order, so it says nothing about the key's spelling or role."""
    ordered = sorted(set(keys), key=lambda k: hashlib.sha256(k.encode("utf-8")).hexdigest())
    return {k: f"col_{i}" for i, k in enumerate(ordered, start=1)}


@dataclass(frozen=True)
class HoldoutPack:
    key: str  # the real key of the held-out channel (never sent in the opaque variant)
    variant: Variant
    pack: MappingEvidencePack


def holdout_packs(rows: Sequence[SiteChannel], variant: Variant, max_items: int) -> list[HoldoutPack]:
    """One pack per known-role measured/suspect channel, that channel the only target."""
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant {variant!r}")
    if max_items < 1:
        raise ValueError("max_items must be at least 1")
    held = known_role_rows(rows)
    pool = [r for r in rows if r.role != _NO_ROLE and r.status in CONTEXT_STATUSES]
    opaque = opaque_keys(r.channel_key for r in held)
    out: list[HoldoutPack] = []
    for target in held:
        context_rows = sorted(
            (r for r in pool if r.channel_key != target.channel_key),
            key=lambda r: (_CONTEXT_ROLE_ORDER.get(r.role, 2), r.channel_key),
        )[:max_items]
        named = variant == "named"
        target_item = MappingChannel(
            ref="ev1",
            channel_key=target.channel_key if named else opaque[target.channel_key],
            vendor_field=_vendor_field(target.vendor_field) if named else None,
            role=None, quantity=None, unit=None, location=None,
            status=_NO_ROLE,
            declared_by=_declared_by(target.declared_by),
            stats=_stats(target.metrics),
        )
        context = [
            MappingChannel(
                ref=f"ev{i}", channel_key=r.channel_key, vendor_field=_vendor_field(r.vendor_field),
                role=r.role, quantity=r.quantity, unit=r.unit, location=r.location,
                status=r.status, declared_by=_declared_by(r.declared_by), stats=_stats(r.metrics),
            )
            for i, r in enumerate(context_rows, start=2)
        ]
        pack = MappingEvidencePack(site=None, targets=[target_item], context=context)
        out.append(HoldoutPack(key=target.channel_key, variant=variant, pack=pack))
    return out


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class EvalResult:
    """One answer to one hold-out pack. ``answer`` is the raw text or parsed answer.

    ``error`` names a call failure with no answer at all (e.g. ``LlmDisabled``); it is
    counted under ``call_error:<name>`` and never validated. ``model`` is the model the
    provider reports for this call, when it answered.
    """

    holdout: HoldoutPack
    answer: str | dict[str, Any] | BaseModel | None
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None
    model: str | None = None


@dataclass
class VariantScore:
    targets: int = 0
    proposed: int = 0
    unknown: int = 0
    role_agree: int = 0
    quantity_scored: int = 0  # proposed with a non-null truth quantity
    quantity_agree: int = 0
    unit_scored: int = 0  # proposed with a non-null truth unit
    unit_agree: int = 0
    confident_wrong: int = 0
    rejections_by_rule: dict[str, int] = field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class TargetRow:
    key: str
    variant: Variant
    truth: dict[str, str | None]
    answer: dict[str, Any] | None  # validated outcome; "raw_proposal" on a rejection
    rule: str | None


def _descriptor(d: Any) -> dict[str, str | None]:
    return {"role": d.role, "quantity": d.quantity, "unit": d.unit, "location": d.location}


def _raw_proposal(answer: str | dict[str, Any] | BaseModel | None) -> dict[str, str | None] | None:
    """What the model proposed for ``ev1``, before validation (bounded strings only), or None."""
    data: Any = answer
    if isinstance(answer, BaseModel):
        data = answer.model_dump()
    elif isinstance(answer, str):
        try:
            data = json.loads(answer)
        except ValueError:
            return None
    proposals = data.get("proposals") if isinstance(data, dict) else None
    if not isinstance(proposals, list):
        return None
    for p in proposals:
        if isinstance(p, dict) and p.get("channel_ref") == "ev1":
            return {
                k: (p.get(k)[:_RAW_VALUE_MAX] if isinstance(p.get(k), str) else None) for k in _RAW_PROPOSAL_FIELDS
            }
    return None


def _rule_of(validated: F2ValidationResult) -> str | None:
    if validated.rule is not None:
        return validated.rule
    reason = validated.proposals[0].unknown_reason if validated.proposals else None
    if reason and reason.startswith(UNGROUNDED_PREFIX):
        return reason[len(UNGROUNDED_PREFIX):]
    return None


def score(results: Iterable[EvalResult]) -> tuple[dict[str, VariantScore], list[TargetRow]]:
    """Per-variant counts and per-target rows. Every answer goes through ``validate_f2`` first."""
    scores: dict[str, VariantScore] = {}
    rows: list[TargetRow] = []
    rules: dict[str, Counter[str]] = {}
    for res in results:
        h = res.holdout
        s = scores.setdefault(h.variant, VariantScore())
        by_rule = rules.setdefault(h.variant, Counter())
        s.targets += 1
        s.input_tokens += res.input_tokens
        s.output_tokens += res.output_tokens
        t = truth(h.key)
        answer: dict[str, Any] | None = None
        if res.error is not None:
            rule: str | None = f"call_error:{res.error}"
            proposal = None
        else:
            validated = validate_f2("" if res.answer is None else res.answer, h.pack)
            rule = _rule_of(validated)
            proposal = validated.proposals[0] if validated.proposals else None
        if rule is not None:
            by_rule[rule] += 1
        if proposal is None or proposal.status != "proposed":
            s.unknown += 1
            if proposal is not None:
                answer = {"status": "unknown", **_descriptor(proposal), "confidence": None}
            if rule is not None and res.error is None:
                # A rejection keeps what the model proposed: tells a vocabulary gap from a model error.
                raw = _raw_proposal(res.answer)
                if raw is not None:
                    answer = {**(answer or {"status": None}), "raw_proposal": raw}
        else:
            s.proposed += 1
            answer = {"status": "proposed", **_descriptor(proposal), "confidence": proposal.confidence}
            role_ok = proposal.role == t.role
            s.role_agree += role_ok
            quantity_ok = True
            if t.quantity is not None:
                s.quantity_scored += 1
                quantity_ok = proposal.quantity == t.quantity
                s.quantity_agree += quantity_ok
            if t.unit is not None:
                s.unit_scored += 1
                s.unit_agree += proposal.unit == t.unit
            if proposal.confidence in _CONFIDENT and not (role_ok and quantity_ok):
                s.confident_wrong += 1
        rows.append(TargetRow(key=h.key, variant=h.variant, truth=_descriptor(t), answer=answer, rule=rule))
    for variant, counter in rules.items():
        scores[variant].rejections_by_rule = dict(sorted(counter.items()))
    return scores, rows
