"""Upload precision flags (``src/config.py`` "Upload precision" block).

* ``legacy_noise_daylight_fixed_baseline`` False raises the batch noise ratio
  threshold by ``NOISE_DAYLIGHT_BASELINE_FACTOR`` in windows whose mean light
  is above ``NOISE_DAYLIGHT_LIGHT_WM2``; darker windows are scored as today.
* ``legacy_rolling_z_exogenous_columns`` False leaves outdoor-weather columns
  out of rolling z and keeps every greenhouse column.
* With both False, the upload stream is still chunk and async invariant.

Both flags are False on ``BATCH_PROFILE`` (user decision 2026-12-05) and
True on ``STREAM_PROFILE`` and ``API_PROFILE``, whose paths do not run either
stage. Tests that compare the two behaviours set both values explicitly.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import numpy as np
import pandas as pd

from src.config import NOISE_DAYLIGHT_LIGHT_WM2, SEQ_LEN
from src.models.scoring import API_PROFILE, BATCH_PROFILE, STREAM_PROFILE, ScoringContext
from src.models.scoring import window_stages as ws
from src.models.scoring.stream_stages import (
    RollingZState,
    SpikeTailState,
    UploadStreamState,
    rolling_z_stage,
    score_upload_stream,
)
from tests.models.test_scoring_window_stages_b7 import ASYNC_SIZE, SYNC_SIZE, WHOLE, _portions
from tests.parity._golden_corpus import JULY_CSV

_ROWS = 400
_DAY = NOISE_DAYLIGHT_LIGHT_WM2 * 2.0
_DARK = 0.0


def _noise_only(daylight_legacy: bool) -> Any:
    """BATCH with only the noise stage on and the daylight flag as given."""
    return dataclasses.replace(
        BATCH_PROFILE,
        legacy_rolling_z_enabled=False,
        legacy_duration_stuck_enabled=False,
        legacy_noise_rule_enabled=True,
        legacy_noise_daylight_fixed_baseline=daylight_legacy,
    )


def _ctx(profile: Any) -> ScoringContext:
    return ScoringContext(tenant_id="up", greenhouse_id="gh", profile=profile,
                          sequence_timestamp=pd.Timestamp("2026-07-01T00:00:00Z").to_pydatetime())


def _noise_rows(sigma: float, light: float, profile: Any) -> int:
    """Rows the noise stage flags on temperature for white noise of ``sigma`` °C."""
    rng = np.random.default_rng(5)
    frame = pd.DataFrame({
        "timestamp": pd.date_range("2026-07-01", periods=_ROWS, freq="5min", tz="UTC"),
        "temperature": 24.0 + rng.normal(0.0, sigma, _ROWS),
        "humidity": np.full(_ROWS, 70.0),
        "co2": np.full(_ROWS, 400.0),
        "light": np.full(_ROWS, light),
    })
    hits, _ = ws.window_rule_stages(frame, [], [], {}, SEQ_LEN - 1, None, _ctx(profile), profile)
    return sum("temperature" in h.sensors for h in hits)


def test_daylight_flag_scales_only_bright_windows() -> None:
    """Legacy: light is ignored. New: bright moderate noise drops, dark and large stay."""
    legacy, scaled = _noise_only(True), _noise_only(False)
    dark_moderate = _noise_rows(0.5, _DARK, legacy)
    assert dark_moderate > 0, "sigma 0.5 °C must fire at the fixed ratio"
    assert _noise_rows(0.5, _DAY, legacy) == dark_moderate
    assert _noise_rows(0.5, _DARK, scaled) == dark_moderate
    bright_moderate = _noise_rows(0.5, _DAY, scaled)
    assert bright_moderate < dark_moderate / 2
    # sigma 1 °C is the accuracy-gate noise: still found in daylight.
    assert _noise_rows(1.0, _DAY, scaled) >= 0.9 * _noise_rows(1.0, _DARK, scaled)
    # A non-finite light window keeps the fixed threshold.
    assert _noise_rows(0.5, float("nan"), scaled) == dark_moderate


def test_exogenous_flag_drops_only_outdoor_weather_columns() -> None:
    """Outdoor temperature and wind leave rolling z; greenhouse columns stay and fire."""
    n = 600
    stamps = pd.date_range("2026-07-01", periods=n, freq="5min", tz="UTC")
    rng = np.random.default_rng(3)
    base = {c: 20.0 + rng.normal(0.0, 0.2, n) for c in
            ("temperature", "outdoor_temp", "wind_speed", "measured_pipe_1_temp")}
    for column in base:
        base[column][400:405] += 30.0  # an excursion on every column
    rows = [{"timestamp": t.isoformat(), **{c: float(v[i]) for c, v in base.items()}}
            for i, t in enumerate(stamps)]
    hit_columns = {}
    for legacy in (True, False):
        profile = dataclasses.replace(BATCH_PROFILE, legacy_rolling_z_exogenous_columns=legacy)
        hits, state = rolling_z_stage(rows, RollingZState(), profile)
        hit_columns[legacy] = ({h.column for h in hits}, set(state.columns or ()))
    assert hit_columns[True] == ({"temperature", "outdoor_temp", "wind_speed", "measured_pipe_1_temp"},) * 2
    assert hit_columns[False] == ({"temperature", "measured_pipe_1_temp"},) * 2


def _stream(profile: Any, size: int, *, async_hop: bool) -> tuple[list, list]:
    """(window-rule hits, rolling-z hits) over the July fixture in portions."""
    state = UploadStreamState(rolling_z=RollingZState(), spike_tail=SpikeTailState(SEQ_LEN - 1))
    window_hits: list = []
    z_hits: list = []
    overlap = None
    for frame, raw in _portions(JULY_CSV, size):
        if async_hop:
            data = json.loads(json.dumps(state.to_dict()))
            state = dataclasses.replace(UploadStreamState.from_dict(data),
                                        spike_tail=SpikeTailState.from_frame(overlap, SEQ_LEN - 1))
        out, state = score_upload_stream(frame, raw, state, _ctx(profile), profile)
        window_hits.extend(out.window_rule_hits)
        z_hits.extend(out.rolling_z_hits)
        overlap = frame if overlap is None else pd.concat([overlap, frame], ignore_index=True)
        overlap = overlap.iloc[-(SEQ_LEN - 1):].reset_index(drop=True)
    return window_hits, z_hits


def test_new_behaviour_is_chunk_and_async_invariant_and_changes_july() -> None:
    """Both flags False: same hits for 1, 97-row sync and 701-row async portions."""
    new = dataclasses.replace(BATCH_PROFILE, legacy_duration_stuck_enabled=False,
                              legacy_noise_daylight_fixed_baseline=False,
                              legacy_rolling_z_exogenous_columns=False)
    whole = _stream(new, WHOLE, async_hop=False)
    assert _stream(new, SYNC_SIZE, async_hop=False) == whole
    assert _stream(new, ASYNC_SIZE, async_hop=True) == whole
    legacy = _stream(dataclasses.replace(BATCH_PROFILE, legacy_duration_stuck_enabled=False,
                                         legacy_noise_daylight_fixed_baseline=True,
                                         legacy_rolling_z_exogenous_columns=True),
                     WHOLE, async_hop=False)
    # The July fixture is sunny: the daylight scale must remove noise hits.
    assert len(whole[0]) < len(legacy[0])
    assert not any(h.column in ("outdoor_temp", "wind_speed") for h in whole[1])


def test_profile_defaults_new_on_batch_only() -> None:
    """Batch runs the new behaviour; stream and api keep the legacy value."""
    assert BATCH_PROFILE.legacy_noise_daylight_fixed_baseline is False
    assert BATCH_PROFILE.legacy_rolling_z_exogenous_columns is False
    for profile in (STREAM_PROFILE, API_PROFILE):
        assert profile.legacy_noise_daylight_fixed_baseline is True
        assert profile.legacy_rolling_z_exogenous_columns is True
