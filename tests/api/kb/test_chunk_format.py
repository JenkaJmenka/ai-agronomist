"""Knowledge-base file format: one test per rule of ADR-066 section 4 (task KB-2)."""

from __future__ import annotations

import dataclasses
import datetime
import inspect

import pytest

from src.api.services.kb import chunk_format
from src.api.services.kb.chunk_format import (
    KbFormatError,
    content_hash,
    parse_file,
    review_hash,
    text_hash,
    validate,
)

BASE_META: dict[str, str] = {
    "collection": "alert_playbooks",
    "source": "test fixture",
    "licence": "own",
    "licence_status": "checked",
    "text_origin": "own",
    "language": "en",
    "crop": "",
    "stage": "",
    "detector": "stuck_tolerant",
    "sensor_type": "relative_humidity",
    "version": "1",
    "review_status": "unreviewed",
    "reviewed_by": "",
    "review_date": "",
    "reviewed_sha256": "",
}
BODY = (
    "\n## First fixture title {#first}\n\nFixture body one.\n\n"
    "## Second fixture title {#second}\n\nFixture body two.\n"
)
PATH = "alert_playbooks/sample.md"


def make(overrides: dict[str, str] | None = None, *, drop: tuple[str, ...] = (),
         extra: tuple[str, ...] = (), body: str = BODY) -> str:
    meta = {**BASE_META, **(overrides or {})}
    lines = ["---"]
    lines += [f"{key}: {value}".rstrip() for key, value in meta.items() if key not in drop]
    lines += list(extra)
    lines.append("---")
    return "\n".join(lines) + "\n" + body


def check(text: str, *, per_site: bool = False, path: str = PATH):
    return validate(parse_file(text, path), per_site=per_site)


def assert_rule(rule: str, text: str, *, per_site: bool = False) -> KbFormatError:
    with pytest.raises(KbFormatError) as info:
        check(text, per_site=per_site)
    assert info.value.rule == rule, info.value
    assert info.value.path == PATH
    return info.value


def test_base_document_is_valid():
    assert len(check(make())) == 2


# --- front matter --------------------------------------------------------


def test_unknown_key():
    error = assert_rule("unknown_key", make(extra=("colour: green",)))
    assert "colour" in error.detail


def test_duplicate_key():
    assert_rule("duplicate_key", make(extra=("language: de",)))


@pytest.mark.parametrize("key", chunk_format.REQUIRED_KEYS)
def test_missing_key(key):
    error = assert_rule("missing_key", make(drop=(key,)))
    assert key in error.detail


@pytest.mark.parametrize("value", ["", "   "])
def test_empty_source(value):
    assert_rule("empty_source", make({"source": value}))


@pytest.mark.parametrize("value", ["operator_verdicts", "handbook", ""])
def test_bad_collection(value):
    assert_rule("bad_collection", make({"collection": value}))
    assert_rule("bad_collection", make({"collection": value}), per_site=True)


def test_scope_mismatch():
    assert_rule("scope_mismatch", make({"collection": "fault_patterns"}), per_site=True)
    assert_rule("scope_mismatch", make({"collection": "greenhouse_profile"}), per_site=False)
    assert check(make({"collection": "greenhouse_profile"}), per_site=True)


@pytest.mark.parametrize("key", ["tenant_id", "greenhouse_id", "site_id"])
def test_forbidden_key(key):
    assert_rule("forbidden_key", make(extra=(f"{key}: t1",)))
    assert_rule("forbidden_key", make({"collection": "greenhouse_profile"}, extra=(f"{key}: t1",)),
                per_site=True)


def test_bad_text_origin():
    assert_rule("bad_text_origin", make({"text_origin": "copied"}))


def test_verbatim_needs_licence():
    assert_rule("verbatim_needs_licence", make({"text_origin": "verbatim", "licence": "cited-only"}))
    assert check(make({"text_origin": "paraphrase", "licence": "cited-only"}))


@pytest.mark.parametrize("value", ["", "done", "Checked"])
def test_bad_licence_status(value):
    assert_rule("bad_licence_status", make({"licence_status": value}))


def test_checked_needs_known_licence():
    assert_rule("checked_needs_known_licence",
                make({"licence": "unknown", "licence_status": "checked"}))


def test_verbatim_with_unknown_licence_and_unchecked_status_is_valid():
    chunks = check(make({"text_origin": "verbatim", "licence": "unknown",
                         "licence_status": "unchecked"}))
    assert [c.licence for c in chunks] == ["unknown", "unknown"]
    assert {c.licence_status for c in chunks} == {"unchecked"}
    assert {c.text_origin for c in chunks} == {"verbatim"}


@pytest.mark.parametrize("value", ["", "EN", "eng", "e"])
def test_bad_language(value):
    assert_rule("bad_language", make({"language": value}))


@pytest.mark.parametrize("value", ["", "0", "-1", "1.5", "one"])
def test_bad_version(value):
    assert_rule("bad_version", make({"version": value}))


@pytest.mark.parametrize("key", ["crop", "stage", "detector"])
@pytest.mark.parametrize("value", ["Tomato", "1tomato", "to-mato"])
def test_bad_identifier(key, value):
    error = assert_rule("bad_identifier", make({key: value}))
    assert key in error.detail


def test_bad_sensor_type():
    assert_rule("bad_sensor_type", make({"sensor_type": "humidity"}))
    # Every quantity of the vocabulary passes, and so does an empty value.
    for quantity in chunk_format.QUANTITIES:
        assert check(make({"sensor_type": quantity}))[0].sensor_type == quantity
    assert check(make({"sensor_type": ""}))[0].sensor_type is None


def test_bad_review_status():
    assert_rule("bad_review_status", make({"review_status": "approved"}))


def _reviewed_meta(**overrides: str) -> dict[str, str]:
    good_hash = review_hash(parse_file(make(), PATH).chunks)
    meta = {"review_status": "reviewed", "reviewed_by": "agronomist",
            "review_date": "2026-12-01", "reviewed_sha256": good_hash}
    meta.update(overrides)
    return meta


@pytest.mark.parametrize("overrides", [
    {"reviewed_by": ""},
    {"review_date": ""},
    {"review_date": "01-12-2026"},
    {"review_date": "2026-13-01"},
    {"reviewed_sha256": ""},
    {"reviewed_sha256": "abc"},
    {"reviewed_sha256": "Z" * 64},
])
def test_reviewed_needs_reviewer(overrides):
    assert check(make(_reviewed_meta()))[0].review_status == "reviewed"
    assert_rule("reviewed_needs_reviewer", make(_reviewed_meta(**overrides)))


# --- body ----------------------------------------------------------------


def test_text_before_first_chunk():
    assert_rule("text_before_first_chunk", make(body="Stray line.\n" + BODY))
    # Blank lines before the first heading are fine.
    assert check(make(body="\n\n  \n" + BODY))


def test_no_chunk():
    assert_rule("no_chunk", make(body="\n\n"))
    assert_rule("no_chunk", make(body=""))


def test_duplicate_slug():
    body = "## One {#same}\n\nText.\n\n## Two {#same}\n\nText.\n"
    assert_rule("duplicate_slug", make(body=body))


def test_empty_chunk():
    body = "## One {#one}\n\nText.\n\n## Two {#two}\n\n   \n\n"
    error = assert_rule("empty_chunk", make(body=body))
    assert "two" in error.detail


def test_chunk_too_long():
    at_limit = "x" * chunk_format.MAX_CHUNK_CHARS
    # Trailing whitespace and outer blank lines do not count toward the limit.
    assert check(make(body=f"## One {{#one}}\n\n\n{at_limit}   \n\n\n"))[0].body == at_limit
    assert_rule("chunk_too_long", make(body=f"## One {{#one}}\n\n{at_limit}x\n"))


# --- results -------------------------------------------------------------


def test_valid_file_gives_chunk_ids():
    chunks = check(make(), path="kb/alert_playbooks/humidity_flat.md")
    assert [c.chunk_id for c in chunks] == [
        "alert_playbooks/humidity_flat#first",
        "alert_playbooks/humidity_flat#second",
    ]
    assert [c.title for c in chunks] == ["First fixture title", "Second fixture title"]
    assert [c.body for c in chunks] == ["Fixture body one.", "Fixture body two."]
    first = chunks[0]
    assert first.source == "test fixture"
    assert first.version == 1
    assert first.crop is None and first.stage is None
    assert first.detector == "stuck_tolerant"
    assert first.stale_review is False


def test_review_hash_is_stable_under_trailing_whitespace():
    clean = parse_file(make(), PATH).chunks
    noisy_body = (
        "\r\n## First fixture title {#first}  \r\n\r\n\r\nFixture body one.\t \r\n\r\n\r\n"
        "## Second fixture title {#second}\r\n\r\nFixture body two.   \r\n\r\n"
    )
    noisy = parse_file(make(body=noisy_body), PATH).chunks
    assert review_hash(noisy) == review_hash(clean)
    edited = parse_file(make(body=BODY.replace("body two", "body 2")), PATH).chunks
    assert review_hash(edited) != review_hash(clean)


def test_edit_after_review_marks_chunks_unreviewed_and_stale():
    reviewed = check(make(_reviewed_meta()))
    assert {c.review_status for c in reviewed} == {"reviewed"}
    assert {c.stale_review for c in reviewed} == {False}
    assert reviewed[0].reviewed_by == "agronomist"
    assert reviewed[0].review_date == datetime.date(2026, 12, 1)

    edited = check(make(_reviewed_meta(), body=BODY.replace("body two", "body 2")))
    assert {c.review_status for c in edited} == {"unreviewed"}
    assert {c.stale_review for c in edited} == {True}
    assert {c.reviewed_by for c in edited} == {None}
    assert {c.review_date for c in edited} == {None}


def test_text_hash_ignores_licence_and_review_fields():
    first = check(make())[0]
    other = dataclasses.replace(
        first, licence="CC-BY-4.0", licence_status="unchecked", text_origin="paraphrase",
        review_status="reviewed", reviewed_by="someone else",
    )
    assert text_hash(first) == text_hash(other)
    assert content_hash(first) != content_hash(other)


def test_text_hash_changes_with_body_source_and_sensor_type():
    first = check(make())[0]
    assert text_hash(dataclasses.replace(first, body="Another body.")) != text_hash(first)
    assert text_hash(dataclasses.replace(first, source="another fixture")) != text_hash(first)
    assert text_hash(dataclasses.replace(first, sensor_type="co2")) != text_hash(first)


def test_no_yaml_import():
    source = inspect.getsource(chunk_format)
    assert "import yaml" not in source
    assert "from yaml" not in source


def test_bom_at_file_start_is_ignored():
    # ADR-067 D6: the BOM is built here with chr(), the source file holds no literal U+FEFF.
    bom = chr(0xFEFF)
    plain = parse_file(make(), PATH)
    with_bom = parse_file(bom + make(), PATH)
    assert with_bom.meta == plain.meta
    assert with_bom.chunks == plain.chunks
    assert [chunk.slug for chunk in with_bom.chunks] == ["first", "second"]
    assert not any(bom in key or bom in value for key, value in with_bom.meta.items())
