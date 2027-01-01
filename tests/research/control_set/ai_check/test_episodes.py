"""Tests of the AI-check episode file tool (ADR-113 D2, section 4.1; task PC-1).

All on synthetic cases, types and episode lists written to ``tmp_path``, plus the committed
``cases.json`` where a test names it. No tenant file, no upload, no paid call.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from tests.research.control_set import schema
from tests.research.control_set.ai_check import episodes as tool

REPO_ROOT = Path(__file__).resolve().parents[4]
COMMITTED_CASES = schema.CASES_PATH

TYPES = {
    "types": {
        "stuck": {"name": "stuck", "target": "stuck"},
        "pair": {"name": "pair", "target": "pair_divergence"},
    },
    "sources": {"stuck_tolerant": "stuck", "pair_air_canopy": "pair"},
}

CONTRACT_KEYS = {
    "episode_id", "channel", "channels", "onset", "end", "table", "sources", "mode", "ongoing",
    "cases", "expected_verdict", "label_status", "split", "repeat",
}


# ---------------------------------------------------------------------------
# builders
# ---------------------------------------------------------------------------


def _t(day: int, hour: int = 0, minute: int = 0) -> str:
    return f"2026-10-{day:02d}T{hour:02d}:{minute:02d}:00+00:00"


def case(cid: str, channels: list[str], episodes: str, day: int, *, kind: str = "real",
         status: str = "proposed") -> dict:
    period = {"start": _t(day, 0), "end": _t(day, 12)}
    return {
        "id": cid,
        "kind": kind,
        "type": "stuck",
        "title": "Synthetic case",
        "channels": list(channels),
        "period": dict(period),
        "expected": {
            "episodes": episodes,
            "channels": list(channels),
            "silent_channels": [],
            "count_types": ["*"],
            "period": dict(period),
            "tolerance_start_hours": 0,
            "tolerance_end_hours": 0,
        },
        "label_status": status,
        "confirmed_by": "eugene" if status == "confirmed_by_eugene" else None,
        "confirmed_at": "2026-12-01" if status == "confirmed_by_eugene" else None,
        "source_ref": "F",
        "note": "",
        "chart_panels": [list(channels)] if kind == "real" else None,
        "generated": None if kind == "real" else {"family": "f", "variant": "v", "week": 0, "day": 0},
    }


def ep(channels: list[str], day: int, start_hour: int, end_hour: int, *, sources: list[str] | None = None,
       table: str = "site_detector_episodes", mode: str = "shadow", ongoing: bool = False) -> dict:
    return {
        "channels": list(channels),
        "start": _t(day, start_hour),
        "end": _t(day, end_hour),
        "sources": list(sources or ["stuck_tolerant"]),
        "table": table,
        "mode": mode,
        "ongoing": ongoing,
    }


def eid(e: dict) -> str:
    return f"{e['table']}|{'+'.join(e['sources'])}|{'+'.join(e['channels'])}|{e['start']}"


class Inputs:
    def __init__(self, tmp_path: Path, cases: list[dict], real: list[dict], matched: dict[str, int], *,
                 generated: list[dict] | None = None, cases_sha: str | None = None,
                 committed_cases: bool = False):
        self.dir = tmp_path / "in"
        self.dir.mkdir(exist_ok=True)
        if committed_cases:
            self.cases = COMMITTED_CASES
        else:
            set_dir = self.dir / "set"
            set_dir.mkdir(exist_ok=True)
            self.cases = set_dir / "cases.json"
            (set_dir / "types.json").write_text(json.dumps(TYPES, indent=1), encoding="utf-8")
            doc = {"set_version": 2, "timezone": "UTC", "generated_seed": 7,
                   "sources": {"F": "synthetic"}, "cases": cases}
            self.cases.write_text(json.dumps(doc, indent=1), encoding="utf-8")
            schema.load_cases(self.cases)  # the synthetic set must be a valid set
        self.episodes_today = self.dir / "episodes_today.json"
        self.episodes_today.write_text(
            json.dumps({"real": real, "generated": generated or []}, indent=1), encoding="utf-8")
        self.score = self.dir / "control_set_score.json"
        score_doc = {
            "set_version": 2,
            "cases_sha256": cases_sha if cases_sha is not None else schema.file_sha256(self.cases),
            "cases": [{"id": cid, "matched": n} for cid, n in matched.items()],
            "meta": {"commit": "c0ffee1", "tenant": {"sha256": "tenant-sha"}},
        }
        self.score.write_text(json.dumps(score_doc, indent=1), encoding="utf-8")
        self.out = tmp_path / "out" / "episodes.json"

    def argv(self, *, with_cases: bool = True) -> list[str]:
        argv = ["--episodes-today", str(self.episodes_today), "--score", str(self.score), "--out", str(self.out)]
        if with_cases:
            argv += ["--cases", str(self.cases)]
        return argv


def run_tool(inputs: Inputs, capsys, **kw) -> tuple[int, list[str], dict | None]:
    code = tool.main(inputs.argv(**kw))
    lines = capsys.readouterr().out.splitlines()
    doc = json.loads(inputs.out.read_text(encoding="utf-8")) if inputs.out.exists() else None
    return code, lines, doc


def cases_by_id(doc: dict) -> dict[str, dict]:
    return {c["case_id"]: c for c in doc["cases"]}


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------


def test_pairs_equal_the_scores_matched_per_case(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "1", 2), case("R02", ["temperature"], "0", 5),
             case("R03", ["co2"], "1+", 8)]
    real = [ep(["humidity"], 2, 1, 2), ep(["humidity"], 2, 3, 4), ep(["humidity"], 2, 5, 6),
            ep(["temperature"], 5, 1, 2), ep(["temperature"], 5, 3, 4),
            ep(["humidity"], 20, 1, 2)]  # outside every window
    inputs = Inputs(tmp_path, cases, real, {"R01": 3, "R02": 2, "R03": 0})
    code, _, doc = run_tool(inputs, capsys)
    assert code == 0
    per_case = {cid: c["episodes"] for cid, c in cases_by_id(doc).items()}
    assert per_case == {"R01": 3, "R02": 2, "R03": 0}
    assert doc["meta"]["pairs"] == 5
    assert doc["meta"]["episodes"] == 5
    assert eid(real[5]) not in {e["episode_id"] for e in doc["episodes"]}


def test_counts_differing_from_the_score_are_refused(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "1", 2), case("R02", ["temperature"], "0", 5)]
    real = [ep(["humidity"], 2, 1, 2), ep(["humidity"], 2, 3, 4), ep(["humidity"], 2, 5, 6),
            ep(["temperature"], 5, 1, 2)]
    inputs = Inputs(tmp_path, cases, real, {"R01": 2, "R02": 1})
    code, lines, doc = run_tool(inputs, capsys)
    assert code == tool.EXIT_REFUSED == 2
    assert doc is None and not inputs.out.parent.exists()
    refused = [line for line in lines if line.startswith("refused:")]
    assert len(refused) == 1
    assert "R01" in refused[0] and "list 3" in refused[0] and "score 2" in refused[0]
    assert "R02" not in refused[0]


def test_score_of_another_set_is_refused(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "1", 2)]
    inputs = Inputs(tmp_path, cases, [ep(["humidity"], 2, 1, 2)], {"R01": 1}, cases_sha="0" * 64)
    code, lines, doc = run_tool(inputs, capsys)
    assert code == 2
    assert doc is None and not inputs.out.exists()
    assert lines and lines[0].startswith("refused:") and "cases_sha256" in lines[0]


def test_expected_verdict_follows_the_case(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "0", 2), case("R02", ["temperature"], "1", 5),
             case("R03", ["co2"], "1+", 8)]
    real = [ep(["humidity"], 2, 1, 2), ep(["temperature"], 5, 0, 12), ep(["co2"], 8, 1, 2)]
    inputs = Inputs(tmp_path, cases, real, {"R01": 1, "R02": 1, "R03": 1})
    code, _, doc = run_tool(inputs, capsys)
    assert code == 0
    want = {"R01": ("0", "false"), "R02": ("1", "true"), "R03": ("1+", "true")}
    for cid, (episodes, verdict) in want.items():
        c = cases_by_id(doc)[cid]
        assert (c["expected_episodes"], c["expected_verdict"]) == (episodes, verdict)
    by_eid = {e["episode_id"]: e for e in doc["episodes"]}
    assert len(by_eid) == 3
    for e, cid in zip(real, ["R01", "R02", "R03"]):
        entry = by_eid[eid(e)]
        assert entry["expected_verdict"] == want[cid][1]
        assert entry["cases"] == [{"case_id": cid, "expected_episodes": want[cid][0],
                                   "expected_verdict": want[cid][1], "label_status": "proposed"}]


def test_every_real_case_of_the_committed_set_is_listed(tmp_path, capsys):
    committed = json.loads(COMMITTED_CASES.read_text(encoding="utf-8"))
    real_cases = {c["id"]: c for c in committed["cases"] if c["kind"] == "real"}
    assert real_cases
    inputs = Inputs(tmp_path, [], [], {cid: 0 for cid in real_cases}, committed_cases=True)
    code, lines, doc = run_tool(inputs, capsys, with_cases=False)
    assert code == 0
    ids = [c["case_id"] for c in doc["cases"]]
    assert sorted(ids) == sorted(real_cases) and len(ids) == len(set(ids))
    for c in doc["cases"]:
        assert c["label_status"] == real_cases[c["case_id"]]["label_status"]
        assert c["expected_episodes"] == real_cases[c["case_id"]]["expected"]["episodes"]
        assert c["episodes"] == 0
    assert doc["episodes"] == []
    assert doc["source"]["cases_sha256"] == schema.file_sha256(COMMITTED_CASES)
    assert len(lines) == len(real_cases) + 1


def test_generated_episodes_and_cases_are_left_out(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "1+", 2), case("G01", ["temperature"], "1+", 5, kind="generated")]
    in_r01 = ep(["humidity"], 2, 1, 2)
    real = [in_r01, ep(["temperature"], 5, 1, 2)]           # the second lies only in the generated case
    generated = [ep(["humidity"], 2, 3, 4), ep(["temperature"], 5, 3, 4)]
    inputs = Inputs(tmp_path, cases, real, {"R01": 1, "G01": 2}, generated=generated)
    code, lines, doc = run_tool(inputs, capsys)
    assert code == 0
    assert [e["episode_id"] for e in doc["episodes"]] == [eid(in_r01)]
    assert [c["case_id"] for c in doc["cases"]] == ["R01"]
    assert "G01" not in inputs.out.read_text(encoding="utf-8")
    assert not any("G01" in line for line in lines)
    assert doc["meta"]["episodes"] == 1 and doc["meta"]["pairs"] == 1


def test_episode_in_two_cases_is_one_entry(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "1+", 2), case("R02", ["temperature"], "1+", 2)]
    pair = ep(["humidity", "temperature"], 2, 1, 2, sources=["pair_air_canopy"])
    inputs = Inputs(tmp_path, cases, [pair], {"R01": 1, "R02": 1})
    code, _, doc = run_tool(inputs, capsys)
    assert code == 0
    assert len(doc["episodes"]) == 1
    entry = doc["episodes"][0]
    assert entry["episode_id"] == eid(pair)
    assert [c["case_id"] for c in entry["cases"]] == ["R01", "R02"]
    assert entry["expected_verdict"] == "true"
    assert entry["channel"] == "humidity"
    assert doc["meta"] == {"episodes": 1, "pairs": 2, "in_several_cases": 1, "conflict": 0, "merged_duplicates": 0}
    assert {cid: c["episodes"] for cid, c in cases_by_id(doc).items()} == {"R01": 1, "R02": 1}


def test_cases_that_disagree_give_conflict(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "0", 2), case("R02", ["temperature"], "1+", 2)]
    pair = ep(["humidity", "temperature"], 2, 1, 2, sources=["pair_air_canopy"])
    inputs = Inputs(tmp_path, cases, [pair], {"R01": 1, "R02": 1})
    code, lines, doc = run_tool(inputs, capsys)
    assert code == 0
    entry = doc["episodes"][0]
    assert entry["expected_verdict"] == "conflict"
    assert [(c["case_id"], c["expected_verdict"]) for c in entry["cases"]] == [("R01", "false"), ("R02", "true")]
    assert doc["meta"]["conflict"] == 1
    assert "R01: expected false (proposed), episodes 1" in lines
    assert "R02: expected true (proposed), episodes 1" in lines


def test_label_status_is_copied_and_confirmed_only_when_every_case_is(tmp_path, capsys):
    confirmed = "confirmed_by_eugene"
    cases = [case("R01", ["humidity"], "1+", 2, status=confirmed), case("R02", ["temperature"], "1+", 2),
             case("R03", ["co2"], "1+", 8, status=confirmed), case("R04", ["vpd"], "1+", 8, status=confirmed)]
    mixed = ep(["humidity", "temperature"], 2, 1, 2, sources=["pair_air_canopy"])
    both_confirmed = ep(["co2", "vpd"], 8, 1, 2, sources=["pair_air_canopy"])
    only_proposed = ep(["temperature"], 2, 5, 6)
    inputs = Inputs(tmp_path, cases, [mixed, both_confirmed, only_proposed],
                    {"R01": 1, "R02": 2, "R03": 1, "R04": 1})
    code, _, doc = run_tool(inputs, capsys)
    assert code == 0
    by_eid = {e["episode_id"]: e for e in doc["episodes"]}
    assert by_eid[eid(mixed)]["label_status"] == "proposed"
    assert [c["label_status"] for c in by_eid[eid(mixed)]["cases"]] == [confirmed, "proposed"]
    assert by_eid[eid(both_confirmed)]["label_status"] == confirmed
    assert by_eid[eid(only_proposed)]["label_status"] == "proposed"
    assert {cid: c["label_status"] for cid, c in cases_by_id(doc).items()} == {
        "R01": confirmed, "R02": "proposed", "R03": confirmed, "R04": confirmed}


def test_same_episode_twice_in_the_list_is_merged(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "1+", 2)]
    later = ep(["humidity"], 2, 1, 6)
    earlier = ep(["humidity"], 2, 1, 3)
    assert eid(later) == eid(earlier)
    inputs = Inputs(tmp_path, cases, [later, earlier], {"R01": 2})  # the score counts list entries
    code, lines, doc = run_tool(inputs, capsys)
    assert code == 0
    assert len(doc["episodes"]) == 1
    assert doc["episodes"][0]["end"] == later["end"]
    assert doc["meta"]["merged_duplicates"] == 1
    assert doc["meta"]["pairs"] == 1
    assert cases_by_id(doc)["R01"]["episodes"] == 1
    assert lines[-1] == "episodes: 1, pairs 1, in several cases 0, conflict 0, merged duplicates 1"


def test_entry_has_exactly_the_contract_keys(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "1+", 2), case("R02", ["temperature"], "0", 5)]
    a = ep(["humidity"], 2, 3, 4, table="anomaly_episodes", mode="alert")
    b = ep(["humidity"], 2, 1, 2)
    c = ep(["temperature"], 5, 1, 2, ongoing=True)
    inputs = Inputs(tmp_path, cases, [a, b, c], {"R01": 2, "R02": 1})
    code, _, doc = run_tool(inputs, capsys)
    assert code == 0
    assert set(doc) == {"source", "note", "episodes", "cases", "meta"}
    assert doc["note"] == ("Expected verdicts are proposals taken from the control-set cases, "
                           "not labels and not ground truth.")
    assert doc["source"] == {
        "tenant_sha256": "tenant-sha", "control_set_commit": "c0ffee1", "set_version": 2,
        "cases_sha256": schema.file_sha256(inputs.cases),
        "episodes_today_sha256": hashlib.sha256(inputs.episodes_today.read_bytes()).hexdigest(),
    }
    assert set(doc["meta"]) == {"episodes", "pairs", "in_several_cases", "conflict", "merged_duplicates"}
    assert len(doc["episodes"]) == 3
    # sorted by (onset, episode_id)
    assert [e["episode_id"] for e in doc["episodes"]] == [eid(b), eid(a), eid(c)]
    for entry, src in zip(doc["episodes"], [b, a, c]):
        assert set(entry) == CONTRACT_KEYS
        assert entry["episode_id"] == eid(src)
        assert entry["channel"] == src["channels"][0]
        assert entry["channels"] == src["channels"]
        assert entry["onset"] == src["start"] and entry["end"] == src["end"]
        assert (entry["table"], entry["sources"], entry["mode"], entry["ongoing"]) == (
            src["table"], src["sources"], src["mode"], src["ongoing"])
        assert entry["split"] == "test" and entry["repeat"] is False
        for ref in entry["cases"]:
            assert set(ref) == {"case_id", "expected_episodes", "expected_verdict", "label_status"}
    for c_entry in doc["cases"]:
        assert set(c_entry) == {"case_id", "expected_episodes", "expected_verdict", "label_status", "episodes"}


def test_runner_plans_two_calls_per_entry(tmp_path, capsys):
    from tests.research.ai_review_eval import run as runner

    cases = [case("R01", ["humidity"], "1+", 2), case("R02", ["temperature"], "0", 5)]
    real = [ep(["humidity"], 2, 1, 2), ep(["humidity"], 2, 3, 4), ep(["temperature"], 5, 1, 2)]
    inputs = Inputs(tmp_path, cases, real, {"R01": 2, "R02": 1})
    code, _, doc = run_tool(inputs, capsys)
    assert code == 0
    ids = [e["episode_id"] for e in doc["episodes"]]
    assert len(ids) == 3
    plan = runner.plan_calls(doc)
    assert len(runner.ARMS) == 2
    assert len(plan) == 2 * len(ids)
    assert all(call.run == 1 for call in plan)
    assert sorted((call.episode_id, call.arm) for call in plan) == sorted(
        (i, arm) for i in ids for arm in runner.ARMS)


def test_out_inside_the_repository_is_blocked(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "1+", 2)]
    inputs = Inputs(tmp_path, cases, [ep(["humidity"], 2, 1, 2)], {"R01": 1})
    inside = REPO_ROOT / "tests" / "research" / "control_set" / "ai_check" / "_pc1_blocked_out.json"
    assert not inside.exists()
    code = tool.main(["--episodes-today", str(inputs.episodes_today), "--score", str(inputs.score),
                      "--out", str(inside), "--cases", str(inputs.cases)])
    lines = capsys.readouterr().out.splitlines()
    assert code == tool.EXIT_BLOCKED == 3
    assert len(lines) == 1 and lines[0].startswith("blocked:")
    assert not inside.exists()


def test_inputs_keep_their_bytes(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "1+", 2)]
    inputs = Inputs(tmp_path, cases, [ep(["humidity"], 2, 1, 2), ep(["humidity"], 2, 1, 5)], {"R01": 2})
    watched = [inputs.episodes_today, inputs.score, inputs.cases, inputs.cases.with_name("types.json"),
               COMMITTED_CASES]
    before = {p: p.read_bytes() for p in watched}
    files_before = {p for p in tmp_path.rglob("*") if p.is_file()}
    code, _, doc = run_tool(inputs, capsys)
    assert code == 0 and doc["meta"]["merged_duplicates"] == 1
    assert {p: p.read_bytes() for p in watched} == before
    assert {p for p in tmp_path.rglob("*") if p.is_file()} - files_before == {inputs.out}

    # the default --cases (the committed set) is read, never written
    committed = json.loads(COMMITTED_CASES.read_text(encoding="utf-8"))
    real_ids = [c["id"] for c in committed["cases"] if c["kind"] == "real"]
    (tmp_path / "second").mkdir()
    second = Inputs(tmp_path / "second", [], [], {cid: 0 for cid in real_ids}, committed_cases=True)
    code, _, doc = run_tool(second, capsys, with_cases=False)
    assert code == 0 and len(doc["cases"]) == len(real_ids)
    assert COMMITTED_CASES.read_bytes() == before[COMMITTED_CASES]


def test_stdout_holds_no_timestamp_and_no_episode_id(tmp_path, capsys):
    cases = [case("R01", ["humidity"], "1+", 2), case("R02", ["temperature"], "0", 5)]
    real = [ep(["humidity"], 2, 1, 2), ep(["humidity", "temperature"], 5, 1, 2, sources=["pair_air_canopy"]),
            ep(["temperature"], 5, 3, 4)]
    inputs = Inputs(tmp_path, cases, real, {"R01": 1, "R02": 2})
    code, lines, doc = run_tool(inputs, capsys)
    assert code == 0 and doc["episodes"]
    assert lines == [
        "R01: expected true (proposed), episodes 1",
        "R02: expected false (proposed), episodes 2",
        "episodes: 3, pairs 3, in several cases 0, conflict 0, merged duplicates 0",
    ]
    ids = [e["episode_id"] for e in doc["episodes"]]
    stamps = {e[k] for e in doc["episodes"] for k in ("onset", "end")}
    for line in lines:
        assert not re.search(r"\d{4}-\d{2}-\d{2}", line)
        assert "|" not in line
        assert not any(i in line for i in ids)
        assert not any(s in line for s in stamps)


def test_importing_episodes_imports_nothing_from_src():
    code = (
        "import json, sys, tests.research.control_set.ai_check.episodes\n"
        "mods = sorted(sys.modules)\n"
        "print(json.dumps({'src': [m for m in mods if m == 'src' or m.startswith('src.')],\n"
        "  'loaded': 'tests.research.control_set.ai_check.episodes' in mods}))\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["loaded"] is True
    assert report["src"] == []
