#!/usr/bin/env bash
# affected-tests.sh — run only the checks the current change can affect.
#
# Usage: scripts/agents/affected-tests.sh [--full] [--budget SECONDS] [--list]
#
# Changed files:
#   always            uncommitted changes (git status)
#   --full or AGENT_ROLE set   plus the branch diff against
#                     merge-base(${AGENT_BASE_REF:-origin/main})
# Python:
#   changed tests/**/test_*.py run directly; a changed src/<pkg>/<mod>.py runs
#   tests named test_<mod>*.py and tests that import src.<pkg>.<mod> (max 25).
#   --full also adds tests/parity when scoring code changed (src/models/,
#   src/live/scoring.py, src/api/services/comprehensive_pipeline.py).
# web/:
#   biome check on changed TS/JS files, then `tsc --noEmit`.
#
# Exit: 0 green or nothing to check · 1 a check failed (or collected 0 tests)
#       3 budget exceeded (callers decide; the Stop gate does not block on it)
#
# This is a fast check. The CI full suite is the merge gate.
set -uo pipefail

FULL=false; BUDGET=0; LIST_ONLY=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    --full) FULL=true; shift ;;
    --budget) BUDGET="$2"; shift 2 ;;
    --list) LIST_ONLY=true; shift ;;
    *) echo "affected-tests: unknown argument $1" >&2; exit 2 ;;
  esac
done

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
START=$(date +%s)
MAX_IMPORTERS=25

changed_files() {
  git status --porcelain --untracked-files=all | awk '{print $NF}'
  if $FULL || [[ -n "${AGENT_ROLE:-}" ]]; then
    local base
    base="$(git merge-base "${AGENT_BASE_REF:-origin/main}" HEAD 2>/dev/null || true)"
    [[ -n "$base" ]] && git diff --name-only "$base" HEAD
  fi
}
# Deleted src modules stay in the list: their importers must still run.
mapfile -t CHANGED < <(changed_files | sort -u | while read -r f; do [[ -e "$f" || "$f" == src/*.py ]] && echo "$f"; done)

remaining() {  # seconds left in the budget; 0 budget means unlimited
  if (( BUDGET == 0 )); then echo 0; return; fi
  local left=$(( BUDGET - ( $(date +%s) - START ) ))
  (( left < 1 )) && left=1
  echo "$left"
}
run_limited() {  # run_limited <cmd...>; exit 124 on timeout
  if (( BUDGET == 0 )); then "$@"; else timeout "$(remaining)" "$@"; fi
}

declare -A TESTS=()
SCORING=false
WEB_FILES=()
for f in "${CHANGED[@]}"; do
  case "$f" in
    tests/*/test_*.py|tests/test_*.py) TESTS["$f"]=1 ;;
    src/*.py)
      [[ "$f" == src/models/* || "$f" == src/live/scoring.py || "$f" == src/api/services/comprehensive_pipeline.py ]] && SCORING=true
      mod="$(basename "$f" .py)"
      if [[ "$mod" != "__init__" ]]; then
        while read -r t; do [[ -n "$t" ]] && TESTS["$t"]=1; done < <(find tests -name "test_${mod}*.py" -not -path 'tests/load/*' 2>/dev/null)
      fi
      dotted="${f%.py}"; dotted="${dotted%/__init__}"; dotted="${dotted//\//.}"
      pkg="${dotted%.*}"; leaf="${dotted##*.}"
      while read -r t; do [[ -n "$t" ]] && TESTS["$t"]=1; done < <(
        grep -rlE --include='test_*.py' "(${dotted//./\\.}([^a-zA-Z0-9_]|$)|from ${pkg//./\\.} import .*\\b${leaf}\\b)" tests 2>/dev/null \
          | grep -v '^tests/load/' | head -n "$MAX_IMPORTERS")
      ;;
    web/*.ts|web/*.tsx|web/*.js|web/*.jsx)
      [[ "$f" == */api-types.gen.ts ]] || WEB_FILES+=("$f") ;;
  esac
done
TEST_LIST=("${!TESTS[@]}")
if $FULL && $SCORING && [[ -d tests/parity ]]; then TEST_LIST+=("tests/parity"); fi

if $LIST_ONLY; then
  printf 'python: %s\n' "${TEST_LIST[@]:-}"; printf 'web: %s\n' "${WEB_FILES[@]:-}"; exit 0
fi
if (( ${#TEST_LIST[@]} == 0 && ${#WEB_FILES[@]} == 0 )); then
  echo "affected-tests: nothing to check (${#CHANGED[@]} changed files, none mapped)"
  exit 0
fi

STATUS=0
note_result() {  # note_result <label> <exit code>
  case "$2" in
    0) echo "affected-tests: $1 OK" ;;
    124) echo "affected-tests: $1 exceeded the ${BUDGET}s budget"; (( STATUS == 0 )) && STATUS=3 ;;
    5) echo "affected-tests: $1 collected 0 tests — that is a FAIL, not a pass"; STATUS=1 ;;
    *) echo "affected-tests: $1 FAILED (exit $2)"; STATUS=1 ;;
  esac
}

if (( ${#TEST_LIST[@]} > 0 )); then
  echo "affected-tests: pytest ${TEST_LIST[*]}"
  run_limited "$SCRIPT_DIR/venv-python.sh" -m pytest -q -p no:randomly --no-header -x "${TEST_LIST[@]}" 2>&1 | tail -n 40
  note_result "pytest" "${PIPESTATUS[0]}"
fi

if (( ${#WEB_FILES[@]} > 0 )) && (( STATUS != 1 )); then
  MAIN="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"
  BIN=""
  for d in "$ROOT/web/node_modules/.bin" "$MAIN/web/node_modules/.bin"; do [[ -x "$d/biome" ]] && { BIN="$d"; break; }; done
  if [[ -z "$BIN" ]]; then
    echo "affected-tests: web/ changed but no biome/tsc binaries (run: pnpm --dir web install)"; STATUS=1
  else
    rel=("${WEB_FILES[@]#web/}")
    (cd web && run_limited "$BIN/biome" check --files-ignore-unknown=true --no-errors-on-unmatched "${rel[@]}") 2>&1 | tail -n 30
    note_result "biome" "${PIPESTATUS[0]}"
    if (( STATUS != 1 )); then
      (cd web && run_limited "$BIN/tsc" --noEmit) 2>&1 | tail -n 30
      note_result "tsc" "${PIPESTATUS[0]}"
    fi
  fi
fi
exit "$STATUS"
