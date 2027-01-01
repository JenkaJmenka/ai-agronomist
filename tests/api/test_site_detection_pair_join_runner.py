"""Rule MG1 of the pair kinds on the upload and timer paths (ADR-101 section 11.12; T-MG-2).

The simulated site of ``test_site_detection_agreement.py`` (stored through
``persist_readings_chunk``, classified by ``refresh_site_inventory`` and scored
by ``run_site_detectors``), built as ``test_site_detection_setpoint_kind.py``
is, with the canopy channel replaced by a closed formula: the air plus an
hour-dependent gap and a fixed high-frequency wiggle, plus a canopy offset of
3 degC on the nights (01:00 to 05:00 UTC) a test names. The residual of
``pair_air_canopy`` (canopy minus air) is then the closed formula itself.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Iterable, Optional, Sequence

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from src.api.services.site_detection_runner import run_site_detectors
from src.config import SITE_DETECTOR_ALERTING_ENABLED
from src.db.models import AnomalyEpisodeRecord, GreenhouseRegimePeriod, SiteDetectorEpisode
from src.models.site_detection.contracts import Bound
from src.models.site_detection.pair_checks import AirCanopyPairCheck
from src.models.site_detection.registry import registered_detectors
from tests.api.test_site_detection_agreement import (
    FAULT_WEEK_START,
    GH,
    KEY_CANOPY,
    KEY_T,
    TENANT,
    W0,
    EpisodeRow,
    SiteDb,
    detector_states,
    episodes,
    persist_rows,
    refresh_inventory,
    site_frame,
    span_of,
)

KIND = "pair_air_canopy"
DAY = dt.timedelta(days=1)
HOUR = dt.timedelta(hours=1)
WEEK = dt.timedelta(days=7)
NIGHT_FROM, NIGHT_HOURS = 1, 4
OFFSET = 3.0
BINDING = Bound(f"{KEY_T}|{KEY_CANOPY}", (KEY_T, KEY_CANOPY))
LOOKBACK = dt.timedelta(hours=AirCanopyPairCheck.lookback_hours)


@pytest.fixture(autouse=True)
def _detectors_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)
    monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, KIND, True)


def night(day_start: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """The offset of the night of ``day_start``: ``[day_start + 1 h, + 4 h)``."""
    lo = day_start + NIGHT_FROM * HOUR
    return lo, lo + NIGHT_HOURS * HOUR


def pair_site(night_days: Iterable[dt.datetime]) -> pd.DataFrame:
    """The simulated site with a closed-formula canopy and an offset on the nights of ``night_days``."""
    frame = site_frame()
    idx = frame.index
    i = ((idx - pd.Timestamp(W0)) / pd.Timedelta(minutes=5)).to_numpy(dtype="float64")
    hour = idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0
    gap = -1.0 + 0.8 * np.sin(2 * np.pi * (hour - 9.0) / 24.0)
    wiggle = 0.2 * np.sin(i * 2.399) + 0.15 * np.sin(i * 0.731 + 0.5) + 0.1 * np.sin(i * 5.113 + 1.3)
    offset = np.zeros(len(idx))
    for d in night_days:
        lo, hi = night(d)
        offset[(idx >= lo) & (idx < hi)] = OFFSET
    frame[KEY_CANOPY] = np.round(frame[KEY_T].to_numpy() + gap + wiggle + offset, 2)
    return frame


def fault_day(n: int) -> dt.datetime:
    return FAULT_WEEK_START + n * DAY


def only_kind() -> list[Any]:
    return [d for d in registered_detectors() if d.detector_id == KIND]


def kind_rows(rows: Sequence[EpisodeRow]) -> list[EpisodeRow]:
    return [e for e in rows if e.detector_id == KIND]


async def _linked(db: Any) -> tuple[list[tuple[str, Optional[str]]], int]:
    """((episode id, anomaly_episode_id) of the kind's rows, anomaly_episodes rows of the kind)."""
    rows = (
        await db.execute(
            select(SiteDetectorEpisode.id, SiteDetectorEpisode.anomaly_episode_id).where(
                SiteDetectorEpisode.detector_id == KIND
            )
        )
    ).all()
    anomaly = (await db.execute(select(AnomalyEpisodeRecord.id).where(AnomalyEpisodeRecord.detector == KIND))).all()
    return [(r[0], r[1]) for r in rows], len(anomaly)


async def run_spans(
    frame: pd.DataFrame,
    spans: Sequence[tuple[dt.datetime, dt.datetime]],
    *,
    detectors: Optional[list[Any]],
    trigger: str,
    marks: Sequence[tuple[str, dt.date, Optional[dt.date]]] = (),
) -> dict[str, Any]:
    """Store ``frame``, mark ``marks``, then run_site_detectors over each span; the rows after each run."""
    site = SiteDb()
    await site.__aenter__()
    try:
        async with site.factory() as db:
            await persist_rows(db, frame)
            await refresh_inventory(db, span_of(frame))
            for kind, start, end in marks:
                db.add(GreenhouseRegimePeriod(tenant_id=TENANT, greenhouse_id=GH, kind=kind, start_date=start, end_date=end))
            await db.commit()
        after: list[list[EpisodeRow]] = []
        for start, end in spans:
            async with site.factory() as db:
                await run_site_detectors(
                    db, tenant_id=TENANT, greenhouse_id=GH, span_start=start, span_end=end,
                    trigger=trigger, detectors=detectors, raise_on_error=True,
                )
                await db.commit()
            async with site.factory() as db:
                after.append(await episodes(db))
        async with site.factory() as db:
            return {"after": after, "states": await detector_states(db), "linked": await _linked(db)}
    finally:
        await site.__aexit__()


async def upload(frame: pd.DataFrame, **kw: Any) -> dict[str, Any]:
    return await run_spans(frame, [span_of(frame)], trigger="upload", **kw)


_CACHE: dict[str, Any] = {}


async def cached(name: str, make: Any) -> Any:
    if name not in _CACHE:
        _CACHE[name] = await make()
    return _CACHE[name]


WEEK_NIGHTS = [fault_day(n) for n in range(7)]


def week_upload() -> Any:
    return upload(pair_site(WEEK_NIGHTS), detectors=None)


def pieces_of(frame: pd.DataFrame, params: Any, span: tuple[dt.datetime, dt.datetime]) -> list[Any]:
    """Today's pieces (``_detect_one``) of the kind on the frame the runner reads for ``span``."""
    f = frame.loc[(frame.index >= span[0] - LOOKBACK) & (frame.index <= span[1]), [KEY_T, KEY_CANOPY]]
    return AirCanopyPairCheck()._detect_one(BINDING, f, params)


# --------------------------------------------------------------------------- #
# tests
# --------------------------------------------------------------------------- #


async def test_an_upload_with_a_week_of_nightly_offsets_stores_one_pair_row() -> None:
    result = await cached("week", week_upload)
    rows = kind_rows(result["after"][-1])
    assert len(rows) == 1, [(r.onset, r.end) for r in rows]
    (row,) = rows
    first, last = night(WEEK_NIGHTS[0]), night(WEEK_NIGHTS[-1])
    assert first[0] - HOUR <= row.onset <= first[0]
    assert row.end is not None and last[0] < row.end <= last[1] + HOUR
    assert row.evidence["pieces"] == len(WEEK_NIGHTS)


async def test_an_alerting_binding_writes_one_alert_row_for_the_joined_episode() -> None:
    result = await cached("week", week_upload)
    state = result["states"][(KIND, BINDING.binding_key)]
    assert (state.state, state.state_reason) == ("alerting", None), (state.state_reason, state.budget)
    (row,) = kind_rows(result["after"][-1])
    assert row.mode == "alert"
    links, anomaly_rows = result["linked"]
    assert links == [(row.id, links[0][1])] and links[0][1] is not None
    assert anomaly_rows == 1


async def test_two_runs_over_two_nights_keep_one_row() -> None:
    frame = pair_site([fault_day(2), fault_day(3)])
    cut = fault_day(2) + 12 * HOUR
    assert cut - LOOKBACK > night(fault_day(2))[1]
    start, end = span_of(frame)
    result = await run_spans(frame, [(start, cut), (cut, end)], detectors=only_kind(), trigger="timer")
    first, second = (kind_rows(rows) for rows in result["after"])
    assert len(first) == 1, [(r.onset, r.end) for r in first]
    assert len(second) == 1, [(r.onset, r.end) for r in second]
    (row,) = second
    assert row.id == first[0].id and row.onset == first[0].onset
    assert night(fault_day(3))[0] < row.end <= night(fault_day(3))[1] + HOUR
    covers = (row.end - row.onset) / HOUR
    assert row.evidence["duration_hours"] == pytest.approx(covers)
    assert row.evidence["duration_hours"] > 24.0


async def test_a_night_more_than_a_cycle_later_is_a_second_row() -> None:
    frame = pair_site([fault_day(2), fault_day(4)])
    cut = fault_day(2) + 12 * HOUR
    start, end = span_of(frame)
    one_run = await upload(frame, detectors=only_kind())
    two_runs = await run_spans(frame, [(start, cut), (cut, end)], detectors=only_kind(), trigger="timer")
    for rows in (kind_rows(one_run["after"][-1]), kind_rows(two_runs["after"][-1])):
        assert len(rows) == 2, [(r.onset, r.end) for r in rows]
        assert [r.onset.date() for r in rows] == [fault_day(2).date(), fault_day(4).date()]
        assert all("pieces" not in r.evidence for r in rows)


async def test_the_out_of_fold_week_counts_count_joined_rows() -> None:
    noisy_week = W0 + 2 * WEEK
    frame = pair_site([noisy_week + 2 * DAY, noisy_week + 3 * DAY])
    result = await upload(frame, detectors=only_kind())
    state = result["states"][(KIND, BINDING.binding_key)]
    week_counts = state.budget["week_counts"]
    key = noisy_week.isoformat()
    assert key in week_counts, list(week_counts)
    assert week_counts[key] == 1
    assert all(v == 0 for k, v in week_counts.items() if k != key), week_counts


async def test_pieces_after_a_marked_period_are_kept_when_the_chain_began_inside_it() -> None:
    nights = [fault_day(n) for n in range(1, 6)]
    frame = pair_site(nights)
    # Marked empty for fault days 0 to 2 (whole UTC days, end inclusive): it ends at the start of day 3.
    period_end = fault_day(3)
    marks = [("empty", fault_day(0).date(), fault_day(2).date())]
    span = span_of(frame)
    result = await upload(frame, detectors=only_kind(), marks=marks)
    rows = kind_rows(result["after"][-1])
    params = result["states"][(KIND, BINDING.binding_key)].params
    pieces = pieces_of(frame, params, span)
    inside = [p for p in pieces if fault_day(0) <= p.onset < period_end]
    after = [p for p in pieces if p.onset >= period_end]
    assert len(inside) == 2 and len(after) == 3, [(p.onset, p.end) for p in pieces]
    # On origin/main the pieces inside are not written and each piece after is: here one row holds the pieces after.
    assert len(rows) == 1, [(r.onset, r.end) for r in rows]
    (row,) = rows
    assert row.onset == after[0].onset.to_pydatetime()
    assert row.end == after[-1].end.to_pydatetime()
    assert row.evidence["pieces"] == len(after)
    assert not any(fault_day(0) <= r.onset < period_end for r in rows)
