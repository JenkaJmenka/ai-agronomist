"""The Voyage AI embedder on a fake HTTP transport (ADR-068 D2 to D7, task KB-7).

Every VoyageEmbedder here is built with an ``httpx.MockTransport`` whose handler
records each request, and with a recording ``sleep``. No test opens a socket,
reads a real key or needs VOYAGE_API_KEY in the real environment.
"""

from __future__ import annotations

import dataclasses
import datetime
import json
import logging
import math
import shutil
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import pytest
from sqlalchemy import select

from src.api.services.kb.egress import KbEgressViolation
from src.api.services.kb.embedder import (
    Embedder,
    HashTestEmbedder,
    KbConfigError,
    KbEmbedderError,
    get_embedder,
)
from src.api.services.kb.ingest import ingest_directory
from src.api.services.kb.retrieve import KbQuery, render_query_text, retrieve
from src.api.services.kb.settings import KbEmbedderSettings
from src.api.services.kb.voyage import VOYAGE_EMBEDDINGS_URL, VoyageEmbedder
from src.db.models import KB_EMBEDDING_DIM, KbChunk

TEST_KEY = "test-key-not-real"
FIXTURES = Path(__file__).parent / "fixtures"
VOYAGE_ENV = (
    "VOYAGE_API_KEY",
    "KB_VOYAGE_MODEL",
    "KB_VOYAGE_TIMEOUT_SECONDS",
    "KB_VOYAGE_MAX_RETRIES",
    "KB_VOYAGE_BATCH_SIZE",
)


def fake_vector(text: str) -> list[float]:
    """A distinct, deterministic 1024-long vector per text."""
    return HashTestEmbedder().embed_query(text)


def ok_answer(inputs: list[str], *, order: Optional[list[int]] = None, tokens: int = 7) -> httpx.Response:
    indices = order if order is not None else list(range(len(inputs)))
    data = [
        {"object": "embedding", "embedding": fake_vector(inputs[i]), "index": i} for i in indices
    ]
    return httpx.Response(
        200,
        json={
            "object": "list",
            "data": data,
            "model": "fake",
            "usage": {"total_tokens": tokens * len(inputs)},
        },
    )


class Recorder:
    """Handler of an httpx.MockTransport: records each request, answers through ``respond``."""

    def __init__(self, respond: Optional[Callable[[httpx.Request, dict], httpx.Response]] = None):
        self.requests: list[dict[str, Any]] = []
        self.respond = respond or (lambda request, body: ok_answer(body["input"]))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        self.requests.append(
            {
                "method": request.method,
                "url": str(request.url),
                "headers": dict(request.headers),
                "body": body,
            }
        )
        return self.respond(request, body)

    @property
    def inputs(self) -> list[list[str]]:
        return [record["body"]["input"] for record in self.requests]


def make(
    respond: Optional[Callable[[httpx.Request, dict], httpx.Response]] = None, **overrides: Any
) -> tuple[VoyageEmbedder, Recorder, list[float]]:
    recorder = Recorder(respond)
    sleeps: list[float] = []
    settings = dataclasses.replace(KbEmbedderSettings(voyage_api_key=TEST_KEY), **overrides)
    embedder = VoyageEmbedder(settings, transport=httpx.MockTransport(recorder), sleep=sleeps.append)
    return embedder, recorder, sleeps


QUERY = KbQuery(detector="stuck_tolerant", sensor_type="relative_humidity", period="night")


# --- request shape ---------------------------------------------------------------------------


def test_document_request_shape():
    embedder, recorder, sleeps = make()
    texts = ["Title one\n\nBody one.", "Title two\n\nBody two."]
    vectors = embedder.embed_documents(texts)

    assert len(recorder.requests) == 1
    request = recorder.requests[0]
    assert request["method"] == "POST"
    assert request["url"] == VOYAGE_EMBEDDINGS_URL == "https://api.voyageai.com/v1/embeddings"
    assert request["headers"]["authorization"] == "Bearer test-key-not-real"
    assert request["headers"]["content-type"] == "application/json"
    body = request["body"]
    assert set(body) == {"input", "model", "input_type", "output_dimension", "truncation"}
    assert body["input"] == texts
    assert body["input_type"] == "document"
    assert body["output_dimension"] == 1024 == KB_EMBEDDING_DIM
    assert body["truncation"] is False
    assert body["model"] == "voyage-3.5"
    assert vectors == [fake_vector(t) for t in texts]
    assert sleeps == []


def test_query_request_uses_input_type_query():
    embedder, recorder, _ = make()
    text = render_query_text(QUERY)
    vector = embedder.embed_query(text)

    assert len(recorder.requests) == 1
    body = recorder.requests[0]["body"]
    assert body["input"] == [text]
    assert body["input_type"] == "query"
    assert vector == fake_vector(text)
    assert len(vector) == KB_EMBEDDING_DIM


def test_batches_keep_batch_size_and_input_order():
    def reversed_answer(request, body):
        return ok_answer(body["input"], order=list(reversed(range(len(body["input"])))))

    embedder, recorder, _ = make(reversed_answer, batch_size=64)
    texts = [f"Chunk title {i}\n\nChunk body number {i}." for i in range(150)]
    vectors = embedder.embed_documents(texts)

    assert [len(batch) for batch in recorder.inputs] == [64, 64, 22]
    assert [text for batch in recorder.inputs for text in batch] == texts
    assert all(r["body"]["input_type"] == "document" for r in recorder.requests)
    assert vectors == [fake_vector(t) for t in texts]


def test_empty_document_list_makes_no_request():
    embedder, recorder, sleeps = make()
    assert embedder.embed_documents([]) == []
    assert recorder.requests == []
    assert sleeps == []


# --- answer checks ---------------------------------------------------------------------------


def answer_with(items: list[dict]) -> Callable[[httpx.Request, dict], httpx.Response]:
    return lambda request, body: httpx.Response(200, json={"object": "list", "data": items})


def test_wrong_vector_length_raises_and_returns_nothing():
    def short(request, body):
        items = [{"embedding": [0.5] * 512, "index": i} for i in range(len(body["input"]))]
        return httpx.Response(200, json={"data": items})

    embedder, recorder, sleeps = make(short)
    result: Any = "not set"
    with pytest.raises(KbEmbedderError) as info:
        result = embedder.embed_documents(["Title\n\nBody one.", "Title\n\nBody two."])
    assert result == "not set"
    assert str(info.value) == "voyage: bad response (vector_length)"
    # An answer check is not retried.
    assert len(recorder.requests) == 1 and sleeps == []


def test_wrong_vector_count_raises():
    one = [{"embedding": [0.1] * KB_EMBEDDING_DIM, "index": 0}]
    embedder, recorder, _ = make(answer_with(one))
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents(["Title\n\nBody one.", "Title\n\nBody two."])
    assert str(info.value) == "voyage: bad response (vector_count)"
    assert len(recorder.requests) == 1


@pytest.mark.parametrize(
    "indices",
    [[0, 0], [1, 1], [0, 2], [1, 2], [-1, 0], [0, None], [0, True], [0, "1"], [0, 1.0]],
)
def test_duplicate_or_missing_index_raises(indices):
    items = []
    for index in indices:
        item: dict[str, Any] = {"embedding": [0.1] * KB_EMBEDDING_DIM}
        if index is not None:
            item["index"] = index
        items.append(item)
    embedder, recorder, _ = make(answer_with(items))
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents(["Title\n\nBody one.", "Title\n\nBody two."])
    assert str(info.value) == "voyage: bad response (index)"
    assert len(recorder.requests) == 1


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), True, "0.5", None])
def test_non_finite_value_raises(bad):
    def answer(request, body):
        vector: list[Any] = [0.1] * KB_EMBEDDING_DIM
        vector[100] = bad
        # json.dumps writes NaN and Infinity literals; httpx reads them back as floats.
        content = json.dumps({"data": [{"embedding": vector, "index": 0}]})
        return httpx.Response(200, content=content, headers={"content-type": "application/json"})

    embedder, _, _ = make(answer)
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents(["Title\n\nBody one."])
    assert str(info.value) == "voyage: bad response (vector_value)"


# --- retries ---------------------------------------------------------------------------------


def test_retries_429_and_503_then_succeeds():
    statuses = [429, 503]

    def flaky(request, body):
        if statuses:
            return httpx.Response(statuses.pop(0), text="busy")
        return ok_answer(body["input"])

    embedder, recorder, sleeps = make(flaky, max_retries=2)
    texts = ["Title\n\nBody one."]
    assert embedder.embed_documents(texts) == [fake_vector(texts[0])]
    assert len(recorder.requests) == 3
    assert sleeps == [1, 2]


def test_timeout_gives_up_after_max_retries():
    def timeout(request, body):
        raise httpx.ReadTimeout("read timed out", request=request)

    embedder, recorder, sleeps = make(timeout, max_retries=2)
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents(["Title\n\nBody one."])
    assert len(recorder.requests) == 3
    assert sleeps == [1, 2]
    assert str(info.value) == "voyage: timeout after 3 attempts"
    assert info.value.__cause__ is None and info.value.__context__ is None


@pytest.mark.parametrize("status", [400, 401, 403])
def test_no_retry_on_400_401_403(status):
    embedder, recorder, sleeps = make(lambda request, body: httpx.Response(status), max_retries=5)
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents(["Title\n\nBody one."])
    assert len(recorder.requests) == 1
    assert sleeps == []
    assert str(info.value) == f"voyage: HTTP {status}"


# --- key, text and body never leak -----------------------------------------------------------


def test_error_and_logs_hold_no_key_no_text_no_response_body(caplog):
    input_text = "Private greenhouse note 4711\n\nOperator wrote about house seven."
    body_text = (
        f"BODY-ECHO invalid api key {TEST_KEY}; you sent: {input_text}; Authorization: Bearer {TEST_KEY}"
    )

    def unauthorized(request, body):
        return httpx.Response(401, text=body_text)

    caplog.set_level(logging.DEBUG)
    for name in ("kb.embedder", "httpx", "httpcore"):
        caplog.set_level(logging.DEBUG, logger=name)
    embedder, recorder, _ = make(unauthorized)
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents([input_text])
    exc = info.value

    # The request did carry the key and the text: the assertions below are about what comes back.
    assert recorder.requests[0]["headers"]["authorization"] == f"Bearer {TEST_KEY}"
    assert recorder.requests[0]["body"]["input"] == [input_text]
    assert caplog.records, "the embedder logs at least its outcome line"

    settings = embedder._settings
    places = [str(exc), repr(exc), repr(embedder), repr(settings), *map(str, exc.args)]
    places += [record.getMessage() for record in caplog.records]
    places += [caplog.text]
    secrets = [TEST_KEY, input_text, "Private greenhouse note", "house seven", body_text, "BODY-ECHO"]
    for place in places:
        for secret in secrets:
            assert secret not in place
    assert str(exc) == "voyage: HTTP 401"
    assert exc.__cause__ is None
    assert exc.__context__ is None


def test_success_log_line_holds_counts_only(caplog):
    caplog.set_level(logging.DEBUG, logger="kb.embedder")
    embedder, _, _ = make()
    texts = ["Unique title alpha\n\nUnique body alpha.", "Unique title beta\n\nUnique body beta."]
    embedder.embed_documents(texts)

    lines = [r for r in caplog.records if r.name == "kb.embedder" and r.levelno == logging.INFO]
    assert len(lines) == 1
    message = lines[0].getMessage()
    assert message.startswith("kb embed provider=voyage model=voyage-3.5 input_type=document ")
    assert "texts=2" in message
    assert "total_tokens=14" in message
    assert "latency_ms=" in message
    assert message.endswith("outcome=ok")
    for text in texts:
        assert text not in message
    assert "Unique" not in message and TEST_KEY not in message
    assert not [r for r in caplog.records if r.name == "kb.embedder" and r.levelno == logging.WARNING]


# --- construction and settings ---------------------------------------------------------------


@pytest.mark.parametrize("key_value", [None, ""])
def test_missing_key_raises_config_error_naming_the_variable(monkeypatch, key_value):
    for name in VOYAGE_ENV:
        monkeypatch.delenv(name, raising=False)
    if key_value is not None:
        monkeypatch.setenv("VOYAGE_API_KEY", key_value)
    with pytest.raises(KbConfigError) as info:
        get_embedder("voyage")
    assert "VOYAGE_API_KEY" in str(info.value)


def test_get_embedder_voyage_builds_from_env_without_a_request(monkeypatch):
    for name in VOYAGE_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("VOYAGE_API_KEY", TEST_KEY)
    sent: list[httpx.Request] = []

    def no_send(self, request, *args, **kwargs):
        sent.append(request)
        raise AssertionError("construction must not send a request")

    monkeypatch.setattr(httpx.Client, "send", no_send)
    embedder = get_embedder("voyage")

    assert isinstance(embedder, VoyageEmbedder)
    assert isinstance(embedder, Embedder)
    assert embedder.model_id == "voyage:voyage-3.5"
    assert embedder.dim == KB_EMBEDDING_DIM
    assert sent == []
    assert TEST_KEY not in repr(embedder)
    assert "voyage-3.5" in repr(embedder)


def test_model_override_changes_model_id_and_request_model():
    settings = KbEmbedderSettings.from_env(
        {"VOYAGE_API_KEY": TEST_KEY, "KB_VOYAGE_MODEL": "voyage-4-lite"}
    )
    assert settings.voyage_model == "voyage-4-lite"
    recorder = Recorder()
    embedder = VoyageEmbedder(settings, transport=httpx.MockTransport(recorder), sleep=lambda s: None)
    assert embedder.model_id == "voyage:voyage-4-lite"
    embedder.embed_documents(["Title\n\nBody."])
    assert recorder.requests[0]["body"]["model"] == "voyage-4-lite"


def test_settings_defaults():
    defaults = KbEmbedderSettings.from_env({})
    assert defaults == KbEmbedderSettings(
        voyage_api_key=None, voyage_model="voyage-3.5", timeout_seconds=30.0, max_retries=2, batch_size=64
    )
    empty = KbEmbedderSettings.from_env({name: "" for name in VOYAGE_ENV})
    assert empty == defaults
    custom = KbEmbedderSettings.from_env(
        {
            "VOYAGE_API_KEY": TEST_KEY,
            "KB_VOYAGE_TIMEOUT_SECONDS": "120",
            "KB_VOYAGE_MAX_RETRIES": "0",
            "KB_VOYAGE_BATCH_SIZE": "128",
        }
    )
    assert (custom.voyage_api_key, custom.timeout_seconds, custom.max_retries, custom.batch_size) == (
        TEST_KEY, 120.0, 0, 128,
    )
    assert TEST_KEY not in repr(custom)
    with pytest.raises(dataclasses.FrozenInstanceError):
        custom.batch_size = 1  # type: ignore[misc]


@pytest.mark.parametrize(
    "name,value",
    [
        ("KB_VOYAGE_BATCH_SIZE", "0"),
        ("KB_VOYAGE_BATCH_SIZE", "129"),
        ("KB_VOYAGE_BATCH_SIZE", "many"),
        ("KB_VOYAGE_TIMEOUT_SECONDS", "0"),
        ("KB_VOYAGE_TIMEOUT_SECONDS", "121"),
        ("KB_VOYAGE_TIMEOUT_SECONDS", "abc"),
        ("KB_VOYAGE_TIMEOUT_SECONDS", "nan"),
        ("KB_VOYAGE_MAX_RETRIES", "-1"),
        ("KB_VOYAGE_MAX_RETRIES", "6"),
        ("KB_VOYAGE_MAX_RETRIES", "1.5"),
        ("KB_VOYAGE_MODEL", "voyage 3.5"),
        ("KB_VOYAGE_MODEL", "voyage/3.5"),
        ("KB_VOYAGE_MODEL", "v" * 101),
    ],
)
def test_settings_reject_bad_values(name, value):
    with pytest.raises(KbConfigError) as info:
        KbEmbedderSettings.from_env({"VOYAGE_API_KEY": TEST_KEY, name: value})
    message = str(info.value)
    assert name in message
    assert TEST_KEY not in message


# --- egress at the embedder's door -----------------------------------------------------------


def test_refused_text_sends_nothing():
    embedder, recorder, _ = make()
    texts = ["Title one\n\nBody one.", "x" * 3000, "Title two\n\nBody two."]
    with pytest.raises(KbEgressViolation) as info:
        embedder.embed_documents(texts)
    assert info.value.rule == "too_long"
    assert recorder.requests == []

    with pytest.raises(KbEgressViolation) as info:
        embedder.embed_query("why is my humidity flat")
    assert info.value.rule == "query_shape"
    assert recorder.requests == []


# --- the callers: ingest and retrieve --------------------------------------------------------


async def test_ingest_with_voyage_embeds_shared_chunks_and_never_per_site(db_session, tmp_path):
    kb_dir = tmp_path / "kb"
    shutil.copytree(FIXTURES / "valid", kb_dir)
    site_dir = tmp_path / "site"
    shutil.copytree(FIXTURES / "per_site", site_dir)

    embedder, recorder, _ = make()
    report = await ingest_directory(db_session, kb_dir, embedder=embedder)
    assert report.embedded == 3

    shared = list(
        (await db_session.scalars(select(KbChunk).where(KbChunk.scope_key == "shared"))).all()
    )
    assert len(shared) == 3
    sent = [text for batch in recorder.inputs for text in batch]
    assert sorted(sent) == sorted(f"{row.title}\n\n{row.body}" for row in shared)
    assert all(r["body"]["input_type"] == "document" for r in recorder.requests)
    for row in shared:
        assert row.embedding_model == "voyage:voyage-3.5"
        assert len(row.embedding) == KB_EMBEDDING_DIM
        assert row.embedding == fake_vector(f"{row.title}\n\n{row.body}")

    requests_after_first = len(recorder.requests)
    assert requests_after_first >= 1
    again = await ingest_directory(db_session, kb_dir, embedder=embedder)
    assert again.embedded == 0
    assert len(recorder.requests) == requests_after_first

    site_embedder, site_recorder, _ = make()
    site_report = await ingest_directory(
        db_session, site_dir, embedder=site_embedder, tenant_id="tenant_a"
    )
    assert site_report.added == 2
    assert site_recorder.requests == []
    assert len(recorder.requests) == requests_after_first
    site_rows = list(
        (await db_session.scalars(select(KbChunk).where(KbChunk.tenant_id == "tenant_a"))).all()
    )
    assert len(site_rows) == 2
    assert all(row.embedding is None and row.embedding_model is None for row in site_rows)


def seeded_chunk(chunk_id: str, collection: str, *, tenant_id=None, greenhouse_id=None,
                 embedding=None, embedding_model=None, detector=None, sensor_type=None) -> KbChunk:
    if tenant_id is None:
        scope_key = "shared"
    elif greenhouse_id is None:
        scope_key = f"t:{tenant_id}"
    else:
        scope_key = f"t:{tenant_id}|g:{greenhouse_id}"
    return KbChunk(
        scope_key=scope_key, chunk_id=chunk_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        collection=collection, title=f"title {chunk_id}", body=f"PRIVATE body of {chunk_id}",
        source="test fixture", licence="own", licence_status="checked", text_origin="own",
        language="en", detector=detector, sensor_type=sensor_type, version=1,
        review_status="reviewed", reviewed_by="reviewer", review_date=datetime.date(2026, 12, 1),
        stale_review=False, content_hash="1" * 64, text_hash="0" * 64,
        embedding=embedding, embedding_model=embedding_model,
        updated_at=datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc),
    )


async def test_retrieve_with_voyage_sends_only_the_rendered_query_text(db_session):
    query_text = render_query_text(QUERY)
    db_session.add_all(
        [
            seeded_chunk("greenhouse_profile/house#a1", "greenhouse_profile",
                         tenant_id="tenant_a", greenhouse_id="gh_1"),
            seeded_chunk("operator_verdicts/v1", "operator_verdicts", tenant_id="tenant_a",
                         greenhouse_id="gh_1", detector="stuck_tolerant",
                         sensor_type="relative_humidity"),
            seeded_chunk("alert_playbooks/p#1", "alert_playbooks", detector="stuck_tolerant"),
            seeded_chunk("crop_climate/tomato#night", "crop_climate",
                         embedding=fake_vector(query_text), embedding_model="voyage:voyage-3.5"),
        ]
    )
    await db_session.commit()

    embedder, recorder, _ = make()
    result = await retrieve(db_session, tenant_id="tenant_a", greenhouse_id="gh_1", query=QUERY,
                            embedder=embedder)

    assert len(recorder.requests) == 1
    body = recorder.requests[0]["body"]
    assert body["input"] == [query_text]
    assert body["input_type"] == "query"
    assert "PRIVATE" not in json.dumps(body) and "tenant_a" not in json.dumps(body)
    by_id = {item.chunk_id: item for item in result.items}
    assert "greenhouse_profile/house#a1" in by_id
    nearest = by_id["crop_climate/tomato#night"]
    assert nearest.distance is not None and math.isclose(nearest.distance, 0.0, abs_tol=1e-9)


# --- review notes of KB-7 (ADR-071, task KB-7r) ----------------------------------------------


def info_lines(caplog) -> list[str]:
    return [
        r.getMessage() for r in caplog.records if r.name == "kb.embedder" and r.levelno == logging.INFO
    ]


def warning_lines(caplog) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "kb.embedder" and r.levelno == logging.WARNING
    ]


def capture_all_loggers(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    for name in ("kb.embedder", "httpx", "httpcore"):
        caplog.set_level(logging.DEBUG, logger=name)


@pytest.mark.parametrize(
    "answer,check",
    [
        (lambda: httpx.Response(200, text="not json"), "not_json"),
        (lambda: httpx.Response(200, json=[1, 2]), "not_object"),
        (lambda: httpx.Response(200, json={"data": "x"}), "data"),
        (lambda: httpx.Response(200, json={}), "data"),
        (lambda: httpx.Response(200, json={"data": ["x"]}), "item"),
    ],
    ids=["not_json", "not_object", "data_string", "data_missing", "item"],
)
def test_answer_shape_checks_name_the_failed_check(caplog, answer, check):
    caplog.set_level(logging.DEBUG, logger="kb.embedder")
    embedder, recorder, sleeps = make(lambda request, body: answer(), max_retries=5)
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents(["Title\n\nBody one."])
    assert str(info.value) == f"voyage: bad response ({check})"
    assert len(recorder.requests) == 1
    assert sleeps == []
    lines = info_lines(caplog)
    assert len(lines) == 1
    assert lines[0].endswith(f"outcome=bad_response_{check}")


@pytest.mark.parametrize("sign", ["", "-"])
def test_oversized_integer_value_is_a_bad_response(caplog, sign):
    digits = sign + "1" + "0" * 400

    def answer(request, body):
        vector = json.dumps([0.1] * KB_EMBEDDING_DIM)
        # The integer goes into the content as JSON digits, at position 0 of the embedding.
        vector = "[" + digits + vector[len("[0.1") :]
        content = '{"data": [{"embedding": ' + vector + ', "index": 0}]}'
        assert digits + ", 0.1" in content
        assert len(json.loads(content)["data"][0]["embedding"]) == KB_EMBEDDING_DIM
        return httpx.Response(200, content=content, headers={"content-type": "application/json"})

    caplog.set_level(logging.DEBUG, logger="kb.embedder")
    embedder, recorder, sleeps = make(answer, max_retries=5)
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents(["Title\n\nBody one."])
    exc = info.value
    assert str(exc) == "voyage: bad response (vector_value)"
    assert len(recorder.requests) == 1
    assert sleeps == []
    assert exc.__cause__ is None and exc.__context__ is None
    lines = info_lines(caplog)
    assert len(lines) == 1
    assert lines[0].endswith("outcome=bad_response_vector_value")


@pytest.mark.parametrize("recovers", [False, True], ids=["exhausted", "recovers"])
def test_connection_error_is_retried_then_reported(caplog, recovers):
    failures = [0]

    def refuse(request, body):
        if recovers and failures[0] >= 1:
            return ok_answer(body["input"])
        failures[0] += 1
        raise httpx.ConnectError("SECRET-HOST-TEXT could not connect", request=request)

    capture_all_loggers(caplog)
    embedder, recorder, sleeps = make(refuse, max_retries=2)
    texts = ["Title\n\nBody one."]
    if recovers:
        assert embedder.embed_documents(texts) == [fake_vector(texts[0])]
        assert len(recorder.requests) == 2
        assert sleeps == [1]
    else:
        with pytest.raises(KbEmbedderError) as info:
            embedder.embed_documents(texts)
        exc = info.value
        assert len(recorder.requests) == 3
        assert sleeps == [1, 2]
        assert str(exc) == "voyage: connection error after 3 attempts"
        assert exc.__cause__ is None and exc.__context__ is None
        assert "SECRET-HOST-TEXT" not in repr(exc)
    assert caplog.records
    for record in caplog.records:
        assert "SECRET-HOST-TEXT" not in record.getMessage()
    assert "SECRET-HOST-TEXT" not in caplog.text


def test_request_failed_names_the_error_class_and_is_not_retried(caplog):
    def broken(request, body):
        raise httpx.DecodingError(f"BODY-ECHO could not decode; key {TEST_KEY}", request=request)

    capture_all_loggers(caplog)
    embedder, recorder, sleeps = make(broken, max_retries=5)
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents(["Title\n\nBody one."])
    exc = info.value
    assert len(recorder.requests) == 1
    assert sleeps == []
    assert str(exc) == "voyage: request failed (DecodingError)"
    lines = info_lines(caplog)
    assert len(lines) == 1
    assert lines[0].endswith("outcome=request_failed_DecodingError")
    assert exc.__cause__ is None and exc.__context__ is None
    places = [str(exc), repr(exc), caplog.text, *(r.getMessage() for r in caplog.records)]
    for place in places:
        assert TEST_KEY not in place
        assert "BODY-ECHO" not in place


@pytest.mark.parametrize("status", [429, 503])
def test_http_status_exhaustion_message(status):
    embedder, recorder, sleeps = make(lambda request, body: httpx.Response(status), max_retries=2)
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents(["Title\n\nBody one."])
    assert len(recorder.requests) == 3
    assert sleeps == [1, 2]
    assert str(info.value) == f"voyage: HTTP {status} after 3 attempts"


def test_retry_warning_line_and_later_error_hold_no_secret(caplog):
    input_text = "Private greenhouse note 4711\n\nOperator wrote about house seven."
    body_text = f"BODY-ECHO key {TEST_KEY}; you sent: {input_text}"
    statuses = [503, 401]

    def answer(request, body):
        response = httpx.Response(statuses.pop(0), text=body_text)
        assert "retry-after" not in response.headers
        return response

    capture_all_loggers(caplog)
    embedder, recorder, sleeps = make(answer, max_retries=2)
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents([input_text])
    exc = info.value

    assert len(recorder.requests) == 2
    for request in recorder.requests:
        assert request["headers"]["authorization"] == f"Bearer {TEST_KEY}"
        assert request["body"]["input"] == [input_text]
    assert sleeps == [1]
    assert str(exc) == "voyage: HTTP 401"

    warnings = warning_lines(caplog)
    assert len(warnings) == 1
    assert warnings[0].startswith(
        "kb embed retry provider=voyage model=voyage-3.5 attempt=1 of 3 reason=http_503"
    )
    assert "pause_s=1" in warnings[0]

    secrets = [TEST_KEY, input_text, "Private greenhouse note", "house seven", "BODY-ECHO"]
    places = [str(exc), repr(exc), caplog.text, *(r.getMessage() for r in caplog.records)]
    for place in places:
        for secret in secrets:
            assert secret not in place


def test_redirect_is_reported_and_not_followed():
    def redirect(request, body):
        if request.url.host != "api.voyageai.com":
            return ok_answer(body["input"])
        return httpx.Response(302, headers={"Location": "https://other.example/v1/embeddings"})

    embedder, recorder, sleeps = make(redirect, max_retries=5)
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents(["Title\n\nBody one."])
    assert len(recorder.requests) == 1
    assert recorder.requests[0]["url"] == VOYAGE_EMBEDDINGS_URL
    assert sleeps == []
    assert str(info.value) == "voyage: HTTP 302"


def test_key_whitespace_is_stripped_and_blank_counts_as_unset(monkeypatch):
    settings = KbEmbedderSettings.from_env({"VOYAGE_API_KEY": "  " + TEST_KEY + "\n"})
    assert settings.voyage_api_key == TEST_KEY
    recorder = Recorder()
    embedder = VoyageEmbedder(settings, transport=httpx.MockTransport(recorder), sleep=lambda s: None)
    embedder.embed_documents(["Title\n\nBody."])
    assert recorder.requests[0]["headers"]["authorization"] == "Bearer test-key-not-real"

    assert KbEmbedderSettings.from_env({"VOYAGE_API_KEY": "    "}).voyage_api_key is None
    assert KbEmbedderSettings.from_env({"VOYAGE_API_KEY": "\n\t"}).voyage_api_key is None

    for name in VOYAGE_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("VOYAGE_API_KEY", "   ")
    with pytest.raises(KbConfigError) as info:
        get_embedder("voyage")
    assert "VOYAGE_API_KEY" in str(info.value)


@pytest.mark.parametrize(
    "value",
    ["abc def", "abc\ndef", "abc\x00def", "abcédef"],
    ids=["inner_space", "inner_newline", "nul", "non_ascii"],
)
def test_malformed_key_is_a_config_error_naming_only_the_variable(value):
    with pytest.raises(KbConfigError) as info:
        KbEmbedderSettings.from_env({"VOYAGE_API_KEY": value})
    message = str(info.value)
    assert "VOYAGE_API_KEY" in message
    assert "abc" not in message and "def" not in message

    recorder = Recorder()
    with pytest.raises(KbConfigError) as info:
        VoyageEmbedder(
            KbEmbedderSettings(voyage_api_key=value),
            transport=httpx.MockTransport(recorder),
            sleep=lambda s: None,
        )
    message = str(info.value)
    assert "VOYAGE_API_KEY" in message
    assert "abc" not in message and "def" not in message
    assert recorder.requests == []


def test_context_manager_closes_and_a_closed_embedder_refuses():
    embedder, recorder, _ = make()
    text = "Title\n\nBody one."
    with embedder as entered:
        assert entered is embedder
        assert entered.embed_documents([text]) == [fake_vector(text)]
    assert embedder._client.is_closed
    count = len(recorder.requests)
    assert count == 1

    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_documents([text])
    assert str(info.value) == "voyage: embedder is closed"
    with pytest.raises(KbEmbedderError) as info:
        embedder.embed_query(render_query_text(QUERY))
    assert str(info.value) == "voyage: embedder is closed"
    assert len(recorder.requests) == count
    embedder.close()


RETRY_AFTER_IGNORED = ["Wed, 21 Oct 2026 07:28:00 GMT", "-5", "abc", "", "1.5"]


@pytest.mark.parametrize(
    "answers,expected_sleeps",
    [
        ([(429, "7"), (503, "100000")], [7, 60]),
        ([(503, None), (429, "1")], [1, 2]),
        *[([(429, value), (503, value)], [1, 2]) for value in RETRY_AFTER_IGNORED],
    ],
    ids=["seconds_then_cap", "below_backoff", *[f"ignored_{v!r}" for v in RETRY_AFTER_IGNORED]],
)
def test_retry_after_seconds_lengthen_the_pause_up_to_the_cap(caplog, answers, expected_sleeps):
    pending = list(answers)

    def answer(request, body):
        if not pending:
            return ok_answer(body["input"])
        status, retry_after = pending.pop(0)
        headers = {} if retry_after is None else {"Retry-After": retry_after}
        return httpx.Response(status, headers=headers)

    caplog.set_level(logging.DEBUG, logger="kb.embedder")
    embedder, recorder, sleeps = make(answer, max_retries=2)
    texts = ["Title\n\nBody one."]
    assert embedder.embed_documents(texts) == [fake_vector(texts[0])]
    assert len(recorder.requests) == 3
    assert sleeps == expected_sleeps
    warnings = warning_lines(caplog)
    assert len(warnings) == 2
    assert warnings[0].endswith(f"pause_s={expected_sleeps[0]}")
    assert warnings[1].endswith(f"pause_s={expected_sleeps[1]}")
