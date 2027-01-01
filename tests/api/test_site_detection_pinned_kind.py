"""The kind ``pinned_at_limit`` on the upload and timer paths (ADR-101 sections 11.9.2, 11.9.8; T-PIN-2).

One generated upload: the closed formulas of ``tests/parity/_upload_synthetic_base``
(no random generator, no fixture row, no tenant data) over five whole clean UTC
weeks, then relative humidity at exactly 100.00 % for thirty days, left for three
dips shorter than the exact rule's gate (two of two hours, one of five hours),
then two days of base. The pipe temperature is held at its mean for a day
across ``CUT`` (the start of the second timer run's span), so another kind has an
episode that crosses it.

The upload goes through the real ``run_cold_run_upload`` with persistence: the
exact rule ``stuck_fault`` writes its ``anomaly_episodes`` rows (the pieces of the
month), the inventory is refreshed and the site detectors run. The timer tests
upload with the site detectors off, then call ``run_site_detectors`` twice
(trigger ``timer``). "Without the new kind" is the runner's registry without it.

The alerting switches are as shipped: the kind's switch is True since the gate
of ADR-101 section 11.10 (Eugene, 2026-12-28), so the upload and the two timer
runs store the month as one alert row linked to one ``anomaly_episodes`` row
(detector and fault type = the kind's id, severity ``unclassified``), next to the
exact rule's rows (F21). The ``test_in_shadow_`` tests set the kind's switch to
False for the test and keep the comparison of the other kinds' rows in shadow;
their cached results are not shared with the alert tests.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Optional, Sequence

import pytest
from sqlalchemy import select

from src.api.services import site_detection_runner as runner_mod
from src.api.services.cold_run_upload import run_cold_run_upload
from src.api.services.site_detection_runner import run_site_detectors
from src.config import SITE_DETECTOR_ALERTING_ENABLED
from src.db.models import AnomalyEpisodeRecord, SiteDetectorEpisode
from src.models.psychrometric_validator import calculate_humidity_deficit
from src.models.site_detection.registry import registered_detectors
from src.vendors.csv_adapter import CSVAdapter
from tests.api.test_anomaly_episode_persistence import _mock_detector
from tests.api.test_site_detection_agreement import (
    GH,
    TENANT,
    EpisodeRow,
    SiteDb,
    detector_states,
    episodes,
)
from tests.parity import _upload_synthetic_base as usb

KIND = "pinned_at_limit"
KEY_RH = "humidity"
KEY_PIPE = "measured_pipe_1_temp"
LIMIT = 100.0
UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)

ROWS_PER_HOUR = 12
ROWS_PER_DAY = usb.ROWS_PER_DAY
WEEK_ROWS = 7 * ROWS_PER_DAY
# usb.START is a Wednesday; the first whole UTC week starts 5 days later.
FIRST_MONDAY_ROW = 5 * ROWS_PER_DAY
CLEAN_WEEKS = 5
# The month at the limit: from the Tuesday 06:00 after the clean weeks, thirty days.
MONTH_FIRST_ROW = FIRST_MONDAY_ROW + CLEAN_WEEKS * WEEK_ROWS + ROWS_PER_DAY + 6 * ROWS_PER_HOUR
MONTH_LAST_ROW = MONTH_FIRST_ROW + 30 * ROWS_PER_DAY
N_ROWS = MONTH_LAST_ROW + 2 * ROWS_PER_DAY
# Dips off the limit (first row, rows), each shorter than the exact rule's gate.
DIPS = (
    (MONTH_FIRST_ROW + 5 * ROWS_PER_DAY, 2 * ROWS_PER_HOUR),
    (MONTH_FIRST_ROW + 10 * ROWS_PER_DAY, 2 * ROWS_PER_HOUR),
    (MONTH_FIRST_ROW + 12 * ROWS_PER_DAY, 5 * ROWS_PER_HOUR),
)
# The start of the second timer run's span: one hour inside the second dip.
CUT_ROW = DIPS[1][0] + ROWS_PER_HOUR
# The pipe held over [CUT - 20 h, CUT + 4 h).
PIPE_HOLD_ROWS = (CUT_ROW - 20 * ROWS_PER_HOUR, CUT_ROW + 4 * ROWS_PER_HOUR)

assert usb.START.weekday() == 2  # the row arithmetic above relies on it

MONTH_FIRST = usb.row_timestamp(MONTH_FIRST_ROW)
MONTH_LAST = usb.row_timestamp(MONTH_LAST_ROW)
CUT = usb.row_timestamp(CUT_ROW)
FIRST = usb.row_timestamp(0)
LAST = usb.row_timestamp(N_ROWS - 1)


def _in_dip(i: int) -> bool:
    return any(first <= i < first + rows for first, rows in DIPS)


def _generated_rows() -> list[usb.Row]:
    rows: list[usb.Row] = []
    # The pipe's mean: far from the levels it dwells at by its daily cycle (its minimum and maximum).
    held_pipe = usb._written(usb.BASE_SERIES[KEY_PIPE].mean)
    for i in range(N_ROWS):
        row = {c: usb._written(usb.BASE_SERIES[c].at(i)) for c in usb.FORMULA_COLUMNS}
        if MONTH_FIRST_ROW <= i <= MONTH_LAST_ROW and not _in_dip(i):
            row[KEY_RH] = LIMIT
        if PIPE_HOLD_ROWS[0] <= i < PIPE_HOLD_ROWS[1]:
            row[KEY_PIPE] = held_pipe
        row["measured_hd"] = usb._written(calculate_humidity_deficit(row["temperature"], row[KEY_RH]))
        rows.append({c: row[c] for c in usb.COLUMNS})
    return rows


@pytest.fixture(scope="module")
def generated_csv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("pinned_kind") / "generated_month_at_the_limit.csv"
    return usb.write_csv(_generated_rows(), path)


@pytest.fixture(autouse=True)
def _detectors_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


def without_kind() -> list[Any]:
    return [d for d in registered_detectors() if d.detector_id != KIND]


def row_view(rows: Sequence[EpisodeRow], *, skip: str = KIND) -> list[tuple[Any, ...]]:
    """Episode rows of every other detector id, without the row id."""
    return [
        (e.detector_id, e.binding_key, e.channel, e.onset, e.end, e.ongoing, e.mode, e.trigger, e.evidence)
        for e in rows
        if e.detector_id != skip
    ]


def state_view(states: dict, *, skip: str = KIND) -> dict:
    """site_detectors rows of every other detector id, without timestamps of the wall clock."""
    return {
        k: (
            s.state, s.state_reason, list(s.channels or []), s.params, s.budget,
            s.calibrated_from, s.calibrated_to, s.clean_weeks_used, s.evaluated_to,
        )
        for k, s in states.items()
        if k[0] != skip
    }


def _utc(ts: Optional[dt.datetime]) -> Optional[dt.datetime]:
    if ts is None:
        return None
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


async def anomaly_rows(db: Any) -> list[tuple[Any, ...]]:
    """anomaly_episodes rows of the scope, without the row id, sorted."""
    rows = (
        await db.execute(
            select(AnomalyEpisodeRecord).where(
                AnomalyEpisodeRecord.tenant_id == TENANT, AnomalyEpisodeRecord.greenhouse_id == GH
            )
        )
    ).scalars().all()
    return sorted(
        (
            (
                r.channel, r.detector, r.fault_type, _utc(r.onset_ts), _utc(r.end_ts), _utc(r.detected_ts),
                r.duration_seconds, r.severity, bool(r.is_ongoing), r.path, r.channels, r.detectors,
            )
            for r in rows
        ),
        key=repr,
    )


async def _linked_anomaly_rows(db: Any) -> tuple[int, int]:
    """(kind rows with an anomaly_episodes link, anomaly_episodes rows of the kind)."""
    linked = (
        await db.execute(
            select(SiteDetectorEpisode.id).where(
                SiteDetectorEpisode.detector_id == KIND, SiteDetectorEpisode.anomaly_episode_id.is_not(None)
            )
        )
    ).all()
    anomaly = (await db.execute(select(AnomalyEpisodeRecord.id).where(AnomalyEpisodeRecord.detector == KIND))).all()
    return len(linked), len(anomaly)


async def linked_kind_rows(db: Any) -> list[dict[str, Any]]:
    """Each episode row of the kind with the anomaly_episodes row it links to, by onset."""
    rows = (
        await db.execute(
            select(SiteDetectorEpisode, AnomalyEpisodeRecord)
            .join(AnomalyEpisodeRecord, SiteDetectorEpisode.anomaly_episode_id == AnomalyEpisodeRecord.id)
            .where(SiteDetectorEpisode.detector_id == KIND)
            .order_by(SiteDetectorEpisode.onset_ts)
        )
    ).all()
    return [
        {
            "episode_id": e.id, "episode_end": _utc(e.end_ts), "detector": a.detector, "fault_type": a.fault_type,
            "severity": a.severity, "path": a.path, "onset": _utc(a.onset_ts), "end": _utc(a.end_ts),
        }
        for e, a in rows
    ]


def _set_kind_switch(monkeypatch: pytest.MonkeyPatch, kind_switch: Optional[bool]) -> None:
    if kind_switch is not None:
        monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, KIND, kind_switch)


async def _cold_upload(db: Any, csv: Path) -> None:
    adapter = CSVAdapter({"filepath": str(csv)})
    adapter.connect()
    await run_cold_run_upload(
        tmp_path=str(csv),
        adapter=adapter,
        detector=_mock_detector(),
        tenant_id=TENANT,
        greenhouse_id=GH,
        chunk_size=5000,
        persist_db=db,
    )
    await db.commit()


async def upload(
    csv: Path, monkeypatch: pytest.MonkeyPatch, detectors: Optional[list[Any]], kind_switch: Optional[bool] = None
) -> dict[str, Any]:
    """The real upload with the site detectors on; ``detectors`` replaces the runner's registry when given,
    ``kind_switch`` the kind's alerting switch when given."""
    if detectors is not None:
        monkeypatch.setattr(runner_mod, "registered_detectors", lambda: tuple(detectors))
    _set_kind_switch(monkeypatch, kind_switch)
    site = SiteDb()
    await site.__aenter__()
    try:
        async with site.factory() as db:
            await _cold_upload(db, csv)
        async with site.factory() as db:
            return {
                "episodes": await episodes(db),
                "states": await detector_states(db),
                "anomalies": await anomaly_rows(db),
                "links": await _linked_anomaly_rows(db),
                "linked": await linked_kind_rows(db),
            }
    finally:
        await site.__aexit__()
        monkeypatch.undo()


async def two_runs(
    csv: Path, monkeypatch: pytest.MonkeyPatch, detectors: list[Any], kind_switch: Optional[bool] = None
) -> dict[str, Any]:
    """The upload with the site detectors off, then run_site_detectors over [first row, CUT] and [CUT, last row]."""
    site = SiteDb()
    await site.__aenter__()
    try:
        _set_kind_switch(monkeypatch, kind_switch)
        monkeypatch.setenv("SITE_DETECTORS_ENABLED", "false")
        async with site.factory() as db:
            await _cold_upload(db, csv)
        monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
        after: list[list[EpisodeRow]] = []
        links: list[tuple[int, int]] = []
        linked: list[list[dict[str, Any]]] = []
        for start, end in ((FIRST, CUT), (CUT, LAST)):
            async with site.factory() as db:
                await run_site_detectors(
                    db, tenant_id=TENANT, greenhouse_id=GH, span_start=start, span_end=end,
                    trigger="timer", detectors=detectors, raise_on_error=True,
                )
                await db.commit()
            async with site.factory() as db:
                after.append(await episodes(db))
                links.append(await _linked_anomaly_rows(db))
                linked.append(await linked_kind_rows(db))
        return {"after": after, "links": links, "linked": linked}
    finally:
        await site.__aexit__()


_CACHE: dict[str, Any] = {}


async def cached(name: str, make: Any) -> Any:
    if name not in _CACHE:
        _CACHE[name] = await make()
    return _CACHE[name]


# --------------------------------------------------------------------------- #
# tests
# --------------------------------------------------------------------------- #


def assert_alert_form(linked: list[dict[str, Any]], path: str) -> None:
    """Every linked anomaly_episodes row is the kind's alert row of ``path``."""
    for a in linked:
        assert (a["detector"], a["fault_type"], a["severity"], a["path"]) == (KIND, KIND, "unclassified", path), a
        assert a["end"] == a["episode_end"], a


async def test_an_upload_with_a_month_at_the_limit_stores_one_alert_row_linked_to_one_anomaly_row(
    generated_csv: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await cached("upload_with", lambda: upload(generated_csv, monkeypatch, None))
    states = {k: s for k, s in result["states"].items() if k[0] == KIND}
    assert list(states) == [(KIND, f"relative_humidity:{KEY_RH}")]
    (state,) = states.values()
    assert (state.state, state.state_reason) == ("alerting", None), (state.state_reason, state.budget)
    assert state.params["usable"] is True and state.params["cap_source"] == "exact_gate"
    mine = [e for e in result["episodes"] if e.detector_id == KIND]
    assert len(mine) == 1, [(e.onset, e.end) for e in mine]
    (row,) = mine
    assert row.mode == "alert"
    assert row.channel == KEY_RH
    assert (row.onset, row.end, row.ongoing) == (MONTH_FIRST, MONTH_LAST, False)
    assert row.evidence["interruptions"] == len(DIPS)
    assert row.evidence["probable_cause"] == "sensor_fault"
    assert result["links"] == (1, 1)
    (linked,) = result["linked"]
    assert linked["episode_id"] == row.id
    assert (linked["onset"], linked["end"]) == (MONTH_FIRST, MONTH_LAST)
    assert_alert_form(result["linked"], "upload")


async def test_the_exact_rule_rows_stay_next_to_the_alert_row(
    generated_csv: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # F21 (ADR-101 section 11.10.4): the duplicate suppression concerns stuck_tolerant
    # only, so the exact rule's pieces of the month stay and the kind's row is written.
    result = await cached("upload_with", lambda: upload(generated_csv, monkeypatch, None))
    exact_at_limit = [
        a for a in result["anomalies"]
        if "stuck_fault" in str(a[1]).split("+") and a[0] == KEY_RH and MONTH_FIRST <= a[3] and a[4] <= MONTH_LAST
    ]
    assert exact_at_limit, "the exact rule wrote no row at the limit inside the month"
    kind_rows = [a for a in result["anomalies"] if a[1] == KIND]
    assert len(kind_rows) == 1, kind_rows
    (kind_row,) = kind_rows
    assert kind_row[0] == KEY_RH and (kind_row[3], kind_row[4]) == (MONTH_FIRST, MONTH_LAST)
    assert all(kind_row[3] <= a[3] and a[4] <= kind_row[4] for a in exact_at_limit)


async def test_in_alert_one_upload_changes_no_row_of_another_kind(
    generated_csv: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One upload calibrates every kind before any alert row of the kind exists,
    # so its alert row cannot change another kind's calibration weeks (F22 acts later).
    with_kind = await cached("upload_with", lambda: upload(generated_csv, monkeypatch, None))
    without = await cached("upload_without", lambda: upload(generated_csv, monkeypatch, without_kind()))
    assert any(a[1] == KIND for a in with_kind["anomalies"])
    assert not any(a[1] == KIND for a in without["anomalies"])
    others_with = [a for a in with_kind["anomalies"] if a[1] != KIND]
    assert others_with, "no anomaly row of another detector: nothing is compared"
    assert others_with == [a for a in without["anomalies"] if a[1] != KIND]
    assert row_view(with_kind["episodes"]) == row_view(without["episodes"])
    assert state_view(with_kind["states"]) == state_view(without["states"])
    assert state_view(with_kind["states"]), "no other kind has a state: nothing is compared"


async def test_in_shadow_rows_of_the_other_kinds_and_the_exact_rule_are_equal_with_and_without_the_new_kind(
    generated_csv: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_kind = await cached("upload_with_shadow", lambda: upload(generated_csv, monkeypatch, None, kind_switch=False))
    without = await upload(generated_csv, monkeypatch, without_kind(), kind_switch=False)
    assert any(e.detector_id == KIND for e in with_kind["episodes"])
    assert not any(e.detector_id == KIND for e in without["episodes"])
    assert not any(k[0] == KIND for k in without["states"])
    # The exact rule wrote rows at the limit: humidity freezes inside the month.
    exact_at_limit = [
        a for a in with_kind["anomalies"]
        if "stuck_fault" in str(a[1]).split("+") and a[0] == KEY_RH and MONTH_FIRST <= a[3] and a[4] <= MONTH_LAST
    ]
    assert exact_at_limit, "the exact rule wrote no row at the limit: nothing of it is compared"
    assert with_kind["anomalies"] == without["anomalies"]
    assert row_view(with_kind["episodes"]) == row_view(without["episodes"])
    assert state_view(with_kind["states"]) == state_view(without["states"])
    assert state_view(with_kind["states"]), "no other kind has a state: nothing is compared"


async def test_two_runs_over_one_stay_keep_one_row(generated_csv: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result = await cached("runs_with", lambda: two_runs(generated_csv, monkeypatch, list(registered_detectors())))
    first, second = ([e for e in rows if e.detector_id == KIND] for rows in result["after"])
    assert len(first) == 1
    # The first run ends inside a dip: the stay ends at the dip's start.
    assert first[0].onset == MONTH_FIRST
    assert first[0].end == usb.row_timestamp(DIPS[1][0] - 1) and first[0].ongoing is False
    assert first[0].mode == "alert"
    # The second run's frame starts a week before CUT, after the stored onset:
    # only the continuation keeps it.
    assert first[0].onset < CUT - 168 * HOUR
    assert len(second) == 1
    (row,) = second
    assert row.onset == first[0].onset
    assert row.id == first[0].id
    assert row.end == MONTH_LAST and row.ongoing is False
    assert row.mode == "alert"
    assert row.evidence["duration_hours"] == (MONTH_LAST - MONTH_FIRST) / HOUR
    assert result["links"][-1] == (1, 1)
    (linked,) = result["linked"][-1]
    assert linked["episode_id"] == row.id
    assert linked["end"] == row.end == MONTH_LAST
    assert_alert_form(result["linked"][-1], "live")


async def test_in_shadow_a_later_run_gives_the_other_kinds_the_same_rows_with_and_without_the_new_kind(
    generated_csv: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The stored rows reach at least a week before the second run's span.
    assert FIRST <= CUT - 168 * HOUR
    with_kind = await cached(
        "runs_with_shadow",
        lambda: two_runs(generated_csv, monkeypatch, list(registered_detectors()), kind_switch=False),
    )
    without = await cached(
        "runs_without_shadow", lambda: two_runs(generated_csv, monkeypatch, without_kind(), kind_switch=False)
    )
    final_with, final_without = with_kind["after"][-1], without["after"][-1]
    # The input gives another kind an episode that crosses the second span_start.
    crossing = [
        e for e in final_without
        if e.detector_id != KIND and e.onset < CUT and (e.end is None or e.end >= CUT)
    ]
    assert crossing, "no other kind has an episode across CUT: the test cannot see a wider frame"
    assert any(e.detector_id == KIND for e in final_with)
    assert row_view(final_with) == row_view(final_without)
