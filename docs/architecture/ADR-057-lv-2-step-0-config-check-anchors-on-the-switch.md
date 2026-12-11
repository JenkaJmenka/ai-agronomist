# ADR-057: LV-2's STEP 0 config check matches the switch line only

- Status: Accepted (architect; correction ordered by the orchestrator, 2026-12-11)
- Date: 2026-12-11
- Deciders: architect
- Related: ADR-055 §3 (D-B1, tasks LV-1 to LV-5); task `LV-1` (verifier PASS, branch `agent/LV-1`)
- Tasks: `LV-2` (one STEP 0 check of `spec`, `notes`, `status` amended). No other task or field changed.

**Number.** 056 is taken on `main` (`ADR-056-f1-explains-site-detector-alerts.md`, present in every
`.claude/worktrees/*` checkout); no 057 exists in this checkout or any worktree (Glob, 2026-12-11).

**What was read, what was not run.** Read on 2026-12-11: `.claude/worktrees/LV-1/src/config.py:155-194`; the
LV-1 to LV-5 entries of `.agents/tasks.json`; `web/features/monitoring/api/live.ts` (Grep `disabled`: 0 hits in this
checkout). The architect has no shell: no grep command, git command or test was run.

## 1. Situation

LV-2's STEP 0 required `grep -c '^LSTM_VAE_ENABLED' src/config.py` to print 1. LV-1, as its own spec required,
added two lines that start with that prefix on `agent/LV-1`:

- `:167` `LSTM_VAE_ENABLED_ENV: str = "LSTM_VAE_ENABLED"`
- `:189` `LSTM_VAE_ENABLED: bool = lstm_vae_enabled_from_env(os.environ.get(LSTM_VAE_ENABLED_ENV))`

The command prints 2, so the LV-2 worker stopped blocked, correctly. Every other STEP 0 check passed. The
fault is in the check the architect wrote, not in LV-1 or the worker.

## 2. Decision

The check becomes `grep -c '^LSTM_VAE_ENABLED:' src/config.py` prints 1. The colon follows the name only in
the annotated switch (`:189`); `LSTM_VAE_ENABLED_ENV:` does not match because `_ENV` comes before its colon.

| Alternative | Cost |
|---|---|
| **`'^LSTM_VAE_ENABLED:'` prints 1 (chosen)** | Smallest change; still proves the switch exists exactly once |
| Expect 2 | Would also pass if the switch were missing and the name duplicated; checks the wrong thing |
| `'^LSTM_VAE_ENABLED\b'` (the worker measured 1) | Also correct, but `\b` support differs between grep flavours; the colon form needs no regex extension |

LV-2 goes back to `status: todo` so `dispatch.sh` can run it again. `attempts` stays as found (orchestrator's
order): resetting it would hide the run; the task's `notes` say that this run was a spec error and not a worker
failure, so the retry and escalation count should be read with that in mind.

**Found while editing.** `tasks.json` changed under the architect during this session: LV-2 went from
`failed`/`attempts: 1` to `in_review` and then to `failed`/`attempts: 2`. `tasks/done/verifier-LV-2.json` holds a
FAIL whose evidence is an empty diff (`HEAD == agent/LV-1`) — the worker correctly made no edit after the block.
That FAIL follows from the same spec error. With `attempts: 2`, CLAUDE.md's retry policy would demand a stronger
model or escalation on the next run; the architect does not reset the count. **For the orchestrator / Eugene:**
whether the next LV-2 run counts as a third attempt on the same model is your call; the architect's
recommendation is to treat both recorded FAILs as spec-caused and re-dispatch on `claude-opus-5-5`.

## 3. Same flaw elsewhere: checked, none found

- LV-1 STEP 0 `grep -c 'LSTM_VAE_ENABLED' src/config.py` prints 0: runs on `origin/main` before any edit, where
  0 is right for any pattern. LV-1 is done; unchanged.
- LV-3, LV-4, LV-5 STEP 0 checks and every acceptance item of LV-1 to LV-5: none greps for `LSTM_VAE_ENABLED`
  with a count (they use it only in `env -u LSTM_VAE_ENABLED` and `python -c` prints). Unchanged.
- Related, not the same flaw, not changed: LV-5 STEP 0 `grep -c 'disabled' web/features/monitoring/api/live.ts`
  prints 0. It is 0 in this checkout today, but it is an unanchored word that LV-2 to LV-4 do not touch
  (`web/` is out of their scopes), so it can only fail if `main` adds the word to that file meanwhile. If it
  does, the LV-5 worker blocks and this ADR's approach applies.

## 4. Consequences

- One sentence of LV-2's `spec`, LV-2's `notes` and `status` changed. No acceptance item, scope, dependency or
  other task changed.
- The orchestrator commits this ADR and `tasks.json` with the trailer `agent-role: architect`.
