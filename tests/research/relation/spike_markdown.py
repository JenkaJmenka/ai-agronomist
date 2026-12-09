"""Markdown report of the relation spike (RR-4). Reads the JSON report and the committed baseline only."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.injection.faults import A1_FAMILIES
from tests.research.relation.response import VERDICTS
from tests.research.relation.verdict import NEW_FAMILIES, pooled, stop_rule_variants

BASELINE_JSON = Path(__file__).resolve().parents[1] / "results" / "baseline_rules.json"
SPLITS = ("test", "calibration")


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.0f} %"


def _ci(interval: Sequence[float]) -> str:
    return f"{100 * interval[0]:.0f}–{100 * interval[1]:.0f} %"


def _num(x: Any) -> str:
    if x is None:
        return "—"
    if isinstance(x, float):
        return f"{x:g}"
    return str(x)


def _hits(s: Mapping) -> str:
    return f"{s['hits']}/{s['events']} ({_pct(s['recall'])}, {_ci(s['recall_wilson95'])})"


def _clean(s: Mapping) -> str:
    return (f"{s['clean_coincidence']}/{s['events']} ({_pct(s['clean_coincidence_rate'])}, "
            f"{_ci(s['clean_coincidence_wilson95'])})")


def _budget_triplet(total: Mapping) -> str:
    return f"{_num(total.get('median'))} / {_num(total.get('p90'))} / {_num(total.get('max'))}"


def _load_baseline() -> dict | None:
    if BASELINE_JSON.is_file():
        return json.loads(BASELINE_JSON.read_text(encoding="utf-8"))
    return None


def _side_by_side(family: str, rules: Mapping | None, rel: Mapping) -> list[str]:
    lines = [
        f"#### {family}",
        "",
        "| variant | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits "
        "(recall, Wilson 95 %) | relation: clean coincidence | relation any-channel hits / clean | median "
        "delay min (rules / relation) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for split in SPLITS:
        for variant, block in rel["families"][family].items():
            r = block[split]
            b = rules["families"][family][variant][split] if rules else None
            lines.append(
                f"| {variant} | {split} | {_hits(b) if b else '—'} | {_clean(b) if b else '—'} | {_hits(r)} "
                f"| {_clean(r)} | {r['any_channel_hits']} / {r['clean_any_channel_coincidence']} "
                f"| {_num(b['median_delay_minutes']) if b else '—'} / {_num(r['median_delay_minutes'])} |"
            )
    lines.append("")
    return lines


def _verdict_lines(report: Mapping) -> list[str]:
    v = report.get("verdict")
    lines = ["## Verdict (ADR-029 §6)", ""]
    if not v:
        lines += ["No verdict: this run covers only " + ", ".join(report.get("only", [])) +
                  " (`--only`); selection, ablations and the stop rule need the full run.", ""]
        return lines
    lines.append(f"**Stop rule: {v['result'].upper()}** — configuration `{v.get('config_id')}`, read on the test "
                 "weeks; k, family and L fixed on the calibration weeks.")
    lines.append("")
    for c in v["conditions"]:
        lines.append(f"- **{c['condition']}: {'pass' if c['passed'] else 'fail'}.** {c['line']}")
    lines.append("")
    if v["result"] == "fail":
        lines.append("ADR-029 §6: if the relation layer fails, the spike ends; no shadow wiring is planned.")
        lines.append("")
    return lines


def _selection_lines(report: Mapping) -> list[str]:
    sel = report.get("selection")
    if not sel:
        return []
    lines = ["## Selection (calibration weeks only)", "", f"Rule: {sel['rule']}.", "",
             "| configuration | k | " + " | ".join(f"{f}: recall − coincidence" for f in NEW_FAMILIES)
             + " | score |", "|---|---|" + "---|" * len(NEW_FAMILIES) + "---|"]
    for row in sel["table"]:
        if not row["eligible"]:
            lines.append(f"| `{row['config_id']}` | — | " + " | ".join("—" for _ in NEW_FAMILIES)
                         + f" | not eligible: {row.get('reason')} |")
            continue
        cells = []
        for f in NEW_FAMILIES:
            pf = row["per_family"][f]
            cells.append(f"{pf['hits']}/{pf['events']} − {pf['clean_coincidence']}/{pf['events']} = "
                         f"{pf['recall_minus_coincidence']:.3f}")
        mark = " **selected**" if row["config_id"] == sel["selected"] else ""
        lines.append(f"| `{row['config_id']}`{mark} | {_num(row['k'])} | " + " | ".join(cells)
                     + f" | {row['score']:.3f} |")
    lines.append("")
    return lines


def _overview_lines(report: Mapping, ids: Sequence[str], title: str, note: str = "") -> list[str]:
    configs = report["configurations"]
    lines = [title, ""]
    if note:
        lines += [note, ""]
    head = ("| configuration | k | budget test (median / p90 / max) | budget calibration | "
            + " | ".join(f"{f} test: hits / clean | {f} calib.: hits / clean" for f in NEW_FAMILIES) + " |")
    lines += [head, "|---|---|---|---|" + "---|" * (2 * len(NEW_FAMILIES))]
    for cid in ids:
        c = configs.get(cid)
        if c is None:
            continue
        rep = c.get("report")
        if not rep:
            lines.append(f"| `{cid}` | — | {c.get('error', 'no report')} | | " + " | ".join(
                "" for _ in range(2 * len(NEW_FAMILIES))) + " |")
            continue
        cells = []
        for f in NEW_FAMILIES:
            for split in SPLITS:
                p = pooled(rep, f, split)
                cells.append(f"{p['hits']} / {p['clean_coincidence']} of {p['events']}")
        lines.append(f"| `{cid}` | {_num(c['k'])} | {_budget_triplet(rep['budget']['test']['total'])} "
                     f"| {_budget_triplet(rep['budget']['calibration']['total'])} | " + " | ".join(cells) + " |")
    lines.append("")
    return lines


def _response_lines(cfg: Mapping) -> list[str]:
    resp = cfg.get("response") or {}
    lines = ["### Response test (stuck / offset / undefined / other)", "",
             "Verdict of the response test over the window ending at the event's first alert on a fault "
             "channel (hit events only), and over every alert sample inside the hit windows of all events "
             "(any target). A window whose prediction did not move above the clean noise floor reads "
             "`undefined`.", "",
             "| family | split | hits | hit verdicts " + "/".join(VERDICTS) + " | alert windows | alert-window "
             "verdicts " + "/".join(VERDICTS) + " | undefined share |", "|---|---|---|---|---|---|---|"]
    for fam, by_split in resp.items():
        for split in SPLITS:
            s = by_split[split]
            hv = "/".join(str(s["hit_verdicts"][v]) for v in VERDICTS)
            wv = "/".join(str(s["alert_window_verdicts"][v]) for v in VERDICTS)
            lines.append(f"| {fam} | {split} | {s['hits']}/{s['events']} | {hv} | {s['alert_windows']} | {wv} "
                         f"| {_pct(s['undefined_share'])} |")
    clean = cfg.get("clean_run") or {}
    if clean:
        lines += ["", "Clean run, all alert samples of the split's weeks:", ""]
        for split in SPLITS:
            s = clean[split]
            wv = ", ".join(f"{v} {s['alert_window_verdicts'][v]}" for v in VERDICTS)
            lines.append(f"- {split}: {s['alert_windows']} alert windows ({wv}); undefined share "
                         f"{_pct(s['undefined_share'])}")
    lines += ["", "### Which targets alert per event", "",
              "Targets with at least one alert in the event's hit window, counted per event "
              "(`none`: no target alerts).", "",
              "| family | split | target sets (events) |", "|---|---|---|"]
    for fam, by_split in resp.items():
        for split in SPLITS:
            ts = ", ".join(f"{k} {n}" for k, n in by_split[split]["target_sets"].items())
            lines.append(f"| {fam} | {split} | {ts} |")
    lines.append("")
    return lines


def _budget_lines(cfg: Mapping) -> list[str]:
    rep = cfg["report"]
    lines = ["### Budget (clean run, episodes per clean week by episode start)", "",
             "| split | scope | weeks | median | p90 | max | sum |", "|---|---|---|---|---|---|---|"]
    for split in SPLITS:
        t = rep["budget"][split]["total"]
        lines.append(f"| {split} | **total** | {t['weeks']} | {_num(t['median'])} | {_num(t['p90'])} "
                     f"| {_num(t['max'])} | {t['sum']} |")
        for target, s in (cfg.get("clean_run", {}).get(split, {}).get("episodes_by_target") or {}).items():
            lines.append(f"| {split} | {target} | {s['weeks']} | {_num(s['median'])} | {_num(s['p90'])} "
                         f"| {_num(s['max'])} | {s['sum']} |")
    per_week = rep["budget"]["test"]["total"].get("per_week", {})
    if per_week:
        lines += ["", "Test weeks, episodes per week: " + ", ".join(f"w{k} {n}" for k, n in per_week.items())]
    oof = cfg.get("calibration_oof_episodes_per_week")
    if oof:
        lines += ["", "Calibration weeks as `calibrate_k` counts them (out-of-fold residuals, each week alone): "
                  + ", ".join(f"w{k} {n}" for k, n in oof.items())]
    lines.append("")
    return lines


def _settings_lines(cfg: Mapping) -> list[str]:
    lines = ["### Model settings", ""]
    for t, p in cfg["plan"]["targets"].items():
        lines.append(f"- target `{t}`: predictors {', '.join(p['predictors']) or '—'}; covariates "
                     f"{', '.join(p['covariates']) or '—'}")
    lines.append(f"- lags (min): {cfg['lags_minutes']}; window share m = {cfg['share']}; k = {cfg['k']}")
    if "ridge_alpha" in cfg:
        lines.append(f"- ridge penalty (final model): {cfg['ridge_alpha']['final']}")
    if "ridge_alpha_check" in cfg:
        lines.append(f"- penalty chosen again with RR-3's `RidgeRelationModel`: {cfg['ridge_alpha_check']}")
    if "boosted_trees" in cfg:
        lines.append(f"- boosted trees: {cfg['boosted_trees']}")
    lines.append("")
    return lines


def render_markdown(report: Mapping, baseline: Mapping | None = None) -> str:
    baseline = baseline if baseline is not None else _load_baseline()
    meta = report.get("meta", {})
    settings = report.get("settings", {})
    configs = report["configurations"]
    lines = ["# Relation-residual spike on tenant_1 (ADR-029 §2.5, §3, §6; RR-4)", ""]
    lines += _verdict_lines(report)
    lines += [
        "## Run",
        "",
        f"- Commit of the run: `{meta.get('commit', '?')}`; tracked changes at run: "
        f"{meta.get('tracked_changes_at_run', '?')}; started {meta.get('run_started_utc', '?')}; duration "
        f"{meta.get('duration_seconds', '?')} s; single-threaded.",
        f"- Corpus: tenant year, {meta.get('tenant_rows', '?')} rows, sha256 `{meta.get('tenant_sha256', '?')}`. "
        "Read in place, never copied.",
        f"- Weeks: calibration {settings.get('calibration_weeks')}; test {settings.get('test_weeks')}.",
        f"- Scoring: {settings.get('calibration_scoring', '?')}. Scale (MAD per hour of day) and k (smallest of "
        "the grid that meets median ≤ 1 and p90 ≤ 3 episodes per week) come from the leave-one-week-out clean "
        "residuals of the calibration weeks.",
        "- A recall near its clean coincidence is not a detection. Decisions read the test weeks; calibration "
        "weeks are shown beside them.",
        "- `decouple_light_down` edits light, which is a covariate and never a target: the relation layer "
        "cannot alert on the light channel, so its recall on that family (alert on a fault channel) is 0 by "
        "construction; its any-channel hits are shown beside it.",
        "",
    ]
    if baseline:
        lines.append(f"Rules: `tests/research/results/baseline_rules.json` (detector `{baseline.get('detector')}`, "
                     f"commit `{baseline.get('meta', {}).get('commit', '?')}`).")
        lines.append("")
    lines += _selection_lines(report)

    sel = (report.get("selected") or {}).get("config_id")
    shown = [sel] if sel else [cid for cid in configs if configs[cid].get("report")]
    for cid in shown:
        cfg = configs[cid]
        if not cfg.get("report"):
            continue
        rep = cfg["report"]
        lines += [f"## {'Selected configuration' if cid == sel else 'Configuration'} `{cid}`: rules and "
                  "relation layer side by side", ""]
        lines += ["### The four new families, pooled as the stop rule pools them", "",
                  "| family | variants | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence "
                  "| relation: hits (recall, Wilson 95 %) | relation: clean coincidence |",
                  "|---|---|---|---|---|---|---|"]
        for split in SPLITS:
            for fam, variants in stop_rule_variants().items():
                r = pooled(rep, fam, split, variants)
                b = pooled(baseline, fam, split, variants) if baseline else None
                lines.append(f"| {fam} | {', '.join(variants)} | {split} | {_hits(b) if b else '—'} "
                             f"| {_clean(b) if b else '—'} | {_hits(r)} | {_clean(r)} |")
        lines += ["", "### Per family and variant (test weeks, then calibration weeks)", ""]
        for fam in (*NEW_FAMILIES, *A1_FAMILIES):
            if fam in rep["families"]:
                lines += _side_by_side(fam, baseline, rep)
        lines += _budget_lines(cfg)
        lines += _response_lines(cfg)
        lines += _settings_lines(cfg)

    main_roles = [cid for cid, c in configs.items() if c.get("channel_set") == "S-roles" and not c.get("ablation")]
    ablations = [cid for cid, c in configs.items() if c.get("ablation")]
    interim = [cid for cid, c in configs.items() if c.get("channel_set") == "S-interim"]
    lines += _overview_lines(report, main_roles, "## All S-roles configurations",
                             "Pooled over each family's variants (all variants). Test figures are shown for "
                             "information only; selection read the calibration columns.")
    if ablations:
        lines += _overview_lines(
            report, ([sel] if sel else []) + ablations, "## Ablations (S-roles, selected family and L)",
            "`optimistic`: the humidity deficit (derived from T and RH) allowed as a predictor of T and RH. "
            "`target_lags`: the target's own past (5–60 min) as an input. Neither is read by the stop rule.")
        for cid in ablations:
            lines += _response_summary(configs[cid], cid)
    if interim:
        lines += _overview_lines(report, interim, "## S-interim (the product's interim role map)",
                                 "Targets T and RH; outdoor temperature and wind as covariates; no light, so "
                                 "`decouple_temp_up` relations through light are not available here.")
    lines += ["## Families of ADR-016 A.1 for every configuration (test weeks)", "",
              "| configuration | " + " | ".join(f"{f}: hits / clean" for f in A1_FAMILIES) + " |",
              "|---|" + "---|" * len(A1_FAMILIES)]
    for cid, c in configs.items():
        rep = c.get("report")
        if not rep:
            continue
        cells = []
        for f in A1_FAMILIES:
            p = pooled(rep, f, "test")
            cells.append(f"{p['hits']} / {p['clean_coincidence']} of {p['events']}")
        lines.append(f"| `{cid}` | " + " | ".join(cells) + " |")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _response_summary(cfg: Mapping, cid: str) -> list[str]:
    resp = cfg.get("response") or {}
    if not resp:
        return []
    lines = [f"Response test, `{cid}` (test weeks): "]
    parts = []
    for fam in NEW_FAMILIES:
        if fam in resp:
            s = resp[fam]["test"]
            parts.append(f"{fam}: hit verdicts " + ", ".join(f"{v} {s['hit_verdicts'][v]}" for v in VERDICTS)
                         + f"; undefined share of alert windows {_pct(s['undefined_share'])}")
    return lines + ["", *[f"- {p}" for p in parts], ""]

