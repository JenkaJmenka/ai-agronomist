#!/usr/bin/env python3
"""Append one dispatch record to .agents/runs.jsonl and apply task state.

Called by dispatch.sh after an agent exits. Stdlib only.

State changes (only status / passes / attempts, via tasktool):
  worker   done            -> status=in_review
  worker   failed|blocked  -> status=failed
  verifier PASS            -> status=done, passes=true
  verifier FAIL            -> status=failed, attempts+1
  verifier crash/void      -> status=in_review (no attempt spent; re-run the verifier)
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

TASKTOOL = Path(__file__).resolve().with_name("tasktool.py")
VERIFIER_SIDE_FAILURES = {"no_verdict", "verifier_modified_tree"}


def read_json(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # --output-format json prints one object; tolerate leading noise.
        start = text.rfind('{"type"')
        if start >= 0:
            try:
                return json.loads(text[start:])
            except json.JSONDecodeError:
                pass
    return {}


def token_counts(log: dict) -> dict | None:
    usage = log.get("usage")
    if not isinstance(usage, dict):
        return None
    keys = (
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    )
    return {key: usage[key] for key in keys if isinstance(usage.get(key), int)}


def outcome(role: str, done: dict) -> tuple[str, str | None]:
    if role == "verifier":
        verdict = str(done.get("verdict", "")).upper()
        if verdict in ("PASS", "FAIL"):
            return verdict, done.get("failure_type")
        return "FAIL", done.get("failure_type") or "no_verdict"
    status = str(done.get("status", "failed"))
    return status, done.get("failure_type")


def apply_state(role: str, task: str, result: str, failure_type: str | None) -> None:
    updates: list[str] = []
    if role == "worker":
        updates = ["status=in_review"] if result == "done" else ["status=failed"]
    elif role == "verifier":
        if result == "PASS":
            updates = ["status=done", "passes=true"]
        elif failure_type in VERIFIER_SIDE_FAILURES:
            # The verifier broke, not the work: re-dispatch the verifier;
            # do not spend one of the worker's retries.
            updates = ["status=in_review"]
        else:
            updates = ["status=failed", "attempts=+1"]
    if updates:
        subprocess.run([sys.executable, str(TASKTOOL), "update", task, *updates], check=False)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", required=True, type=Path)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--done", required=True, type=Path)
    parser.add_argument("--role", required=True)
    parser.add_argument("--agent", required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--attempt", type=int, default=0)
    parser.add_argument("--duration", type=int, default=0)
    parser.add_argument("--exit-code", type=int, default=0)
    parser.add_argument("--apply-state", action="store_true")
    args = parser.parse_args()

    log = read_json(args.log)
    done = read_json(args.done)
    result, failure_type = outcome(args.role, done)
    record = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "task": args.task,
        "role": args.role,
        "agent": args.agent,
        "model": args.model,
        "attempt": args.attempt,
        "duration_s": args.duration,
        "exit_code": args.exit_code,
        "num_turns": log.get("num_turns"),
        "tokens": token_counts(log),
        "cost_usd": log.get("total_cost_usd"),
        "result": result,
        "failure_type": failure_type,
    }
    args.runs.parent.mkdir(parents=True, exist_ok=True)
    with args.runs.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")
    if args.apply_state and args.role in ("worker", "verifier"):
        apply_state(args.role, args.task, result, failure_type)
    print(json.dumps(record))


if __name__ == "__main__":
    main()
