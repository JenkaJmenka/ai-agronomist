#!/usr/bin/env python3
"""Stop / SubagentStop gate: block "done" while the affected checks fail.

Runs scripts/agents/affected-tests.sh in fast mode (60 s budget). Applies to
dispatched workers and to interactive sessions with uncommitted changes; the
planning and review roles write no code and are skipped.

* Budget exceeded -> warn and allow: the verifier runs the full affected set
  and CI runs the full suite.
* stop_hook_active set -> the agent was already blocked once this turn; allow,
  so a stuck agent cannot loop forever. Its verifier still FAILs it.
"""

from __future__ import annotations

import subprocess
import sys

from _hooklib import ALLOW, BLOCK, agent_role, main_checkout, read_event, repo_root

NON_CODE_ROLES = {"architect", "verifier", "code-reviewer", "tech-lead", "agronomist", "orchestrator"}
BUDGET_EXCEEDED = 3
BUDGET_SECONDS = "60"


def main() -> None:
    event = read_event()
    if event.get("stop_hook_active") or agent_role() in NON_CODE_ROLES:
        raise SystemExit(ALLOW)
    root = repo_root(event.get("cwd"))
    script = main_checkout(event.get("cwd")) / "scripts/agents/affected-tests.sh"
    if not script.is_file():
        raise SystemExit(ALLOW)
    result = subprocess.run(
        ["bash", str(script), "--budget", BUDGET_SECONDS],
        capture_output=True, text=True, cwd=root,
    )
    if result.returncode == 0:
        raise SystemExit(ALLOW)
    output = "\n".join((result.stdout + result.stderr).strip().splitlines()[-60:])
    if result.returncode == BUDGET_EXCEEDED:
        print(f"stop gate: affected checks exceeded the {BUDGET_SECONDS} s budget; not blocking.\n{output}")
        raise SystemExit(ALLOW)
    print(f"Stop gate: affected checks FAILED. Fix them before you finish.\n{output}", file=sys.stderr)
    raise SystemExit(BLOCK)


if __name__ == "__main__":
    main()
