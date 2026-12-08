from datetime import datetime, timezone

import pytest
from pydantic import BaseModel

from src.api.services.llm.errors import LlmHttpError
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import EpisodeEvidence, EvidencePack, LlmRequest, LlmResponse

TENANT = "tenant_acme_77"
GREENHOUSE = "gh_north_42"


class Answer(BaseModel):
    cause_code: str
    refs: list[str]


def make_pack(**episode_overrides) -> EvidencePack:
    ep = dict(
        ref="ev1", path="live", detector_ids=["rule"], channels=["air_temp"],
        onset=datetime(2026, 1, 1, tzinfo=timezone.utc), duration_minutes=30.0, ongoing=False,
    )
    ep.update(episode_overrides)
    return EvidencePack(episode=EpisodeEvidence(**ep))


def make_req(pack: EvidencePack | None = None) -> LlmRequest:
    return LlmRequest(
        task="f1_explain", system="sys", evidence=pack or make_pack(), output_schema=Answer,
        max_output_tokens=100, timeout_s=5.0,
    )


class FakeProvider:
    name = "anthropic"

    def __init__(self, outcomes=None):
        self.outcomes = list(outcomes or [])
        self.calls = 0
        self.payloads: list[str] = []

    async def complete(self, req):
        self.calls += 1
        self.payloads.append(req.payload_json)
        out = self.outcomes.pop(0) if self.outcomes else GOOD
        if isinstance(out, Exception):
            raise out
        return out


GOOD = LlmResponse(
    parsed=None, raw_text='{"cause_code":"x","refs":["ev1"]}', provider="anthropic", model="m",
    input_tokens=3, output_tokens=4, latency_ms=1, finish_reason="end_turn",
)


async def _nosleep(_):
    return None


@pytest.fixture
def settings():
    return LlmSettings(enabled=True, max_retries=2, pseudonym_key="k")


@pytest.fixture
def make_gateway(settings):
    def _make(provider, **overrides):
        s = LlmSettings(**{**settings.__dict__, **overrides})
        return LlmGateway(s, provider=provider, sleep=_nosleep)
    return _make


__all__ = ["LlmHttpError"]
