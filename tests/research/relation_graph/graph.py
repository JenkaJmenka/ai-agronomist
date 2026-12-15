"""One greenhouse's relation graph from its hypothesis files: M1, M2 and line ``prior_informative`` (ADR-064 §5, §7; RG-6).

``build_graph_report(frame, hypothesis_files, nodes, meta)``:

- computes the anomalies ONCE (``relation_validation.anomalies``) on the frame of levels;
- takes the light channel from ``relation_validation.light_binding_of(nodes)`` (outdoor first, ADR-064 §16.2)
  and calls ``validate_graph`` with ``dark_level=None`` and ``frame=<the frame of levels, the same index>``,
  so that the LIBRARY computes the dark level from the calibration weeks (ADR-064 §16.1). The harness
  computes no dark level and writes none: it is a level of a channel (ADR-047 D5);
- validates each source's hypotheses with the calibration weeks deciding and the test weeks passed for the
  read-only stability block (ADR-064 §5.6). For an ``llm`` file the FIRST answer is the graph (§7);
- reports the control in two strata (§4.1, §15.1): ``control_reverse`` = a control hypothesis whose
  reversed pair is a (driver, response) pair of a catalogue hypothesis of this run; ``control_other`` = every
  other control hypothesis. The hypothesis file of RG-5 is not changed: the stratum is computed here;
- computes line 1, ``prior_informative`` (§7, as changed in §15.1): met when the lower Wilson 95 % bound of
  the confirmed share among the catalogue hypotheses whose kind is not ``identity`` is above the upper bound
  of the confirmed share among the ``control_other`` hypotheses. Identity and ``control_reverse``
  hypotheses are written beside it and are not read.

The rule, its levels and the week lists are not this module's: they are RG-2's library, ``src/config.py``
and ``tests/research/injection/weeks.py``. Nothing here is tuned after a number was seen
(``.agents/rules/common.md`` 3).
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from src import config
from src.models.site_detection import relation_catalogue as rc
from src.models.site_detection import relation_validation as rv
from src.models.site_detection.contracts import ChannelBinding
from tests.research.injection.metrics import wilson_interval
from tests.research.relation_graph import frame as frame_mod
from tests.research.relation_graph import hypotheses as hyp

# The repository root, without importing a harness that pulls the upload path (review N7).
REPO_ROOT: Path = Path(__file__).resolve().parents[3]

REPORT_KIND = "relation_graph"
REPORT_KEYS: tuple[str, ...] = ("report_kind", "meta", "nodes", "catalogue", "sources", "lines")
LINE_NAMES: tuple[str, ...] = ("prior_informative",)
REVIEW_SHEET = "docs/architecture/relation-catalogue-review.md"

STRATA: tuple[str, ...] = ("control_reverse", "control_other")
NO_CATALOGUE_NOTE = "no catalogue file among the inputs: every control hypothesis is control_other"
STATUSES: tuple[str, ...] = rv.STATUSES
REASONS: tuple[str, ...] = rv.REJECT_REASONS + (rv.UNTESTABLE_REASON,)
CATALOGUE_LABEL = "catalogue"
CONTROL_LABEL = "control"
LLM_SOURCE = "llm"
IDENTITY = "identity"

# Keys that would hold a level or a series of a channel (ADR-047 D5, ADR-064 §7). Exact key names, any depth.
FORBIDDEN_KEYS: frozenset[str] = frozenset({
    "slope", "level", "levels", "dark_level", "median_value", "min", "max", "mean", "values", "series",
    "frozen_level", "noise_floor", "centre", "scale", "rows_data", "readings",
})


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def forbidden_keys(obj: Any, path: str = "$") -> list[str]:
    """Paths of every key of ``FORBIDDEN_KEYS`` in ``obj``, at any depth."""
    found: list[str] = []
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            p = f"{path}.{k}"
            if k in FORBIDDEN_KEYS:
                found.append(p)
            found.extend(forbidden_keys(v, p))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            found.extend(forbidden_keys(v, f"{path}[{i}]"))
    return found


def _plain(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_plain(v) for v in value]
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    return value


def relation_constants() -> dict[str, Any]:
    """Every ``RELATION_GRAPH_*`` constant of ``src/config.py`` as it is in force."""
    return {name: _plain(getattr(config, name)) for name in sorted(dir(config)) if name.startswith("RELATION_GRAPH_")}


def repo_path(path: str | Path) -> str:
    """The path relative to the repository when it lies inside it, else its file name only.

    A file outside the repository is written by name, never by its absolute path: that would put a home
    directory into a committed report (review N5).
    """
    p = Path(path)
    try:
        return str(p.resolve().relative_to(REPO_ROOT.resolve()))
    except ValueError:
        return p.name


def catalogue_block() -> dict[str, Any]:
    """Version, review date, counts per review status, and ``unverified`` (ADR-064 §3.1)."""
    counts = rc.review_counts()
    return {
        "version": rc.CATALOGUE_VERSION,
        "reviewed_on": rc.CATALOGUE_REVIEWED_ON,
        "review_counts": dict(counts),
        "unverified": counts.get("unreviewed", 0) > 0,
        "review_sheet": REVIEW_SHEET,
    }


def source_label(source: str, variant: str | None) -> str:
    """The key of a source in the report: the source, with ``_opaque`` for an opaque llm file."""
    if source == LLM_SOURCE and variant not in (None, "named"):
        return f"{source}_{variant}"
    return source


def _entry_of(relation_id: str | None) -> rc.RelationEntry | None:
    if relation_id is None:
        return None
    try:
        return rc.entry_by_id(relation_id)
    except KeyError:
        return None


def edge_tuple(h: Mapping[str, Any]) -> tuple[str, str, str]:
    """(driver, response, relation id or 'novel') of a reported hypothesis."""
    rid = h.get("relation_id")
    return (h["driver"], h["response"], rid if rid is not None else hyp.NOVEL)


def stratum_of(driver: str, response: str, catalogue_pairs: set[tuple[str, str]]) -> str:
    """``control_reverse`` when (response, driver) is a catalogue pair of this run, else ``control_other``."""
    return "control_reverse" if (response, driver) in catalogue_pairs else "control_other"


# --------------------------------------------------------------------------- #
# Counts (shared with check_report)
# --------------------------------------------------------------------------- #


def status_reason_counts(hyps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Total, by status and by reason; every status and reason present."""
    by_status = {s: 0 for s in STATUSES}
    by_reason = {r: 0 for r in REASONS}
    for h in hyps:
        by_status[h["status"]] += 1
        if h.get("reason") is not None:
            by_reason[h["reason"]] += 1
    return {"total": len(hyps), "by_status": by_status, "by_reason": by_reason}


def _by(hyps: Sequence[Mapping[str, Any]], key: str) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for h in hyps:
        name = h.get(key)
        if name is None:
            continue
        row = out.setdefault(name, {"total": 0, **{s: 0 for s in STATUSES}})
        row["total"] += 1
        row[h["status"]] += 1
    return dict(sorted(out.items()))


def source_counts(hyps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts of one source: by status and reason, by catalogue id, by group and by kind."""
    out = status_reason_counts(hyps)
    out["by_relation"] = _by(hyps, "relation_id")
    out["by_group"] = _by(hyps, "group")
    out["by_kind"] = _by(hyps, "kind")
    return out


def strata_counts(hyps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts by status and reason per control stratum."""
    return {s: status_reason_counts([h for h in hyps if h.get("stratum") == s]) for s in STRATA}


def stability_counts(hyps: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Confirmed on the calibration weeks, and of those the ones passing the same checks on the test weeks (M2)."""
    confirmed = [h for h in hyps if h["status"] == "confirmed"]
    stable = [h for h in confirmed if (h.get("stability") or {}).get("status") == "confirmed"]
    return {"confirmed": len(confirmed), "stable": len(stable), "not_stable": len(confirmed) - len(stable)}


def confirmed_edges(hyps: Sequence[Mapping[str, Any]]) -> list[list[str]]:
    """The graph of one source: (driver, response, relation id or 'novel') of each confirmed hypothesis."""
    return [list(edge_tuple(h)) for h in hyps if h["status"] == "confirmed"]


def _edge_group(hyps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    return {
        "total": len(hyps),
        "confirmed": sum(1 for h in hyps if h["status"] == "confirmed"),
        "edges": [{"edge": list(edge_tuple(h)), "status": h["status"]} for h in hyps],
    }


def unusable_note(first_answer: Mapping[str, Any] | None) -> str | None:
    """Why the first llm answer cannot be compared, or None when it can (review N1).

    An answer whose call failed (``error``) or that a rule refused (``rule``, e.g. ``schema`` for an answer cut
    off at the output cap) holds no edge for a reason that is not "the model proposed none".
    """
    if not first_answer:
        return None
    why = first_answer.get("error") or first_answer.get("rule")
    return f"first answer not usable: {why}" if why else None


def first_answer_block(answer: hyp.Answer) -> dict[str, Any]:
    """The first answer's error, rule and output_at_cap, written beside ``answer_read`` for an llm file."""
    return {"error": answer.error, "rule": answer.rule, "output_at_cap": answer.output_at_cap}


def llm_comparison(
    llm_hyps: Sequence[Mapping[str, Any]],
    catalogue_hyps: Sequence[Mapping[str, Any]] | None,
    first_answer: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Edges no catalogue hypothesis has, and catalogue hypotheses the llm left out, with confirmed counts.

    Edges are compared by (driver, response, relation id or 'novel'). The confirmed count of an llm-only edge
    is the llm source's; that of a left-out hypothesis is the catalogue source's. When the first answer is not
    usable (``unusable_note``) nothing is compared: an empty answer would otherwise read as "every catalogue
    hypothesis left out".
    """
    note = unusable_note(first_answer)
    if note is not None:
        return {"llm_only": None, "left_out": None, "note": note}
    if catalogue_hyps is None:
        return {"llm_only": None, "left_out": None, "note": "no catalogue file among the inputs"}
    cat_keys = {edge_tuple(h) for h in catalogue_hyps}
    llm_keys = {edge_tuple(h) for h in llm_hyps}
    return {
        "llm_only": _edge_group([h for h in llm_hyps if edge_tuple(h) not in cat_keys]),
        "left_out": _edge_group([h for h in catalogue_hyps if edge_tuple(h) not in llm_keys]),
        "note": None,
    }


# --------------------------------------------------------------------------- #
# Line 1
# --------------------------------------------------------------------------- #


def _side(confirmed: int, n: int) -> dict[str, Any]:
    lo, hi = wilson_interval(confirmed, n)
    return {"confirmed": confirmed, "n": n, "share": (confirmed / n) if n else None, "wilson95": [lo, hi]}


def prior_informative(
    catalogue_confirmed: int,
    catalogue_n: int,
    control_confirmed: int,
    control_n: int,
    not_read: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Line 1 on counts: met when the catalogue side's lower Wilson bound is above the control side's upper one.

    With zero hypotheses on a side the line is not met and ``why`` says which side is empty.
    """
    cat = _side(catalogue_confirmed, catalogue_n)
    ctl = _side(control_confirmed, control_n)
    empty = []
    if catalogue_n == 0:
        empty.append("no catalogue hypothesis whose kind is not identity")
    if control_n == 0:
        empty.append("no control_other hypothesis")
    why = "; ".join(empty) if empty else None
    met = why is None and cat["wilson95"][0] > ctl["wilson95"][1]
    return {
        "word": "met" if met else "not met",
        "met": met,
        "catalogue_non_identity": cat,
        "control_other": ctl,
        "why": why,
        "not_read": dict(not_read) if not_read is not None else None,
    }


def _confirmed_n(hyps: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    hyps = list(hyps)
    return {"confirmed": sum(1 for h in hyps if h["status"] == "confirmed"), "n": len(hyps)}


def line_inputs(sources: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """The four groups beside line 1: the two it reads and the two it shows but does not read."""
    cat = (sources.get(CATALOGUE_LABEL) or {}).get("hypotheses") or []
    ctl = (sources.get(CONTROL_LABEL) or {}).get("hypotheses") or []
    return {
        "catalogue_non_identity": _confirmed_n(h for h in cat if h["kind"] != IDENTITY),
        "control_other": _confirmed_n(h for h in ctl if h.get("stratum") == "control_other"),
        "catalogue_identity": _confirmed_n(h for h in cat if h["kind"] == IDENTITY),
        "control_reverse": _confirmed_n(h for h in ctl if h.get("stratum") == "control_reverse"),
    }


def lines_of(sources: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Every line of this report kind, computed from the reported hypotheses."""
    g = line_inputs(sources)
    line = prior_informative(
        g["catalogue_non_identity"]["confirmed"], g["catalogue_non_identity"]["n"],
        g["control_other"]["confirmed"], g["control_other"]["n"],
        not_read={"catalogue_identity": g["catalogue_identity"], "control_reverse": g["control_reverse"]},
    )
    return {"prior_informative": line}


# --------------------------------------------------------------------------- #
# Sources
# --------------------------------------------------------------------------- #


def hypothesis_row(result: rv.EdgeResult, catalogue_pairs: set[tuple[str, str]] | None) -> dict[str, Any]:
    """``EdgeResult.as_json()`` plus the catalogue entry's group and review status, or the control stratum."""
    row = result.as_json()
    entry = _entry_of(result.relation_id)
    row["group"] = entry.group if entry is not None else None
    row["review_status"] = entry.review_status if entry is not None else None
    if result.source == CONTROL_LABEL:
        row["stratum"] = stratum_of(result.driver, result.response, catalogue_pairs or set())
    else:
        row["stratum"] = None
    return row


def source_block(doc: hyp.HypothesisFile, rows: list[dict[str, Any]], strata_note: str | None) -> dict[str, Any]:
    """One source's block: its hypotheses and every count of them."""
    block: dict[str, Any] = {
        "source": doc.meta.source,
        "variant": doc.meta.variant,
        "answer_read": 1,
        "hypotheses": rows,
        "counts": source_counts(rows),
        "stability": stability_counts(rows),
        "confirmed_edges": confirmed_edges(rows),
    }
    if doc.meta.source == LLM_SOURCE:
        block["first_answer"] = first_answer_block(doc.answers[0])
    if doc.meta.source == CONTROL_LABEL:
        block["strata"] = strata_counts(rows)
        block["strata_note"] = strata_note
    return block


def _levels_for(frame: pd.DataFrame, keys: Iterable[str]) -> pd.DataFrame:
    wanted = sorted(set(keys))
    missing = [k for k in wanted if k not in frame.columns]
    if missing:
        raise ValueError(f"channel keys not in the frame: {missing}")
    return frame[wanted]


def _load(files: Sequence[str | Path]) -> list[tuple[str | Path, hyp.HypothesisFile]]:
    return [(p, hyp.from_file(p)) for p in files]


def build_graph_report(
    frame: pd.DataFrame,
    hypothesis_files: Sequence[str | Path],
    nodes: Sequence[ChannelBinding],
    meta: Mapping[str, Any],
) -> dict[str, Any]:
    """The graph report (``REPORT_KEYS``) of one greenhouse; see the module docstring."""
    t0 = time.monotonic()
    docs = _load(hypothesis_files)
    labels: dict[str, tuple[str | Path, hyp.HypothesisFile]] = {}
    for path, doc in docs:
        label = source_label(doc.meta.source, doc.meta.variant)
        if label in labels:
            raise ValueError(f"two hypothesis files for source {label!r}")
        labels[label] = (path, doc)

    graphs = {label: hyp.graph(doc) for label, (_, doc) in labels.items()}
    keys = {n.channel_key for n in nodes}
    for hs in graphs.values():
        for h in hs:
            keys.update((h.driver, h.response))
    levels = _levels_for(frame, keys)
    anom = rv.anomalies(levels)  # once, for every source

    light = rv.light_binding_of(nodes)
    light_key = light.channel_key if light is not None else None
    calibration = frame_mod.weeks("calibration")
    test = frame_mod.weeks("test")

    catalogue_pairs: set[tuple[str, str]] | None = None
    if CATALOGUE_LABEL in graphs:
        catalogue_pairs = {(h.driver, h.response) for h in graphs[CATALOGUE_LABEL]}
    strata_note = None if catalogue_pairs is not None else NO_CATALOGUE_NOTE

    sources: dict[str, dict[str, Any]] = {}
    for label in sorted(graphs):
        _, doc = labels[label]
        results = rv.validate_graph(anom, graphs[label], calibration, light_key, None, test, frame=levels)
        rows = [hypothesis_row(r, catalogue_pairs) for r in results]
        sources[label] = source_block(doc, rows, strata_note)

    cat_rows = sources[CATALOGUE_LABEL]["hypotheses"] if CATALOGUE_LABEL in sources else None
    for label, block in sources.items():
        if block["source"] == LLM_SOURCE:
            block["comparison"] = llm_comparison(block["hypotheses"], cat_rows, block["first_answer"])

    interval = rv.sample_interval(levels.index)
    full_meta = dict(meta)
    full_meta.update({
        "hypothesis_files": [
            {"path": repo_path(p), "source": d.meta.source, "variant": d.meta.variant, "csv_sha256": d.meta.csv_sha256}
            for p, d in docs
        ],
        "relation_graph_constants": relation_constants(),
        "weeks": {"calibration": list(frame_mod.week_list("calibration")), "test": list(frame_mod.week_list("test"))},
        "light_channel": (
            {"key": light.channel_key, "role": light.role, "quantity": light.quantity} if light is not None else None
        ),
        "frame": {
            "rows": int(len(levels)),
            "sample_interval_minutes": interval / pd.Timedelta(minutes=1),
            "duplicate_rows_dropped": int(frame.attrs.get("duplicate_rows_dropped", 0)),
        },
        "duration_seconds": round(time.monotonic() - t0, 1),
    })
    return {
        "report_kind": REPORT_KIND,
        "meta": full_meta,
        "nodes": [
            {"channel_key": n.channel_key, "role": n.role, "quantity": n.quantity, "unit": n.unit,
             "location": n.location, "status": n.status}
            for n in sorted(nodes, key=lambda b: b.channel_key)
        ],
        "catalogue": catalogue_block(),
        "sources": sources,
        "lines": lines_of(sources),
    }
