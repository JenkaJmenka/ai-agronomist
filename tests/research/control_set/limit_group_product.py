"""Control set on the product code: the stored episodes of the two control-set uploads scored as the product's own
grouping function counts them, and compared row for row with the day arm of the RG2 probe. Counts only (ADR-101
section 11.23, D152 and D153; measure M28; T-RGP-2).

One process, two uploads (real, generated), no switch, no child, made as ``run.run_arm`` makes them: the real
upload ``episodes.run_upload(tenant)``, the generated one ``episodes.run_upload_frame`` of the frame of
``generated.build_generated(frame, cases, seed=<generated_seed>)``. The product changes no stored row, so three
views of the stored episodes of each upload are scored:

- ``today``: the stored episodes untouched;
- ``rg2_day``: the day arm of the RG2 probe (``limit_group_rg2_probe.group_arm`` with ``ARM_DAY`` and the day
  window of ``setpoint_check.WINDOW_HOURS``; not re-implemented here);
- ``product``: the stored list in the same order without the rows that
  ``src.api.services.limit_stay_grouping.members_of_limit_stays`` names as members, called with the product's own
  ``lead_window()`` (:func:`product_view`). No rule of grouping is written in this module.

A SHADOW STAY is a stored episode of the site table whose sources are exactly the product's ``ANCHOR_DETECTOR``
and whose mode is not :data:`ALERT_MODE`. The list does not show it (ADR-101 D153, F122), so it is NOT given to the
product function; it stays in the product view as itself.

The verdict is one word, the first that applies, in the order of :data:`VERDICTS`.

The raw value (episodes with timestamps) is written only to ``<out-dir>/limit_group_product_work/raw.json``
outside the repository; only the counts-only report is written and printed (checked by
``limit_group_rg2_probe.check_counts_only`` before it is written).

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.limit_group_product --out-dir <dir outside the repository> \
        [--cases <path>]

Import rule: importing this module imports nothing under ``src``. ``limit_group_rg2_probe``,
``limit_group_probe``, ``leave_one_out``, ``run``, ``schema``, ``score`` and ``stuck_probe`` are imported at the
top (they import nothing under ``src``); ``episodes`` and ``generated`` of this package,
``tests.research.injection.corpus`` and every name from ``src`` (``src.api.services.limit_stay_grouping``,
``src.models.site_detection.setpoint_check``) are imported inside functions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.control_set import (
    leave_one_out,
    limit_group_probe,
    limit_group_rg2_probe,
    run,
    schema,
    score,
    stuck_probe,
)

MODULE = "tests.research.control_set.limit_group_product"
REPORT_FILE = "control_set_limit_group_product.json"
WORK_DIR_NAME = "limit_group_product_work"
RAW_FILE = "raw.json"
PRODUCT_FILE = "src/api/services/limit_stay_grouping.py"

RULE = "RG2"
TARGET_ID = limit_group_probe.TARGET_ID

VIEW_TODAY = "today"
VIEW_PROBE = "rg2_day"
VIEW_PRODUCT = "product"
VIEWS: tuple[str, ...] = (VIEW_TODAY, VIEW_PROBE, VIEW_PRODUCT)

ALERT_MODE = "alert"

NOT_RUN = "not_run"
NOT_COMPARABLE = "not_comparable"
SHADOW_ANCHOR = "shadow_anchor"
ROWS_DIFFER = "rows_differ"
CASE_DIFFERS = "case_differs"
LOST_CASE = "lost_case"
R01_FAILS = "r01_fails"
CONFIRMED = "confirmed"
VERDICTS: tuple[str, ...] = (NOT_RUN, NOT_COMPARABLE, SHADOW_ANCHOR, ROWS_DIFFER, CASE_DIFFERS, LOST_CASE, R01_FAILS,
                             CONFIRMED)

REAL, GENERATED = limit_group_probe.REAL, limit_group_probe.GENERATED
KINDS: tuple[str, ...] = limit_group_probe.KINDS

_sources = limit_group_probe._sources
_utc = stuck_probe._utc
_whole_minutes = limit_group_rg2_probe._whole_minutes


def _product() -> Any:
    """The product module (imported here, never at the top)."""
    from src.api.services import limit_stay_grouping

    return limit_stay_grouping


# ---------------------------------------------------------------------------
# the product view (pure; the product's own function)
# ---------------------------------------------------------------------------


def _is_stay(episode: Mapping[str, Any], anchor_detector: str) -> bool:
    """A stored episode of the site table whose sources are exactly ``[anchor_detector]``."""
    sources = episode.get("sources")
    return (episode.get("table") == limit_group_probe.TABLE_SITE
            and isinstance(sources, (list, tuple)) and list(sources) == [anchor_detector])


def is_shadow_stay(episode: Mapping[str, Any], anchor_detector: str) -> bool:
    """A stay (:func:`_is_stay`) whose mode is not :data:`ALERT_MODE`; the list does not show it (D153)."""
    return _is_stay(episode, anchor_detector) and episode.get("mode") != ALERT_MODE


def is_alert_stay(episode: Mapping[str, Any], anchor_detector: str) -> bool:
    """A stay (:func:`_is_stay`) stored in :data:`ALERT_MODE`."""
    return _is_stay(episode, anchor_detector) and episode.get("mode") == ALERT_MODE


def product_view(episodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The list as the product shows it: ``{view, removed, anchors, shadow_stays}``.

    Every stored episode that is not a shadow stay becomes one product ``GroupRow`` (``channels`` and
    ``detectors`` as tuples, ``start`` and ``end`` as UTC instants), in the stored order; the product's
    ``members_of_limit_stays(rows, window=lead_window())`` names the members. ``view`` is the stored list in the
    same order without the member rows, every other episode (the stays and the shadow stays included) as the same
    object; ``removed`` the member episodes; ``anchors`` the episodes that are an anchor of at least one member.
    The input is not changed.
    """
    g = _product()
    eps = list(episodes)
    shadow = [e for e in eps if is_shadow_stay(e, g.ANCHOR_DETECTOR)]
    shadow_ids = {id(e) for e in shadow}
    given = [e for e in eps if id(e) not in shadow_ids]
    rows = [g.GroupRow(channels=tuple(e.get("channels") or ()), detectors=tuple(e.get("sources") or ()),
                       start=_utc(e["start"]), end=_utc(e["end"])) for e in given]
    members = g.members_of_limit_stays(rows, window=g.lead_window())
    removed_ids = {id(given[i]) for i in members}
    anchor_idx = sorted(set(members.values()))
    return {"view": [e for e in eps if id(e) not in removed_ids],
            "removed": [given[i] for i in sorted(members)],
            "anchors": [given[i] for i in anchor_idx],
            "shadow_stays": shadow}


# ---------------------------------------------------------------------------
# the probe view (the day arm of limit_group_rg2_probe)
# ---------------------------------------------------------------------------


def probe_view(episodes: Sequence[Mapping[str, Any]], types: Mapping[str, Any], day: Any) -> dict[str, Any]:
    """``{view, removed, used_anchors, grouped}`` of ``limit_group_rg2_probe.group_arm`` in the day arm.

    ``removed`` = the RG1 members and the taken rows of every group; ``used_anchors`` = the anchors of the groups
    that hold at least one member or taken row.
    """
    grouped = limit_group_rg2_probe.group_arm(episodes, types, limit_group_rg2_probe.ARM_DAY, stays=None, day=day)
    removed: list[Mapping[str, Any]] = []
    used: list[Mapping[str, Any]] = []
    for grp in grouped["groups"]:
        rows = [*grp["members"], *(t["row"] for t in grp["taken"])]
        removed += rows
        if rows:
            used.append(grp["anchor"])
    return {"view": grouped["view"], "removed": removed, "used_anchors": used, "grouped": grouped}


def row_counts(episodes: Sequence[Mapping[str, Any]], product: Mapping[str, Any], probe: Mapping[str, Any],
               anchor_detector: str) -> dict[str, Any]:
    """The ``rows`` entry of one upload; rows are compared by object identity."""
    product_ids = {id(e) for e in product["removed"]}
    probe_ids = {id(e) for e in probe["removed"]}
    by_source: dict[str, int] = defaultdict(int)
    for e in product["removed"]:
        by_source["+".join(sorted(_sources(e)))] += 1
    return {
        "stays": sum(1 for e in episodes if is_alert_stay(e, anchor_detector)),
        "shadow_stays": len(product["shadow_stays"]),
        "probe_used_anchors": len(probe["used_anchors"]),
        "probe_used_shadow_anchors": sum(1 for a in probe["used_anchors"] if is_shadow_stay(a, anchor_detector)),
        "product_anchors": len(product["anchors"]),
        "probe_removed": len(probe_ids),
        "product_removed": len(product_ids),
        "only_probe": len(probe_ids - product_ids),
        "only_product": len(product_ids - probe_ids),
        "removed_by_source": dict(sorted(by_source.items())),
    }


# ---------------------------------------------------------------------------
# the verdict (pure)
# ---------------------------------------------------------------------------


def verdict_of(*, ran: bool, target_in_set: bool, probe_day_minutes: Any, window_minutes: Any,
               rows: Mapping[str, Any] | None, compare: Mapping[str, Any] | None, r01_product: Any) -> str:
    """The first word that applies, in the order of :data:`VERDICTS`."""
    if not ran:
        return NOT_RUN
    if (target_in_set is not True or not isinstance(probe_day_minutes, int) or probe_day_minutes <= 0
            or window_minutes != probe_day_minutes):
        return NOT_COMPARABLE
    per_kind = [(rows or {}).get(k) or {} for k in KINDS]
    if any((r.get("probe_used_shadow_anchors") or 0) > 0 for r in per_kind):
        return SHADOW_ANCHOR
    if any((r.get("only_probe") or 0) > 0 or (r.get("only_product") or 0) > 0 for r in per_kind):
        return ROWS_DIFFER
    compare = compare or {}
    if ((compare.get("product_vs_probe") or {}).get("differs")):
        return CASE_DIFFERS
    if ((compare.get("product_vs_today") or {}).get("lost")):
        return LOST_CASE
    if r01_product != score.PASS:
        return R01_FAILS
    return CONFIRMED


# ---------------------------------------------------------------------------
# the run (one process, the two uploads one after the other)
# ---------------------------------------------------------------------------


def measure(tenant_csv: str | Path, cases_path: str | Path) -> dict[str, Any]:
    """Both uploads, as ``run.run_arm`` makes them; the raw value (HOLDS TIMESTAMPS; the work directory only).

    ``{tenant_sha256, channel_keys, injection, real, generated, errors, day_window_hours}``: ``real`` is the value
    of ``episodes.run_upload(tenant)``, ``generated`` that of ``episodes.run_upload_frame(injected)``; None when
    the upload raised (its masked last line under ``errors``).
    """
    tenant = Path(tenant_csv)
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")

    schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])

    from src.models.site_detection import setpoint_check
    from tests.research.control_set import episodes, generated
    from tests.research.injection import corpus

    frame = corpus.read_raw_csv(tenant)
    raw: dict[str, Any] = {"tenant_sha256": schema.file_sha256(tenant),
                           "channel_keys": sorted(corpus.channel_columns(frame)),
                           "injection": None, REAL: None, GENERATED: None, "errors": {},
                           "day_window_hours": setpoint_check.WINDOW_HOURS}

    try:
        raw[REAL] = episodes.run_upload(tenant)
    except Exception as exc:  # noqa: BLE001 - reported as not_run, never hidden
        raw["errors"][REAL] = limit_group_probe._masked_error(exc)

    try:
        injected, injection = generated.build_generated(frame, cases, seed=doc["generated_seed"])
        del frame
        raw["injection"] = dict(injection)
        raw[GENERATED] = episodes.run_upload_frame(injected)
    except Exception as exc:  # noqa: BLE001 - reported as not_run, never hidden
        raw["errors"][GENERATED] = limit_group_probe._masked_error(exc)
    return raw


# ---------------------------------------------------------------------------
# the report (counts only)
# ---------------------------------------------------------------------------


def product_file_sha256() -> str:
    """The sha256 of the bytes of the product module file this process imported (through its ``__file__``)."""
    return hashlib.sha256(Path(_product().__file__).read_bytes()).hexdigest()


def build_report(cases_path: str | Path, raw: Mapping[str, Any]) -> dict[str, Any]:
    """The counts-only report of a :func:`measure` value; checked by ``check_counts_only``."""
    g = _product()
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")
    types = schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])
    target = next((c for c in cases if str(c["id"]) == TARGET_ID), None)

    day = limit_group_rg2_probe.day_window(raw.get("day_window_hours"))
    product_info = {"file": PRODUCT_FILE, "sha256": product_file_sha256(),
                    "window_minutes": _whole_minutes(g.lead_window()), "probe_day_minutes": _whole_minutes(day)}

    uploads = {k: raw.get(k) for k in KINDS}
    ran = all(uploads[k] is not None for k in KINDS)

    views: dict[str, dict[str, list | None]] = {v: {} for v in VIEWS}
    rows: dict[str, Any] = {}
    for k in KINDS:
        if uploads[k] is None:
            for v in VIEWS:
                views[v][k] = None
            rows[k] = None
            continue
        today = list(uploads[k].get("episodes") or [])
        product = product_view(today)
        probe = probe_view(today, types, day)
        views[VIEW_TODAY][k] = today
        views[VIEW_PROBE][k] = probe["view"]
        views[VIEW_PRODUCT][k] = product["view"]
        rows[k] = row_counts(today, product, probe, g.ANCHOR_DETECTOR)

    # the three scores, each kind on its own upload
    results: dict[str, dict[str, Any] | None] = {v: None for v in VIEWS}
    if ran:
        errors = run._case_errors(cases, set(raw.get("channel_keys") or []), raw.get("injection") or {})
        spans = {k: (uploads[k]["meta"]["file_start"], uploads[k]["meta"]["file_end"]) for k in KINDS}
        for v in VIEWS:
            results[v] = limit_group_probe.score_view(cases, types, views[v], spans, errors)
    entries = {v: ({c["id"]: c for c in results[v]["cases"]} if results[v] is not None else {}) for v in VIEWS}

    compare: dict[str, Any] = {"product_vs_today": None, "product_vs_probe": None}
    if results[VIEW_TODAY] is not None and results[VIEW_PRODUCT] is not None:
        c = leave_one_out.compare(results[VIEW_TODAY], results[VIEW_PRODUCT])
        compare["product_vs_today"] = {"gained": sorted(c["gained"]), "lost": sorted(c["lost"])}
    if results[VIEW_PROBE] is not None and results[VIEW_PRODUCT] is not None:
        compare["product_vs_probe"] = {"differs": sorted(
            str(cid) for cid in entries[VIEW_PRODUCT]
            if (entries[VIEW_PROBE].get(cid) or {}).get("result") != entries[VIEW_PRODUCT][cid]["result"])}

    r01: dict[str, Any] = {"in_set": target is not None, "views": {}}
    for v in VIEWS:
        result, reason, matched, _ = limit_group_probe._case_view(entries[v].get(TARGET_ID))
        r01["views"][v] = {"result": result, "reason": reason, "matched": matched}

    case_entries = []
    for case in cases:
        cid = str(case["id"])
        case_views = {}
        for v in VIEWS:
            result, reason, matched, by_source = limit_group_probe._case_view(entries[v].get(cid))
            case_views[v] = {"result": result, "reason": reason, "matched": matched, "by_source": by_source}
        case_entries.append({"id": cid, "kind": str(case["kind"]), "expected": str(case["expected"]["episodes"]),
                             "views": case_views})

    report: dict[str, Any] = {
        "rule": RULE,
        "set_version": doc["set_version"],
        "cases_sha256": schema.file_sha256(cases_path),
        "commit": run._git("rev-parse", "HEAD"),
        "product": product_info,
        "verdict": None,
        "target": TARGET_ID,
        "views": list(VIEWS),
        "scores": {v: (None if results[v] is None else {"passed": int(results[v]["total"]["passed"]),
                                                        "cases": int(results[v]["total"]["cases"])})
                   for v in VIEWS},
        "compare": compare,
        "rows": rows,
        "r01": r01,
        "cases": case_entries,
    }
    report["verdict"] = verdict_of(ran=ran, target_in_set=target is not None,
                                   probe_day_minutes=product_info["probe_day_minutes"],
                                   window_minutes=product_info["window_minutes"], rows=rows, compare=compare,
                                   r01_product=r01["views"][VIEW_PRODUCT]["result"])
    limit_group_rg2_probe.check_counts_only(report)
    return report


# ---------------------------------------------------------------------------
# printed lines
# ---------------------------------------------------------------------------


_ids = limit_group_rg2_probe._ids
_flat = limit_group_rg2_probe._flat
_fields = limit_group_rg2_probe._fields
_score_text = limit_group_rg2_probe._score_text


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line, then one ``rows`` line per upload, one ``r01`` line per view and one ``case`` line per
    case."""
    head = (f"limit group product: verdict={report['verdict']} rule={report['rule']} target={report['target']}")
    for v in VIEWS:
        head += f" {v}={_score_text(report['scores'][v])}"
    vs_today = report["compare"]["product_vs_today"]
    vs_probe = report["compare"]["product_vs_probe"]
    head += f" product_vs_today_gained={_ids(None if vs_today is None else vs_today['gained'])}"
    head += f" product_vs_today_lost={_ids(None if vs_today is None else vs_today['lost'])}"
    head += f" product_vs_probe_differs={_ids(None if vs_probe is None else vs_probe['differs'])}"
    head += f" product_sha256={report['product']['sha256']}"
    lines = [head]
    for kind in KINDS:
        lines.append(f"rows {kind} {_fields(report['rows'].get(kind))}")
    r01 = report["r01"]
    for v in VIEWS:
        lines.append(f"r01 {v} in_set={r01['in_set']} {_fields(r01['views'][v])}")
    for c in report["cases"]:
        lines.append(f"case {c['id']} kind={c['kind']} expected={c['expected']} "
                     + " ".join(f"{v}={_flat(c['views'][v])}" for v in VIEWS))
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--cases", type=Path, default=schema.CASES_PATH, help="cases.json (default: the set)")
    parser.add_argument("--out-dir", type=Path, required=True, help="directory outside the repository")
    args = parser.parse_args(argv)

    tenant = os.environ.get(run.TENANT_ENV, "").strip()
    if not tenant or not Path(tenant).is_file():
        print(run.BLOCKED_TENANT)
        return run.EXIT_BLOCKED
    if os.environ.get(run.FORCE_OFF_ENV, "").strip():
        print(f"blocked: {run.FORCE_OFF_ENV} is set; this run measures the alerting switch as merged")
        return run.EXIT_BLOCKED
    try:
        out_dir = run.refuse_inside_repository(args.out_dir, "the limit group product report")
        work = run.refuse_inside_repository(out_dir / WORK_DIR_NAME, "the raw file")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    out_dir.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    raw = measure(tenant, args.cases)
    (work / RAW_FILE).write_text(json.dumps(raw, indent=1, ensure_ascii=False, default=str) + "\n",
                                 encoding="utf-8")
    report = build_report(args.cases, raw)
    limit_group_rg2_probe.check_counts_only(report)
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    for kind, why in sorted((raw.get("errors") or {}).items()):
        print(f"error {kind}: {why}")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
