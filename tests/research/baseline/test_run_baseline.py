"""The baseline runner's logic, on synthetic frames and the July fixture. No tenant data."""

from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd
import pytest

from tests.research.baseline import run_baseline as rb
from tests.research.injection.conftest import JULY_FIXTURE, synthetic_frame
from tests.research.injection.corpus import channel_columns, timestamps
from tests.research.injection.faults import FAMILIES
from tests.research.injection.metrics import Alert
from tests.research.injection.weeks import week_start

# Synthetic weeks: week 25 is the first test week, week 0 the first calibration week.
WEEKS = (0, 25)
# One clean alert inside the day-3 spike window of week 25 (index 13 of
# CLEAN_WEEKS -> onset hour ONSET_HOURS[13 % 6] = 06:00 on day 3).
CLEAN_ALERT_TS = week_start(25) + pd.Timedelta(days=2, hours=6)


class DiffDetector:
    """Alerts on every sample that differs from the clean frame, plus one fixed clean alert."""

    name = "diff_stub"

    def __init__(self, clean: pd.DataFrame) -> None:
        self.clean = clean
        self.calls = 0

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        self.calls += 1
        out = [Alert("temperature", CLEAN_ALERT_TS, "fixed")]
        ts = timestamps(raw_frame)
        for channel, col in channel_columns(raw_frame).items():
            a = raw_frame[col].to_numpy(dtype="float64")
            b = self.clean[col].to_numpy(dtype="float64")
            changed = np.flatnonzero(np.abs(a - b) > 1e-9)
            out.extend(Alert(channel, ts.iloc[i], "diff") for i in changed)
        return out


@pytest.fixture(scope="module")
def frame() -> pd.DataFrame:
    return synthetic_frame(weeks=WEEKS)


@pytest.fixture(scope="module")
def report(frame) -> dict:
    return rb.build_report(DiffDetector(frame), frame, ["spike", ("humidity_offset", "-10_12h")], seed=0)


def test_parse_only_defaults_to_every_family() -> None:
    assert rb.parse_only(None) == list(FAMILIES)


def test_parse_only_accepts_the_brief_spelling_of_a_variant() -> None:
    assert rb.parse_only(["humidity_offset:-10:12h", "spike", "humidity_stuck:8h_sigma_0.1"]) == [
        ("humidity_offset", "-10_12h"),
        "spike",
        ("humidity_stuck", "8h_sigma_0.1"),
    ]


@pytest.mark.parametrize("bad", ["nope", "spike:nope", "humidity_offset:+10:13h"])
def test_parse_only_rejects_unknown_names(bad) -> None:
    with pytest.raises(SystemExit):
        rb.parse_only([bad])


def test_build_report_runs_clean_once_and_each_variant_once(report) -> None:
    assert report["runs"] == 3
    assert list(report["families"]) == ["spike", "humidity_offset"]
    assert list(report["families"]["humidity_offset"]) == ["-10_12h"]


def test_build_report_counts_hits_and_clean_coincidence(report) -> None:
    spike = report["families"]["spike"]["default"]
    # Two weeks in the frame, two events each; the other 23 weeks are outside it.
    assert spike["events_outside_frame"] == 46
    assert (spike["test"]["events"], spike["test"]["hits"], spike["test"]["clean_coincidence"]) == (2, 2, 1)
    assert (spike["calibration"]["events"], spike["calibration"]["hits"],
            spike["calibration"]["clean_coincidence"]) == (2, 2, 0)
    assert spike["hits_by_detector"] == {"diff": 4, "fixed": 1}


def test_day3_view_keeps_only_day3_events(report) -> None:
    d = report["families"]["spike"]["default"]["day3"]
    assert d["events"] == 2
    assert d["hits"] == 2
    assert d["clean_coincidence"] == 1
    assert d["clean_coincident_onsets"] == [CLEAN_ALERT_TS.isoformat()]
    assert d["missed_onsets"] == []
    assert [e["week"] for e in d["per_event"]] == [0, 25]
    assert [(pd.Timestamp(e["onset"]) - week_start(e["week"])).days for e in d["per_event"]] == [2, 2]
    assert d["per_event"][1]["clean_hit_by"] == ["fixed"]


def test_humidity_offset_hits_only_humidity(report) -> None:
    block = report["families"]["humidity_offset"]["-10_12h"]
    assert block["hits_by_detector"] == {"diff": 4}
    assert block["test"]["hits"] == 2
    # The fixed temperature alert is on another channel: no channel coincidence, one any-channel.
    assert block["test"]["clean_coincidence"] == 0
    assert block["day3"]["events"] == 2


def test_clean_run_summary(report) -> None:
    assert report["clean_run"]["alerts"] == 1
    assert report["clean_run"]["alerts_by_detector_channel"] == {"fixed:temperature": 1}
    assert report["budget"]["test"]["total"]["max"] == 1


def test_build_report_refuses_a_detector_called_out_of_pattern(frame) -> None:
    rec_calls: list = []
    real = rb.RecordingDetector.alerts

    def drop_last(self, raw_frame):
        out = real(self, raw_frame)
        rec_calls.append(1)
        if len(rec_calls) == 2:
            self.calls.pop()  # simulate a lost call
        return out

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(rb.RecordingDetector, "alerts", drop_last)
        with pytest.raises(RuntimeError, match="call pattern"):
            rb.build_report(DiffDetector(frame), frame, [("spike", "default")])


def test_compare_alert_sets() -> None:
    a = [Alert("humidity", "2026-01-01T00:00Z", "noise"), Alert("humidity", "2026-01-01T00:05Z", "noise")]
    same = rb.compare_alert_sets(a, list(reversed(a)))
    assert same["identical"] is True
    assert same["original_file_alerts"] == 2
    diff = rb.compare_alert_sets(a, a[:1] + [Alert("temperature", "2026-01-01T00:00Z", "spike_mad")])
    assert diff["identical"] is False
    assert diff["only_in_original"] == {"noise:humidity": 1}
    assert diff["only_in_harness"] == {"spike_mad:temperature": 1}


def _with_meta(report: dict) -> dict:
    out = dict(report)
    out["meta"] = {"commit": "0" * 40, "commit_date": "2026-12-09T00:00:00+00:00",
                   "tracked_changes_at_run": False, "run_started_utc": "2026-12-09T00:00:00+00:00",
                   "duration_seconds": 1.0, "tenant_rows": 4032, "tenant_sha256": "f" * 64}
    out["production_path_check"] = rb.compare_alert_sets([], [])
    out["week_quality"] = []
    return out


def test_markdown_has_a_table_per_family_and_the_c3_section(report) -> None:
    md = rb.render_markdown(_with_meta(report))
    assert "### spike" in md and "### humidity_offset" in md
    assert "| default | test | 2 | 2 (100 %" in md
    assert "## Comparison with ADR-016 A.3 row C3" in md
    assert "| spike | 25 (1) | 2 / 2 (1) | hits -23, clean +0 | none |" in md
    assert "| noise | 25 (1) | not run |" in md
    assert "identical: **True**" in md
    assert "Week quality not measured in this run." in md


def test_markdown_marks_an_explanation_stale_when_figures_moved(report, monkeypatch) -> None:
    monkeypatch.setattr(rb, "C3_EXPLANATIONS", {"spike": {"hits": 2, "clean_coincidence": 1, "text": "Fits."}})
    md = rb.render_markdown(_with_meta(report))
    assert "**spike.** \nFits." in md
    monkeypatch.setattr(rb, "C3_EXPLANATIONS", {"spike": {"hits": 25, "clean_coincidence": 1, "text": "Old."}})
    md = rb.render_markdown(_with_meta(report))
    assert re.search(r"STALE: the explanation below was written for 25 hits, 1 clean; this run measured 2, 1\. Old\.",
                     md)
    monkeypatch.setattr(rb, "C3_EXPLANATIONS", {})
    assert "No explanation recorded for this run." in rb.render_markdown(_with_meta(report))


def test_write_outputs_drops_private_keys(report, tmp_path) -> None:
    json_path, md_path = rb.write_outputs(_with_meta(report), tmp_path / "out" / "r.json")
    assert md_path == tmp_path / "out" / "r.md"
    data = json.loads(json_path.read_text())
    assert "_clean_alerts" not in data
    assert data["families"]["spike"]["default"]["test"]["hits"] == 2
    assert md_path.read_text().startswith("# Baseline")


def test_week_quality_table_and_failed_criteria() -> None:
    from tests.models.test_detection_accuracy import _load_csv

    rows = rb.week_quality_table(_load_csv(JULY_FIXTURE))
    by_week = {r["week"]: r for r in rows}
    assert len(rows) == 25
    # The July fixture covers 2026-07-01..07: one day of week 25, six days of week 26.
    assert by_week[25]["rows"] == 288 and by_week[26]["rows"] == 1728
    assert not any(r["clean"] for r in rows)
    assert rb.failed_criteria(by_week[26]) == ["rows = 1728 (expected 2016)"]
    full = dict(by_week[26], rows=2016, irregular_steps=1, humidity_longest_flat_run=36)
    assert rb.failed_criteria(full) == ["irregular_steps = 1", "humidity_longest_flat_run = 36 (limit < 36)"]
    md = "\n".join(rb._week_quality_lines(rows))
    assert "Weeks failing `_week_is_clean`: 25 of 25." in md
    assert "- week 26 (test): fails on rows = 1728 (expected 2016)" in md


def test_main_without_the_tenant_file_writes_nothing(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv(rb.TENANT_CSV_ENV_VAR, raising=False)
    assert rb.main(["--out", str(tmp_path / "r.json")]) == 2
    assert list(tmp_path.iterdir()) == []


def test_main_end_to_end_on_the_july_fixture(monkeypatch, tmp_path) -> None:
    """The whole CLI on a small public file standing in for the tenant year."""
    monkeypatch.setenv(rb.TENANT_CSV_ENV_VAR, str(JULY_FIXTURE))
    out = tmp_path / "baseline.json"
    assert rb.main(["--only", "spike", "--out", str(out)]) == 0
    data = json.loads(out.read_text())
    assert re.fullmatch(r"[0-9a-f]{40}", data["meta"]["commit"])
    assert data["meta"]["tenant_rows"] == 2016
    assert data["runs"] == 2
    assert data["production_path_check"]["identical"] is True
    spike = data["families"]["spike"]["default"]
    # Week 26 days 3 and 5 (2026-07-04, 07-06) lie in the fixture; the other 48 events do not.
    assert spike["events_outside_frame"] == 48
    assert spike["test"]["events"] == 2
    assert spike["test"]["hits"] == 2
    assert len(data["week_quality"]) == 25
    # Day-3 events moved to + 3 days: only week 26's (2026-07-05 10:00) lies in the fixture.
    probe = data["a1_day_offset_probe"]["spike"]
    assert (probe["alt_events"], probe["alt_hits"]) == (1, 1)
    assert data["production_path_check"]["response_episodes_budget"]["all"]["weeks"] == 25
    assert (tmp_path / "baseline.md").read_text().count("### spike") == 1


def test_day_offset_probe_moves_day3_events(frame) -> None:
    clean = [Alert("temperature", CLEAN_ALERT_TS, "fixed")]
    probe = rb.a1_day_offset_probe(DiffDetector(frame), frame, clean, ["spike"], seed=0)["spike"]
    # The clean alert sits in week 25's day-3 window at RR-1's offset (+2 days) only.
    assert probe["clean_coincidence_by_day_offset"] == {"0": 0, "1": 0, "2": 1, "3": 0, "4": 0, "5": 0, "6": 0}
    assert probe["alt_offset_days"] == 3
    assert (probe["alt_events"], probe["alt_hits"], probe["alt_clean_coincidence"]) == (2, 2, 0)


def test_response_episode_budget_counts_by_start() -> None:
    from types import SimpleNamespace

    eps = [SimpleNamespace(start_ts=str(week_start(25) + pd.Timedelta(hours=h))) for h in (1, 30)]
    eps.append(SimpleNamespace(start_ts=(week_start(0) + pd.Timedelta(hours=5)).tz_localize(None).isoformat()))
    eps.append(SimpleNamespace(start_ts=str(week_start(2))))  # not a clean week
    b = rb.response_episode_budget(eps)
    assert b["test"]["per_week"]["25"] == 2 and b["test"]["sum"] == 2 and b["test"]["max"] == 2
    assert b["calibration"]["per_week"]["0"] == 1 and b["calibration"]["sum"] == 1
    assert b["all"]["sum"] == 3


def test_markdown_shows_probe_and_budget_comparison(report) -> None:
    data = _with_meta(report)
    data["production_path_check"]["response_episodes_budget"] = rb.response_episode_budget([])
    data["a1_day_offset_probe"] = {"spike": {
        "clean_coincidence_by_day_offset": {str(k): int(k == 3) for k in range(7)},
        "alt_offset_days": 3, "alt_events": 25, "alt_hits": 25, "alt_clean_coincidence": 1}}
    md = rb.render_markdown(data)
    assert "| spike | 0 · 0 · 0 · 1 · 0 · 0 · 0 | 25 / 25 (1) | 25 (1) |" in md
    assert "**Budget.** A.3 row C3: clean 25 weeks median / p90 / max (sum) 0 / 1.6 / 4 (18)" in md
    assert "Measured now in A.3's unit (the response's `episodes` by `start_ts`): 0 / 0 / 0 (0)" in md


def test_long_miss_lists_are_summarised(report) -> None:
    data = _with_meta(report)
    d = data["families"]["spike"]["default"]["day3"]
    data["families"] = {"spike": {"default": {**data["families"]["spike"]["default"],
                                              "day3": {**d, "missed_onsets": ["2026-01-01T00:00"] * 7}}}}
    assert "7 of 2 (listed in the JSON)" in rb.render_markdown(data)
