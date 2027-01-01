"""Shared helpers of the drift series route tests (ADR-118 D10, task DP-5).

Used by ``test_drift_watch_series_route.py``, ``test_drift_watch_series_cache.py``,
``test_drift_watch_series_offload.py`` and ``test_drift_watch_series_timing.py``.
Imports nothing from those files, so no import cycle can form.

``default_window_frame`` and ``direct_replay_points`` work on the seeded scope
of the alert-writer tests (``T``, ``G``, input ``temp_paired``) and rebuild,
outside the route, what the route builds for its default window (the 13 weeks
up to the input's last processed timestamp).
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
from typing import Any

import pandas as pd
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.drift_watch_service import _spec_columns, load_hourly_frame
from src.config import DRIFT_WATCH_BASELINE_WEEKS
from src.db.models import DriftWatchInput
from src.models.drift_watch import (
    CalibrationResult,
    DriftInputSpec,
    replay_series,
    spec_from_dict,
)
from tests.api.test_drift_watch_alert_writer import G, T

TIMING_LOGGER = "src.api.routes.drift_watch"
TIMING_PREFIX = "drift-watch series timing:"


def timing_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The route's timing lines captured so far, oldest first."""
    return [
        rec.getMessage() for rec in caplog.records
        if rec.name == TIMING_LOGGER and rec.getMessage().startswith(TIMING_PREFIX)
    ]


def field(line: str, key: str) -> str:
    """The value of ``key=value`` in a timing line; fails when the key is missing."""
    m = re.search(rf"(?:^|\s){key}=(\S+)(?:\s|$)", line)
    assert m is not None, f"{key} missing from {line!r}"
    return m.group(1)


async def _default_window(
    s: AsyncSession,
) -> tuple[DriftInputSpec, CalibrationResult, dt.datetime, dt.datetime, pd.DataFrame]:
    row = (
        await s.execute(
            select(DriftWatchInput).where(
                DriftWatchInput.tenant_id == T,
                DriftWatchInput.greenhouse_id == G,
                DriftWatchInput.input_id == "temp_paired",
            )
        )
    ).scalar_one()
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
    return spec, cal, win_start, win_end, frame


async def default_window_frame(s: AsyncSession) -> pd.DataFrame:
    """The hourly frame the route replays for the default window."""
    return (await _default_window(s))[4]


async def direct_replay_points(s: AsyncSession) -> list[dict[str, Any]]:
    """The default window's points, replayed directly and shaped like the body's."""
    spec, cal, win_start, win_end, frame = await _default_window(s)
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
