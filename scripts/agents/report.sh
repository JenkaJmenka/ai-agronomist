#!/usr/bin/env bash
# report.sh — summarize .agents/runs.jsonl: success rate per model and per
# role, average retries per task, and ratchet candidates (a verifier
# failure_type seen 2+ times → propose a line in .agents/lessons.md or a hook).
#
# Usage: scripts/agents/report.sh [path/to/runs.jsonl]
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RUNS="${1:-$REPO_ROOT/.agents/runs.jsonl}"
[[ -s "$RUNS" ]] || { echo "report: no runs recorded in $RUNS"; exit 0; }

python3 - "$RUNS" <<'PY'
import json, sys
from collections import Counter, defaultdict

runs = []
for line_number, line in enumerate(open(sys.argv[1], encoding="utf-8"), 1):
    line = line.strip()
    if not line:
        continue
    try:
        runs.append(json.loads(line))
    except json.JSONDecodeError:
        print(f"report: skipped bad line {line_number}", file=sys.stderr)

SUCCESS = {"done", "PASS"}

def table(title, key):
    groups = defaultdict(lambda: [0, 0, 0])
    for run in runs:
        group = groups[run.get(key) or "?"]
        group[0] += 1
        group[1] += run.get("result") in SUCCESS
        group[2] += run.get("duration_s") or 0
    print(f"\n{title}")
    print(f"  {'name':<28}{'runs':>6}{'ok':>6}{'rate':>8}{'avg s':>8}")
    for name, (count, ok, seconds) in sorted(groups.items()):
        print(f"  {name:<28}{count:>6}{ok:>6}{ok / count:>8.0%}{seconds / count:>8.0f}")

print(f"runs: {len(runs)}")
table("By model", "model")
table("By role", "role")

verifier_runs = [r for r in runs if r.get("role") == "verifier"]
tasks = defaultdict(int)
for run in verifier_runs:
    tasks[run.get("task")] += run.get("result") == "FAIL"
if tasks:
    print(f"\nAverage verifier FAILs (retries) per task: {sum(tasks.values()) / len(tasks):.2f} over {len(tasks)} tasks")
    print(f"First-pass rate: {sum(1 for v in tasks.values() if v == 0) / len(tasks):.0%}")

failure_types = Counter(r.get("failure_type") for r in verifier_runs if r.get("result") == "FAIL")
candidates = [(t, n) for t, n in failure_types.most_common() if n >= 2]
print("\nRatchet candidates (same failure_type >= 2):")
if candidates:
    for failure_type, count in candidates:
        print(f"  {failure_type}: {count} → add a rule to .agents/lessons.md, a hook, or a sharper agent description")
else:
    print("  none")

tokens = [r["tokens"] for r in runs if isinstance(r.get("tokens"), dict)]
cost = sum(r.get("cost_usd") or 0 for r in runs)
if tokens:
    total_in = sum(t.get("input_tokens", 0) for t in tokens)
    total_out = sum(t.get("output_tokens", 0) for t in tokens)
    print(f"\nTokens: {total_in} in / {total_out} out; reported cost ${cost:.2f}")
PY
