"""F1 output schema and validator (ADR-018 §5.1, §5.3)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from src.api.services.llm.f1 import ALLOWED_CAUSE_CODES, F1Explanation, validate_f1
from src.api.services.llm.types import EpisodeEvidence, EvidencePack, Inventory, InventoryItem
from src.models.diagnosis_rules import DIAGNOSIS_RULES


def _pack() -> EvidencePack:
    return EvidencePack(
        episode=EpisodeEvidence(
            ref="ev1", path="live", detector_ids=["statistical"], channels=["air_temp"],
            onset=datetime(2026, 1, 1, tzinfo=timezone.utc), duration_minutes=30.0, ongoing=False,
        ),
        inventory=Inventory(items=[
            InventoryItem(ref="ev2", channel_key="air_temp", status="measured", quantity="temperature"),
            InventoryItem(ref="ev3", channel_key="co2_ppm", status="absent", quantity="co2"),
        ]),
    )


def _answer(**over) -> dict:
    a = {
        "status": "explained",
        "likely_cause": {"code": "sensor_fault", "label": "Temperature probe fault", "confidence": "medium"},
        "hypotheses": [{"code": "sensor_fault", "label": "Probe fault", "confidence": "medium",
                        "supports": ["ev1", "ev2"], "contradicts": []}],
        "missing_data": [{"what": "co2", "why": "would separate ventilation from supply"}],
        "checks": [{"step": "Inspect the air_temp probe", "kind": "inspect"}],
        "unknown_reason": None,
    }
    a.update(over)
    return a


def test_valid_answer_is_explained():
    res = validate_f1(json.dumps(_answer()), _pack())
    assert res.status == "explained" and res.unknown_reason is None and res.rule is None
    assert isinstance(res.explanation, F1Explanation)


def test_unknown_ref_becomes_unknown():
    a = _answer()
    a["hypotheses"][0]["supports"] = ["ev1", "ev99"]
    res = validate_f1(a, _pack())
    assert (res.status, res.unknown_reason) == ("unknown", "ungrounded_output:unknown_ref")


def test_unmeasured_sensor_becomes_unknown():
    a = _answer(checks=[{"step": "Compare with the CO2_ppm reading", "kind": "compare"}])
    res = validate_f1(a, _pack())
    assert res.unknown_reason == "ungrounded_output:unmeasured_channel"
    ok = _answer(missing_data=[{"what": "co2_ppm", "why": "absent sensor belongs here"}])
    assert validate_f1(ok, _pack()).status == "explained"


def test_code_outside_vocabulary_becomes_unknown():
    a = _answer()
    a["hypotheses"][0]["code"] = "aliens"
    assert validate_f1(a, _pack()).unknown_reason == "ungrounded_output:code_outside_vocabulary"


def test_explained_without_supports_becomes_unknown():
    a = _answer()
    a["hypotheses"][0]["supports"] = []
    res = validate_f1(a, _pack())
    assert (res.status, res.unknown_reason) == ("unknown", "ungrounded_output:empty_supports")


def test_schema_failure_becomes_unknown_and_keeps_raw():
    for raw in ("not json at all", json.dumps(_answer(extra="x")), json.dumps(_answer(status="maybe"))):
        res = validate_f1(raw, _pack())
        assert res.unknown_reason == "ungrounded_output:schema_parse"
        assert res.raw_text == raw and res.explanation is None


def test_vocabulary_includes_diagnosis_rules_codes():
    codes = {r["cause"] for r in DIAGNOSIS_RULES.values()}
    assert codes and codes <= ALLOWED_CAUSE_CODES
    assert {"sensor_fault", "actuator_or_control", "external_weather", "other_unlisted"} <= ALLOWED_CAUSE_CODES
