"""Tests of the KB keep-gate retrieval tool (ADR-072 sections 4.1 and 4.5, task KB-9).

Every test uses the hash-test embedder or no embedder; none opens a socket. The real-kb tests run
the tool once (module fixture) on the repository's kb/ and the episode file built from the committed
recheck file; their expectations are computed from kb/ and the episode file, never typed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, NoReturn

import pytest

from src.api.services.kb.egress import check_query_text
from src.api.services.kb.embedder import Embedder
from src.api.services.kb.ingest import load_directory
from src.api.services.kb.retrieve import (
    PLAYBOOK_COLLECTION,
    VECTOR_COLLECTIONS,
    RetrievalResult,
    render_query_text,
)
from tests.research.kb_eval import retrieval
from tests.research.kb_eval.episodes import DEFAULT_RECHECK, DEFAULT_SEED, build_episode_file, load_recheck

DOCUMENT = {
    "day_window": {"start_hour": 6, "end_hour": 22},
    "season_map": {str(m): ("summer" if 5 <= m <= 9 else "winter") for m in range(1, 13)},
}
# One onset per (period, season) combination under DOCUMENT; the UTC hour and month decide.
ONSETS = {
    ("day", "winter"): "2026-01-15T10:00:00+00:00",
    ("night", "winter"): "2026-01-15T23:00:00+00:00",
    ("day", "summer"): "2026-07-15T06:00:00+00:00",
    ("night", "summer"): "2026-07-15T05:59:00+00:00",
}


def _ep(onset: str) -> dict[str, str]:
    return {"episode_id": f"humidity|{onset}", "onset": onset}


def _expected_playbook_chunks() -> tuple[set[str], dict[str, str | None]]:
    """From kb/ itself: the stuck_tolerant playbooks for relative humidity, and every chunk's detector."""
    chunks = [c for f in load_directory(retrieval.DEFAULT_KB_DIR, per_site=False) for c in f.chunks]
    expected = {
        c.chunk_id
        for c in chunks
        if c.collection == PLAYBOOK_COLLECTION
        and c.detector == retrieval.DETECTOR
        and c.sensor_type in (None, "", retrieval.SENSOR_TYPE)
    }
    return expected, {c.chunk_id: c.detector for c in chunks}


@pytest.fixture(scope="module")
def episode_file(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Any]]:
    doc = build_episode_file(DEFAULT_RECHECK, seed=DEFAULT_SEED)
    path = tmp_path_factory.mktemp("kb9") / "episodes.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path, doc


@pytest.fixture(scope="module")
def real_run(episode_file: tuple[Path, dict[str, Any]], tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """The tool run once on the real kb/ with the hash-test embedder."""
    path, _ = episode_file
    out = tmp_path_factory.mktemp("kb9_out") / "retrieval.json"
    rc = retrieval.main(["--episodes", str(path), "--out", str(out), "--embedder", "hash-test"])
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["queries"], "the run produced no query"
    return data


def test_query_for_uses_codes_day_window_and_season_map():
    inside = retrieval.query_for(_ep("2026-01-15T10:00:00+00:00"), DOCUMENT)
    assert (inside.period, inside.season) == ("day", "winter")
    assert (inside.detector, inside.sensor_type, inside.fault_label) == (
        "stuck_tolerant",
        "relative_humidity",
        "stuck_fault",
    )
    assert inside.crop is None and inside.stage is None

    outside = retrieval.query_for(_ep("2026-07-15T23:00:00+00:00"), DOCUMENT)
    assert (outside.period, outside.season) == ("night", "summer")

    # Boundaries: start_hour is day, end_hour is night.
    assert retrieval.query_for(_ep("2026-07-15T06:00:00+00:00"), DOCUMENT).period == "day"
    assert retrieval.query_for(_ep("2026-07-15T05:59:00+00:00"), DOCUMENT).period == "night"
    assert retrieval.query_for(_ep("2026-07-15T22:00:00+00:00"), DOCUMENT).period == "night"

    # The UTC hour and month count, not the local ones: 01:00+03:00 on 1 May is 22:00 UTC on 30 April.
    shifted = retrieval.query_for(_ep("2026-05-01T01:00:00+03:00"), DOCUMENT)
    assert (shifted.period, shifted.season) == ("night", "winter")

    no_window = retrieval.query_for(_ep("2026-07-15T10:00:00+00:00"), {"season_map": DOCUMENT["season_map"]})
    assert no_window.period is None
    assert no_window.season == "summer"

    no_month = retrieval.query_for(
        _ep("2026-07-15T10:00:00+00:00"), {"day_window": DOCUMENT["day_window"], "season_map": {"1": "winter"}}
    )
    assert (no_month.period, no_month.season) == ("day", None)


def test_query_text_passes_the_voyage_egress_rule():
    seen = set()
    for (period, season), onset in ONSETS.items():
        query = retrieval.query_for(_ep(onset), DOCUMENT)
        assert (query.period, query.season) == (period, season)
        text = render_query_text(query)
        assert f"period {period}; season {season}" in text
        check_query_text(text)
        seen.add(text)
    assert len(seen) == 4

    unknown = retrieval.query_for(_ep("2026-07-15T10:00:00+00:00"), {})
    assert (unknown.period, unknown.season) == (None, None)
    text = render_query_text(unknown)
    assert text.endswith("period unknown; season unknown")
    check_query_text(text)


def test_every_episode_maps_to_one_of_at_most_four_queries(episode_file, real_run):
    _, doc = episode_file
    ids = {e["episode_id"] for e in doc["episodes"]}
    assert ids, "the committed recheck file gave no episode"
    assert set(real_run["episodes"]) == ids
    assert 1 <= len(real_run["queries"]) <= 4

    texts = [q["query_text"] for q in real_run["queries"]]
    assert texts == sorted(texts) and len(set(texts)) == len(texts)
    document = load_recheck(DEFAULT_RECHECK)["meta"]["document"]
    for entry in doc["episodes"]:
        index = real_run["episodes"][entry["episode_id"]]
        assert real_run["queries"][index]["query_text"] == render_query_text(retrieval.query_for(entry, document))
    # Both development and test episodes get a query.
    assert {e["split"] for e in doc["episodes"]} == {"dev", "test"}


def test_retrieval_on_the_real_kb_holds_every_stuck_tolerant_playbook_chunk(real_run):
    expected, detector_of = _expected_playbook_chunks()
    assert expected, "kb/ holds no stuck_tolerant playbook chunk"
    for q in real_run["queries"]:
        items = q["result"]["items"]
        got = {i["chunk_id"] for i in items if i["collection"] == PLAYBOOK_COLLECTION}
        assert got == expected, q["query_text"]
        others = {i["chunk_id"]: detector_of[i["chunk_id"]] for i in items}
        assert all(d in (None, retrieval.DETECTOR) for d in others.values()), others


def test_vector_part_has_at_most_k_items_of_the_three_vector_collections(real_run):
    for q in real_run["queries"]:
        vector = [i for i in q["result"]["items"] if i["distance"] is not None]
        assert 1 <= len(vector) <= retrieval.K, q["query_text"]
        assert {i["collection"] for i in vector} <= set(VECTOR_COLLECTIONS)
        distances = [i["distance"] for i in vector]
        assert distances == sorted(distances)


def test_blocked_when_the_playbook_limit_is_reached(episode_file, tmp_path, monkeypatch, capsys):
    expected, _ = _expected_playbook_chunks()
    assert expected
    monkeypatch.setattr(retrieval, "MAX_PLAYBOOK", len(expected))
    path, _ = episode_file
    out = tmp_path / "retrieval.json"
    capsys.readouterr()

    rc = retrieval.main(["--episodes", str(path), "--out", str(out)])

    err = capsys.readouterr().err
    assert rc == 3
    assert err.startswith("blocked:"), err
    assert not out.exists()


def test_voyage_needs_kb_eval_live(episode_file, tmp_path, monkeypatch, capsys):
    def _no_embedder(name: str) -> NoReturn:
        pytest.fail(f"get_embedder({name!r}) was called without {retrieval.LIVE_ENV}=1")

    monkeypatch.setattr(retrieval, "get_embedder", _no_embedder)
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)
    path, _ = episode_file
    for value in (None, "0"):
        if value is None:
            monkeypatch.delenv(retrieval.LIVE_ENV, raising=False)
        else:
            monkeypatch.setenv(retrieval.LIVE_ENV, value)
        out = tmp_path / f"live_{value}.json"

        rc = retrieval.main(["--episodes", str(path), "--out", str(out), "--embedder", "voyage"])

        assert rc == 2
        assert "KB_EVAL_LIVE" in capsys.readouterr().err
        assert not out.exists()


def test_output_round_trips_as_retrieval_result(real_run):
    citation = re.compile(r"^(?P<chunk_id>[^@]+)@(?P<version>[1-9][0-9]*)$")
    for q in real_run["queries"]:
        result = RetrievalResult.model_validate(q["result"])
        assert result.items
        assert result.model_dump(mode="json") == q["result"]
        for item in result.items:
            match = citation.fullmatch(item.citation)
            assert match, item.citation
            assert (match["chunk_id"], int(match["version"])) == (item.chunk_id, item.version)


def test_output_says_what_was_switched_on(real_run):
    meta = real_run["meta"]
    assert meta["include_unreviewed"] is True
    assert meta["include_unchecked_licence"] is True
    assert meta["live"] is False
    assert meta["embedder_model_id"] == "hash-test"
    assert meta["limits"] == {"max_playbook": retrieval.MAX_PLAYBOOK, "k": retrieval.K}
    chunks = sum(len(f.chunks) for f in load_directory(retrieval.DEFAULT_KB_DIR, per_site=False))
    assert meta["kb"]["chunks"] == chunks == meta["ingest_report"]["chunks"]
    statuses = [i["review_status"] for q in real_run["queries"] for i in q["result"]["items"]]
    assert "unreviewed" in statuses


def test_episode_file_without_source_path_needs_recheck(
    episode_file: tuple[Path, dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, doc = episode_file
    assert doc["source"]["path"]
    no_source = {k: v for k, v in doc.items() if k != "source"}
    assert no_source["episodes"]
    path = tmp_path / "episodes_without_source.json"
    path.write_text(json.dumps(no_source), encoding="utf-8")
    built: list[str] = []
    real_get = retrieval.get_embedder

    def spy(name: str) -> Embedder:
        built.append(name)
        return real_get(name)

    monkeypatch.setattr(retrieval, "get_embedder", spy)
    out = tmp_path / "retrieval.json"
    capsys.readouterr()

    assert retrieval.main(["--episodes", str(path), "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error:") and "--recheck" in err
    assert len(err.strip().splitlines()) == 1 and "Traceback" not in err
    assert not out.exists()
    assert built == []

    # The same file with --recheck naming the committed recheck file runs.
    assert retrieval.main(["--episodes", str(path), "--out", str(out), "--recheck", str(DEFAULT_RECHECK)]) == 0
    assert built == ["hash-test"]
    assert set(json.loads(out.read_text(encoding="utf-8"))["episodes"]) == {e["episode_id"] for e in doc["episodes"]}
