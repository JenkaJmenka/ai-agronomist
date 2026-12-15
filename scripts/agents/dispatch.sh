#!/usr/bin/env bash
# dispatch.sh — the only way the orchestrator starts an agent.
#
# Usage:
#   scripts/agents/dispatch.sh worker        <task-id> [--model M] [--decision "quote"] [--dry-run]
#   scripts/agents/dispatch.sh verifier      <task-id> [--decision "quote"] [--dry-run]
#   scripts/agents/dispatch.sh architect     --goal "text"  [--dry-run]
#   scripts/agents/dispatch.sh code-reviewer --target NAME  [--dry-run]
#   scripts/agents/dispatch.sh tech-lead     --target NAME --brief FILE [--dry-run]
#   scripts/agents/dispatch.sh agronomist    --target NAME --brief FILE [--dry-run]
#
# Environment:
#   AGENT_BASE_REF  base ref when the task has no base_ref field (default
#                   origin/main). A task's base_ref (worker/verifier) wins over
#                   it. The one effective ref is used for the dependency check,
#                   the new worktree, the code-reviewer diff, the verifier's
#                   diff base, and is exported to the agent as AGENT_BASE_REF.
#   --decision      worker/verifier only: appends, after one blank line, the
#                   line "Orchestrator brief: decision by Eugene: <quote>" to
#                   the rendered brief, verbatim. Goes nowhere else.
#
# What it does, so the orchestrator never improvises it:
#   * renders the brief from .agents/templates/ and .agents/tasks.json
#   * one task = one worktree (.claude/worktrees/<id>, branch agent/<id>)
#   * enforces the retry policy (see docs/agents/ORCHESTRATION.md)
#   * runs `claude --print` in the BACKGROUND with --permission-mode acceptEdits,
#     the agent's own tool list, and AGENT_ROLE / AGENT_FILES_SCOPE set for the
#     PreToolUse scope guard — never --dangerously-skip-permissions. Hooks
#     always come from the main checkout (--settings + AGENT_MAIN_CHECKOUT),
#     so a worktree on an old base still runs the current gates
#   * always leaves a done signal in tasks/done/<role>-<id>.json, even on crash
#   * updates status / passes / attempts in .agents/tasks.json
#   * appends one line per run to .agents/runs.jsonl (gitignored)
#
# Prints the background PID. Start the watcher with the printed signal name:
#   nohup bash scripts/agent-watcher.sh "$SESSION_ID" worker-T1 >> tasks/watcher.log 2>&1 &

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"
TASKTOOL=(python3 "$REPO_ROOT/scripts/agents/tasktool.py")
DONE_DIR="$REPO_ROOT/tasks/done"
LOG_DIR="$REPO_ROOT/tasks/logs"
RUNS_FILE="$REPO_ROOT/.agents/runs.jsonl"
MAX_SAME_MODEL_FAILURES=2   # after 2 verifier FAILs: stronger model or escalate
MAX_TOTAL_FAILURES=3        # after 3 FAILs: escalate to Eugene, no more runs

die() { echo "dispatch: $*" >&2; exit 1; }

ROLE="${1:-}"; shift || true
[[ -n "$ROLE" ]] || die "usage: see header of $0"
TASK_ID=""; MODEL_OVERRIDE=""; GOAL=""; TARGET=""; BRIEF_FILE=""; DRY_RUN=false
DECISION=""; DECISION_SET=false
if [[ "$ROLE" == "worker" || "$ROLE" == "verifier" ]]; then
  TASK_ID="${1:-}"; shift || true
  [[ -n "$TASK_ID" ]] || die "$ROLE needs a task id"
fi
while [[ $# -gt 0 ]]; do
  case "$1" in
    --model)  MODEL_OVERRIDE="$2"; shift 2 ;;
    --goal)   GOAL="$2"; shift 2 ;;
    --target) TARGET="$2"; shift 2 ;;
    --brief)  BRIEF_FILE="$2"; shift 2 ;;
    --decision)
      [[ $# -ge 2 ]] || die "--decision needs a quote"
      DECISION="$2"; DECISION_SET=true; shift 2 ;;
    --dry-run) DRY_RUN=true; shift ;;
    *) die "unknown argument: $1" ;;
  esac
done
if $DECISION_SET; then
  [[ "$ROLE" == "worker" || "$ROLE" == "verifier" ]] \
    || die "--decision is accepted for the roles worker and verifier only, not $ROLE"
  [[ -n "$DECISION" ]] || die "--decision needs a non-empty quote"
fi

agent_field() {  # agent_field <agent> <frontmatter key>
  awk -F': ' -v key="$2" '/^---/{c++; next} c==1 && $1==key {print $2}' \
    ".claude/agents/$1.md" | tr -d '\r '
}
agent_tools() {  # comma-separated tool list from the frontmatter
  awk '/^---/{c++; next} c==1 && /^tools:/{t=1; next} c==1 && t && /^  - /{sub(/^  - /,""); printf "%s%s", sep, $0; sep=","; next} c==1 && t && !/^  - /{t=0}' \
    ".claude/agents/$1.md"
}
agent_body() { awk '/^---/{c++; next} c>=2' ".claude/agents/$1.md"; }

mkdir -p "$DONE_DIR" "$LOG_DIR"

# The one effective base ref, resolved before anything uses it: the task's
# base_ref (worker/verifier only; '', 'None', 'null' = not set), else a
# non-empty AGENT_BASE_REF from the environment, else origin/main.
TASK_BASE=""
if [[ "$ROLE" == "worker" || "$ROLE" == "verifier" ]]; then
  "${TASKTOOL[@]}" show "$TASK_ID" >/dev/null
  TASK_BASE="$("${TASKTOOL[@]}" show "$TASK_ID" base_ref)"
  [[ "$TASK_BASE" == "None" || "$TASK_BASE" == "null" ]] && TASK_BASE=""
fi
if [[ -n "$TASK_BASE" ]]; then
  BASE_REF="$TASK_BASE"
elif [[ -n "${AGENT_BASE_REF:-}" ]]; then
  BASE_REF="$AGENT_BASE_REF"
else
  BASE_REF="origin/main"
fi
AGENT_BASE_REF="$BASE_REF"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
WORKDIR="$REPO_ROOT"
ATTEMPT=0

case "$ROLE" in
  worker|verifier)
    "${TASKTOOL[@]}" show "$TASK_ID" >/dev/null
    WORKTREE="$REPO_ROOT/.claude/worktrees/$TASK_ID"
    BRANCH="agent/$TASK_ID"
    ATTEMPT="$("${TASKTOOL[@]}" show "$TASK_ID" attempts)"
    SIGNAL="$ROLE-$TASK_ID"
    DONE_FILE="$DONE_DIR/$SIGNAL.json"
    if [[ "$ROLE" == "worker" ]]; then
      AGENT="$("${TASKTOOL[@]}" show "$TASK_ID" assignee)"
      TASK_MODEL="$("${TASKTOOL[@]}" show "$TASK_ID" assignee_model)"
      MODEL="${MODEL_OVERRIDE:-$TASK_MODEL}"
      # Retry policy — deterministic, so the orchestrator cannot drift from it.
      if (( ATTEMPT >= MAX_TOTAL_FAILURES )); then
        "${TASKTOOL[@]}" update "$TASK_ID" status=escalated >/dev/null
        die "$TASK_ID failed verification $ATTEMPT times — escalate to Eugene with tasks/done/verifier-$TASK_ID.json. Do not fix it yourself."
      fi
      if (( ATTEMPT >= MAX_SAME_MODEL_FAILURES )) && [[ "$MODEL" == "$TASK_MODEL" ]]; then
        die "$TASK_ID failed verification $ATTEMPT times on $TASK_MODEL — rerun with --model <stronger model> or escalate to Eugene."
      fi
      DEPENDS="$("${TASKTOOL[@]}" show "$TASK_ID" depends_on)"
      python3 - "$DEPENDS" "$BASE_REF" <<'PY' || die "a dependency of $TASK_ID has not passed or is not merged into $BASE_REF"
import json, sys, subprocess
deps = json.loads(sys.argv[1])
base_ref = sys.argv[2]
for dep in deps:
    passes = subprocess.run([sys.executable, "scripts/agents/tasktool.py", "show", dep, "passes"],
                            capture_output=True, text=True).stdout.strip()
    if passes != "true":
        print(f"dispatch: dependency {dep} has passes={passes}", file=sys.stderr)
        sys.exit(1)
    # A dependent task starts from the base ref, so its dependency must be merged into it.
    merged = subprocess.run(["git", "merge-base", "--is-ancestor", f"agent/{dep}", base_ref],
                            capture_output=True).returncode == 0
    if not merged:
        print(f"dispatch: dependency {dep} passed but agent/{dep} is not merged into {base_ref} yet", file=sys.stderr)
        sys.exit(1)
PY
      SCOPE="$(python3 -c 'import json,sys; print(":".join(json.loads(sys.argv[1])))' \
        "$("${TASKTOOL[@]}" show "$TASK_ID" files_scope)")"
      SCOPE="$SCOPE:.agents/wip/:$DONE_FILE"
      EVIDENCE_ARGS=()
      if (( ATTEMPT > 0 )) && [[ -f "$DONE_DIR/verifier-$TASK_ID.json" ]] \
         && ! grep -qE '"failure_type": *"(no_verdict|verifier_modified_tree)"' "$DONE_DIR/verifier-$TASK_ID.json"; then
        cp "$DONE_DIR/verifier-$TASK_ID.json" "$LOG_DIR/evidence-$TASK_ID-$ATTEMPT.json"
        EVIDENCE_ARGS=(--evidence "$LOG_DIR/evidence-$TASK_ID-$ATTEMPT.json")
      fi
      BRIEF="$("${TASKTOOL[@]}" render worker "$TASK_ID" --worktree "$WORKTREE" \
        --branch "$BRANCH" --done-file "$DONE_FILE" --attempt "$ATTEMPT" \
        --model "$MODEL" --base "$BASE_REF" "${EVIDENCE_ARGS[@]}")"
    else
      AGENT="verifier"
      MODEL="${MODEL_OVERRIDE:-$(agent_field verifier model)}"
      [[ -d "$WORKTREE" ]] || die "no worktree for $TASK_ID — dispatch the worker first"
      SCOPE="$DONE_FILE"
      BRIEF="$("${TASKTOOL[@]}" render verifier "$TASK_ID" --worktree "$WORKTREE" \
        --branch "$BRANCH" --done-file "$DONE_FILE" --base "$BASE_REF")"
    fi
    if $DECISION_SET; then
      # Appended after rendering, verbatim: no template substitution, no expansion.
      BRIEF="$BRIEF"$'\n\n'"Orchestrator brief: decision by Eugene: $DECISION"
    fi
    WORKDIR="$WORKTREE"
    ;;
  architect)
    [[ -n "$GOAL" ]] || die "architect needs --goal"
    AGENT="architect"; MODEL="${MODEL_OVERRIDE:-$(agent_field architect model)}"
    TASK_ID="plan"; SIGNAL="architect-$STAMP"; DONE_FILE="$DONE_DIR/$SIGNAL.json"
    SCOPE="docs/architecture/:.agents/tasks.json:$DONE_FILE"
    BRIEF="Goal: $GOAL

Produce the ADR(s) and the tasks in .agents/tasks.json as your agent file says.
The schema is in .agents/README.md; dispatch.sh validates your tasks.json after you finish.
When done, write {\"agent\":\"architect\",\"status\":\"done\",\"tasks\":[ids],\"adrs\":[paths]} to $DONE_FILE.
If blocked, write {\"agent\":\"architect\",\"status\":\"blocked\",\"reason\":\"...\"} there."
    ;;
  code-reviewer|tech-lead|agronomist)
    [[ -n "$TARGET" ]] || die "$ROLE needs --target"
    AGENT="$ROLE"; MODEL="${MODEL_OVERRIDE:-$(agent_field "$ROLE" model)}"
    SAFE_TARGET="${TARGET//[^A-Za-z0-9._-]/-}"
    TASK_ID="$SAFE_TARGET"; SIGNAL="$ROLE-$SAFE_TARGET"; DONE_FILE="$DONE_DIR/$SIGNAL.json"
    if [[ "$ROLE" == "code-reviewer" ]]; then
      SCOPE="docs/review/:$DONE_FILE"
      REVIEW_DIFF="$LOG_DIR/review-$SAFE_TARGET.diff"
      $DRY_RUN || git diff "$BASE_REF...$TARGET" > "$REVIEW_DIFF"
      BRIEF="Review the change on branch $TARGET. The full diff against $BASE_REF is in $REVIEW_DIFF (read it; read any file it touches). Write docs/review/$SAFE_TARGET.md.
Then write {\"agent\":\"code-reviewer\",\"status\":\"done\",\"verdict\":\"PASS|PASS WITH NOTES|NEEDS FIXES\",\"output\":\"docs/review/$SAFE_TARGET.md\"} to $DONE_FILE."
    elif [[ "$ROLE" == "agronomist" ]]; then
      # Review role in the main checkout: one report under docs/agronomy/ only.
      [[ -n "$BRIEF_FILE" && -f "$BRIEF_FILE" ]] || die "agronomist needs --brief FILE"
      SCOPE="docs/agronomy/:$DONE_FILE"
      BRIEF="$(cat "$BRIEF_FILE")

Write your one report to docs/agronomy/$SAFE_TARGET.md.
When done, write {\"agent\":\"agronomist\",\"status\":\"done\",\"output\":\"docs/agronomy/$SAFE_TARGET.md\"} to $DONE_FILE."
    else
      [[ -n "$BRIEF_FILE" && -f "$BRIEF_FILE" ]] || die "tech-lead needs --brief FILE"
      SCOPE="docs/refactor/:$DONE_FILE"
      BRIEF="$(cat "$BRIEF_FILE")

When done, write {\"agent\":\"tech-lead\",\"status\":\"done\",\"output\":\"docs/refactor/...\"} to $DONE_FILE."
    fi
    ;;
  *) die "unknown role $ROLE (worker|verifier|architect|code-reviewer|tech-lead|agronomist)" ;;
esac

[[ -n "$MODEL" ]] || die "no model for $AGENT"
TOOLS="$(agent_tools "$AGENT")"
SYSTEM="$(agent_body "$AGENT")"
LOG_FILE="$LOG_DIR/$SIGNAL-$STAMP.json"

if $DRY_RUN; then
  echo "== dispatch dry run: role=$ROLE agent=$AGENT model=$MODEL attempt=$ATTEMPT"
  echo "== workdir=$WORKDIR"
  echo "== base ref=$BASE_REF"
  echo "== tools=$TOOLS"
  echo "== AGENT_FILES_SCOPE=$SCOPE"
  echo "== done signal=$DONE_FILE (watcher name: $SIGNAL)"
  echo "== brief:"; printf '%s\n' "$BRIEF"
  exit 0
fi

# Fail fast if the agent CLI cannot authenticate (e.g. a cloud session without
# CLAUDE_CODE_OAUTH_TOKEN / ANTHROPIC_API_KEY): otherwise the run dies in the
# background and leaves only a "no done signal" file. See docs/agents/ORCHESTRATION.md.
if ! claude auth status 2>/dev/null | grep -q '"loggedIn": *true' \
   && [[ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" && -z "${ANTHROPIC_API_KEY:-}" ]]; then
  die "the claude CLI is not signed in here. Run 'claude auth login', or set CLAUDE_CODE_OAUTH_TOKEN (from 'claude setup-token') or ANTHROPIC_API_KEY in this environment's settings."
fi

if [[ "$ROLE" == "worker" && ! -d "$WORKTREE" ]]; then
  # Fetch the base ref's own branch when it is a remote-tracking ref; a local
  # branch or a commit id needs no fetch.
  if [[ "$BASE_REF" == origin/* ]]; then
    git fetch origin "${BASE_REF#origin/}" --quiet
  fi
  if git show-ref --verify --quiet "refs/heads/$BRANCH"; then
    git worktree add "$WORKTREE" "$BRANCH" >/dev/null
  else
    git worktree add -b "$BRANCH" "$WORKTREE" "$BASE_REF" >/dev/null
  fi
fi

rm -f "$DONE_FILE"
case "$ROLE" in
  worker)   "${TASKTOOL[@]}" update "$TASK_ID" status=in_progress >/dev/null ;;
  verifier) "${TASKTOOL[@]}" update "$TASK_ID" status=in_review >/dev/null ;;
esac
BEFORE_STATUS=""
[[ "$ROLE" == "verifier" ]] && BEFORE_STATUS="$(git -C "$WORKDIR" status --short; git -C "$WORKDIR" rev-parse HEAD)"

run_agent() {
  local started ended exit_code=0
  started="$(date +%s)"
  (
    cd "$WORKDIR"
    AGENT_ROLE="$ROLE" AGENT_NAME="$AGENT" AGENT_TASK_ID="$TASK_ID" \
    AGENT_FILES_SCOPE="$SCOPE" AGENT_MAIN_CHECKOUT="$REPO_ROOT" AGENT_BASE_REF="$AGENT_BASE_REF" \
    claude --model "$MODEL" --print --output-format json \
      --permission-mode acceptEdits \
      --tools "$TOOLS" --allowedTools "$TOOLS" \
      --add-dir "$DONE_DIR" --add-dir "$LOG_DIR" \
      --settings "$REPO_ROOT/.claude/settings.json" \
      --append-system-prompt "$SYSTEM" \
      "$BRIEF" < /dev/null > "$LOG_FILE" 2>&1
  ) || exit_code=$?
  ended="$(date +%s)"

  if [[ ! -s "$DONE_FILE" ]]; then
    printf '{"agent":"%s","task":"%s","status":"failed","reason":"no done signal (exit %s), log %s"}\n' \
      "$AGENT" "$TASK_ID" "$exit_code" "$LOG_FILE" > "$DONE_FILE"
  fi

  # The architect has no shell: validate its tasks.json here.
  if [[ "$ROLE" == "architect" ]] && ! AGENT_ROLE=architect python3 "$REPO_ROOT/scripts/agents/tasktool.py" check > "$LOG_DIR/$SIGNAL.check.log" 2>&1; then
    printf '{"agent":"architect","status":"failed","reason":"tasks.json failed validation, see %s"}\n' "$LOG_DIR/$SIGNAL.check.log" > "$DONE_FILE"
  fi

  # A verifier that changed the tree is not independent: void its verdict.
  if [[ "$ROLE" == "verifier" ]]; then
    local after_status
    after_status="$(git -C "$WORKDIR" status --short; git -C "$WORKDIR" rev-parse HEAD)"
    if [[ "$after_status" != "$BEFORE_STATUS" ]]; then
      printf '{"verdict":"FAIL","failure_type":"verifier_modified_tree","evidence":[],"summary":"verifier changed the worktree; verdict void — re-dispatch the verifier"}\n' > "$DONE_FILE"
    fi
  fi

  python3 "$REPO_ROOT/scripts/agents/record-run.py" \
    --runs "$RUNS_FILE" --log "$LOG_FILE" --done "$DONE_FILE" \
    --role "$ROLE" --agent "$AGENT" --task "$TASK_ID" --model "$MODEL" \
    --attempt "$ATTEMPT" --duration "$(( ended - started ))" --exit-code "$exit_code" \
    --apply-state || true
}

run_agent > "$LOG_DIR/$SIGNAL-$STAMP.wrapper.log" 2>&1 &
AGENT_PID=$!
disown "$AGENT_PID" 2>/dev/null || true
echo "Dispatched $AGENT as $ROLE for $TASK_ID (PID $AGENT_PID) on $MODEL, base ref $BASE_REF — signal: $SIGNAL"
