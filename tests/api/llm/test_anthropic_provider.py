import json
import subprocess
import sys

import httpx
import pytest
import respx

from src.api.services.llm.errors import LlmHttpError, LlmSchemaError, LlmTimeout
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.providers.anthropic import AnthropicProvider
from src.api.services.llm.settings import LlmSettings
from tests.api.llm.conftest import GREENHOUSE, TENANT, Answer, make_req

URL = "https://api.anthropic.com/v1/messages"


def _msg(content):
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5",
        "content": content, "stop_reason": "tool_use", "stop_sequence": None,
        "usage": {"input_tokens": 11, "output_tokens": 7},
    }


def _gw(**kw):
    s = LlmSettings(enabled=True, anthropic_api_key="test-key", max_retries=1, **kw)
    return LlmGateway(s, sleep=lambda _: _noop())


async def _noop():
    return None


@respx.mock
async def test_anthropic_provider_parses_structured_output():
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=_msg([
        {"type": "tool_use", "id": "t1", "name": "answer", "input": {"cause_code": "heater_fail", "refs": ["ev1"]}},
    ])))
    resp = await _gw().complete(make_req(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    assert resp.parsed == Answer(cause_code="heater_fail", refs=["ev1"])
    assert (resp.provider, resp.input_tokens, resp.output_tokens) == ("anthropic", 11, 7)
    body = json.loads(route.calls[0].request.content)
    assert body["tool_choice"] == {"type": "tool", "name": "answer"}
    assert body["messages"][0]["content"] == make_req().evidence.to_json()
    assert route.calls[0].request.headers["x-api-key"] == "test-key"


@respx.mock
async def test_anthropic_5xx_is_retried_with_same_body_then_succeeds():
    ok = _msg([{"type": "tool_use", "id": "t", "name": "answer", "input": {"cause_code": "c", "refs": []}}])
    route = respx.post(URL).mock(side_effect=[httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "x"}}), httpx.Response(200, json=ok)])
    resp = await _gw().complete(make_req(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    assert resp.parsed is not None and route.call_count == 2
    assert route.calls[0].request.content == route.calls[1].request.content


@respx.mock
async def test_anthropic_timeout_maps_to_llm_timeout():
    respx.post(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(LlmTimeout):
        await LlmGateway(LlmSettings(enabled=True, anthropic_api_key="k", max_retries=0)).complete(
            make_req(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)


@respx.mock
async def test_anthropic_400_not_retried():
    route = respx.post(URL).mock(return_value=httpx.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message": "x"}}))
    with pytest.raises(LlmHttpError):
        await _gw().complete(make_req(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    assert route.call_count == 1


@respx.mock
async def test_anthropic_missing_tool_block_is_schema_error():
    respx.post(URL).mock(return_value=httpx.Response(200, json=_msg([{"type": "text", "text": "hi"}])))
    with pytest.raises(LlmSchemaError):
        await _gw().complete(make_req(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)


def test_provider_requires_api_key():
    from src.api.services.llm.errors import LlmConfigError
    with pytest.raises(LlmConfigError):
        AnthropicProvider(api_key=None, model="m")


def test_api_main_import_does_not_load_anthropic():
    code = "import sys, src.api.main; assert 'anthropic' not in sys.modules"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-500:]


@respx.mock
async def test_missing_tool_block_schema_error_keeps_text():
    respx.post(URL).mock(return_value=httpx.Response(200, json=_msg([{"type": "text", "text": "I cannot."}])))
    with pytest.raises(LlmSchemaError) as e:
        await _gw().complete(make_req(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    exc = e.value
    assert exc.raw_text == "I cannot."
    assert (exc.model, exc.input_tokens, exc.output_tokens) == ("claude-sonnet-5-5", 11, 7)
    assert "I cannot." not in str(exc)
    assert exc.provider == "anthropic" and isinstance(exc.latency_ms, int)


@respx.mock
async def test_missing_tool_block_without_text_gives_empty_raw_text():
    respx.post(URL).mock(return_value=httpx.Response(200, json=_msg([])))
    with pytest.raises(LlmSchemaError) as e:
        await _gw().complete(make_req(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    assert e.value.raw_text == ""
