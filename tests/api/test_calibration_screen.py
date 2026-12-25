"""The rolling-z calibration screen and the alert allow-list (ADR-101 section 11.7.9, T-ST-3b).

The upload stores the spans of ALL its statistical (rolling-z) high rows in
``calibration_screen_spans``; the clean-week choice of the site detectors reads
them (condition (e)). ``src.config.ROLLING_Z_ALERT_COLUMNS`` narrows only the
alerts: the response, the summary, the episodes and the ``anomaly_episodes``
rows. With the list None nothing a user or a detector sees changes.

Every test that depends on the allow-list sets it with ``monkeypatch`` on the
``src.config`` module; none relies on its default.

The upload file is generated: ``_upload_synthetic_base``'s closed formulas of
the row index (no random generator, no fixture row, no tenant data), its header
names and its event shapes, over eight whole UTC weeks at 5-minute rows. Measured
on the code of this task with the list None, the statistical rows lie in:

* week 1 (``PIPE_WEEK``):  ``measured_pipe_1_temp`` only, and no row of any other rule;
* week 3 (``DEFICIT_WEEK``): ``measured_hd`` only, and no row of any other rule;
* week 5 (``HUMIDITY_WEEK``): ``humidity`` and ``measured_hd``;
* weeks 0, 2, 4, 6, 7: nothing.

``test_the_generated_file_holds_the_weeks_it_claims`` re-measures this, so a
change of the rules that moves the weeks fails there first.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src import config as src_config
from src.api.schemas.sensor_data import StatisticalAnomalyDetail
from src.api.services.cold_run_upload import run_cold_run_upload
from src.api.services.site_detection_data import select_clean_weeks
from src.api.services.upload_portions import (
    PortionScores,
    finalize_scores,
    finalize_scores_with_screen,
)
from src.config import PSYCHROMETRIC_HD_TOLERANCE
from src.db.models import AnomalyEpisodeRecord, Base, CalibrationScreenSpan, SiteDetector
from src.models.psychrometric_validator import calculate_humidity_deficit
from src.models.scoring.stream_stages import RollingZState, SpikeTailState, UploadStreamState
from src.vendors.csv_adapter import CSVAdapter
from tests.api.test_anomaly_episode_persistence import (
    GH_ID,
    TENANT,
    _mock_detector,
    _run_async_upload,
)
from tests.parity import _upload_synthetic_base as usb

UTC = dt.timezone.utc
AIR_COLUMNS = ("temperature", "humidity")
NARROW_ALLOWED = {"temperature", "humidity", "psychrometric"}

# ----------------------------- the generated file ------------------------- #

ROWS_PER_DAY = usb.ROWS_PER_DAY
WEEK_ROWS = 7 * ROWS_PER_DAY
# usb.START is a Wednesday; the first whole UTC week starts 5 days later.
FIRST_MONDAY_ROW = 5 * ROWS_PER_DAY
N_WEEKS = 8
# One day after the last whole week, so the upload's `until` lies past its end.
N_ROWS = FIRST_MONDAY_ROW + N_WEEKS * WEEK_ROWS + ROWS_PER_DAY

PIPE_WEEK = 1
DEFICIT_WEEK = 3
HUMIDITY_WEEK = 5
QUIET_WEEKS = (0, 2, 4, 6, 7)
HUMIDITY_PULSE_ROWS = 36  # 3 h at usb.HUMIDITY_STEP_PTS, then back on the base

assert usb.START.weekday() == 2  # the row arithmetic above relies on it


def _week_row(k: int) -> int:
    return FIRST_MONDAY_ROW + k * WEEK_ROWS


def _wednesday_midday_row(k: int) -> int:
    return _week_row(k) + 2 * ROWS_PER_DAY + 11 * 12


def _week_bounds(k: int) -> tuple[dt.datetime, dt.datetime]:
    start = usb.row_timestamp(_week_row(k))
    return start, start + dt.timedelta(days=7)


def _shifted(event, week: int):
    """``event`` of the synthetic base, moved from its MIDDAY_ROW to Wednesday midday of ``week``."""
    offset = _wednesday_midday_row(week) - usb.MIDDAY_ROW
    return lambda i, row: event(i - offset, row)


_EVENTS = (
    _shifted(usb._pipe_cycle, PIPE_WEEK),
    _shifted(usb._deficit_midday, DEFICIT_WEEK),
)


def _humidity_pulse(i: int, row: usb.Row) -> None:
    if 0 <= i - _wednesday_midday_row(HUMIDITY_WEEK) < HUMIDITY_PULSE_ROWS:
        row["humidity"] += usb.HUMIDITY_STEP_PTS


def _generated_rows() -> list[usb.Row]:
    """The written rows: base formulas, three events, deficit from the written air columns."""
    rows: list[usb.Row] = []
    for i in range(N_ROWS):
        row = {c: usb._written(usb.BASE_SERIES[c].at(i)) for c in usb.FORMULA_COLUMNS}
        for event in (*_EVENTS, _humidity_pulse):
            event(i, row)
        row = {c: usb._written(v) for c, v in row.items()}
        row["measured_hd"] = usb._written(
            calculate_humidity_deficit(row["temperature"], row["humidity"])
        )
        rows.append({c: row[c] for c in usb.COLUMNS})
    return rows


@pytest.fixture(scope="module")
def generated_csv(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("calibration_screen") / "generated_eight_weeks.csv"
    return usb.write_csv(_generated_rows(), path)


UNTIL = usb.row_timestamp(N_ROWS)

# ----------------------------- helpers ------------------------------------ #


@pytest.fixture(autouse=True)
def _enabled(monkeypatch):
    # As tests/api/test_site_detection_triggers.py: site detectors and the
    # inventory run on the upload.
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


@pytest.fixture
def quiet_logs():
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(previous)


def _allow(monkeypatch, value: tuple[str, ...] | None) -> None:
    monkeypatch.setattr(src_config, "ROLLING_Z_ALERT_COLUMNS", value)


class _Db:
    """A fresh in-memory database per upload scope."""

    async def __aenter__(self) -> AsyncSession:
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.session = async_sessionmaker(
            bind=self.engine, class_=AsyncSession, expire_on_commit=False
        )()
        return self.session

    async def __aexit__(self, *exc) -> None:
        await self.session.close()
        await self.engine.dispose()


async def _sync_upload(db: AsyncSession | None, csv: Path, *, chunk_size: int = 5000):
    adapter = CSVAdapter({"filepath": str(csv)})
    adapter.connect()
    response, _ = await run_cold_run_upload(
        tmp_path=str(csv),
        adapter=adapter,
        detector=_mock_detector(),
        tenant_id=TENANT,
        greenhouse_id=GH_ID,
        chunk_size=chunk_size,
        persist_db=db,
    )
    if db is not None:
        await db.commit()
    return response


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def _parse(ts: str) -> dt.datetime:
    return _utc(dt.datetime.fromisoformat(ts.replace("Z", "+00:00")))


def _week_of(ts: dt.datetime) -> int:
    return (usb.row_index(_utc(ts).isoformat()) - FIRST_MONDAY_ROW) // WEEK_ROWS


async def _screen_rows(db: AsyncSession) -> set[tuple[str, dt.datetime, dt.datetime]]:
    rows = (
        await db.execute(
            select(
                CalibrationScreenSpan.channel,
                CalibrationScreenSpan.onset_ts,
                CalibrationScreenSpan.end_ts,
            ).where(
                CalibrationScreenSpan.tenant_id == TENANT,
                CalibrationScreenSpan.greenhouse_id == GH_ID,
            )
        )
    ).all()
    return {(c, _utc(o), _utc(e)) for c, o, e in rows}


async def _screen_row_count(db: AsyncSession) -> int:
    return len((await db.execute(select(CalibrationScreenSpan.id))).all())


async def _statistical_episode_rows(db: AsyncSession) -> set[tuple[str, dt.datetime, dt.datetime]]:
    rows = (
        await db.execute(
            select(
                AnomalyEpisodeRecord.channel,
                AnomalyEpisodeRecord.onset_ts,
                AnomalyEpisodeRecord.end_ts,
            ).where(
                AnomalyEpisodeRecord.tenant_id == TENANT,
                AnomalyEpisodeRecord.greenhouse_id == GH_ID,
                AnomalyEpisodeRecord.detector == "statistical",
            )
        )
    ).all()
    return {(c, _utc(o), _utc(e)) for c, o, e in rows}


CLEAN_WEEK_KEYS = (
    ("temperature",),
    ("measured_pipe_1_temp",),
    ("temperature", "humidity"),
)


async def _clean_weeks(db: AsyncSession) -> dict[tuple[str, ...], list[tuple[dt.datetime, dt.datetime]]]:
    return {
        keys: await select_clean_weeks(
            db,
            tenant_id=TENANT,
            greenhouse_id=GH_ID,
            channel_keys=list(keys),
            until=UNTIL,
            max_weeks=20,
        )
        for keys in CLEAN_WEEK_KEYS
    }


async def _site_detectors(db: AsyncSession) -> tuple[set[tuple[Any, ...]], int]:
    rows = (
        await db.execute(
            select(SiteDetector).where(
                SiteDetector.tenant_id == TENANT, SiteDetector.greenhouse_id == GH_ID
            )
        )
    ).scalars().all()
    view = {
        (
            r.detector_id,
            r.binding_key,
            r.state,
            r.clean_weeks_used,
            tuple(sorted((r.budget or {}).get("week_counts") or {})),
        )
        for r in rows
    }
    with_params = sum(1 for r in rows if r.params)
    return view, with_params


async def _upload_and_read(monkeypatch, csv: Path, allow: tuple[str, ...] | None) -> dict[str, Any]:
    """Set the allow-list, upload ``csv`` with persistence into a fresh database, read it back."""
    _allow(monkeypatch, allow)
    async with _Db() as db:
        response = await _sync_upload(db, csv)
        return {
            "response": response,
            "screen": await _screen_rows(db),
            "statistical": await _statistical_episode_rows(db),
            "clean": await _clean_weeks(db),
            "detectors": await _site_detectors(db),
        }


def _statistical_high_columns(response) -> set[str]:
    return {h.column for h in response.high_anomalies if "statistical" in (h.detector or "")}


# ----------------------------- the generated file ------------------------- #


async def test_the_generated_file_holds_the_weeks_it_claims(monkeypatch, generated_csv, quiet_logs):
    _allow(monkeypatch, None)
    response = await _sync_upload(None, generated_csv)
    by_week: dict[int, set[tuple[str, str]]] = defaultdict(set)
    for h in response.high_anomalies:
        by_week[_week_of(_parse(h.timestamp))].add((h.detector, h.column))
    assert by_week[PIPE_WEEK] == {("statistical", "measured_pipe_1_temp")}
    assert by_week[DEFICIT_WEEK] == {("statistical", "measured_hd")}
    assert ("statistical", "humidity") in by_week[HUMIDITY_WEEK]
    for k in QUIET_WEEKS:
        assert by_week[k] == set(), k


# ----------------------------- the upload tests --------------------------- #


async def test_screen_rows_equal_the_statistical_episode_rows_when_every_column_alerts(
    monkeypatch, generated_csv, quiet_logs
):
    got = await _upload_and_read(monkeypatch, generated_csv, None)
    assert got["screen"]
    assert got["screen"] == got["statistical"]
    assert {c for c, _, _ in got["screen"]} - set(AIR_COLUMNS)


async def test_narrowed_alerts_keep_the_screen_and_the_calibration_weeks(
    monkeypatch, generated_csv, quiet_logs
):
    wide = await _upload_and_read(monkeypatch, generated_csv, None)
    narrow = await _upload_and_read(monkeypatch, generated_csv, AIR_COLUMNS)

    # (a) the screen is the same.
    assert wide["screen"]
    assert narrow["screen"] == wide["screen"]

    # (b) the clean weeks are the same, and none holds the pipe-only week.
    pipe_week = _week_bounds(PIPE_WEEK)
    assert narrow["clean"] == wide["clean"]
    for keys, weeks in wide["clean"].items():
        assert weeks, keys
        assert pipe_week not in weeks, keys

    # (c) the site-detector bindings calibrated on the same weeks.
    wide_view, wide_params = wide["detectors"]
    narrow_view, _ = narrow["detectors"]
    assert wide_view
    assert narrow_view == wide_view
    assert wide_params >= 1

    # (d) the narrowed upload alerts on the air columns only; the wide one does not.
    for got in (narrow,):
        response = got["response"]
        assert {c for c, _, _ in got["statistical"]} <= NARROW_ALLOWED
        assert _statistical_high_columns(response) <= NARROW_ALLOWED
        assert {a.column for a in response.statistical_summary.anomalies} <= NARROW_ALLOWED
    wide_response = wide["response"]
    assert {c for c, _, _ in wide["statistical"]} - NARROW_ALLOWED
    assert _statistical_high_columns(wide_response) - NARROW_ALLOWED
    assert {a.column for a in wide_response.statistical_summary.anomalies} - NARROW_ALLOWED

    # (e) the scoring itself is not narrowed.
    assert (
        narrow["response"].statistical_summary.baseline_columns
        == wide_response.statistical_summary.baseline_columns
    )
    assert (
        narrow["response"].statistical_summary.total_scored
        == wide_response.statistical_summary.total_scored
    )


async def test_an_empty_list_gives_no_statistical_alert_and_the_same_screen(
    monkeypatch, generated_csv, quiet_logs
):
    wide = await _upload_and_read(monkeypatch, generated_csv, None)
    empty = await _upload_and_read(monkeypatch, generated_csv, ())
    assert wide["screen"]
    assert empty["screen"] == wide["screen"]
    assert _statistical_high_columns(empty["response"]) == set()
    assert empty["response"].statistical_summary.anomalies == []
    assert empty["statistical"] == set()
    assert empty["clean"] == wide["clean"]


async def test_a_second_upload_of_the_same_file_adds_no_screen_row(
    monkeypatch, generated_csv, quiet_logs
):
    _allow(monkeypatch, None)
    async with _Db() as db:
        await _sync_upload(db, generated_csv)
        first = await _screen_rows(db)
        first_count = await _screen_row_count(db)
        await _sync_upload(db, generated_csv)
        assert await _screen_rows(db) == first
        assert await _screen_row_count(db) == first_count
    assert first_count == len(first) > 0


async def test_a_preview_upload_writes_no_screen_row(monkeypatch, generated_csv, quiet_logs):
    _allow(monkeypatch, None)
    async with _Db() as db:
        response = await _sync_upload(None, generated_csv)
        assert response.data_persisted is False
        assert _statistical_high_columns(response)  # the preview did see rolling-z rows
        assert await _screen_row_count(db) == 0


async def test_the_async_finalize_writes_the_same_screen_rows(monkeypatch, generated_csv, quiet_logs):
    _allow(monkeypatch, None)
    async with _Db() as db:
        await _sync_upload(db, generated_csv, chunk_size=500)
        sync_rows = await _screen_rows(db)
    async with _Db() as db:
        await _run_async_upload(db, generated_csv, persist=True)
        async_rows = await _screen_rows(db)
    assert sync_rows
    assert async_rows == sync_rows


# ----------------------------- finalize on hand-built portions ------------ #

_PAIR_TS = "2026-06-01T12:00:00+00:00"
_PIPE_TS = "2026-06-01T15:00:00+00:00"


def _pair_portions() -> tuple[list[PortionScores], UploadStreamState]:
    """A paired temperature + humidity hit whose measured deficit disagrees, and a pipe hit.

    As tests/api/test_psychrometric_suppression.py builds the inconsistent pair.
    """
    t_air, rh = 15.0, 90.0
    bad_hd = calculate_humidity_deficit(t_air, rh) + PSYCHROMETRIC_HD_TOLERANCE * 3
    hits = [
        StatisticalAnomalyDetail(
            timestamp=_PAIR_TS, column="temperature", value=t_air,
            z_score=7.0, severity="critical", method="rolling_z_score",
        ),
        StatisticalAnomalyDetail(
            timestamp=_PAIR_TS, column="humidity", value=rh,
            z_score=6.5, severity="warning", method="rolling_z_score",
        ),
        StatisticalAnomalyDetail(
            timestamp=_PIPE_TS, column="measured_pipe_1_temp", value=55.0,
            z_score=6.0, severity="warning", method="rolling_z_score",
        ),
    ]
    portion = PortionScores(
        scores=[0.05] * 4,
        sequence_timestamps=[f"2026-06-01T1{i}:00:00+00:00" for i in range(4)],
        stat_hits=hits,
        rows_processed=4,
    )
    state = UploadStreamState(
        rolling_z=RollingZState(
            total_rows=400,
            columns=("temperature", "humidity", "measured_hd", "measured_pipe_1_temp"),
            psychro_context={_PAIR_TS: (t_air, rh, bad_hd)},
        ),
        spike_tail=SpikeTailState(tail_rows=0),
        stuck=None,
    )
    return [portion], state


def _finalize_with_screen():
    portions, state = _pair_portions()
    return finalize_scores_with_screen(
        portions, tenant_id=TENANT, greenhouse_id=GH_ID, imputed_channels=[], state=state
    )


def _has_marker(response) -> bool:
    return any(h.method == "psychrometric_inconsistency" for h in response.high_anomalies)


def test_the_pair_marker_row_follows_the_two_air_columns(monkeypatch):
    expected = {None: True, AIR_COLUMNS: True, ("humidity",): False, (): False}
    for allow, present in expected.items():
        _allow(monkeypatch, allow)
        response, _, _, screen = _finalize_with_screen()
        assert _has_marker(response) is present, allow
        # The screen keeps the marker's span whatever the list says.
        assert "psychrometric" in {s.channel for s in screen}, allow


def test_finalize_scores_returns_its_three_values_and_the_same_response(monkeypatch):
    for allow in (None, AIR_COLUMNS):
        _allow(monkeypatch, allow)
        portions, state = _pair_portions()
        three = finalize_scores(
            portions, tenant_id=TENANT, greenhouse_id=GH_ID, imputed_channels=[], state=state
        )
        four = _finalize_with_screen()
        assert len(three) == 3
        assert len(four) == 4
        assert three[0] == four[0]
        assert three[1] == four[1]
        assert three[2] == four[2]
        assert three[0].high_anomalies  # a non-empty response is compared
