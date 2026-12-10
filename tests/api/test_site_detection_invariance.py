"""Site detectors: channels are independent, missing channels are skipped (PR-14).

ADR-030 §0 principles 1-2 (bound by role, quantity and status; a missing
channel makes a detector inactive with a reason), §4 (scorable roles and
usable statuses), §9 (shadow first), ADR-016 §5.2 items 5-6 (invariance and
monotonicity) and ADR-014 B9 (the LSTM gives a score only).

The simulated site, its persistence and the readers come from
``test_site_detection_agreement.py``: every site here is stored as
``raw_readings`` through ``persist_readings_chunk``, classified by
``refresh_site_inventory`` and scored by the real registry through
``run_site_detectors``. Every alerting switch is False in this module.
"""

from __future__ import annotations

import ast
import datetime as dt
import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pytest
from sqlalchemy import func, insert, select, update

from src.api.services.site_detection_runner import run_site_detectors
from src.config import SITE_DETECTOR_ALERTING_ENABLED
from src.db.models import (
    AnomalyEpisodeRecord,
    ModelArtifact,
    ModelDeployment,
    ModelVersion,
    SensorReading,
    SiteChannel,
    SiteDetectorEpisode,
)
from tests.api.test_site_detection_agreement import (
    AIR_CANOPY,
    ALL_KEYS,
    CANOPY_OFFSET,
    END,
    GH,
    KEY_CANOPY,
    KEY_CO2,
    KEY_HD,
    KEY_OUT,
    KEY_RH,
    KEY_T,
    KEY_UNKNOWN,
    NEW_DETECTOR_IDS,
    PSYCHRO,
    REDUNDANT,
    RH_FREEZE,
    STUCK,
    TENANT,
    UNKNOWN_FREEZE_FROM,
    W0,
    EpisodeRow,
    SiteDb,
    assert_faults_detected,
    build_uploaded_site,
    channel_inventory,
    count,
    detector_states,
    episodes,
    site_frame,
    span_of,
    upload,
)

UTC = dt.timezone.utc
RUNNER_LOGGER = "src.api.services.site_detection_runner"
PAIR_IDS = (PSYCHRO, AIR_CANOPY, REDUNDANT)
REPO = Path(__file__).resolve().parents[2]
SITE_DETECTION_PKG = REPO / "src" / "models" / "site_detection"
FORBIDDEN_MODULES = ("src.models.inference", "src.models.lstm_vae")


@pytest.fixture(autouse=True)
def detectors_enabled_switches_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Detectors on, every alerting switch False (ADR-030 §9: every new detector starts in shadow)."""
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)
    for detector_id in SITE_DETECTOR_ALERTING_ENABLED:
        monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, detector_id, False)


# --------------------------------------------------------------------------- #
# one uploaded site, read back as plain values (cached per channel set)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class StateRow:
    state: str
    reason: str | None
    channels: tuple[str, ...]
    params: Any


@dataclass(frozen=True)
class SiteResult:
    episodes: tuple[EpisodeRow, ...]
    states: dict[tuple[str, str], StateRow]
    inventory: dict[str, tuple[str, str | None, str]]
    written: int
    runner_warnings: tuple[str, ...]
    new_detector_anomaly_rows: int

    def stuck(self, channel: str) -> list[tuple[Any, ...]]:
        """stuck_tolerant episodes on one channel, without the row id."""
        return [
            (e.key, e.end, e.ongoing, e.mode, e.evidence)
            for e in self.episodes
            if e.detector_id == STUCK and e.binding_key == channel
        ]

    def bound_channels(self) -> set[str]:
        """Every channel named by a site_detectors row (binding key or channel list)."""
        out: set[str] = set()
        for (_, binding_key), s in self.states.items():
            out.update(s.channels)
            out.update(binding_key.split("|"))
        return out


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


async def read_result(site: SiteDb, *, written: int, warnings: Sequence[str]) -> SiteResult:
    async with site.factory() as db:
        states = {
            k: StateRow(
                state=s.state,
                reason=s.state_reason,
                channels=tuple(s.channels or ()),
                params=s.params,
            )
            for k, s in (await detector_states(db)).items()
        }
        anomaly_rows = int(
            len(
                (
                    await db.execute(
                        select(AnomalyEpisodeRecord.id).where(AnomalyEpisodeRecord.detector.in_(NEW_DETECTOR_IDS))
                    )
                ).all()
            )
        )
        return SiteResult(
            episodes=tuple(await episodes(db)),
            states=states,
            inventory=await channel_inventory(db),
            written=written,
            runner_warnings=tuple(warnings),
            new_detector_anomaly_rows=anomaly_rows,
        )


_RESULTS: dict[tuple[Any, ...], SiteResult] = {}


async def site_result(
    *, drop: Sequence[str] = (), with_co2: bool = False, imputed: Sequence[str] = ()
) -> SiteResult:
    """The simulated site without ``drop``, uploaded once (trigger 'upload', raise_on_error=True)."""
    key = (tuple(sorted(drop)), with_co2, tuple(sorted(imputed)))
    if key not in _RESULTS:
        capture = _Capture()
        logger = logging.getLogger(RUNNER_LOGGER)
        logger.addHandler(capture)
        site = SiteDb()
        await site.__aenter__()
        try:
            async with site.factory() as db:
                written = await upload(db, site_frame(with_co2=with_co2, drop=drop), imputed=imputed)
            _RESULTS[key] = await read_result(site, written=written, warnings=capture.messages)
        finally:
            logger.removeHandler(capture)
            await site.__aexit__()
    return _RESULTS[key]


def episode_view(rows: Sequence[EpisodeRow]) -> list[tuple[Any, ...]]:
    """Episodes without the row id (uuid differs between databases)."""
    return [(e.key, e.end, e.ongoing, e.mode, e.trigger, e.evidence) for e in rows]


def assert_full_site_preconditions(full: SiteResult) -> None:
    """The full site binds stuck_tolerant on the four indoor channels and finds both faults."""
    for ch in (KEY_T, KEY_RH, KEY_CANOPY, KEY_HD):
        assert full.states[(STUCK, ch)].state == "shadow", f"stuck_tolerant on {ch} is not running"
    assert full.states[(PSYCHRO, f"{KEY_T}|{KEY_RH}|{KEY_HD}")].state == "shadow"
    assert full.states[(AIR_CANOPY, f"{KEY_T}|{KEY_CANOPY}")].state == "shadow"
    assert_faults_detected(full.episodes)


# --------------------------------------------------------------------------- #
# ADR-016 §5.2 items 5 and 6
# --------------------------------------------------------------------------- #

REMOVABLE = (KEY_T, KEY_RH, KEY_CANOPY, KEY_HD, KEY_OUT, KEY_UNKNOWN)


async def test_stuck_output_on_a_channel_is_unchanged_when_another_channel_is_removed() -> None:
    full = await site_result()
    assert_full_site_preconditions(full)
    stuck_channels = sorted(k for (d, k) in full.states if d == STUCK)
    assert stuck_channels == sorted((KEY_T, KEY_RH, KEY_CANOPY, KEY_HD))
    assert full.stuck(KEY_RH), "no stuck_tolerant episode on humidity in the full site"

    for removed in (KEY_T, KEY_CANOPY, KEY_HD, KEY_OUT, KEY_UNKNOWN):
        reduced = await site_result(drop=(removed,))
        assert (STUCK, removed) not in reduced.states
        for ch in stuck_channels:
            if ch == removed:
                continue
            assert reduced.states[(STUCK, ch)] == full.states[(STUCK, ch)], (
                f"stuck_tolerant state/params on {ch} changed when {removed} was removed"
            )
            assert reduced.stuck(ch) == full.stuck(ch), (
                f"stuck_tolerant episodes on {ch} changed when {removed} was removed"
            )


async def test_removing_a_channel_never_adds_episodes_on_the_others() -> None:
    full = await site_result()
    assert_full_site_preconditions(full)
    full_keys = {e.key for e in full.episodes}

    lost_any = False
    for removed in REMOVABLE:
        reduced = await site_result(drop=(removed,))
        reduced_keys = {e.key for e in reduced.episodes}
        added = reduced_keys - full_keys
        assert not added, f"removing {removed} added episodes: {sorted(added)}"
        # The removed channel itself is gone from every episode.
        assert all(removed not in e.binding_key.split("|") for e in reduced.episodes)
        lost_any = lost_any or bool(full_keys - reduced_keys)
    # The comparison is live: removing the canopy probe removes the canopy-offset episode.
    canopy_less = {e.key for e in (await site_result(drop=(KEY_CANOPY,))).episodes}
    assert any(k[0] == AIR_CANOPY for k in full_keys - canopy_less)
    assert lost_any


# --------------------------------------------------------------------------- #
# missing, unclassified, imputed channels (ADR-030 §0 principles 1-2, §4)
# --------------------------------------------------------------------------- #


async def test_missing_canopy_channel_gives_inactive_reason_and_no_error() -> None:
    result = await site_result(drop=(KEY_CANOPY,))  # raise_on_error=True: an error would raise here

    state = result.states[(AIR_CANOPY, AIR_CANOPY)]
    assert state.state == "inactive"
    assert state.reason is not None and state.reason.startswith("missing:"), state.reason
    assert "canopy_temperature" in state.reason
    assert not [e for e in result.episodes if e.detector_id == AIR_CANOPY]
    assert result.runner_warnings == (), result.runner_warnings

    # The other detectors still run and still find the humidity freeze.
    assert result.written > 0
    for ch in (KEY_T, KEY_RH, KEY_HD):
        assert result.states[(STUCK, ch)].state == "shadow"
    assert result.states[(PSYCHRO, f"{KEY_T}|{KEY_RH}|{KEY_HD}")].state == "shadow"
    assert any(
        e.detector_id == STUCK and e.channel == KEY_RH and RH_FREEZE[0] - dt.timedelta(hours=2) <= e.onset <= RH_FREEZE[1]
        for e in result.episodes
    )


async def test_unclassified_channel_is_never_bound() -> None:
    frame = site_frame()
    # The unknown channel is frozen to one exact value from day 1 of the fault week.
    frozen = frame.loc[frame.index >= UNKNOWN_FREEZE_FROM, KEY_UNKNOWN]
    assert len(frozen) > 1000 and frozen.nunique() == 1
    assert frame.loc[frame.index < UNKNOWN_FREEZE_FROM, KEY_UNKNOWN].nunique() > 100

    site = await build_uploaded_site(frame)
    try:
        span = span_of(frame)
        async with site.factory() as db:
            inventory = await channel_inventory(db)
        assert inventory[KEY_UNKNOWN][0] == "unclassified"
        first = await read_result(site, written=0, warnings=())
        assert_full_site_preconditions(first)
        assert KEY_UNKNOWN not in first.bound_channels()
        assert not [e for e in first.episodes if KEY_UNKNOWN in e.binding_key.split("|") or e.channel == KEY_UNKNOWN]

        # Selection is by role (ADR-030 §4): even a status that satisfies a
        # requirement does not bind an unclassified role.
        async with site.factory() as db:
            await db.execute(
                update(SiteChannel)
                .where(SiteChannel.tenant_id == TENANT, SiteChannel.greenhouse_id == GH, SiteChannel.channel_key == KEY_UNKNOWN)
                .values(status="measured")
            )
            await db.commit()
        async with site.factory() as db:
            await run_site_detectors(
                db, tenant_id=TENANT, greenhouse_id=GH, span_start=span[0], span_end=span[1],
                trigger="upload", raise_on_error=True,
            )
            await db.commit()
        second = await read_result(site, written=0, warnings=())
        assert KEY_UNKNOWN not in second.bound_channels(), "an unclassified channel got a site_detectors row"
        assert not [e for e in second.episodes if e.channel == KEY_UNKNOWN]

        # Control: the same frozen channel with a scorable role is bound and its freeze found,
        # so the absence above comes from the role and nothing else.
        async with site.factory() as db:
            await db.execute(
                update(SiteChannel)
                .where(SiteChannel.tenant_id == TENANT, SiteChannel.greenhouse_id == GH, SiteChannel.channel_key == KEY_UNKNOWN)
                .values(role="indoor_sensor", quantity="air_temperature", location="control")
            )
            await db.commit()
        async with site.factory() as db:
            await run_site_detectors(
                db, tenant_id=TENANT, greenhouse_id=GH, span_start=span[0], span_end=span[1],
                trigger="upload", raise_on_error=True,
            )
            await db.commit()
        control = await read_result(site, written=0, warnings=())
        assert control.states[(STUCK, KEY_UNKNOWN)].state == "shadow"
        assert any(
            e.detector_id == STUCK and e.channel == KEY_UNKNOWN and e.onset >= UNKNOWN_FREEZE_FROM - dt.timedelta(hours=2)
            for e in control.episodes
        ), "control: stuck_tolerant did not find the frozen channel once it had a scorable role"
    finally:
        await site.__aexit__()


async def test_imputed_channel_is_never_bound() -> None:
    measured = await site_result(with_co2=True)
    # Control: a measured co2 channel is bound by stuck_tolerant.
    assert measured.inventory[KEY_CO2] == ("indoor_sensor", "co2", "measured")
    assert measured.states[(STUCK, KEY_CO2)].state == "shadow"

    imputed = await site_result(with_co2=True, imputed=(KEY_CO2,))
    assert imputed.inventory[KEY_CO2][2] == "imputed"
    assert KEY_CO2 not in imputed.bound_channels(), "an imputed co2 channel got a site_detectors row"
    assert not [e for e in imputed.episodes if e.channel == KEY_CO2 or KEY_CO2 in e.binding_key.split("|")]
    # The rest of the site is bound as usual.
    assert imputed.states[(STUCK, KEY_RH)].state == "shadow"


async def test_site_with_one_measured_channel_has_stuck_only() -> None:
    result = await site_result(drop=tuple(k for k in ALL_KEYS if k != KEY_T))
    assert set(result.inventory) == {KEY_T}
    assert result.inventory[KEY_T][2] == "measured"

    assert result.states[(STUCK, KEY_T)].state == "shadow"
    assert result.states[(STUCK, KEY_T)].params is not None
    for detector_id in PAIR_IDS:
        rows = {k: s for k, s in result.states.items() if k[0] == detector_id}
        assert set(rows) == {(detector_id, detector_id)}, f"{detector_id}: {sorted(rows)}"
        state = rows[(detector_id, detector_id)]
        assert state.state == "inactive"
        assert state.reason and state.reason.startswith("missing:"), f"{detector_id}: {state.reason!r}"
    running = {d for (d, _), s in result.states.items() if s.state != "inactive"}
    assert running == {STUCK}
    assert {e.detector_id for e in result.episodes} <= {STUCK}
    assert result.runner_warnings == ()


# --------------------------------------------------------------------------- #
# shadow and the LSTM score (ADR-030 §9, ADR-014 B9)
# --------------------------------------------------------------------------- #


async def test_shadow_episode_is_not_in_anomaly_episodes() -> None:
    assert set(SITE_DETECTOR_ALERTING_ENABLED) >= set(NEW_DETECTOR_IDS)
    assert not any(SITE_DETECTOR_ALERTING_ENABLED.values())
    result = await site_result()
    assert_faults_detected(result.episodes)
    assert result.episodes
    assert {e.mode for e in result.episodes} == {"shadow"}
    assert not [s for s in result.states.values() if s.state == "alerting"]
    assert result.new_detector_anomaly_rows == 0

    # A rerun (the write_alert_rows pass included) still writes no anomaly_episodes row.
    frame = site_frame()
    span = span_of(frame)
    site = await build_uploaded_site(frame)
    try:
        async with site.factory() as db:
            await run_site_detectors(
                db, tenant_id=TENANT, greenhouse_id=GH, span_start=span[0], span_end=span[1],
                trigger="timer", raise_on_error=True,
            )
            await db.commit()
        async with site.factory() as db:
            assert await count(db, AnomalyEpisodeRecord) == 0
            rows = await episodes(db)
            assert rows and {e.mode for e in rows} == {"shadow"}
            linked = (
                await db.execute(
                    select(func.count())
                    .select_from(SiteDetectorEpisode)
                    .where(SiteDetectorEpisode.anomaly_episode_id.is_not(None))
                )
            ).scalar_one()
            assert linked == 0
    finally:
        await site.__aexit__()


async def _store_model_and_scores(site: SiteDb) -> None:
    """A deployed LSTM model for the tenant and an anomaly score on every 5-minute row.

    The scores are adversarial: high in the clean weeks, zero during the faults.
    """
    frame = site_frame()
    rng = np.random.default_rng(7)
    in_fault = (
        ((frame.index >= RH_FREEZE[0]) & (frame.index < RH_FREEZE[1]))
        | ((frame.index >= CANOPY_OFFSET[0]) & (frame.index < CANOPY_OFFSET[1]))
    )
    scores = np.where(in_fault, 0.0, rng.uniform(0.6, 1.0, len(frame)))
    async with site.factory() as db:
        db.add(ModelVersion(id="mv-pr14", customer_id=TENANT, model_type="lstm_vae", checkpoint_path="db://model_artifacts/pr14"))
        db.add(ModelDeployment(id="md-pr14", customer_id=TENANT, model_id="mv-pr14", is_current=True))
        db.add(ModelArtifact(key="pr14", data=b"\x00" * 16, sha256="0" * 64, size_bytes=16))
        await db.execute(
            insert(SensorReading),
            [
                {
                    "tenant_id": TENANT,
                    "greenhouse_id": GH,
                    "timestamp": ts.to_pydatetime(),
                    "temperature": float(row[KEY_T]),
                    "humidity": float(row[KEY_RH]),
                    "co2": 400.0,
                    "light": 0.0,
                    "anomaly_score": float(s),
                    "anomaly_score_raw": float(s) * 10.0,
                }
                for (ts, row), s in zip(frame.iterrows(), scores, strict=True)
            ],
        )
        await db.commit()


async def test_new_detectors_do_not_read_the_lstm_score() -> None:
    without = await site_result()
    assert_faults_detected(without.episodes)

    site = SiteDb()
    await site.__aenter__()
    try:
        await _store_model_and_scores(site)
        async with site.factory() as db:
            assert await count(db, SensorReading) == len(site_frame())
            assert await count(db, ModelDeployment) == 1
            await upload(db, site_frame())
        scored = await read_result(site, written=0, warnings=())
    finally:
        await site.__aexit__()

    assert episode_view(scored.episodes) == episode_view(without.episodes)
    assert scored.states == without.states

    # No import path from the detector package to the LSTM.
    files = sorted(SITE_DETECTION_PKG.glob("*.py"))
    assert len(files) >= 5
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            for name in names:
                assert not name.startswith(FORBIDDEN_MODULES), f"{path.name} imports {name}"
    probe = (
        "import sys, src.models.site_detection; "
        f"print(sorted(m for m in sys.modules if m.startswith({FORBIDDEN_MODULES!r})))"
    )
    out = subprocess.run(
        [sys.executable, "-c", probe], cwd=REPO, capture_output=True, text=True, timeout=300, check=True
    )
    assert out.stdout.strip() == "[]", out.stdout


def test_fixture_spans_six_clean_weeks_and_a_fault_week() -> None:
    """The shared fixture is what the brief asks for (5-minute rows, 6 clean weeks + a fault week)."""
    frame = site_frame()
    assert frame.index.min() == W0 and frame.index.max() == END - dt.timedelta(minutes=5)
    assert (frame.index[1:] - frame.index[:-1]).unique().tolist() == [dt.timedelta(minutes=5)]
    assert len(frame) == 7 * 7 * 288
    assert set(frame.columns) == set(ALL_KEYS)
