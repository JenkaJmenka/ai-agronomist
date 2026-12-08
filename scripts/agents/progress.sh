#!/usr/bin/env bash
# progress.sh — append one entry to .agents/progress.md (append-only log).
# Usage: scripts/agents/progress.sh <task> <result> <next step>
set -euo pipefail
[[ $# -eq 3 ]] || { echo "usage: $0 <task> <result> <next step>" >&2; exit 1; }
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
clean() { printf '%s' "$1" | tr '\n|' '  '; }
printf -- '- %s | %s | %s | %s\n' "$(date -u +%F)" "$(clean "$1")" "$(clean "$2")" "$(clean "$3")" \
  >> "$REPO_ROOT/.agents/progress.md"
tail -1 "$REPO_ROOT/.agents/progress.md"
