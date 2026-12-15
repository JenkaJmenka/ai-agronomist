"""The egress check of the knowledge-base embedder (ADR-068 D6, task KB-7)."""

from __future__ import annotations

import pytest

from src.api.services.kb.chunk_format import MAX_CHUNK_CHARS, MAX_TITLE_CHARS
from src.api.services.kb.egress import (
    MAX_DOCUMENT_CHARS,
    KbEgressViolation,
    check_document_texts,
    check_query_text,
)
from src.api.services.kb.embedder import KbConfigError, KbEmbedderError
from src.api.services.kb.retrieve import KbQuery, render_query_text
from src.vendors.channel_vocabulary import QUANTITIES

BASE = render_query_text(
    KbQuery(detector="stuck_tolerant", sensor_type="relative_humidity", period="night")
)


def rule_of(call, *args) -> str:
    with pytest.raises(KbEgressViolation) as info:
        call(*args)
    return info.value.rule


def test_rendered_query_of_any_kbquery_passes():
    queries = [
        KbQuery(detector="stuck_tolerant"),
        KbQuery(
            detector="humidity_flatline",
            sensor_type="vapour_pressure_deficit",
            fault_label="sensor_stuck_2",
            crop="tomato",
            stage="fruit_set",
            period="day",
            season="winter",
        ),
        KbQuery(detector="d", crop="a" * 64, stage="b" * 64, fault_label="c" * 64, season="summer"),
        *(KbQuery(detector="stuck_tolerant", sensor_type=quantity) for quantity in QUANTITIES),
    ]
    assert len(queries) == 3 + len(QUANTITIES)
    for query in queries:
        text = render_query_text(query)
        assert check_query_text(text) is None
        # The check is live for this very text: one extra character turns it into a refusal.
        assert rule_of(check_query_text, text + "x") == "query_shape"


@pytest.mark.parametrize(
    "text",
    [
        "why is my humidity flat",
        "detector stuck_tolerant",
        "Please explain the alert on house 3 of tenant_a",
        "detector {detector}; sensor type {sensor_type}; fault label {fault_label}; "
        "crop {crop}; stage {stage}; period {period}; season {season}",
    ],
)
def test_free_text_query_is_refused(text):
    assert rule_of(check_query_text, text) == "query_shape"


@pytest.mark.parametrize(
    "text",
    [
        BASE.replace("detector stuck_tolerant;", "detector stuck_tolerant extra;"),
        BASE.replace("crop unknown", "crop tomato cherry"),
        BASE + " please",
        BASE + " 42",
        BASE.replace("detector stuck_tolerant", "detector 42"),
        BASE.replace("detector stuck_tolerant", "detector 1abc"),
        BASE.replace("detector stuck_tolerant", "detector -1.5"),
        BASE.replace("; sensor type", ", sensor type"),
        BASE.replace("; sensor type", ";; sensor type"),
        BASE.replace("; crop", " | crop"),
        BASE.replace("crop unknown", "crop  unknown"),
        BASE.replace("crop unknown", "crop tomato-cherry"),
        BASE.replace("relative_humidity", "humidity"),
        BASE.replace("period night", "period evening"),
        BASE.replace("season unknown", "season spring"),
        " " + BASE,
        BASE + " ",
        BASE + "\n",
        BASE + "; tenant tenant_a",
    ],
)
def test_query_with_an_extra_word_number_or_separator_is_refused(text):
    assert text != BASE
    assert rule_of(check_query_text, text) == "query_shape"


def test_query_with_uppercase_or_overlong_code_is_refused():
    assert rule_of(check_query_text, BASE.replace("stuck_tolerant", "Stuck_tolerant")) == "query_shape"
    assert rule_of(check_query_text, BASE.replace("crop unknown", "crop TOMATO")) == "query_shape"
    assert rule_of(check_query_text, BASE.replace("night", "Night")) == "query_shape"
    assert rule_of(check_query_text, BASE.replace("crop unknown", "crop " + "a" * 65)) == "query_shape"
    assert rule_of(check_query_text, BASE.replace("stuck_tolerant", "s" * 65)) == "query_shape"
    # 64 characters is the limit and passes.
    assert check_query_text(BASE.replace("crop unknown", "crop " + "a" * 64)) is None


def test_document_at_the_limit_passes_and_one_character_more_is_refused():
    assert MAX_DOCUMENT_CHARS == MAX_TITLE_CHARS + 2 + MAX_CHUNK_CHARS == 2257
    at_limit = "t" * MAX_TITLE_CHARS + "\n\n" + "b" * MAX_CHUNK_CHARS
    assert len(at_limit) == MAX_DOCUMENT_CHARS
    assert check_document_texts(["short chunk text", at_limit]) is None
    assert rule_of(check_document_texts, ["short chunk text", at_limit + "b"]) == "too_long"


def test_email_is_refused_in_document_and_query():
    assert rule_of(check_document_texts, ["Ask grower.one@example.com for the log."]) == "email"
    assert rule_of(check_document_texts, ["fine text", "x a+b@mail.example.org y"]) == "email"
    # In a query the email rule comes before the shape rule.
    assert rule_of(check_query_text, BASE.replace("stuck_tolerant", "a@b.co")) == "email"
    assert rule_of(check_query_text, "mail ops@example.com now") == "email"
    # An at sign without a domain is not an email; the document passes.
    assert check_document_texts(["Pipe temperature @ 40 degrees."]) is None


@pytest.mark.parametrize("text", ["", " ", "   ", "\n", "\t \n"])
def test_empty_and_whitespace_texts_are_refused(text):
    assert rule_of(check_query_text, text) == "empty"
    assert rule_of(check_document_texts, [text]) == "empty"
    assert rule_of(check_document_texts, ["a valid chunk text", text]) == "empty"


def test_violation_message_holds_the_rule_and_not_the_text():
    secret = "Private note of grower.one@example.com about house 7"
    with pytest.raises(KbEgressViolation) as info:
        check_document_texts([secret])
    exc = info.value
    assert exc.rule == "email"
    assert str(exc) == "kb egress violation: email"
    assert "grower.one" not in repr(exc) and "house 7" not in repr(exc)
    assert isinstance(exc, KbEmbedderError) and isinstance(exc, KbConfigError)

    free = "why is my humidity flat in house 7"
    with pytest.raises(KbEgressViolation) as info:
        check_query_text(free)
    assert str(info.value) == "kb egress violation: query_shape"
    assert "humidity flat" not in repr(info.value)
