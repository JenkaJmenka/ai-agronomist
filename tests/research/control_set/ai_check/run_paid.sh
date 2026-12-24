#!/usr/bin/env bash
# run_paid.sh makes PAID calls to Anthropic and is started only by Eugene, in his own terminal (ADR-113 D7).
#
# Usage:
#   tests/research/control_set/ai_check/run_paid.sh --out-dir DIR --ceiling-usd X
#       [--arm with_repeats|no_repeats] [--key-from-railway] [--railway-service NAME] [--python PATH]
#
# Order, fixed: (1) prepare --check-summary (free); (2) the PAID STEP line; (3) the key; (4) the two site
# ids; (5) the typed go (an empty line stops with no call); (6) ai_review_eval.run live, in the foreground;
# (7) the score after runner exit 0 or 3; exit with the runner's code.
#
# The key and the ids reach only the environment of the one runner process (a command prefix). They are
# never an argument, a file or a printed line. The go text is only the value of --go. No agent starts
# this script and no agent types a go.
set -euo pipefail

usage() {
  cat <<'EOF'
run_paid.sh makes PAID calls to Anthropic and is started only by Eugene, in his own terminal (ADR-113 D7).
usage: tests/research/control_set/ai_check/run_paid.sh --out-dir DIR --ceiling-usd X
         [--arm with_repeats|no_repeats] [--key-from-railway] [--railway-service NAME] [--python PATH]
  --out-dir DIR           the free step's out-dir (outside the repository)
  --ceiling-usd X         the same ceiling the free step was run with
  --arm A                 one arm only (the same arm the free step was run with)
  --key-from-railway      take only ANTHROPIC_API_KEY from the Railway CLI's variables of one service
  --railway-service NAME  default: ai-agronomist-api
  --python PATH           default: $AI_CHECK_PYTHON, else ./venv/bin/python
Without --key-from-railway the key is ANTHROPIC_API_KEY when exported, else typed without echo.
EOF
}

# The values held by this shell; cleared on every exit.
api_key=""
tenant_id=""
greenhouse_id=""
GO=""

# (8) The key, the ids and the go are unset on every exit.
trap 'unset api_key tenant_id greenhouse_id GO env_key env_tenant env_greenhouse ANTHROPIC_API_KEY KB_EVAL_TENANT_ID KB_EVAL_GREENHOUSE_ID' EXIT

# Take exported values into shell variables and remove them from the environment, so that no child
# but the runner gets them.
env_key="${ANTHROPIC_API_KEY:-}"
env_tenant="${KB_EVAL_TENANT_ID:-}"
env_greenhouse="${KB_EVAL_GREENHOUSE_ID:-}"
unset ANTHROPIC_API_KEY KB_EVAL_TENANT_ID KB_EVAL_GREENHOUSE_ID

out_dir=""
ceiling=""
arm=""
from_railway=0
service="ai-agronomist-api"
py="${AI_CHECK_PYTHON:-}"

need_value() {
  if [[ $# -lt 2 || -z "$2" ]]; then
    echo "run_paid.sh: $1 needs a value" >&2
    usage >&2
    exit 2
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out-dir) need_value "$@"; out_dir="$2"; shift 2 ;;
    --ceiling-usd) need_value "$@"; ceiling="$2"; shift 2 ;;
    --arm) need_value "$@"; arm="$2"; shift 2 ;;
    --key-from-railway) from_railway=1; shift ;;
    --railway-service) need_value "$@"; service="$2"; shift 2 ;;
    --python) need_value "$@"; py="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "run_paid.sh: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$out_dir" || -z "$ceiling" ]]; then
  echo "run_paid.sh: --out-dir and --ceiling-usd are required" >&2
  usage >&2
  exit 2
fi
if [[ -n "$arm" && "$arm" != "with_repeats" && "$arm" != "no_repeats" ]]; then
  echo "run_paid.sh: --arm must be with_repeats or no_repeats" >&2
  usage >&2
  exit 2
fi

# Paths given relative to the caller's directory are made absolute before the change to the root.
out_dir="$(realpath -m -- "$out_dir")"
if [[ -n "$py" && "$py" == */* ]]; then
  py="$(realpath -m -- "$py")"
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
repo_root="$(cd -- "$script_dir/../../../.." && pwd -P)"
cd -- "$repo_root"

if [[ "$out_dir" == "$repo_root" || "$out_dir" == "$repo_root"/* ]]; then
  echo "refused: --out-dir $out_dir is inside the repository; use a directory outside it" >&2
  exit 2
fi

if [[ -z "$py" ]]; then
  py="$repo_root/venv/bin/python"
elif [[ "$py" != */* ]]; then
  py="$(command -v -- "$py" || true)"
fi
if [[ -z "$py" || ! -f "$py" || ! -x "$py" ]]; then
  echo "run_paid.sh: the Python interpreter was not found (--python or AI_CHECK_PYTHON)" >&2
  exit 2
fi

# Nothing is written inside the repository, byte code included.
export PYTHONDONTWRITEBYTECODE=1

arm_args=()
if [[ -n "$arm" ]]; then
  arm_args=(--arm "$arm")
fi

# (1) The summary check of the free step. Not 0: nothing below happens.
check_rc=0
"$py" -m tests.research.control_set.ai_check.prepare --check-summary --out-dir "$out_dir" \
  --ceiling-usd "$ceiling" ${arm_args[@]+"${arm_args[@]}"} || check_rc=$?
if [[ $check_rc -ne 0 ]]; then
  exit "$check_rc"
fi

# The prices the summary was checked with.
read_price() {
  "$py" -c 'import json, sys; print(json.load(open(sys.argv[1]))["price"][sys.argv[2]])' \
    "$out_dir/prepare_summary.json" "$1"
}
price_input="$(read_price input)" || price_input=""
price_output="$(read_price output)" || price_output=""
if [[ -z "$price_input" || -z "$price_output" ]]; then
  echo "refused: the prices could not be read from $out_dir/prepare_summary.json; nothing was called" >&2
  exit 2
fi

# (2)
echo "PAID STEP: calls to Anthropic. The lines above are the plan, the cost bound and the ceiling. Nothing has been sent yet."

# (3) The key.
if [[ $from_railway -eq 1 ]]; then
  railway_out=""
  railway_rc=0
  railway_out="$(railway variables --service "$service" --kv 2>/dev/null)" || railway_rc=$?
  key_re=$'(^|\n)ANTHROPIC_API_KEY=([^\n]*)'
  if [[ $railway_rc -eq 0 && "$railway_out" =~ $key_re ]]; then
    api_key="${BASH_REMATCH[2]}"
  fi
  # Discard the rest of the answer at once, the match groups included.
  railway_out=""
  unset railway_out
  [[ "x" =~ x ]]
  api_key="${api_key%$'\r'}"
  if [[ -z "${api_key//[[:space:]]/}" ]]; then
    echo "key: not found"
    exit 2
  fi
  echo "key: found"
else
  if [[ -n "${env_key//[[:space:]]/}" ]]; then
    api_key="$env_key"
  else
    printf '%s' "Anthropic key (not shown): " >&2
    IFS= read -r -s api_key || true
    printf '\n' >&2
  fi
  if [[ -z "${api_key//[[:space:]]/}" ]]; then
    echo "key: not found"
    exit 2
  fi
fi
env_key=""

# (4) The ids; they only feed the egress guard.
if [[ -n "${env_tenant//[[:space:]]/}" ]]; then
  tenant_id="$env_tenant"
else
  printf '%s' "KB_EVAL_TENANT_ID (not shown): " >&2
  IFS= read -r -s tenant_id || true
  printf '\n' >&2
fi
if [[ -n "${env_greenhouse//[[:space:]]/}" ]]; then
  greenhouse_id="$env_greenhouse"
else
  printf '%s' "KB_EVAL_GREENHOUSE_ID (not shown): " >&2
  IFS= read -r -s greenhouse_id || true
  printf '\n' >&2
fi
env_tenant=""
env_greenhouse=""
if [[ -z "${tenant_id//[[:space:]]/}" || -z "${greenhouse_id//[[:space:]]/}" ]]; then
  echo "refused: KB_EVAL_TENANT_ID and KB_EVAL_GREENHOUSE_ID must both be given; nothing was called" >&2
  exit 2
fi

# (5) The go.
printf '%s' "Type the go words to start the paid calls (empty line: stop): " >&2
IFS= read -r GO || true
if [[ -z "${GO//[[:space:]]/}" ]]; then
  echo "no go: nothing was called"
  exit 0
fi

# (6) The run, in the foreground; the four variables are given to this one process only.
resume_args=()
if [[ -e "$out_dir/run_meta.json" ]]; then
  resume_args=(--resume)
fi
runner_rc=0
AI_REVIEW_EVAL_LIVE=1 ANTHROPIC_API_KEY="$api_key" KB_EVAL_TENANT_ID="$tenant_id" \
  KB_EVAL_GREENHOUSE_ID="$greenhouse_id" \
  "$py" -m tests.research.ai_review_eval.run \
  --episodes "$out_dir/episodes.json" --cards "$out_dir/cards.json" \
  --verdicts "$out_dir/verdicts.jsonl" --meta-out "$out_dir/run_meta.json" \
  --raw-out "$out_dir/raw.jsonl" --go "$GO" --ceiling-usd "$ceiling" \
  --price-input "$price_input" --price-output "$price_output" \
  ${arm_args[@]+"${arm_args[@]}"} ${resume_args[@]+"${resume_args[@]}"} || runner_rc=$?
api_key=""
tenant_id=""
greenhouse_id=""
GO=""

# (7) The score after a complete or a self-stopped run; its own failure does not change the exit code.
if [[ $runner_rc -eq 0 || $runner_rc -eq 3 ]]; then
  score_rc=0
  "$py" -m tests.research.control_set.ai_check.score \
    --episodes "$out_dir/episodes.json" --verdicts "$out_dir/verdicts.jsonl" \
    --meta "$out_dir/run_meta.json" --out-json "$out_dir/ai_check_report.json" \
    --out-md "$out_dir/ai_check_report.md" --out-episodes "$out_dir/ai_check_episodes.json" || score_rc=$?
  if [[ $score_rc -ne 0 ]]; then
    echo "score failed with exit $score_rc; the runner's exit code is kept"
  fi
fi

echo "runner exit $runner_rc"
case "$runner_rc" in
  0) echo "0: every call has a record" ;;
  1) echo "1: failed calls remain; start the script again (it resumes)" ;;
  2) echo "2: refused; nothing was called" ;;
  3) echo "3: the run stopped itself; read the stopped line above" ;;
  *) echo "$runner_rc: an unexpected exit code of the runner; read its lines above" ;;
esac
exit "$runner_rc"
