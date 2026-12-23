"""Control set scoring: cases judged against normalised episodes (ADR-102 D4, D8, section 4.4).

Pure: standard library only, no file, no product import. Inputs are the plain
dicts of ADR-102 section 4 (a case of 4.1, the types of 4.2, episodes of 4.3).

Rules (D4):

- window = ``expected.period`` widened by ``tolerance_start_hours`` before its
  start and ``tolerance_end_hours`` after its end;
- a match shares a channel with ``expected.channels``, has a type in
  ``expected.count_types`` (``*`` = any, unmapped included) and overlaps the
  window (closed intervals);
- ``0`` passes with no match, ``1+`` with at least one, ``1`` with exactly one
  whose start lies within ``tolerance_start_hours`` of the period start and whose
  end lies within ``tolerance_end_hours`` of the period end;
- a silent hit is an episode of ANY type that overlaps the window, shares a
  channel with ``expected.silent_channels`` and shares no channel with
  ``expected.channels``; one fails the case;
- reasons in the order count, start_out_of_tolerance, end_out_of_tolerance,
  silent_channel_episode; the first that applies is reported.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from typing import Any, Iterable, Mapping

UNMAPPED = "unmapped"
STAR = "*"

PASS, FAIL, ERROR = "pass", "fail", "error"
REASON_COUNT = "count"
REASON_START = "start_out_of_tolerance"
REASON_END = "end_out_of_tolerance"
REASON_SILENT = "silent_channel_episode"
REASON_OUTSIDE = "period_outside_file"

TOP_KEYS = frozenset({"set_version", "cases_sha256", "total", "confirmed", "by_type", "cases",
                      "unmapped_sources", "meta"})
TALLY_KEYS = frozenset({"passed", "cases"})
TYPE_KEYS = frozenset({"name", "passed", "cases"})
CASE_KEYS = frozenset({"id", "result", "reason", "expected", "matched", "matched_by_source",
                       "silent_matched", "silent_by_source"})
_TIMESTAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2})?")


# ---------------------------------------------------------------------------
# time
# ---------------------------------------------------------------------------


def _ts(value: Any) -> dt.datetime:
    if isinstance(value, dt.datetime):
        out = value
    else:
        out = dt.datetime.fromisoformat(str(value))
    if out.tzinfo is None:
        return out.replace(tzinfo=dt.timezone.utc)
    return out.astimezone(dt.timezone.utc)


def _hours(value: Any) -> dt.timedelta:
    return dt.timedelta(hours=float(value or 0))


def _window(case: Mapping[str, Any]) -> tuple[dt.datetime, dt.datetime]:
    exp = case["expected"]
    period = exp["period"]
    return (_ts(period["start"]) - _hours(exp.get("tolerance_start_hours")),
            _ts(period["end"]) + _hours(exp.get("tolerance_end_hours")))


def _overlaps(episode: Mapping[str, Any], lo: dt.datetime, hi: dt.datetime) -> bool:
    return _ts(episode["start"]) <= hi and _ts(episode["end"]) >= lo


# ---------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------


def episode_types(episode: Mapping[str, Any], types: Mapping[str, Any]) -> set[str]:
    """The type keys of an episode: ``types['sources'][source]`` per source, or ``unmapped``."""
    mapping = types.get("sources", {}) or {}
    return {mapping.get(s, UNMAPPED) for s in episode.get("sources", [])}


def matches(case: Mapping[str, Any], episode: Mapping[str, Any], types: Mapping[str, Any]) -> bool:
    """Shares an expected channel, has a counted type and overlaps the window."""
    exp = case["expected"]
    if not set(episode.get("channels", [])) & set(exp.get("channels", [])):
        return False
    count_types = set(exp.get("count_types", []))
    if STAR not in count_types and not (episode_types(episode, types) & count_types):
        return False
    return _overlaps(episode, *_window(case))


def _silent_hit(case: Mapping[str, Any], episode: Mapping[str, Any]) -> bool:
    exp = case["expected"]
    silent = set(exp.get("silent_channels", []) or [])
    channels = set(episode.get("channels", []))
    if not silent or not channels & silent or channels & set(exp.get("channels", [])):
        return False
    return _overlaps(episode, *_window(case))


def _by_source(episodes: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    counter: Counter[str] = Counter(s for e in episodes for s in e.get("sources", []))
    return dict(sorted(counter.items()))


def _entry(case: Mapping[str, Any], result: str, reason: str | None, matched: list, silent: list) -> dict[str, Any]:
    return {
        "id": case["id"],
        "result": result,
        "reason": reason,
        "expected": case["expected"]["episodes"],
        "matched": len(matched),
        "matched_by_source": _by_source(matched),
        "silent_matched": len(silent),
        "silent_by_source": _by_source(silent),
    }


def score_case(
    case: Mapping[str, Any],
    episodes: Iterable[Mapping[str, Any]],
    types: Mapping[str, Any],
    *,
    file_start: Any,
    file_end: Any,
    error: str | None = None,
) -> dict[str, Any]:
    """One per-case entry of section 4.4."""
    if error is not None:
        return _entry(case, ERROR, error, [], [])
    exp = case["expected"]
    period_start, period_end = _ts(exp["period"]["start"]), _ts(exp["period"]["end"])
    if period_start < _ts(file_start) or period_end > _ts(file_end):
        return _entry(case, ERROR, REASON_OUTSIDE, [], [])

    episodes = list(episodes)
    matched = [e for e in episodes if matches(case, e, types)]
    silent = [e for e in episodes if _silent_hit(case, e)]
    want = exp["episodes"]

    reason: str | None = None
    if want == "0":
        if matched:
            reason = REASON_COUNT
    elif want == "1+":
        if not matched:
            reason = REASON_COUNT
    elif want == "1":
        if len(matched) != 1:
            reason = REASON_COUNT
        else:
            only = matched[0]
            if abs(_ts(only["start"]) - period_start) > _hours(exp.get("tolerance_start_hours")):
                reason = REASON_START
            elif abs(_ts(only["end"]) - period_end) > _hours(exp.get("tolerance_end_hours")):
                reason = REASON_END
    else:
        raise ValueError(f"case {case.get('id')!r}: expected.episodes must be '0', '1' or '1+', got {want!r}")
    if reason is None and silent:
        reason = REASON_SILENT
    return _entry(case, PASS if reason is None else FAIL, reason, matched, silent)


# ---------------------------------------------------------------------------
# the score
# ---------------------------------------------------------------------------


def _type_name(case: Mapping[str, Any], types: Mapping[str, Any]) -> str:
    entry = (types.get("types", {}) or {}).get(case["type"])
    return str(entry["name"]) if isinstance(entry, Mapping) and entry.get("name") else str(case["type"])


def score_cases(
    cases: Iterable[Mapping[str, Any]],
    episodes: Iterable[Mapping[str, Any]],
    types: Mapping[str, Any],
    *,
    file_start: Any,
    file_end: Any,
    errors: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The score of section 4.4 without ``meta`` (and without ``set_version`` / ``cases_sha256``)."""
    cases = list(cases)
    episodes = list(episodes)
    errors = dict(errors or {})
    entries = [score_case(c, episodes, types, file_start=file_start, file_end=file_end, error=errors.get(c["id"]))
               for c in cases]

    def tally(pairs: list[tuple[Mapping[str, Any], dict[str, Any]]]) -> dict[str, int]:
        return {"passed": sum(1 for _, e in pairs if e["result"] == PASS), "cases": len(pairs)}

    pairs = list(zip(cases, entries))
    groups: dict[str, list] = {}
    for c, e in pairs:
        groups.setdefault(_type_name(c, types), []).append((c, e))
    mapped = (types.get("sources", {}) or {})
    unmapped = sorted({s for e in episodes for s in e.get("sources", []) if s not in mapped})
    return {
        "total": tally(pairs),
        "confirmed": tally([(c, e) for c, e in pairs if c.get("label_status") == "confirmed_by_eugene"]),
        "by_type": [{"name": name, **tally(groups[name])} for name in sorted(groups)],
        "cases": entries,
        "unmapped_sources": unmapped,
    }


def render_text(result: Mapping[str, Any]) -> list[str]:
    """The lines to print: the score line first, then confirmed, one line per type, one per case."""
    total = result["total"]
    version = result.get("set_version")
    head = "control set" if version is None else f"control set v{version}"
    lines = [f"{head}: {total['passed']}/{total['cases']} passed"]
    conf = result["confirmed"]
    lines.append(f"confirmed: {conf['passed']}/{conf['cases']} passed")
    for t in result["by_type"]:
        lines.append(f"type {t['name']}: {t['passed']}/{t['cases']} passed")
    for c in result["cases"]:
        by_src = ", ".join(f"{k}={v}" for k, v in c["matched_by_source"].items()) or "-"
        line = (f"{c['id']}: {c['result']} reason={c['reason'] or '-'} expected={c['expected']} "
                f"matched={c['matched']} ({by_src})")
        if c["silent_matched"]:
            silent = ", ".join(f"{k}={v}" for k, v in c["silent_by_source"].items())
            line += f" silent={c['silent_matched']} ({silent})"
        lines.append(line)
    if result.get("unmapped_sources"):
        lines.append("unmapped sources: " + ", ".join(result["unmapped_sources"]))
    return lines


# ---------------------------------------------------------------------------
# the counts-only guard
# ---------------------------------------------------------------------------


def _looks_like_timestamp(text: str) -> bool:
    if _TIMESTAMP_RE.search(text):
        return True
    try:
        dt.datetime.fromisoformat(text)
    except ValueError:
        return False
    return True


def _check_value(value: Any, where: str) -> None:
    if isinstance(value, float):
        raise ValueError(f"{where}: float value {value!r} outside meta")
    if isinstance(value, str) and _looks_like_timestamp(value):
        raise ValueError(f"{where}: timestamp text {value!r} outside meta")
    if isinstance(value, Mapping):
        for k, v in value.items():
            _check_value(k, f"{where} key")
            _check_value(v, f"{where}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _check_value(v, f"{where}[{i}]")


def _check_keys(value: Any, allowed: frozenset, where: str) -> None:
    if not isinstance(value, Mapping):
        raise ValueError(f"{where}: expected an object")
    extra = sorted(set(value) - allowed)
    if extra:
        raise ValueError(f"{where}: keys outside the section 4.4 shape: {extra}")


def assert_counts_only(result: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` on a float, a key outside section 4.4 or a timestamp text outside ``meta``."""
    _check_keys(result, TOP_KEYS, "$")
    for key in ("total", "confirmed"):
        if key in result:
            _check_keys(result[key], TALLY_KEYS, f"$.{key}")
    for i, t in enumerate(result.get("by_type", [])):
        _check_keys(t, TYPE_KEYS, f"$.by_type[{i}]")
    for i, c in enumerate(result.get("cases", [])):
        _check_keys(c, CASE_KEYS, f"$.cases[{i}]")
        for key in ("matched_by_source", "silent_by_source"):
            if key in c and not isinstance(c[key], Mapping):
                raise ValueError(f"$.cases[{i}].{key}: expected an object")
    for key, value in result.items():
        if key != "meta":
            _check_value(value, f"$.{key}")
