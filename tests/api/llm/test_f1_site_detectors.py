"""F1 for site detectors (ADR-056 D3-D7, D9; ADR-101 §11.10): fixed reasoning, prompt rule 8, three validator rules."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.llm import site_detectors as sd
from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.f1 import ALLOWED_CAUSE_CODES, F1_SYSTEM_PROMPT, PROMPT_VERSION, validate_f1
from src.api.services.llm.guard import check_egress
from src.api.services.llm.types import EvidencePack
from src.db.models import AnomalyEpisodeRecord, RawReading, SiteChannel
from src.models.site_detection.registry import registered_detectors

TENANT = "tenant_acme_77"
GH = "gh_north_42"
ONSET = dt.datetime(2026, 12, 1, 10, 0, tzinfo=dt.timezone.utc)
END = ONSET + dt.timedelta(hours=2)
CAP = 8


@pytest.fixture(autouse=True)
def _pin_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", str(CAP))


def _episode(detector: str, **kw: Any) -> AnomalyEpisodeRecord:
    base = dict(
        id="ep-1", tenant_id=TENANT, greenhouse_id=GH, channel="air_temp", detector=detector,
        fault_type="band_breach", onset_ts=ONSET, end_ts=END, detected_ts=ONSET, severity="high",
        is_ongoing=False, path="live", channels=["air_temp"], detectors=[detector], peak_score=0.8,
    )
    base.update(kw)
    return AnomalyEpisodeRecord(**base)


def _chan(key: str) -> SiteChannel:
    return SiteChannel(tenant_id=TENANT, greenhouse_id=GH, channel_key=key, status="measured", role="unclassified")


def _readings(channels: list[str], start: dt.datetime, minutes: int, step: int = 10) -> list[RawReading]:
    return [
        RawReading(
            tenant_id=TENANT, greenhouse_id=GH, timestamp=start + dt.timedelta(minutes=m),
            data={c: 20.0 + m / 60.0 for c in channels},
        )
        for m in range(0, minutes + 1, step)
    ]


async def _pack(db: AsyncSession, detector: str, *, episode_data: bool = True) -> EvidencePack:
    """air_temp is measured; with episode_data False it has readings only before onset (episode count 0)."""
    if episode_data:
        rows = _readings(["air_temp"], ONSET - dt.timedelta(hours=2), 240)
    else:
        rows = _readings(["air_temp"], ONSET - dt.timedelta(hours=2), 110)
    db.add_all([_episode(detector), _chan("air_temp"), *rows])
    await db.commit()
    return await build_f1_evidence(db, episode_id="ep-1", tenant_id=TENANT, greenhouse_id=GH)


def _answer(
    code: str, supports: list[str], *, cause_conf: str = "low", hyp_conf: str = "low", status: str = "explained"
) -> dict[str, Any]:
    return {
        "status": status,
        "likely_cause": {"code": code, "label": "Probe reading problem", "confidence": cause_conf}
        if status == "explained" else None,
        "hypotheses": [{"code": code, "label": "Probe reading problem", "confidence": hyp_conf,
                        "supports": supports, "contradicts": []}],
        "missing_data": [],
        "checks": [{"step": "Ask the grower whether a probe was moved", "kind": "ask_grower"}],
        "unknown_reason": None if status == "explained" else "not enough evidence",
    }


def _data_ref(pack: EvidencePack) -> str:
    w = pack.channel_windows[0]
    assert w.episode is not None and w.episode.count > 0
    return w.ref


# --- ids and reasoning ------------------------------------------------------------


def test_site_and_pair_ids_follow_the_registry():
    ids = {d.detector_id for d in registered_detectors()}
    assert sd.SITE_DETECTOR_IDS == ids
    assert sd.PAIR_CHECK_IDS == {i for i in ids if i.startswith("pair_")}
    assert sd.PAIR_CHECK_IDS  # the registry has pair checks; an empty set would make the pair tests vacuous
    # ADR-056 D9 (N4): the night note names this detector; a rename must update it.
    assert "pair_air_canopy" in sd.PAIR_CHECK_IDS
    assert sd.PAIR_ALLOWED_CAUSES <= ALLOWED_CAUSE_CODES


@pytest.mark.parametrize("pair_id", sorted(sd.PAIR_CHECK_IDS))
async def test_pair_rule_hit_has_fixed_template(db_session, pair_id):
    pack = await _pack(db_session, pair_id)
    [hit] = pack.rule_hits
    assert hit.reasoning == sd.reasoning_for(pair_id)
    assert hit.reasoning == f"Pair check {pair_id}: {sd.PAIR_CHECK_REASONING}." + (
        " " + sd.PAIR_NIGHT_NOTE if pair_id == "pair_air_canopy" else ""
    )
    assert sd.PAIR_CHECK_REASONING in hit.reasoning
    assert not re.search(r"\d", hit.reasoning)
    assert (sd.PAIR_NIGHT_NOTE in hit.reasoning) == (pair_id == "pair_air_canopy")


@pytest.mark.parametrize("detector_id", ["stuck_tolerant", "statistical"])
async def test_non_pair_reasoning_unchanged(db_session, detector_id):
    pack = await _pack(db_session, detector_id)
    [hit] = pack.rule_hits
    assert hit.reasoning == f"Detector {detector_id} contributed to this episode"
    assert sd.reasoning_for(detector_id) == hit.reasoning


def test_reasoning_of_the_two_shown_kinds_says_probably_and_cause_unknown():
    # ADR-101 §11.10 D31: fixed sentences, exact text, no digit (ADR-018 §4.3).
    pinned = sd.reasoning_for("pinned_at_limit")
    setpoint = sd.reasoning_for("setpoint_not_reached")
    assert pinned == (
        "Check pinned_at_limit: the reading stayed at its physical limit for longer than in any "
        "clean week of this site. The sensor is probably faulty; the check cannot prove it."
    )
    assert setpoint == (
        "Check setpoint_not_reached: on a day's average the air stayed below its heating setpoint "
        "by more than in any clean week of this site. The check does not know the cause."
    )
    assert not re.search(r"\d", pinned)
    assert not re.search(r"\d", setpoint)
    assert "probably" in pinned
    assert "does not know the cause" in setpoint
    for other in ("stuck_tolerant", "activity_in_empty_house"):
        assert sd.reasoning_for(other) == f"Detector {other} contributed to this episode"
    assert sd.PAIR_CHECK_IDS
    for pair_id in sd.PAIR_CHECK_IDS:
        expected = f"Pair check {pair_id}: two readings differ, the check cannot say which probe is wrong."
        if pair_id == "pair_air_canopy":
            expected += " This check still raises many false episodes at night."
        assert sd.reasoning_for(pair_id) == expected


async def test_built_pair_pack_passes_guard(db_session):
    pack = await _pack(db_session, "pair_air_canopy")
    check_egress(pack.to_json(), tenant_id=TENANT, greenhouse_id=GH)


def test_prompt_names_site_rules():
    for i in sd.SITE_DETECTOR_IDS | sd.PAIR_CHECK_IDS:
        assert i in F1_SYSTEM_PROMPT
    assert "cannot say which probe is wrong" in F1_SYSTEM_PROMPT
    assert PROMPT_VERSION != "f1-2026-12-09.1"


# --- validator rules ----------------------------------------------------------------


async def test_site_low_confidence_grounded_answer_passes(db_session):
    pack = await _pack(db_session, "stuck_tolerant")
    res = validate_f1(_answer("sensor_fault", [_data_ref(pack)]), pack)
    assert (res.status, res.rule, res.unknown_reason) == ("explained", None, None)


async def test_site_medium_confidence_is_unknown(db_session):
    pack = await _pack(db_session, "stuck_tolerant")
    res = validate_f1(_answer("sensor_fault", [_data_ref(pack)], cause_conf="low", hyp_conf="medium"), pack)
    assert res.status == "unknown"
    assert res.unknown_reason == "ungrounded_output:site_confidence_above_low"
    assert res.explanation is not None and res.explanation.hypotheses[0].confidence == "medium"  # never edited


async def test_site_explained_without_data_window_support_is_unknown(db_session):
    pack = await _pack(db_session, "stuck_tolerant")
    res = validate_f1(_answer("sensor_fault", [pack.episode.ref, pack.rule_hits[0].ref]), pack)
    assert res.status == "unknown"
    assert res.unknown_reason == "ungrounded_output:site_thin_evidence"


async def test_site_explained_citing_empty_window_is_unknown(db_session):
    pack = await _pack(db_session, "stuck_tolerant", episode_data=False)
    w = pack.channel_windows[0]
    assert w.episode is not None and w.episode.count == 0 and w.baseline.count > 0
    res = validate_f1(_answer("sensor_fault", [w.ref]), pack)
    assert res.status == "unknown"
    assert res.unknown_reason == "ungrounded_output:site_thin_evidence"


async def test_pair_equipment_cause_is_unknown(db_session):
    pack = await _pack(db_session, "pair_air_canopy")
    res = validate_f1(_answer("ventilation_failure", [_data_ref(pack)]), pack)
    assert res.status == "unknown"
    assert res.unknown_reason == "ungrounded_output:pair_equipment_claim"
    assert res.raw_text and "ventilation_failure" in res.raw_text


async def test_pair_sensor_fault_cause_passes(db_session):
    pack = await _pack(db_session, "pair_air_canopy")
    res = validate_f1(_answer("sensor_fault", [_data_ref(pack)]), pack)
    assert (res.status, res.rule) == ("explained", None)


async def test_stuck_equipment_cause_not_blocked_by_pair_rule(db_session):
    pack = await _pack(db_session, "stuck_tolerant")
    res = validate_f1(_answer("actuator_or_control", [_data_ref(pack)]), pack)
    assert (res.status, res.rule) == ("explained", None)


async def test_exact_rule_episode_rules_unchanged(db_session):
    pack = await _pack(db_session, "statistical")
    assert not set(pack.episode.detector_ids) & sd.SITE_DETECTOR_IDS
    res = validate_f1(
        _answer("sensor_fault", [pack.episode.ref], cause_conf="medium", hyp_conf="medium"), pack
    )
    assert (res.status, res.rule) == ("explained", None)


async def test_site_unknown_answer_with_medium_hypothesis_is_unknown_by_rule(db_session):
    # ADR-056 D9 (N5): site_confidence_above_low applies whatever the status.
    pack = await _pack(db_session, "stuck_tolerant")
    res = validate_f1(_answer("sensor_fault", [_data_ref(pack)], status="unknown", hyp_conf="medium"), pack)
    assert res.status == "unknown"
    assert res.unknown_reason == "ungrounded_output:site_confidence_above_low"
    assert res.raw_text and "not enough evidence" in res.raw_text


async def test_site_unknown_low_answer_keeps_own_reason(db_session):
    pack = await _pack(db_session, "stuck_tolerant")
    res = validate_f1(_answer("sensor_fault", [_data_ref(pack)], status="unknown", hyp_conf="low"), pack)
    assert res.status == "unknown"
    assert res.rule is None
    assert res.unknown_reason == "not enough evidence"
