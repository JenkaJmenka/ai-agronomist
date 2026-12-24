"""ADR-014 B7: the upload window-rule stages (``window_stages``).

Three properties, on the December demo fixture (it has the climate columns
the setpoint rules read):

* each stage, switched on alone, gives the same hits whether the file is
  one portion, small sync portions (carries passed in memory) or async-style
  portions (tail rebuilt from the overlap rows, every carry through JSON);
  every hit also equals that rule's window vote on the window ending at
  the row;
* with ``BATCH_PROFILE`` only the noise stage runs (user decision
  2026-11-30) and the carried state serialises exactly as before B7;
* a stored state that still has the carry key of the removed upload diurnal
  stage (ADR-106) is read as if the key were absent.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pandas as pd
import pytest

from src.api.services.cold_run_upload import _read_chunks, _strip_raw_records
from src.config import SENSOR_NAMES, SEQ_LEN
from src.models.band_breach_detector import BAND_TYPE_TO_VOTE
from src.models.scoring import BATCH_PROFILE, NoiseBaseline, ScoringContext
from src.models.scoring import votes, window_rules
from src.models.scoring import window_stages as ws
from src.models.scoring.stream_stages import (
    RollingZState,
    SpikeTailState,
    UploadStreamState,
    score_upload_stream,
)
from src.vendors.csv_adapter import CSVAdapter, parse_raw_rows
from tests.parity._golden_corpus import DEC_CSV

WHOLE = 100_000
SYNC_SIZE = 97
ASYNC_SIZE = 701
VOTE_STRIDE = 5


def _profile(rule: str | None) -> Any:
    """BATCH with one B7 rule on; rolling z / stuck off (not under test here)."""
    flags = {f"legacy_{r}_rule_enabled": r == rule for r in ws.RULE_ORDER}
    return dataclasses.replace(
        BATCH_PROFILE, legacy_rolling_z_enabled=False, legacy_duration_stuck_enabled=False, **flags
    )


def _ctx(profile: Any) -> ScoringContext:
    return ScoringContext(tenant_id="b7", greenhouse_id="gh", profile=profile,
                          sequence_timestamp=pd.Timestamp("2026-12-14T00:00:00Z").to_pydatetime())


def _portions(path: Path, size: int) -> Iterator[tuple[pd.DataFrame | None, list[dict[str, Any]]]]:
    """(normalised chunk, raw records), as ``run_cold_run_upload`` reads them."""
    adapter = CSVAdapter({"filepath": str(path)})
    adapter.connect()
    for raw_chunk in _read_chunks(str(path), size, adapter._csv_props):
        if raw_chunk.empty:
            continue
        raw_df, _ = parse_raw_rows(raw_chunk)
        yield adapter.normalize(raw_chunk), _strip_raw_records(raw_df)


def _initial() -> UploadStreamState:
    return UploadStreamState(rolling_z=RollingZState(), spike_tail=SpikeTailState(SEQ_LEN - 1))


def _stream(profile: Any, size: int, *, async_hop: bool) -> list[ws.WindowRuleHit]:
    """Window-rule hits over the fixture in ``size``-row portions.

    ``async_hop`` rebuilds the tail from the previous portion's last
    ``SEQ_LEN - 1`` normalised rows (the message's ``overlap_rows``) and
    sends the whole state through JSON at every boundary.
    """
    state, hits, overlap = _initial(), [], None
    for frame, raw in _portions(DEC_CSV, size):
        if async_hop:
            data = json.loads(json.dumps(state.to_dict()))
            state = dataclasses.replace(
                UploadStreamState.from_dict(data),
                spike_tail=SpikeTailState.from_frame(overlap, SEQ_LEN - 1),
            )
        out, state = score_upload_stream(frame, raw, state, _ctx(profile), profile)
        hits.extend(out.window_rule_hits)
        overlap = frame if overlap is None else pd.concat([overlap, frame], ignore_index=True)
        overlap = overlap.iloc[-(SEQ_LEN - 1):].reset_index(drop=True)
    return hits


def _window_vote(rule: str, window: np.ndarray, ctx: ScoringContext) -> list[tuple[str, tuple]]:
    if rule == ws.NOISE_RULE:
        result = votes.noise_vote(window, ctx, ctx.profile)
    elif rule == ws.CHANGE_POINT_RULE:
        result = votes.change_point_vote(window, ctx, ctx.profile)
    elif rule == ws.SETPOINT_RULE:
        result = window_rules.setpoint_votes(window, ctx, ctx.profile)
    else:
        found = window_rules.band_findings(window, ctx, ctx.profile).findings
        return [(BAND_TYPE_TO_VOTE[f["anomaly_type"]], tuple(f["affected_sensors"])) for f in found]
    return [(k, tuple(v)) for k, v in result.votes.items()]


@pytest.mark.parametrize("rule", ws.RULE_ORDER)
def test_stage_is_chunk_and_async_invariant(rule: str) -> None:
    """Same hits for 1 portion, 97-row sync and 701-row async portions."""
    profile = _profile(rule)
    whole = _stream(profile, WHOLE, async_hop=False)
    assert whole, f"{rule}: the fixture must exercise the stage"
    assert {h.rule for h in whole} == {rule}
    assert _stream(profile, SYNC_SIZE, async_hop=False) == whole
    assert _stream(profile, ASYNC_SIZE, async_hop=True) == whole
    # Every VOTE_STRIDE-th row: the stage equals the window vote on that row.
    frame, raw = next(_portions(DEC_CSV, WHOLE))
    raw_by = {}
    for record in raw:
        raw_by.setdefault(record["timestamp"], record)
    vote_profile = dataclasses.replace(profile, legacy_window_rules_enabled=True,
                                       noise_baseline=NoiseBaseline.FIXED, climate_context=True)
    values = frame.loc[:, SENSOR_NAMES].to_numpy(dtype=float)
    by_label: dict[str, list[tuple[str, tuple]]] = {}
    for hit in whole:
        by_label.setdefault(hit.timestamp, []).append((hit.vote_key, hit.sensors))
    for pos in range(SEQ_LEN - 1, len(frame), VOTE_STRIDE):
        stamp = frame["timestamp"].iloc[pos]
        label = stamp.isoformat()
        ctx = ScoringContext(tenant_id="b7", greenhouse_id="gh", profile=vote_profile,
                             sequence_timestamp=stamp.to_pydatetime(), climate=raw_by.get(label))
        expected = _window_vote(rule, values[pos - SEQ_LEN + 1: pos + 1], ctx)
        assert by_label.get(label, []) == expected, (rule, label)


def test_batch_profile_runs_only_the_noise_stage() -> None:
    """BATCH_PROFILE runs only the noise stage (user decision 2026-11-30).

    The other three B7 stages stay off: only noise hits, and the stream
    state serialises exactly as before B7.
    """
    assert BATCH_PROFILE.legacy_noise_rule_enabled
    assert not any(getattr(BATCH_PROFILE, f"legacy_{rule}_rule_enabled")
                   for rule in ws.RULE_ORDER if rule != ws.NOISE_RULE)
    state = UploadStreamState.initial(SEQ_LEN)
    ctx = _ctx(BATCH_PROFILE)
    for frame, raw in _portions(DEC_CSV, ASYNC_SIZE):
        out, state = score_upload_stream(frame, raw, state, ctx, BATCH_PROFILE)
        assert {hit.rule for hit in out.window_rule_hits} <= {ws.NOISE_RULE}
        assert set(state.to_dict()) == {"rolling_z", "spike_tail", "stuck"}


def test_stream_state_ignores_a_stale_diurnal_key() -> None:
    """A stored state with the removed upload diurnal stage's key still loads.

    States written before ADR-106 may hold a ``"diurnal"`` key; reading one
    must not fail and must give the same state as without that key.
    """
    clean = json.loads(json.dumps(UploadStreamState.initial(SEQ_LEN).to_dict()))
    stale = {**clean, "diurnal": {"days": [], "open_date": "2026-12-01",
                                  "open_hours": [0], "open_values": {"temperature": [21.0]}}}
    assert UploadStreamState.from_dict(stale) == UploadStreamState.from_dict(clean)
    assert set(UploadStreamState.from_dict(stale).to_dict()) == set(clean)


@pytest.mark.parametrize(
    ("extra", "fires"),
    [({}, False), ({"calculated_ventilation_temp": 20.0}, True),
     ({"calculated_ventilation_temp": 20.0, "light": 900.0}, False)],
    ids=["heating-setpoint-only", "ventilation-setpoint", "ventilation-setpoint-sunny"],
)
def test_setpoint_stage_over_heating_needs_a_ventilation_setpoint(extra: dict, fires: bool) -> None:
    """Upload stage: air 7 °C above the heating setpoint at night is not over-heating.

    The raw records carry what a Priva-style export gives (heating setpoint,
    outdoor temp, light). Over-heating needs a ventilation setpoint, and the
    canonical ``light`` channel explains an overshoot in the sun.
    """
    n = SEQ_LEN + 10
    stamps = pd.date_range("2026-07-10T22:00:00Z", periods=n, freq="5min")
    rng = np.random.default_rng(0)
    frame = pd.DataFrame({"timestamp": stamps, "temperature": 25.0 + rng.normal(0, 0.05, n),
                          "humidity": 70.0 + rng.normal(0, 0.5, n), "co2": 420.0, "light": 0.0})
    raw = [{"timestamp": ts.isoformat(), "calculated_heating_temp": 18.0, "outdoor_temp": 15.0,
            "light": 0.0, **extra} for ts in stamps]
    profile = _profile(ws.SETPOINT_RULE)
    hits = ws.window_rule_stages(frame, raw, (), {}, SEQ_LEN - 1, _ctx(profile), profile)
    over = [h for h in hits if h.vote_key == "over_heating"]
    assert len(over) == (n - SEQ_LEN + 1 if fires else 0)
    assert not [h for h in hits if h.vote_key == "under_heating"]
