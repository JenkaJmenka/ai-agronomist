"""Drift info cards: the alert reason is always present, and the Drift Watch
link opens the specific episode (user request 2026-11-30).

Two tests:
1. With no stored ``alert_state_reason`` the item carries the ADR-013 gate
   text, built from the same count the Drift Watch inputs listing shows
   (``oos_counts_for_input``), and a shadow input says so.
2. ``drift_watch_link`` carries the scope (``tenant``/``gh``, the params the
   page and greenhouse selector read) plus input, episode and direction.
"""

from __future__ import annotations

import datetime as dt
import json
from urllib.parse import parse_qs, urlsplit

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import src.config as config
from src.api.services.anomaly_episode_service import fetch_drift_info_items
from src.api.services.drift_watch_alerts import oos_counts_for_input
from src.db.models import Base, DriftWatchEpisode, DriftWatchInput

T, G = "t_dw_reason", "gh_reason"
UTC = dt.timezone.utc
CAL_END = dt.datetime(2026, 1, 1, tzinfo=UTC)
FIRST = dt.datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
AS_OF = FIRST + dt.timedelta(days=30)
N_EPISODES = config.DRIFT_WATCH_ALERT_ENABLE_MAX_COUNT + 1


def _spec(input_id: str, target: str) -> str:
    return json.dumps({
        "input_id": input_id, "kind": "paired_probes", "target_channel": target,
        "channels": [f"ref_{target}"], "min_shift": 1.0,
    })


def _input(input_id: str, target: str, status: str) -> DriftWatchInput:
    return DriftWatchInput(
        tenant_id=T, greenhouse_id=G, input_id=input_id,
        spec_json=_spec(input_id, target), status=status,
        alert_state="off", alert_state_reason=None,
        calibration_json=json.dumps({"calibration_window_end": CAL_END.isoformat()}),
        state_json=json.dumps({
            "schema_version": 2, "input_id": input_id,
            "last_processed_ts": AS_OF.isoformat(),
        }),
        updated_at=AS_OF,
    )


def _episode(input_id: str, target: str, i: int, status: str) -> DriftWatchEpisode:
    first = FIRST + dt.timedelta(days=3 * i)
    return DriftWatchEpisode(
        tenant_id=T, greenhouse_id=G, input_id=input_id,
        episode_id=f"{input_id}_{i}", target_channel=target, direction="-",
        first_detected_ts=first, last_confirmed_ts=first + dt.timedelta(days=1),
        # Well past the §5 min-offset floor, so every episode counts.
        offset_robust=-5.0, input_status_at_detection=status,
    )


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as s:
        s.add(_input("temp_paired", "temperature", "armed"))
        s.add_all(_episode("temp_paired", "temperature", i, "armed") for i in range(N_EPISODES))
        s.add(_input("rh_shadow", "humidity", "shadow"))
        s.add(_episode("rh_shadow", "humidity", 0, "shadow"))
        await s.commit()
        yield s
    await engine.dispose()


async def _items(db: AsyncSession) -> dict[str, list[dict]]:
    items = await fetch_drift_info_items(
        db, tenant_id=T, greenhouse_id=G,
        start=CAL_END, end=AS_OF + dt.timedelta(days=1),
    )
    by_input: dict[str, list[dict]] = {}
    for it in items:
        by_input.setdefault(it["input_id"], []).append(it)
    return by_input


@pytest.mark.asyncio
async def test_reason_always_present_with_gate_text(db):
    by_input = await _items(db)
    row = (
        await db.execute(select(DriftWatchInput).where(DriftWatchInput.input_id == "temp_paired"))
    ).scalars().one()
    count, _raw = await oos_counts_for_input(db, row)
    assert count == N_EPISODES  # the Drift Watch page's figure, not a re-derivation

    expected = (
        f"{count} out-of-sample episodes in {config.DRIFT_WATCH_ALERT_RATE_WINDOW_WEEKS} "
        f"weeks; alerts need ≤ {config.DRIFT_WATCH_ALERT_ENABLE_MAX_COUNT}"
    )
    armed = by_input["temp_paired"]
    assert len(armed) == N_EPISODES
    assert {it["alert_state_reason"] for it in armed} == {expected}

    (shadow,) = by_input["rh_shadow"]
    assert shadow["alert_state_reason"] == "test mode (shadow): input not armed"


@pytest.mark.asyncio
async def test_link_carries_episode_params(db):
    (item,) = (await _items(db))["rh_shadow"]
    url = urlsplit(item["drift_watch_link"])
    assert url.path == "/drift-watch"
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert q["tenant"] == T
    assert q["gh"] == G
    assert q["input_id"] == "rh_shadow"
    assert q["direction"] == "-"  # an encoded "+" would also survive parse_qs
    assert dt.datetime.fromisoformat(q["episode"]) == FIRST
    assert q["episode"] == item["first_detected_ts"]
