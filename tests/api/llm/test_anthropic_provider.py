import dataclasses
import json
import subprocess
import sys
import types
import typing

import httpx
import pytest
import respx

from src.api.services.llm.errors import LlmHttpError, LlmSchemaError, LlmTimeout
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.providers.anthropic import FORCED_TOOL_TASKS, AnthropicProvider
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmTask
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
    assert body["tool_choice"] == {"type": "auto"}
    assert body["system"].startswith("sys") and "`answer` tool" in body["system"][len("sys"):]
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


class _FakeClient:
    """Records messages.create kwargs and returns a canned message object."""

    def __init__(self, content, *, stop_reason="tool_use"):
        ns = types.SimpleNamespace
        self.kwargs: dict = {}
        self._msg = ns(content=content, usage=ns(input_tokens=13, output_tokens=5),
                       model="claude-test", stop_reason=stop_reason)
        self.messages = ns(create=self._create)

    async def _create(self, **kwargs):
        self.kwargs = kwargs
        return self._msg


def _guarded_req():
    return dataclasses.replace(make_req(), payload_json=make_req().evidence.to_json())


def _tool_block(name="answer", input=None):
    return types.SimpleNamespace(type="tool_use", id="t1", name=name,
                                 input=input if input is not None else {"cause_code": "c", "refs": []})


@pytest.mark.parametrize("task", typing.get_args(LlmTask))
async def test_request_forces_the_answer_tool_only_for_ai_review(task):
    fake = _FakeClient([_tool_block()])
    req = dataclasses.replace(_guarded_req(), task=task)
    await AnthropicProvider(api_key=None, model="m", client=fake).complete(req)
    kw = fake.kwargs
    if task == "ai_review":
        assert kw["tool_choice"] == {"type": "tool", "name": "answer"}
    else:
        assert kw["tool_choice"] == {"type": "auto"}
    assert len(kw["tools"]) == 1
    assert kw["tools"][0]["name"] == "answer"
    assert kw["tools"][0]["input_schema"] == Answer.model_json_schema()
    assert kw["messages"] == [{"role": "user", "content": req.payload_json}]
    system = make_req().system
    assert kw["system"].startswith(system)
    rest = kw["system"][len(system):]
    assert "calling the `answer` tool" in rest
    assert "Do not write any text outside the tool call." in rest


def test_forced_tool_tasks_is_exactly_ai_review():
    assert FORCED_TOOL_TASKS == frozenset({"ai_review"})


async def test_only_tool_choice_differs_between_ai_review_and_other_tasks():
    base = _guarded_req()
    kwargs = {}
    for task in ("ai_review", "f1_explain"):
        fake = _FakeClient([_tool_block()])
        await AnthropicProvider(api_key=None, model="m", client=fake).complete(
            dataclasses.replace(base, task=task))
        kwargs[task] = dict(fake.kwargs)
    assert kwargs["ai_review"].pop("tool_choice") == {"type": "tool", "name": "answer"}
    assert kwargs["f1_explain"].pop("tool_choice") == {"type": "auto"}
    assert kwargs["ai_review"] == kwargs["f1_explain"]
    assert kwargs["ai_review"]["max_tokens"] == base.max_output_tokens


@respx.mock
async def test_ai_review_request_body_on_the_wire_forces_the_answer_tool():
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=_msg([
        {"type": "tool_use", "id": "t1", "name": "answer", "input": {"cause_code": "c", "refs": []}},
    ])))
    req = dataclasses.replace(make_req(), task="ai_review")
    resp = await _gw().complete(req, tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    assert resp.parsed == Answer(cause_code="c", refs=[])
    body = json.loads(route.calls[0].request.content)
    assert body["tool_choice"] == {"type": "tool", "name": "answer"}
    assert body["max_tokens"] == req.max_output_tokens
    assert [t["name"] for t in body["tools"]] == ["answer"]
    assert "thinking" not in body


async def test_ai_review_without_tool_block_is_still_a_schema_error():
    fake = _FakeClient([types.SimpleNamespace(type="text", text="Review follows.")], stop_reason="max_tokens")
    req = dataclasses.replace(_guarded_req(), task="ai_review")
    with pytest.raises(LlmSchemaError) as e:
        await AnthropicProvider(api_key=None, model="m", client=fake).complete(req)
    assert e.value.raw_text == "Review follows."
    assert fake.kwargs["tool_choice"] == {"type": "tool", "name": "answer"}


async def test_text_only_response_raises_schema_error():
    fake = _FakeClient([types.SimpleNamespace(type="text", text="I cannot.")], stop_reason="end_turn")
    with pytest.raises(LlmSchemaError) as e:
        await AnthropicProvider(api_key=None, model="m", client=fake).complete(_guarded_req())
    assert e.value.raw_text == "I cannot."
    assert (e.value.provider, e.value.model) == ("anthropic", "claude-test")


async def test_tool_use_response_parses():
    answer = {"cause_code": "heater_fail", "refs": ["ev1"]}
    fake = _FakeClient([types.SimpleNamespace(type="text", text="Here it is."), _tool_block(input=answer)])
    resp = await AnthropicProvider(api_key=None, model="m", client=fake).complete(_guarded_req())
    assert json.loads(resp.raw_text) == answer
    assert resp.provider == "anthropic"
    assert resp.model == "claude-test"
    assert (resp.input_tokens, resp.output_tokens) == (13, 5)
    assert resp.finish_reason == "tool_use"


# --- ADR-122 D1/D2: the API's error type and message are kept on LlmHttpError ---

_API_ERROR_TEXT = "Your credit balance is too low to access the Anthropic API."


async def _http_error(response):
    route = respx.post(URL).mock(return_value=response)
    with pytest.raises(LlmHttpError) as e:
        await _gw().complete(make_req(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    assert route.call_count == 1
    return e.value


def _error_body(error_type, message):
    return {"type": "error", "error": {"type": error_type, "message": message}}


@respx.mock
async def test_http_error_keeps_the_api_error_type_and_message():
    exc = await _http_error(httpx.Response(400, json=_error_body("invalid_request_error", _API_ERROR_TEXT)))
    assert exc.status_code == 400
    assert exc.error_type == "invalid_request_error"
    assert exc.error_message == _API_ERROR_TEXT


@respx.mock
async def test_http_error_message_is_truncated_to_300_characters():
    from src.api.services.llm.providers.anthropic import API_ERROR_TEXT_MAX

    assert API_ERROR_TEXT_MAX == 300
    message = "".join(chr(ord("a") + i % 26) for i in range(1000))
    long_type = "t" * 299 + "XYZ"
    exc = await _http_error(httpx.Response(400, json=_error_body(long_type, message)))
    assert exc.error_message == message[:300]
    assert len(exc.error_message) == 300
    assert exc.error_type == long_type[:300]
    assert len(exc.error_type) == 300


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(400, text="upstream says no: <html>bad</html>"), (None, None)),
        (httpx.Response(400, json={"type": "error"}), (None, None)),
        (httpx.Response(400, json={"type": "error", "error": "invalid_request_error"}), (None, None)),
        (httpx.Response(400, json=_error_body(7, ["not", "a", "string"])), (None, None)),
        (httpx.Response(400, json=_error_body("invalid_request_error", None)), ("invalid_request_error", None)),
        (httpx.Response(400, json=_error_body({"nested": 1}, _API_ERROR_TEXT)), (None, _API_ERROR_TEXT)),
    ],
    ids=["text-body", "no-error-key", "error-not-object", "type-message-not-str",
         "message-not-str", "type-not-str"],
)
@respx.mock
async def test_http_error_fields_are_none_without_a_json_error_object(response, expected):
    exc = await _http_error(response)
    assert (exc.error_type, exc.error_message) == expected
    assert str(exc) == "provider HTTP 400 BadRequestError"


@respx.mock
async def test_http_error_text_holds_no_request_or_header():
    route = respx.post(URL).mock(
        return_value=httpx.Response(400, json=_error_body("invalid_request_error", _API_ERROR_TEXT)))
    with pytest.raises(LlmHttpError) as e:
        await _gw().complete(make_req(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    exc = e.value
    sent = route.calls[0].request
    assert sent.headers["x-api-key"] == "test-key"
    payload = make_req().evidence.to_json()
    assert payload in json.loads(sent.content)["messages"][0]["content"]
    for text in (exc.error_type, exc.error_message, str(exc)):
        assert "test-key" not in text
        assert payload not in text
        assert "x-api-key" not in text.lower()
    assert exc.error_message == _API_ERROR_TEXT


@respx.mock
async def test_http_error_str_and_retryable_are_unchanged():
    exc = await _http_error(httpx.Response(400, json=_error_body("invalid_request_error", _API_ERROR_TEXT)))
    assert str(exc) == "provider HTTP 400 BadRequestError"
    assert exc.args == ("provider HTTP 400 BadRequestError",)
    assert exc.retryable is False
    assert LlmHttpError(429).retryable is True
    assert LlmHttpError(503).retryable is True
    assert LlmHttpError(400).retryable is False
    assert LlmHttpError(400).error_type is None
    assert LlmHttpError(400).error_message is None
    assert str(LlmHttpError(400, "BadRequestError", error_type="t", error_message="m")) == \
        "provider HTTP 400 BadRequestError"
