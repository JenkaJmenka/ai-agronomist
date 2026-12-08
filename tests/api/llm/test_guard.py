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
