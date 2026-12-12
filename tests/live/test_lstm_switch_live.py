"""ADR-055 D-B4: live with ``LSTM_VAE_ENABLED=false``.

The resolver reports ``disabled`` and looks nothing up (no session, no
checkpoint lookup, no ``torch.load``); a measured-mode tick still runs the
rules and says ``lstm_skip_reason == "lstm_disabled"``. With the switch on the
same fakes give today's behaviour, so every test here can fail.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest

import src.config
from src.api.services.detector_cache import NoActiveModelError
from src.config import SEQ_LEN
from src.live.detector_resolver import (
    DETECTOR_STATE_DISABLED,
    DETECTOR_STATE_READY,
    DetectorResolver,
)
from src.live.events import LiveReadingEvent
from src.live.scoring import LiveScorer
from src.models.scoring import STREAM_PROFILE

MEASURED = replace(STREAM_PROFILE, legacy_live_require_all_channels=False)
TENANT = "lv3-tenant"
GH = "gh"


class _NullSession:
    async def __aenter__(self) -> "_NullSession":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False


def _collaborators(
    *, checkpoint_error: Optional[BaseException] = None,
) -> tuple[MagicMock, AsyncMock, MagicMock]:
    """Spies for the resolver's three injected collaborators."""
    session_factory = MagicMock(side_effect=lambda: _NullSession())
    if checkpoint_error is None:
        checkpoint_resolver = AsyncMock(return_value="db://model_artifacts/ckpt")
    else:
        checkpoint_resolver = AsyncMock(side_effect=checkpoint_error)
    detector_loader = MagicMock(return_value=MagicMock(name="detector"))
    return session_factory, checkpoint_resolver, detector_loader


def _resolver(
    session_factory: Any, checkpoint_resolver: Any, detector_loader: Any,
) -> DetectorResolver:
    return DetectorResolver(
        TENANT,
        session_factory=session_factory,
        checkpoint_resolver=checkpoint_resolver,
        detector_loader=detector_loader,
    )


class _FakeEnrichment:
    """Records rule evaluations; no DB, no pipeline, no explain run."""

    def __init__(self) -> None:
        self.evaluate_rules = AsyncMock(return_value=None)
        self.spawn = MagicMock()
        self.tasks: set = set()

    async def close(self) -> None:
        return None


class _FakeEpisodes:
    async def aclose(self) -> None:
        return None


def _scorer(resolver: DetectorResolver, enrichment: _FakeEnrichment) -> LiveScorer:
    return LiveScorer(
        tenant_id=TENANT,
        greenhouse_id=GH,
        hub=MagicMock(),
        resolver=resolver,
        enrichment=enrichment,  # type: ignore[arg-type]
        profile=MEASURED,
        episodes=_FakeEpisodes(),  # type: ignore[arg-type]
    )


async def _feed_full_window(scorer: LiveScorer) -> None:
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for n in range(SEQ_LEN):
        await scorer.score(
            LiveReadingEvent(
                seq=f"lv3-{n}",
                timestamp=start + timedelta(minutes=n),
                tenant_id=TENANT,
                greenhouse_id=GH,
                channels={
                    "temperature": 21.0 + 0.01 * n,
                    "humidity": 70.0,
                    "co2": 600.0,
                    "light": 200.0,
                },
                sources={k: "t" for k in ("temperature", "humidity", "co2", "light")},
            )
        )


@pytest.mark.asyncio
async def test_disabled_resolver_does_no_lookup_and_reports_disabled(monkeypatch) -> None:
    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", False)
    session_factory, checkpoint_resolver, detector_loader = _collaborators()
    resolver = _resolver(session_factory, checkpoint_resolver, detector_loader)

    assert await resolver.resolve() is None
    assert resolver.state == DETECTOR_STATE_DISABLED == "disabled"
    assert not resolver.has_detector

    assert await resolver.resolve() is None
    assert resolver.state == "disabled"

    session_factory.assert_not_called()
    checkpoint_resolver.assert_not_called()
    checkpoint_resolver.assert_not_awaited()
    detector_loader.assert_not_called()


@pytest.mark.asyncio
async def test_enabled_resolver_is_unchanged(monkeypatch) -> None:
    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", True)
    session_factory, checkpoint_resolver, detector_loader = _collaborators()
    resolver = _resolver(session_factory, checkpoint_resolver, detector_loader)

    detector = await resolver.resolve()

    assert detector is detector_loader.return_value
    assert resolver.state == DETECTOR_STATE_READY == "ready"
    session_factory.assert_called_once()
    checkpoint_resolver.assert_awaited_once()
    detector_loader.assert_called_once_with("db://model_artifacts/ckpt")


@pytest.mark.asyncio
async def test_disabled_live_tick_runs_rules_and_says_lstm_disabled(monkeypatch) -> None:
    # Switch off: the tick of the full window runs the rules, the LSTM is
    # skipped as "lstm_disabled" and nothing is looked up.
    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", False)
    session_factory, checkpoint_resolver, detector_loader = _collaborators()
    enrichment = _FakeEnrichment()
    scorer = _scorer(
        _resolver(session_factory, checkpoint_resolver, detector_loader), enrichment,
    )
    await _feed_full_window(scorer)
    await scorer.close()

    assert enrichment.evaluate_rules.await_count == 1
    assert enrichment.evaluate_rules.await_args.kwargs.get("measured_only") is True
    assert scorer.lstm_skip_reason == "lstm_disabled"
    assert scorer.detector_state == "disabled"
    session_factory.assert_not_called()
    detector_loader.assert_not_called()

    # Switch on, the resolver finds no model: today's "no_model".
    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", True)
    session_factory, checkpoint_resolver, detector_loader = _collaborators(
        checkpoint_error=NoActiveModelError("no deployment"),
    )
    enrichment_on = _FakeEnrichment()
    scorer_on = _scorer(
        _resolver(session_factory, checkpoint_resolver, detector_loader), enrichment_on,
    )
    await _feed_full_window(scorer_on)
    await scorer_on.close()

    assert enrichment_on.evaluate_rules.await_count == 1
    assert scorer_on.lstm_skip_reason == "no_model"
    assert scorer_on.detector_state == "missing"
    checkpoint_resolver.assert_awaited_once()
