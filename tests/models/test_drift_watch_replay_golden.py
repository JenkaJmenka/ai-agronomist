"""Golden tests for the drift replay and upload path (task DP-3, ADR-118 D9).

``replay_series`` and ``DriftWatch.update`` of ``src`` are compared with a
frozen copy of the base code (``tests/models/drift_watch_replay_reference.py``)
in the same process, so both sides run on the same Python, numpy and BLAS. The
comparison is exact: every float column is compared as bytes (a NaN, a signed
zero or one last bit shows), timestamps value for value with their zone, and
``alarm_dir`` as Python objects (``None`` is ``None``, not NaN). There is no
tolerance anywhere in this file.

Every test also asserts that the frame and the calibration it passes in are
unchanged afterwards (``replay_series`` is documented as pure).

Timing (criterion 8 of DP-3): with ``DRIFT_SERIES_TIMING=1`` the harness-frame
test also prints one line ``replay timing: reference_s=[...] new_s=[...]``
(three alternating runs of each, seconds). It asserts no timing; without the
variable it prints nothing.
"""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import datetime as dt
import json
import os
import struct
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator, List, Optional, Tuple

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import src.models.drift_watch as dw
from src.api.services.drift_watch_service import _spec_columns, load_hourly_frame
from src.config import DRIFT_WATCH_BASELINE_WEEKS
from src.db.models import Base, DriftWatchInput
from src.models.drift_watch import (
    REPLAY_COLUMNS,
    CalibrationResult,
    DriftEpisode,
    DriftInputSpec,
    DriftWatch,
    InputKind,
    InputStatus,
    _tetens_hd,
)
from tests.api.test_drift_watch_series_timing import DATA_END, G, REQUESTS, T, _seed
from tests.models import drift_watch_replay_reference as ref
from tests.models.test_drift_watch_replay import _PAIRED, _T0, _manual_cal, _paired_frame

_FLOAT_COLUMNS = ("target", "reference", "residual", "dev", "s_pos", "s_neg")
_STEP_C = 3.0


# ── Exact comparison helpers ─────────────────────────────────────────────

def _assert_replay_identical(new: pd.DataFrame, old: pd.DataFrame) -> None:
    """Assert two replay frames are identical to the last bit (no tolerance)."""
    assert list(new.columns) == list(old.columns) == list(REPLAY_COLUMNS)
    assert list(new.dtypes) == list(old.dtypes), (list(new.dtypes), list(old.dtypes))
    assert type(new.index) is type(old.index)
    assert new.index.equals(old.index)
    assert len(new) == len(old), (len(new), len(old))

    new_ts, old_ts = list(new["ts"]), list(old["ts"])
    for i, (a, b) in enumerate(zip(new_ts, old_ts)):
        assert a == b, f"ts differs at row {i}: {a!r} != {b!r}"
        assert getattr(a, "tzinfo", None) == getattr(b, "tzinfo", None), f"ts zone differs at row {i}"
    if isinstance(new["ts"].dtype, pd.DatetimeTZDtype):
        assert new["ts"].dt.tz == old["ts"].dt.tz

    for col in _FLOAT_COLUMNS:
        a = new[col].to_numpy(dtype="float64")
        b = old[col].to_numpy(dtype="float64")
        if a.tobytes() != b.tobytes():
            diff = np.nonzero(a.view(np.int64) != b.view(np.int64))[0]
            first = int(diff[0])
            raise AssertionError(
                f"{col} differs in {len(diff)} rows; first at row {first} "
                f"(ts {new_ts[first]}): {a[first]!r} != {b[first]!r}"
            )

    new_dir, old_dir = list(new["alarm_dir"]), list(old["alarm_dir"])
    for i, (a, b) in enumerate(zip(new_dir, old_dir)):
        assert (a is None) == (b is None), f"alarm_dir None-ness differs at row {i}: {a!r} {b!r}"
        assert a == b or (a is None and b is None), f"alarm_dir differs at row {i}: {a!r} {b!r}"


@contextmanager
def _unchanged(frame: pd.DataFrame, cal: CalibrationResult) -> Iterator[None]:
    """Assert *frame* and *cal* are unchanged by the block."""
    frame_before = frame.copy(deep=True)
    cal_before = copy.deepcopy(cal.to_dict())
    yield
    pd.testing.assert_frame_equal(frame, frame_before, check_exact=True)
    assert list(frame.columns) == list(frame_before.columns)
    assert cal.to_dict() == cal_before


def _both(frame: pd.DataFrame, spec: DriftInputSpec, cal: CalibrationResult,
          **bounds: Any) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """replay_series of src and of the reference on the same inputs, inputs checked unchanged."""
    with _unchanged(frame, cal):
        new = dw.replay_series(frame, spec, cal, **bounds)
        old = ref.replay_series(frame, spec, cal, **bounds)
    return new, old


def _patch_refit_counter(
    monkeypatch: pytest.MonkeyPatch,
) -> List[Tuple[Optional[str], Optional[str]]]:
    """Wrap ``src.models.drift_watch._rolling_refit``; record (last_refit_ts before, after) per call."""
    calls: List[Tuple[Optional[str], Optional[str]]] = []
    original: Callable[..., Any] = dw._rolling_refit

    def counting(state: Any, *args: Any, **kwargs: Any) -> Any:
        before = state.last_refit_ts
        result = original(state, *args, **kwargs)
        calls.append((before, state.last_refit_ts))
        return result

    monkeypatch.setattr(dw, "_rolling_refit", counting)
    return calls


def _float_bytes(v: float) -> bytes:
    return struct.pack("<d", float(v))


def _assert_events_identical(new: List[DriftEpisode], old: List[DriftEpisode]) -> None:
    """Field-by-field equality of two event lists; floats as bytes."""
    assert len(new) == len(old), (len(new), len(old))
    for a, b in zip(new, old):
        for f in dataclasses.fields(DriftEpisode):
            x, y = getattr(a, f.name), getattr(b, f.name)
            if isinstance(x, float) or isinstance(y, float):
                assert type(x) is type(y), (f.name, x, y)
                assert _float_bytes(x) == _float_bytes(y), (f.name, x, y)
            elif isinstance(x, pd.Timestamp):
                assert isinstance(y, pd.Timestamp), (f.name, x, y)
                assert x == y and str(x) == str(y) and x.tzinfo == y.tzinfo, (f.name, x, y)
            else:
                assert type(x) is type(y) and x == y, (f.name, x, y)


def _assert_states_identical(new: dw.DriftInputState, old: dw.DriftInputState) -> None:
    assert json.dumps(new.to_dict(), sort_keys=True) == json.dumps(old.to_dict(), sort_keys=True)


# ── Frames ───────────────────────────────────────────────────────────────

def _calibrated_paired(weeks: float, seed: int) -> Tuple[pd.DataFrame, CalibrationResult]:
    """A paired frame over *weeks* and a DriftWatch.calibrate result on its first 16 weeks + 1 day."""
    full = _paired_frame(weeks, seed=seed)
    cal = DriftWatch.calibrate(full[full.index < _T0 + pd.Timedelta(weeks=16, days=1)], _PAIRED)
    assert cal.status != InputStatus.DERIVED.value
    assert cal.model_coefficients is not None
    return full, cal


@pytest.fixture(scope="module")
def stepped_case() -> Tuple[pd.DataFrame, CalibrationResult]:
    """paired_case of test_drift_watch_replay.py, replayed over 16 weeks with a +3 step and a later -3 step."""
    full, cal = _calibrated_paired(30.0, seed=7)
    frame = full[full.index >= _T0 + pd.Timedelta(weeks=14)].copy()
    up = (frame.index >= frame.index[480]) & (frame.index < frame.index[1100])
    down = frame.index >= frame.index[1700]
    frame.loc[up, "temp_a"] += _STEP_C
    frame.loc[down, "temp_a"] -= _STEP_C
    assert len(frame) >= 12 * 168
    return frame, cal


# ── 3. Harness data ──────────────────────────────────────────────────────

async def _harness_inputs() -> Tuple[pd.DataFrame, DriftInputSpec, CalibrationResult, pd.Timestamp, pd.Timestamp]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            await _seed(session, 1)
            row = (await session.execute(
                select(DriftWatchInput).where(
                    DriftWatchInput.tenant_id == T,
                    DriftWatchInput.greenhouse_id == G,
                    DriftWatchInput.input_id == "temp_paired",
                )
            )).scalar_one()
            spec = dw.spec_from_dict(json.loads(row.spec_json))
            assert row.calibration_json is not None
            cal = CalibrationResult.from_dict(json.loads(row.calibration_json))
            params = dict(REQUESTS[2][1])
            assert REQUESTS[2][0] == "52 weeks"
            win_start = dt.datetime.fromisoformat(params["start"]).astimezone(dt.timezone.utc)
            win_end = dt.datetime.fromisoformat(params["end"]).astimezone(dt.timezone.utc)
            assert win_end == DATA_END
            frame = await load_hourly_frame(
                session, T, G,
                win_start - dt.timedelta(weeks=DRIFT_WATCH_BASELINE_WEEKS + 2),
                win_end + dt.timedelta(hours=1),
                _spec_columns(spec),
            )
    finally:
        await engine.dispose()
    return frame, spec, cal, pd.Timestamp(win_start), pd.Timestamp(win_end)


@pytest.fixture(scope="module")
def harness_case() -> Tuple[pd.DataFrame, DriftInputSpec, CalibrationResult, pd.Timestamp, pd.Timestamp]:
    """The timing harness's scope at 1 row per hour, and the frame of its 52-week request."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_harness_inputs())
    finally:
        loop.close()


def test_replay_equals_the_frozen_reference_on_the_harness_frame(
    harness_case: Tuple[pd.DataFrame, DriftInputSpec, CalibrationResult, pd.Timestamp, pd.Timestamp],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The route's 52-week frame: src equals the reference, whole frame and window."""
    frame, spec, cal, win_start, win_end = harness_case
    assert len(frame) > 10000
    assert spec.kind == InputKind.PAIRED_PROBES

    with _unchanged(frame, cal):
        old = ref.replay_series(frame, spec, cal)
        calls = _patch_refit_counter(monkeypatch)
        new = dw.replay_series(frame, spec, cal)
        monkeypatch.undo()
    _assert_replay_identical(new, old)
    assert len(calls) > 50, len(calls)
    assert (new["alarm_dir"] == "-").any()

    new_w, old_w = _both(frame, spec, cal, start=win_start, end=win_end)
    _assert_replay_identical(new_w, old_w)
    assert len(new_w) > 0

    if os.environ.get("DRIFT_SERIES_TIMING") == "1":
        reference_s: List[float] = []
        new_s: List[float] = []
        for _ in range(3):
            t0 = time.perf_counter()
            ref.replay_series(frame, spec, cal)
            reference_s.append(round(time.perf_counter() - t0, 3))
            t0 = time.perf_counter()
            dw.replay_series(frame, spec, cal)
            new_s.append(round(time.perf_counter() - t0, 3))
        print(f"\nreplay timing: reference_s={reference_s} new_s={new_s}", flush=True)


# ── 4. Refit boundaries ──────────────────────────────────────────────────

def test_replay_equals_the_reference_across_refits(
    stepped_case: Tuple[pd.DataFrame, CalibrationResult],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """16 weeks, +3 then -3 steps: the stored model changes many times; output identical."""
    frame, cal = stepped_case
    with _unchanged(frame, cal):
        old = ref.replay_series(frame, _PAIRED, cal)
        calls = _patch_refit_counter(monkeypatch)
        new = dw.replay_series(frame, _PAIRED, cal)
        monkeypatch.undo()
    _assert_replay_identical(new, old)
    assert len(new) > 0
    moved = [c for c in calls if c[1] != c[0]]
    assert len(moved) >= 3, len(moved)
    assert (new["alarm_dir"] == "+").any() and (new["alarm_dir"] == "-").any()


def test_replay_equals_the_reference_while_refits_are_refused(
    stepped_case: Tuple[pd.DataFrame, CalibrationResult],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refits refused: short baseline, a NaN stretch in the baseline, a flat scale, a virtual sensor."""
    frame, cal = stepped_case

    # (i) Starts with fewer than 200 hours of baseline: refused until it has them.
    short = frame.iloc[: 4 * 168].copy()
    with _unchanged(short, cal):
        old = ref.replay_series(short, _PAIRED, cal)
        calls = _patch_refit_counter(monkeypatch)
        new = dw.replay_series(short, _PAIRED, cal)
        monkeypatch.undo()
    _assert_replay_identical(new, old)
    assert len(new) > 0
    assert any(c[1] == c[0] for c in calls), "no refused refit in the short frame"

    # (ii) The baseline holds a 3-week stretch where the target is NaN.
    holed = frame.iloc[: 8 * 168].copy()
    holed.iloc[80:80 + 3 * 168, holed.columns.get_loc("temp_a")] = np.nan
    new, old = _both(holed, _PAIRED, cal)
    _assert_replay_identical(new, old)
    assert len(new) > 0

    # (iii) A flat scale: the residual is constant, so sigma is 0 and every refit is refused.
    idx = pd.date_range(_T0, periods=3 * 168, freq="1h")
    flat = pd.DataFrame({"temp_a": 22.0, "temp_b": 22.0, "outdoor": 10.0}, index=idx)
    flat_cal = _manual_cal(
        "temp_paired", InputKind.PAIRED_PROBES,
        coefs=[0.05, 0.0, 0.0], intercept=0.0,
        feats=["outdoor", "hour_sin", "hour_cos"], fill=[10.0, 0.0, 0.0],
    )
    new, old = _both(flat, _PAIRED, flat_cal)
    _assert_replay_identical(new, old)
    assert len(new) == len(flat)

    # (iv) virtual_sensor with a hand-built calibration, 6 weeks.
    rng = np.random.default_rng(11)
    vidx = pd.date_range(_T0, periods=6 * 168, freq="1h")
    x = rng.normal(0, 1.0, len(vidx))
    vdf = pd.DataFrame({"x": x, "y": 2.0 * x + 0.5 + rng.normal(0, 0.1, len(vidx))}, index=vidx)
    vdf.loc[vdf.index[700]:, "y"] += 1.0
    virt = DriftInputSpec("y_virtual", InputKind.VIRTUAL_SENSOR, "y", ["x"], 0.3)
    virt_cal = _manual_cal(
        "y_virtual", InputKind.VIRTUAL_SENSOR,
        coefs=[2.0, 0.0, 0.0], intercept=0.5,
        feats=["x", "hour_sin", "hour_cos"], fill=[0.0, 0.0, 0.0],
    )
    new, old = _both(vdf, virt, virt_cal)
    _assert_replay_identical(new, old)
    assert len(new) > 0


# ── 5. NaN hours, derived, physics, bounds ───────────────────────────────

def test_replay_equals_the_reference_with_nan_hours(
    stepped_case: Tuple[pd.DataFrame, CalibrationResult],
) -> None:
    """NaN target / second probe / covariate / first / last row, and an all-NaN target."""
    frame, cal = stepped_case
    nf = frame.iloc[: 5 * 168].copy()
    col = nf.columns.get_loc
    nf.iloc[[0, 30, 31, 400, len(nf) - 1], col("temp_a")] = np.nan
    nf.iloc[[50, 51, 600], col("temp_b")] = np.nan
    cov_only = [70, 300, 301, 650]
    nf.iloc[cov_only, col("outdoor")] = np.nan

    new, old = _both(nf, _PAIRED, cal)
    _assert_replay_identical(new, old)
    assert len(new) > 0
    out_ts = set(new["ts"])
    for i in (0, 30, 31, 400, len(nf) - 1, 50, 51, 600):
        assert nf.index[i] not in out_ts, i
    for i in cov_only:
        assert nf.index[i] in out_ts, i

    all_nan = nf.copy()
    all_nan["temp_a"] = np.nan
    new, old = _both(all_nan, _PAIRED, cal)
    assert len(new) == 0
    assert list(new.columns) == list(old.columns) == list(REPLAY_COLUMNS)
    assert list(new.dtypes) == list(old.dtypes)
    _assert_replay_identical(new, old)


def test_replay_equals_the_reference_for_a_derived_input(
    stepped_case: Tuple[pd.DataFrame, CalibrationResult],
) -> None:
    """DERIVED: no CUSUM, dev = residual - calibration mu."""
    frame, cal = stepped_case
    derived = dataclasses.replace(cal, status=InputStatus.DERIVED.value, scale_mu=0.37)
    sub = frame.iloc[: 4 * 168].copy()
    sub.iloc[[5, 9], sub.columns.get_loc("temp_a")] = np.nan
    new, old = _both(sub, _PAIRED, derived)
    _assert_replay_identical(new, old)
    assert len(new) > 0
    assert np.isnan(new["s_pos"].to_numpy(dtype="float64")).all()
    assert np.isnan(new["s_neg"].to_numpy(dtype="float64")).all()
    assert all(v is None for v in new["alarm_dir"])
    expected_dev = (new["residual"].to_numpy(dtype="float64") - 0.37)
    assert new["dev"].to_numpy(dtype="float64").tobytes() == expected_dev.tobytes()


def _physics_frame(hours: int) -> pd.DataFrame:
    rng = np.random.default_rng(5)
    idx = pd.date_range(_T0, periods=hours, freq="1h")
    t = 22.0 + 2.0 * np.sin(2 * np.pi * idx.hour.to_numpy() / 24.0) + rng.normal(0, 1.0, hours)
    rh = 70.0 + rng.normal(0, 3.0, hours)
    df = pd.DataFrame({"t": t, "rh": rh}, index=idx)
    df["hd"] = _tetens_hd(t, rh) + rng.normal(0, 0.3, hours)
    df.loc[df.index[300]:, "hd"] += 1.5
    df.iloc[[10, 11], df.columns.get_loc("hd")] = np.nan
    df.iloc[[20], df.columns.get_loc("rh")] = np.nan
    return df


def test_replay_equals_the_reference_for_a_physics_input() -> None:
    """physics never refits; Tetens reference; output identical."""
    df = _physics_frame(4 * 168)
    phys = DriftInputSpec("hd_physics", InputKind.PHYSICS, "hd", ["t", "rh", "hd"], 0.3)
    cal = dataclasses.replace(_manual_cal("hd_physics", InputKind.PHYSICS), scale_sigma=0.3)
    new, old = _both(df, phys, cal)
    _assert_replay_identical(new, old)
    assert len(new) > 0
    assert (new["alarm_dir"] == "+").any()


def test_replay_equals_the_reference_for_bounds_and_an_empty_frame(
    stepped_case: Tuple[pd.DataFrame, CalibrationResult],
) -> None:
    """start only, end only, naive start on an aware index, bounds outside the data, 0 rows."""
    frame, cal = stepped_case
    sub = frame.iloc[: 4 * 168].copy()
    mid = sub.index[300]
    cases: List[dict] = [
        {"start": mid},
        {"end": mid},
        {"start": mid.tz_localize(None)},
        {"start": sub.index[0] - pd.Timedelta(weeks=5), "end": sub.index[-1] + pd.Timedelta(weeks=5)},
        {"start": sub.index[-1] + pd.Timedelta(hours=1)},
        {"end": sub.index[0] - pd.Timedelta(hours=1)},
    ]
    for bounds in cases:
        new, old = _both(sub, _PAIRED, cal, **bounds)
        _assert_replay_identical(new, old)
    new, _ = _both(sub, _PAIRED, cal, start=mid.tz_localize(None))
    assert len(new) > 0 and new["ts"].iloc[0] == mid

    empty = sub.iloc[:0].copy()
    new, old = _both(empty, _PAIRED, cal)
    assert len(new) == 0
    _assert_replay_identical(new, old)


# ── 6. The upload path ───────────────────────────────────────────────────

def test_update_equals_the_frozen_reference_hourly_and_in_weekly_batches(
    stepped_case: Tuple[pd.DataFrame, CalibrationResult],
) -> None:
    """DriftWatch.update of src and update of the reference: equal events and state after every call."""
    frame, cal = stepped_case
    emitted = 0
    for batch in (1, 168):
        with _unchanged(frame, cal):
            new_state = DriftWatch.init_state(cal)
            old_state = DriftWatch.init_state(cal)
            for end in range(batch, len(frame) + batch, batch):
                part = frame.iloc[:end]
                new_ev = DriftWatch.update(new_state, part, _PAIRED)
                old_ev = ref.update(old_state, part, _PAIRED)
                _assert_events_identical(new_ev, old_ev)
                _assert_states_identical(new_state, old_state)
                emitted += len(new_ev)
        assert new_state.last_refit_ts is not None
        assert new_state.last_processed_ts == str(frame.index[-1])
    assert emitted > 0
