#!/usr/bin/env bash
# venv-python.sh — run the project's venv Python from the main checkout or any
# worktree (worktrees have no venv/: it is gitignored and per checkout).
# Never fall back to system python3: that is the failure this script prevents.
set -euo pipefail
common_dir="$(git rev-parse --path-format=absolute --git-common-dir)"
main_checkout="$(dirname "$common_dir")"
for candidate in "$(git rev-parse --show-toplevel)/venv/bin/python" "$main_checkout/venv/bin/python"; do
  if [[ -x "$candidate" ]]; then exec "$candidate" "$@"; fi
done
echo "venv-python: no venv/bin/python in this checkout or in $main_checkout." >&2
echo "Create it: python3 -m venv venv && ./venv/bin/pip install -r requirements.txt -r requirements-dev.txt" >&2
exit 127
