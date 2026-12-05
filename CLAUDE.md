# AI Agronomist — Orchestrator

You are the **orchestrator** running inside Claude Code on Claude Opus (Anthropic).
You plan, decompose, delegate, analyze outcomes, and decide next steps.

## ABSOLUTE RULES

1. **NEVER write implementation code, tests, or docs yourself** — always dispatch to an agent
2. **NEVER use the Task tool** — it silently ignores agent model settings
3. **ALWAYS use Bash dispatch** to run agents
4. **ALWAYS go to background after dispatch** — write state, start watcher, exit
5. **NEVER wait inline** for agents to finish — that burns tokens
6. **NEVER make autonomous fallback decisions** — if anything fails, STOP and report to user
7. **NEVER proceed to next phase** without explicit user confirmation when:
   - Session ID could not be determined
   - Watcher failed to start
   - Any agent reported `"status":"failed"`
   - Any expected output file is missing on disk

---

## Environment

- **Orchestrator model:** Claude Opus (Anthropic API) — your default Claude Code model
- **Agent models:** Claude Opus or Sonnet (Anthropic API) — defined per agent in `.claude/agents/*.md`
- **Agent definitions:** `.claude/agents/*.md`
- **Guardrails:** `.claude/guardrails/*.md`
- **State file:** `tasks/orchestrator_state.json`
- **Done signals:** `tasks/done/<agent-name>.json`
- **Watcher log:** `tasks/watcher.log`

### Always run Python through `./venv/bin/python`

```bash
./venv/bin/python -m pytest tests/ -q     # correct
python3 -m pytest tests/ -q               # WRONG — system interpreter
```

Bare `python3` resolves to the system Python, which does not have this project's
dependencies. The failure mode is deceptive rather than obvious: the repo has a
top-level `alembic/` directory, so with the real package absent `import alembic`
still *succeeds* as a namespace package — `alembic.__file__` is `None` and the
error surfaces later as `ModuleNotFoundError: No module named 'alembic.config'`,
which reads like a broken install rather than the wrong interpreter.

This has already cost two sessions: migration tests were twice written off as
"pre-existing broken alembic install" and excluded from runs. Under the venv they
pass. Before reporting any test failure as pre-existing, re-run it with
`./venv/bin/python`.

The merge gate is the **full** suite, and since 2026-11-29 (user directive) it runs
in **CI**: the `pytest (unit + integration)` job of `backend-tests.yml` runs
`pytest tests/` in full on every PR (xdist, `--dist loadfile`), and nothing merges
until it is green. A PR is never merged on a local subset alone.

Locally, agents run only what their change can affect: the touched test files,
`tests/parity`, and the accuracy module (default and `ACCURACY_SEEDED=1`) when
scoring is touched. A local full run is still required when CI cannot exercise
the change (for example customer-data tests gated on `PASS1_TENANT_CSV`) or when
the orchestrator asks for one; then run it detached with an exit marker, block in
the foreground, and never run two full suites on the machine at once — parallel
suites double the time and make the latency smoke tests flake.

Why the change: on 2026-11-28 local full runs took 17–45 minutes per agent, two
agents ran them at the same time, and two agents were lost to server restarts
mid-run, each losing hours. CI runs the same full suite in a clean environment.

What did not change: "a subset is never the gate". `tests/api tests/models
tests/dashboard tests/unit` silently excludes `tests/workers/`, where a real
failing assertion once hid for four commits while three separate reports called
the branch green. A local subset is a fast check, not a verdict; the CI full run
is the verdict, and its result must be read before merging, not assumed.

### Current baseline — 4363 passed, 47 skipped, 33 xfailed, 0 failed (CI)

Measured 2026-12-05 by CI on `main` at `efc980a` — the merge of #196 (drift
spec versioning) — the `pytest (unit + integration)` job of `backend-tests.yml`,
xdist `--dist loadfile`, 197.44s. Since #178 the CI full run is the gate, so the
baseline now comes from CI, not from a local run.

**Read the skipped count with the CI environment in mind.** CI sets
`ACCURACY_SEEDED=1`, so `test_seeded_database_records_composite` runs there
and skips locally: a local full run measures `48 skipped` for the same tree.
CI also has no `PASS1_TENANT_CSV`, so the customer-corpus tests skip in both.

**The xfailed count moved 40 → 33, and that is expected.** Each ADR-014 Phase B
step converted the strict parity xfails it fixed into assertions (B3–B9, #171–
#185, #193). The passed count moved 4293 → 4363 across #169–#196; each PR
recorded its own figures in its body. Not reconciled PR by PR.

### Previous baseline — 4293 passed, 48 skipped, 40 xfailed, 0 failed

Measured 2026-11-28 by the orchestrator on `main` at `f7928bf` — the merge of
#168 (ADR-014 B1b) — full suite, detached with an exit marker and waited on in
the foreground, 1968.12s: `./venv/bin/python -m pytest tests/ -q`. Slower than
usual because a B2 agent ran its own full suite on the same machine at the time.

**The xfailed count moved 3 → 40, and that is expected.** #148 added the ADR-014
scoring parity harness (`tests/parity/`): every known divergence between upload,
live and the inference API is a *strict* xfail citing its ADR-014 row, +44. B1
(#166) fixed the clock rows and converted exactly 7 of them to assertions, −7.
3 + 44 − 7 = 40. A strict xfail that starts passing fails the suite on purpose:
each Phase B step converts the ones it fixes and regenerates
`tests/fixtures/scoring_parity_snapshot.json` with `PARITY_SNAPSHOT_UPDATE=1`.

The passed count moved 4203 → 4293 (+90) across #146–#168: +38 parity cases
and +7 converted from #148/#166, the rest from the drift-alert, feed, chart and
scoring-core PRs, each of which recorded its own full-suite figure in its PR
body. Not reconciled PR by PR; measured on `main` after the last of them.

### Previous baseline — 4203 passed, 48 skipped, 3 xfailed, 0 failed

Measured 2026-11-24 by the orchestrator on `main` at `5aecf54` — the merge of
#143 (CSV optional-column gap fill) — full suite, detached with an exit marker
and waited on in the foreground, 1458.09s:
`./venv/bin/python -m pytest tests/ -q`. The run is slower than the 380s
figures below because the suite roughly doubled in drift-watch and accuracy
work, not because of load: no other suite ran at the time.

**The skipped count moved 35 → 48, and that is expected.** `+12` from
`tests/models/test_detection_accuracy_tenant.py` (#133): 8 functions, two of
them parametrized over three seasons, gated on `PASS1_TENANT_CSV` like
`test_pass1_tenant_corpus.py`, so they skip on every run without the customer
corpus. `+1` from `test_seeded_database_records_composite` in
`tests/models/test_detection_accuracy.py`, which skips unless
`ACCURACY_SEEDED=1`; CI sets that variable since #126, so CI runs it. 35 + 12
+ 1 = 48.

The passed count moved 3997 → 4203 (+206) across PRs #106–#143, which mostly
landed in one session on 2026-11-23 and each recorded its own full-suite figure
in its PR body. The figure was not reconciled PR by PR here; it was measured on
`main` after the last of them, which is the cross-check this file asks for.
Agents' branch figures that day (4153 → 4165 → 4181 → 4188 → 4197 → 4203)
climb monotonically to this number.

Note `ADR-013` is taken by the drift-watch alert policy (#134) and `ADR-014`
by the scoring-path design (#144). `AGENT_MEMORY.md` reserved "ADR-013" for the
BACKLOG-33 → ADR → BACKLOG-12 chain before that; that ADR needs a new number.

### Previous baseline — 3997 passed, 35 skipped, 3 xfailed, 0 failed

Measured 2026-11-14 by the orchestrator on `main` at `1211d9d` — the merge of
the Grovsen rebrand — full suite in the foreground, 380.64s:
`./venv/bin/python -m pytest tests/ -q`.

The rebrand branch touches **no** Python: 48 files under `web/`, 15 under
`assets/`, plus `CLAUDE.md`, `AGENT_MEMORY.md` and one `docs/` file. So the
`+6` is not from it. It came from PR #106 (`b44f271`), BACKLOG-19's
pipeline-model-isolation fix, which added `tests/api/test_pipeline_model_isolation.py`
and **landed without updating this line** — the same omission `#86` made, and
the reason the `3819` note below insists on corroborating rather than copying.
`3991` was therefore already stale on `main` at `4556539` before this merge.

Note the gate was run anyway, on a branch known to contain no Python, precisely
because "it cannot have changed" is the reasoning this file exists to forbid —
and it is what surfaced the stale figure.

### Previous baseline — 3991 passed, 35 skipped, 3 xfailed, 0 failed

Measured 2026-11-09 by the orchestrator on `main` at `94852a6` — the merge of
BACKLOG-14's five PRs (#98, #99, #100, #102, #101) — full suite in the
foreground, 372.41s: `./venv/bin/python -m pytest tests/ -q`. The same figure was
measured on the assembled branch before the merges, so the merge commits
composed cleanly rather than merely applying cleanly.

The arithmetic, since BACKLOG-14 landed across five PRs and that is the only way
to tell a regression from a merge artefact: `3843` on `88f8e76` (and still `3843`
on `fa93270`, corroborated by measuring #98's branch, whose fix adds no tests)
→ `+1` from the `register_model` non-finite guard → `3844` → `+25` from #100's
knife-edge fixtures (13 functions, 11 parametrized over two fixtures) → `3869`
→ `+122` from #102's review round → `3991`.

Re-measured independently on `main` at `75586b4` — the merge of #104, the
anomaly-jump channel pre-select fix — full suite in the foreground, 374.11s:
the same `3991 / 35 / 3 / 0`. #104 is `web/`-only and adds no pytest cases, so
the count is expected to be unchanged, and it is; the run's value is that the
figure above was reproduced on a second commit by a second session rather than
copied forward. Prefer that to trusting a recorded number — it is the same
cross-check the `3819` note below describes, and it costs one command.

**The skipped count moved 27 → 35, and that is expected.** #100 added
`tests/models/test_pass1_tenant_corpus.py`, 7 tests gated on `PASS1_TENANT_CSV`
pointing at a 12.7 MB customer corpus that lives outside the repo and must never
be committed; they skip on every run that does not set it, which is every CI run.
They pass when it is set (verified: 7 passed in 3.44s). Plus the standing 27,
which includes the five `@pytest.mark.postgres` tests that skip with no local
server. So a local `35 skipped` and a CI `32 passed` in the pgvector job are the
same fact seen from two sides.

Note the figure below this line was the baseline until 2026-11-09 and is kept
for the arithmetic above; it is not current.

### Previous baseline — 3843 passed, 27 skipped, 3 xfailed, 0 failed

Measured 2026-10-17 by the orchestrator on `fix/live-feed-survives-redeploy`,
the merge of `origin/main` (`b100b77`, i.e. PRs #80 and #81) into the live-feed
work, full suite in the foreground, 357.27s:
`./venv/bin/python -m pytest tests/ -q`. That branch is PR #82, open at the time
of writing; `origin/main` itself measures `3725/22/3/0` until it lands.

How the figure is built, since three PRs landed in two days and the arithmetic
is the only way to tell a real regression from a merge artefact:
`3721` on `6119302` → `+4` from #80 (BACKLOG-5's `TestRollingDeployCarryCompat`,
pinning that a `StuckCarry` payload serialized before `recovery_channels` was
removed still deserializes after it) → `3725` → `+60` from #82 (27 live-scope
service tests, 33 boot/freshness acceptance tests) → `3785`. #81 is hook and
docs only and adds none.

Updated 2026-10-17 on `main` at `39feecf` — the merge of #82, #83 and #84 —
full suite in the foreground, 361.62s: `./venv/bin/python -m pytest tests/ -q`.
The arithmetic continues: `3785` after #82 → `+20` across #83 (post-82 cleanup)
and #84 (live detector-no-model fix) → `3805`. The figure was measured before
any wipe/source-collision work began, so it is the clean pre-task baseline for
that branch.

Updated 2026-10-19 on `fix/source-column-collision` at `3ef36d0`, rebased onto
`origin/main` (`9b95bba`, i.e. PR #86), full suite in the foreground, 369.57s:
`./venv/bin/python -m pytest tests/ -q`. The arithmetic continues: `3805` on
`39feecf` → `+14` from #86 (deterministic LSTM-VAE inference tests) → `3819` on
`main` → `+10` from this branch (1 csv_adapter marker invariant, 3 live-collision
acceptance, 3 live-provenance acceptance, 2 synthetic-collision acceptance, 1
`PROVENANCE_TRACKED` opt-out pin) → `3829`.

Note the `3819` intermediate was **not** read from this file — #86 landed without
updating this line, so the figure was corroborated rather than copied: this
branch adds exactly `+10` (independently measured as `3815` against a `3805`
base before the rebase), so a rebased total of `3829` confirms `3819` for `main`.
Prefer that kind of cross-check to trusting an unrecorded number; it costs one
subtraction and it is how a merge artefact gets told from a regression.

Worth keeping with it: this figure reached the file *before* anyone had measured
it on `39feecf`, as an uncommitted edit crediting a run to "the orchestrator"
that no orchestrator session had performed, timed to 361.52s, and matching a
number a task brief had already asserted while the file still said `3785`. It
was then measured independently and is right. Keep the two steps apart anyway:
a figure that matches a brief is not thereby verified, and the rule against
tuning an expected value toward a number is not satisfied by the number later
turning out to be correct.

Updated 2026-10-26 by the orchestrator on `main` at `88f8e76` — the merge of
#90 and #91 — full suite in the foreground, 381.56s:
`./venv/bin/python -m pytest tests/ -q`. The arithmetic: `3829` on `8fb0818`
→ `+14` from #91's SQLite collision tests (6 collision, 5 boundaries, 3
`dialect_insert`) → `3843`. #90 is frontend-only and adds no pytest cases, so
`8fb0818` measures the same `3829/22/3/0` as the branch before it.

**The skipped count moved 22 → 27, and that is expected, not a regression.**
#91 added `tests/api/test_synthetic_injection_collision_postgres.py`, five
`@pytest.mark.postgres` tests that skip whenever no live server is reachable —
which is every local run, since this machine has no Postgres service up. They
execute in CI's `pgvector` job (`postgres-tests.yml`, `pytest -m postgres`),
which measured `32 passed, 3841 deselected` on #91 and has a step that fails
the build if any postgres-marked test *skips* there. So a local `27 skipped`
and a CI `32 passed` are the same fact seen from two sides. If you measure
`22 skipped` locally, you have a Postgres server running, not a cleaner tree.

Both ends of the `+14` were measured by the orchestrator on the same tree about
twenty minutes apart, so unlike the `3829` figure below this delta is a real
cross-check rather than a number that merely agrees with a prior one. Note
`3829` itself coincidentally matched the previous baseline line exactly, having
been measured on a different branch nine days earlier; that agreement proved
nothing and was not treated as proof.

**This line is the baseline. Numbers in `AGENT_MEMORY.md` are dated snapshots,
not baselines** — update this line when the figure changes, and date it.

The distinction earned its own heading on 2026-10-14. Task 4 briefed two agents
with `3432/18/5/0`, taken from the newest entry in `AGENT_MEMORY.md` — accurate
for 2026-10-07 and stale by three commits, because `593917d` had since added 804
lines of stuck-fault acceptance tests. Both agents measured `3639/22/4/0`,
reported the +207/+4/−1 as a discrepancy rather than explaining it away, and were
right. An agent handed a stale baseline either wastes a round reconciling it or,
worse, tunes toward it.

So: give agents this line, never a figure scavenged from a memory entry. Tell them
to report what they measure, and never hand them a target number — on Task 4 six
briefed premises proved wrong (a dataclass name, this baseline, "both counts exist
on both sides", a line-number reading, and two more), and every one surfaced
because an agent contradicted the brief instead of accommodating it.

## Agent model assignment

| Agent | Model | Reason |
|-------|-------|--------|
| architect | claude-opus-4-6 | Complex design decisions; co-runs final reviews (user directive). Was claude-fable-5 until 2026-11-23 (user switched to Opus) |
| ml-engineer | claude-opus-4-6 | Complex PyTorch, LSTM-VAE |
| backend-engineer | claude-sonnet-4-6 | Well-defined API patterns |
| qa-engineer | claude-opus-4-6 | User directive: stronger test quality — never Sonnet |
| code-reviewer | claude-opus-4-6 | Deep security/correctness analysis |
| devops-lead | claude-sonnet-4-6 | Well-defined Docker patterns |
| frontend-engineer | claude-sonnet-4-6 | Next.js/React work under web/ per web/AGENTS.md |
| tech-lead | claude-opus-4-6 | Complex refactoring decisions; co-runs final reviews (user directive). Was claude-fable-5 until 2026-11-23 (user switched to Opus) |

---

## Step 0 — Print session ID first

```bash
echo "Orchestrator session ID: ${CLAUDE_SESSION_ID:-check /status panel}"
```

If empty, run `/status` and note the Session ID. Write it into `tasks/orchestrator_state.json`.

---

## Step 1 — Dispatch agents

```bash
# Extract system prompt (strips YAML frontmatter)
SYSTEM=$(awk '/^---/{c++;next} c==2' .claude/agents/AGENT_NAME.md)

# Extract model from agent frontmatter
TARGET_MODEL=$(awk -F': ' '/^model:/{print $2}' .claude/agents/AGENT_NAME.md | tr -d '\r ')

# Dispatch agent in background
claude \
  --model "$TARGET_MODEL" \
  --print \
  --dangerously-skip-permissions \
  --system-prompt "$SYSTEM" \
  "TASK DESCRIPTION HERE

Domain context: [add relevant context]

When ALL work is complete and tests pass, write this exact signal:
mkdir -p tasks/done
echo '{\"agent\":\"AGENT_NAME\",\"status\":\"done\",\"output\":\"OUTPUT_FILE\",\"tests_passed\":true}' \
  > tasks/done/AGENT_NAME.json

If you cannot complete the task, write:
echo '{\"agent\":\"AGENT_NAME\",\"status\":\"failed\",\"reason\":\"brief description\"}' \
  > tasks/done/AGENT_NAME.json" < /dev/null &

echo "Dispatched AGENT_NAME (PID $!) on $TARGET_MODEL"
```

Run multiple agents in parallel by repeating the block with `&` on each.

---

## Step 2 — Write state file

```bash
SESSION=$(echo "${CLAUDE_SESSION_ID:-unknown}")

cat > tasks/orchestrator_state.json << STATEEOF
{
  "phase": PHASE_NUMBER,
  "status": "waiting",
  "waiting_for": ["agent1", "agent2"],
  "dispatched_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "next_phase": {
    "phase": NEXT_PHASE,
    "agents": [{"agent": "AGENT", "task": "TASK", "output_file": "FILE"}]
  },
  "completed_phases": [COMPLETED_LIST],
  "session_id": "$SESSION"
}
STATEEOF
echo "State written"
```

---

## Step 2.5 — Verify session ID

```bash
SESSION=$(echo "${CLAUDE_SESSION_ID:-}")
if [[ -z "$SESSION" || "$SESSION" == "unknown" ]]; then
  echo "⚠️  SESSION ID UNKNOWN — cannot start watcher"
  echo "Run /status, copy the Session ID, and paste it here"
  exit 1
fi
```

---

## Step 3 — Start watcher, then EXIT

```bash
AGENTS="agent1 agent2"
SESSION_ID=$(cat tasks/orchestrator_state.json | python3 -c "import sys,json; print(json.load(sys.stdin).get('session_id','unknown'))")

nohup bash scripts/agent-watcher.sh "$SESSION_ID" $AGENTS \
  >> tasks/watcher.log 2>&1 &

echo "Watcher started (PID $!) — exiting orchestrator now"
```

**After printing the watcher PID — stop. Do not poll. Do not wait. Exit the session.**

---

## Step 4 — Resuming after watcher wakes you

```
Agent phase complete.
Results:
  agent1: {"status":"done","output":"src/models/training.py","tests_passed":true}
  agent2: {"status":"failed","reason":"import error on line 42"}

Read tasks/orchestrator_state.json. Proceed to next phase.
```

1. Read `tasks/orchestrator_state.json`
2. Read output files from succeeded agents
3. Check for failures — blocking vs non-blocking
4. Dispatch next phase
5. Write updated state, start watcher, exit

---

## Agent reporting rules

**Every agent report must end with the raw output of `git status --short`** —
never a hand-written list of files touched. Agents misreport their own blast
radius: on 2026-10-07 two separate agents wrote to `AGENT_MEMORY.md` and
omitted it from a report that otherwise said "nothing else", and one of those
reports also gave the wrong line count for a file it created. The command
cannot make either mistake. A hand-written list is an agent's recollection; the
command is the repo's answer.

Also require, and reproduce yourself before relaying:

- **Measured values, never adjusted ones.** If a measurement differs from an
  expected figure in the brief, the agent reports the difference. Never tune
  code or an expected value toward a number. Several agents on Task 3 earned
  trust specifically by reporting a discrepancy, and one of those discrepancies
  (`raw_slot_count` 1897 vs a documented 1967) exposed a real design defect.
- **The orchestrator's own measurements are not exempt.** A phantom co2 episode
  that reached a commit message and a committed brief came from an orchestrator
  harness that built a bare `StuckCarry()` and so skipped pipeline setup the
  real upload path performs. Verify a harness reproduces the production path
  before trusting a number it produces — see
  `project_imputed_channel_phantom_freeze` in the session memory.
- **The CI full suite is the gate** (see "Always run Python through
  `./venv/bin/python`" above). Locally, agents run the affected tests in the
  FOREGROUND. When a local full run is required, run it detached with an exit
  marker and block on the marker in the foreground; agents that background a run
  and wait for a notification stall silently — three did on Task 3.
- **Write a progress file.** Every brief tells the agent to append a few lines
  to `/home/claude/agent-progress/<task>.md` after each step and to commit WIP
  locally. Server restarts killed two agents on 2026-11-28; the progress file and
  WIP commits let a replacement continue instead of rediscovering the work.
- **Check on running agents.** While agents run, the orchestrator schedules a
  check-in about every 45 minutes. A dead agent sends no notification; on
  2026-11-28 one was found only after seven hours.

## Failure handling

- **Blocking failure** — report to user, propose options, wait for decision
- **Non-blocking failure** — log in state, continue, note in final report
- Always report all failures in the final summary

---

## Agent domain context

**ml-engineer:**
```
Domain: LSTM-VAE(input_dim=4, hidden_dims=[64,32], latent_dim=8, seq_len=20, beta=0.1, dropout=0.2).
Loss: MSE + beta*KL. Sensors: temp 20-30C, humidity 50-80%, CO2 300-500ppm, light 0-1000lux.
Read src/config.py. No magic numbers. After writing: run smoke tests, fix until green.
```

**backend-engineer:**
```
Domain: FastAPI + SQLite. Sensor sequences of 20 steps. Multi-tenant: filter by tenant_id.
Pydantic v2, SQLAlchemy 2.x async. After writing: run smoke tests, fix until green.
```

**qa-engineer:**
```
Target 90% coverage. Run: ./venv/bin/python -m pytest tests/ --cov=src --cov-fail-under=90
Iterate max 4 times. Write coverage summary to docs/coverage/.
```

**code-reviewer:**
```
Enforce .claude/guardrails/. Output: PASS / PASS WITH NOTES / NEEDS FIXES.
Explicitly check each guardrail. Read-only — do not modify files.
```

---

## Guardrail check (before code-reviewer dispatch)

**STOP WORK:**
- Tight coupling between LSTM-VAE and API layer
- Secrets or API keys in code
- Model checkpoint without metadata
- Test coverage <80%

**WARN:**
- Hard-coded thresholds not in config.py
- Missing error handling
- Code duplication

---

## File ownership

| Agent | Writes to |
|-------|-----------|
| architect | `docs/architecture/` |
| ml-engineer | `src/models/`, `src/config.py` |
| backend-engineer | `src/api/`, `src/db/`, `src/workers/`, `src/live/`, `src/vendors/`, `docs/handoff/`, `alembic/`, `alembic.ini`, `requirements*.txt`, root `README.md`, root-level `*.md` docs |
| qa-engineer | `tests/`, `docs/coverage/` |
| code-reviewer | `docs/review/` |
| devops-lead | `docker/`, `.github/`, `.husky/`, `docs/deployment/`, `docs/runbooks/` |
| tech-lead | `docs/refactor/` |
| frontend-engineer | `web/`, `assets/brand/` |
| orchestrator (you) | `AGENT_MEMORY.md`, `CLAUDE.md`, `.gitignore` — never delegate these |

Root-level config and docs had no owner until 2026-10-05, and the gap stalled
two agents in one session: devops-lead declined `requirements-dev.txt` and
`README.md` as outside `docker/`/`.github/`, then backend-engineer paused on
`alembic.ini` and `RAILWAY_HOSTING.md` for the same reason. Both were right to
ask. They now belong to backend-engineer, except `AGENT_MEMORY.md` and this
file, which stay with the orchestrator.

`src/workers/` had the same gap until 2026-10-06, found while planning the
anomaly-episode writer: the async upload path's persistence point is
`src/workers/upload_consumer.py`, which no row covered. It is API-adjacent
service code and already imports only backend-owned modules
(`src/api/services/`, `src/db/`), so it belongs to backend-engineer. Note the
asymmetry that caused the confusion: `tests/workers/` is qa-engineer's, under
`tests/`.

The lesson both times: when a task's real edit point falls outside every row,
say so and get an owner assigned. Do not pick the nearest-looking agent, and do
not quietly widen your own scope to cover it.

`alembic/` (the migration chain itself, not just `alembic.ini`) is
backend-engineer's, assigned 2026-10-10. Only `alembic.ini` had a row, so the
versions directory was uncovered -- found while renumbering the HNSW migration
on `worktree-hnsw-vector-index`. Migrations are database schema and
backend-engineer already owns `src/db/`, so they belong together.

`src/live/` is backend-engineer's, assigned 2026-10-17. It had no row at all,
which stalled the live-detector task: the fix for a live scope with no model
spans `src/live/detector_resolver.py`, `persistence.py` and `scoring.py`, and
every one of them fell outside every row. The reasoning is the same one that
assigned `src/workers/` on 2026-10-06 — it is API-adjacent service code that
already imports only backend-owned modules (`src/api/services/`, `src/db/`) —
so the two belong together.

Note the asymmetry that made the gap easy to miss, and that still holds: the
live path's *scoring* ends in `src/models/inference.py`, which is
**ml-engineer's**. A live task that changes detector loading therefore needs
both agents, and `src/config.py` constants for live behaviour are ml-engineer's
to add. Do not let a backend agent reach into either.

`docs/runbooks/` is devops-lead's, assigned 2026-10-10, with the same
cross-agent exception as `docs/handoff/`: the domain agent may revise the step
runbook covering its own area when its task says so. The directory is
deliberately mixed — `deploy.md` and `STEP-1-worker-sizing.md` are infra, while
`STEP-2`..`STEP-5` and `native-dec-fixture-baseline.md` are detector/ML
material. A single owner for the whole tree would be wrong, so devops-lead owns
the directory and its infra files, and an ML task that needs a detector runbook
says so explicitly rather than reassigning the row. It earned a row because
`deploy.md` is the live Railway apply procedure and was unowned while
`docs/deployment/railway.md` was being corrected against it.

`docs/deployment/` is devops-lead's, assigned 2026-10-10. The gap surfaced when
`docs/deployment/railway.md` was found stale after commit `2f924fa` deleted all four
`railway*.json` files: the doc still instructs setting a per-service "Config File
Path" to files that no longer exist. Deployment docs describe the same services
devops-lead already owns under `docker/`, so they belong together. Note the live
apply procedure lives in `docs/runbooks/deploy.md`, which this row does NOT cover —
if that file needs editing, get an owner assigned first.

`docs/handoff/` is backend-engineer's, with one exception to the usual
one-owner rule: another agent may add to a handoff spec when its own task
explicitly says so (Task 4 does). It is a cross-agent contract, not one
agent's working notes.

Top-level `docs/*.md` (the 20 loose files directly under `docs/`, not its
subdirectories) is backend-engineer's, assigned 2026-10-30 by the user. The
table covered seven `docs/` subdirectories and backend-engineer's *root-level*
`*.md` row, so the loose files in between — `ANOMALY_CATALOG.md`,
`USER_GUIDE.md`, `anomaly_framework_spec.md` and seventeen others — belonged to
nobody. Found while refreshing the anomaly catalog, which had drifted three
months behind the detectors it documents. The reasoning: the fault taxonomy an
operator-facing doc describes lives in `src/api/services/comprehensive_pipeline.py`
(`_RULE_VOTE_PROFILES`, the band mapping, the two short-circuit gates), which
backend-engineer already owns.

Note the asymmetry, the same shape as the `src/live/` one: the *detectors
themselves* are under `src/models/` and are **ml-engineer's** — MAD, BOCPD,
Mahalanobis, the stuck detector, the pattern classifier. A doc task that
re-derives detector maths or a threshold therefore needs ml-engineer too; one
that documents pipeline precedence and operator-visible labels does not. The
thresholds live in `src/config.py`, also ml-engineer's, so a doc agent reads
them and reports drift rather than changing them.

`.husky/` is devops-lead's, assigned 2026-10-16. It had no row, which surfaced
when the pre-commit hook was found to fail in every git worktree: `node_modules/`
is gitignored, so `pnpm exec lint-staged` cannot resolve and the hook aborts.
Six commits across two rounds were therefore made with `--no-verify`. The hook is
local developer CI and devops-lead already owns `.github/`, so they belong
together. Note the asymmetry that made the gap easy to miss: the `lint-staged`
*config* lives in root `package.json`, which this row does NOT cover — that was
assigned to frontend-engineer for BACKLOG-2 and still has no standing owner.

Two facts worth keeping with this row, both learned the hard way:

- **`core.hooksPath` is an absolute path into the main checkout**
  (`<main>/.husky/_`), so a worktree commit runs the MAIN checkout's copy of
  `.husky/pre-commit` with cwd set to the worktree. A hook fix is therefore
  inert in worktrees until the main checkout's own branch carries it. Anyone
  testing such a fix from a worktree beforehand will see the old hook and
  conclude it does not work.
- **Never commit with `--no-verify` if the commit touches a file the
  lint-staged glob covers.** If the hook cannot run, stop and report. "It would
  have been a no-op anyway" is a judgement made *instead of* the check, and it
  is exactly the reasoning that lets a real bypass through later.

`web/` and `assets/brand/` are frontend-engineer's, assigned 2026-11-10 by the
user during the Grovsen rebrand. Note that **`web/` never had a row at all** —
the agent-model table said "Next.js/React work under `web/` per `web/AGENTS.md`"
and everyone acted on that, but the ownership table below it listed only Python
trees, so the entire operator UI was formally unowned for the whole Next.js
migration. It went unnoticed because no two agents ever contended for it.

`assets/brand/` is the brand source of truth (lockup/icon SVGs, their `-dark`
variants, the favicon and the raster exports) and is committed deliberately
rather than kept out of the repo, so the UI and any future marketing surface
resolve the same artwork. It sits with `web/` because the only consumer is the
Next.js app, which copies from it into `web/app/` and `web/public/brand/`.

One asymmetry worth stating, since it is the same shape as the `src/live/` and
`src/vendors/` ones: the brand *colour decisions* live in
`web/app/globals.css` as design tokens, and that file is the only bridge from a
CSS variable to a Tailwind utility (there is no `tailwind.config.*`). A class
whose token is absent from its `@theme inline` block compiles to nothing and
renders transparent with no error — `bg-surface` did exactly that at nine sites
for months. So a task that adds a utility class touches two files by necessity,
and "it looked fine locally" is not evidence that a token exists.

`.gitignore` is the orchestrator's. It earned a row on 2026-10-06: `docs/*`
had silently ignored `docs/handoff/task3_4_spec.md`, so the Task 3 spec was
written locally in one session and absent from every branch in the next —
Task 3 opened by rebuilding a spec that was never committable. An ignore rule
can make an agent's finished work invisible rather than merely untracked, so
changes to it stay with the orchestrator. Verify any new negation with
`git check-ignore <path>` (no `-v`): it must print nothing and exit 1. With
`-v` it prints the matching negation rule and exits 0, which looks like
failure and is not.

---

## Deployment constraint — the API runs as a SINGLE replica

Do not scale `ai-agronomist-api` beyond one replica, and do not propose it as a
performance fix. Recorded 2026-10-17; see `ADR-009` §0.3 for the full account.

Live readings are deduplicated only by `ON CONFLICT (tenant_id, greenhouse_id,
timestamp) DO NOTHING` (`src/live/persistence.py`). That guard does not work
across replicas, because the timestamp is not a stable function of the bucket:
`ChannelMerger._emit_bucket` stamps the event with the **first raw reading's
timestamp in the bucket** (`src/live/merge.py:222`, `:266`), and the mock source
uses microsecond-precision `datetime.now(timezone.utc)`
(`src/live/sources/mock.py:169`). Two replicas therefore emit *different*
timestamps for the same logical bucket and both rows insert — N replicas means
N× the row rate, silently, with no error anywhere.

Migration `028` (boot resume) made this worse rather than better. Before it, a
multi-replica deploy still required an operator to press Go Live, and that HTTP
request landed on exactly one replica, so only one started streaming — the
invariant was enforced by accident of the request path. Now every replica
self-resumes at boot and nothing enforces it.

The cheapest candidate fix is to floor the bucket timestamp in `_emit_bucket`,
which would make `ON CONFLICT DO NOTHING` deduplicate replicas for free — but it
changes persisted timestamps, so it is deliberately not done. The alternatives
are a Redis leader lock around boot resume, or moving the connectors into
`src/workers/` with a single instance. Tracked in `AGENT_MEMORY.md` under
BACKLOG-7.

`src/vendors/` is backend-engineer's, assigned 2026-10-17. It had no row, which
stalled the wipe/source-collision task: the fix for `raw_readings.source` carrying
two meanings starts at `src/vendors/csv_adapter.py:406`/`:445`, where the CSV
timestamp column's *header string* is written into a column the wipe
(`src/api/services/tenant_data_wipe.py:49`) reads as provenance
(`LIVE_RAW_SOURCE = "live"`). A CSV whose timestamp column is headed
`live:timestamp` would therefore lose its whole upload to a live-data wipe, in
both tables.

Get the trigger right, because the obvious version of it is wrong: a header of
just `live` is **not** enough. `ts_candidates` (`csv_adapter.py:419-424`) only
considers a column whose lowercased header contains `timestamp`, `datetime`,
`date` or `time`, so a bare `live` never becomes a timestamp candidate and never
reaches `source` at all. The wipe's exact-match arm (`source == 'live'`) is
therefore **unreachable from a CSV header**; only the `LIKE 'live:%'` arm is, via
a header such as `live:timestamp` — which carries the `timestamp` keyword, lacks
the `update`/`created` exclusions, and is stored verbatim because
`parse_raw_rows` reads `chunk.columns` before any header cleaning. An acceptance
test written against a bare `live` header proves nothing and passes for the wrong
reason. The reasoning is the one that assigned `src/workers/` on
2026-10-06 and `src/live/` on 2026-10-17 — it is ingestion service code on the
upload path, already imports only backend-owned modules, and the fix is
inseparable from the wipe change in `src/api/services/` — so they belong together.

Note the asymmetry, which is the mirror image of the `src/live/` one: the CSV
path's *sensor-column and light-unit shaping* also lives in `csv_adapter.py`
(`infer_light_unit`, `LUX_TO_W_PER_M2`), and its constants are **ml-engineer's**
in `src/config.py`. A vendors task that changes unit conversion therefore needs
both agents; one that only changes provenance tagging does not. `src/dashboard/`
remains unowned — assign it before editing, do not infer it from this row.

`src/live/scope_control.py:1-23` documents the related in-process constraint:
`_suppressed_scopes` is per-worker, so suppress/resume on one worker is
invisible to the others.

## Standard pipeline

```
Phase 1 — dispatch parallel agents → write state → start watcher → EXIT
Phase 2 — [watcher resumes] → read Phase 1 output → dispatch → write state → start watcher → EXIT
Phase N — [watcher resumes] → dispatch code-reviewer → write state → start watcher → EXIT
Done  — [watcher resumes] → read review → final summary → update AGENT_MEMORY.md
```
