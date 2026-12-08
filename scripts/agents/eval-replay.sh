#!/usr/bin/env bash
# eval-replay.sh — replay a closed task with the current orchestration and
# score it against held-out reference tests.
#
# Usage: scripts/agents/eval-replay.sh <case-id|all> [--model M] [--keep]
#   e.g. scripts/agents/eval-replay.sh E143
#
# For each case in .agents/evals/cases/<id>.json:
#   1. fresh worktree on the case's base_ref (the parent of the reference merge)
#   2. worker run via dispatch.sh, then the verifier (current agents, hooks, briefs)
#   3. the reference commit's test files are copied in under new names
#      (held out: the worker never saw them) and run against the worker's code
#   4. one result line in tasks/evals/results.jsonl; the dispatches also land in
#      .agents/runs.jsonl, so scripts/agents/report.sh covers eval runs too
#
# Runs in the FOREGROUND for a human at a terminal (it waits on the agents).
# Replays cost real tokens: run one case first.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"
CASES_DIR=".agents/evals/cases"
OUT_DIR="tasks/evals"
POLL_SECONDS=30
TIMEOUT_SECONDS=7200
MODEL_ARGS=(); KEEP=false

CASE="${1:-}"; shift || true
[[ -n "$CASE" ]] || { echo "usage: $0 <case-id|all> [--model M] [--keep]" >&2; exit 1; }
while [[ $# -gt 0 ]]; do
  case "$1" in
    --model) MODEL_ARGS=(--model "$2"); shift 2 ;;
    --keep) KEEP=true; shift ;;
    *) echo "unknown argument $1" >&2; exit 1 ;;
  esac
done

wait_for() {  # wait_for <file>
  local waited=0
  until [[ -s "$1" ]]; do
    (( waited >= TIMEOUT_SECONDS )) && { echo "timeout waiting for $1" >&2; return 1; }
    sleep "$POLL_SECONDS"; waited=$(( waited + POLL_SECONDS ))
  done
}

replay_one() {
  local id="$1" case_file="$CASES_DIR/$1.json"
  [[ -f "$case_file" ]] || { echo "no case $case_file" >&2; return 1; }
  mkdir -p "$OUT_DIR"
  local tasks_file="$OUT_DIR/$id.tasks.json"
  python3 - "$case_file" "$tasks_file" <<'PY'
import json, sys
case = json.load(open(sys.argv[1]))
json.dump({"version": 1, "goal": f"eval replay {case['id']}", "tasks": [case]}, open(sys.argv[2], "w"), indent=2)
PY
  export AGENT_TASKS_FILE="$REPO_ROOT/$tasks_file"

  local worktree=".claude/worktrees/$id" branch="agent/$id"
  git worktree remove --force "$worktree" 2>/dev/null || true
  git branch -D "$branch" 2>/dev/null || true
  rm -f "tasks/done/worker-$id.json" "tasks/done/verifier-$id.json"

  local started; started="$(date +%s)"
  # Explicit returns: `replay_one || true` below disables set -e in here.
  scripts/agents/dispatch.sh worker "$id" "${MODEL_ARGS[@]}" || return 1
  wait_for "tasks/done/worker-$id.json" || return 1
  scripts/agents/dispatch.sh verifier "$id" || return 1
  wait_for "tasks/done/verifier-$id.json" || return 1

  # Held-out reference tests, renamed so they cannot collide with the worker's.
  local reference; reference="$(python3 "$REPO_ROOT/scripts/agents/tasktool.py" show "$id" reference_commit)"
  local hidden=() web_hidden=()
  while read -r test_path; do
    [[ -z "$test_path" ]] && continue
    local dir name target
    dir="$(dirname "$test_path")"; name="$(basename "$test_path")"
    if [[ "$name" == test_*.py ]]; then target="$dir/test_zzref_${name#test_}"; else target="$dir/zzref.$name"; fi
    git -C "$worktree" show "$reference:$test_path" > "$worktree/$target" || return 1
    if [[ "$target" == web/* ]]; then web_hidden+=("${target#web/}"); else hidden+=("$target"); fi
  done < <(python3 -c 'import json,sys; print("\n".join(json.load(open(sys.argv[1]))["hidden_tests"]))' "$case_file")

  local ref_status=0
  if (( ${#hidden[@]} > 0 )); then
    (cd "$worktree" && "$REPO_ROOT/scripts/agents/venv-python.sh" -m pytest -q -p no:randomly "${hidden[@]}") \
      > "$OUT_DIR/$id.reference.log" 2>&1 || ref_status=$?
  fi
  if (( ${#web_hidden[@]} > 0 )) && (( ref_status == 0 )); then
    local bin="$REPO_ROOT/web/node_modules/.bin"
    (cd "$worktree/web" && "$bin/vitest" run "${web_hidden[@]}") >> "$OUT_DIR/$id.reference.log" 2>&1 || ref_status=$?
  fi
  (cd "$worktree" && rm -f "${hidden[@]}" "${web_hidden[@]/#/web/}")

  python3 - "$id" "$started" "$ref_status" "$tasks_file" >> "$OUT_DIR/results.jsonl" <<'PY'
import json, sys, time
case_id, started, ref_status, tasks_file = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
def load(path):
    try:
        return json.load(open(path))
    except Exception:
        return {}
worker = load(f"tasks/done/worker-{case_id}.json")
verdict = load(f"tasks/done/verifier-{case_id}.json")
task = load(tasks_file).get("tasks", [{}])[0]
print(json.dumps({
    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "case": case_id,
    "worker_status": worker.get("status"),
    "verdict": verdict.get("verdict"),
    "failure_type": verdict.get("failure_type"),
    "reference_tests": "PASS" if ref_status == 0 else "FAIL",
    # A verifier PASS with red reference tests is the costly case: a false pass.
    "false_pass": verdict.get("verdict") == "PASS" and ref_status != 0,
    "attempts": task.get("attempts"),
    "duration_s": int(time.time()) - started,
}))
PY
  tail -1 "$OUT_DIR/results.jsonl"
  if ! $KEEP; then
    git worktree remove --force "$worktree" 2>/dev/null || true
    git branch -D "$branch" 2>/dev/null || true
  fi
  unset AGENT_TASKS_FILE
}

if [[ "$CASE" == "all" ]]; then
  for file in "$CASES_DIR"/E*.json; do
    replay_one "$(basename "$file" .json)" || echo "eval-replay: $(basename "$file" .json) did not complete" >&2
  done
else
  replay_one "$CASE"
fi
