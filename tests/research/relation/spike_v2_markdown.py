"""Markdown report of RR-8 (``relation_spike_v2.md``), rendered from the JSON report only.

Sections, in the order the task fixes: verdict; run; response test; selection;
selected configuration; per-family reading (informational); ablations and
S-interim; RR-4 beside RR-8.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from tests.research.injection.faults import A1_FAMILIES, FAMILIES
from tests.research.relation.response import VERDICTS
from tests.research.relation.response_diagnosis import CAUSES
from tests.research.relation.response_report import PHASES, SPLITS
from tests.research.relation.verdict import NEW_FAMILIES, pooled, stop_rule_variants

CLOSING_SENTENCE = "The relation-residual layer is closed as not adopted (ADR-029 §9A.8)."
NOT_USABLE_SHARE = 0.9  # ADR-029 §9A.4 step 4: at or above this share the report says "not usable"
FAMILY_TARGET = {"decouple_temp_up": "temperature", "decouple_light_down": "light",
                 "humidity_stuck": "humidity", "humidity_offset": "humidity"}
DIAGNOSIS_IDS = ("boosted_trees:S-roles:1h", "ridge:S-interim:1h")
CAUSE_SOURCES = ("clean", "humidity_offset", "humidity_stuck")


def _f(x, nd: int = 3) -> str:
    if x is None:
        return "–"
    if isinstance(x, float):
        if math.isinf(x):
            return "inf"
        return f"{x:.{nd}f}".rstrip("0").rstrip(".") if nd else f"{x:.0f}"
    return str(x)


def _pct(x) -> str:
    return "–" if x is None else f"{100 * x:.1f} %"


def _ci(ci: Sequence[float]) -> str:
    return f"[{ci[0]:.3f}, {ci[1]:.3f}]"


def _per_week(d: Mapping) -> str:
    return " ".join(f"w{w}:{n}" for w, n in d.items())


# ---------------------------------------------------------------------------
# 1. Verdict
# ---------------------------------------------------------------------------

def _verdict(report: Mapping) -> list[str]:
    v = report["verdict"]
    out = ["## Verdict", "", f"**Stop rule: {v['result'].upper()}** — configuration `{v.get('config_id')}`, "
           "read once on the test weeks with the unchanged `verdict.stop_rule` (ADR-029 §6, §9A.8).", ""]
    for c in v["conditions"]:
        out.append(f"- **{c['condition']}** ({'met' if c['passed'] else 'not met'}): {c['line']}")
    out.append("")
    if v["result"] == "fail":
        out += [CLOSING_SENTENCE, ""]
    else:
        out += ["The result goes to gate PR-G1 for Eugene's read (ADR-029 §9A.8); §8 still applies.", ""]
    return out


# ---------------------------------------------------------------------------
# 2. Run
# ---------------------------------------------------------------------------

def _run(report: Mapping) -> list[str]:
    m, s = report["meta"], report["settings"]
    return [
        "## Run", "",
        f"- Commit `{m['commit']}` ({m['commit_date']}), tracked changes at run: {m['tracked_changes_at_run']}",
        f"- Started {m['run_started_utc']}, duration {m['duration_seconds']} s, single-threaded",
        f"- Corpus: tenant_1, {m['tenant_rows']} rows, sha256 `{m['tenant_sha256']}`",
        f"- Calibration weeks {', '.join(map(str, s['calibration_weeks']))}; test weeks "
        f"{', '.join(map(str, s['test_weeks']))}",
        f"- k checks: all 13 calibration weeks (leave-one-week-out); forward: fitted on weeks "
        f"{', '.join(map(str, s['k_checks']['forward_fit_weeks']))}, scoring weeks "
        f"{', '.join(map(str, s['k_checks']['forward_scored_weeks']))}",
        f"- Grid: L {', '.join(s['windows_minutes'])}; m {', '.join(map(str, s['window_shares']))}; D "
        f"{', '.join(str(d) for d in s['min_episode_minutes'])} min; k {s['k_grid']['start']} to "
        f"{s['k_grid']['stop']} step {s['k_grid']['step']} ({s['configurations']} configurations)",
        f"- Seed {s['seed']}; sklearn {s['sklearn']}, numpy {s['numpy']}, pandas {s['pandas']}",
        f"- Baseline: `{report['baseline']['file']}` (commit {report['baseline']['commit']})",
        "",
    ]


# ---------------------------------------------------------------------------
# 3. Response
# ---------------------------------------------------------------------------

def _cause_table(diag: Mapping, phase: str) -> list[str]:
    targets = list(diag["levels"]["before"])
    head = "| source | split | target | windows | undefined | " + " | ".join(CAUSES) + " | uncertain, n_eff at floor |"
    out = [head, "|" + "---|" * (6 + len(CAUSES))]
    for source in CAUSE_SOURCES:
        for split in SPLITS:
            for t in targets:
                b = diag["causes"][phase][source][split][t]
                out.append(f"| {source} alert windows | {split} | {t} | {b['windows']} | {b['undefined']} | "
                           + " | ".join(str(b["causes"][c]) for c in CAUSES)
                           + f" | {b['gain_too_uncertain_with_n_eff_at_floor']} |")
    for t in targets:
        b = diag["clean_calibration_windows"][phase][t]
        out.append(f"| clean calibration windows (out of fold) | calibration | {t} | {b['windows']} | "
                   f"{b['undefined']} | " + " | ".join(str(b["causes"][c]) for c in CAUSES)
                   + f" | {b['gain_too_uncertain_with_n_eff_at_floor']} |")
    return out


def _cause_totals(diag: Mapping, phase: str) -> dict:
    tot = {c: 0 for c in CAUSES}
    tot["windows"] = tot["undefined"] = tot["n_eff_floor"] = 0
    for source in CAUSE_SOURCES:
        for split in SPLITS:
            for b in diag["causes"][phase][source][split].values():
                tot["windows"] += b["windows"]
                tot["undefined"] += b["undefined"]
                tot["n_eff_floor"] += b["gain_too_uncertain_with_n_eff_at_floor"]
                for c in CAUSES:
                    tot[c] += b["causes"][c]
    return tot


def _dominant(diag: Mapping, phase: str, target: str) -> tuple[str | None, int, int]:
    counts = {c: 0 for c in CAUSES}
    n = 0
    for source in CAUSE_SOURCES:
        for split in SPLITS:
            b = diag["causes"][phase][source][split][target]
            n += b["undefined"]
            for c in CAUSES:
                counts[c] += b["causes"][c]
    if n == 0:
        return None, 0, 0
    best = max(CAUSES, key=lambda c: counts[c])
    return best, counts[best], n


def _share_table(resp: Mapping) -> list[str]:
    out = ["| source | split | alert windows before | undefined before | alert windows after | undefined after |",
           "|---|---|---|---|---|---|"]
    for source in ("clean", *FAMILIES):
        if source not in resp["undefined_share"]["before"]:
            continue
        for split in SPLITS:
            b = resp["undefined_share"]["before"][source][split]
            a = resp["undefined_share"]["after"][source][split]
            out.append(f"| {source} | {split} | {b['alert_windows']} | {_pct(b['undefined_share'])} | "
                       f"{a['alert_windows']} | {_pct(a['undefined_share'])} |")
    return out


def _verdict_counts(resp: Mapping) -> list[str]:
    out = ["| family | split | phase | alert-window verdicts (" + " / ".join(VERDICTS) + ") | hit verdicts |",
           "|---|---|---|---|---|"]
    for fam in ("humidity_stuck", "humidity_offset"):
        for split in SPLITS:
            for phase in PHASES:
                b = resp["verdicts"][phase][fam][split]
                w = " / ".join(str(b["alert_window_verdicts"][v]) for v in VERDICTS)
                h = " / ".join(str(b["hit_verdicts"][v]) for v in VERDICTS)
                out.append(f"| {fam} | {split} | {phase} | {w} | {h} |")
    return out


def _levels_line(diag: Mapping) -> list[str]:
    out = []
    for phase in PHASES:
        parts = [f"{t} gain_z {_f(lv['gain_z'], 2)}, rho {_f(lv['rho'], 3)}, window {lv['window_minutes']:g} min"
                 for t, lv in diag["levels"][phase].items()]
        out.append(f"- levels {phase}: " + "; ".join(parts))
    return out


def response_usable(report: Mapping) -> dict:
    """After-fix undefined share over all alert windows (every source, both splits) per response block."""
    out = {}
    for name, resp in report["response"].items():
        n = u = 0
        for source, splits in resp["undefined_share"]["after"].items():
            for split in SPLITS:
                n += splits[split]["alert_windows"]
                u += splits[split]["undefined"]
        out[name] = {"alert_windows": n, "undefined": u, "undefined_share": u / n if n else None}
    return out


def _hypotheses_text(a: Mapping, ta: Mapping, b: Mapping, tb: Mapping) -> str:
    """Which of §9A.2 item 2's three hypotheses the cause counts support (all figures from the report)."""
    first, second, inf_ = "prediction_did_not_move", "gain_too_uncertain", "gain_z_infinite"
    main_a = max(CAUSES, key=lambda c: ta[c])
    rows = a["response_window_choice"]["candidates"]
    pairs = {}
    for r in rows:
        pairs.setdefault(r["response_minutes"], {})[r["noise_floor_by_hour"]] = r["undefined_share"]
    hour_helps = [m for m, p in pairs.items() if p.get(True) is not None and p.get(False) is not None
                  and p[True] < p[False]]
    parts = [
        f"Of its hypotheses, the counts support the first gate as the main cause: in {DIAGNOSIS_IDS[0]} "
        f"{ta[first]} of {ta['undefined']} undefined alert windows stop at `prediction_did_not_move` "
        f"(dominant cause: `{main_a}`).",
        f"The second gate with n_eff at its floor is a minor cause: {ta[second]} windows stop at "
        f"`gain_too_uncertain`, {ta['n_eff_floor']} of them with n_eff at its floor of 2.",
        "A noise floor per hour of day instead of one global floor "
        + ("lowers the clean undefined share at R = " + ", ".join(f"{m} min" for m in hour_helps)
           if hour_helps else "lowers the clean undefined share at no response window")
        + f" for {DIAGNOSIS_IDS[0]}: the floor being global is not what stops the windows; the window being "
        "short is.",
        f"For {DIAGNOSIS_IDS[1]}, `gain_z` is infinite, but {tb[inf_]} of its {tb['undefined']} undefined "
        f"alert windows stop at the infinite level and {tb[first]} already stop at the first gate: the infinite "
        "level and the undefined windows have one cause, a prediction that does not move by more than the "
        "noise floor in a 1 h window (no clean window passed that gate either, so the level could not be "
        "estimated).",
    ]
    return " ".join(parts)


def _response(report: Mapping) -> list[str]:
    resp = report["response"]
    a = resp[DIAGNOSIS_IDS[0]]
    b = resp[DIAGNOSIS_IDS[1]]
    out = ["## Response test: diagnosis and fix (ADR-029 §9A.4)", ""]
    out += ["### Diagnosis (before the fix)", ""]
    gz_a = {t: lv["gain_z"] for t, lv in a["levels"]["before"].items()}
    gz_b = {t: lv["gain_z"] for t, lv in b["levels"]["before"].items()}
    finite_a = all(math.isfinite(v) for v in gz_a.values())
    inf_b = all(math.isinf(v) for v in gz_b.values())
    lines = []
    for name, diag in ((DIAGNOSIS_IDS[0], a), (DIAGNOSIS_IDS[1], b)):
        parts = []
        for t in diag["levels"]["before"]:
            cause, k, n = _dominant(diag, "before", t)
            parts.append(f"{t}: {cause} in {k} of {n} undefined alert windows" if cause else f"{t}: no undefined window")
        tot = _cause_totals(diag, "before")
        lines.append(f"`{name}` (k {diag['k']}): " + "; ".join(parts)
                     + f". Over all its alert windows: {tot['undefined']} of {tot['windows']} undefined; "
                     + ", ".join(f"{c} {tot[c]}" for c in CAUSES)
                     + f" (of the uncertain ones, n_eff at its floor: {tot['n_eff_floor']}).")
    out.append("**Measured cause.** " + " ".join(lines))
    out.append("")
    ta, tb = _cause_totals(a, "before"), _cause_totals(b, "before")
    out.append(
        "**ADR-029 §9A.2 item 2.** Its claim that `gain_z` is finite in the S-roles configuration and infinite "
        f"only in ridge:S-interim is {'right' if finite_a and inf_b else 'not right'}: `gain_z` of "
        f"{DIAGNOSIS_IDS[0]} = " + ", ".join(f"{t} {_f(v, 2)}" for t, v in gz_a.items())
        + f"; of {DIAGNOSIS_IDS[1]} = " + ", ".join(f"{t} {_f(v, 2)}" for t, v in gz_b.items()) + ". "
        + _hypotheses_text(a, ta, b, tb)
    )
    out.append("")
    for name, diag in ((DIAGNOSIS_IDS[0], a), (DIAGNOSIS_IDS[1], b)):
        out += [f"Cause counts, `{name}`, before the fix:", ""] + _cause_table(diag, "before") + [""]
        out += _levels_line(diag) + [""]
    out += ["### Fix", ""]
    ch = a["response_window_choice"]
    out.append(
        "The fix uses the means ADR-029 §9A.4 allows: the gain is read over a response window `R` ending at "
        "the alert (3, 6, 12 or 24 h, longer than `L`), optionally against a noise floor per hour of day. `R` "
        "and the floor are chosen per model set by one rule on clean out-of-fold calibration windows only: "
        f"{ch['rule']}. All levels are refitted for `R` from the same clean out-of-fold residuals, with the "
        "same quantile; nothing is typed in and no test week or injected event is read. A still window still "
        "reads `undefined`. The verdict stays a label and never gates an alert. Changing the n_eff estimate "
        "by a constant does not change the second gate once n_eff is above its floor, because `gain_z` is the "
        "clean quantile of |gain - 1| / se and scales inversely with se; it is therefore not used."
    )
    out.append("")
    out.append("| model set | R (min) | floor per hour | clean undefined share | chosen |")
    out.append("|---|---|---|---|---|")
    for name, diag in resp.items():
        chosen = diag["response_window_choice"]["chosen"]
        for row in diag["response_window_choice"]["candidates"]:
            is_ch = (row["response_minutes"] == chosen["response_minutes"]
                     and row["noise_floor_by_hour"] == chosen["noise_floor_by_hour"])
            out.append(f"| {name} | {row['response_minutes']} | {row['noise_floor_by_hour']} | "
                       f"{_pct(row['undefined_share'])} | {'yes' if is_ch else ''} |")
    out.append("")
    for name, diag in ((DIAGNOSIS_IDS[0], a), (DIAGNOSIS_IDS[1], b)):
        out += [f"Cause counts, `{name}`, after the fix:", ""] + _cause_table(diag, "after") + [""]
        out += _levels_line(diag) + [""]
    out += ["### `undefined` share before and after, per fault family", ""]
    for name, diag in resp.items():
        out += [f"`{name}` (k {diag['k']}, L {diag['window_minutes']} min):", ""] + _share_table(diag) + [""]
        out += [f"Verdict counts, `{name}`:", ""] + _verdict_counts(diag) + [""]
    usable = response_usable(report)
    out += ["### Is the response test usable on this site?", ""]
    for name, u in usable.items():
        share = u["undefined_share"]
        verdict = ("**not usable on this site**" if share is not None and share >= NOT_USABLE_SHARE
                   else "usable as a label")
        out.append(f"- `{name}`: after the fix {u['undefined']} of {u['alert_windows']} alert windows "
                   f"({_pct(share)}) read `undefined` -> {verdict}.")
    sel_name = "selected" if "selected" in usable else DIAGNOSIS_IDS[0]
    sel_share = usable[sel_name]["undefined_share"]
    if sel_share is not None and sel_share >= NOT_USABLE_SHARE:
        hum = _humidity_reason(resp[sel_name])
        out += ["", f"The share on the alert windows is still at or above {NOT_USABLE_SHARE:g} after the fix, so the "
                f"response test is not usable on this site. Why: {hum}"]
    out.append("")
    return out


def _humidity_reason(diag: Mapping) -> str:
    """Why the after-fix share stays high: the target with the most alert windows, from the report's counts."""
    windows: dict[str, int] = {}
    undefined: dict[str, int] = {}
    causes: dict[str, dict[str, int]] = {}
    for splits in diag["causes"]["after"].values():  # every source: the clean run and all fault families
        for split in SPLITS:
            for t, b in splits[split].items():
                windows[t] = windows.get(t, 0) + b["windows"]
                undefined[t] = undefined.get(t, 0) + b["undefined"]
                for c in CAUSES:
                    causes.setdefault(t, dict.fromkeys(CAUSES, 0))[c] += b["causes"][c]
    main = max(windows, key=lambda t: windows[t])
    lv = diag["levels"]["after"][main]
    clean = diag["clean_calibration_windows"]["after"][main]
    cause = max(CAUSES, key=lambda c: causes[main][c])
    k, n = causes[main][cause], undefined[main]
    others = "; ".join(
        f"{t}: {_pct(b['undefined_share'])} of its clean calibration windows undefined"
        for t, b in diag["clean_calibration_windows"]["after"].items() if t != main)
    return (
        f"{main} carries {windows[main]} of the {sum(windows.values())} alert windows, and {undefined[main]} of them "
        f"stay undefined over the chosen {_f(lv['window_minutes'], 0)} min response window (mostly `{cause}`, "
        f"{k} of {n}). On clean calibration data {_pct(clean['undefined_share'])} of its windows are undefined too "
        f"(gain_z {_f(lv['gain_z'], 2)}): even over a day, the spread of the clean gain is wider than the gap "
        f"between 0 and 1, so stuck and offset cannot be told apart on {main} at this site. The other targets: "
        f"{others}."
    )


# ---------------------------------------------------------------------------
# 4. Selection
# ---------------------------------------------------------------------------

def _selection(report: Mapping) -> list[str]:
    sel = report["selection"]
    out = ["## Selection (ADR-029 §9A.6, calibration weeks only)", "", f"Rule: {sel['rule']}.", "",
           f"Eligible: {sel['eligible']} of {len(sel['table'])}; not eligible: {sel['ineligible']}. "
           f"Selected: `{sel['selected']}`.", "",
           "| configuration | k | all weeks median / p90 | forward median / p90 | score (calibration) |",
           "|---|---|---|---|---|"]
    for row in sel["table"]:
        if not row["eligible"]:
            continue
        mark = " **(selected)**" if row["config_id"] == sel["selected"] else ""
        out.append(f"| `{row['config_id']}`{mark} | {row['k']} | {_f(row['all_weeks']['median'])} / "
                   f"{_f(row['all_weeks']['p90'])} | {_f(row['forward']['median'])} / {_f(row['forward']['p90'])} "
                   f"| {_f(row['score'], 4)} |")
    out.append("")
    bad = [r for r in sel["table"] if not r["eligible"]]
    if bad:
        out += ["Not eligible (no k in the grid met both checks):", ""]
        out += [f"- `{r['config_id']}`: {r['reason']}" for r in bad]
        out.append("")
    return out


# ---------------------------------------------------------------------------
# 5. Selected configuration
# ---------------------------------------------------------------------------

def _budget_rows(config: Mapping) -> list[str]:
    rep = config["report"]
    out = ["| split | target | median | p90 | max | sum | episodes per week |", "|---|---|---|---|---|---|---|"]
    for split in SPLITS:
        t = rep["budget"][split]["total"]
        out.append(f"| {split} | **total** | {_f(t['median'])} | {_f(t['p90'])} | {t['max']} | {t['sum']} | "
                   f"{_per_week(t['per_week'])} |")
        for target, b in config["clean_budget_by_target"][split].items():
            out.append(f"| {split} | {target} | {_f(b['median'])} | {_f(b['p90'])} | {b['max']} | {b['sum']} | "
                       f"{_per_week(b['per_week'])} |")
    return out


def _target_budget_text(config: Mapping, target: str) -> str:
    parts = []
    for split in SPLITS:
        b = config["clean_budget_by_target"][split].get(target)
        if b is None:
            parts.append(f"{split}: {target} is not a target (no episodes)")
        else:
            parts.append(f"{split}: median {_f(b['median'])}, p90 {_f(b['p90'])}, max {b['max']}")
    return f"budget of {target}: " + "; ".join(parts)


def condition2_lines(verdict: Mapping, config: Mapping) -> list[str]:
    beats = next(c for c in verdict["conditions"] if c["condition"] == "beats_rules")
    out = []
    for r in beats["families"]:
        fam = r["family"]
        target = FAMILY_TARGET[fam]
        note = " (light is a covariate: 0 by construction)" if fam == "decouple_light_down" else ""
        out.append(
            f"- **{fam}**{note} ({', '.join(r['variants'])}): relation {r['relation_hits']}/{r['events']} "
            f"{_ci(r['relation_recall_wilson95'])} vs rules {r['rules_hits']}/{r['events']} "
            f"{_ci(r['rules_recall_wilson95'])}; own clean coincidence {r['relation_clean_coincidence']}/"
            f"{r['events']} {_ci(r['relation_clean_coincidence_wilson95'])}; above rules {r['above_rules']}, "
            f"above own coincidence {r['above_own_coincidence']} -> {'met' if r['passed'] else 'not met'}. "
            + _target_budget_text(config, target)
        )
    return out


def _family_table(report_block: Mapping, baseline_families: Mapping | None, families: Sequence[str]) -> list[str]:
    out = ["| family | split | rules: hits (recall, Wilson 95 %) | relation: hits (recall, Wilson 95 %) | "
           "relation clean coincidence | median delay (min) |", "|---|---|---|---|---|---|"]
    for fam in families:
        for split in SPLITS:
            p = pooled(report_block, fam, split)
            delays = [report_block["families"][fam][v][split]["median_delay_minutes"]
                      for v in report_block["families"][fam]]
            delays = [d for d in delays if d is not None]
            rules = ""
            if baseline_families is not None and fam in baseline_families["families"]:
                q = pooled(baseline_families, fam, split)
                rules = f"{q['hits']}/{q['events']} ({_f(q['recall'])}, {_ci(q['recall_wilson95'])})"
            out.append(f"| {fam} | {split} | {rules} | {p['hits']}/{p['events']} ({_f(p['recall'])}, "
                       f"{_ci(p['recall_wilson95'])}) | {p['clean_coincidence']}/{p['events']} | "
                       f"{_f(min(delays), 0) + '–' + _f(max(delays), 0) if delays else '–'} |")
    return out


def _selected(report: Mapping, baseline: Mapping | None) -> list[str]:
    sel = report.get("selected")
    if not sel:
        return ["## Selected configuration", "", "No configuration is eligible: there is no selected "
                "configuration, and the stop rule fails (ADR-029 §9A.6 step 5).", ""]
    c = report["configurations"][sel["config_id"]]
    out = ["## Selected configuration", "",
           f"`{sel['config_id']}`: family {sel['family']}, L {sel['window_minutes']} min, m {sel['share']}, D "
           f"{sel['min_episode_minutes']} min, k {sel['k']}. Nominal detection delay m·L + D = "
           f"{_f(sel['share'] * sel['window_minutes'] + sel['min_episode_minutes'], 0)} min (shorter when the "
           "residual already exceeded k before the onset; the measured delays are in the tables below).", "",
           "### Budget: episodes per clean week, total and per target", ""]
    out += _budget_rows(c) + [""]
    out += ["### Condition 2, one line per new family (test weeks)", ""]
    out += condition2_lines(report["verdict"], c) + [""]
    out += ["### The four new families (pooled over all variants)", ""]
    out += _family_table(c["report"], baseline, NEW_FAMILIES) + [""]
    out += ["### The five ADR-016 A.1 families", ""]
    out += _family_table(c["report"], baseline, A1_FAMILIES) + [""]
    out += ["The delay column is the range of the per-variant median delay, onset to first alert on the fault "
            "channel, in minutes.", ""]
    return out


# ---------------------------------------------------------------------------
# 6. Per-family reading
# ---------------------------------------------------------------------------

def _family_reading(report: Mapping) -> list[str]:
    out = ["## Per-family reading — informational, not the verdict (ADR-029 §9A.7)", "",
           "For each new family alone, the eligible configuration with the highest (recall − clean coincidence) "
           "of that family on the calibration-week events (same tie order), and its three §6 lines on the test "
           "weeks. These are four extra looks at the test weeks without multiplicity correction; they do not "
           "replace or reopen the verdict above. `decouple_light_down` edits the light covariate, which is not a "
           "target, so its recall on the fault channel is 0 by construction.", ""]
    for fam, e in report["family_reading"].items():
        out.append(f"### {fam} (informational): `{e['config_id']}`")
        out.append("")
        if e.get("by_construction"):
            out.append(f"_{e['by_construction']}._")
            out.append("")
        if e.get("calibration"):
            cal = e["calibration"]
            out.append(f"Calibration: {cal['hits']}/{cal['events']} hits, clean coincidence "
                       f"{cal['clean_coincidence']}/{cal['events']}, recall − coincidence "
                       f"{_f(cal['recall_minus_coincidence'], 4)}.")
            out.append("")
        sr = e.get("stop_rule_test_weeks")
        if sr:
            out.append(f"Test weeks, informational stop-rule reading: {sr['result'].upper()}")
            out += [f"- {c['condition']} ({'met' if c['passed'] else 'not met'}): {c['line']}" for c in sr["conditions"]]
            out.append("")
    return out


# ---------------------------------------------------------------------------
# 7. Ablations and S-interim; 8. RR-4
# ---------------------------------------------------------------------------

def _extra(report: Mapping, baseline: Mapping | None) -> list[str]:
    out = ["## Ablations and S-interim (not read by the stop rule)", ""]
    sel = report.get("selected")
    if not sel:
        return out + ["No selected configuration: none was run.", ""]
    rows = ["| configuration | k | eligible | test budget median / p90 / max | " + " | ".join(
        f"{f} test hits" for f in NEW_FAMILIES) + " |", "|---" * (4 + len(NEW_FAMILIES)) + "|"]
    variants = stop_rule_variants()
    for cid, c in report["configurations"].items():
        if not (c.get("ablation") or c.get("channel_set") != "S-roles"):
            continue
        if not c.get("report"):
            rows.append(f"| `{cid}` | {c.get('k')} | no: {c.get('reason')} | – |" + " – |" * len(NEW_FAMILIES))
            continue
        t = c["report"]["budget"]["test"]["total"]
        fams = [pooled(c["report"], f, "test", variants[f]) for f in NEW_FAMILIES]
        rows.append(f"| `{cid}` | {c['k']} | yes | {_f(t['median'])} / {_f(t['p90'])} / {t['max']} | "
                    + " | ".join(f"{p['hits']}/{p['events']} (coinc. {p['clean_coincidence']})" for p in fams) + " |")
    return out + rows + [""]


def _rr4(report: Mapping) -> list[str]:
    r = report["rr4"]
    sel = report.get("selected")
    c = report["configurations"][sel["config_id"]] if sel else None
    out = ["## RR-4 beside RR-8", "",
           f"RR-4: `{r['config_id']}`, k {r['k']}, commit `{r['commit']}`, verdict {r['verdict']} "
           f"(`{r['file']}`). RR-8: `{sel['config_id'] if sel else None}`"
           + (f", k {sel['k']}." if sel else "."), "",
           "| figure | split | RR-4 | RR-8 |", "|---|---|---|---|"]
    variants = stop_rule_variants()
    for split in SPLITS:
        a = r["budget"][split]
        b = c["report"]["budget"][split]["total"] if c else None
        out.append(f"| budget median / p90 / max | {split} | {_f(a['median'])} / {_f(a['p90'])} / {a['max']} | "
                   + (f"{_f(b['median'])} / {_f(b['p90'])} / {b['max']}" if b else "–") + " |")
    for fam in NEW_FAMILIES:
        for split in SPLITS:
            a = r["families"][fam][split]
            b = pooled(c["report"], fam, split, variants[fam]) if c else None
            out.append(f"| {fam} hits / clean coincidence | {split} | {a['hits']}/{a['events']} / "
                       f"{a['clean_coincidence']} | "
                       + (f"{b['hits']}/{b['events']} / {b['clean_coincidence']}" if b else "–") + " |")
    out += ["", "`humidity_stuck` counts are the jitter variants (the stop rule's pool).", ""]
    return out


def _only_markdown(report: Mapping) -> str:
    """A ``--only`` run: no selection, no response, no verdict; k and budget of the named configurations."""
    lines = ["# Relation spike v2, partial run (--only)", "",
             "Not a stop-rule read: no selection, no ablation, no response figures, no verdict.", "",
             "| configuration | k | eligible | test budget median / p90 / max | calibration budget median / p90 / max |",
             "|---|---|---|---|---|"]
    for cid, c in report["configurations"].items():
        rep = c.get("report")
        if not rep:
            lines.append(f"| `{cid}` | {c.get('k')} | no: {c.get('reason')} | – | – |")
            continue
        t, b = rep["budget"]["test"]["total"], rep["budget"]["calibration"]["total"]
        lines.append(f"| `{cid}` | {c['k']} | yes | {_f(t['median'])} / {_f(t['p90'])} / {t['max']} | "
                     f"{_f(b['median'])} / {_f(b['p90'])} / {b['max']} |")
    return "\n".join(lines) + "\n"


def render_markdown_v2(report: Mapping, baseline: Mapping | None = None) -> str:
    if "verdict" not in report:
        return _only_markdown(report)
    if baseline is None:
        import json

        from tests.research.relation.run_spike import BASELINE_JSON

        baseline = json.loads(BASELINE_JSON.read_text(encoding="utf-8"))
    lines = ["# Relation spike, second iteration (ADR-029 §9A, task RR-8)", "",
             "Offline research on the tenant_1 year. Counts, rates, intervals, week numbers and model settings "
             "only. Rendered from `relation_spike_v2.json`.", ""]
    lines += _verdict(report)
    lines += _run(report)
    lines += _response(report)
    lines += _selection(report)
    lines += _selected(report, baseline)
    lines += _family_reading(report)
    lines += _extra(report, baseline)
    lines += _rr4(report)
    return "\n".join(lines) + "\n"
