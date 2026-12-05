"""Drift-input spec versioning on the shadow upload path.

``_run_shadow`` rebuilds every spec from ``build_specs`` on each upload. A
calibrated input must only be scored with the spec it was fitted on:

- same version (including a legacy row with no ``spec_version`` key, which
  counts as ``DRIFT_WATCH_SPEC_VERSION_UNSTAMPED``) -> scoring is unchanged;
- bumped version -> that input is recalibrated from scratch, its old episode
  rows and every ``drift_watch_feedback`` label are left untouched, and new
  episode ids continue the old numbering instead of overwriting old rows.

In-memory SQLite, 20 weeks of synthetic hourly data, no customer data.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from typing import AsyncGenerator, Awaitable, Callable

import numpy as np
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import src.models.drift_watch as drift_watch_mod
from src.api.services.drift_watch_service import _run_shadow
from src.db.models import (
    Base,
    DriftWatchEpisode,
    DriftWatchFeedback,
    DriftWatchInput,
    RawReading,
)

TENANT = "tenant_specver"
GREENHOUSE = "gh_specver"
T0 = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
WEEKS = 20
N_HOURS = WEEKS * 7 * 24
# Calibrate on the upload [17w, 18w) (17 weeks of prior history), then score
# the "next upload" [18w, 20w), which carries a plant-probe step.
CAL_START = T0 + dt.timedelta(weeks=17)
UPLOAD_START = T0 + dt.timedelta(weeks=18)
UPLOAD_END = T0 + dt.timedelta(weeks=WEEKS)
PLANT_STEP_C = 1.5


def _readings() -> list[RawReading]:
    """Hourly diurnal data with seeded noise and a plant-probe step in the upload."""
    rng = np.random.default_rng(20261205)
    rows: list[RawReading] = []
    for i in range(N_HOURS):
        ts = T0 + dt.timedelta(hours=i)
        phase = 2 * math.pi * (i % 24) / 24
        n = rng.normal(0.0, 0.1, size=4)
        step = PLANT_STEP_C if ts >= UPLOAD_START + dt.timedelta(days=3) else 0.0
        rows.append(
            RawReading(
                tenant_id=TENANT,
                greenhouse_id=GREENHOUSE,
                timestamp=ts,
                source="csv",
                data={
                    "temperature": 22.0 + 1.5 * math.sin(phase) + n[0],
                    "humidity": 65.0 + 3.0 * math.sin(phase) + 5 * n[1],
                    "co2": 400.0 + 15.0 * math.sin(phase) + 20 * n[2],
                    "light": max(0.0, 60.0 * math.sin(math.pi * ((i % 24) - 6) / 12)),
                    "measured_plant_temp": 21.0 + 1.5 * math.sin(phase) + n[3] + step,
                },
            )
        )
    return rows


MakeDb = Callable[[], Awaitable[AsyncSession]]


@pytest_asyncio.fixture
async def make_db() -> AsyncGenerator[MakeDb, None]:
    """Factory of independent in-memory databases, each calibrated before the upload."""
    engines = []
    sessions: list[AsyncSession] = []

    async def _make() -> AsyncSession:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
        engines.append(engine)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        session = factory()
        sessions.append(session)
        session.add_all(_readings())
        await session.commit()
        await _run_shadow(session, TENANT, GREENHOUSE, CAL_START, UPLOAD_START)
        return session

    yield _make
    for s in sessions:
        await s.close()
    for e in engines:
        await e.dispose()


async def _inputs(db: AsyncSession) -> dict[str, DriftWatchInput]:
    rows = (await db.execute(select(DriftWatchInput))).scalars().all()
    for r in rows:
        await db.refresh(r)
    return {r.input_id: r for r in rows}


async def _episodes(db: AsyncSession) -> list[tuple]:
    rows = (await db.execute(select(DriftWatchEpisode))).scalars().all()
    return sorted(
        (r.input_id, r.episode_id, r.direction, r.first_detected_ts.replace(tzinfo=None),
         r.last_confirmed_ts.replace(tzinfo=None), r.offset_robust)
        for r in rows
    )


async def test_same_version_including_legacy_row_scores_unchanged(make_db: MakeDb) -> None:
    """A stamped row and a legacy (unstamped) row score the upload identically, no recalibration."""
    db_a = await make_db()
    db_b = await make_db()

    before = await _inputs(db_a)
    assert before["temp_paired"].calibration_json is not None, "fixture must calibrate temp_paired"
    assert json.loads(before["temp_paired"].spec_json)["spec_version"] == 1
    cal_before = {k: r.calibration_json for k, r in before.items()}

    # db_b: strip spec_version from every row, as written before versioning.
    for row in (await _inputs(db_b)).values():
        d = json.loads(row.spec_json)
        d.pop("spec_version")
        row.spec_json = json.dumps(d)
    await db_b.commit()

    await _run_shadow(db_a, TENANT, GREENHOUSE, UPLOAD_START, UPLOAD_END)
    await _run_shadow(db_b, TENANT, GREENHOUSE, UPLOAD_START, UPLOAD_END)

    after_a, after_b = await _inputs(db_a), await _inputs(db_b)
    assert {k: r.calibration_json for k, r in after_a.items()} == cal_before
    assert {k: r.calibration_json for k, r in after_b.items()} == cal_before
    assert {k: r.state_json for k, r in after_a.items()} == {
        k: r.state_json for k, r in after_b.items()
    }
    eps_a = await _episodes(db_a)
    assert eps_a, "the plant-probe step must produce at least one episode"
    assert eps_a == await _episodes(db_b)
    # The legacy row is not rewritten on the same-version path.
    assert "spec_version" not in json.loads(after_b["temp_paired"].spec_json)


async def test_version_bump_recalibrates_and_keeps_labels(
    make_db: MakeDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bumped input recalibrates from scratch; labels and old episode rows are untouched."""
    db = await make_db()
    before = await _inputs(db)
    other_cal = {k: r.calibration_json for k, r in before.items() if k != "temp_paired"}

    old_first = T0 + dt.timedelta(weeks=17, hours=5)
    old_seq = 50  # above anything the calibration upload wrote
    ids_before = {e[1] for e in await _episodes(db)}
    db.add(DriftWatchEpisode(
        tenant_id=TENANT, greenhouse_id=GREENHOUSE, input_id="temp_paired",
        episode_id=f"temp_paired_{old_seq}", target_channel="temperature", direction="-",
        first_detected_ts=old_first, last_confirmed_ts=old_first,
        offset_robust=-9.99, input_status_at_detection="armed",
        created_at=old_first, updated_at=old_first,
    ))
    db.add(DriftWatchFeedback(
        tenant_id=TENANT, greenhouse_id=GREENHOUSE, input_id="temp_paired",
        direction="-", first_detected_ts=old_first, label="false_alarm",
        note="operator note", created_by="op",
    ))
    await db.commit()
    label_before = [
        (f.input_id, f.direction, f.first_detected_ts, f.label, f.note)
        for f in (await db.execute(select(DriftWatchFeedback))).scalars().all()
    ]

    monkeypatch.setattr(
        drift_watch_mod, "DRIFT_WATCH_SPEC_VERSIONS",
        {**drift_watch_mod.DRIFT_WATCH_SPEC_VERSIONS, "temp_paired": 2},
    )
    calibrated: list[str] = []
    real_calibrate = drift_watch_mod.DriftWatch.calibrate

    def _spy(frame, spec):  # type: ignore[no-untyped-def]
        calibrated.append(spec.input_id)
        return real_calibrate(frame, spec)

    monkeypatch.setattr(drift_watch_mod.DriftWatch, "calibrate", staticmethod(_spy))
    await _run_shadow(db, TENANT, GREENHOUSE, UPLOAD_START, UPLOAD_END)

    after = await _inputs(db)
    tp = after["temp_paired"]
    # Recalibrated from scratch (only the bumped input), now stamped v2.
    assert calibrated == ["temp_paired"]
    assert json.loads(tp.spec_json)["spec_version"] == 2
    assert tp.status != "uncalibrated"
    # Other inputs are not recalibrated.
    assert {k: r.calibration_json for k, r in after.items() if k != "temp_paired"} == other_cal

    # Labels untouched; the old episode row is not overwritten by a new id.
    label_after = [
        (f.input_id, f.direction, f.first_detected_ts, f.label, f.note)
        for f in (await db.execute(select(DriftWatchFeedback))).scalars().all()
    ]
    assert label_after == label_before
    old_row = (await db.execute(
        select(DriftWatchEpisode).where(DriftWatchEpisode.episode_id == f"temp_paired_{old_seq}")
    )).scalar_one()
    await db.refresh(old_row)
    assert old_row.offset_robust == -9.99
    assert old_row.last_confirmed_ts.replace(tzinfo=None) == old_first.replace(tzinfo=None)
    new_seqs = [
        int(e[1].rsplit("_", 1)[1]) for e in await _episodes(db)
        if e[0] == "temp_paired" and e[1] not in ids_before and e[1] != f"temp_paired_{old_seq}"
    ]
    assert new_seqs, "the recalibrated input must score the upload and detect the step"
    assert min(new_seqs) > old_seq, "new episode ids must continue the old numbering"
