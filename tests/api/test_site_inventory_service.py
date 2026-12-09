"""Site inventory service (ADR-026 §2, §4, §5, §6)."""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
from typing import Any, Callable
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.api.services import site_inventory as svc
from src.api.services.site_inventory import (
    apply_transition,
    classify,
    compute_channel_metrics,
    declare_live_channels,
    list_site_channel_events,
    list_site_channels,
    refresh_site_inventory,
)
from src.api.services.site_inventory_settings import SiteInventorySettings
from src.db.models import Base, RawReading, SiteChannel, SiteChannelEvent
from src.vendors.channel_roles import ChannelDescriptor

T0 = dt.datetime(2026, 3, 1, tzinfo=dt.timezone.utc)
STEP = dt.timedelta(minutes=5)
TENANT, GH = "t1", "gh1"


def _desc(role: str, key: str = "k") -> ChannelDescriptor:
    return ChannelDescriptor(key, role, None, None, None, None)


def _ts(n: int) -> list[dt.datetime]:
    return [T0 + i * STEP for i in range(n)]


@pytest.fixture(autouse=True)
def _enabled(monkeypatch):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


def _rows(
    n: int,
    make: Callable[[int], dict[str, Any]],
    *,
    tenant: str = TENANT,
    gh: str = GH,
    source: str | None = "csv",
    start: dt.datetime = T0,
) -> list[RawReading]:
    return [
        RawReading(
            tenant_id=tenant,
            greenhouse_id=gh,
            timestamp=start + i * STEP,
            source=source,
            data=make(i),
        )
        for i in range(n)
    ]


def _varying(i: int) -> dict:
    return {
        "temperature": 20 + math.sin(i / 10),
        "humidity": 60 + math.cos(i / 7),
        "light": 100 + (i % 50),
        "outdoor_temp": 10 + math.sin(i / 13),
        "measured_plant_temp": 18 + math.sin(i / 9),
        "co2": 400.0,
    }


async def _refresh(db, n=576, trigger="upload", **kw):
    return await refresh_site_inventory(
        db,
        tenant_id=TENANT,
        greenhouse_id=GH,
        span_start=T0,
        span_end=T0 + n * STEP,
        trigger=trigger,
        **kw,
    )


async def _status(db) -> dict[str, SiteChannel]:
    return {c.channel_key: c for c in await list_site_channels(db, tenant_id=TENANT, greenhouse_id=GH)}


# ----------------------------- metrics ------------------------------------ #


def test_metrics_known_series():
    m = compute_channel_metrics(
        _ts(5), [1.0, 1.0, 2.0, None, 3.0], row_count=5, oob_limits=None
    )
    assert m["finite_count"] == 4
    assert m["coverage_ratio"] == 0.8
    assert m["distinct_values"] == 3
    assert m["longest_constant_run"] == 2
    assert m["min_nonzero_step"] == 1.0
    assert m["oob_share"] is None
    assert m["mode_value"] == 1.0
    assert m["mode_share"] == 0.5
    assert (m["min"], m["max"], m["mean"]) == (1.0, 3.0, 7 / 4)
    assert m["span_start"] == T0.isoformat()


def test_metrics_oob_share():
    m = compute_channel_metrics(
        _ts(4), [10.0, 90.0, 120.0, float("nan")], row_count=4, oob_limits=(0.0, 100.0)
    )
    assert m["finite_count"] == 3
    assert m["oob_share"] == pytest.approx(1 / 3)


def test_metrics_json_safe():
    empty = compute_channel_metrics(_ts(3), [None, float("nan"), float("inf")], row_count=3, oob_limits=(0, 1))
    const = compute_channel_metrics(_ts(3), [5.0, 5.0, 5.0], row_count=3, oob_limits=None)
    for m in (empty, const):
        json.dumps(m, allow_nan=False)
    assert empty["finite_count"] == 0
    assert empty["span_hours"] == 0.0
    assert const["diff_robust_std"] == 0.0
    assert const["min_nonzero_step"] is None


def test_span_counts_one_sample_interval():
    m = compute_channel_metrics(_ts(288), [float(i) for i in range(288)], row_count=288, oob_limits=None)
    assert m["span_hours"] == 24.0
    one = compute_channel_metrics(_ts(1), [1.0], row_count=1, oob_limits=None)
    assert one["span_hours"] == 0.0


# ----------------------------- classify ----------------------------------- #


def _m(finite=10, span=48.0, distinct=5):
    return {"finite_count": finite, "span_hours": span, "distinct_values": distinct}


@pytest.mark.parametrize(
    "role, metrics, imputed, expected",
    [
        ("unclassified", _m(0), True, "unclassified"),
        ("derived", _m(0), True, "derived"),
        ("indoor_sensor", _m(0), True, "imputed"),
        ("indoor_sensor", _m(0), False, "sparse"),
        ("indoor_sensor", _m(5, 1.0, 1), False, "calibrating"),
        ("indoor_sensor", _m(50, 48.0, 1), False, "placeholder"),
        ("indoor_sensor", _m(50, 48.0, 9), False, "measured"),
    ],
)
def test_classify_rules_in_order(role, metrics, imputed, expected):
    assert classify(_desc(role), metrics, imputed=imputed, min_span_hours=24.0) == expected


# ----------------------------- transitions -------------------------------- #

_DOWN = ["placeholder", "sparse", "flatlined", "duplicate"]


@pytest.mark.parametrize(
    "current, computed, expected",
    [
        (None, "measured", ("measured", None, True)),
        (None, "calibrating", ("calibrating", None, True)),
        *[("measured", c, ("suspect", f"check:{c}", True)) for c in _DOWN],
        *[("suspect", c, ("suspect", f"check:{c}", False)) for c in _DOWN],
        ("suspect", "measured", ("measured", "recovered", True)),
        ("absent", "measured", ("measured", None, True)),
        ("absent", "placeholder", ("absent", None, False)),
        ("absent", "calibrating", ("absent", None, False)),
        ("measured", "calibrating", ("measured", None, False)),
        ("suspect", "calibrating", ("suspect", None, False)),
        ("placeholder", "calibrating", ("placeholder", None, False)),
        ("calibrating", "calibrating", ("calibrating", None, False)),
        ("measured", "imputed", ("measured", None, False)),
        ("suspect", "imputed", ("suspect", None, False)),
        ("measured", "measured", ("measured", None, False)),
        ("calibrating", "measured", ("measured", None, True)),
        ("placeholder", "measured", ("measured", None, True)),
        ("sparse", "placeholder", ("placeholder", None, True)),
        ("imputed", "measured", ("measured", None, True)),
        ("unclassified", "unclassified", ("unclassified", None, False)),
    ],
)
def test_transition_table(current, computed, expected):
    assert apply_transition(current, computed) == expected


# ----------------------------- refresh ------------------------------------ #


async def test_refresh_declares_and_classifies(db_session):
    db_session.add_all(_rows(576, _varying))
    await db_session.commit()
    events = await _refresh(db_session, trigger="upload")
    await db_session.commit()
    ch = await _status(db_session)
    assert {k: c.status for k, c in ch.items()} == {
        "temperature": "measured",
        "humidity": "measured",
        "light": "unclassified",
        "outdoor_temp": "measured",
        "measured_plant_temp": "unclassified",
        "co2": "placeholder",
    }
    assert ch["outdoor_temp"].role == "exogenous_weather"
    assert ch["temperature"].metrics["finite_count"] == 576
    assert ch["temperature"].calibrated_from is not None
    assert len(events) == 6
    assert all(old is None for _, old, _ in events)
    evs = await list_site_channel_events(db_session, tenant_id=TENANT, greenhouse_id=GH)
    assert len(evs) == 6
    assert {e.trigger for e in evs} == {"upload"}
    assert {e.channel_key for e in evs} == set(ch)


async def test_refresh_imputed_channel(db_session):
    db_session.add_all(_rows(576, lambda i: {"temperature": 20 + math.sin(i / 10)}))
    await db_session.commit()
    events = await _refresh(db_session, trigger="upload", imputed_channels=["co2"])
    await db_session.commit()
    ch = await _status(db_session)
    assert ch["co2"].status == "imputed"
    assert ("co2", None, "imputed") in events
    assert ch["temperature"].status == "measured"


async def test_upload_leaves_channels_outside_the_file_untouched(db_session):
    db_session.add_all(_rows(576, _varying))
    await db_session.commit()
    await _refresh(db_session, trigger="upload")
    await db_session.commit()
    before = (await _status(db_session))["humidity"]
    stamp, status = before.updated_at, before.status

    later = T0 + dt.timedelta(days=5)
    db_session.add_all(_rows(576, lambda i: {"temperature": 20 + math.sin(i / 3)}, start=later))
    await db_session.commit()
    events = await refresh_site_inventory(
        db_session,
        tenant_id=TENANT,
        greenhouse_id=GH,
        span_start=later,
        span_end=later + 576 * STEP,
        trigger="upload",
    )
    await db_session.commit()
    after = (await _status(db_session))["humidity"]
    assert (after.status, after.updated_at) == (status, stamp)
    assert events == []


async def test_daily_measured_without_samples_becomes_suspect(db_session):
    db_session.add_all(_rows(576, _varying))
    await db_session.commit()
    await _refresh(db_session, trigger="upload")
    await db_session.commit()

    later = T0 + dt.timedelta(days=10)
    db_session.add_all(_rows(300, lambda i: {"temperature": 20 + math.sin(i / 3)}, start=later))
    await db_session.commit()
    events = await refresh_site_inventory(
        db_session,
        tenant_id=TENANT,
        greenhouse_id=GH,
        span_start=later,
        span_end=later + 300 * STEP,
        trigger="daily",
    )
    await db_session.commit()
    ch = await _status(db_session)
    assert ch["humidity"].status == "suspect"
    assert ch["humidity"].status_reason == "check:sparse"
    assert ("humidity", "measured", "suspect") in events
    ev = await list_site_channel_events(
        db_session, tenant_id=TENANT, greenhouse_id=GH, channel_key="humidity"
    )
    assert (ev[0].old_status, ev[0].new_status, ev[0].trigger) == ("measured", "suspect", "daily")
    # temperature: 25 h of samples at 5 min is >= 24 h and stays measured
    assert ch["temperature"].status == "measured"


async def test_daily_zero_rows_changes_nothing(db_session):
    # empty greenhouse: nothing is written
    assert await _refresh(db_session, trigger="daily") == []
    await db_session.commit()
    assert await _count(db_session, SiteChannel) == 0
    assert await _count(db_session, SiteChannelEvent) == 0

    # existing channels, but no rows in the daily span: nothing changes
    db_session.add_all(_rows(576, _varying))
    await db_session.commit()
    await _refresh(db_session, trigger="upload")
    await db_session.commit()
    events_before = await _count(db_session, SiteChannelEvent)
    later = T0 + dt.timedelta(days=30)
    out = await refresh_site_inventory(
        db_session, tenant_id=TENANT, greenhouse_id=GH,
        span_start=later, span_end=later + dt.timedelta(hours=26), trigger="daily",
    )
    await db_session.commit()
    assert out == []
    assert await _count(db_session, SiteChannelEvent) == events_before
    assert {c.status for c in (await _status(db_session)).values()} == {
        "measured", "unclassified", "placeholder",
    }


async def _count(db, model) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


async def test_short_span_stays_calibrating_and_never_downgrades_measured(db_session):
    db_session.add_all(_rows(12, lambda i: {"temperature": 20 + i, "humidity": 50 + i}))
    await db_session.commit()
    await _refresh(db_session, n=12, trigger="upload")
    await db_session.commit()
    ch = await _status(db_session)
    assert ch["temperature"].status == "calibrating"

    ch["humidity"].status = "measured"
    await db_session.commit()
    events = await _refresh(db_session, n=12, trigger="upload")
    await db_session.commit()
    ch = await _status(db_session)
    assert ch["humidity"].status == "measured"
    assert ch["temperature"].status == "calibrating"
    assert events == []


async def test_operator_declared_row_keeps_descriptor(db_session):
    db_session.add(
        SiteChannel(
            tenant_id=TENANT,
            greenhouse_id=GH,
            channel_key="light",
            role="exogenous_weather",
            quantity="global_radiation",
            unit="W/m²",
            location="meteo",
            vendor_field="Rad1",
            declared_by="operator",
            status="calibrating",
        )
    )
    db_session.add_all(_rows(576, _varying))
    await db_session.commit()
    await _refresh(db_session, trigger="upload")
    await db_session.commit()
    light = (await _status(db_session))["light"]
    assert (light.role, light.quantity, light.location, light.vendor_field) == (
        "exogenous_weather",
        "global_radiation",
        "meteo",
        "Rad1",
    )
    assert light.declared_by == "operator"
    assert light.status == "measured"


async def test_synthetic_rows_ignored(db_session):
    db_session.add_all(_rows(576, lambda i: {"temperature": 20 + math.sin(i / 10)}, source="synthetic:x"))
    db_session.add_all(
        _rows(576, lambda i: {"humidity": 50 + math.sin(i / 10)}, source=None, start=T0 + dt.timedelta(minutes=1))
    )
    await db_session.commit()
    await _refresh(db_session, trigger="upload")
    await db_session.commit()
    assert set(await _status(db_session)) == {"humidity"}


def _late_failure(db) -> tuple[Any, list[int]]:
    """apply_transition that raises on its second call, after a SiteChannel was added.

    Keys are visited in sorted order, so the first call's channel is already in
    ``db.new`` (added inside the SAVEPOINT) when the second call raises. The
    returned list records how many pending SiteChannel objects the session held
    at the moment of the failure, so the test can prove the failure was late.
    """
    real = svc.apply_transition
    calls: list[int] = []
    pending_at_failure: list[int] = []

    def flaky(current, computed):
        calls.append(1)
        if len(calls) == 2:
            pending_at_failure.append(sum(isinstance(o, SiteChannel) for o in db.new))
            raise RuntimeError("late boom")
        return real(current, computed)

    return patch.object(svc, "apply_transition", side_effect=flaky), pending_at_failure


async def _seed_other_then_fail(db_session, **kw):
    db_session.add_all(_rows(576, _varying))
    await db_session.commit()
    other = RawReading(
        tenant_id="other", greenhouse_id="g", timestamp=T0, source="csv", data={"x": 1.0}
    )
    db_session.add(other)
    patcher, pending = _late_failure(db_session)
    with patcher:
        events = await _refresh(db_session, trigger="upload", **kw)
    return events, pending


async def test_failure_rolls_back_only_inventory(db_session):
    events, pending = await _seed_other_then_fail(db_session)
    assert events == []
    # the failure happened after at least one SiteChannel was added in the SAVEPOINT
    assert pending and pending[0] >= 1
    await db_session.commit()
    assert await _count(db_session, SiteChannel) == 0
    assert await _count(db_session, SiteChannelEvent) == 0
    got = (
        await db_session.execute(select(RawReading).where(RawReading.tenant_id == "other"))
    ).scalars().all()
    assert len(got) == 1


async def test_raise_on_error_reraises_after_rollback(db_session):
    with pytest.raises(RuntimeError, match="late boom"):
        await _seed_other_then_fail(db_session, raise_on_error=True)
    await db_session.commit()
    assert await _count(db_session, SiteChannel) == 0
    assert await _count(db_session, SiteChannelEvent) == 0
    got = (
        await db_session.execute(select(RawReading).where(RawReading.tenant_id == "other"))
    ).scalars().all()
    assert len(got) == 1


async def test_imputed_channels_generator_is_read_once(db_session):
    db_session.add_all(_rows(576, lambda i: {"temperature": 20 + math.sin(i / 10)}))
    await db_session.commit()
    events = await _refresh(
        db_session, trigger="upload", imputed_channels=(k for k in ["co2"])
    )
    await db_session.commit()
    ch = await _status(db_session)
    assert "co2" in ch
    assert ch["co2"].status == "imputed"
    assert ("co2", None, "imputed") in events
    ev = await list_site_channel_events(
        db_session, tenant_id=TENANT, greenhouse_id=GH, channel_key="co2"
    )
    assert [(e.old_status, e.new_status, e.trigger) for e in ev] == [(None, "imputed", "upload")]


# ------------------------- daily: absent channels (ADR-028 §2) ------------- #


async def _daily(db, start: dt.datetime, n: int):
    return await refresh_site_inventory(
        db,
        tenant_id=TENANT,
        greenhouse_id=GH,
        span_start=start,
        span_end=start + n * STEP,
        trigger="daily",
    )


def _snapshot(c: SiteChannel) -> tuple:
    return (
        c.status,
        c.status_reason,
        copy.deepcopy(c.metrics),
        c.calibrated_to,
        c.updated_at,
    )


async def test_daily_leaves_unmeasured_statuses_untouched(db_session):
    db_session.add_all(
        _rows(
            576,
            lambda i: {
                "temperature": 20 + math.sin(i / 10),
                "humidity": 60 + math.cos(i / 7),
                "wind_speed": 3.0,
                "light": 100 + (i % 50),
            },
        )
    )
    await db_session.commit()
    await _refresh(db_session, trigger="upload", imputed_channels=["co2"])
    await db_session.commit()
    ch = await _status(db_session)
    assert {k: c.status for k, c in ch.items()} == {
        "co2": "imputed",
        "wind_speed": "placeholder",
        "light": "unclassified",
        "temperature": "measured",
        "humidity": "measured",
    }
    untouched = ("co2", "wind_speed", "light")
    before = {k: _snapshot(ch[k]) for k in untouched}
    assert all(before[k][2] for k in untouched)  # metrics were written by the upload
    events_before = {
        k: len(await list_site_channel_events(db_session, tenant_id=TENANT, greenhouse_id=GH, channel_key=k))
        for k in untouched
    }

    later = T0 + dt.timedelta(days=10)
    db_session.add_all(_rows(300, lambda i: {"temperature": 20 + math.sin(i / 3)}, start=later))
    await db_session.commit()
    events = await _daily(db_session, later, 300)
    await db_session.commit()

    ch = await _status(db_session)
    for k in untouched:
        assert _snapshot(ch[k]) == before[k], k
        evs = await list_site_channel_events(
            db_session, tenant_id=TENANT, greenhouse_id=GH, channel_key=k
        )
        assert len(evs) == events_before[k], k
        assert all(e.trigger != "daily" for e in evs), k
    assert not {k for k, _, _ in events} & set(untouched)
    assert ch["humidity"].status == "suspect"
    assert ch["humidity"].status_reason == "check:sparse"
    assert ("humidity", "measured", "suspect") in events


async def test_daily_calibrating_without_samples_becomes_sparse(db_session):
    db_session.add(
        SiteChannel(
            tenant_id=TENANT, greenhouse_id=GH, channel_key="humidity",
            role="indoor_sensor", declared_by="adapter", status="calibrating",
        )
    )
    later = T0 + dt.timedelta(days=10)
    db_session.add_all(_rows(300, lambda i: {"temperature": 20 + math.sin(i / 3)}, start=later))
    await db_session.commit()
    events = await _daily(db_session, later, 300)
    await db_session.commit()
    ch = await _status(db_session)
    assert ch["humidity"].status == "sparse"
    assert ("humidity", "calibrating", "sparse") in events
    ev = await list_site_channel_events(
        db_session, tenant_id=TENANT, greenhouse_id=GH, channel_key="humidity"
    )
    assert [(e.old_status, e.new_status, e.trigger) for e in ev] == [
        ("calibrating", "sparse", "daily")
    ]


async def test_daily_imputed_channel_with_samples_is_classified(db_session):
    db_session.add(
        SiteChannel(
            tenant_id=TENANT, greenhouse_id=GH, channel_key="co2",
            role="indoor_sensor", declared_by="adapter", status="imputed",
        )
    )
    later = T0 + dt.timedelta(days=10)
    # 300 samples at 5 min = 25 h >= the 24 h decision span
    db_session.add_all(
        _rows(300, lambda i: {"co2": 400 + 20 * math.sin(i / 5)}, start=later)
    )
    await db_session.commit()
    events = await _daily(db_session, later, 300)
    await db_session.commit()
    ch = await _status(db_session)
    assert ch["co2"].status == "measured"
    assert ("co2", "imputed", "measured") in events
    ev = await list_site_channel_events(
        db_session, tenant_id=TENANT, greenhouse_id=GH, channel_key="co2"
    )
    assert [(e.old_status, e.new_status, e.trigger) for e in ev] == [
        ("imputed", "measured", "daily")
    ]


async def test_disabled_setting_is_noop(db_session, monkeypatch):
    db_session.add_all(_rows(576, _varying))
    await db_session.commit()
    monkeypatch.setenv("SITE_INVENTORY_ENABLED", "false")
    assert await _refresh(db_session, trigger="upload") == []
    await db_session.commit()
    assert await _count(db_session, SiteChannel) == 0


@pytest.mark.parametrize("raw", ["0", "false", "No", "OFF"])
def test_settings_disable_values(monkeypatch, raw):
    monkeypatch.setenv("SITE_INVENTORY_ENABLED", raw)
    assert SiteInventorySettings.from_env().enabled is False


def test_settings_defaults_and_overrides(monkeypatch):
    for k in (
        "SITE_INVENTORY_ENABLED",
        "SITE_INVENTORY_DAILY_INTERVAL_SECONDS",
        "SITE_INVENTORY_DAILY_FIRST_DELAY_SECONDS",
    ):
        monkeypatch.delenv(k, raising=False)
    s = SiteInventorySettings.from_env()
    assert (s.enabled, s.daily_interval_seconds, s.daily_first_delay_seconds) == (True, 86400.0, 600.0)
    monkeypatch.setenv("SITE_INVENTORY_DAILY_INTERVAL_SECONDS", "30")
    monkeypatch.setenv("SITE_INVENTORY_DAILY_FIRST_DELAY_SECONDS", "2.5")
    s = SiteInventorySettings.from_env()
    assert (s.daily_interval_seconds, s.daily_first_delay_seconds) == (30.0, 2.5)


# ----------------------------- live connect ------------------------------- #


@pytest_asyncio.fixture
async def live_factory(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'live.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr("src.db.session.AsyncSessionLocal", factory)
    yield factory
    await engine.dispose()


async def test_declare_live_channels_new_and_existing(live_factory):
    async with live_factory() as s:
        s.add(
            SiteChannel(
                tenant_id=TENANT, greenhouse_id=GH, channel_key="humidity",
                role="indoor_sensor", status="measured",
            )
        )
        await s.commit()
    await declare_live_channels(TENANT, GH, ["temperature", "humidity", "vpd", "weird_col"])
    async with live_factory() as s:
        ch = {c.channel_key: c for c in await list_site_channels(s, tenant_id=TENANT, greenhouse_id=GH)}
        evs = await list_site_channel_events(s, tenant_id=TENANT, greenhouse_id=GH)
    assert ch["temperature"].status == "calibrating"
    assert ch["vpd"].status == "derived"
    assert ch["weird_col"].status == "unclassified"
    assert ch["humidity"].status == "measured"
    assert {e.channel_key for e in evs} == {"temperature", "vpd", "weird_col"}
    assert all(e.trigger == "live_connect" and e.old_status is None for e in evs)


async def test_declare_live_channels_swallows_errors(monkeypatch):
    def boom():
        raise RuntimeError("no db")

    monkeypatch.setattr("src.db.session.AsyncSessionLocal", boom)
    await declare_live_channels(TENANT, GH, ["temperature"])


# ----------------------------- readers ------------------------------------ #


async def _seed_channel(db, tenant, gh, key, status="measured"):
    db.add(SiteChannel(tenant_id=tenant, greenhouse_id=gh, channel_key=key, role="unclassified", status=status))
    await db.flush()


async def test_readers_filter_tenant_and_greenhouse(db_session):
    await _seed_channel(db_session, TENANT, GH, "b")
    await _seed_channel(db_session, TENANT, GH, "a")
    await _seed_channel(db_session, TENANT, "gh2", "c")
    await _seed_channel(db_session, "t2", GH, "d")
    for t, g, k in [(TENANT, GH, "a"), (TENANT, "gh2", "c"), ("t2", GH, "d")]:
        db_session.add(SiteChannelEvent(tenant_id=t, greenhouse_id=g, channel_key=k, new_status="measured", trigger="upload"))
    await db_session.commit()
    chans = await list_site_channels(db_session, tenant_id=TENANT, greenhouse_id=GH)
    assert [c.channel_key for c in chans] == ["a", "b"]
    evs = await list_site_channel_events(db_session, tenant_id=TENANT, greenhouse_id=GH)
    assert [e.channel_key for e in evs] == ["a"]
    assert await list_site_channels(db_session, tenant_id="nobody", greenhouse_id=GH) == []


async def test_events_newest_first_and_limited(db_session):
    await _seed_channel(db_session, TENANT, GH, "a")
    await _seed_channel(db_session, TENANT, GH, "b")
    base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    for i, key in enumerate(["a", "b", "a", "b", "a"]):
        db_session.add(
            SiteChannelEvent(
                tenant_id=TENANT, greenhouse_id=GH, channel_key=key,
                new_status="measured", trigger="daily",
                occurred_at=base + dt.timedelta(hours=min(i, 3)),
            )
        )
    await db_session.commit()
    evs = await list_site_channel_events(db_session, tenant_id=TENANT, greenhouse_id=GH)
    ids = [e.id for e in evs]
    assert ids == [5, 4, 3, 2, 1]  # ties on occurred_at break by id desc
    assert [e.id for e in await list_site_channel_events(db_session, tenant_id=TENANT, greenhouse_id=GH, limit=2)] == [5, 4]
    only_a = await list_site_channel_events(db_session, tenant_id=TENANT, greenhouse_id=GH, channel_key="a")
    assert [e.id for e in only_a] == [5, 3, 1]
