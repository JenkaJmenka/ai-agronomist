"""Tests for one arm of the control set (ADR-102 D3, D4, D5, §4.4; task CS-5).

No tenant data: the "tenant file" is ``tests.research.product.conftest.product_frame``
over calibration weeks 0..6 and test week 25, written with ``corpus.write_raw_csv``
into a temp directory, and the cases file is a small one written beside it.

Upload budget: one shared arm through ``main`` (two uploads) and one arm with
``extra_env`` (two uploads). Every other test stops before the first upload.

The cases (all in week 25 of the synthetic year, or in week 26 which the file does not hold):

- R01 real, ``0`` stuck_fault on temperature over the period of G01's fault;
- G01 generated, ``temperature_stuck`` week 25 day 3, ``1+`` stuck_fault on temperature;
- R02 real, expects an episode on ``co2`` (not in the file) -> channel_missing;
- R03 real, as R01 on another day but with silent channel ``vpd`` (not in the file) -> channel_missing;
- R04 real, ``1`` stuck_fault on humidity: the synthetic year holds none -> fail (count);
- G02 generated, ``spike`` week 26 day 3: week 26 is not in the file -> not_injected.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.research.control_set import run, schema, score
from tests.research.control_set import episodes as ep_mod
from tests.research.control_set.generated import event_for
from tests.research.injection import corpus
from tests.research.product.conftest import product_frame

REPO_ROOT = Path(__file__).resolve().parents[3]
TYPES_SOURCE = Path(__file__).resolve().with_name("types.json")
WEEKS = (0, 1, 2, 3, 4, 5, 6, 25)
SET_VERSION = 7          # differs from the committed set, so the value read back is this file's
ABSENT_EXPECTED = "co2"
ABSENT_SILENT = "vpd"
OFF = {"SITE_DETECTORS_ENABLED": "false"}
_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


# ---------------------------------------------------------------------------
# the synthetic tenant file and cases file
# ---------------------------------------------------------------------------


def _period(spec: dict) -> dict:
    ev = event_for(spec)
    return {"start": ev.onset.isoformat(), "end": ev.end.isoformat()}


def _case(cid, kind, ctype, title, *, channels, period, episodes, count_types, silent=(), tol=1, gen=None):
    return {
        "id": cid, "kind": kind, "type": ctype, "title": title,
        "channels": list(channels),
        "period": dict(period),
        "expected": {
            "episodes": episodes, "channels": list(channels), "silent_channels": list(silent),
            "count_types": list(count_types), "period": dict(period),
            "tolerance_start_hours": tol, "tolerance_end_hours": tol,
        },
        "label_status": "proposed", "confirmed_by": None, "confirmed_at": None,
        "source_ref": "INJ", "note": "",
        "chart_panels": None if kind == "generated" else [list(channels) + list(silent)],
        "generated": gen,
    }


G01_SPEC = {"family": "temperature_stuck", "variant": "default", "week": 25, "day": 3}
G02_SPEC = {"family": "spike", "variant": "default", "week": 26, "day": 3}   # week 26 is not in WEEKS
STUCK = _period(G01_SPEC)
DAY2 = {"start": "2026-06-26T06:00:00+00:00", "end": "2026-06-26T12:00:00+00:00"}
DAY4 = {"start": "2026-06-28T06:00:00+00:00", "end": "2026-06-28T12:00:00+00:00"}
DAY5 = {"start": "2026-06-29T06:00:00+00:00", "end": "2026-06-29T12:00:00+00:00"}

CASES = [
    _case("R01", "real", "stuck_fault", "Air flat on the generated fault day, nothing expected on the real file",
          channels=["temperature"], period=STUCK, episodes="0", count_types=["stuck_fault"]),
    _case("G01", "generated", "temperature_stuck", "Generated air freeze",
          channels=["temperature"], period=STUCK, episodes="1+", count_types=["stuck_fault"], gen=G01_SPEC),
    _case("R02", "real", "statistical", "An expected channel the file does not hold",
          channels=[ABSENT_EXPECTED], period=DAY2, episodes="1+", count_types=["*"]),
    _case("R03", "real", "stuck_fault", "Air with a silent channel the file does not hold",
          channels=["temperature"], period=DAY4, episodes="0", count_types=["stuck_fault"], silent=[ABSENT_SILENT]),
    _case("R04", "real", "humidity_stuck", "Humidity freeze the synthetic year does not hold",
          channels=["humidity"], period=DAY5, episodes="1", count_types=["stuck_fault"]),
    _case("G02", "generated", "spike", "Generated spike in a week outside the file",
          channels=["temperature"], period=_period(G02_SPEC), episodes="1+", count_types=["*"], gen=G02_SPEC),
]
CASE_IDS = [c["id"] for c in CASES]


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    root = tmp_path_factory.mktemp("cs5")
    frame = product_frame(weeks=WEEKS)
    tenant = corpus.write_raw_csv(frame, root / "tenant.csv")
    doc = {
        "set_version": SET_VERSION, "timezone": "UTC", "generated_seed": 0,
        "sources": {"INJ": "tests/research/injection/faults.py"},
        "cases": CASES,
    }
    types = schema.load_types(TYPES_SOURCE)
    schema.validate_cases(doc, types)
    cases_path = root / "cases.json"
    cases_path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    types_path = root / "types.json"
    shutil.copyfile(TYPES_SOURCE, types_path)
    return {
        "root": root, "tenant": Path(tenant), "cases": cases_path, "types": types_path,
        "rows": len(frame), "channel_keys": set(corpus.channel_columns(frame)),
    }


@pytest.fixture(scope="module")
def arm(files):
    """ONE arm through ``main`` (two uploads), shared by the tests below."""
    out_dir = files["root"] / "out"
    calls: list[dict] = []
    original = run.run_arm

    def spy(*args, **kwargs):
        result = original(*args, **kwargs)
        calls.append({"args": args, "kwargs": kwargs, "result": result})
        return result

    buf = io.StringIO()
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv(run.TENANT_ENV, str(files["tenant"]))
        mp.delenv(run.FORCE_OFF_ENV, raising=False)
        mp.setattr(run, "run_arm", spy)
        with contextlib.redirect_stdout(buf):
            code = run.main(["--out-dir", str(out_dir), "--cases", str(files["cases"])])
    assert len(calls) == 1
    score_path, episodes_path = out_dir / run.SCORE_FILE, out_dir / run.EPISODES_FILE
    return {
        "code": code,
        "stdout": buf.getvalue().splitlines(),
        "out_dir": out_dir,
        "score_path": score_path,
        "episodes_path": episodes_path,
        "score": json.loads(score_path.read_text(encoding="utf-8")) if score_path.is_file() else None,
        "episodes": json.loads(episodes_path.read_text(encoding="utf-8")) if episodes_path.is_file() else None,
        "returned": calls[0]["result"],
        "kwargs": calls[0]["kwargs"],
    }


def _by_id(result: dict) -> dict[str, dict]:
    return {c["id"]: c for c in result["cases"]}


class _UploadSpy:
    """Stands in for both uploads; records the call and stops the arm there."""

    class Reached(Exception):
        pass

    def __init__(self, monkeypatch):
        self.calls: list[str] = []
        monkeypatch.setattr(ep_mod, "run_upload", self._real)
        monkeypatch.setattr(ep_mod, "run_upload_frame", self._frame)

    def _real(self, *a, **k):
        self.calls.append("real")
        raise self.Reached

    def _frame(self, *a, **k):
        self.calls.append("generated")
        raise self.Reached


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------


def test_importing_run_imports_nothing_from_src():
    code = (
        "import json, sys, tests.research.control_set.run\n"
        "mods = sorted(sys.modules)\n"
        "print(json.dumps({'src': [m for m in mods if m.startswith('src')],\n"
        "  'late': [m for m in mods if m in ('tests.research.control_set.episodes',\n"
        "           'tests.research.control_set.generated') or m.startswith('tests.research.injection')],\n"
        "  'loaded': 'tests.research.control_set.run' in mods}))\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["loaded"] is True
    assert report["src"] == []
    assert report["late"] == []


def test_arm_scores_every_case_of_the_file_once(arm):
    result = arm["score"]
    assert result is not None
    assert [c["id"] for c in result["cases"]] == CASE_IDS
    assert result["total"]["cases"] == len(CASES)
    assert sum(t["cases"] for t in result["by_type"]) == len(CASES)
    # by_type groups by the type name of types.json; every case type of the file appears with its count.
    types = schema.load_types(TYPES_SOURCE)["types"]
    expected: dict[str, int] = {}
    for c in CASES:
        expected[types[c["type"]]["name"]] = expected.get(types[c["type"]]["name"], 0) + 1
    assert {t["name"]: t["cases"] for t in result["by_type"]} == expected
    assert result["total"]["passed"] == sum(1 for c in result["cases"] if c["result"] == "pass")
    assert all(c["result"] in ("pass", "fail", "error") for c in result["cases"])


def test_real_and_generated_cases_are_scored_on_their_own_uploads(arm):
    by_id = _by_id(arm["score"])
    episodes = arm["episodes"]
    assert set(episodes) == {"real", "generated"}
    assert episodes["real"] and episodes["generated"]
    types = schema.load_types(TYPES_SOURCE)
    r01, g01 = CASES[0], CASES[1]

    # The injected freeze is in the generated upload only.
    gen_hits = [e for e in episodes["generated"] if score.matches(g01, e, types)]
    real_hits = [e for e in episodes["real"] if score.matches(g01, e, types)]
    assert gen_hits, "the generated upload must hold the injected temperature freeze"
    assert real_hits == []

    # G01 is scored on the generated upload: it passes, with exactly the generated upload's matches.
    assert by_id["G01"]["result"] == "pass"
    assert by_id["G01"]["matched"] == len(gen_hits) >= 1
    assert by_id["G01"]["matched_by_source"] == {"stuck_fault": len(gen_hits)}

    # R01 (expects 0 on the same channel, type and period) is scored on the real upload: the injected
    # freeze would fail it, so its pass shows that it never saw the generated episodes.
    assert any(score.matches(r01, e, types) for e in episodes["generated"])
    assert by_id["R01"]["result"] == "pass"
    assert by_id["R01"]["matched"] == 0


def test_missing_channel_is_an_error_case_not_a_crash(arm, files):
    assert ABSENT_EXPECTED not in files["channel_keys"]
    assert ABSENT_SILENT not in files["channel_keys"]
    assert arm["code"] == 0
    by_id = _by_id(arm["score"])
    # expected channel not in the file
    assert by_id["R02"]["result"] == "error"
    assert by_id["R02"]["reason"] == "channel_missing"
    # silent channel not in the file; without it R03 is R01 on another day, which passes
    assert by_id["R03"]["result"] == "error"
    assert by_id["R03"]["reason"] == "channel_missing"
    assert by_id["R01"]["result"] == "pass"


def test_not_injected_generated_case_is_an_error_case(arm):
    by_id = _by_id(arm["score"])
    assert by_id["G02"]["result"] == "error"
    assert by_id["G02"]["reason"] == "not_injected"
    injection = arm["score"]["meta"]["uploads"]["generated"]["injection"]
    assert injection["G02"]["not_injected"] is True and injection["G02"]["samples"] == 0
    assert injection["G01"]["not_injected"] is False and injection["G01"]["samples"] > 0
    assert set(injection) == {"G01", "G02"}


def test_tenant_hash_mismatch_blocks_before_any_upload(files, monkeypatch):
    spy = _UploadSpy(monkeypatch)
    actual = schema.file_sha256(files["tenant"])
    wrong = "0" * 64
    with pytest.raises(run.Blocked) as exc:
        run.run_arm(files["tenant"], cases_path=files["cases"], expected_sha256=wrong)
    assert actual in str(exc.value) and wrong in str(exc.value)
    assert spy.calls == []
    # Control: with the right hash the arm goes on to the real upload.
    with pytest.raises(_UploadSpy.Reached):
        run.run_arm(files["tenant"], cases_path=files["cases"], expected_sha256=actual)
    assert spy.calls == ["real"]


def test_result_is_counts_only_and_carries_the_set_version_and_hashes(arm, files):
    result = arm["score"]
    score.assert_counts_only(result)
    assert result == arm["returned"]
    assert result["set_version"] == SET_VERSION
    assert result["cases_sha256"] == schema.file_sha256(files["cases"])
    meta = result["meta"]
    assert meta["set_version"] == SET_VERSION
    assert meta["cases_sha256"] == schema.file_sha256(files["cases"])
    assert meta["types_sha256"] == schema.file_sha256(files["types"])
    assert meta["tenant"] == {"sha256": schema.file_sha256(files["tenant"]), "data_lines": files["rows"]}
    assert re.fullmatch(r"[0-9a-f]{40}", meta["commit"])
    assert isinstance(meta["tracked_changes_at_run"], bool)
    assert set(meta["limits"]) == {"L1", "L2"} and all(meta["limits"].values())
    assert meta["extra_env"] is None
    assert meta["seconds_total"] >= meta["uploads"]["real"]["seconds"] > 0
    for name in ("real", "generated"):
        up = meta["uploads"][name]
        assert up["raw_rows"] == files["rows"]
        assert up["seconds"] > 0
        assert "file_start" not in up and "file_end" not in up
        assert not _TS_RE.search(json.dumps(up))
    # Outside run_started_utc, nothing in the JSON looks like a timestamp; the printed text holds none.
    body = {k: v for k, v in result.items() if k != "meta"}
    assert not _TS_RE.search(json.dumps(body))
    rest = {k: v for k, v in meta.items() if k != "run_started_utc"}
    assert not _TS_RE.search(json.dumps(rest))
    assert arm["stdout"] and not any(_TS_RE.search(line) for line in arm["stdout"])


def test_extra_env_reaches_both_uploads(arm, files):
    default = arm["score"]["meta"]["uploads"]
    assert default["real"]["site_detector_bindings"] > 0
    assert default["generated"]["site_detector_bindings"] > 0

    off = run.run_arm(files["tenant"], cases_path=files["cases"], types_path=files["types"], extra_env=OFF)
    assert off["meta"]["extra_env"] == OFF
    assert off["meta"]["uploads"]["real"]["site_detector_bindings"] == 0
    assert off["meta"]["uploads"]["generated"]["site_detector_bindings"] == 0
    assert [c["id"] for c in off["cases"]] == CASE_IDS


def test_main_is_blocked_without_the_tenant_file(tmp_path, monkeypatch, capsys):
    called: list = []
    monkeypatch.setattr(run, "run_arm", lambda *a, **k: called.append(1))
    out_dir = tmp_path / "out"

    monkeypatch.delenv(run.TENANT_ENV, raising=False)
    assert run.main(["--out-dir", str(out_dir)]) == run.EXIT_BLOCKED
    assert capsys.readouterr().out.splitlines()[0] == "blocked: PASS1_TENANT_CSV is unset or names no file"

    monkeypatch.setenv(run.TENANT_ENV, str(tmp_path / "no_such_file.csv"))
    assert run.main(["--out-dir", str(out_dir)]) == run.EXIT_BLOCKED
    assert capsys.readouterr().out.splitlines()[0] == "blocked: PASS1_TENANT_CSV is unset or names no file"

    assert called == []
    assert not out_dir.exists()


def test_main_refuses_an_out_dir_inside_the_repository(files, monkeypatch, capsys):
    called: list = []
    monkeypatch.setattr(run, "run_arm", lambda *a, **k: called.append(1))
    monkeypatch.setenv(run.TENANT_ENV, str(files["tenant"]))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    for root in run._repository_roots():
        inside = root / "cs5_out_must_not_exist"
        assert run.main(["--out-dir", str(inside)]) == run.EXIT_BLOCKED
        assert capsys.readouterr().out.startswith("blocked:")
        assert not inside.exists()
    assert called == []


def test_main_stops_when_alerting_force_off_is_set(files, tmp_path, monkeypatch, capsys):
    from src import config

    assert run.FORCE_OFF_ENV == config.SITE_DETECTOR_ALERTING_FORCE_OFF_ENV
    called: list = []
    monkeypatch.setattr(run, "run_arm", lambda *a, **k: called.append(1))
    monkeypatch.setenv(run.TENANT_ENV, str(files["tenant"]))
    monkeypatch.setenv(run.FORCE_OFF_ENV, "1")
    out_dir = tmp_path / "out"
    assert run.main(["--out-dir", str(out_dir)]) == run.EXIT_BLOCKED
    assert capsys.readouterr().out.startswith(f"blocked: {run.FORCE_OFF_ENV}")
    assert called == [] and not out_dir.exists()


def test_main_writes_the_score_and_the_episode_file_and_exits_zero_with_failed_cases(arm):
    result = arm["score"]
    # Cases fail (R04 is missed) and some are errors, yet the exit code is 0: a measure, not a gate.
    assert _by_id(result)["R04"]["result"] == "fail" and _by_id(result)["R04"]["reason"] == "count"
    assert result["total"]["passed"] < result["total"]["cases"]
    assert arm["code"] == 0
    # Both files are written into the out-dir; main hands the episode path to the arm.
    assert arm["score_path"].is_file() and arm["episodes_path"].is_file()
    assert Path(arm["kwargs"]["episodes_out"]) == arm["episodes_path"]
    assert arm["episodes"]["real"] and arm["episodes"]["generated"]
    assert set(arm["episodes"]["real"][0]) >= {"channels", "start", "end", "sources", "table", "mode"}
    # stdout: the rendered score, then the two paths.
    assert arm["stdout"] == score.render_text(result) + [f"wrote {arm['score_path']}",
                                                         f"wrote {arm['episodes_path']}"]
    assert arm["stdout"][0].startswith(f"control set v{SET_VERSION}: ")


def test_episode_file_is_refused_inside_the_repository(files, arm, monkeypatch):
    spy = _UploadSpy(monkeypatch)
    for root in run._repository_roots():
        inside = root / "tests" / "research" / "control_set" / "cs5_episodes_must_not_exist.json"
        with pytest.raises(ValueError, match="inside the repository"):
            run.run_arm(files["tenant"], cases_path=files["cases"], episodes_out=inside)
        assert not inside.exists()
    assert spy.calls == []
    # Control: outside the repository the shared arm wrote it.
    assert arm["episodes_path"].is_file()


# ---------------------------------------------------------------------------
# reading the humidity rest-level rule: stored config and rest-level table (ADR-102 D11 to D13; CS-10)
# ---------------------------------------------------------------------------

TABLE_MODULE = "src.models.site_detection.stuck_tolerant"
SENTINEL_TABLE = ("cs10_sentinel_quantity",)
FAKE_RULE = {"humidity_bindings": 1, "season_levels_present": True,
             "seasons": {"summer": {"weeks": 9, "count": 3, "over_limit": False, "levels_count": 3},
                         "winter": {"weeks": 14, "count": 41, "over_limit": True, "levels_count": 0}}}
# The meta keys of today's arm (before CS-10); the options add exactly two.
TODAY_META_KEYS = {"set_version", "cases_sha256", "types_sha256", "commit", "tracked_changes_at_run",
                   "run_started_utc", "tenant", "uploads", "extra_env", "seconds_total", "limits"}
_VOLATILE = {"seconds", "seconds_total", "run_started_utc"}


def _stuck_module():
    import importlib

    return importlib.import_module(TABLE_MODULE)


class _FakeUploads:
    """Stands in for both uploads without uploading: records the kwargs and the table during each call."""

    class Boom(Exception):
        pass

    def __init__(self, monkeypatch, files, *, fail_on: str | None = None):
        self.calls: list[dict] = []
        self.files = files
        self.fail_on = fail_on
        monkeypatch.setattr(ep_mod, "run_upload", lambda *a, **k: self._upload("real", k))
        monkeypatch.setattr(ep_mod, "run_upload_frame", lambda *a, **k: self._upload("generated", k))

    def _upload(self, name, kwargs):
        stuck = _stuck_module()
        self.calls.append({"upload": name, "kwargs": dict(kwargs),
                           "table": getattr(stuck, run.REST_TABLE_ATTR, "absent")})
        if self.fail_on == name:
            raise self.Boom(f"{name} upload failed on purpose")
        meta = {"file_start": "2026-01-01T00:00:00+00:00", "file_end": "2026-12-31T23:00:00+00:00",
                "raw_rows": self.files["rows"], "site_detector_bindings": 0}
        if kwargs.get("rest_rule"):
            meta["rest_rule"] = json.loads(json.dumps(FAKE_RULE))
        return {"episodes": [], "meta": meta}


def _arm_kwargs(files):
    return {"cases_path": files["cases"], "types_path": files["types"]}


def _season_document():
    from src.models.operational_config_store import default_operational_config

    return {"season_map": default_operational_config()["season_map"]}


def test_rest_level_table_empty_sets_and_restores_the_table(files, monkeypatch):
    stuck = _stuck_module()
    monkeypatch.setattr(stuck, run.REST_TABLE_ATTR, SENTINEL_TABLE, raising=False)

    fake = _FakeUploads(monkeypatch, files)
    result = run.run_arm(files["tenant"], stored_config="season_map_only", rest_level_table="empty",
                         **_arm_kwargs(files))
    assert [c["upload"] for c in fake.calls] == ["real", "generated"]
    assert [c["table"] for c in fake.calls] == [(), ()]
    assert getattr(stuck, run.REST_TABLE_ATTR) is SENTINEL_TABLE
    assert [c["id"] for c in result["cases"]] == CASE_IDS

    fake.calls.clear()
    run.run_arm(files["tenant"], stored_config="season_map_only", rest_level_table="default", **_arm_kwargs(files))
    assert [c["table"] for c in fake.calls] == [SENTINEL_TABLE, SENTINEL_TABLE]
    assert getattr(stuck, run.REST_TABLE_ATTR) is SENTINEL_TABLE

    # The upload raises: the table is restored all the same, for either upload.
    for where in ("real", "generated"):
        failing = _FakeUploads(monkeypatch, files, fail_on=where)
        with pytest.raises(_FakeUploads.Boom):
            run.run_arm(files["tenant"], stored_config="season_map_only", rest_level_table="empty",
                        **_arm_kwargs(files))
        assert failing.calls[-1]["upload"] == where and failing.calls[-1]["table"] == ()
        assert getattr(stuck, run.REST_TABLE_ATTR) is SENTINEL_TABLE


def test_both_uploads_get_the_season_document_and_rest_rule(files, monkeypatch):
    fake = _FakeUploads(monkeypatch, files)
    run.run_arm(files["tenant"], stored_config="season_map_only", **_arm_kwargs(files))
    expected = _season_document()
    assert expected["season_map"] and list(expected) == ["season_map"]
    assert [c["kwargs"] for c in fake.calls] == [
        {"extra_env": None, "stored_config": expected, "rest_rule": True},
        {"extra_env": None, "stored_config": expected, "rest_rule": True},
    ]
    # Without the options the uploads are called as today: no new keyword at all.
    fake.calls.clear()
    run.run_arm(files["tenant"], **_arm_kwargs(files))
    assert [c["kwargs"] for c in fake.calls] == [{"extra_env": None}, {"extra_env": None}]


def test_rest_level_table_without_the_rule_is_blocked(files, monkeypatch, capsys, tmp_path):
    monkeypatch.delattr(_stuck_module(), run.REST_TABLE_ATTR, raising=False)
    spy = _UploadSpy(monkeypatch)
    for table in ("empty", "default"):
        with pytest.raises(run.Blocked, match="not the build"):
            run.run_arm(files["tenant"], stored_config="season_map_only", rest_level_table=table,
                        **_arm_kwargs(files))
    assert spy.calls == []

    monkeypatch.setenv(run.TENANT_ENV, str(files["tenant"]))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out_dir = tmp_path / "out"
    code = run.main(["--out-dir", str(out_dir), "--cases", str(files["cases"]),
                     "--stored-config", "season_map_only", "--rest-level-table", "empty"])
    assert code == run.EXIT_BLOCKED == 3
    assert capsys.readouterr().out.splitlines() == [
        f"blocked: not the build: stuck_tolerant has no {run.REST_TABLE_ATTR}"]
    assert spy.calls == []
    assert not (out_dir / run.SCORE_FILE).exists()


def test_table_option_needs_a_stored_config(files, monkeypatch, capsys, tmp_path):
    spy = _UploadSpy(monkeypatch)
    for table in ("empty", "default"):
        with pytest.raises(ValueError, match="needs a stored config"):
            run.run_arm(files["tenant"], rest_level_table=table, **_arm_kwargs(files))
    with pytest.raises(ValueError):
        run.run_arm(files["tenant"], stored_config="full", **_arm_kwargs(files))
    with pytest.raises(ValueError):
        run.run_arm(files["tenant"], stored_config="season_map_only", rest_level_table="half",
                    **_arm_kwargs(files))
    assert spy.calls == []

    called: list = []
    monkeypatch.setattr(run, "run_arm", lambda *a, **k: called.append(1))
    monkeypatch.setenv(run.TENANT_ENV, str(files["tenant"]))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    code = run.main(["--out-dir", str(tmp_path / "out"), "--rest-level-table", "empty"])
    assert code == run.EXIT_BLOCKED
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and lines[0].startswith("blocked:") and "stored config" in lines[0]
    assert called == []


def test_meta_names_the_options(arm, files, monkeypatch, capsys, tmp_path):
    meta = arm["score"]["meta"]
    assert "stored_config" in meta and "rest_level_table" in meta
    assert meta["stored_config"] is None and meta["rest_level_table"] is None
    assert all("rest_rule" not in up for up in meta["uploads"].values())
    assert not any(line.startswith("rest rule") for line in arm["stdout"])

    monkeypatch.setattr(_stuck_module(), run.REST_TABLE_ATTR, SENTINEL_TABLE, raising=False)
    _FakeUploads(monkeypatch, files)
    result = run.run_arm(files["tenant"], stored_config="season_map_only", rest_level_table="empty",
                         **_arm_kwargs(files))
    score.assert_counts_only(result)
    assert result["meta"]["stored_config"] == "season_map_only"
    assert result["meta"]["rest_level_table"] == "empty"
    assert result["meta"]["uploads"]["real"]["rest_rule"] == FAKE_RULE
    assert result["meta"]["uploads"]["generated"]["rest_rule"] == FAKE_RULE

    only_map = run.run_arm(files["tenant"], stored_config="season_map_only", **_arm_kwargs(files))
    assert only_map["meta"]["stored_config"] == "season_map_only" and only_map["meta"]["rest_level_table"] is None

    # The CLI: the options reach the arm, and one rest-rule line per upload is printed.
    monkeypatch.setenv(run.TENANT_ENV, str(files["tenant"]))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out_dir = tmp_path / "out"
    code = run.main(["--out-dir", str(out_dir), "--cases", str(files["cases"]),
                     "--stored-config", "season_map_only", "--rest-level-table", "default"])
    assert code == 0
    lines = capsys.readouterr().out.splitlines()
    rule_lines = [line for line in lines if line.startswith("rest rule")]
    assert rule_lines == [
        "rest rule (real): bindings 1, levels present, summer 3, winter 0",
        "rest rule (generated): bindings 1, levels present, summer 3, winter 0",
    ]
    written = json.loads((out_dir / run.SCORE_FILE).read_text(encoding="utf-8"))
    assert written["meta"]["stored_config"] == "season_map_only"
    assert written["meta"]["rest_level_table"] == "default"


def test_rest_rule_lines_say_absent_without_one_binding():
    result = {"meta": {"uploads": {"real": {"rest_rule": {"humidity_bindings": 0}},
                                   "generated": {"raw_rows": 3}}}}
    assert run.rest_rule_lines(result) == ["rest rule (real): bindings 0, levels absent"]


def _stable(value):
    if isinstance(value, dict):
        return {k: _stable(v) for k, v in value.items() if k not in _VOLATILE}
    if isinstance(value, list):
        return [_stable(v) for v in value]
    return value


def test_without_options_the_score_is_unchanged(arm, files):
    today = arm["returned"]
    assert set(today["meta"]) == TODAY_META_KEYS | {"stored_config", "rest_level_table"}
    assert today["cases"] and today["total"]["cases"] == len(CASES)

    again = run.run_arm(files["tenant"], **_arm_kwargs(files))
    assert again["meta"]["stored_config"] is None and again["meta"]["rest_level_table"] is None
    assert all("rest_rule" not in up for up in again["meta"]["uploads"].values())
    # Equal to today's call but for the two null meta keys (timings and start time differ per run).
    strip = lambda r: {**r, "meta": {k: v for k, v in r["meta"].items()  # noqa: E731
                                     if k not in ("stored_config", "rest_level_table")}}
    assert _stable(strip(again)) == _stable(strip(today))
    assert set(strip(again)["meta"]) == TODAY_META_KEYS


def test_importing_run_still_imports_nothing_under_src():
    code = ("import sys, tests.research.control_set.run as r\n"
            "assert r.run_arm and r.rest_rule_lines\n"
            "print(any(m == 'src' or m.startswith('src.') for m in sys.modules))\n")
    proc = subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().splitlines()[-1] == "False"


# ---------------------------------------------------------------------------
# the calibration view of both uploads and the weeks of each case (ADR-101 section 11.7.3; T-ST-1)
# ---------------------------------------------------------------------------

FAKE_VIEW = [{"detector_id": "stuck_tolerant", "channels": ["humidity"], "state": "alerting", "reason": None,
              "clean_weeks_used": 3, "weeks": [1, 3, 26],
              "params_view": {"usable": True, "min_hours_minutes": 360, "tolerance_factor_x100": 150,
                              "dwell_values_count": 2, "min_samples": 55}}]
# 2026-01-01 is a Thursday: the weeks count from Monday 2025-12-29 00:00 UTC.
FAKE_FILE_START = "2026-01-01T00:00:00+00:00"


class _CalibrationUploads:
    """Both uploads without uploading: record the kwargs; the view only when asked for."""

    def __init__(self, monkeypatch, files):
        self.calls: list[dict] = []
        self.files = files
        monkeypatch.setattr(ep_mod, "run_upload", lambda *a, **k: self._upload("real", k))
        monkeypatch.setattr(ep_mod, "run_upload_frame", lambda *a, **k: self._upload("generated", k))

    def _upload(self, name, kwargs):
        self.calls.append({"upload": name, "kwargs": dict(kwargs)})
        meta = {"file_start": FAKE_FILE_START, "file_end": "2026-12-31T23:00:00+00:00",
                "raw_rows": self.files["rows"], "site_detector_bindings": 1}
        if kwargs.get("calibration"):
            meta["calibration"] = json.loads(json.dumps(FAKE_VIEW))
        return {"episodes": [], "meta": meta}


def test_calibration_reaches_both_uploads_and_their_meta(files, monkeypatch):
    fake = _CalibrationUploads(monkeypatch, files)
    result = run.run_arm(files["tenant"], calibration=True, **_arm_kwargs(files))
    assert [c["upload"] for c in fake.calls] == ["real", "generated"]
    assert [c["kwargs"] for c in fake.calls] == [{"extra_env": None, "calibration": True}] * 2
    score.assert_counts_only(result)
    for kind in ("real", "generated"):
        up = result["meta"]["uploads"][kind]
        score._check_value({"calibration": up["calibration"], "case_weeks": up["case_weeks"]}, f"$.{kind}")
    assert set(result["meta"]) == TODAY_META_KEYS | {"stored_config", "rest_level_table"}
    uploads = result["meta"]["uploads"]
    assert uploads["real"]["calibration"] == FAKE_VIEW
    assert uploads["generated"]["calibration"] == FAKE_VIEW
    real_ids = [c["id"] for c in CASES if c["kind"] == "real"]
    gen_ids = [c["id"] for c in CASES if c["kind"] == "generated"]
    assert list(uploads["real"]["case_weeks"]) == real_ids
    assert list(uploads["generated"]["case_weeks"]) == gen_ids
    # R04's window (2026-06-29 05:00 to 13:00) lies in week 26 from Monday 2025-12-29.
    assert uploads["real"]["case_weeks"]["R04"] == [26]
    assert all(isinstance(w, int) for ws in uploads["real"]["case_weeks"].values() for w in ws)

    # Without the option: no new keyword reaches the uploads and no new key the meta.
    fake.calls.clear()
    plain = run.run_arm(files["tenant"], **_arm_kwargs(files))
    assert [c["kwargs"] for c in fake.calls] == [{"extra_env": None}] * 2
    for up in plain["meta"]["uploads"].values():
        assert "calibration" not in up and "case_weeks" not in up


def test_case_weeks_count_every_week_the_window_touches():
    def case(cid, start, end, tol=0):
        return {"id": cid, "expected": {"period": {"start": start, "end": end},
                                        "tolerance_start_hours": tol, "tolerance_end_hours": tol}}

    cases = [
        case("inside", "2026-01-06T06:00:00+00:00", "2026-01-06T12:00:00+00:00"),
        case("across", "2026-01-11T23:30:00+00:00", "2026-01-12T00:30:00+00:00"),
        case("to_monday", "2026-01-11T20:00:00+00:00", "2026-01-12T00:00:00+00:00"),
        case("tolerance", "2026-01-12T00:30:00+00:00", "2026-01-12T02:00:00+00:00", tol=1),
        case("long", "2026-01-01T00:00:00+00:00", "2026-01-20T00:00:00+00:00"),
    ]
    assert run.case_weeks(cases, FAKE_FILE_START) == {
        "inside": [1], "across": [1, 2], "to_monday": [1], "tolerance": [1, 2], "long": [0, 1, 2, 3],
    }
    assert run.case_weeks(cases[:1], None) == {"inside": []}
