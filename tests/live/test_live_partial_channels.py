"""ADR-016 §1.1: live rules run on the channels a site measures.

``legacy_live_require_all_channels`` False is the new behaviour; the profile is
built with ``dataclasses.replace`` so the shipped default changes no test. The
rule pipeline is the real one on real fixture rows (December stuck-humidity
file), with a scratch SQLite database. The LSTM forward pass is patched.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Iterable, Optional
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from src.config import SENSOR_NAMES
from src.live.enrichment import EnrichmentRunner
from src.live.events import LiveReadingEvent
from src.live.persistence import _event_to_raw_row, _event_to_row
from src.live.scoring import LiveScorer
from src.models.scoring import STREAM_PROFILE
from tests.live.test_rules_every_tick_b4 import _Hub, _Resolver, scratch_db  # noqa: F401
from tests.parity._golden_corpus import DEC_CSV, _climate_frame

MEASURED = replace(STREAM_PROFILE, legacy_live_require_all_channels=False)
LEGACY = replace(STREAM_PROFILE, legacy_live_require_all_channels=True)
TICKS = 140  # the December file's humidity freeze is inside this span


async def _replay(
    tenant: str,
    profile: Any,
    channels: Iterable[str],
    *,
    model: bool,
) -> tuple[_Hub, list[LiveReadingEvent], LiveScorer, MagicMock, MagicMock]:
    """Feed the stuck-humidity file, sending only ``channels``, to a real scorer."""
    hub = _Hub()
    resolver = _Resolver(MagicMock() if model else None)
    enrichment = EnrichmentRunner(tenant_id=tenant, greenhouse_id="gh", hub=hub, resolver=resolver)
    spawn = MagicMock()
    enrichment.spawn = spawn
    scorer = LiveScorer(
        tenant_id=tenant, greenhouse_id="gh", hub=hub, resolver=resolver,
        enrichment=enrichment, profile=profile,
    )
    forward = MagicMock(return_value=(0.01, np.array([0.0, 0.0, 0.0, 0.0])))
    frame = _climate_frame(DEC_CSV).iloc[:TICKS]
    sent = list(channels)
    scored: list[LiveReadingEvent] = []
    with patch.dict(LiveScorer.score.__globals__, {"forward_pass_sync": forward}):
        for n, (ts, row) in enumerate(
            zip(frame["timestamp"], frame.loc[:, SENSOR_NAMES].to_numpy())
        ):
            values = dict(zip(SENSOR_NAMES, (float(v) for v in row)))
            channels_now = {k: values[k] for k in sent}
            scored.append(
                await scorer.score(
                    LiveReadingEvent(
                        seq=f"{tenant}-{n}", timestamp=ts.to_pydatetime(), tenant_id=tenant,
                        greenhouse_id="gh", channels=channels_now,
                        sources={k: "t" for k in sent},
                    )
                )
            )
    await scorer.close()
    return hub, scored, scorer, spawn, forward


@pytest.mark.asyncio
async def test_site_with_only_temperature_and_humidity_gets_rule_findings(scratch_db) -> None:  # noqa: F811
    """No CO2, no light, a model deployed: the freeze is an episode, the LSTM is skipped."""
    hub, scored, scorer, spawn, forward = await _replay(
        "pc-trh", MEASURED, ("temperature", "humidity"), model=True,
    )
    anomalies = hub.of("anomaly")
    assert len(anomalies) == 1
    assert "humidity" in anomalies[0].affected_channels
    assert "co2" not in anomalies[0].affected_channels
    assert "light" not in anomalies[0].affected_channels
    forward.assert_not_called()
    assert all(e.anomaly_score is None for e in scored)
    assert scorer.lstm_skip_reason == "missing_channels:co2,light"
    assert not spawn.called, "the explain run needs the LSTM, so a rules-only episode skips it"


@pytest.mark.asyncio
async def test_no_model_deployed_still_gets_rule_findings(scratch_db) -> None:  # noqa: F811
    """Four channels, no model: the rules run and the tick says why there is no score."""
    hub, scored, scorer, _, forward = await _replay(
        "pc-nomodel", MEASURED, SENSOR_NAMES, model=False,
    )
    assert len(hub.of("anomaly")) == 1
    forward.assert_not_called()
    assert scorer.lstm_skip_reason == "no_model"

    # The legacy warm-up is unchanged: with no model nothing runs at all.
    legacy_hub, _, legacy, _, _ = await _replay(
        "pc-nomodel-legacy", LEGACY, SENSOR_NAMES, model=False,
    )
    assert legacy_hub.of("anomaly") == [] and legacy.lstm_skip_reason is None


@pytest.mark.asyncio
async def test_lstm_skipped_with_reason_when_a_model_input_is_missing(scratch_db) -> None:  # noqa: F811
    """CO2 missing: rules only with the reason named. All four present: the LSTM scores."""
    _, scored, scorer, _, forward = await _replay(
        "pc-noco2", MEASURED, ("temperature", "humidity", "light"), model=True,
    )
    forward.assert_not_called()
    assert scorer.lstm_skip_reason == "missing_channels:co2"
    assert all(e.anomaly_score is None for e in scored)

    _, full, full_scorer, _, full_forward = await _replay(
        "pc-all", MEASURED, SENSOR_NAMES, model=True,
    )
    assert full_forward.called
    assert full_scorer.lstm_skip_reason is None
    assert [e.anomaly_score for e in full if e.anomaly_score is not None]


@pytest.mark.asyncio
async def test_no_invented_value_is_persisted_or_published(scratch_db) -> None:  # noqa: F811
    """An absent channel stays absent on the event, the canonical row and the raw row."""
    _, scored, _, _, _ = await _replay(
        "pc-persist", MEASURED, ("temperature", "humidity"), model=False,
    )
    for event in scored:
        assert set(event.channels) == {"temperature", "humidity"}
        assert _event_to_row(event) is None, "no sensor_readings row with a made-up CO2"
        raw: Optional[dict[str, Any]] = _event_to_raw_row(event)
        assert raw is not None and set(raw["data"]) == {"temperature", "humidity"}
        assert all(np.isfinite(v) for v in raw["data"].values())
