"""Tests of run_paid.sh (ADR-113 D7): the paid step, run only with stand-in programs and no call.

The script is driven through bash with a stand-in interpreter (``--python``) and a stand-in ``railway``
first on PATH. The stand-in interpreter logs its arguments and the NAMES of the watched variables set in
its environment (never their values), answers the ``-c`` price reads with fixed numbers and exits with a
code chosen per module. Nothing here starts a real interpreter, the Railway CLI or a paid call.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash is missing: run_paid.sh is a bash script")

SCRIPT = Path(__file__).resolve().parent / "run_paid.sh"
REPO_ROOT = Path(__file__).resolve().parents[4]

WATCHED = (
    "ANTHROPIC_API_KEY",
    "KB_EVAL_TENANT_ID",
    "KB_EVAL_GREENHOUSE_ID",
    "AI_REVIEW_EVAL_LIVE",
    "LLM_PROVIDER",
    "DATABASE_URL",
)

FAKE_KEY = "sk-ant-FAKEKEY-pc6-7f3a9c"
FAKE_TENANT = "tenant-FAKE-11aa22bb"
FAKE_GREENHOUSE = "greenhouse-FAKE-33cc44dd"
FAKE_DB = "postgresql://FAKEUSER:FAKEPASS@db.invalid:5432/prod"
GO_WORDS = "start the paid calls now"
GO_PROMPT = "Type the go words to start the paid calls (empty line: stop): "
PAID_LINE = (
    "PAID STEP: calls to Anthropic. The lines above are the plan, the cost bound and the ceiling. "
    "Nothing has been sent yet."
)
PRICE_INPUT = "3"
PRICE_OUTPUT = "15.5"

RUNNER = "tests.research.ai_review_eval.run"
PREPARE = "tests.research.control_set.ai_check.prepare"
SCORE = "tests.research.control_set.ai_check.score"

STANDIN_PY = r'''#!{exe}
import json, os, sys
CFG, LOG = {cfg!r}, {log!r}
WATCHED = {watched!r}
with open(CFG) as f:
    cfg = json.load(f)
argv = sys.argv[1:]
if argv[:1] == ["-m"]:
    module = argv[1]
elif argv[:1] == ["-c"]:
    module = "price"
else:
    module = "other"
entry = {{
    "module": module,
    "argv": argv,
    "env": [n for n in WATCHED if n in os.environ],
    "key_ok": os.environ.get("ANTHROPIC_API_KEY") == cfg["expect_key"],
    "tenant_ok": os.environ.get("KB_EVAL_TENANT_ID") == cfg["expect_tenant"],
    "greenhouse_ok": os.environ.get("KB_EVAL_GREENHOUSE_ID") == cfg["expect_greenhouse"],
    "live": os.environ.get("AI_REVIEW_EVAL_LIVE"),
}}
with open(LOG, "a") as f:
    f.write(json.dumps(entry) + "\n")
if module == "price":
    print(cfg["prices"][argv[-1]])
    sys.exit(0)
print("stand-in " + module)
sys.exit(cfg["codes"].get(module, 0))
'''

STANDIN_RAILWAY = r'''#!{bash}
for a in "$@"; do printf '%s\x1f' "$a" >> {log}; done
printf '\n' >> {log}
if [[ $# -eq 4 && "$1" == "variables" && "$2" == "--service" && "$4" == "--kv" ]]; then
  cat {lines}
  exit "$(cat {code})"
fi
exit 1
'''


def _executable(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class Harness:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.out = tmp_path / "out"
        self.out.mkdir()
        self.cfg_path = tmp_path / "standin_cfg.json"
        self.py_log = tmp_path / "python_calls.jsonl"
        self.rw_log = tmp_path / "railway_calls.log"
        self.rw_lines = tmp_path / "railway_lines.txt"
        self.rw_code = tmp_path / "railway_code.txt"
        self.cfg = {
            "codes": {PREPARE: 0, RUNNER: 0, SCORE: 0},
            "prices": {"input": PRICE_INPUT, "output": PRICE_OUTPUT},
            "expect_key": FAKE_KEY,
            "expect_tenant": FAKE_TENANT,
            "expect_greenhouse": FAKE_GREENHOUSE,
        }
        self.save()
        self.python = tmp_path / "standin_python"
        _executable(self.python, STANDIN_PY.format(
            exe=sys.executable, cfg=str(self.cfg_path), log=str(self.py_log), watched=WATCHED))
        _executable(self.bin / "railway", STANDIN_RAILWAY.format(
            bash=BASH, log=self.rw_log, lines=self.rw_lines, code=self.rw_code))
        self.railway_answer([f"ANTHROPIC_API_KEY={FAKE_KEY}"])

    def save(self) -> None:
        self.cfg_path.write_text(json.dumps(self.cfg))

    def codes(self, **by_name: int) -> None:
        names = {"prepare": PREPARE, "runner": RUNNER, "score": SCORE}
        for k, v in by_name.items():
            self.cfg["codes"][names[k]] = v
        self.save()

    def railway_answer(self, lines: list[str], code: int = 0) -> None:
        self.rw_lines.write_text("".join(line + "\n" for line in lines))
        self.rw_code.write_text(str(code))

    def run(self, *extra: str, stdin: str = "", env: dict[str, str] | None = None,
            python: str | None = None, out_dir: str | None = None,
            cwd: Path | None = None) -> subprocess.CompletedProcess:
        base = {k: v for k, v in os.environ.items()
                if k not in WATCHED and k != "AI_CHECK_PYTHON" and not k.startswith("LLM_")}
        base["PATH"] = f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}"
        base.update(env or {})
        args = [BASH, str(SCRIPT), "--out-dir", out_dir or str(self.out), "--ceiling-usd", "12",
                "--python", python or str(self.python), *extra]
        return subprocess.run(args, input=stdin, capture_output=True, text=True, env=base,
                              cwd=str(cwd or self.tmp), timeout=60)

    def calls(self) -> list[dict]:
        if not self.py_log.exists():
            return []
        return [json.loads(line) for line in self.py_log.read_text().splitlines() if line]

    def modules(self) -> list[str]:
        return [c["module"] for c in self.calls()]

    def runner_calls(self) -> list[dict]:
        return [c for c in self.calls() if c["module"] == RUNNER]

    def railway_calls(self) -> list[list[str]]:
        if not self.rw_log.exists():
            return []
        return [line.split("\x1f")[:-1] for line in self.rw_log.read_text().splitlines()]


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


TYPED_ALL = f"{FAKE_KEY}\n{FAKE_TENANT}\n{FAKE_GREENHOUSE}\n{GO_WORDS}\n"
IDS_GO = f"{FAKE_TENANT}\n{FAKE_GREENHOUSE}\n{GO_WORDS}\n"
IDS_ENV = {"KB_EVAL_TENANT_ID": FAKE_TENANT, "KB_EVAL_GREENHOUSE_ID": FAKE_GREENHOUSE}
ALL_ENV = {"ANTHROPIC_API_KEY": FAKE_KEY, **IDS_ENV}


def _runner_argv(out: Path, *tail: str) -> list[str]:
    return ["-m", RUNNER,
            "--episodes", f"{out}/episodes.json", "--cards", f"{out}/cards.json",
            "--verdicts", f"{out}/verdicts.jsonl", "--meta-out", f"{out}/run_meta.json",
            "--raw-out", f"{out}/raw.jsonl", "--go", GO_WORDS, "--ceiling-usd", "12",
            "--price-input", PRICE_INPUT, "--price-output", PRICE_OUTPUT, *tail]


# ------------------------------------------------------------------------------------- the order


@pytest.mark.parametrize("code", [1, 2])
def test_summary_check_failure_stops_before_the_key(h: Harness, code: int) -> None:
    h.codes(prepare=code)
    r = h.run("--key-from-railway", stdin=TYPED_ALL)
    assert r.returncode == code
    assert h.modules() == [PREPARE], "only the summary check may run"
    prep = h.calls()[0]["argv"]
    assert prep == ["-m", PREPARE, "--check-summary", "--out-dir", str(h.out), "--ceiling-usd", "12"]
    assert h.railway_calls() == [], "the railway stand-in must not be called"
    assert "key:" not in r.stdout + r.stderr
    assert PAID_LINE not in r.stdout
    assert GO_PROMPT not in r.stdout + r.stderr


def test_summary_check_passes_the_arm(h: Harness) -> None:
    h.codes(prepare=1)
    r = h.run("--arm", "with_repeats")
    assert r.returncode == 1
    assert h.calls()[0]["argv"] == ["-m", PREPARE, "--check-summary", "--out-dir", str(h.out),
                                    "--ceiling-usd", "12", "--arm", "with_repeats"]


@pytest.mark.parametrize("go_line", ["\n", "   \t \n", ""])
def test_empty_go_starts_no_runner(h: Harness, go_line: str) -> None:
    r = h.run("--key-from-railway", stdin=f"{FAKE_TENANT}\n{FAKE_GREENHOUSE}\n{go_line}")
    assert r.returncode == 0, r.stderr
    assert "no go: nothing was called" in r.stdout
    assert "key: found" in r.stdout
    assert GO_PROMPT in r.stderr, "the go must have been asked"
    assert RUNNER not in h.modules()
    assert SCORE not in h.modules()
    assert h.modules()[0] == PREPARE
    assert len(h.railway_calls()) == 1


def test_order_is_summary_key_ids_go_run_score(h: Harness) -> None:
    r = h.run("--key-from-railway", stdin=IDS_GO)
    assert r.returncode == 0, r.stderr
    assert h.modules() == [PREPARE, "price", "price", RUNNER, SCORE]
    out = r.stdout
    assert out.index("stand-in " + PREPARE) < out.index(PAID_LINE) < out.index("key: found") \
        < out.index("stand-in " + RUNNER) < out.index("stand-in " + SCORE) < out.index("runner exit 0")
    err = r.stderr
    assert err.index("KB_EVAL_TENANT_ID (not shown): ") < err.index("KB_EVAL_GREENHOUSE_ID (not shown): ") \
        < err.index(GO_PROMPT)


# ------------------------------------------------------------------------------------- the key


def test_key_from_railway_passes_only_the_key(h: Harness) -> None:
    h.railway_answer([
        "LLM_PROVIDER=anthropic",
        f"ANTHROPIC_API_KEY={FAKE_KEY}",
        f"DATABASE_URL={FAKE_DB}",
    ])
    r = h.run("--key-from-railway", stdin=IDS_GO)
    assert r.returncode == 0, r.stderr
    assert h.railway_calls() == [["variables", "--service", "ai-agronomist-api", "--kv"]]
    (runner,) = h.runner_calls()
    assert "ANTHROPIC_API_KEY" in runner["env"]
    assert runner["key_ok"], "the runner must get exactly the value of the ANTHROPIC_API_KEY line"
    assert "LLM_PROVIDER" not in runner["env"]
    assert "DATABASE_URL" not in runner["env"]
    for c in h.calls():
        assert "LLM_PROVIDER" not in c["env"] and "DATABASE_URL" not in c["env"]
    assert "key: found" in r.stdout
    for text in ("anthropic", FAKE_DB, "LLM_PROVIDER", "DATABASE_URL", FAKE_KEY):
        assert text not in r.stdout + r.stderr


def test_key_from_railway_uses_the_named_service(h: Harness) -> None:
    r = h.run("--key-from-railway", "--railway-service", "other-svc", stdin=IDS_GO)
    assert r.returncode == 0, r.stderr
    assert h.railway_calls() == [["variables", "--service", "other-svc", "--kv"]]


@pytest.mark.parametrize(
    "lines,code",
    [
        (["LLM_PROVIDER=anthropic", f"DATABASE_URL={FAKE_DB}"], 0),
        (["ANTHROPIC_API_KEY="], 0),
        (["ANTHROPIC_API_KEY=   "], 0),
        ([f"XANTHROPIC_API_KEY={FAKE_KEY}"], 0),
        ([f"ANTHROPIC_API_KEY={FAKE_KEY}"], 1),
    ],
    ids=["no-line", "empty", "blank", "other-name", "command-fails"],
)
def test_key_not_found_stops_before_the_go(h: Harness, lines: list[str], code: int) -> None:
    h.railway_answer(lines, code)
    r = h.run("--key-from-railway", stdin=IDS_GO)
    assert r.returncode == 2
    assert "key: not found" in r.stdout
    assert "key: found" not in r.stdout
    assert GO_PROMPT not in r.stdout + r.stderr
    assert "(not shown)" not in r.stderr, "the ids must not be asked"
    assert len(h.railway_calls()) == 1
    assert RUNNER not in h.modules()
    assert FAKE_KEY not in r.stdout + r.stderr


def test_exported_key_is_used_without_a_prompt(h: Harness) -> None:
    r = h.run(stdin=IDS_GO, env={"ANTHROPIC_API_KEY": FAKE_KEY})
    assert r.returncode == 0, r.stderr
    assert "Anthropic key (not shown): " not in r.stderr
    assert h.railway_calls() == []
    (runner,) = h.runner_calls()
    assert runner["key_ok"] and runner["tenant_ok"] and runner["greenhouse_ok"]


def test_typed_key_is_read_after_the_prompt(h: Harness) -> None:
    r = h.run(stdin=TYPED_ALL)
    assert r.returncode == 0, r.stderr
    assert "Anthropic key (not shown): " in r.stderr
    (runner,) = h.runner_calls()
    assert runner["key_ok"] and runner["tenant_ok"] and runner["greenhouse_ok"]


def test_empty_typed_key_stops_before_the_go(h: Harness) -> None:
    r = h.run(stdin=f"\n{FAKE_TENANT}\n{FAKE_GREENHOUSE}\n{GO_WORDS}\n")
    assert r.returncode == 2
    assert "key: not found" in r.stdout
    assert GO_PROMPT not in r.stderr
    assert RUNNER not in h.modules()


def test_missing_id_stops_before_the_go(h: Harness) -> None:
    r = h.run(stdin=f"{FAKE_TENANT}\n\n{GO_WORDS}\n", env={"ANTHROPIC_API_KEY": FAKE_KEY})
    assert r.returncode == 2
    assert GO_PROMPT not in r.stderr
    assert RUNNER not in h.modules()
    assert FAKE_TENANT not in r.stdout + r.stderr


@pytest.mark.parametrize("mode", ["typed", "exported", "railway"])
def test_key_and_ids_never_appear_in_output_or_arguments(h: Harness, mode: str) -> None:
    if mode == "typed":
        r = h.run(stdin=TYPED_ALL)
    elif mode == "exported":
        r = h.run(stdin=f"{GO_WORDS}\n", env=ALL_ENV)
    else:
        r = h.run("--key-from-railway", stdin=f"{GO_WORDS}\n", env=IDS_ENV)
    assert r.returncode == 0, r.stderr
    (runner,) = h.runner_calls()
    assert runner["key_ok"] and runner["tenant_ok"] and runner["greenhouse_ok"], \
        "the runner must have received the values"
    assert runner["live"] == "1"
    logged_args = json.dumps([c["argv"] for c in h.calls()])
    if h.rw_log.exists():
        logged_args += h.rw_log.read_text()
    for secret in (FAKE_KEY, FAKE_TENANT, FAKE_GREENHOUSE):
        assert secret not in r.stdout
        assert secret not in r.stderr
        assert secret not in logged_args
        for f in h.out.rglob("*"):
            assert secret not in f.read_text(errors="replace")
    # Only the runner's environment holds the four variables.
    for c in h.calls():
        if c["module"] != RUNNER:
            assert not set(c["env"]) & {"ANTHROPIC_API_KEY", "KB_EVAL_TENANT_ID", "KB_EVAL_GREENHOUSE_ID",
                                        "AI_REVIEW_EVAL_LIVE"}, c


# ------------------------------------------------------------------------------------- the run


@pytest.mark.parametrize("arm", ["no_repeats", "with_repeats", None])
def test_runner_gets_the_go_the_ceiling_the_prices_and_the_arm(h: Harness, arm: str | None) -> None:
    extra = ("--arm", arm) if arm else ()
    r = h.run(*extra, stdin=f"{GO_WORDS}\n", env=ALL_ENV)
    assert r.returncode == 0, r.stderr
    (runner,) = h.runner_calls()
    assert runner["argv"] == _runner_argv(h.out, *extra)
    assert sorted(runner["env"]) == sorted(["ANTHROPIC_API_KEY", "KB_EVAL_TENANT_ID", "KB_EVAL_GREENHOUSE_ID",
                                            "AI_REVIEW_EVAL_LIVE"])
    prices = [c["argv"] for c in h.calls() if c["module"] == "price"]
    assert [p[2:] for p in prices] == [[f"{h.out}/prepare_summary.json", "input"],
                                       [f"{h.out}/prepare_summary.json", "output"]]
    # The go text appears only as the value of --go.
    assert GO_WORDS not in r.stdout + r.stderr
    assert sum(json.dumps(c["argv"]).count(GO_WORDS) for c in h.calls()) == 1


def test_resume_is_added_only_when_a_meta_exists(h: Harness) -> None:
    r1 = h.run(stdin=f"{GO_WORDS}\n", env=ALL_ENV)
    assert r1.returncode == 0, r1.stderr
    (Path(h.out) / "run_meta.json").write_text("{}")
    r2 = h.run(stdin=f"{GO_WORDS}\n", env=ALL_ENV)
    assert r2.returncode == 0, r2.stderr
    first, second = h.runner_calls()
    assert "--resume" not in first["argv"]
    assert first["argv"] == _runner_argv(h.out)
    assert second["argv"] == _runner_argv(h.out, "--resume")


SCORE_ARGV = [
    "-m", SCORE, "--episodes", "{o}/episodes.json", "--verdicts", "{o}/verdicts.jsonl",
    "--meta", "{o}/run_meta.json", "--out-json", "{o}/ai_check_report.json",
    "--out-md", "{o}/ai_check_report.md", "--out-episodes", "{o}/ai_check_episodes.json",
]


@pytest.mark.parametrize("code,scored", [(0, True), (3, True), (1, False), (2, False)])
def test_score_runs_after_exit_0_and_3_and_not_after_1_or_2(h: Harness, code: int, scored: bool) -> None:
    h.codes(runner=code)
    r = h.run(stdin=f"{GO_WORDS}\n", env=ALL_ENV)
    assert r.returncode == code
    scores = [c for c in h.calls() if c["module"] == SCORE]
    if scored:
        assert len(scores) == 1
        assert scores[0]["argv"] == [a.format(o=h.out) for a in SCORE_ARGV]
        assert scores[0]["env"] == []
        assert h.modules()[-2:] == [RUNNER, SCORE]
    else:
        assert scores == []
        assert h.modules()[-1] == RUNNER


@pytest.mark.parametrize("code", [0, 3])
def test_score_failure_keeps_the_runners_code(h: Harness, code: int) -> None:
    h.codes(runner=code, score=4)
    r = h.run(stdin=f"{GO_WORDS}\n", env=ALL_ENV)
    assert r.returncode == code
    assert "score failed with exit 4" in r.stdout
    assert f"runner exit {code}" in r.stdout


MEANING = {
    0: "every call has a record",
    1: "failed calls remain; start the script again",
    2: "refused; nothing was called",
    3: "the run stopped itself; read the stopped line",
    5: "unexpected exit code",
}


@pytest.mark.parametrize("code", [0, 1, 2, 3, 5])
def test_script_exits_with_the_runners_code(h: Harness, code: int) -> None:
    h.codes(runner=code)
    r = h.run(stdin=f"{GO_WORDS}\n", env=ALL_ENV)
    assert r.returncode == code
    lines = r.stdout.splitlines()
    i = lines.index(f"runner exit {code}")
    assert MEANING[code] in lines[i + 1]
    for other, text in MEANING.items():
        if other != code:
            assert text not in r.stdout


def test_price_read_failure_stops_before_the_key(h: Harness) -> None:
    h.cfg["prices"] = {"input": "", "output": ""}
    h.save()
    r = h.run("--key-from-railway", stdin=IDS_GO)
    assert r.returncode == 2
    assert "prices could not be read" in r.stderr
    assert h.railway_calls() == []
    assert RUNNER not in h.modules()


# ------------------------------------------------------------------------------------- the rules


@pytest.mark.parametrize("where", ["absolute", "relative-dot", "root"])
def test_out_dir_inside_the_repository_is_refused(h: Harness, where: str) -> None:
    target = REPO_ROOT / "tests" / "research" / "control_set" / "ai_check" / "pc6_never_created"
    if where == "absolute":
        r = h.run(stdin=TYPED_ALL, out_dir=str(target))
    elif where == "relative-dot":
        r = h.run(stdin=TYPED_ALL, out_dir="pc6_never_created", cwd=target.parent)
    else:
        r = h.run(stdin=TYPED_ALL, out_dir=str(REPO_ROOT))
    assert r.returncode == 2
    assert "inside the repository" in r.stderr
    assert h.calls() == [], "nothing may start"
    assert not target.exists()


def test_out_dir_beside_the_repository_is_not_refused(h: Harness) -> None:
    # A sibling whose name starts with the root's name is outside it (never created: stand-ins write nothing).
    sibling = Path(str(REPO_ROOT) + "_pc6_sibling_never_created")
    r = h.run(stdin=f"{GO_WORDS}\n", env=ALL_ENV, out_dir=str(sibling))
    assert r.returncode == 0, r.stderr
    assert "inside the repository" not in r.stderr
    assert h.modules() == [PREPARE, "price", "price", RUNNER, SCORE]
    assert not sibling.exists()


def test_unknown_option_exits_2_with_the_usage(h: Harness) -> None:
    r = h.run("--bogus", stdin=TYPED_ALL)
    assert r.returncode == 2
    assert "unknown option: --bogus" in r.stderr
    assert "usage:" in r.stderr
    assert h.calls() == []


@pytest.mark.parametrize("args", [["--arm", "both"], ["--arm"], ["--railway-service"]])
def test_bad_option_values_exit_2(h: Harness, args: list[str]) -> None:
    r = h.run(*args, stdin=TYPED_ALL)
    assert r.returncode == 2
    assert "usage:" in r.stderr
    assert h.calls() == []


def test_missing_required_options_exit_2() -> None:
    r = subprocess.run([BASH, str(SCRIPT), "--out-dir", "/tmp/pc6_none"], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=30)
    assert r.returncode == 2
    assert "--ceiling-usd are required" in r.stderr


def test_help_first_line_says_paid_and_started_by_eugene() -> None:
    r = subprocess.run([BASH, str(SCRIPT), "--help"], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=30)
    assert r.returncode == 0
    first = r.stdout.splitlines()[0]
    assert "PAID calls" in first
    assert "started only by Eugene" in first


def test_missing_interpreter_exits_2(h: Harness, tmp_path: Path) -> None:
    r = h.run(stdin=TYPED_ALL, python=str(tmp_path / "no_such_python"))
    assert r.returncode == 2
    assert "interpreter was not found" in r.stderr
    assert h.railway_calls() == []


def test_interpreter_defaults_to_ai_check_python(h: Harness) -> None:
    base = {k: v for k, v in os.environ.items() if k not in WATCHED and not k.startswith("LLM_")}
    base.update(ALL_ENV, AI_CHECK_PYTHON=str(h.python))
    r = subprocess.run([BASH, str(SCRIPT), "--out-dir", str(h.out), "--ceiling-usd", "12"],
                       input=f"{GO_WORDS}\n", capture_output=True, text=True, env=base, timeout=60)
    assert r.returncode == 0, r.stderr
    assert h.modules() == [PREPARE, "price", "price", RUNNER, SCORE]


def test_failing_interpreter_stops_at_the_summary_check(tmp_path: Path) -> None:
    false = shutil.which("false") or "/bin/false"
    r = subprocess.run([BASH, str(SCRIPT), "--out-dir", str(tmp_path / "none"), "--ceiling-usd", "12",
                        "--python", false], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       timeout=30)
    assert r.returncode != 0
    assert "key:" not in r.stdout + r.stderr
    assert GO_PROMPT not in r.stdout + r.stderr


def test_script_has_no_xtrace_and_no_export_of_the_key() -> None:
    text = SCRIPT.read_text()
    assert text.startswith("#!/usr/bin/env bash\n")
    assert re.search(r"^set -euo pipefail$", text, re.M)
    assert not re.search(r"set\s+-[a-z]*x", text), "no xtrace"
    assert not re.search(r"set\s+-o\s+xtrace", text)
    assert not re.search(r"export\s+ANTHROPIC_API_KEY", text)
    assert not re.search(r"export\s+KB_EVAL_", text)
    assert "railway run" not in text
    key_vars = r"(api_key|env_key|ANTHROPIC_API_KEY|tenant_id|greenhouse_id|env_tenant|env_greenhouse)"
    for line in text.splitlines():
        if re.search(r"\b(echo|printf)\b", line):
            assert not re.search(r"\$\{?" + key_vars + r"\b", line), line
    # The four variables go to the runner as a command prefix.
    assert re.search(r'^AI_REVIEW_EVAL_LIVE=1 ANTHROPIC_API_KEY="\$api_key" KB_EVAL_TENANT_ID=', text, re.M)
    assert re.search(r"^trap 'unset api_key tenant_id greenhouse_id GO\b.*' EXIT$", text, re.M)
    assert SCRIPT.stat().st_mode & stat.S_IXUSR, "run_paid.sh must be executable"
