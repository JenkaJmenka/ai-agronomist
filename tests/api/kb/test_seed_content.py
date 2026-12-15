"""The seed content of ``kb/`` keeps the rules of ADR-069 D1 to D6 (task KB-8).

Pure file checks: the directory is loaded with the ingest validator
(``load_directory``, shared scope); no database, no embedder. The ``kb``
directory is found from this file's path, not from the working directory.
What no test can check (that a chunk's words are supported by its source, and
that no sentence was copied) is read by the verifier and later the reviewer.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, NamedTuple

import pytest

from src.api.services.kb.chunk_format import Chunk, parse_file
from src.api.services.kb.ingest import LoadedFile, load_directory

REPO_ROOT = Path(__file__).resolve().parents[3]
KB_DIR = REPO_ROOT / "kb"
SOURCES_FILE = KB_DIR / "SOURCES.md"
CATALOGUE_RESULT = REPO_ROOT / "tests" / "research" / "results" / "relation_hypotheses_catalogue.json"

# Size of the deliverable in Eugene's brief of 2026-12-15 (ADR-069 D1); not a quality target.
MIN_CHUNKS = 30
MAX_CHUNKS = 60

# The 26 catalogue ids of ADR-064 §3 (version adr-064.1), in the order of the table.
CATALOGUE_IDS = (
    "radiation_heats_air",
    "radiation_heats_canopy",
    "outdoor_drives_indoor_temperature",
    "canopy_follows_air",
    "pipe_heats_air",
    "heating_setpoint_drives_pipe",
    "heating_setpoint_lifts_air",
    "air_temperature_lowers_rh",
    "air_temperature_raises_deficit",
    "rh_defines_deficit",
    "pipe_dries_air",
    "outdoor_rh_drives_indoor_rh",
    "vent_lowers_rh",
    "vent_cools_air",
    "air_temperature_opens_vent",
    "ventilation_setpoint_closes_vent",
    "rain_closes_vent",
    "wind_cools_air",
    "vent_lowers_co2",
    "screen_keeps_heat_at_night",
    "screen_shades_canopy",
    "radiation_moves_screen",
    "outdoor_light_drives_indoor_light",
    "screen_dims_indoor_light",
    "radiation_lowers_co2",
    "co2_setpoint_lifts_co2",
)

SOURCE_KINDS = frozenset({"own", "open", "cited-only"})
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]*$")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
MEASURED_PREFIX = "Grovsen measurement (one greenhouse, one season, 2026): "


class SourceRow(NamedTuple):
    code: str
    title: str
    address: str
    kind: str
    licence: str
    opened: str
    checked_by: str
    used_by: str


def _register() -> Dict[str, SourceRow]:
    """The rows of the table under ``## Register`` in kb/SOURCES.md, keyed by code."""
    lines = SOURCES_FILE.read_text(encoding="utf-8").splitlines()
    start = lines.index("## Register")
    rows: Dict[str, SourceRow] = {}
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells[0] == "Code" or set(cells[0]) <= {"-"}:
            continue
        assert len(cells) == len(SourceRow._fields), f"register row has {len(cells)} cells: {line!r}"
        row = SourceRow(*cells)
        assert row.code not in rows, f"code {row.code!r} has two rows"
        rows[row.code] = row
    return rows


def _codes(source: str) -> List[str]:
    """The source code of each `; `-separated item of a file's ``source``."""
    return [item.strip().split()[0] for item in source.split(";") if item.strip()]


def _names_code(text: str, code: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9-]){re.escape(code)}(?![A-Za-z0-9-])", text) is not None


@pytest.fixture(scope="module")
def loaded() -> List[LoadedFile]:
    return load_directory(KB_DIR, per_site=False)


@pytest.fixture(scope="module")
def chunks(loaded: List[LoadedFile]) -> List[Chunk]:
    return [chunk for f in loaded for chunk in f.chunks]


@pytest.fixture(scope="module")
def register() -> Dict[str, SourceRow]:
    return _register()


def test_kb_directory_is_valid_and_within_size(loaded: List[LoadedFile]) -> None:
    assert KB_DIR.is_dir(), f"{KB_DIR} is missing"
    count = sum(len(f.chunks) for f in loaded)
    assert MIN_CHUNKS <= count <= MAX_CHUNKS, f"{count} chunks under kb/, expected {MIN_CHUNKS} to {MAX_CHUNKS}"


def test_every_chunk_is_unreviewed(loaded: List[LoadedFile], chunks: List[Chunk]) -> None:
    for chunk in chunks:
        assert chunk.review_status == "unreviewed", chunk.chunk_id
        assert chunk.reviewed_by is None, chunk.chunk_id
        assert chunk.review_date is None, chunk.chunk_id
        assert chunk.stale_review is False, chunk.chunk_id
    for f in loaded:
        meta = parse_file((KB_DIR / f.source_path).read_text(encoding="utf-8"), f.source_path).meta
        assert meta.get("review_status") == "unreviewed", f.source_path
        for key in ("reviewed_by", "review_date", "reviewed_sha256"):
            assert meta.get(key, "") == "", f"{f.source_path}: {key} is set"


def test_no_verbatim_text(chunks: List[Chunk]) -> None:
    for chunk in chunks:
        assert chunk.text_origin in {"own", "paraphrase"}, f"{chunk.chunk_id}: text_origin {chunk.text_origin}"
    for path in KB_DIR.rglob("*.md"):
        assert "text_origin: verbatim" not in path.read_text(encoding="utf-8"), path


def test_checked_licence_only_for_own_sources(chunks: List[Chunk], register: Dict[str, SourceRow]) -> None:
    for chunk in chunks:
        kinds = {register[code].kind for code in _codes(chunk.source) if code in register}
        external = bool(kinds - {"own"})
        assert (chunk.licence_status == "checked") == (chunk.licence == "own"), (
            f"{chunk.chunk_id}: licence {chunk.licence} with licence_status {chunk.licence_status}"
        )
        if external:
            assert chunk.licence_status == "unchecked", f"{chunk.chunk_id}: external source but checked"
            assert chunk.licence != "own", f"{chunk.chunk_id}: external source but licence own"
            assert chunk.text_origin == "paraphrase", f"{chunk.chunk_id}: external source but {chunk.text_origin}"
        else:
            assert chunk.licence == "own", f"{chunk.chunk_id}: only own sources but licence {chunk.licence}"
            assert chunk.text_origin == "own", f"{chunk.chunk_id}: only own sources but {chunk.text_origin}"


def test_cited_only_sources_are_paraphrase(chunks: List[Chunk], register: Dict[str, SourceRow]) -> None:
    # ADR-069 D3: the Wageningen book is registered and is cited only.
    assert "WUR-GH" in register, "the Wageningen book has no row in kb/SOURCES.md"
    assert register["WUR-GH"].kind == "cited-only"
    cited_only = {code for code, row in register.items() if row.kind == "cited-only"}
    for chunk in chunks:
        if chunk.licence == "cited-only":
            assert chunk.text_origin == "paraphrase", f"{chunk.chunk_id}: cited-only but {chunk.text_origin}"
        if cited_only & set(_codes(chunk.source)):
            assert chunk.licence == "cited-only", f"{chunk.chunk_id}: names a cited-only source"
            assert chunk.licence_status == "unchecked", chunk.chunk_id
            assert chunk.text_origin == "paraphrase", chunk.chunk_id


def test_crop_and_stage_are_empty(chunks: List[Chunk]) -> None:
    for chunk in chunks:
        assert chunk.crop is None, f"{chunk.chunk_id}: crop {chunk.crop}"
        assert chunk.stage is None, f"{chunk.chunk_id}: stage {chunk.stage}"


def test_every_source_code_is_registered(loaded: List[LoadedFile], register: Dict[str, SourceRow]) -> None:
    assert register, "kb/SOURCES.md has no register rows"
    for row in register.values():
        assert CODE_RE.match(row.code), f"bad source code {row.code!r}"
        assert row.kind in SOURCE_KINDS, f"{row.code}: kind {row.kind!r}"
        assert row.checked_by == "", f"{row.code}: 'licence checked by' is filled ({row.checked_by!r})"
        if row.kind == "own":
            path = REPO_ROOT / row.address.strip("`")
            assert path.is_file(), f"{row.code}: {row.address} does not exist"
    for f in loaded:
        source = f.chunks[0].source
        for code in _codes(source):
            assert code in register, f"{f.source_path}: source code {code!r} has no row in kb/SOURCES.md"
            row = register[code]
            if row.kind != "own":
                assert row.opened.startswith("yes"), f"{f.source_path}: names {code}, which was not opened"


def test_every_chunk_ends_with_a_basis_line(chunks: List[Chunk]) -> None:
    for chunk in chunks:
        last = chunk.body.splitlines()[-1]
        assert last.startswith("Basis: "), f"{chunk.chunk_id}: last line is {last!r}"
        codes = _codes(chunk.source)
        assert any(_names_code(last, code) for code in codes), (
            f"{chunk.chunk_id}: the Basis line names none of {codes}"
        )


def test_playbooks_exist_for_both_detectors(chunks: List[Chunk]) -> None:
    detectors = {chunk.detector for chunk in chunks if chunk.collection == "alert_playbooks"}
    assert "stuck_tolerant" in detectors
    assert "pair_air_canopy" in detectors


def test_detector_values_are_detector_ids_in_code(chunks: List[Chunk]) -> None:
    from src.models.site_detection.registry import registered_detectors

    known = {detector.detector_id for detector in registered_detectors()}
    assert {"stuck_tolerant", "pair_air_canopy"} <= known
    for chunk in chunks:
        if chunk.detector is not None:
            assert chunk.detector in known, f"{chunk.chunk_id}: detector {chunk.detector!r} is not a detector_id"


def test_relation_slugs_are_catalogue_ids(chunks: List[Chunk]) -> None:
    assert len(CATALOGUE_IDS) == 26 and len(set(CATALOGUE_IDS)) == 26
    allowed = {cid.replace("_", "-") for cid in CATALOGUE_IDS}
    seen: Dict[str, str] = {}
    relations = [chunk for chunk in chunks if chunk.collection == "sensor_relations"]
    assert relations, "no sensor_relations chunk"
    for chunk in relations:
        assert chunk.slug in allowed, f"{chunk.chunk_id}: slug is not a catalogue id"
        assert chunk.slug not in seen, f"{chunk.slug} appears in {seen.get(chunk.slug)} and {chunk.chunk_id}"
        seen[chunk.slug] = chunk.chunk_id


def test_measured_lines_cite_rg8_and_hold_no_site_identifier(chunks: List[Chunk]) -> None:
    forbidden = ["tenant_"]
    if CATALOGUE_RESULT.is_file():
        result = json.loads(CATALOGUE_RESULT.read_text(encoding="utf-8"))
        forbidden.append(result["meta"]["csv_sha256"])
        forbidden.extend(
            node["channel_key"] for node in result.get("nodes", []) if "_" in node.get("channel_key", "")
        )
    for chunk in chunks:
        text = f"{chunk.title}\n{chunk.body}"
        for needle in forbidden:
            assert needle not in text, f"{chunk.chunk_id} holds {needle!r}"
        assert EMAIL_RE.search(text) is None, f"{chunk.chunk_id} holds an email-shaped string"
        if "Grovsen measurement" in chunk.body:
            assert "RG-8" in _codes(chunk.source), f"{chunk.chunk_id}: measured line in a file without RG-8"
            lines = [line for line in chunk.body.splitlines() if "Grovsen measurement" in line]
            assert len(lines) == 1, f"{chunk.chunk_id}: {len(lines)} measured lines"
            assert lines[0].startswith(MEASURED_PREFIX), f"{chunk.chunk_id}: {lines[0]!r}"
            for word in ("wrong", "false", "disproved"):
                assert word not in lines[0].lower(), f"{chunk.chunk_id}: measured line says {word!r}"
