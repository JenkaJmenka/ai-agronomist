"""Site detection runner and the site context (ADR-048 D1, D2, D4; task CTX-4).

The runner reads the scope's STORED ``operational_config`` row on every run
(never the store's merged code defaults), builds a ``SiteContext`` and passes
it to the detectors that declare ``accepts_site_context = True``; it loads the
``context_channels`` of a ``Bound`` without letting them count for clean weeks;
it selects clean weeks per season; it recalibrates when a detector's context
signature changes; and it writes ``shadow_only`` episodes in shadow mode.

Fake detectors here are this file's own; nothing is imported from the private
helpers of ``test_site_detection_runner.py``.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from typing import Any, Optional

import numpy as np
import pandas as pd
from sqlalchemy import select

from src.api.services.site_detection_data import select_clean_weeks
from src.api.services.site_detection_runner import calibrate_site_detectors, run_site_detectors
from src.config import DEFAULT_SEASON_MAP, SITE_DETECTOR_ALERTING_ENABLED
from src.db.models import (
    AnomalyEpisodeRecord,
    OperationalConfig,
    RawReading,
    SiteChannel,
    SiteDetector,
    SiteDetectorEpisode,
)
from src.models.operational_config_store import get_operational_config_store
from src.models.site_detection.contracts import Bound, ChannelBinding, Episode, SiteContext

UTC = dt.timezone.utc
TENANT, GH, GH2 = "t_ctx", "gh_ctx", "gh_ctx_2"
WEEK = dt.timedelta(days=7)
HOUR = dt.timedelta(hours=1)
W0 = dt.datetime(2026, 3, 2, tzinfo=UTC)  # a Monday
W = [W0 + i * WEEK for i in range(12)]
# Inside week 6: the clean-week candidates of a 6-week seed are weeks 0..5.
SPAN_START = W[6] + dt.timedelta(days=2)
SPAN_END = W[6] + dt.timedelta(days=3)
T_EP = SPAN_START + 4 * HOUR

DAY_WINDOW = {"start_hour": 5, "end_hour": 21}
SEASON_MAP_AB = {str(m): ("a" if m in (3, 4, 5, 6, 7, 8) else "b") for m in range(1, 13)}
SETPOINTS = {"humidity": {"day": [60.0, 85.0], "night": None}}

# Per-season data: 12 clean summer weeks and 5 clean winter weeks (Mondays).
SUMMER = [dt.datetime(2026, 6, 1, tzinfo=UTC) + i * WEEK for i in range(12)]
WINTER = [dt.datetime(2026, 11, 9, tzinfo=UTC) + i * WEEK for i in range(5)]
UNTIL_JAN = dt.datetime(2027, 1, 11, tzinfo=UTC)


# --------------------------------------------------------------------------- #
# fake detectors
# --------------------------------------------------------------------------- #


class AcceptingFake:
    """Accepts the site context; records contexts, calibration weeks and frame columns."""

    accepts_site_context = True

    def __init__(
        self,
        detector_id: str = "ctx_fake",
        *,
        context_channels: tuple[str, ...] = (),
        channel: str = "a",
        episodes: Any = None,
        signature: Any = None,
        per_season: bool = False,
    ) -> None:
        self.detector_id = detector_id
        self.calibrates_per_season = per_season
        self.lookback_hours = 6.0
        self._channel = channel
        self._context_channels = context_channels
        self._episodes = episodes or (lambda bound, frame, params: [])
        self._signature = signature
        self.contexts: list[Optional[SiteContext]] = []
        self.cal_weeks: list[frozenset] = []
        self.cal_columns: list[tuple[str, ...]] = []
        self.det_columns: list[tuple[str, ...]] = []
        self.det_frames: list[pd.DataFrame] = []

    def plan(self, bindings):
        return [Bound(self._channel, (self._channel,), context_channels=self._context_channels)]

    def context_signature(self, bound, context):
        if self._signature is None:
            return None
        return self._signature(context)

    def calibrate(self, bound, clean_frames_by_week, context=None):
        self.contexts.append(context)
        self.cal_weeks.append(frozenset(clean_frames_by_week))
        for frame in clean_frames_by_week.values():
            self.cal_columns.append(tuple(frame.columns))
        params: dict[str, Any] = {"weeks": len(clean_frames_by_week)}
        sig = self.context_signature(bound, context)
        if sig is not None:
            params["site_context_signature"] = sig
        return params

    def detect(self, bound, frame, params):
        self.det_columns.append(tuple(frame.columns))
        self.det_frames.append(frame)
        return self._episodes(bound, frame, params)


class PlainFake:
    """No ``accepts_site_context``: a two-argument calibrate (a third raises TypeError)."""

    def __init__(self, detector_id: str = "plain_fake", channel: str = "a") -> None:
        self.detector_id = detector_id
        self.lookback_hours = 6.0
        self._channel = channel
        self.cal_weeks: list[frozenset] = []

    def plan(self, bindings):
        return [Bound(self._channel, (self._channel,))]

    def calibrate(self, bound, clean_frames_by_week):
        self.cal_weeks.append(frozenset(clean_frames_by_week))
        return {"weeks": len(clean_frames_by_week)}

    def detect(self, bound, frame, params):
        return []


def _episode(bound, ts: dt.datetime, *, shadow_only: bool) -> Episode:
    return Episode(
        channel=bound.channels[0],
        channels=tuple(bound.channels),
        onset=pd.Timestamp(ts),
        detected=pd.Timestamp(ts),
        end=pd.Timestamp(ts + HOUR),
        ongoing=False,
        evidence={"n": 1},
        shadow_only=shadow_only,
    )


# --------------------------------------------------------------------------- #
# seeding and reading
# --------------------------------------------------------------------------- #


def _hourly_rows(gh: str, start: dt.datetime, n_hours: int, data_fn) -> list[RawReading]:
    return [
        RawReading(
            tenant_id=TENANT,
            greenhouse_id=gh,
            timestamp=start + i * HOUR,
            source="csv",
            data=data_fn(start + i * HOUR, i),
        )
        for i in range(n_hours)
    ]


def _plain_data(ts: dt.datetime, i: int) -> dict:
    return {"a": 20 + math.sin(i / 10)}


async def _seed_weeks(db, week_starts, *, gh: str = GH, data_fn=_plain_data) -> None:
    for ws in week_starts:
        db.add_all(_hourly_rows(gh, ws, 168, data_fn))
    await db.commit()


async def _seed_inventory(db, rows: list[tuple[str, str, str, str, str]], gh: str = GH) -> None:
    """``rows``: (channel_key, role, quantity, unit, location)."""
    for key, role, quantity, unit, location in rows:
        db.add(
            SiteChannel(
                tenant_id=TENANT,
                greenhouse_id=gh,
                channel_key=key,
                role=role,
                quantity=quantity,
                unit=unit,
                location=location,
                status="measured",
            )
        )
    await db.commit()


async def _store_config(db, config: dict, gh: str = GH) -> None:
    existing = (
        await db.execute(
            select(OperationalConfig).where(
                OperationalConfig.tenant_id == TENANT, OperationalConfig.greenhouse_id == gh
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(OperationalConfig(tenant_id=TENANT, greenhouse_id=gh, config_json=config))
    else:
        existing.config_json = config
    await db.commit()


async def _row(db, det: str, key: str, gh: str = GH) -> Optional[SiteDetector]:
    return (
        await db.execute(
            select(SiteDetector)
            .where(
                SiteDetector.tenant_id == TENANT,
                SiteDetector.greenhouse_id == gh,
                SiteDetector.detector_id == det,
                SiteDetector.binding_key == key,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _calibrate(db, detectors, *, gh: str = GH, until: dt.datetime = SPAN_END) -> None:
    await calibrate_site_detectors(
        db, tenant_id=TENANT, greenhouse_id=gh, until=until, detectors=detectors, raise_on_error=True
    )


async def _run(db, detectors, *, gh: str = GH, **kw) -> int:
    kw.setdefault("span_start", SPAN_START)
    kw.setdefault("span_end", SPAN_END)
    kw.setdefault("trigger", "upload")
    kw.setdefault("raise_on_error", True)
    return await run_site_detectors(db, tenant_id=TENANT, greenhouse_id=gh, detectors=detectors, **kw)


A_INVENTORY = [("a", "indoor_sensor", "air_temperature", "°C", "house")]


def _a_binding() -> ChannelBinding:
    return ChannelBinding(
        channel_key="a", role="indoor_sensor", quantity="air_temperature", unit="°C", location="house",
        status="measured",
    )


# --------------------------------------------------------------------------- #
# the context
# --------------------------------------------------------------------------- #


async def test_context_goes_only_to_detectors_that_accept_it(db_session):
    await _seed_weeks(db_session, W[:6])
    await _seed_inventory(db_session, A_INVENTORY)
    accepting = AcceptingFake()
    plain = PlainFake()
    assert not hasattr(plain, "accepts_site_context")
    await _calibrate(db_session, [accepting, plain])

    assert len(accepting.contexts) == 1 + 6  # full calibration + one fold per week
    assert all(isinstance(c, SiteContext) for c in accepting.contexts)
    assert len(plain.cal_weeks) == 1 + 6
    plain_row = await _row(db_session, "plain_fake", "a")
    assert plain_row is not None and plain_row.params == {"weeks": 6}
    assert (await _row(db_session, "ctx_fake", "a")).params == {"weeks": 6}


async def test_stored_config_reaches_the_detector(db_session):
    await _seed_weeks(db_session, W[:6])
    await _seed_inventory(db_session, A_INVENTORY)
    await _store_config(
        db_session,
        {"crop": "tomato", "day_window": DAY_WINDOW, "season_map": SEASON_MAP_AB, "setpoints": SETPOINTS},
    )
    det = AcceptingFake()
    await _calibrate(db_session, [det])

    assert det.contexts, "calibrate was not called"
    assert det.contexts[0] == SiteContext(
        day_window=DAY_WINDOW,
        season_map=SEASON_MAP_AB,
        setpoints=SETPOINTS,
        bindings=(_a_binding(),),
    )
    assert all(c == det.contexts[0] for c in det.contexts)


async def test_no_stored_row_gives_an_empty_context_not_the_code_defaults(db_session):
    await _seed_weeks(db_session, W[:6])
    await _seed_inventory(db_session, A_INVENTORY)
    # The store fills in code defaults for a scope without a row ...
    assert get_operational_config_store().get(TENANT, GH).get("day_window") is not None
    det = AcceptingFake()
    await _calibrate(db_session, [det])

    # ... the runner does not.
    ctx = det.contexts[0]
    assert ctx.day_window is None
    assert ctx.season_map is None
    assert ctx.setpoints is None
    assert ctx.bindings == (_a_binding(),)


async def test_malformed_part_falls_back_alone(db_session):
    await _seed_weeks(db_session, W[:6])
    await _seed_inventory(db_session, A_INVENTORY)
    await _store_config(
        db_session, {"day_window": {"start_hour": 7, "end_hour": 7}, "season_map": SEASON_MAP_AB}
    )
    det = AcceptingFake()
    await _calibrate(db_session, [det])

    ctx = det.contexts[0]
    assert ctx.day_window is None
    assert ctx.season_map == SEASON_MAP_AB


# --------------------------------------------------------------------------- #
# context channels
# --------------------------------------------------------------------------- #


async def test_context_channels_are_loaded_but_do_not_count_for_clean_weeks(db_session):
    # 'a' every hour of weeks 0..7; 'lux' only in the even weeks.
    def data(ts: dt.datetime, i: int) -> dict:
        week = int((ts - W0) / WEEK)
        out = {"a": 20 + math.sin(i / 10)}
        if week % 2 == 0:
            out["lux"] = 100.0 + (i % 24)
        return out

    db_session.add_all(_hourly_rows(GH, W0, 9 * 168, data))
    await db_session.commit()
    await _seed_inventory(
        db_session, A_INVENTORY + [("lux", "exogenous_weather", "global_radiation", "W/m²", "")]
    )
    with_ctx = AcceptingFake("with_lux", context_channels=("lux",))
    without = AcceptingFake("without_lux")
    span_start = W[8] + dt.timedelta(days=2)
    span_end = W[8] + dt.timedelta(days=3)
    await _run(db_session, [with_ctx, without], span_start=span_start, span_end=span_end)

    # The same clean weeks as without the context channel: all 8 weeks.
    assert with_ctx.cal_weeks[0] == without.cal_weeks[0]
    assert with_ctx.cal_weeks[0] == frozenset(pd.Timestamp(W[i]) for i in range(8))
    # Every calibration frame and every detection frame holds 'a' and 'lux'.
    assert with_ctx.cal_columns and all(cols == ("a", "lux") for cols in with_ctx.cal_columns)
    assert with_ctx.det_columns and all(cols == ("a", "lux") for cols in with_ctx.det_columns)
    run_frame = with_ctx.det_frames[-1]
    assert run_frame.index.max() == pd.Timestamp(span_end)
    assert np.isfinite(run_frame["lux"].to_numpy()).any()  # week 8 is even: lux present
    assert all(cols == ("a",) for cols in without.det_columns)

    row = await _row(db_session, "with_lux", "a")
    assert row.channels == ["a"]


# --------------------------------------------------------------------------- #
# shadow_only episodes
# --------------------------------------------------------------------------- #


async def test_shadow_only_episode_is_never_an_alert(db_session, monkeypatch):
    monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, "ctx_fake", True)
    await _seed_weeks(db_session, W[:7])
    await _seed_inventory(db_session, A_INVENTORY)

    def eps(bound, frame, params):
        # Nothing on a clean week (budget met); two episodes on the run frame.
        if len(frame) == 0 or not frame.index.min() <= T_EP <= frame.index.max():
            return []
        return [
            _episode(bound, T_EP, shadow_only=True),
            _episode(bound, T_EP + 2 * HOUR, shadow_only=False),
        ]

    det = AcceptingFake(episodes=eps)
    written = await _run(db_session, [det])
    await db_session.commit()

    assert (await _row(db_session, "ctx_fake", "a")).state == "alerting"
    assert written == 2
    rows = (
        await db_session.execute(
            select(SiteDetectorEpisode.onset_ts, SiteDetectorEpisode.mode)
            .where(SiteDetectorEpisode.tenant_id == TENANT, SiteDetectorEpisode.detector_id == "ctx_fake")
            .order_by(SiteDetectorEpisode.onset_ts)
        )
    ).all()
    assert [mode for _, mode in rows] == ["shadow", "alert"]
    alerts = (
        await db_session.execute(
            select(AnomalyEpisodeRecord.onset_ts).where(
                AnomalyEpisodeRecord.tenant_id == TENANT, AnomalyEpisodeRecord.detector == "ctx_fake"
            )
        )
    ).all()
    assert len(alerts) == 1
    onset = alerts[0][0]
    onset = onset.replace(tzinfo=UTC) if onset.tzinfo is None else onset.astimezone(UTC)
    assert onset == T_EP + 2 * HOUR


# --------------------------------------------------------------------------- #
# clean weeks per season
# --------------------------------------------------------------------------- #


async def test_clean_weeks_are_selected_per_season(db_session):
    for gh in (GH, GH2):
        await _seed_weeks(db_session, SUMMER + WINTER, gh=gh)
        await _seed_inventory(db_session, A_INVENTORY, gh=gh)
    await _store_config(db_session, {"season_map": dict(DEFAULT_SEASON_MAP)}, gh=GH)

    with_map = AcceptingFake(per_season=True)
    await _calibrate(db_session, [with_map], gh=GH, until=UNTIL_JAN)
    assert with_map.cal_weeks[0] == frozenset(pd.Timestamp(w) for w in WINTER + SUMMER[-8:])
    assert (await _row(db_session, "ctx_fake", "a")).clean_weeks_used == 13

    no_config = AcceptingFake()
    await _calibrate(db_session, [no_config], gh=GH2, until=UNTIL_JAN)
    assert no_config.cal_weeks[0] == frozenset(pd.Timestamp(w) for w in WINTER + SUMMER[-3:])


async def test_season_map_does_not_change_the_weeks_of_a_kind_that_does_not_calibrate_per_season(
    db_session,
):
    # ADR-048 §9.3: a stored season map, but the kind does not declare
    # calibrates_per_season: it gets the 8 newest clean weeks overall, as
    # without a map, and still receives the context with the map.
    await _seed_weeks(db_session, SUMMER + WINTER)
    await _seed_inventory(db_session, A_INVENTORY)
    await _store_config(db_session, {"season_map": dict(DEFAULT_SEASON_MAP)})

    det = AcceptingFake()
    assert det.calibrates_per_season is False
    await _calibrate(db_session, [det], until=UNTIL_JAN)

    assert det.cal_weeks[0] == frozenset(pd.Timestamp(w) for w in WINTER + SUMMER[-3:])
    assert (await _row(db_session, "ctx_fake", "a")).clean_weeks_used == 8
    assert det.contexts, "calibrate was not called"
    assert isinstance(det.contexts[0], SiteContext)
    assert det.contexts[0].season_map == dict(DEFAULT_SEASON_MAP)
    assert all(c == det.contexts[0] for c in det.contexts)


async def test_select_clean_weeks_week_filter(db_session):
    await _seed_weeks(db_session, SUMMER)

    def july(ws: dt.datetime, we: dt.datetime) -> bool:
        return ws.month == 7

    kw = dict(tenant_id=TENANT, greenhouse_id=GH, channel_keys=["a"], until=UNTIL_JAN, max_weeks=3)
    filtered = await select_clean_weeks(db_session, week_filter=july, **kw)
    assert filtered, "no July week selected"
    assert len(filtered) <= 3
    assert all(ws.month == 7 for ws, _ in filtered)
    # Without the max_weeks cap every July week of the seed is there.
    all_july = await select_clean_weeks(db_session, week_filter=july, **{**kw, "max_weeks": 20})
    assert sorted(ws for ws, _ in all_july) == [w for w in SUMMER if w.month == 7]

    assert await select_clean_weeks(db_session, week_filter=None, **kw) == await select_clean_weeks(
        db_session, **kw
    )


# --------------------------------------------------------------------------- #
# the context signature in the keep gate
# --------------------------------------------------------------------------- #


def _window_signature(context: Optional[SiteContext]) -> Optional[str]:
    if context is None or context.day_window is None:
        return None
    return json.dumps(dict(context.day_window), sort_keys=True)


async def test_changed_signature_recalibrates_without_new_clean_weeks(db_session):
    await _seed_weeks(db_session, W[:6])
    await _seed_inventory(db_session, A_INVENTORY)
    await _store_config(db_session, {"day_window": {"start_hour": 6, "end_hour": 22}})
    det = AcceptingFake(signature=_window_signature)

    await _calibrate(db_session, [det])
    first = len(det.cal_weeks)
    assert first == 1 + 6
    row = await _row(db_session, "ctx_fake", "a")
    assert row.params["site_context_signature"] == json.dumps({"end_hour": 22, "start_hour": 6})

    await _store_config(db_session, {"day_window": DAY_WINDOW})
    await _calibrate(db_session, [det])  # same rows, same until: no new clean week
    assert len(det.cal_weeks) == first + 1 + 6
    assert det.contexts[-1].day_window == DAY_WINDOW
    row = await _row(db_session, "ctx_fake", "a")
    assert row.params["site_context_signature"] == json.dumps(DAY_WINDOW, sort_keys=True)
    assert row.clean_weeks_used == 6

    await _calibrate(db_session, [det])  # nothing changed
    assert len(det.cal_weeks) == first + 1 + 6


async def test_detector_without_signature_keeps_todays_gate(db_session):
    await _seed_weeks(db_session, W[:6])
    await _seed_inventory(db_session, A_INVENTORY)
    await _store_config(db_session, {"day_window": {"start_hour": 6, "end_hour": 22}})
    det = PlainFake()

    await _calibrate(db_session, [det])
    assert len(det.cal_weeks) == 1 + 6
    await _store_config(db_session, {"day_window": DAY_WINDOW})
    await _calibrate(db_session, [det])
    assert len(det.cal_weeks) == 1 + 6  # no new clean weeks: kept, as today
    assert (await _row(db_session, "plain_fake", "a")).params == {"weeks": 6}


# --------------------------------------------------------------------------- #
# the real detectors
# --------------------------------------------------------------------------- #


REAL_START = dt.datetime(2026, 6, 1, tzinfo=UTC)
REAL_WEEKS = 10
REAL_INVENTORY = [
    ("air", "indoor_sensor", "air_temperature", "°C", "house"),
    ("canopy", "indoor_sensor", "canopy_temperature", "°C", "house"),
    ("rh", "indoor_sensor", "relative_humidity", "%", "house"),
    ("sun", "exogenous_weather", "global_radiation", "W/m²", ""),
]


def _real_rows(gh: str) -> list[RawReading]:
    rng = np.random.default_rng(48)
    n = REAL_WEEKS * 168
    hours = np.arange(n)
    diurnal = np.sin(2 * np.pi * ((hours % 24) - 6) / 24)
    air = 21.0 + 4.0 * diurnal + rng.normal(0.0, 0.3, n)
    canopy = air - 0.8 + 0.5 * diurnal + rng.normal(0.0, 0.2, n)
    rh = np.clip(75.0 - 12.0 * diurnal + rng.normal(0.0, 1.5, n), 0.0, 100.0)
    sun = np.maximum(0.0, 600.0 * diurnal) + np.abs(rng.normal(0.0, 2.0, n))
    return [
        RawReading(
            tenant_id=TENANT,
            greenhouse_id=gh,
            timestamp=REAL_START + int(i) * HOUR,
            source="csv",
            data={
                "air": round(float(air[i]), 3),
                "canopy": round(float(canopy[i]), 3),
                "rh": round(float(rh[i]), 2),
                "sun": round(float(sun[i]), 1),
            },
        )
        for i in hours
    ]


async def test_real_detectors_get_context_through_the_runner(db_session):
    for gh in (GH, GH2):
        db_session.add_all(_real_rows(gh))
        await db_session.commit()
        await _seed_inventory(db_session, REAL_INVENTORY, gh=gh)
    await _store_config(db_session, {"day_window": DAY_WINDOW, "season_map": dict(DEFAULT_SEASON_MAP)}, gh=GH)
    span_end = REAL_START + REAL_WEEKS * WEEK
    span_start = span_end - dt.timedelta(days=1)

    for gh in (GH, GH2):
        await run_site_detectors(
            db_session,
            tenant_id=TENANT,
            greenhouse_id=gh,
            span_start=span_start,
            span_end=span_end,
            trigger="upload",
            raise_on_error=True,
        )
    await db_session.commit()

    pair = await _row(db_session, "pair_air_canopy", "air|canopy")
    assert pair is not None and isinstance(pair.params, dict), pair and pair.state_reason
    assert pair.clean_weeks_used >= 8
    assert "regime" in pair.params
    assert pair.params["regime"]["day_window"] == DAY_WINDOW
    assert "seasonal" in pair.params
    assert "site_context_signature" in pair.params

    stuck = await _row(db_session, "stuck_tolerant", "rh")
    assert stuck is not None and isinstance(stuck.params, dict), stuck and stuck.state_reason
    assert stuck.clean_weeks_used >= 8
    assert stuck.params["limit_rest"]["light"]["channel"] == "sun"
    assert "dark_level" in stuck.params["limit_rest"]["light"]
    assert "site_context_signature" in stuck.params
    assert stuck.channels == ["rh"]
    assert "seasonal" not in stuck.params

    plain_pair = await _row(db_session, "pair_air_canopy", "air|canopy", gh=GH2)
    assert plain_pair is not None and isinstance(plain_pair.params, dict)
    assert "regime" not in plain_pair.params
    assert "seasonal" not in plain_pair.params
