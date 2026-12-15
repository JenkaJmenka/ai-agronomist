"""The seed content of ``kb/`` keeps the rules of ADR-069 D1 to D6 (task KB-8), as amended by ADR-071 (KB-8r).

Pure file checks: the directory is loaded with the ingest validator
(``load_directory``, shared scope); no database, no embedder. The ``kb``
directory is found from this file's path, not from the working directory.

ADR-071 adds:

- B6: the licence rule and the register rule are functions of a knowledge-base
  directory that return a list of problem texts. They run on ``kb/`` and on a
  changed copy of it under ``tmp_path``, so that the person's licence step
  (a row of kind open signed ``<name>, <YYYY-MM-DD>``, then a file set to
  ``checked``) is shown to pass and a half-done step to fail. No test writes
  under ``kb/``.
- B3: a register code that a chunk body names is a code of its file's ``source``.
- B4: the chunk references of the README section "Statements held by more than
  one chunk" exist.
- B5: the detector figures quoted in chunks are tied to ``src/config.py``
  (read only) by a typed table.
- B7: the measured-line prefix says "one year".
- B8: the committed result files must exist, and every measured line is
  compared with the table "Source catalogue" of ``relation_graph.md``.

What no test can check (that a chunk's words are supported by its source, that
no sentence was copied, and that a person, not an agent, signed the register)
is read by the verifier and later the reviewer.
"""

from __future__ import annotations

import datetime
import json
import re
import shutil
from pathlib import Path
from typing import Dict, List, Mapping, NamedTuple, Optional, Tuple

import pytest

from src.api.services.kb.chunk_format import Chunk, parse_file
from src.api.services.kb.ingest import LoadedFile, load_directory

REPO_ROOT = Path(__file__).resolve().parents[3]
KB_DIR = REPO_ROOT / "kb"
SOURCES_FILE = KB_DIR / "SOURCES.md"
README_FILE = KB_DIR / "README.md"
RESULTS_DIR = REPO_ROOT / "tests" / "research" / "results"
CATALOGUE_RESULT = RESULTS_DIR / "relation_hypotheses_catalogue.json"
RELATION_GRAPH = RESULTS_DIR / "relation_graph.md"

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
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MEASURED_PREFIX = "Grovsen measurement (one greenhouse, one year, 2026): "

# ADR-071 B8: the words a measured line uses for each reason of a rejected row of relation_graph.md.
REASON_WORDS: Dict[str, str] = {
    "weak": "weak",
    "below_null": "below the day-shift null",
    "wrong_sign": "opposite sign",
    "unstable": "unstable",
}
SOURCE_CATALOGUE_COLUMNS = ("relation id", "status", "reason", "lag* (min)", "r")

SHARED_STATEMENTS_HEADING = "## Statements held by more than one chunk"
# ADR-071 B4: the five chunk references the README section must hold.
SHARED_STATEMENT_REFERENCES = (
    "fault_patterns/sensor-faults.md#calculated-deficit-follows-its-probes",
    "sensor_relations/humidity.md#air-temperature-raises-deficit",
    "sensor_relations/humidity.md#rh-defines-deficit",
    "alert_playbooks/stuck-tolerant.md#rest-at-the-physical-limit",
    "alert_playbooks/stuck-tolerant-relative-humidity.md#normal-saturation-rest",
)
CHUNK_REFERENCE_RE = re.compile(r"`([a-z0-9_]+/[a-z0-9][a-z0-9-]*\.md#[a-z0-9][a-z0-9-]*)`")


class SourceRow(NamedTuple):
    code: str
    title: str
    address: str
    kind: str
    licence: str
    opened: str
    checked_by: str
    used_by: str


def _register(sources_file: Path) -> Dict[str, SourceRow]:
    """The rows of the table under ``## Register`` in a SOURCES.md, keyed by code."""
    lines = sources_file.read_text(encoding="utf-8").splitlines()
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


def _load(kb_dir: Path) -> List[LoadedFile]:
    return load_directory(kb_dir, per_site=False)


# --- Rules as functions of a directory (ADR-071 B6, B8): an empty list means no problem. ---


def _checked_by_problem(cell: str) -> Optional[str]:
    """None when the cell is empty or ``<name>, <YYYY-MM-DD>`` with a name and a real date."""
    if cell == "":
        return None
    name, sep, date = cell.rpartition(", ")
    if not sep or not name.strip():
        return f"{cell!r} is not '<name>, <YYYY-MM-DD>'"
    if not ISO_DATE_RE.match(date):
        return f"{cell!r} has no date of the form YYYY-MM-DD"
    try:
        datetime.date.fromisoformat(date)
    except ValueError:
        return f"{cell!r} has no real date"
    return None


def _licence_problems(kb_dir: Path) -> List[str]:
    """The licence rule of ADR-071 B6, per file.

    E = the codes of the file's ``source`` whose register kind is not own (an
    unregistered code counts as external). E empty: licence own, checked, own.
    E not empty: licence not own, text_origin paraphrase, and ``checked`` only
    when every code of E is of kind open with a filled ``Licence checked by``.
    """
    register = _register(kb_dir / "SOURCES.md")
    problems: List[str] = []
    for f in _load(kb_dir):
        meta = f.chunks[0]
        external = [code for code in _codes(meta.source) if code not in register or register[code].kind != "own"]
        if not external:
            if meta.licence != "own":
                problems.append(f"{f.source_path}: only own sources but licence {meta.licence!r}")
            if meta.licence_status != "checked":
                problems.append(f"{f.source_path}: only own sources but licence_status {meta.licence_status!r}")
            if meta.text_origin != "own":
                problems.append(f"{f.source_path}: only own sources but text_origin {meta.text_origin!r}")
            continue
        if meta.licence == "own":
            problems.append(f"{f.source_path}: names external {external} but licence own")
        if meta.text_origin != "paraphrase":
            problems.append(f"{f.source_path}: names external {external} but text_origin {meta.text_origin!r}")
        if meta.licence_status == "checked":
            unsigned = [
                code
                for code in external
                if code not in register or register[code].kind != "open" or register[code].checked_by == ""
            ]
            if unsigned:
                problems.append(
                    f"{f.source_path}: licence_status checked but {unsigned} not of kind open with a signed row"
                )
    return problems


def _register_problems(kb_dir: Path) -> List[str]:
    """The register rule of ADR-071 B6 and ADR-069 D4."""
    register = _register(kb_dir / "SOURCES.md")
    problems: List[str] = []
    if not register:
        return [f"{kb_dir / 'SOURCES.md'} has no register rows"]
    for row in register.values():
        if not CODE_RE.match(row.code):
            problems.append(f"bad source code {row.code!r}")
        if row.kind not in SOURCE_KINDS:
            problems.append(f"{row.code}: kind {row.kind!r}")
        cell_problem = _checked_by_problem(row.checked_by)
        if cell_problem is not None:
            problems.append(f"{row.code}: 'Licence checked by' {cell_problem}")
        if row.kind == "own" and not (REPO_ROOT / row.address.strip("`")).is_file():
            problems.append(f"{row.code}: {row.address} does not exist")
    for f in _load(kb_dir):
        for code in _codes(f.chunks[0].source):
            if code not in register:
                problems.append(f"{f.source_path}: source code {code!r} has no row in SOURCES.md")
            elif register[code].kind != "own" and not register[code].opened.startswith("yes"):
                problems.append(f"{f.source_path}: names {code}, which was not opened")
    return problems


def _cited_only_problems(kb_dir: Path) -> List[str]:
    """The cited-only rule of ADR-069 D3 (unchanged in meaning by ADR-071)."""
    register = _register(kb_dir / "SOURCES.md")
    problems: List[str] = []
    if "WUR-GH" not in register:
        problems.append("the Wageningen book WUR-GH has no row in SOURCES.md")
    elif register["WUR-GH"].kind != "cited-only":
        problems.append(f"WUR-GH: kind {register['WUR-GH'].kind!r}, expected cited-only")
    cited_only = {code for code, row in register.items() if row.kind == "cited-only"}
    for f in _load(kb_dir):
        for chunk in f.chunks:
            if chunk.licence == "cited-only" and chunk.text_origin != "paraphrase":
                problems.append(f"{chunk.chunk_id}: cited-only but text_origin {chunk.text_origin!r}")
            named = sorted(cited_only & set(_codes(chunk.source)))
            if named:
                if chunk.licence != "cited-only":
                    problems.append(f"{chunk.chunk_id}: names cited-only {named} but licence {chunk.licence!r}")
                if chunk.licence_status != "unchecked":
                    problems.append(f"{chunk.chunk_id}: names cited-only {named} but {chunk.licence_status!r}")
                if chunk.text_origin != "paraphrase":
                    problems.append(f"{chunk.chunk_id}: names cited-only {named} but {chunk.text_origin!r}")
    return problems


# --- A changed copy of kb/ under tmp_path (ADR-071 B6) ---


def _changed_copy(
    tmp_path: Path,
    *,
    rows: Optional[Mapping[str, Mapping[str, str]]] = None,
    meta: Optional[Mapping[str, Mapping[str, str]]] = None,
    append_source: Optional[Mapping[str, str]] = None,
) -> Path:
    """Copy kb/ to tmp_path and edit, as text, register rows and files' front matter.

    ``rows``: code -> {SourceRow field: new cell}. ``meta``: file path relative
    to kb/ -> {front-matter key: new value}. ``append_source``: file path ->
    text appended to its ``source`` value.
    """
    rows = rows or {}
    meta = meta or {}
    append_source = append_source or {}
    copy = tmp_path / "kb"
    shutil.copytree(KB_DIR, copy)
    sources = copy / "SOURCES.md"
    lines = sources.read_text(encoding="utf-8").split("\n")
    for code, changes in rows.items():
        index = next(i for i, line in enumerate(lines) if line.startswith(f"| {code} |"))
        cells = [cell.strip() for cell in lines[index].strip().strip("|").split("|")]
        row = SourceRow(*cells)._replace(**changes)
        lines[index] = "| " + " | ".join(row) + " |"
    sources.write_text("\n".join(lines), encoding="utf-8")
    for rel in set(meta) | set(append_source):
        path = copy / rel
        text = path.read_text(encoding="utf-8")
        head, sep, body = text.partition("\n---\n")
        assert sep, f"{rel}: no end of front matter"
        changes = dict(meta.get(rel, {}))
        if rel in append_source:
            current = re.search(r"^source: (.*)$", head, flags=re.MULTILINE)
            assert current is not None, f"{rel}: no source line"
            changes["source"] = current.group(1) + append_source[rel]
        for key, value in changes.items():
            head, count = re.subn(rf"^{re.escape(key)}:.*$", f"{key}: {value}", head, count=1, flags=re.MULTILINE)
            assert count == 1, f"{rel}: no front-matter key {key!r}"
        path.write_text(head + sep + body, encoding="utf-8")
    return copy


HUM_FILE = "crop_climate/humidity-deficit-and-vpd.md"
SIGNED_HUM1 = {
    "kind": "open",
    "licence": "CC-BY-4.0",
    "opened": "yes, 2027-01-10",
    "checked_by": "A. Person, 2027-01-10",
}
HUM_FILE_CHECKED = {"licence": "CC-BY-4.0", "licence_status": "checked", "text_origin": "paraphrase"}


# --- Fixtures for the real directory ---


@pytest.fixture(scope="module")
def loaded() -> List[LoadedFile]:
    return _load(KB_DIR)


@pytest.fixture(scope="module")
def chunks(loaded: List[LoadedFile]) -> List[Chunk]:
    return [chunk for f in loaded for chunk in f.chunks]


@pytest.fixture(scope="module")
def register() -> Dict[str, SourceRow]:
    return _register(SOURCES_FILE)


@pytest.fixture(scope="module")
def by_reference(loaded: List[LoadedFile]) -> Dict[str, Chunk]:
    """Every chunk of kb/ keyed by ``<directory>/<file>.md#<slug>``."""
    return {f"{f.source_path}#{chunk.slug}": chunk for f in loaded for chunk in f.chunks}


# --- Tests of KB-8 ---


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


def test_licence_status_follows_the_sources_and_the_register() -> None:
    # ADR-071 B6: own sources only -> own/checked/own; any external source -> not own, paraphrase, and
    # checked only when every external code is of kind open and signed in SOURCES.md.
    assert _licence_problems(KB_DIR) == []


def test_cited_only_sources_are_paraphrase() -> None:
    # ADR-069 D3: the Wageningen book is registered and is cited only.
    assert _cited_only_problems(KB_DIR) == []


def test_crop_and_stage_are_empty(chunks: List[Chunk]) -> None:
    for chunk in chunks:
        assert chunk.crop is None, f"{chunk.chunk_id}: crop {chunk.crop}"
        assert chunk.stage is None, f"{chunk.chunk_id}: stage {chunk.stage}"


def test_every_source_code_is_registered(register: Dict[str, SourceRow]) -> None:
    assert register, "kb/SOURCES.md has no register rows"
    assert _register_problems(KB_DIR) == []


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
    assert CATALOGUE_RESULT.is_file(), f"{CATALOGUE_RESULT} is missing: the site identifiers cannot be checked"
    result = json.loads(CATALOGUE_RESULT.read_text(encoding="utf-8"))
    forbidden = ["tenant_", result["meta"]["csv_sha256"]]
    forbidden.extend(node["channel_key"] for node in result.get("nodes", []) if "_" in node.get("channel_key", ""))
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


# --- ADR-071 B6: the person's licence step, on a changed copy of kb/ ---


def test_a_person_can_set_an_external_file_to_checked(tmp_path: Path) -> None:
    copy = _changed_copy(
        tmp_path,
        rows={"HUM1": SIGNED_HUM1},
        meta={HUM_FILE: HUM_FILE_CHECKED},
        append_source={HUM_FILE: "; HUM1 section 1"},
    )
    loaded_copy = {f.source_path: f for f in _load(copy)}
    assert "HUM1" in _codes(loaded_copy[HUM_FILE].chunks[0].source)
    assert loaded_copy[HUM_FILE].chunks[0].licence_status == "checked"
    assert _register(copy / "SOURCES.md")["HUM1"].checked_by == "A. Person, 2027-01-10"
    assert _licence_problems(copy) == []
    assert _register_problems(copy) == []


def test_checked_external_file_without_a_signed_row_is_refused(tmp_path: Path) -> None:
    cases: Dict[str, Tuple[Mapping[str, Mapping[str, str]], Mapping[str, Mapping[str, str]], Mapping[str, str], str]] = {
        "unsigned": (
            {"HUM1": {**SIGNED_HUM1, "checked_by": ""}},
            {HUM_FILE: HUM_FILE_CHECKED},
            {HUM_FILE: "; HUM1 section 1"},
            HUM_FILE,
        ),
        "signed_but_cited_only": (
            {"HUM1": {**SIGNED_HUM1, "kind": "cited-only"}},
            {HUM_FILE: HUM_FILE_CHECKED},
            {HUM_FILE: "; HUM1 section 1"},
            HUM_FILE,
        ),
        "own_sources_unchecked": (
            {},
            {"fault_patterns/sensor-faults.md": {"licence_status": "unchecked"}},
            {},
            "fault_patterns/sensor-faults.md",
        ),
        "external_but_licence_own": (
            {"HUM1": SIGNED_HUM1},
            {},
            {HUM_FILE: "; HUM1 section 1"},
            HUM_FILE,
        ),
    }
    for name, (rows, meta, append, path) in cases.items():
        copy = _changed_copy(tmp_path / name, rows=rows, meta=meta, append_source=append)
        problems = _licence_problems(copy)
        assert problems, f"{name}: no problem found"
        assert any(problem.startswith(f"{path}:") for problem in problems), f"{name}: {problems}"


@pytest.mark.parametrize(
    ("cell", "is_problem"),
    [
        ("yes", True),
        ("2027-01-10", True),
        ("A. Person", True),
        ("A. Person, 2027-13-45", True),
        (", 2027-01-10", True),
        ("A. Person, 2027-01-10", False),
    ],
)
def test_licence_checked_by_needs_a_name_and_a_date(tmp_path: Path, cell: str, is_problem: bool) -> None:
    copy = _changed_copy(tmp_path, rows={"HUM1": {"checked_by": cell}})
    assert _register(copy / "SOURCES.md")["HUM1"].checked_by == cell
    problems = _register_problems(copy)
    if is_problem:
        assert any(problem.startswith("HUM1:") for problem in problems), problems
    else:
        assert problems == []


def test_cited_only_source_stays_unchecked_on_a_copy(tmp_path: Path) -> None:
    cited = {"licence": "cited-only", "licence_status": "unchecked", "text_origin": "paraphrase"}
    append = {HUM_FILE: "; WUR-GH chapter 1"}
    ok = _changed_copy(tmp_path / "ok", meta={HUM_FILE: cited}, append_source=append)
    assert "WUR-GH" in _codes({f.source_path: f for f in _load(ok)}[HUM_FILE].chunks[0].source)
    assert _cited_only_problems(ok) == []
    checked = _changed_copy(
        tmp_path / "checked", meta={HUM_FILE: {**cited, "licence_status": "checked"}}, append_source=append
    )
    assert _cited_only_problems(checked), "a cited-only source set to checked passed"
    own = _changed_copy(
        tmp_path / "own", meta={HUM_FILE: {**cited, "licence": "own", "text_origin": "own"}}, append_source=append
    )
    assert _cited_only_problems(own), "a cited-only source with licence own passed"


# --- ADR-071 B8: measured lines against the committed result ---


def _source_catalogue_rows() -> List[Dict[str, str]]:
    """The rows of the first table under ``## Source catalogue`` of relation_graph.md, by header name."""
    lines = RELATION_GRAPH.read_text(encoding="utf-8").splitlines()
    start = lines.index("## Source catalogue")
    header: Optional[List[str]] = None
    rows: List[Dict[str, str]] = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if not line.startswith("|"):
            if header is not None:
                break
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if set("".join(cells)) <= {"-"}:
            continue
        assert len(cells) == len(header), f"row has {len(cells)} cells, header {len(header)}: {line!r}"
        rows.append(dict(zip(header, cells)))
    assert header is not None, "no table under '## Source catalogue'"
    missing = [column for column in SOURCE_CATALOGUE_COLUMNS if column not in header]
    assert not missing, f"relation_graph.md table lacks the columns {missing}"
    return rows


def test_measured_lines_match_the_committed_result(chunks: List[Chunk]) -> None:
    assert RELATION_GRAPH.is_file(), f"{RELATION_GRAPH} is missing"
    rows = _source_catalogue_rows()
    assert rows, "the table 'Source catalogue' of relation_graph.md has no rows"
    relations = [chunk for chunk in chunks if chunk.collection == "sensor_relations"]
    assert relations, "no sensor_relations chunk"
    for chunk in relations:
        relation_id = chunk.slug.replace("-", "_")
        own_rows = [row for row in rows if row["relation id"] == relation_id]
        measured = [line for line in chunk.body.splitlines() if "Grovsen measurement" in line]
        if not measured:
            assert not own_rows, f"{chunk.chunk_id}: no measured line, but relation_graph.md has {len(own_rows)} rows"
            continue
        line = measured[0]
        assert line.startswith(MEASURED_PREFIX), f"{chunk.chunk_id}: {line!r}"
        assert own_rows, f"{chunk.chunk_id}: measured line, but no row {relation_id!r} in relation_graph.md"
        for row in own_rows:
            figure = f"r {row['r']} at lag {row['lag* (min)']} min"
            assert figure in line, f"{chunk.chunk_id}: {figure!r} not in {line!r}"
            if row["status"] == "rejected":
                assert row["reason"] in REASON_WORDS, f"{relation_id}: reason {row['reason']!r} has no words"
                words = REASON_WORDS[row["reason"]]
                assert words in line, f"{chunk.chunk_id}: reason {row['reason']} ({words!r}) not in {line!r}"
        rest = line[len(MEASURED_PREFIX) :]
        if all(row["status"] == "confirmed" for row in own_rows):
            assert rest.startswith("confirmed"), f"{chunk.chunk_id}: every row is confirmed, line says {rest!r}"
        else:
            assert rest.startswith("not confirmed"), f"{chunk.chunk_id}: a row is not confirmed, line says {rest!r}"


# --- ADR-071 B3: a code named in a body is in the file's source ---


def test_codes_named_in_a_body_are_in_the_files_source(
    chunks: List[Chunk], register: Dict[str, SourceRow]
) -> None:
    assert register, "kb/SOURCES.md has no register rows"
    for chunk in chunks:
        codes = set(_codes(chunk.source))
        for code in register:
            if _names_code(chunk.body, code):
                assert code in codes, f"{chunk.chunk_id}: the body names {code}, which is not in the file's source"


# --- ADR-071 B4: the shared statements of the README name existing chunks ---


def test_readme_shared_statements_name_existing_chunks(by_reference: Dict[str, Chunk]) -> None:
    lines = README_FILE.read_text(encoding="utf-8").splitlines()
    assert SHARED_STATEMENTS_HEADING in lines, f"kb/README.md has no section {SHARED_STATEMENTS_HEADING!r}"
    start = lines.index(SHARED_STATEMENTS_HEADING)
    entries: List[List[str]] = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if line.startswith("- "):
            entries.append([])
        if entries:
            entries[-1].extend(CHUNK_REFERENCE_RE.findall(line))
    assert entries, "the section lists no statement"
    for entry in entries:
        assert len(entry) >= 2, f"a statement of the section names {len(entry)} chunk(s): {entry}"
        for reference in entry:
            assert reference in by_reference, f"kb/README.md names {reference}, which is not a chunk of kb/"
    named = {reference for entry in entries for reference in entry}
    missing = [reference for reference in SHARED_STATEMENT_REFERENCES if reference not in named]
    assert not missing, f"the section lacks {missing}"


# --- ADR-071 B5: detector figures quoted in chunks follow src/config.py ---


def _figure(value: float) -> str:
    """A constant as a chunk writes it: no trailing '.0'."""
    text = str(value)
    return text[:-2] if text.endswith(".0") else text


def _detector_figure_table() -> List[Tuple[str, str, List[str]]]:
    """(chunk reference, constant, words the chunk must hold), built from src/config.py (read only)."""
    from src.config import (
        OOB_LIMITS,
        SITE_DETECTOR_MIN_CLEAN_WEEKS,
        SITE_SATURATION_REST_LEVELS,
        SITE_STUCK_MIN_DURATION_HOURS,
    )

    assert set(SITE_STUCK_MIN_DURATION_HOURS) == {"humidity_deficit"}, SITE_STUCK_MIN_DURATION_HOURS
    assert set(SITE_SATURATION_REST_LEVELS) == {"relative_humidity", "humidity_deficit"}, SITE_SATURATION_REST_LEVELS
    rh_level, _, rh_unit = SITE_SATURATION_REST_LEVELS["relative_humidity"]
    hd_level, _, _ = SITE_SATURATION_REST_LEVELS["humidity_deficit"]
    # The chunk calls these levels the saturation state of air: relative humidity 100 in %, deficit 0.
    assert (rh_level, rh_unit, hd_level) == (100, "%", 0), SITE_SATURATION_REST_LEVELS
    oob_words: Dict[str, Tuple[str, str]] = {
        "temperature": ("temperature", "°C"),
        "humidity": ("humidity", "%"),
        "co2": ("CO2", "ppm"),
        "light": ("light", "W/m²"),
    }
    assert set(OOB_LIMITS) == set(oob_words), OOB_LIMITS
    oob = [
        f"{label} {_figure(OOB_LIMITS[key][0])} to {_figure(OOB_LIMITS[key][1])} {unit}"
        for key, (label, unit) in oob_words.items()
    ]
    return [
        (
            "alert_playbooks/stuck-tolerant.md#deficit-minimum-duration",
            "SITE_STUCK_MIN_DURATION_HOURS",
            [f"lasted {_figure(SITE_STUCK_MIN_DURATION_HOURS['humidity_deficit'])} h"],
        ),
        (
            "alert_playbooks/pair-air-canopy.md#uncalibrated-season-stays-in-shadow",
            "SITE_DETECTOR_MIN_CLEAN_WEEKS",
            [f"at least {SITE_DETECTOR_MIN_CLEAN_WEEKS} clean weeks"],
        ),
        ("fault_patterns/sensor-faults.md#out-of-bounds", "OOB_LIMITS", oob),
        (
            "alert_playbooks/stuck-tolerant.md#rest-at-the-physical-limit",
            "SITE_SATURATION_REST_LEVELS",
            [f"relative humidity at {_figure(rh_level)}", f"humidity deficit at {_figure(hd_level)}"],
        ),
    ]


def test_detector_figures_in_chunks_match_config(by_reference: Dict[str, Chunk]) -> None:
    table = _detector_figure_table()
    assert len(table) == 4
    for reference, constant, words in table:
        assert reference in by_reference, f"{reference} is not a chunk of kb/"
        body = by_reference[reference].body
        for word in words:
            assert word in body, (
                f"{reference} does not hold {word!r} from {constant}: correct the chunk, never the constant"
            )
