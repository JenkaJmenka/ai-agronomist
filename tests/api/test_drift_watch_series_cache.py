"""ADR-118 D2 (task DP-2): the per-process cache of the drift series replay.

Runs on the seeded scope of ``tests/api/test_drift_watch_series_route.py``
(36 weeks of paired-probe rows, the plant probe 3 C low for the last 10 days,
one stored episode labelled ``confirmed_drift``). ``replay_series`` is counted
through a wrapper patched into ``src.api.routes.drift_watch``.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services import drift_watch_series_cache as cache
from src.api.services.drift_watch_service import (
    _spec_columns,
    load_hourly_frame,
    raw_fingerprint,
)
from src.config import DRIFT_WATCH_BASELINE_WEEKS
from src.db.models import DriftWatchFeedback, DriftWatchInput, RawReading
from src.models import drift_watch as drift_watch_model
from src.models.drift_watch import CalibrationResult, replay_series, spec_from_dict
from tests.api import test_drift_watch_series_route as route_tests
from tests.api.test_drift_watch_alert_writer import DATA_END, G, T
from tests.api.test_drift_watch_series_route import KEY, URL

# The route module's fixtures (seeded scope + authenticated TestClient).
seeded = route_tests.seeded
client = route_tests.client

WINDOW_JULY = {"start": "2026-07-15T00:00:00Z"}


@pytest.fixture(autouse=True)
def _clear_series_cache() -> Generator[None, None, None]:
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def replays(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Counts the route's calls of ``replay_series`` (the real one still runs)."""
    calls: list[int] = []
    real: Callable[..., Any] = drift_watch_model.replay_series

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr("src.api.routes.drift_watch.replay_series", counting)
    return calls


def _get(client: TestClient, params: dict[str, str] | None = None) -> dict[str, Any]:
    r = client.get(URL, params=params or {}, headers=KEY)
    assert r.status_code == 200, r.text
    return r.json()


async def _input_row(s: AsyncSession) -> DriftWatchInput:
    return (
        await s.execute(
            select(DriftWatchInput).where(
                DriftWatchInput.tenant_id == T,
                DriftWatchInput.greenhouse_id == G,
                DriftWatchInput.input_id == "temp_paired",
            )
        )
    ).scalar_one()


def _ts(p: dict[str, Any]) -> dt.datetime:
    ts = dt.datetime.fromisoformat(p["ts"].replace("Z", "+00:00"))
    return ts if ts.tzinfo else ts.replace(tzinfo=dt.timezone.utc)


async def _direct_replay_points(s: AsyncSession) -> list[dict[str, Any]]:
    """The default window's points as DP-1's test_series_points_equal_a_direct_replay builds them."""
    row = await _input_row(s)
    spec = spec_from_dict(json.loads(row.spec_json))
    cal = CalibrationResult.from_dict(json.loads(row.calibration_json))
    win_end = dt.datetime.fromisoformat(json.loads(row.state_json)["last_processed_ts"])
    if win_end.tzinfo is None:
        win_end = win_end.replace(tzinfo=dt.timezone.utc)
    win_end = win_end.astimezone(dt.timezone.utc)
    win_start = win_end - dt.timedelta(weeks=13)
    frame = await load_hourly_frame(
        s, T, G,
        win_start - dt.timedelta(weeks=DRIFT_WATCH_BASELINE_WEEKS + 2),
        win_end + dt.timedelta(hours=1),
        _spec_columns(spec),
    )
    full = replay_series(frame, spec, cal)
    win = full[(full["ts"] >= win_start) & (full["ts"] <= win_end)]

    def fin(v: object) -> object:
        f = float(v)  # type: ignore[arg-type]
        return f if math.isfinite(f) else None

    return [
        {
            "ts": r.ts.to_pydatetime(),
            "target": fin(r.target),
            "reference": fin(r.reference),
            "residual": fin(r.residual),
            "dev": fin(r.dev),
            "s_pos": fin(r.s_pos),
            "s_neg": fin(r.s_neg),
            "alarm_dir": r.alarm_dir if r.alarm_dir in ("+", "-") else None,
        }
        for r in win.itertuples(index=False)
    ]


# --- identity ---------------------------------------------------------------


def test_a_hit_returns_the_same_body_and_does_not_replay(
    client: TestClient, replays: list[int]
) -> None:
    first = _get(client)
    second = _get(client)
    assert len(replays) == 1
    assert first["points"]
    assert second == first


@pytest.mark.asyncio
async def test_a_cached_body_equals_a_cold_one(
    client: TestClient, seeded: AsyncSession, replays: list[int]
) -> None:
    first = _get(client)          # miss: computed and stored
    hit = _get(client)            # hit: read from the cache
    assert len(replays) == 1
    cache.clear()
    cold = _get(client)           # miss again: computed cold
    assert len(replays) == 2
    assert hit == cold
    assert first == cold

    expected = await _direct_replay_points(seeded)
    got = [{**p, "ts": _ts(p)} for p in hit["points"]]
    assert len(got) == len(expected) > 0
    for g_pt, e_pt in zip(got, expected):
        assert g_pt == e_pt


# --- the parts that are never cached -----------------------------------------


@pytest.mark.asyncio
async def test_a_label_change_shows_on_a_cached_series(
    client: TestClient, seeded: AsyncSession, replays: list[int]
) -> None:
    before = _get(client, WINDOW_JULY)
    assert before["episodes"] and before["episodes"][0]["label"] == "confirmed_drift"

    fb = (await seeded.execute(select(DriftWatchFeedback))).scalars().one()
    fb.label = "false_alarm"
    await seeded.commit()

    after = _get(client, WINDOW_JULY)
    assert len(replays) == 1
    assert after["episodes"][0]["label"] == "false_alarm"
    assert after["points"] == before["points"]


# --- misses -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_new_raw_row_in_the_frame_range_misses(
    client: TestClient, seeded: AsyncSession, replays: list[int]
) -> None:
    first = _get(client)
    hour = DATA_END - dt.timedelta(days=5)
    original = next(p for p in first["points"] if _ts(p) == hour)

    seeded.add(RawReading(
        tenant_id=T, greenhouse_id=G, timestamp=hour + dt.timedelta(minutes=30),
        source="csv",
        data={
            "temperature": 30.0, "humidity": 65.0, "co2": 400.0, "light": 0.0,
            "measured_plant_temp": 40.0, "outdoor_temperature": 10.0,
        },
    ))
    await seeded.commit()

    second = _get(client)
    assert len(replays) == 2
    changed = next(p for p in second["points"] if _ts(p) == hour)
    assert changed["target"] != original["target"]


@pytest.mark.asyncio
async def test_a_deleted_raw_row_misses(
    client: TestClient, seeded: AsyncSession, replays: list[int]
) -> None:
    first = _get(client)
    _get(client)
    assert len(replays) == 1
    hour = DATA_END - dt.timedelta(days=5)
    original = next(p for p in first["points"] if _ts(p) == hour)
    assert original["target"] is not None
    result = await seeded.execute(
        delete(RawReading).where(
            RawReading.tenant_id == T,
            RawReading.greenhouse_id == G,
            RawReading.timestamp == hour,
        )
    )
    assert result.rowcount == 1
    await seeded.commit()

    after = _get(client)
    assert len(replays) == 2
    # The hour has no reading left: its point is gone or has no target.
    gone = [p for p in after["points"] if _ts(p) == hour]
    assert not gone or gone[0]["target"] is None


@pytest.mark.asyncio
async def test_a_changed_input_row_misses(
    client: TestClient, seeded: AsyncSession, replays: list[int]
) -> None:
    _get(client)
    _get(client)
    assert len(replays) == 1

    # updated_at moved (the window is unchanged: it ends at last_processed_ts).
    row = await _input_row(seeded)
    row.updated_at = row.updated_at + dt.timedelta(seconds=1)
    await seeded.commit()
    _get(client)
    assert len(replays) == 2
    _get(client)
    assert len(replays) == 2

    # calibration_json rewritten with one changed value, updated_at kept.
    row = await _input_row(seeded)
    kept_updated_at = row.updated_at
    cal = json.loads(row.calibration_json)
    assert isinstance(cal["h"], (int, float))
    cal["h"] = cal["h"] * 1.5
    row.calibration_json = json.dumps(cal)
    row.updated_at = kept_updated_at
    await seeded.commit()
    assert (await _input_row(seeded)).updated_at == kept_updated_at
    _get(client)
    assert len(replays) == 3


@pytest.mark.asyncio
async def test_another_window_is_another_entry(
    client: TestClient, seeded: AsyncSession, replays: list[int]
) -> None:
    default = _get(client)
    july = _get(client, WINDOW_JULY)
    assert len(replays) == 2
    assert default["window_start"] != july["window_start"]
    assert _get(client) == default
    assert _get(client, WINDOW_JULY) == july
    assert len(replays) == 2

    # The frame range starts DRIFT_WATCH_BASELINE_WEEKS + 2 weeks before
    # win_start, so the two windows above also differ in their fingerprint.
    # Two starts whose frame ranges both begin before the first raw row have
    # the same fingerprint and the same end: only win_start tells them apart.
    early = [{"start": "2026-02-01T00:00:00Z"}, {"start": "2026-03-01T00:00:00Z"}]
    win_end = dt.datetime.fromisoformat(default["window_end"].replace("Z", "+00:00"))
    win_end = win_end if win_end.tzinfo else win_end.replace(tzinfo=dt.timezone.utc)
    frame_back = dt.timedelta(weeks=DRIFT_WATCH_BASELINE_WEEKS + 2)
    fingerprints = [
        await raw_fingerprint(
            seeded, T, G,
            dt.datetime.fromisoformat(p["start"].replace("Z", "+00:00")) - frame_back,
            win_end + dt.timedelta(hours=1),
        )
        for p in early
    ]
    assert fingerprints[0] == fingerprints[1]
    feb = _get(client, early[0])
    mar = _get(client, early[1])
    assert len(replays) == 4
    assert feb["window_end"] == mar["window_end"]
    assert feb["points"][0]["ts"] != mar["points"][0]["ts"]
    assert _get(client, early[0]) == feb
    assert _get(client, early[1]) == mar
    assert len(replays) == 4


# --- bounds -----------------------------------------------------------------


def test_an_entry_is_dropped_after_the_maximum_age(
    client: TestClient, replays: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [1000.0]
    monkeypatch.setattr(cache, "clock", lambda: now[0])

    cache.put("k", "v")
    now[0] = 1000.0 + cache.SERIES_CACHE_MAX_AGE_S - 1
    assert cache.get("k") == "v"
    now[0] = 1000.0 + cache.SERIES_CACHE_MAX_AGE_S + 1
    assert cache.get("k") is None
    assert cache.size() == 0  # dropped, not only hidden

    # Through the route: within the age a repeat hits, after it replays again.
    now[0] = 5000.0
    first = _get(client)
    now[0] = 5000.0 + cache.SERIES_CACHE_MAX_AGE_S - 1
    assert _get(client) == first
    assert len(replays) == 1
    now[0] = 5000.0 + cache.SERIES_CACHE_MAX_AGE_S + 1
    assert _get(client) == first
    assert len(replays) == 2


def test_keeps_the_most_recently_used_entries() -> None:
    n = cache.SERIES_CACHE_MAX_ENTRIES
    for i in range(n):
        cache.put(("key", i), i)
    assert cache.size() == n
    assert cache.get(("key", 0)) == 0  # the first key becomes the most recently used
    cache.put(("key", n), n)
    assert cache.size() == n
    assert cache.get(("key", 0)) == 0
    assert cache.get(("key", 1)) is None
    assert cache.get(("key", n)) == n
