"""Validator of the control set's cases and type names (ADR-102 §4.1, §4.2, D2, D8, L6).

Standard library only: nothing from ``src/`` and nothing from ``tests.*`` is imported, so the
refactoring of detection cannot break the contract (ADR-102 D1). The loaders return the plain
dicts of the JSON files after validation.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES_PATH = HERE / "cases.json"
TYPES_PATH = HERE / "types.json"

TARGET_NAMES: frozenset[str] = frozenset({
    "gap", "out_of_range", "spike", "level_shift", "noise", "stuck", "pair_divergence",
    "setpoint_not_reached", "drift", "stuck_at_physical_limit",
})

TOP_KEYS = frozenset({"set_version", "timezone", "generated_seed", "sources", "cases"})
CASE_KEYS = frozenset({
    "id", "kind", "type", "title", "channels", "period", "expected", "label_status",
    "confirmed_by", "confirmed_at", "source_ref", "note", "chart_panels", "generated",
})
EXPECTED_KEYS = frozenset({
    "episodes", "channels", "silent_channels", "count_types", "period",
    "tolerance_start_hours", "tolerance_end_hours",
})
PERIOD_KEYS = frozenset({"start", "end"})
GENERATED_KEYS = frozenset({"family", "variant", "week", "day"})
TYPES_TOP_KEYS = frozenset({"types", "sources"})
TYPE_ENTRY_KEYS = frozenset({"name", "target"})

KINDS = ("real", "generated")
EPISODES = ("0", "1", "1+")
ANY_TYPE = "*"
CAUSE_OPEN = "cause open"
CONFIRMER = "eugene"
ID_RE = re.compile(r"^[RG][0-9]{2}$")


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def _read_json(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_types(path: str | Path = TYPES_PATH) -> dict:
    """Parse and validate ``types.json``; return the plain dict."""
    doc = _read_json(path)
    validate_types(doc)
    return doc


def load_cases(path: str | Path = CASES_PATH, types_path: str | Path | None = None) -> dict:
    """Parse and validate ``cases.json`` against the ``types.json`` beside it; return the plain dict."""
    types = load_types(types_path if types_path is not None else Path(path).with_name("types.json"))
    doc = _read_json(path)
    validate_cases(doc, types)
    return doc


def file_sha256(path: str | Path) -> str:
    """Hex sha256 of a file's bytes (two scores are comparable only when the hashes match, D2)."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Small checks
# ---------------------------------------------------------------------------

def _fail(where: str, field: str, problem: str) -> None:
    raise ValueError(f"{where}: {field}: {problem}")


def _exact_keys(obj, keys: frozenset[str], where: str, field: str) -> None:
    if not isinstance(obj, dict):
        _fail(where, field, f"must be an object, got {type(obj).__name__}")
    missing = sorted(keys - set(obj))
    unknown = sorted(set(obj) - keys)
    if missing:
        _fail(where, field, f"missing key(s) {missing}")
    if unknown:
        _fail(where, field, f"unknown key(s) {unknown}")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return (_is_int(value) or isinstance(value, float)) and math.isfinite(value)


def _non_empty_str(value) -> bool:
    return isinstance(value, str) and value != ""


def _has_digit(text: str) -> bool:
    return any(ch.isdigit() for ch in text)


def _utc_ts(value, where: str, field: str) -> datetime:
    if not isinstance(value, str):
        _fail(where, field, "must be an ISO timestamp string")
    try:
        ts = datetime.fromisoformat(value)
    except ValueError:
        _fail(where, field, f"not an ISO timestamp: {value!r}")
    if ts.tzinfo is None or ts.utcoffset() != timedelta(0):
        _fail(where, field, f"needs the UTC offset +00:00: {value!r}")
    return ts.astimezone(timezone.utc)


def _iso_date(value, where: str, field: str) -> None:
    if not isinstance(value, str):
        _fail(where, field, "must be an ISO date string")
    try:
        date.fromisoformat(value)
        return
    except ValueError:
        pass
    try:
        datetime.fromisoformat(value)
    except ValueError:
        _fail(where, field, f"not an ISO date: {value!r}")


def _channel_list(value, where: str, field: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list):
        _fail(where, field, "must be a list of channel keys")
    if not value and not allow_empty:
        _fail(where, field, "must not be empty")
    for ch in value:
        if not _non_empty_str(ch):
            _fail(where, field, f"not a channel key: {ch!r}")
    if len(set(value)) != len(value):
        _fail(where, field, "lists a channel twice")
    return value


def _period(value, where: str, field: str) -> tuple[datetime, datetime]:
    _exact_keys(value, PERIOD_KEYS, where, field)
    start = _utc_ts(value["start"], where, f"{field}.start")
    end = _utc_ts(value["end"], where, f"{field}.end")
    if not start < end:
        _fail(where, field, "start must lie before end")
    return start, end


def _type_map(types) -> dict:
    """The ``types`` mapping of a types document (or the mapping itself)."""
    if isinstance(types, dict) and isinstance(types.get("types"), dict):
        return types["types"]
    return types


# ---------------------------------------------------------------------------
# types.json
# ---------------------------------------------------------------------------

def validate_types(doc) -> None:
    """Raise ValueError naming the type key and field when ``types.json`` breaks §4.2 / D8."""
    _exact_keys(doc, TYPES_TOP_KEYS, "types.json", "top level")
    types = doc["types"]
    if not isinstance(types, dict) or not types:
        _fail("types.json", "types", "must be a non-empty object")
    for key, entry in types.items():
        if not _non_empty_str(key):
            _fail("types.json", "types", f"type key must be a non-empty string: {key!r}")
        _exact_keys(entry, TYPE_ENTRY_KEYS, key, "type")
        if not _non_empty_str(entry["name"]):
            _fail(key, "name", "must be a non-empty string")
        target = entry["target"]
        if target is not None and target not in TARGET_NAMES:
            _fail(key, "target", f"{target!r} is neither null nor one of {sorted(TARGET_NAMES)}")
    sources = doc["sources"]
    if not isinstance(sources, dict):
        _fail("types.json", "sources", "must be an object")
    for source, type_key in sources.items():
        if not _non_empty_str(source):
            _fail("types.json", "sources", f"source must be a non-empty string: {source!r}")
        if type_key not in types:
            _fail(source, "sources", f"points at unknown type {type_key!r}")


# ---------------------------------------------------------------------------
# cases.json
# ---------------------------------------------------------------------------

def _validate_case(case, types: dict, sources: dict) -> None:
    cid = case.get("id") if isinstance(case, dict) else None
    where = cid if isinstance(cid, str) else "case"
    _exact_keys(case, CASE_KEYS, where, "case")
    if not isinstance(cid, str) or not ID_RE.match(cid):
        _fail(where, "id", f"must be R or G plus two digits: {cid!r}")

    kind = case["kind"]
    if kind not in KINDS:
        _fail(cid, "kind", f"must be one of {list(KINDS)}: {kind!r}")
    if case["type"] not in types:
        _fail(cid, "type", f"unknown type {case['type']!r}")

    title, note = case["title"], case["note"]
    if not _non_empty_str(title):
        _fail(cid, "title", "must be a non-empty string")
    if _has_digit(title):
        _fail(cid, "title", "must not hold a digit")
    if not isinstance(note, str):
        _fail(cid, "note", "must be a string")
    if _has_digit(note):
        _fail(cid, "note", "must not hold a digit")

    channels = _channel_list(case["channels"], cid, "channels")
    _period(case["period"], cid, "period")

    exp = case["expected"]
    _exact_keys(exp, EXPECTED_KEYS, cid, "expected")
    if exp["episodes"] not in EPISODES:
        _fail(cid, "expected.episodes", f"must be one of {list(EPISODES)}: {exp['episodes']!r}")
    exp_channels = _channel_list(exp["channels"], cid, "expected.channels")
    silent = _channel_list(exp["silent_channels"], cid, "expected.silent_channels", allow_empty=True)
    both = sorted(set(silent) & set(exp_channels))
    if both:
        _fail(cid, "expected.silent_channels", f"also expected channels: {both}")
    count_types = exp["count_types"]
    if not isinstance(count_types, list) or not count_types:
        _fail(cid, "expected.count_types", "must be a non-empty list")
    if ANY_TYPE in count_types:
        if count_types != [ANY_TYPE]:
            _fail(cid, "expected.count_types", f"{ANY_TYPE!r} must be the single entry")
    else:
        for t in count_types:
            if not isinstance(t, str) or t not in types:
                _fail(cid, "expected.count_types", f"unknown type {t!r}")
        if len(set(count_types)) != len(count_types):
            _fail(cid, "expected.count_types", "lists a type twice")
    _period(exp["period"], cid, "expected.period")
    for field in ("tolerance_start_hours", "tolerance_end_hours"):
        value = exp[field]
        if not _is_number(value) or value < 0:
            _fail(cid, f"expected.{field}", f"must be a number >= 0: {value!r}")
    if CAUSE_OPEN in note and exp["episodes"] != "1":
        _fail(cid, "expected.episodes", f"a {CAUSE_OPEN!r} case expects exactly one episode ('1')")

    status = case["label_status"]
    if status == "proposed":
        if case["confirmed_by"] is not None or case["confirmed_at"] is not None:
            _fail(cid, "confirmed_by", "a proposed case has confirmed_by and confirmed_at null")
    elif status == "confirmed_by_eugene":
        if case["confirmed_by"] != CONFIRMER:
            _fail(cid, "confirmed_by", f"must be exactly {CONFIRMER!r}: {case['confirmed_by']!r}")
        _iso_date(case["confirmed_at"], cid, "confirmed_at")
    else:
        _fail(cid, "label_status", f"must be 'proposed' or 'confirmed_by_eugene': {status!r}")

    if case["source_ref"] not in sources:
        _fail(cid, "source_ref", f"not a key of sources: {case['source_ref']!r}")

    if kind == "generated":
        gen = case["generated"]
        _exact_keys(gen, GENERATED_KEYS, cid, "generated")
        for field in ("family", "variant"):
            if not _non_empty_str(gen[field]):
                _fail(cid, f"generated.{field}", "must be a non-empty string")
        for field in ("week", "day"):
            if not _is_int(gen[field]) or gen[field] < 0:
                _fail(cid, f"generated.{field}", f"must be a non-negative integer: {gen[field]!r}")
        if case["chart_panels"] is not None:
            _fail(cid, "chart_panels", "must be null for a generated case")
    else:
        if case["generated"] is not None:
            _fail(cid, "generated", "must be null for a real case")
        panels = case["chart_panels"]
        if not isinstance(panels, list) or not panels:
            _fail(cid, "chart_panels", "must be a non-empty list of panels")
        on_chart: set[str] = set()
        for panel in panels:
            on_chart.update(_channel_list(panel, cid, "chart_panels"))
        off_chart = [ch for ch in channels if ch not in on_chart]
        if off_chart:
            _fail(cid, "chart_panels", f"channels not on the chart: {off_chart}")
        silent_off = [ch for ch in silent if ch not in on_chart]
        if silent_off:
            _fail(cid, "chart_panels", f"silent channels not on the chart: {silent_off}")


def validate_cases(doc, types) -> None:
    """Raise ValueError naming the case id and field when ``cases.json`` breaks §4.1 / D2 / L6.

    ``types`` is the types document (as ``load_types`` returns it) or its ``types`` mapping.
    """
    type_map = _type_map(types)
    _exact_keys(doc, TOP_KEYS, "cases.json", "top level")
    if not _is_int(doc["set_version"]) or doc["set_version"] < 1:
        _fail("cases.json", "set_version", f"must be a positive integer: {doc['set_version']!r}")
    if doc["timezone"] != "UTC":
        _fail("cases.json", "timezone", f"must be 'UTC': {doc['timezone']!r}")
    if not _is_int(doc["generated_seed"]):
        _fail("cases.json", "generated_seed", "must be an integer")
    sources = doc["sources"]
    if not isinstance(sources, dict) or not sources:
        _fail("cases.json", "sources", "must be a non-empty object")
    for key, text in sources.items():
        if not _non_empty_str(text):
            _fail("cases.json", f"sources.{key}", "must be a non-empty string")
    cases = doc["cases"]
    if not isinstance(cases, list) or not cases:
        _fail("cases.json", "cases", "must be a non-empty list")
    seen: set[str] = set()
    for case in cases:
        _validate_case(case, type_map, sources)
        if case["id"] in seen:
            _fail(case["id"], "id", "duplicate id")
        seen.add(case["id"])
    pairs = conflicts(cases)
    if pairs:
        _fail(", ".join(f"{a}/{b}" for a, b in pairs), "expected", "conflicting cases (ADR-102 L6)")


# ---------------------------------------------------------------------------
# Windows and conflicts
# ---------------------------------------------------------------------------

def _hours(value) -> timedelta:
    return timedelta(hours=value)


def _expected_bounds(case) -> tuple[datetime, datetime]:
    p = case["expected"]["period"]
    return (datetime.fromisoformat(p["start"]).astimezone(timezone.utc),
            datetime.fromisoformat(p["end"]).astimezone(timezone.utc))


def window(case) -> tuple[datetime, datetime]:
    """``expected.period`` widened by ``tolerance_start_hours`` before and ``tolerance_end_hours`` after (D4)."""
    start, end = _expected_bounds(case)
    exp = case["expected"]
    return start - _hours(exp["tolerance_start_hours"]), end + _hours(exp["tolerance_end_hours"])


def _ranges(case) -> tuple[tuple[datetime, datetime], tuple[datetime, datetime]]:
    """Where the start and the end of an episode passing an exactly-one case may lie."""
    start, end = _expected_bounds(case)
    ts, te = (_hours(case["expected"][k]) for k in ("tolerance_start_hours", "tolerance_end_hours"))
    return (start - ts, start + ts), (end - te, end + te)


def _intersect(a: tuple[datetime, datetime], b: tuple[datetime, datetime]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]


def _common_type(a: list[str], b: list[str]) -> bool:
    return ANY_TYPE in a or ANY_TYPE in b or bool(set(a) & set(b))


def _one_episode_passes_both(a, b) -> bool:
    (sa, ea), (sb, eb) = _ranges(a), _ranges(b)
    return _intersect(sa, sb) and _intersect(ea, eb)


def _pair_conflicts(a, b) -> bool:
    if a["kind"] != b["kind"] or not _intersect(window(a), window(b)):
        return False
    ea, eb = a["expected"], b["expected"]
    wants_a, wants_b = ea["episodes"], eb["episodes"]
    # (a) shared expected channel and a common countable type
    if set(ea["channels"]) & set(eb["channels"]) and _common_type(ea["count_types"], eb["count_types"]):
        pair = {wants_a, wants_b}
        if "0" in pair and pair != {"0"}:
            return True
        if pair == {"1", "1+"}:
            return True
        if wants_a == wants_b == "1" and not _one_episode_passes_both(a, b):
            return True
    # (b) a silent channel of one is an expected channel of the other, which expects an episode
    if set(ea["silent_channels"]) & set(eb["channels"]) and wants_b in ("1", "1+"):
        return True
    if set(eb["silent_channels"]) & set(ea["channels"]) and wants_a in ("1", "1+"):
        return True
    return False


def conflicts(cases) -> list[tuple[str, str]]:
    """Id pairs of cases that contradict each other under ADR-102 L6 (empty for a well-formed set)."""
    found: list[tuple[str, str]] = []
    for i, a in enumerate(cases):
        for b in cases[i + 1:]:
            if _pair_conflicts(a, b):
                found.append((a["id"], b["id"]))
    return found
