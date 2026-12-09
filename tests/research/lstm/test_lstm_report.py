"""The committed LSTM recall report is complete (RR-6). Reads the committed files; no tenant file."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from src.config import LATENT_DIM, LIVE_ANOMALY_THRESHOLD, VAE_LOSS_REDUCTION_MEAN, VAE_LOSS_REDUCTION_SUM
from tests.research.injection.faults import FAMILIES
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
from tests.research.lstm.run_lstm_recall import (
    SEEDS,
    STAND_IN,
    STAND_IN_LABEL,
    compare,
    parse_only,
    render_markdown,
)

RESULTS = Path(__file__).resolve().parents[1] / "results"
REPORT_JSON = RESULTS / "lstm_recall.json"
REPORT_MD = RESULTS / "lstm_recall.md"
SPLIT_KEYS = ("events", "hits", "any_channel_hits", "clean_coincidence", "clean_any_channel_coincidence")


@pytest.fixture(scope="module")
def report() -> dict:
    return json.loads(REPORT_JSON.read_text())


def _models(report: dict):
    for arm in ("A", "B"):
        for seed_key, m in report["arms"][arm]["models"].items():
            yield arm, seed_key, m


def _check_rr1_report(r: dict) -> None:
    for family, variants in FAMILIES.items():
        assert set(r["families"][family]) == set(variants), family
        for variant in variants:
            block = r["families"][family][variant]
            for split in ("test", "calibration"):
                for k in SPLIT_KEYS:
                    assert isinstance(block[split][k], int), (family, variant, split, k)
            assert block["events_scheduled"] == 2 * (len(CLEAN_WEEKS_TEST) + len(CLEAN_WEEKS_CALIBRATION))
            assert 0 < block["test"]["events"] <= 2 * len(CLEAN_WEEKS_TEST), (family, variant)
            assert 0 < block["calibration"]["events"] <= 2 * len(CLEAN_WEEKS_CALIBRATION), (family, variant)
    for split, weeks in (("calibration", CLEAN_WEEKS_CALIBRATION), ("test", CLEAN_WEEKS_TEST)):
        total = r["budget"][split]["total"]
        assert total["weeks"] == len(weeks)
        assert {"median", "p90", "max", "sum"} <= set(total)


def test_lstm_report_is_complete(report: dict) -> None:
    assert report["meta"]["selection"] == "all"
    assert set(report["arms"]) == {"A", "B"}
    supplied = report["meta"]["active_checkpoint_supplied"]
    expected_a = {"artifact"} if supplied else {f"seed{s}" for s in SEEDS}
    assert set(report["arms"]["A"]["models"]) == expected_a
    assert set(report["arms"]["B"]["models"]) == {f"seed{s}" for s in SEEDS}

    for arm, seed_key, m in _models(report):
        where = f"{arm}:{seed_key}"
        # Source of the model.
        if arm == "A" and supplied:
            assert re.fullmatch(r"[0-9a-f]{64}", m["source"]["sha256"]), where
        elif arm == "A":
            assert m["source"] == STAND_IN and m["label"] == STAND_IN_LABEL, where
        # Objective and training settings read from the checkpoint.
        ts = m["training_settings"]
        assert {"loss_reduction", "objective", "epochs", "grad_clip", "beta"} <= set(ts), where
        if arm == "B":
            assert ts["loss_reduction"] == VAE_LOSS_REDUCTION_SUM and ts["objective"] == "elbo_sum", where
        elif not supplied:
            assert ts["loss_reduction"] == VAE_LOSS_REDUCTION_MEAN and ts["objective"] == "legacy", where
        assert m["model_config"]["latent_dim"] == LATENT_DIM, where
        # Latent information: KL per latent dimension and active units.
        for key in ("collapse_calibration_windows",) + (() if (arm == "A" and supplied) else ("collapse_training_windows",)):
            col = m[key]
            assert len(col["kl_per_dim"]) == LATENT_DIM, where
            assert all(math.isfinite(v) and v >= 0 for v in col["kl_per_dim"]), where
            assert 0 <= col["active_kl"] <= LATENT_DIM and 0 <= col["active_cov"] <= LATENT_DIM, where
            assert col["active_kl"] == sum(v > col["active_kl_nats_floor"] for v in col["kl_per_dim"]), where
        # The calibrated threshold and the RR-1 report for every variant, test and calibration, with the budget.
        assert isinstance(m["calibrated_threshold"], float) and m["calibrated_threshold"] > 0, where
        assert set(m["calibration_episodes_per_week"]) == {str(k) for k in CLEAN_WEEKS_CALIBRATION}, where
        _check_rr1_report(m["report"])
        for family, variants in FAMILIES.items():
            for variant in variants:
                for split in ("test", "calibration"):
                    view = m["any_channel"][family][variant][split]
                    block = m["report"]["families"][family][variant][split]
                    assert view["hits"] == block["any_channel_hits"], where
                    assert view["clean_coincidence"] == block["clean_any_channel_coincidence"], where
                    # The score has no channel: RR-1 channel hits are 0 by construction.
                    assert block["hits"] == 0 and block["clean_coincidence"] == 0, where
        if arm == "A":
            assert m["live_level"]["threshold"] == LIVE_ANOMALY_THRESHOLD, where
            _check_rr1_report(m["live_level"]["report"])


def test_report_holds_no_reading_values(report: dict) -> None:
    text = REPORT_JSON.read_text()
    assert "normalisation_ranges" not in text and "sensor_ranges" not in text
    # No event timestamps or rows: no ISO date-times other than the run's own meta.
    meta = json.dumps(report["meta"])
    stamps = set(re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", text))
    assert stamps <= set(re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", meta))


def test_markdown_shows_every_family_arm_and_the_stand_in_status(report: dict) -> None:
    md = REPORT_MD.read_text()
    for family in FAMILIES:
        assert f"### {family}" in md
    assert "rules" in md and "A range" in md and "B range" in md
    if report["meta"]["active_checkpoint_supplied"]:
        assert "production artifact (local copy)" in md
    else:
        assert "STAND-IN, not the production artifact" in md and STAND_IN_LABEL in md
    assert "counted on any channel" in md and "test weeks included" in md
    # The committed Markdown is what the committed JSON renders to.
    baseline = json.loads((RESULTS / "baseline_rules.json").read_text())
    assert md == render_markdown(report, baseline)


def test_parse_only() -> None:
    sel = parse_only(["B:seed0:humidity_offset"])
    assert sel.wants("B", "seed0") and not sel.wants("B", "seed1") and not sel.wants("A", "seed0")
    assert sel.families("B", "seed0") == ["humidity_offset"]
    sel = parse_only(["A:seed1:humidity_offset:+10_12h", "A"])
    assert sel.wants("A", "seed2")
    assert sel.families("A", "seed1") == list(FAMILIES)
    for bad in ("C", "B:s0", "B:seed0:nope", "B:seed0:humidity_offset:+11_12h", "B:seed0:a:b:c"):
        with pytest.raises((ValueError, KeyError)):
            parse_only([bad])


def test_compare_finds_a_changed_hit(report: dict) -> None:
    m = report["arms"]["B"]["models"]["seed0"]
    new = {"arms": {"B": {"models": {"seed0": {
        "calibrated_threshold": m["calibrated_threshold"],
        "any_channel": {"humidity_offset": json.loads(json.dumps(m["any_channel"]["humidity_offset"]))},
    }}}}}
    assert compare(new, report) == []
    new["arms"]["B"]["models"]["seed0"]["any_channel"]["humidity_offset"]["+10_12h"]["test"]["hits"] += 1
    assert len(compare(new, report)) == 1
