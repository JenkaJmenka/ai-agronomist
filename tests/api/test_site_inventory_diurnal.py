"""Daily-cycle metrics in the site inventory (ADR-041 §4, task F2-4)."""

from __future__ import annotations

import datetime as dt
import json
import math
from typing import Any, Callable

import pytest

from src.api.services.site_inventory import (
    DIURNAL_KEYS,
    compute_channel_metrics,
    hourly_profile,
    list_site_channels,
    refresh_site_inventory,
)
from src.db.models import RawReading, SiteChannel
from src.vendors.channel_roles import declare_interim

T0 = dt.datetime(2026, 3, 1, tzinfo=dt.timezone.utc)
STEP = dt.timedelta(minutes=5)
TENANT, GH = "t1", "gh1"
PER_DAY = 288  # 5-min samples per day
FOUR_DAYS = 4 * PER_DAY
ADR_KEYS = set(DIURNAL_KEYS)
FIVE_VALUES = (
    "diurnal_amplitude",
    "diurnal_peak_hour_utc",
    "diurnal_corr_light",
    "diurnal_corr_outdoor_temp",
    "diurnal_computed_to",
)


@pytest.fixture(autouse=True)
def _enabled(monkeypatch):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


def _rows(
    n: int,
    make: Callable[[int], dict[str, Any]],
    *,
    start: dt.datetime = T0,
    source: str | None = "csv",
) -> list[RawReading]:
    return [
        RawReading(
            tenant_id=TENANT,
            greenhouse_id=GH,
            timestamp=start + i * STEP,
            source=source,
            data=make(i),
        )
        for i in range(n)
    ]


def _hour(i: int) -> float:
    """Fractional UTC hour of sample i (T0 is midnight UTC)."""
    return ((T0 + i * STEP).hour * 60 + (T0 + i * STEP).minute) / 60.0


def _sine13(i: int) -> float:
    """Daily sine with its maximum at 13:00 UTC."""
    return 20.0 + 5.0 * math.cos(2 * math.pi * (_hour(i) - 13.0) / 24.0)


def _daylight(i: int) -> float:
    """Daytime curve: zero at night, peak at 12:00 UTC."""
    return max(0.0, 800.0 * math.sin(math.pi * (_hour(i) - 6.0) / 12.0))


def _five_channels(i: int) -> dict[str, Any]:
    light = _daylight(i)
    return {
        "light": light,
        "outdoor_temp": 8.0 + 6.0 * math.cos(2 * math.pi * (_hour(i) - 14.0) / 24.0),
        "temperature": 18.0 + 0.01 * light,  # in phase with light
        "humidity": 90.0 - 0.02 * light,  # anti-phase
        "co2": 400.0,  # constant
    }


async def _refresh(db, start, n, trigger="upload"):
    return await refresh_site_inventory(
        db,
        tenant_id=TENANT,
        greenhouse_id=GH,
        span_start=start,
        span_end=start + (n - 1) * STEP,
        trigger=trigger,
    )


async def _channels(db) -> dict[str, SiteChannel]:
    return {
        c.channel_key: c
        for c in await list_site_channels(db, tenant_id=TENANT, greenhouse_id=GH)
    }


# --------------------------------------------------------------------------- #


async def test_profile_metrics_on_four_days(db_session):
    db_session.add_all(_rows(FOUR_DAYS, lambda i: {"temperature": _sine13(i)}))
    await db_session.flush()
    await _refresh(db_session, T0, FOUR_DAYS)
    m = (await _channels(db_session))["temperature"].metrics

    ts = [T0 + i * STEP for i in range(FOUR_DAYS)]
    profile = hourly_profile(ts, [_sine13(i) for i in range(FOUR_DAYS)])
    defined = [v for v in profile if v is not None]

    assert m["diurnal_hours_covered"] == 24
    assert m["diurnal_peak_hour_utc"] == 13
    assert len(defined) == 24
    assert m["diurnal_amplitude"] == pytest.approx(max(defined) - min(defined))
    assert m["diurnal_amplitude"] > 5.0  # a real cycle, not a flat profile
    assert m["diurnal_computed_to"] == m["span_end"]


async def test_correlations_with_references(db_session):
    # precondition: declare_interim makes outdoor_temp the outdoor-T reference
    (d,) = declare_interim(["outdoor_temp"])
    assert (d.role, d.quantity) == ("exogenous_weather", "air_temperature")
    (dl,) = declare_interim(["light"])
    assert (dl.role, dl.quantity) == ("exogenous_weather", "global_radiation")

    db_session.add_all(_rows(FOUR_DAYS, _five_channels))
    await db_session.flush()
    await _refresh(db_session, T0, FOUR_DAYS)
    ch = await _channels(db_session)

    assert ch["temperature"].metrics["diurnal_corr_light"] > 0.9
    assert ch["humidity"].metrics["diurnal_corr_light"] < -0.9
    assert ch["co2"].metrics["diurnal_corr_light"] is None
    assert ch["co2"].metrics["diurnal_corr_outdoor_temp"] is None
    assert ch["light"].metrics["diurnal_corr_light"] is None
    assert ch["outdoor_temp"].metrics["diurnal_corr_outdoor_temp"] is None
    # each reference still correlates with the other one
    assert ch["light"].metrics["diurnal_corr_outdoor_temp"] is not None
    assert ch["outdoor_temp"].metrics["diurnal_corr_light"] is not None
    assert ch["temperature"].metrics["diurnal_corr_outdoor_temp"] > 0.5


async def test_short_span_gives_none(db_session):
    n = 2 * PER_DAY  # 48 h: every hour covered, span too short
    db_session.add_all(_rows(n, _five_channels))
    await db_session.flush()
    await _refresh(db_session, T0, n)
    ch = await _channels(db_session)

    for key in ("temperature", "humidity", "light"):
        m = ch[key].metrics
        assert m["span_hours"] >= 24.0
        assert m["diurnal_hours_covered"] == 24
        for k in FIVE_VALUES:
            assert m[k] is None, (key, k, m[k])


async def test_daily_refresh_keeps_previous_values(db_session):
    db_session.add_all(_rows(FOUR_DAYS, _five_channels))
    await db_session.flush()
    await _refresh(db_session, T0, FOUR_DAYS)
    before = {
        k: {d: c.metrics[d] for d in DIURNAL_KEYS}
        for k, c in (await _channels(db_session)).items()
    }
    assert before["temperature"]["diurnal_computed_to"] is not None

    n_daily = 26 * 12  # last 26 h of the uploaded data
    start = T0 + (FOUR_DAYS - n_daily) * STEP
    await _refresh(db_session, start, n_daily, trigger="daily")
    ch = await _channels(db_session)

    for key in ("temperature", "humidity", "light", "outdoor_temp"):
        m = ch[key].metrics
        assert {d: m[d] for d in DIURNAL_KEYS} == before[key], key
        assert m["diurnal_computed_to"] == before[key]["diurnal_computed_to"]
        assert m["span_hours"] == pytest.approx(26.0)
        assert m["finite_count"] == n_daily
        assert dt.datetime.fromisoformat(m["span_start"]) == start


async def test_operator_declared_reference(db_session):
    db_session.add(
        SiteChannel(
            tenant_id=TENANT,
            greenhouse_id=GH,
            channel_key="sun_sensor",
            role="exogenous_weather",
            quantity="global_radiation",
            declared_by="operator",
            status="measured",
        )
    )
    # without the operator's row, sun_sensor would not be a light reference
    (d,) = declare_interim(["sun_sensor"])
    assert (d.role, d.quantity) != ("exogenous_weather", "global_radiation")

    def make(i: int) -> dict[str, Any]:
        sun = _daylight(i)
        return {"sun_sensor": sun, "temperature": 18.0 + 0.01 * sun}

    db_session.add_all(_rows(FOUR_DAYS, make))
    await db_session.flush()
    await _refresh(db_session, T0, FOUR_DAYS)
    ch = await _channels(db_session)

    assert "light" not in ch
    assert ch["temperature"].metrics["diurnal_corr_light"] > 0.9
    assert ch["sun_sensor"].metrics["diurnal_corr_light"] is None


def test_compute_channel_metrics_keys_unchanged():
    ts = [T0 + i * STEP for i in range(FOUR_DAYS)]
    m = compute_channel_metrics(
        ts, [_sine13(i) for i in range(FOUR_DAYS)], row_count=FOUR_DAYS, oob_limits=None
    )
    assert set(m) == {
        "span_start",
        "span_end",
        "row_count",
        "finite_count",
        "coverage_ratio",
        "span_hours",
        "distinct_values",
        "mode_value",
        "mode_share",
        "longest_constant_run",
        "min_nonzero_step",
        "diff_robust_std",
        "min",
        "max",
        "mean",
        "oob_share",
    }
    assert not (set(m) & ADR_KEYS)


async def test_metrics_json_safe_with_diurnal(db_session):
    def make(i: int) -> dict[str, Any]:
        row = _five_channels(i)
        row["vpd"] = float("nan") if i % 3 else 1.0
        row["measured_plant_temp"] = float("inf") if i % 2 else 19.0
        return row

    db_session.add_all(_rows(FOUR_DAYS, make))
    await db_session.flush()
    await _refresh(db_session, T0, FOUR_DAYS)
    ch = await _channels(db_session)

    assert len(ch) >= 7
    for key, c in ch.items():
        assert ADR_KEYS <= set(c.metrics), key
        json.dumps(c.metrics, allow_nan=False)
    assert ch["temperature"].metrics["diurnal_corr_light"] is not None

