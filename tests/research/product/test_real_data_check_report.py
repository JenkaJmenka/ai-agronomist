"""REAL-1: the committed report of the real tenant_1 run is complete, rule-true and holds no channel level.

These tests read ``tests/research/results/real_data_check.json`` only; they
need no tenant file.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from tests.research.product import real_data_check as rdc

REPORT = Path(__file__).resolve().parents[1] / "results" / "real_data_check.json"
TOP_KEYS = ("meta", "bindings", "channel_mapping", "unmapped_columns", "old_totals", "counts", "episodes")
META_KEYS = ("commit", "run_started_utc", "duration_seconds", "tenant", "alerting", "limits", "d1_limits")
EPISODE_KEYS = ("detector", "binding_key", "channels", "mode", "onset", "end", "ongoing", "duration_hours",
                "measures", "verdict", "rule", "reason", *rdc.OLD_FIELDS, "note")
RULE_ID = re.compile(r"^(S[1-7]|P[1-5])$")


@pytest.fixture(scope="module")
def report() -> dict:
    return json.loads(REPORT.read_text(encoding="utf-8"))


def _unit(report: dict, channel: str) -> str:
    return next((c.get("unit") or "" for c in report["channels"] if c["channel_key"] == channel), "")


def test_real_data_check_report_is_complete(report: dict) -> None:
    for key in TOP_KEYS:
        assert key in report, key
    meta = report["meta"]
    for key in META_KEYS:
        assert key in meta, key
    assert re.fullmatch(r"[0-9a-f]{64}", meta["tenant"]["sha256"])
    assert meta["tenant"]["data_lines"] > 0 and meta["raw_rows_stored"] > 0
    assert meta["alerting"]["SITE_DETECTOR_ALERTING_FORCE_OFF"] is None
    assert set(meta["alerting"]["SITE_DETECTOR_ALERTING_ENABLED"]) >= set(rdc.DETECTOR_IDS)
    assert meta["limits"] == rdc.LIMITS and meta["d1_limits"] == list(rdc.D1_LIMITS) and len(meta["d1_limits"]) == 4

    # every binding of both kinds with state and reason
    for did in rdc.DETECTOR_IDS:
        rows = [b for b in report["bindings"] if b["detector_id"] == did]
        assert rows, did
        for b in rows:
            assert {"binding_key", "state", "state_reason", "clean_weeks_used"} <= set(b)

    episodes = report["episodes"]
    tally = Counter((e["detector"], e["mode"], e["verdict"]) for e in episodes)
    rows = {(c["detector"], c["mode"]): c for c in report["counts"]}
    assert set(rows) == {(d, m) for d in rdc.DETECTOR_IDS for m in rdc.MODES}
    for (did, mode), c in rows.items():
        for v in rdc.VERDICTS:
            assert c[v] == tally[(did, mode, v)], (did, mode, v)
        assert c["total"] == sum(tally[(did, mode, v)] for v in rdc.VERDICTS)
    assert sum(c["total"] for c in report["counts"]) == len(episodes)

    for e in episodes:
        for key in EPISODE_KEYS:
            assert key in e, key
        assert e["detector"] in rdc.DETECTOR_IDS and e["mode"] in rdc.MODES
        assert e["verdict"] in rdc.VERDICTS and RULE_ID.match(e["rule"]) and e["reason"]
        kind = rdc.STUCK_MEASURES if e["detector"] == rdc.STUCK_ID else rdc.PAIR_MEASURES
        assert set(e["measures"]) == set(kind), e["onset"]
        assert e["missed_by_old"] == (not e["old_in_span"])


def test_committed_verdicts_match_the_rules(report: dict) -> None:
    assert report["episodes"], "the committed run holds episodes"
    for e in report["episodes"]:
        unit = _unit(report, e["channels"][0])
        assert rdc.classify(e["detector"], e["measures"], unit) == (e["verdict"], e["rule"], e["reason"]), e["onset"]
        expected_note = rdc.NOTES.get(rdc.note_key(e["detector"], e["binding_key"], e["onset"]), "")
        assert e["note"] == expected_note


def test_committed_report_holds_no_channel_level(report: dict) -> None:
    assert rdc.forbidden_keys(report) == []
    text = REPORT.read_text(encoding="utf-8")
    for key in sorted(rdc.FORBIDDEN_KEYS):
        assert f'"{key}"' not in text, key
