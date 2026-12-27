"""The kind ``setpoint_not_reached`` on the upload and timer paths (ADR-101 section 11.8.9; T-SP-2).

The simulated site of ``test_site_detection_agreement.py`` (stored through
``persist_readings_chunk``, classified by ``refresh_site_inventory`` and scored
by ``run_site_detectors``), with one more column: a heating setpoint channel
(classified as role ``setpoint``, quantity ``heating_temperature_setpoint``)
that is far below the air in the clean weeks and is raised above it for three
days of the fault week (a shortfall of several days). The humidity is also held
for a day across ``CUT`` (the start of the second run's span), so another kind
has an episode that crosses it. The alerting switches are as shipped.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Optional, Sequence

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from src.api.services.site_detection_runner import run_site_detectors
from src.db.models import AnomalyEpisodeRecord, SiteDetectorEpisode
from src.models.site_detection.registry import registered_detectors
from tests.api.test_site_detection_agreement import (
    FAULT_WEEK_START,
    GH,
    KEY_RH,
    KEY_T,
    TENANT,
    EpisodeRow,
    SiteDb,
    detector_states,
    episodes,
    persist_rows,
    refresh_inventory,
    site_frame,
    span_of,
)

KIND = "setpoint_not_reached"
KEY_SP = "calculated_heating_temp"
DAY = dt.timedelta(days=1)
HOUR = dt.timedelta(hours=1)
# The shortfall: the setpoint 27 degC against an air of about 20 degC.
SHORTFALL = (FAULT_WEEK_START + 2 * DAY, FAULT_WEEK_START + 5 * DAY)
SETPOINT_LOW, SETPOINT_HIGH = 15.0, 27.0
# The start of the second run's span: inside the shortfall.
CUT = FAULT_WEEK_START + 4 * DAY + 18 * HOUR
# The humidity is held over [CUT - 20 h, CUT + 4 h).
RH_HOLD = (CUT - 20 * HOUR, CUT + 4 * HOUR)


@pytest.fixture(autouse=True)
def _detectors_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


def setpoint_site() -> pd.DataFrame:
    """The simulated site with a heating setpoint channel and the humidity held across ``CUT``."""
    frame = site_frame()
    idx = frame.index
    frame[KEY_SP] = np.where((idx >= SHORTFALL[0]) & (idx < SHORTFALL[1]), SETPOINT_HIGH, SETPOINT_LOW)
    held = (idx >= RH_HOLD[0]) & (idx < RH_HOLD[1])
    frame.loc[held, KEY_RH] = float(frame.loc[idx < RH_HOLD[0], KEY_RH].iloc[-1])
    return frame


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


async def upload(frame: pd.DataFrame, detectors: Optional[list[Any]]) -> dict[str, Any]:
    """What a persisted upload does for the site detectors (store, refresh inventory, run, trigger 'upload')."""
    site = SiteDb()
    await site.__aenter__()
    try:
        async with site.factory() as db:
            await persist_rows(db, frame)
            span = span_of(frame)
            await refresh_inventory(db, span)
            await run_site_detectors(
                db, tenant_id=TENANT, greenhouse_id=GH, span_start=span[0], span_end=span[1],
                trigger="upload", detectors=detectors, raise_on_error=True,
            )
            await db.commit()
        async with site.factory() as db:
            return {
                "episodes": await episodes(db),
                "states": await detector_states(db),
                "links": await _linked_anomaly_rows(db),
            }
    finally:
        await site.__aexit__()


async def two_runs(frame: pd.DataFrame, detectors: list[Any]) -> dict[str, Any]:
    """Stored rows, then run_site_detectors over [first row, CUT] and over [CUT, last row]."""
    site = SiteDb()
    await site.__aenter__()
    try:
        async with site.factory() as db:
            await persist_rows(db, frame)
            span = span_of(frame)
            await refresh_inventory(db, span)
        after: list[list[EpisodeRow]] = []
        for start, end in ((span[0], CUT), (CUT, span[1])):
            async with site.factory() as db:
                await run_site_detectors(
                    db, tenant_id=TENANT, greenhouse_id=GH, span_start=start, span_end=end,
                    trigger="timer", detectors=detectors, raise_on_error=True,
                )
                await db.commit()
            async with site.factory() as db:
                after.append(await episodes(db))
        return {"after": after}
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


async def test_an_upload_with_a_setpoint_channel_stores_shadow_rows_only() -> None:
    result = await upload(setpoint_site(), None)
    state = result["states"][(KIND, KEY_T)]
    assert state.state == "shadow" and state.state_reason == "shadow: alerting not enabled"
    assert state.channels == [KEY_T]
    mine = [e for e in result["episodes"] if e.detector_id == KIND]
    assert mine, "the kind found no episode in the shortfall"
    assert {e.mode for e in mine} == {"shadow"}
    assert {e.channel for e in mine} == {KEY_T}
    assert any(SHORTFALL[0] <= e.onset < SHORTFALL[1] for e in mine)
    assert result["links"] == (0, 0)


async def test_rows_of_the_other_kinds_are_equal_with_and_without_the_new_kind() -> None:
    frame = setpoint_site()
    with_kind = await upload(frame, None)
    without = await upload(frame, without_kind())
    assert any(e.detector_id == KIND for e in with_kind["episodes"])
    assert not any(e.detector_id == KIND for e in without["episodes"])
    assert row_view(with_kind["episodes"]) == row_view(without["episodes"])
    assert row_view(with_kind["episodes"]), "no other kind wrote a row: nothing is compared"
    assert state_view(with_kind["states"]) == state_view(without["states"])


async def test_two_runs_over_one_shortfall_keep_one_row() -> None:
    result = await cached("with", lambda: two_runs(setpoint_site(), list(registered_detectors())))
    first, second = ([e for e in rows if e.detector_id == KIND] for rows in result["after"])
    assert len(first) == 1
    assert first[0].ongoing is True and first[0].end is None
    # The second run's frame starts two windows before CUT: the stored onset is
    # earlier than anything that run reads, so only the continuation keeps it.
    assert first[0].onset < CUT - 48 * HOUR
    assert len(second) == 1
    (row,) = second
    assert row.onset == first[0].onset
    assert row.id == first[0].id
    assert row.end is not None and row.end > CUT and row.ongoing is False
    assert row.mode == "shadow"


async def test_a_later_run_gives_the_other_kinds_the_same_rows_with_and_without_the_new_kind() -> None:
    frame = setpoint_site()
    assert frame.index.min() <= CUT - 48 * HOUR
    with_kind = await cached("with", lambda: two_runs(frame, list(registered_detectors())))
    without = await cached("without", lambda: two_runs(frame, without_kind()))
    final_with, final_without = with_kind["after"][-1], without["after"][-1]
    # The input gives another kind an episode that crosses the second span_start.
    crossing = [
        e for e in final_without
        if e.detector_id != KIND and e.onset < CUT and (e.end is None or e.end >= CUT)
    ]
    assert crossing, "no other kind has an episode across CUT: the test cannot see a wider frame"
    assert any(e.detector_id == KIND for e in final_with)
    assert row_view(final_with) == row_view(final_without)
