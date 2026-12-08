import json

import pytest

from src.api.services.llm.errors import EgressViolation
from src.api.services.llm.guard import check_egress
from tests.api.llm.conftest import GREENHOUSE, TENANT, make_pack


def _ok(payload):
    check_egress(payload, tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8)


def test_guard_passes_valid_pack():
    _ok(make_pack().to_json())


def test_guard_rejects_tenant_id():
    with pytest.raises(EgressViolation) as e:
        _ok(make_pack(fault_label=f"x {TENANT} y").to_json())
    assert e.value.rule == "real_id"


def test_guard_rejects_greenhouse_id():
    with pytest.raises(EgressViolation) as e:
        _ok(make_pack(channels=[GREENHOUSE]).to_json())
    assert e.value.rule == "real_id"


def test_guard_rejects_email():
    with pytest.raises(EgressViolation) as e:
        _ok(make_pack(fault_label="mail grower@farm.example").to_json())
    assert e.value.rule == "email"


def test_guard_rejects_unknown_key():
    with pytest.raises(EgressViolation) as e:
        _ok('{"episode":{"ref":"ev1","operator_notes":"hi"}}')
    assert e.value.rule == "unknown_key"


def test_guard_rejects_long_numeric_array():
    with pytest.raises(EgressViolation) as e:
        _ok('{"episode":{"ref":"ev1","peak_score":[1,2,3,4,5,6,7,8,9]}}')
    assert e.value.rule == "numeric_array"


def test_guard_allows_numeric_array_at_limit_and_long_string_array():
    _ok('{"episode":{"ref":"ev1","peak_score":[1,2,3,4,5,6,7,8]}}')
    _ok('{"episode":{"channels":["a","b","c","d","e","f","g","h","i"]}}')


def _chk(payload: str, tenant: str | None = TENANT, greenhouse: str | None = GREENHOUSE) -> None:
    check_egress(payload, tenant_id=tenant, greenhouse_id=greenhouse, max_series_len=8)


def _rule(payload: str, **kw: str | None) -> str:
    with pytest.raises(EgressViolation) as e:
        _chk(payload, **kw)
    return e.value.rule


def test_guard_default_greenhouse_allows_word_default():
    _chk(make_pack(fault_label="default setpoint", channels=["default_air"]).to_json(), greenhouse="default")


def test_guard_short_id_not_matched_inside_token():
    _chk(make_pack(channels=["t1_air"]).to_json(), tenant="t1")


def test_guard_short_id_rejected_as_whole_value():
    assert _rule(make_pack(channels=["t1"]).to_json(), tenant="t1") == "real_id"


def test_guard_rejects_id_case_insensitive():
    assert _rule(make_pack(fault_label=f"x {TENANT.upper()} y").to_json()) == "real_id"


def test_guard_long_id_needs_boundary():
    _chk(make_pack(fault_label="gh_north_420").to_json(), greenhouse="gh_north_42")
    assert _rule(make_pack(fault_label="x-gh_north_42-y").to_json(), greenhouse="gh_north_42") == "real_id"


def test_guard_rejects_escaped_id():
    tid = "tenant_ñandú"
    payload = make_pack(fault_label=f"a {tid} b").to_json()
    assert "ñ" not in payload
    assert _rule(payload, tenant=tid) == "real_id"


def test_guard_rejects_nested_numeric_array():
    assert _rule('{"episode":{"ref":"ev1","peak_score":[[1,2],[3,4],[5,6],[7,8],[9,10]]}}') == "numeric_array"


def test_guard_rejects_numeric_strings_in_list():
    nums = [str(i) for i in range(9)]
    assert _rule(make_pack(detector_ids=nums).to_json()) == "numeric_array"


def test_guard_rejects_mixed_array():
    assert _rule('{"episode":{"ref":"ev1","peak_score":["a",1,2,3,4,5,6,7,8,9]}}') == "numeric_array"


def test_guard_rejects_string_encoded_array():
    assert _rule(make_pack(fault_label="[1,2,3,4,5,6,7,8,9]").to_json()) == "numeric_array"


def test_guard_allows_short_nested_array():
    _chk('{"episode":{"ref":"ev1","peak_score":[[1,2,3,4],[5,6,7,8]]}}')


def test_guard_rejects_deeply_nested_string_value():
    assert _rule(make_pack(fault_label="[" * 100_000 + "]" * 100_000).to_json()) == "too_deep"


def test_guard_rejects_deeply_nested_payload():
    assert _rule("[" * 100_000 + "]" * 100_000) == "too_deep"


def test_guard_id_equal_to_field_name_passes():
    _chk(make_pack().to_json(), greenhouse="site")


def test_guard_rejects_non_ascii_email():
    assert _rule(make_pack(fault_label="mail a@bü.example").to_json()) == "email"


def test_guard_rejects_string_encoded_array_with_leading_space():
    text = " " + json.dumps(list(range(1, 10)))
    assert _rule(make_pack(fault_label=text).to_json()) == "numeric_array"


def test_guard_rejects_string_encoded_object_with_array():
    assert _rule(make_pack(fault_label='{"x":[1,2,3,4,5,6,7,8,9]}').to_json()) == "numeric_array"


def test_guard_default_greenhouse_case_insensitive():
    _chk(make_pack(fault_label="default setpoint").to_json(), greenhouse="Default")


def test_too_deep_has_no_exception_context():
    with pytest.raises(EgressViolation) as e:
        _chk("[" * 100000 + "]" * 100000)
    assert e.value.rule == "too_deep"
    assert e.value.__cause__ is None and e.value.__context__ is None


def test_not_json_has_no_exception_context():
    with pytest.raises(EgressViolation) as e:
        _chk("{not json")
    assert e.value.rule == "not_json"
    assert e.value.__cause__ is None and e.value.__context__ is None
