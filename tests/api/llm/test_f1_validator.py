"""F1 output schema and validator (ADR-018 §5.1, §5.3)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from src.api.services.llm.f1 import (
    ALLOWED_CAUSE_CODES,
    F1_SENSOR_VOCABULARY,
    Check,
    F1Explanation,
    Hypothesis,
    validate_f1,
)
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


# --- ADR-031 §2: closed sensor vocabulary ---------------------------------------------------

AIR_TEMP = InventoryItem(ref="ev2", channel_key="air_temp", status="measured", quantity="temperature")


def _site(*items: InventoryItem) -> EvidencePack:
    """_pack() with its inventory replaced; ev2 is kept so _answer's refs stay known."""
    return EvidencePack(episode=_pack().episode, inventory=Inventory(items=list(items)))


def _air_temp_only() -> EvidencePack:
    return _site(AIR_TEMP)


def _set_text(a: dict, where: str, text: str) -> dict:
    """Replace one text (hypothesis label, likely-cause label or check step) of answer ``a``."""
    if where == "hypothesis":
        a["hypotheses"][0]["label"] = text
    elif where == "likely_cause":
        a["likely_cause"]["label"] = text
    else:
        a["checks"] = [{"step": text, "kind": "verify_sensor"}]
    return a


def _naming(where: str, text: str) -> dict:
    return _set_text(_answer(), where, text)


WHERE = ["hypothesis", "likely_cause", "check"]
SENSOR_TEXTS = {
    "vent_position": "Vent position sensor shows the vents stuck closed",
    "relative_humidity": "Humidity reading climbs past the setpoint",
    "co2": "CO2 reading drops as the vents open",
}


def test_baseline_answer_is_explained_on_air_temp_only_site():
    # Guards the tests below: on this site _answer() itself is grounded.
    assert validate_f1(_answer(), _air_temp_only()).status == "explained"


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize("qid", list(SENSOR_TEXTS))
def test_absent_vocabulary_sensor_becomes_unknown(where, qid):
    pack = _air_temp_only()
    assert [i.channel_key for i in pack.inventory.items] == ["air_temp"]  # the sensor is absent, not unmeasured
    res = validate_f1(_naming(where, SENSOR_TEXTS[qid]), pack)
    assert (res.status, res.rule) == ("unknown", "unmeasured_channel")
    assert res.unknown_reason == "ungrounded_output:unmeasured_channel"
    assert res.explanation is not None


MEASURED_BY_QUANTITY = {
    "vent_position": InventoryItem(ref="ev3", channel_key="sensor_a", status="measured", quantity="vent_position"),
    "relative_humidity": InventoryItem(ref="ev3", channel_key="sensor_b", status="measured",
                                       quantity="relative_humidity"),
    "co2": InventoryItem(ref="ev3", channel_key="sensor_c", status="measured", quantity="co2"),
}
MEASURED_BY_CHANNEL_KEY = {
    "vent_position": InventoryItem(ref="ev3", channel_key="vent_opening_north", status="measured"),
    "relative_humidity": InventoryItem(ref="ev3", channel_key="rh", status="measured"),
    "co2": InventoryItem(ref="ev3", channel_key="co2_ppm", status="measured"),
}


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize("qid", list(SENSOR_TEXTS))
@pytest.mark.parametrize("match", ["quantity", "channel_key"])
def test_measured_quantity_may_be_named(match, qid, where):
    item = (MEASURED_BY_QUANTITY if match == "quantity" else MEASURED_BY_CHANNEL_KEY)[qid]
    assert (item.quantity is None) == (match == "channel_key")
    answer = _naming(where, SENSOR_TEXTS[qid])
    # The same text is flagged without the item, so the pass below is the item's doing.
    assert validate_f1(answer, _air_temp_only()).rule == "unmeasured_channel"
    res = validate_f1(answer, _site(AIR_TEMP, item))
    assert (res.status, res.rule, res.unknown_reason) == ("explained", None, None)


# Items whose names are not themselves in the texts, so only the vocabulary check can flag them.
PLACEHOLDERS = {
    "vent_position": InventoryItem(ref="ev3", channel_key="window_position_1", status="placeholder"),
    "relative_humidity": InventoryItem(ref="ev3", channel_key="probe_7", status="placeholder",
                                       quantity="relative_humidity"),
    "co2": InventoryItem(ref="ev3", channel_key="probe_8", status="placeholder", quantity="carbon_dioxide"),
}


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize("qid", list(SENSOR_TEXTS))
def test_unmeasured_status_does_not_satisfy_the_vocabulary(qid, where):
    item = PLACEHOLDERS[qid]
    answer = _naming(where, SENSOR_TEXTS[qid])
    # The same item with status 'measured' would satisfy the vocabulary.
    measured = item.model_copy(update={"status": "measured"})
    assert validate_f1(answer, _site(AIR_TEMP, measured)).status == "explained"
    res = validate_f1(answer, _site(AIR_TEMP, item))
    assert (res.status, res.unknown_reason) == ("unknown", "ungrounded_output:unmeasured_channel")


def test_missing_data_may_name_an_absent_sensor():
    missing = [{"what": w, "why": "would separate ventilation from heating"}
               for w in ("vent position", "humidity", "CO2")]
    res = validate_f1(_answer(missing_data=missing), _air_temp_only())
    assert (res.status, res.rule) == ("explained", None)
    assert [m.what for m in res.explanation.missing_data] == ["vent position", "humidity", "CO2"]


def test_words_outside_the_vocabulary_pass():
    a = _answer(
        likely_cause={"code": "ventilation_failure", "label": "Ventilation not keeping up", "confidence": "medium"},
        hypotheses=[{"code": "ventilation_failure", "label": "Ventilation not keeping up", "confidence": "medium",
                     "supports": ["ev1", "ev2"], "contradicts": []}],
        checks=[{"step": "Ask the grower whether the vents moved", "kind": "ask_grower"},
                {"step": "Compare with a handheld reading", "kind": "compare"}],
    )
    assert "ventilation_failure" in ALLOWED_CAUSE_CODES
    res = validate_f1(a, _air_temp_only())
    assert (res.status, res.rule, res.unknown_reason) == ("explained", None, None)
    assert [c.step for c in res.explanation.checks] == [
        "Ask the grower whether the vents moved", "Compare with a handheld reading"]


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize(("text", "term"), [("Temporary heating phase", "temp"), ("Phase shift in the cycle", "ph")])
def test_term_matches_whole_words_only(text, term, where):
    # A humidity-only site: neither temperature nor pH is measured.
    pack = _site(InventoryItem(ref="ev2", channel_key="rh", status="measured"))
    assert term in F1_SENSOR_VOCABULARY["air_temperature" if term == "temp" else "ph"]

    def answer(t: str) -> dict:
        base = _answer(
            likely_cause={"code": "sensor_fault", "label": "Probe fault", "confidence": "medium"},
            checks=[{"step": "Ask the grower whether the vents moved", "kind": "ask_grower"}],
        )
        return _set_text(base, where, t)

    assert validate_f1(answer(text), pack).status == "explained"
    # The whole word itself is still flagged on this site, in the same place.
    whole = text.replace("Temporary", "Temp").replace("Phase shift", "pH shift")
    assert validate_f1(answer(whole), pack).rule == "unmeasured_channel"


def test_vocabulary_has_the_adr_quantities():
    adr_031_table = {
        "air_temperature", "relative_humidity", "co2", "vapour_pressure_deficit", "global_radiation",
        "canopy_temperature", "pipe_temperature", "vent_position", "screen_position", "wind_speed",
        "soil_moisture", "ec", "ph",
    }
    assert len(adr_031_table) == 13
    # ADR-034 §4: the Connext role map adds humidity_deficit.
    assert set(F1_SENSOR_VOCABULARY) == adr_031_table | {"humidity_deficit"}
    assert len(F1_SENSOR_VOCABULARY) == 14
    for qid, terms in F1_SENSOR_VOCABULARY.items():
        assert len(terms) >= 1 and all(t.strip() for t in terms), qid


def test_humidity_deficit_needs_a_measured_channel():
    # ADR-034 §4: "humidity deficit" contains the term "humidity"; without its own
    # vocabulary entry it would pass on a site that measures relative humidity only.
    rh = InventoryItem(ref="ev2", channel_key="humidity", status="measured", quantity="relative_humidity")
    hd = InventoryItem(ref="ev3", channel_key="measured_hd", status="measured", quantity="humidity_deficit")
    answer = _answer(
        likely_cause={"code": "ventilation_failure", "label": "Ventilation not keeping up", "confidence": "low"},
        hypotheses=[{"code": "ventilation_failure", "label": "Humidity deficit fell while the vents stayed shut",
                     "confidence": "low", "supports": ["ev1", "ev2"], "contradicts": []}],
        missing_data=[],
        checks=[{"step": "Ask the grower whether the vents moved", "kind": "ask_grower"}],
    )
    rejected = validate_f1(answer, _site(rh))
    assert (rejected.status, rejected.rule) == ("unknown", "unmeasured_channel")
    assert rejected.unknown_reason == "ungrounded_output:unmeasured_channel"

    accepted = validate_f1(answer, _site(rh, hd))
    assert (accepted.status, accepted.rule, accepted.unknown_reason) == ("explained", None, None)


def test_explained_without_likely_cause_object_is_schema_parse():
    exp = F1Explanation.model_construct(
        status="explained", likely_cause=None,
        hypotheses=[Hypothesis(code="sensor_fault", label="Probe fault", confidence="medium", supports=["ev1"])],
        missing_data=[], checks=[Check(step="Inspect the air_temp probe", kind="inspect")], unknown_reason=None,
    )
    res = validate_f1(exp, _pack())
    assert (res.status, res.rule) == ("unknown", "schema_parse")
    assert res.unknown_reason == "ungrounded_output:schema_parse"


# --- ADR-038 §2, §4: light / radiation wording and annotation-field items ------------------
# The validator does not change in ADR-038; these pin the contract the fix relies on.

LIGHT_TEXTS = {
    "T1": "Solar radiation warmed the greenhouse around midday",
    "T2": "Strong light around midday warmed the greenhouse",
    "T3": "Light intensity rose sharply before the episode",
    "T4": "Check the light sensor against a handheld meter",
}
LIGHT_MEASURED = InventoryItem(
    ref="ev3", channel_key="light", role="exogenous_weather", quantity="global_radiation",
    location="meteo", status="measured",
)


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize("tid", list(LIGHT_TEXTS))
def test_light_and_radiation_may_be_named_when_light_is_measured(where, tid):
    res = validate_f1(_naming(where, LIGHT_TEXTS[tid]), _site(AIR_TEMP, LIGHT_MEASURED))
    assert (res.status, res.rule, res.unknown_reason) == ("explained", None, None)


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize("tid", list(LIGHT_TEXTS))
def test_unclassified_light_rejects_light_and_radiation(where, tid):
    # The production state before ADR-038.
    light = LIGHT_MEASURED.model_copy(update={"role": "unclassified", "quantity": None, "status": "unclassified"})
    res = validate_f1(_naming(where, LIGHT_TEXTS[tid]), _site(AIR_TEMP, light))
    assert (res.status, res.rule) == ("unknown", "unmeasured_channel")


@pytest.mark.parametrize("status", ["calibrating", "placeholder", "sparse"])
@pytest.mark.parametrize("tid", list(LIGHT_TEXTS))
def test_light_that_is_not_measured_rejects_light_and_radiation(status, tid):
    light = LIGHT_MEASURED.model_copy(update={"status": status})
    res = validate_f1(_naming("hypothesis", LIGHT_TEXTS[tid]), _site(AIR_TEMP, light))
    assert (res.status, res.rule) == ("unknown", "unmeasured_channel")


@pytest.mark.parametrize("where", WHERE)
@pytest.mark.parametrize("tid", ["T1", "T3", "T4"])
def test_radiation_terms_rejected_without_a_light_channel(where, tid):
    # T2 is deliberately absent: on a site without a light key the bare word "light" is not a
    # vocabulary term (ADR-038 §7 question 2); not pinned either way.
    res = validate_f1(_naming(where, LIGHT_TEXTS[tid]), _air_temp_only())
    assert (res.status, res.rule) == ("unknown", "unmeasured_channel")


def test_annotation_field_item_rejects_detector_wording():
    # The premise of ADR-038 §4: an annotation field declared as an unclassified item
    # rejects ordinary detector wording.
    answer = _naming("hypothesis", "Two anomaly detectors flagged the same window")
    ok = validate_f1(answer, _air_temp_only())
    assert (ok.status, ok.rule) == ("explained", None)
    item = InventoryItem(ref="ev3", channel_key="anomaly_detectors", role="unclassified", status="unclassified")
    bad = validate_f1(answer, _site(AIR_TEMP, item))
    assert (bad.status, bad.rule) == ("unknown", "unmeasured_channel")
