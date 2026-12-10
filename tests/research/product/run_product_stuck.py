"""``stuck_tolerant`` on the RR-1 harness through the product path (ADR-030 §9.2, §6; PR-12).

Run::

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.product.run_product_stuck \\
        --out tests/research/results/product_stuck.json [--only <family>[:<variant>]] ...

One ``SiteRunDetector(["stuck_tolerant"])`` is prepared once on the clean
tenant year (upload with ``persist_db``, inventory, PR-6 trigger, then
``calibrate_site_detectors`` on the 13 calibration weeks, frozen). Then, one
after another, RR-1's ``evaluate()`` runs for

* ``temperature_stuck`` and ``humidity_stuck`` (every variant, RR-1's
  ``faults.FAMILIES``), and
* ``channel_stuck`` (``product_faults.PRODUCT_FAMILIES``, filled from the
  scratch ``site_detectors`` rows of ``stuck_tolerant``).

``evaluate()`` is RR-1's function, unchanged. For ``channel_stuck`` its module
names ``FAMILIES``, ``schedule_events`` and ``inject`` are pointed at the
product registry and wrappers for the duration of that one call
(``product_evaluate``); no file of ``tests/research/injection/`` is edited.

Every ``alerts`` call brings ``raw_readings`` to the frame by **row
replacement** (``SiteRunDetector.replace_rows``), shown equal to a full
re-upload by ``test_row_replacement_equals_full_reupload``.

Output: the JSON at ``--out`` and, for a full run (no ``--only``), a Markdown
report beside it (same stem, ``.md``). Both hold counts, rates, week numbers,
settings and multiples of a noise floor only: never a reading value or a row
of the tenant file.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import subprocess
import sys
import time
from collections.abc import Iterator, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from tests.research.injection import detector_api
from tests.research.injection.faults import FAMILIES
from tests.research.injection.metrics import Alert, budget
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
from tests.research.product import product_faults as pf
from tests.research.product.site_run_detector import STUCK_DETECTOR_ID, SiteRunDetector

REPO_ROOT = Path(__file__).resolve().parents[3]
BASELINE_JSON = REPO_ROOT / "tests" / "research" / "results" / "baseline_rules.json"
TENANT_ENV = "PASS1_TENANT_CSV"

RR1_FAMILIES: tuple[str, ...] = ("temperature_stuck", "humidity_stuck")
ALL_FAMILIES: tuple[str, ...] = (*RR1_FAMILIES, pf.CHANNEL_STUCK)
INJECTION_SEED = 0
SPLITS_SHOWN: tuple[str, ...] = ("test", "calibration")
RULES_KEYS: tuple[str, ...] = (
    "events", "hits", "clean_coincidence", "recall", "clean_coincidence_rate",
    "recall_wilson95", "clean_coincidence_wilson95", "median_delay_minutes",
)
EXIT_BLOCKED = 3
DETECTED_RULE = (
    "found = more hits than clean coincidences on the test weeks, and the lower Wilson 95 % bound "
    "of the test recall above the test clean coincidence rate; otherwise not found"
)


# ---------------------------------------------------------------------------
# Selection (--only)
# ---------------------------------------------------------------------------


def parse_only(items: Sequence[str]) -> list[tuple[str, str | None]]:
    """``family`` or ``family:variant`` -> ``(family, variant | None)``; RR-1 variants are checked.

    ``channel_stuck`` variants exist only after ``prepare`` (their channels come
    from the scratch database); ``resolve_selection`` checks them then.
    """
    out: list[tuple[str, str | None]] = []
    for item in items:
        family, sep, variant = item.partition(":")
        if family not in ALL_FAMILIES:
            raise ValueError(f"--only {item!r}: family must be one of {ALL_FAMILIES}")
        if sep and not variant:
            raise ValueError(f"--only {item!r}: empty variant")
        if family in RR1_FAMILIES and variant and variant not in FAMILIES[family]:
            raise ValueError(f"--only {item!r}: unknown variant; known: {sorted(FAMILIES[family])}")
        out.append((family, variant or None))
    return out


def resolve_selection(selection: Sequence[tuple[str, str | None]]) -> dict[str, list]:
    """Per family the items to pass to ``evaluate`` (family name or ``(family, variant)`` pairs)."""
    if not selection:
        return {f: [f] for f in ALL_FAMILIES}
    out: dict[str, list] = {}
    for family, variant in selection:
        items = out.setdefault(family, [])
        if variant is None:
            out[family] = [family]
            continue
        if family == pf.CHANNEL_STUCK:
            pf.product_fault_spec(family, variant)  # KeyError on an unknown channel_stuck variant
        if items != [family] and (family, variant) not in items:
            items.append((family, variant))
    return out


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def _product_registry() -> Iterator[None]:
    """Point ``detector_api``'s registry and wrappers at the product ones for one call."""
    saved = (detector_api.FAMILIES, detector_api.schedule_events, detector_api.inject)
    detector_api.FAMILIES = pf.PRODUCT_FAMILIES
    detector_api.schedule_events = pf.schedule_product_events
    detector_api.inject = pf.inject_product
    try:
        yield
    finally:
        detector_api.FAMILIES, detector_api.schedule_events, detector_api.inject = saved


def product_evaluate(detector, raw: pd.DataFrame, items: list, *, seed: int = INJECTION_SEED) -> dict:
    """RR-1's ``evaluate()`` over product family variants."""
    with _product_registry():
        return detector_api.evaluate(detector, raw, items, seed=seed)


def _rules_block(baseline: dict | None, family: str, variant: str) -> dict | None:
    if baseline is None or family not in RR1_FAMILIES:
        return None
    block = baseline["families"][family][variant]
    return {split: {k: block[split][k] for k in RULES_KEYS} for split in SPLITS_SHOWN}


def _spec_info(family: str, variant: str) -> dict:
    spec = FAMILIES[family][variant] if family in RR1_FAMILIES else pf.product_fault_spec(family, variant)
    info: dict[str, Any] = {"channel": spec.channel, "hold_hours": spec.duration / pd.Timedelta(hours=1)}
    if family in RR1_FAMILIES:
        info["jitter"] = {"sigma": float(spec.params.get("sigma", 0.0)), "unit": "channel unit (RR-1 spec)"}
    else:
        info["jitter"] = {"sigma_factor": float(spec.params["sigma_factor"]),
                          "unit": "multiple of the clean robust std of first differences"}
    return info


def detected(block: dict) -> bool:
    """A variant counts as found when its test-week recall clears the clean coincidence.

    Found: more hits than clean coincidences on the test weeks, and the lower
    Wilson bound of the recall above the clean coincidence rate. Fixed before
    the run; no setting is tuned toward it.
    """
    t = block["test"]
    if not t["events"]:
        return False
    return t["hits"] > t["clean_coincidence"] and t["recall_wilson95"][0] > (t["clean_coincidence_rate"] or 0.0)


def _budget_view(budget: dict) -> dict:
    out = {}
    for split, b in budget.items():
        stuck = b["per_detector"].get(STUCK_DETECTOR_ID) or {
            "weeks": b["total"]["weeks"], "median": 0.0, "p90": 0.0, "max": 0, "sum": 0,
        }
        out[split] = {k: stuck[k] for k in ("weeks", "median", "p90", "max", "sum")}
        out[split]["per_week"] = b["total"]["per_week"]
    return out


def channel_budget(clean_alerts: Sequence[Alert]) -> dict:
    """Clean-run episodes per week per channel (``metrics.budget`` with the channel as tag)."""
    tagged = [Alert(a.channel, a.timestamp, a.channel) for a in clean_alerts]
    out = {}
    for split, weeks in (*detector_api.SPLITS.items(),):
        per = budget(tagged, weeks)["per_detector"]
        out[split] = {ch: {k: v[k] for k in ("weeks", "median", "p90", "max", "sum")} for ch, v in per.items()}
    return out


def run(raw: pd.DataFrame, selection: Sequence[tuple[str, str | None]] = (), *,
        baseline: dict | None = None, seed: int = INJECTION_SEED) -> dict:
    """Prepare once, then ``evaluate`` per family, one after another."""
    started = time.monotonic()
    report: dict[str, Any] = {"detector": None, "seed": int(seed), "families": {}}
    budgets: list[dict] = []
    with SiteRunDetector([STUCK_DETECTOR_ID]) as det:
        t0 = time.monotonic()
        det.prepare(raw)
        prepare_seconds = time.monotonic() - t0
        rows = det.detector_rows(STUCK_DETECTOR_ID)
        pf.register_channel_stuck(rows)
        plan = resolve_selection(selection)
        report["detector"] = det.name
        report["bindings"] = det.bindings()
        report["selector"] = det.selector
        report["channel_stuck_channels"] = sorted({s.channel for s in pf.PRODUCT_FAMILIES[pf.CHANNEL_STUCK].values()})
        report["rr1_stuck_channels"] = sorted(pf.RR1_STUCK_CHANNELS)
        timings: dict[str, float] = {}
        report["budget_by_channel"] = channel_budget(det.alerts(raw))
        for family in ALL_FAMILIES:
            if family not in plan:
                continue
            t0 = time.monotonic()
            if family in RR1_FAMILIES:
                result = detector_api.evaluate(det, raw, plan[family], seed=seed)
            else:
                result = product_evaluate(det, raw, plan[family], seed=seed)
            timings[family] = round(time.monotonic() - t0, 1)
            budgets.append(result["budget"])
            for variant, block in result["families"].get(family, {}).items():
                block = dict(block)
                block.update(_spec_info(family, variant))
                block["rules"] = _rules_block(baseline, family, variant)
                block["detected_on_test_weeks"] = detected(block)
                report["families"].setdefault(family, {})[variant] = block
    if not budgets:
        raise ValueError("selection evaluated nothing")
    report["budget"] = _budget_view(budgets[0])
    report["budget_raw"] = budgets[0]
    report["clean_runs_identical"] = all(b == budgets[0] for b in budgets)
    report["jitter"] = jitter_summary(report["families"])
    report["run"] = {
        "replacement": "row replacement (SiteRunDetector.replace_rows), equal to a full re-upload "
                       "by test_row_replacement_equals_full_reupload",
        "prepare_seconds": round(prepare_seconds, 1),
        "evaluate_seconds": timings,
        "duration_seconds": round(time.monotonic() - started, 1),
    }
    return report


def jitter_summary(families: dict) -> dict:
    """Found / not found per family, channel, hold and jitter level (from ``detected``)."""
    found: list[dict] = []
    missed: list[dict] = []
    for family, variants in families.items():
        for variant, block in variants.items():
            entry = {"family": family, "variant": variant, "channel": block["channel"],
                     "hold_hours": block["hold_hours"], "jitter": block["jitter"],
                     "test_hits": block["test"]["hits"], "test_events": block["test"]["events"]}
            (found if block["detected_on_test_weeks"] else missed).append(entry)
    return {"rule": DETECTED_RULE, "found": found, "not_found": missed}


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.0f} %"


def _wilson(w: Sequence[float] | None) -> str:
    return "–" if w is None else f"[{100 * w[0]:.0f}, {100 * w[1]:.0f}] %"


def _cell(split_block: dict | None, kind: str) -> str:
    if split_block is None:
        return "not measured"
    if kind == "recall":
        return (f"{split_block['hits']}/{split_block['events']} = {_pct(split_block['recall'])} "
                f"{_wilson(split_block['recall_wilson95'])}")
    return (f"{split_block['clean_coincidence']}/{split_block['events']} = "
            f"{_pct(split_block['clean_coincidence_rate'])} {_wilson(split_block['clean_coincidence_wilson95'])}")


def _jitter_text(j: dict) -> str:
    if "sigma_factor" in j:
        return f"{j['sigma_factor']:g} × noise floor"
    return f"σ = {j['sigma']:g} (RR-1 spec)"


def _num(x: Any) -> str:
    if x is None:
        return "–"
    if isinstance(x, float) and math.isfinite(x):
        return f"{x:g}"
    return str(x)


def render_markdown(report: dict) -> str:
    meta = report["meta"]
    lines = [
        "# stuck_tolerant on the RR-1 harness through the product path (PR-12)",
        "",
        f"ADR-030 §9.2 and §6. Commit `{meta['commit']}` ({meta['commit_date']}), run started "
        f"{meta['run_started_utc']}, {meta['duration_seconds']:.0f} s. Injection seed {report['seed']}. "
        f"Tenant file sha256 `{meta['tenant_sha256'][:16]}…`, {meta['tenant_rows']} rows (not copied).",
        "",
        "Path: the clean year is uploaded with `run_cold_run_upload(persist_db=…)` into a scratch SQLite "
        "database outside the repository (inventory refresh and PR-6 upload trigger as in production), "
        f"then `calibrate_site_detectors` on the {len(CLEAN_WEEKS_CALIBRATION)} calibration weeks, frozen. "
        "Each fault frame reaches `raw_readings` by row replacement through the production persistence "
        "functions; the scope's episodes are deleted and `run_site_detectors(calibrate=False)` runs over "
        "the whole year. One alert per `site_detector_episodes` row of `stuck_tolerant` (any mode).",
        "",
        "Figures are counts and rates only. Recall and clean coincidence carry 95 % Wilson intervals. "
        "\"Rules\" are the figures of the same variant in `baseline_rules.json` (RR-2); `channel_stuck` "
        "has no rules figures (RR-2 did not inject it).",
        "",
        "## Bindings of stuck_tolerant (scratch inventory)",
        "",
        "| binding | channels | state | min_hours | tolerance (× noise floor) | dwell values | clean weeks used |",
        "|---|---|---|---|---|---|---|",
    ]
    for b in report["bindings"]:
        p = b["params"]
        lines.append(
            f"| {b['binding_key']} | {', '.join(b['channels']) or '–'} | {b['state']}"
            f"{' (' + b['state_reason'] + ')' if b['state_reason'] else ''} | {_num(p.get('min_hours'))} | "
            f"{_num(p.get('tolerance_factor'))} | {_num(p.get('dwell_values_count'))} | {_num(b['clean_weeks_used'])} |"
        )
    lines += ["", "Product selector `select_clean_weeks` (information only, not used for calibration):", "",
              "| channel | clean weeks it finds | of the 25 listed weeks overlapped |", "|---|---|---|"]
    for ch, s in report["selector"].items():
        lines.append(f"| {ch} | {s['selector_clean_weeks']} | {s['listed_weeks_overlapped']} |")

    b = report["budget"]
    lines += ["", "## Budget of stuck_tolerant on the clean run (episodes per week)", "",
              "| weeks | n | median | p90 | max | sum |", "|---|---|---|---|---|---|"]
    for split in ("test", "calibration"):
        lines.append(f"| {split} | {b[split]['weeks']} | {_num(b[split]['median'])} | {_num(b[split]['p90'])} | "
                     f"{_num(b[split]['max'])} | {_num(b[split]['sum'])} |")
    lines += ["", f"Test weeks: median {_num(b['test']['median'])}, p90 {_num(b['test']['p90'])}, "
                  f"max {_num(b['test']['max'])} episodes per week. The clean run gave the same alerts in every "
                  f"evaluate call: {report['clean_runs_identical']}."]
    lines += ["", "Per channel (episodes per week, test | calibration):", "",
              "| channel | test median | test p90 | test max | calibration median | calibration p90 | calibration max |",
              "|---|---|---|---|---|---|---|"]
    by_ch = report["budget_by_channel"]
    for ch in sorted(set(by_ch["test"]) | set(by_ch["calibration"])):
        t, c = by_ch["test"].get(ch, {}), by_ch["calibration"].get(ch, {})
        lines.append(f"| {ch} | {_num(t.get('median', 0.0))} | {_num(t.get('p90', 0.0))} | {_num(t.get('max', 0))} | "
                     f"{_num(c.get('median', 0.0))} | {_num(c.get('p90', 0.0))} | {_num(c.get('max', 0))} |")

    for family in ALL_FAMILIES:
        variants = report["families"].get(family)
        if not variants:
            continue
        lines += ["", f"## {family}", "",
                  "| variant | channel | hold | jitter | test recall | test clean coincidence | "
                  "calibration recall | calibration clean coincidence | rules test recall | "
                  "rules test clean coincidence | rules calibration recall | median delay (min, test) | found |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for variant, blk in variants.items():
            rules = blk["rules"] or {}
            lines.append(
                f"| {variant} | {blk['channel']} | {blk['hold_hours']:g} h | {_jitter_text(blk['jitter'])} | "
                f"{_cell(blk['test'], 'recall')} | {_cell(blk['test'], 'clean')} | "
                f"{_cell(blk['calibration'], 'recall')} | {_cell(blk['calibration'], 'clean')} | "
                f"{_cell(rules.get('test'), 'recall')} | {_cell(rules.get('test'), 'clean')} | "
                f"{_cell(rules.get('calibration'), 'recall')} | {_num(blk['test']['median_delay_minutes'])} | "
                f"{'yes' if blk['detected_on_test_weeks'] else 'no'} |"
            )

    j = report["jitter"]
    lines += ["", "## Jitter levels found and not found", "", f"Rule (fixed before the run): {j['rule']}", ""]
    lines.append("Found:" if j["found"] else "Found: none.")
    for e in j["found"]:
        lines.append(f"- {e['family']} `{e['variant']}` ({e['channel']}, {e['hold_hours']:g} h, "
                     f"{_jitter_text(e['jitter'])}): {e['test_hits']}/{e['test_events']} test events")
    lines += ["", "Not found:" if j["not_found"] else "Not found: none."]
    for e in j["not_found"]:
        lines.append(f"- {e['family']} `{e['variant']}` ({e['channel']}, {e['hold_hours']:g} h, "
                     f"{_jitter_text(e['jitter'])}): {e['test_hits']}/{e['test_events']} test events")
    lines += ["", "Nothing was tuned toward these figures: the calibration, the detector settings and the "
                  "fault specs are the ones fixed before the run.", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _meta(tenant: Path | None, raw: pd.DataFrame, selection: Sequence[str], started: str, seconds: float) -> dict:
    return {
        "commit": _git("rev-parse", "HEAD"),
        "commit_date": _git("show", "-s", "--format=%cI", "HEAD"),
        "tracked_changes_at_run": bool(_git("status", "--porcelain", "--untracked-files=no")),
        "run_started_utc": started,
        "selection": list(selection) if selection else "all",
        "tenant_rows": int(len(raw)),
        "tenant_sha256": file_sha256(tenant) if tenant is not None else None,
        "duration_seconds": round(seconds, 1),
        "calibration_weeks": list(CLEAN_WEEKS_CALIBRATION),
        "test_weeks": list(CLEAN_WEEKS_TEST),
    }


def main(argv: list[str] | None = None, *, frame: pd.DataFrame | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--only", action="append", default=[], metavar="FAMILY[:VARIANT]")
    args = parser.parse_args(argv)
    selection = parse_only(args.only)

    tenant: Path | None = None
    if frame is None:
        value = os.environ.get(TENANT_ENV, "")
        tenant = Path(value) if value else None
        if tenant is None or not tenant.is_file():
            print(f"blocked: {TENANT_ENV} is unset or names no file", file=sys.stderr)
            return EXIT_BLOCKED
        from tests.research.injection.corpus import read_raw_csv

        frame = read_raw_csv(tenant)
    baseline = json.loads(BASELINE_JSON.read_text()) if BASELINE_JSON.is_file() else None

    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    t0 = time.monotonic()
    report = run(frame, selection, baseline=baseline)
    report["meta"] = _meta(tenant, frame, args.only, started, time.monotonic() - t0)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    if not selection:
        md = args.out.with_suffix(".md")
        md.write_text(render_markdown(report), encoding="utf-8")
        print(f"wrote {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
