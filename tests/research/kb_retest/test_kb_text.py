"""The note text tool of the KB retest (ADR-103 sections 4.2, 7.4 and D6; task KBR-5).

Fixture knowledge-base directories are written under tmp_path in the kb/README.md format. Every run uses the
hash-test embedder and an in-memory SQLite store: no socket, no key.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from src.api.services.kb.ingest import load_directory
from src.api.services.kb.retrieve import DEFAULT_MAX_PLAYBOOK, PLAYBOOK_COLLECTION
from tests.research.kb_eval.retrieval import DEFAULT_KB_DIR
from tests.research.kb_retest import kb_text
from tests.research.kb_retest.prompts import KB2_VERSION, KB_VERSION, render_notes

GENERIC_STEM = "stuck-tolerant"
HUMIDITY_STEM = "stuck-tolerant-relative-humidity"


def _file(
    path: Path,
    slugs: list[str],
    *,
    detector: str = "stuck_tolerant",
    sensor_type: str = "",
    checked: bool = True,
) -> list[str]:
    """One kb file in the kb/README.md format; returns its chunk ids."""
    licence = "licence: own\nlicence_status: checked\ntext_origin: own" if checked else (
        "licence: unknown\nlicence_status: unchecked\ntext_origin: paraphrase"
    )
    head = (
        "---\n"
        "collection: alert_playbooks\n"
        "source: ADR-061 §3\n"
        f"{licence}\n"
        "language: en\n"
        "crop:\n"
        "stage:\n"
        f"detector: {detector}\n"
        f"sensor_type: {sensor_type}\n"
        "version: 1\n"
        "review_status: unreviewed\n"
        "reviewed_by:\n"
        "review_date:\n"
        "reviewed_sha256:\n"
        "---\n"
    )
    body = "".join(
        f"\n## Title of {slug} {{#{slug}}}\n\nBody of {slug} in {path.stem}.\n\nBasis: ADR-061 §3.\n" for slug in slugs
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(head + body, encoding="utf-8")
    return [f"alert_playbooks/{path.stem}#{slug}" for slug in slugs]


def _kb(tmp_path: Path) -> Path:
    return tmp_path / "kb"


def _run(kb_dir: Path, out: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = kb_text.main(["--kb-dir", str(kb_dir), "--out", str(out)])
    return code, capsys.readouterr().err


def _assert_blocked(code: int, err: str, out: Path) -> str:
    assert code == 3, err
    lines = [line for line in err.splitlines() if line.strip()]
    assert len(lines) == 1 and lines[0].startswith("blocked:"), err
    assert not out.exists()
    return lines[0]


def test_only_humidity_chunks_are_fetched_before_generic_ones(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    kb = _kb(tmp_path)
    generic = _file(kb / "alert_playbooks" / f"{GENERIC_STEM}.md", ["aa-first", "bb-second", "cc-third", "dd-fourth", "ee-fifth"])
    humidity = _file(
        kb / "alert_playbooks" / f"{HUMIDITY_STEM}.md", ["zz-four", "mm-two", "aa-one", "pp-three"],
        sensor_type="relative_humidity",
    )
    # Another detector and another quantity never come in.
    _file(kb / "alert_playbooks" / "pair-air-canopy.md", ["aa-pair"], detector="pair_air_canopy")
    _file(kb / "alert_playbooks" / "stuck-tolerant-air-temperature.md", ["aa-air"], sensor_type="air_temperature")
    assert len(humidity) == DEFAULT_MAX_PLAYBOOK
    # The precondition that makes this test able to fail: every generic id sorts before every humidity id, so a
    # chunk_id-first order would return generic chunks only (ADR-103 section 2 fact 3).
    assert max(generic) < min(humidity)

    out = tmp_path / "out" / "kb_text.json"
    code, err = _run(kb, out, capsys)
    assert code == 0, err
    doc = json.loads(out.read_text(encoding="utf-8"))
    ids = [n["chunk_id"] for n in doc["notes"]]
    assert ids == sorted(humidity)
    assert [n["note_id"] for n in doc["notes"]] == ["N1", "N2", "N3", "N4"]
    assert not set(ids) & set(generic)
    assert doc["meta"]["limit"] == DEFAULT_MAX_PLAYBOOK == 4
    assert doc["meta"]["include_unreviewed"] is True and doc["meta"]["include_unchecked_licence"] is False
    assert doc["meta"]["kb_version"] == KB_VERSION
    assert set(doc["meta"]) == {"commit", "tracked_changes_at_run", "limit", "include_unreviewed", "include_unchecked_licence", "kb_version"}
    assert all(n["review_status"] == "unreviewed" and n["version"] == 1 and len(n["content_hash"]) == 64 for n in doc["notes"])
    # The text is the notes block of the fetched chunks, in fetch order, bodies as stored (Basis line kept).
    by_id = {c.chunk_id: c for f in load_directory(kb, per_site=False) for c in f.chunks}
    assert doc["text"] == render_notes([by_id[i] for i in ids])
    assert doc["text"].startswith("[N1] Title of aa-one\nBody of aa-one in stuck-tolerant-relative-humidity.\n\nBasis: ADR-061 §3.")
    assert [n["title"] for n in doc["notes"]] == [by_id[i].title for i in ids]


def test_cut_is_blocked(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    kb = _kb(tmp_path)
    _file(kb / "alert_playbooks" / f"{GENERIC_STEM}.md", ["aa-generic"])
    humidity = _file(
        kb / "alert_playbooks" / f"{HUMIDITY_STEM}.md", ["a1", "a2", "a3", "a4", "a5"], sensor_type="relative_humidity"
    )
    assert len(humidity) == DEFAULT_MAX_PLAYBOOK + 1
    out = tmp_path / "kb_text.json"
    line = _assert_blocked(*_run(kb, out, capsys), out)
    # The line names the cut and the chunk the limit left out (the last by chunk_id).
    assert "cut" in line and f"limit {DEFAULT_MAX_PLAYBOOK}" in line
    assert sorted(humidity)[-1] in line


def test_unchecked_licence_is_blocked(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    kb = _kb(tmp_path)
    checked = _file(kb / "alert_playbooks" / f"{HUMIDITY_STEM}.md", ["c1", "c2", "c3"], sensor_type="relative_humidity")
    unchecked = _file(
        kb / "alert_playbooks" / f"{HUMIDITY_STEM}-extra.md", ["u1"], sensor_type="relative_humidity", checked=False
    )
    out = tmp_path / "kb_text.json"
    line = _assert_blocked(*_run(kb, out, capsys), out)
    # The product's licence gate (include_unchecked_licence=False) holds the unchecked chunk back in the fetch, so
    # the fetched set lacks it: the line names it as not returned. Were the gate open, the fetch would return all
    # four chunks and the tool would block on the licence status instead.
    assert "cut" in line and f"not returned: {unchecked}" in line, line
    assert not any(c in line.split("not returned:")[1] for c in checked)
    assert "licence_status" not in line

    # The second guard: a returned chunk whose licence is not checked is blocked even when the set matches.
    class Row:
        def __init__(self, chunk_id: str, licence_status: str) -> None:
            self.chunk_id, self.licence_status = chunk_id, licence_status
            self.detector, self.sensor_type = "stuck_tolerant", "relative_humidity"

    rows = [Row(c, "checked") for c in checked] + [Row(unchecked[0], "unchecked")]
    with pytest.raises(kb_text.Blocked, match="licence_status 'unchecked'"):
        kb_text.check_fetched(rows, set(checked + unchecked))
    kb_text.check_fetched([Row(c, "checked") for c in checked], set(checked))


def test_no_chunk_is_blocked(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    kb = _kb(tmp_path)
    # Only another detector's playbook: nothing of stuck_tolerant at all.
    _file(kb / "alert_playbooks" / "pair-air-canopy.md", ["aa-pair"], detector="pair_air_canopy")
    out = tmp_path / "kb_text.json"
    line = _assert_blocked(*_run(kb, out, capsys), out)
    assert "no chunk" in line

    # Generic chunks only (no humidity chunk): the fetch returns them, and the tool refuses a generic note.
    _file(kb / "alert_playbooks" / f"{GENERIC_STEM}.md", ["aa-generic"])
    line = _assert_blocked(*_run(kb, out, capsys), out)
    assert "sensor_type None" in line and f"alert_playbooks/{GENERIC_STEM}#aa-generic" in line


def test_text_sha256_matches_text(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    kb = _kb(tmp_path)
    _file(kb / "alert_playbooks" / f"{HUMIDITY_STEM}.md", ["h1", "h2", "h3", "h4"], sensor_type="relative_humidity")
    out = tmp_path / "kb_text.json"
    code, err = _run(kb, out, capsys)
    assert code == 0, err
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["text"].strip()
    assert doc["text_sha256"] == hashlib.sha256(doc["text"].encode("utf-8")).hexdigest()
    # A changed chunk body changes the text and its hash.
    first = doc["text_sha256"]
    path = kb / "alert_playbooks" / f"{HUMIDITY_STEM}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Body of h2", "Changed body of h2"), encoding="utf-8")
    out2 = tmp_path / "kb_text2.json"
    assert _run(kb, out2, capsys)[0] == 0
    doc2 = json.loads(out2.read_text(encoding="utf-8"))
    assert doc2["text_sha256"] != first
    assert doc2["text_sha256"] == hashlib.sha256(doc2["text"].encode("utf-8")).hexdigest()


def _real_humidity_chunks() -> list[Any]:
    return [
        c for f in load_directory(DEFAULT_KB_DIR, per_site=False) for c in f.chunks
        if c.collection == PLAYBOOK_COLLECTION and c.detector == "stuck_tolerant" and c.sensor_type == "relative_humidity"
    ]


def test_real_kb_builds(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    chunks = _real_humidity_chunks()
    n = len(chunks)
    out = tmp_path / "kb_text.json"
    code, err = _run(DEFAULT_KB_DIR, out, capsys)
    if n > DEFAULT_MAX_PLAYBOOK:
        # More humidity chunks than the product limit: the tool names the cut.
        line = _assert_blocked(code, err, out)
        assert "cut" in line
        return
    if n == 0:
        line = _assert_blocked(code, err, out)
        assert "no chunk" in line or "sensor_type None" in line
        return
    if n < DEFAULT_MAX_PLAYBOOK:
        # Fewer humidity chunks than the limit: the product fetch fills up with a generic stuck_tolerant chunk,
        # which ADR-103 section 7.4 blocks (another or a null sensor_type).
        line = _assert_blocked(code, err, out)
        assert "sensor_type None" in line
        return
    assert code == 0, err
    doc = json.loads(out.read_text(encoding="utf-8"))
    expected = {c.chunk_id for c in chunks}
    assert [n["chunk_id"] for n in doc["notes"]] == sorted(expected)
    assert all(c.licence_status == "checked" for c in chunks)
    assert doc["text_sha256"] == hashlib.sha256(doc["text"].encode("utf-8")).hexdigest()
    assert doc["text"].count("\n[N") == n - 1 and doc["text"].startswith("[N1] ")


def test_round2_writes_kb2_version(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    kb = _kb(tmp_path)
    _file(kb / "alert_playbooks" / f"{HUMIDITY_STEM}.md", ["aa-one", "bb-two"], sensor_type="relative_humidity")
    docs = {}
    for argv, name in (([], "default"), (["--round", "1"], "round1"), (["--round", "2"], "round2")):
        out = tmp_path / "out" / f"{name}.json"
        code = kb_text.main(["--kb-dir", str(kb), "--out", str(out), *argv])
        err = capsys.readouterr().err
        assert code == 0, err
        docs[name] = json.loads(out.read_text(encoding="utf-8"))
    assert KB2_VERSION == "kb-retest-2026-12-24.kb.2" != KB_VERSION
    assert docs["round2"]["meta"]["kb_version"] == KB2_VERSION
    # Round 1 is the default and writes the round-1 version.
    assert docs["default"]["meta"]["kb_version"] == docs["round1"]["meta"]["kb_version"] == KB_VERSION
    # Nothing else changes: the same notes, text, hash and other meta keys.
    assert len(docs["round2"]["notes"]) == 2 and docs["round2"]["text"].strip()
    for name in ("default", "round1"):
        a, b = docs[name], docs["round2"]
        assert {k: v for k, v in a.items() if k != "meta"} == {k: v for k, v in b.items() if k != "meta"}
        assert {k: v for k, v in a["meta"].items() if k != "kb_version"} == {
            k: v for k, v in b["meta"].items() if k != "kb_version"
        }
    # Another round is a usage error (argparse exit 2) and writes nothing.
    with pytest.raises(SystemExit) as exc:
        kb_text.main(["--kb-dir", str(kb), "--out", str(tmp_path / "out" / "three.json"), "--round", "3"])
    assert exc.value.code == 2 and not (tmp_path / "out" / "three.json").exists()
