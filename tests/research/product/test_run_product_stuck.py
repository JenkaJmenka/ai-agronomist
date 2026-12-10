"""The PR-12 runner on a synthetic frame (no tenant file), and its selection and gating."""

from __future__ import annotations

import json

import pytest

from tests.research.injection import detector_api
from tests.research.injection.faults import FAMILIES, inject, schedule_events
from tests.research.product import product_faults as pf
from tests.research.product import run_product_stuck as rps
from tests.research.product.conftest import product_frame

PIPE = "measured_pipe_1_temp"


@pytest.fixture(scope="module")
def synthetic_run(tmp_path_factory):
    saved = dict(pf.PRODUCT_FAMILIES)
    out = tmp_path_factory.mktemp("pr12_runner") / "report.json"
    only = ["temperature_stuck:default", f"channel_stuck:{pf.channel_stuck_variant(PIPE, 24, 0.0)}",
            f"channel_stuck:{pf.channel_stuck_variant(PIPE, 8, 1.0)}"]
    argv = ["--out", str(out)]
    for item in only:
        argv += ["--only", item]
    code = rps.main(argv, frame=product_frame())
    report = json.loads(out.read_text())
    md_written = out.with_suffix(".md").exists()
    pf.PRODUCT_FAMILIES.clear()
    pf.PRODUCT_FAMILIES.update(saved)
    return {"code": code, "report": report, "md_written": md_written}


def test_runner_evaluates_selected_rr1_and_product_variants(synthetic_run) -> None:
    assert synthetic_run["code"] == 0
    r = synthetic_run["report"]
    assert set(r["families"]) == {"temperature_stuck", "channel_stuck"}
    assert set(r["families"]["temperature_stuck"]) == {"default"}
    assert set(r["families"]["channel_stuck"]) == {
        pf.channel_stuck_variant(PIPE, 24, 0.0), pf.channel_stuck_variant(PIPE, 8, 1.0)}
    frozen = r["families"]["channel_stuck"][pf.channel_stuck_variant(PIPE, 24, 0.0)]
    # Synthetic weeks 0..5 + 25: only week 25 is a test week -> 2 events there.
    assert frozen["test"]["events"] == 2
    assert frozen["test"]["hits"] == 2, "a 24 h hold of the pipe channel must be found by stuck_tolerant"
    assert frozen["detected_on_test_weeks"] is True
    assert frozen["channel"] == PIPE and frozen["hold_hours"] == 24
    assert frozen["jitter"]["sigma_factor"] == 0.0
    assert frozen["rules"] is None
    rr1 = r["families"]["temperature_stuck"]["default"]
    assert rr1["rules"]["test"] == {k: json.load(open(rps.BASELINE_JSON))["families"]["temperature_stuck"]
                                    ["default"]["test"][k] for k in rps.RULES_KEYS}
    assert PIPE in r["channel_stuck_channels"]
    assert "temperature" not in r["channel_stuck_channels"] and "humidity" not in r["channel_stuck_channels"]
    assert r["clean_runs_identical"] is True
    assert r["meta"]["selection"] != "all" and len(r["meta"]["commit"]) == 40
    assert any(b["binding_key"] for b in r["bindings"])
    # --only writes no Markdown.
    assert synthetic_run["md_written"] is False


def test_runner_leaves_rr1_evaluate_untouched(synthetic_run) -> None:
    assert detector_api.FAMILIES is FAMILIES
    assert detector_api.schedule_events is schedule_events
    assert detector_api.inject is inject


def test_markdown_shows_recall_coincidence_rules_budget_and_misses(synthetic_run) -> None:
    r = dict(synthetic_run["report"])
    r["meta"] = {**r["meta"], "tenant_sha256": "0" * 64}
    md = rps.render_markdown(r)
    for variant in (*r["families"]["temperature_stuck"], *r["families"]["channel_stuck"]):
        assert f"| {variant} |" in md
    assert "Budget of stuck_tolerant" in md and "Test weeks: median" in md
    assert "rules test recall" in md and "not measured" in md
    assert "## Jitter levels found and not found" in md
    for e in r["jitter"]["not_found"]:
        assert f"`{e['variant']}`" in md.split("Not found")[1]


def test_detected_rule() -> None:
    def blk(hits, clean, n=24):
        from tests.research.injection.metrics import wilson_interval
        return {"test": {"events": n, "hits": hits, "clean_coincidence": clean,
                         "clean_coincidence_rate": clean / n, "recall_wilson95": list(wilson_interval(hits, n))}}

    assert rps.detected(blk(20, 0))
    assert not rps.detected(blk(0, 0))
    assert not rps.detected(blk(3, 3))
    assert not rps.detected(blk(2, 1))  # lower bound below the coincidence rate
    assert not rps.detected({"test": {"events": 0, "hits": 0, "clean_coincidence": 0,
                                      "clean_coincidence_rate": None, "recall_wilson95": [0, 1]}})


def test_parse_and_resolve_selection(monkeypatch) -> None:
    assert rps.parse_only([]) == []
    assert rps.resolve_selection([]) == {f: [f] for f in rps.ALL_FAMILIES}
    sel = rps.parse_only(["humidity_stuck:8h_sigma_0.3", "humidity_stuck:24h_sigma_0", "temperature_stuck"])
    assert rps.resolve_selection(sel) == {
        "humidity_stuck": [("humidity_stuck", "8h_sigma_0.3"), ("humidity_stuck", "24h_sigma_0")],
        "temperature_stuck": ["temperature_stuck"],
    }
    assert rps.resolve_selection(rps.parse_only(["humidity_stuck", "humidity_stuck:8h_sigma_0"])) == {
        "humidity_stuck": ["humidity_stuck"]}
    for bad in ("spike", "humidity_stuck:nope", "humidity_stuck:"):
        with pytest.raises(ValueError):
            rps.parse_only([bad])
    monkeypatch.setitem(pf.PRODUCT_FAMILIES, pf.CHANNEL_STUCK, {})
    with pytest.raises(KeyError):
        rps.resolve_selection(rps.parse_only(["channel_stuck:x_8h_jitter_0"]))


def test_without_tenant_file_runner_reports_blocked(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.delenv(rps.TENANT_ENV, raising=False)
    out = tmp_path / "r.json"
    assert rps.main(["--out", str(out)]) == rps.EXIT_BLOCKED
    monkeypatch.setenv(rps.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert rps.main(["--out", str(out)]) == rps.EXIT_BLOCKED
    assert not out.exists()
    assert "blocked" in capsys.readouterr().err
