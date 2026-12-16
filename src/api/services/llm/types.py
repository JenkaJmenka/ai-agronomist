"""Provider-neutral LLM types and the typed evidence packs (ADR-018 §3.1, §4.1; ADR-041 §5.2; ADR-064 §4.2).

ADR-085 §3.5: the F1 pack's optional ``repeats`` item is left out of ``hash_json()``,
the serialisation the F1 re-queue and the consumer's skip hash.

Nothing Anthropic-specific lives here. The packs (F1's EvidencePack, F2's
MappingEvidencePack, the relation proposer's RelationEvidencePack) are the only things a builder may fill; ``extra='forbid'``
rejects any other key.
"""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.api.services.llm.errors import LlmConfigError
from src.api.services.llm.settings import LlmSettings

LlmTask = Literal["f1_explain", "f2_map", "f4_chat", "relation_hypotheses", "ai_review"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Item(_Strict):
    """An evidence item. ``ref`` is its stable local reference (ev1, ev2, ...)."""

    ref: str = Field(pattern=r"^ev[0-9]+$")


# --- §4.1 allowlist -------------------------------------------------------


class EpisodeEvidence(_Item):
    path: Literal["upload", "live"]
    detector_ids: list[str]
    fault_label: str | None = None
    channels: list[str]
    onset: datetime
    end: datetime | None = None
    duration_minutes: float
    ongoing: bool
    severity: str | None = None
    peak_score: float | None = None


class RuleHit(_Item):
    detector_id: str
    rule_id: str
    channel: str | None = None
    hit_count: int | None = None
    first_offset_min: float | None = None
    last_offset_min: float | None = None
    reasoning: str


class LstmEvidence(_Item):
    peak_score: float | None = None
    mean_score: float | None = None
    threshold: float | None = None
    skip_reason: str | None = None  # no_model | missing_channels:...


class WindowStats(_Strict):
    min: float | None = None
    max: float | None = None
    mean: float | None = None
    slope_per_hour: float | None = None
    count: int = 0
    span_minutes: float | None = None


class ChannelWindow(_Item):
    channel: str
    baseline: WindowStats | None = None
    episode: WindowStats | None = None


class SiteEvidence(_Item):
    crop: str | None = None
    greenhouse_type: str | None = None


class InventoryItem(_Item):
    channel_key: str
    role: str | None = None
    quantity: str | None = None
    unit: str | None = None
    location: str | None = None
    status: str | None = None


class InactiveDetector(_Item):
    detector_id: str
    reason: str


class UnwatchedFault(_Item):
    fault: str


class Inventory(_Strict):
    items: list[InventoryItem] = Field(default_factory=list)
    inactive_detectors: list[InactiveDetector] = Field(default_factory=list)
    unwatched_faults: list[UnwatchedFault] = Field(default_factory=list)


class Setpoint(_Item):
    channel: str
    setpoint: float | None = None
    band_low: float | None = None
    band_high: float | None = None
    unit: str | None = None


class BaselineHypothesis(_Item):
    cause_code: str
    confidence: float | None = None
    evidence: list[str] = Field(default_factory=list)


class RepeatCount(_Strict):
    """Distinct onsets of other episodes (ADR-085 §3.1); first/last are null when count is 0."""

    count: int
    earlier_count: int
    first_onset: datetime | None = None
    last_onset: datetime | None = None


class RepeatEvidence(_Item):
    """How often the same detector fired on the same channel around the onset (ADR-085 §3.1)."""

    detector_id: str
    channel: str
    window_start: datetime
    window_end: datetime
    source: Literal["site_detector_episodes", "anomaly_episodes"]
    includes_shadow: bool
    same_detector: RepeatCount
    same_level: RepeatCount | None = None
    level_rule: Literal["frozen_level_within_dwell_width"] | None = None
    no_level_reason: (
        Literal["detector_gives_no_level", "level_missing", "width_missing", "too_many_episodes"] | None
    ) = None
    others_without_level: int | None = None


class EvidencePack(_Strict):
    episode: EpisodeEvidence
    rule_hits: list[RuleHit] = Field(default_factory=list)
    lstm: LstmEvidence | None = None
    channel_windows: list[ChannelWindow] = Field(default_factory=list)
    site: SiteEvidence | None = None
    inventory: Inventory = Field(default_factory=Inventory)
    setpoints: list[Setpoint] = Field(default_factory=list)
    weather: list[ChannelWindow] = Field(default_factory=list)
    baseline_hypothesis: BaselineHypothesis | None = None
    # ADR-085 §3.5: optional, numbered last by the builder; left out of hash_json().
    repeats: RepeatEvidence | None = None

    def _items(self) -> list[_Item]:
        out: list[_Item] = [self.episode, *self.rule_hits, *self.channel_windows, *self.setpoints, *self.weather]
        out += [x for x in (self.lstm, self.site, self.baseline_hypothesis, self.repeats) if x is not None]
        out += [*self.inventory.items, *self.inventory.inactive_detectors, *self.inventory.unwatched_faults]
        return out

    def refs(self) -> list[str]:
        return [i.ref for i in self._items()]

    @model_validator(mode="after")
    def _refs_unique(self) -> "EvidencePack":
        refs = self.refs()
        if len(refs) != len(set(refs)):
            raise ValueError("evidence refs must be unique within a pack")
        return self

    def to_json(self) -> str:
        """Canonical serialisation: sorted keys, no whitespace. Done once per call.

        A null ``repeats`` (ADR-085 §3.5) is left out, so a pack without it has the
        pre-ADR-085 bytes; a set ``repeats`` is included (the gateway sends it).
        """
        import json

        data = self.model_dump(mode="json")
        if data.get("repeats") is None:
            data.pop("repeats", None)
        return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)

    def hash_json(self) -> str:
        """``to_json()`` without the key ``repeats``: the input of the F1 evidence hash (ADR-085 D4).

        Repeat facts change whenever a neighbouring episode arrives; they must not
        re-queue F1 or defeat the consumer's skip. Without ``repeats`` the bytes equal
        the pre-ADR-085 serialisation, so stored hashes stay valid.
        """
        import json

        data = self.model_dump(mode="json")
        data.pop("repeats", None)
        return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


# --- F2 mapping pack (ADR-041 §5.2) ---------------------------------------


_Num = float | int | None

# The one cap on a vendor field in a mapping pack; the builder truncates to it.
VENDOR_FIELD_MAX = 128


class ChannelStats(_Strict):
    """Inventory metrics of one channel, copied by name (ADR-041 §5.2). Never a series."""

    span_hours: _Num = None
    coverage_ratio: _Num = None
    distinct_values: _Num = None
    mode_share: _Num = None
    longest_constant_run: _Num = None
    min_nonzero_step: _Num = None
    diff_robust_std: _Num = None
    min: _Num = None
    max: _Num = None
    mean: _Num = None
    diurnal_amplitude: _Num = None
    diurnal_peak_hour_utc: _Num = None
    diurnal_corr_light: _Num = None
    diurnal_corr_outdoor_temp: _Num = None


class MappingChannel(_Item):
    channel_key: str
    vendor_field: str | None = Field(default=None, max_length=VENDOR_FIELD_MAX)
    role: str | None = None
    quantity: str | None = None
    unit: str | None = None
    location: str | None = None
    status: str
    declared_by: Literal["adapter", "operator"]
    stats: ChannelStats


class MappingEvidencePack(_Strict):
    site: SiteEvidence | None = None
    targets: list[MappingChannel] = Field(default_factory=list)
    context: list[MappingChannel] = Field(default_factory=list)

    def _items(self) -> list[_Item]:
        out: list[_Item] = [*self.targets, *self.context]
        if self.site is not None:
            out.append(self.site)
        return out

    def refs(self) -> list[str]:
        return [i.ref for i in self._items()]

    @model_validator(mode="after")
    def _refs_unique(self) -> "MappingEvidencePack":
        refs = self.refs()
        if len(refs) != len(set(refs)):
            raise ValueError("evidence refs must be unique within a pack")
        return self

    def to_json(self) -> str:
        """Canonical serialisation: sorted keys, no whitespace. Done once per call."""
        import json

        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


# --- relation hypotheses pack (ADR-064 §4.2) -------------------------------


class RelationEvidencePack(_Strict):
    """One greenhouse's usable, classified channels for the relation proposer. Never a series."""

    site: SiteEvidence | None = None
    channels: list[MappingChannel] = Field(default_factory=list)

    def _items(self) -> list[_Item]:
        out: list[_Item] = [*self.channels]
        if self.site is not None:
            out.append(self.site)
        return out

    def refs(self) -> list[str]:
        return [i.ref for i in self._items()]

    @model_validator(mode="after")
    def _refs_unique(self) -> "RelationEvidencePack":
        refs = self.refs()
        if len(refs) != len(set(refs)):
            raise ValueError("evidence refs must be unique within a pack")
        return self

    def to_json(self) -> str:
        """Canonical serialisation: sorted keys, no whitespace. Done once per call."""
        import json

        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


# --- request / response / provider ---------------------------------------


@dataclass(frozen=True)
class LlmRequest:
    task: LlmTask
    system: str
    evidence: EvidencePack | MappingEvidencePack | RelationEvidencePack
    output_schema: type[BaseModel]
    max_output_tokens: int
    timeout_s: float
    tools: list[dict[str, Any]] | None = None
    # Set by the gateway: the exact guarded bytes (as text) every attempt sends.
    payload_json: str | None = None


@dataclass(frozen=True)
class LlmResponse:
    parsed: BaseModel | None
    raw_text: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    finish_reason: str | None = None


@runtime_checkable
class LlmProvider(Protocol):
    name: str

    async def complete(self, req: LlmRequest) -> LlmResponse: ...


def evidence_hash(payload_json: str) -> str:
    return hashlib.sha256(payload_json.encode("utf-8")).hexdigest()[:16]


def pseudonym(tenant_id: object, greenhouse_id: object, *, key: str | None = None, length: int = 24) -> str:
    """Truncated HMAC-SHA256(LLM_PSEUDONYM_KEY, tenant_id|greenhouse_id), hex."""
    secret = key if key is not None else LlmSettings.from_env().pseudonym_key
    if not secret:
        raise LlmConfigError("LLM_PSEUDONYM_KEY is not set")
    msg = f"{tenant_id}|{greenhouse_id}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:length]
