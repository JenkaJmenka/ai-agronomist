# ADR-045: `release/detection-v2` goes to production through `main` (tasks `RD-1` to `RD-5`)

- Status: Proposed (2026-12-10). §2, §3, §6 and §7 are Eugene's goal brief (2026-12-10 19:28Z); the rest is the
  architect's and waits for his read
- Date: 2026-12-10
- Deciders: Eugene (deploy through `main`; rollback plan first; a kill switch without a code deploy; merge by PR;
  smoke test with the MCP; the Friday tag on his ask); architect (everything marked "architect" below)
- Related: ADR-030 §5, §9.1, §9.3, §12 (site detectors, the alerting switch, gate `PR-G3`); ADR-053 (migration
  039, the merge-task pattern); ADR-009 §0.3 (single replica); `docs/runbooks/deploy.md` (mixed versions);
  `CLAUDE.md` "Deployment constraint"
- Tasks: `RD-1` to `RD-5` (new). No field of an existing task was changed.

**Number.** The goal brief calls this "ADR-044". 044 is taken in this checkout
(`ADR-044-pr16r-review-notes-of-pr16-applied-in-the-same-pr.md`), so this is 045. `main` holds its own ADR-038 to
ADR-040 (ADR-053 §6); if `main` also holds a 045, this file is renumbered. *(2026-12-11: `main` holds no 045;
this file keeps its number. The ADRs of this branch that collided with `main` were renumbered to 049..054, and
the references here follow; `ADR-NUMBERING-2026-12-11.md`.)*

**What was read, what was not run.** The architect has no shell. The main checkout is on
`claude/project-thread-jzpdws` and has neither migration 038 nor the site-detector code, so the release side was
read in `.claude/worktrees/PR-16R` (branch `agent/PR-16R`, on top of `agent/PR-16`; whether PR 267 is merged into
`release/detection-v2` was not confirmed): `src/config.py:2966-3012`,
`src/api/services/site_detection_runner.py:57-80`, `:265-409`, `:560-760`,
`src/api/services/site_detection_alerts.py`, `src/api/services/anomaly_episode_service.py:625-705`,
`src/api/routes/site_channels.py`, `alembic/versions/038_episode_verdicts.py`, `039_site_detectors.py`,
`tests/db/test_site_detectors_migration.py`, `tests/models/test_site_detection_switch.py`,
`docker/start-api.sh`, `docker/start-worker.sh`, `.github/actions/backend-changed/action.yml`,
`tests/research/results/product_stuck.md:33-38`. In the main checkout: `docs/runbooks/deploy.md`,
`.railway/railway.ts`, `.github/workflows/backend-tests.yml`, `postgres-tests.yml`, `scripts/agents/dispatch.sh`,
`scripts/agents/tasktool.py`, `.claude/agents/verifier.md`, `devops-lead.md`. **Not read:** `origin/main`, the
release tip, the production database, any Railway state. No test, no git command, no `tasktool.py check` was run.

## 1. Situation

`release/detection-v2` carries the per-site detector layer (ADR-030): three tables in migration `039`, a run after
every upload (API sync path `cold_run_upload.py:428` and worker `upload_consumer.py:704`) and on a timer in the
API (`main.py:189-192`), a read API (`GET /api/greenhouses/{id}/detectors`, `/detectors/episodes`), and alert
rows in `anomaly_episodes` for detector kinds whose switch is on. Gate `PR-G3` switched on `stuck_tolerant` and
`pair_air_canopy` (`src/config.py:3007-3012`).

Facts that shape the plan, each read in the files above:

| # | Fact | Source |
|---|---|---|
| F1 | The API runs `alembic upgrade head` at every boot, under `set -e` | `docker/start-api.sh:2`, `:21` |
| F2 | The worker runs no migration; it waits for the `jobs` table only | `docker/start-worker.sh:20-41` |
| F3 | Chain: `037` → `038` (`episode_verdicts`, from `main`) → `039` (`site_detectors`, release only) | both migration files, `:17-19` |
| F4 | `039` is additive (three new tables, two indexes); its downgrade drops them and nothing else | `039_site_detectors.py:50-132` |
| F5 | Railway builds api, worker and web from GitHub with `checkSuites: true`; CI runs on `push` only for `main` | `.railway/railway.ts:13`, `:35`, `:48`; `backend-tests.yml:8-11` |
| F6 | The alerting switch is a dict read once at import, by the runner and by the read API | `site_detection_runner.py:57-58`, `:388`; `site_channels.py:83` |
| F7 | A switch that is off puts every binding of the kind in `shadow` at the next run (`shadow: alerting not enabled`) | `site_detection_runner.py:390-398` |
| F8 | Alert rows already written stay in `anomaly_episodes`; an existing site episode keeps its mode | `site_detection_alerts.py:198-235`; `site_detection_runner.py:718-719` |
| F9 | The clean-data alert count of `stuck_tolerant` on the research harness: median 16 episodes per week (p90 20.9, max 33) over 12 test weeks; per-site budget is median ≤ 1 | `product_stuck.md:35-38`; `config.py:2972-2975` |
| F10 | CI upgrades a real PostgreSQL to head on every PR; no CI step downgrades | `postgres-tests.yml:78-96` |
| F11 | The API has no public domain; the database has a private endpoint only | `deploy.md:251-253`; `railway.ts:7-8` |

## 2. Decision (a): what "ready" means

The release is ready for Eugene's merge when all of these hold. None is a judgement call.

| # | Condition | Checked by |
|---|---|---|
| R1 | `RD-1` to `RD-4` have `passes: true` and are merged into `release/detection-v2` | `tasktool.py show`, `dispatch.sh` dependency check of `RD-5` |
| R2 | `RD-5` has `passes: true`: `agent/RD-5` contains `origin/main` and `origin/release/detection-v2`, no hand edit outside ADR-053 §3.3 | verifier of `RD-5` |
| R3 | One alembic head, `039`; `038_episode_verdicts.py` is byte for byte `main`'s | `RD-5` acceptance |
| R4 | The PR `agent/RD-5` → `main` is green in every workflow: `backend-tests` (`pytest (unit + integration)`, the full suite), `PostgreSQL Integration Tests` (upgrade to head on PostgreSQL, and since `RD-2` the downgrade `039` → `038` → head), `web-ci`, `openapi-drift`, `agent-orchestration` | GitHub, read by the orchestrator |
| R5 | The two runbooks of `RD-3` and `RD-4` are in that PR | `RD-5` acceptance |
| R6 | Eugene has read §4 (rollback) and said yes to the merge | Eugene |

Not part of "ready": gates `PR-G2` and `PR-G4`, and the tasks `PR-17` to `PR-21` and `PR-23`. What is on the
release branch at merge time ships; the rest follows on `main` later. No `RD` task depends on any of them.

A local full suite is not required: CI can exercise this change. `PASS1_TENANT_CSV` is the one thing CI cannot
run; a local run with it is Eugene's call (`CLAUDE.md`, "Tests").

Code review: `RD-1` is new code and gets the usual review before it merges into the release branch. The merge
PR gets a review only if `RD-5` resolved a conflict by hand (architect's recommendation; the diff is otherwise
code that was reviewed on its own PRs).

## 3. Decision (b): the rollback plan — three levels, the cheapest first

| Level | When | What | Cost |
|---|---|---|---|
| L1 kill switch | Too many alerts from a site detector; everything else works | Set `SITE_DETECTOR_ALERTING_FORCE_OFF` on api **and** worker (§5) | Two service restarts. New alerts stop; rows already written stay (F8) |
| L2 fix forward | A defect with a small, clear fix | Normal loop, PR to `main` | Time |
| L3 old code | The new code cannot stay up | Downgrade the database to the old head, then redeploy the previous deployment of worker, api and web | The three `site_detector*` tables are dropped (F4); they are recomputed from stored readings after the next deploy |

### 3.1 The order at L3: downgrade first, with the new code, then redeploy the old code

A database stamped `039` cannot start the old API. The old image has no revision `039`, `alembic upgrade head`
fails on the unknown revision, and `start-api.sh` exits (F1). With one replica that is an outage, not a
degraded state. Therefore:

1. Stop uploads and drain the queues (`deploy.md`, "Pre-deploy").
2. With the **new** image still deployed (it is the only one that holds `039`'s downgrade): `alembic downgrade
   <old head>`. The old head is what `alembic current` printed before the deploy (expected `038`; the runbook
   records it in its pre-deploy step and does not assume it).
3. Redeploy the previous deployment of the worker, then the api, then web (Railway: Deployments → previous →
   Redeploy). The old API boots, `upgrade head` is a no-op.
4. Between 2 and 3 the new code runs without its tables. Every site-detector run is wrapped
   (`site_detection_runner.py:732-760`: a WARNING, return 0) and the queue is empty, so the window is noisy in
   the log and harmless. The read API `/detectors` returns 500 in that window. Keep the window short.

| Alternative | Cost |
|---|---|
| **Downgrade with the new image, then redeploy old (chosen)** | Drops the detector tables; needs a shell in the running api container or a one-off run of the new image |
| Redeploy old first, downgrade later | Not possible: the old API does not boot on `039` (F1), and the old image cannot run `039`'s downgrade |
| Leave the database at `039` and `alembic stamp 038` by hand | The tables stay, old code boots; but the next deploy of the new code fails on "table already exists" (the ADR-053 §2 trap). Only as a last resort, and then the tables are dropped by hand before the next deploy |
| Restore the pre-deploy backup | Loses every reading and upload since the deploy. Only if data is damaged, which an additive migration does not do |

### 3.2 Backup before the deploy

A backup or snapshot of `ai-agronomist-db` is taken before Eugene merges, and its id or file is written down.
The database has no public endpoint (F11), so `pg_dump` from a laptop does not work as is; the runbook task
finds the working way (Railway volume backup of `postgres-volume`, or a dump from inside the private network)
and marks every command it could not run as unverified. The backup is for damage the plan does not foresee; L3
does not use it.

### 3.3 Alert rows after an L3 rollback (open, not verified)

Rows that site detectors wrote to `anomaly_episodes` carry `detector` = `stuck_tolerant` or `pair_air_canopy`,
`severity` = `unclassified`, `peak_score` NULL (`site_detection_alerts.py:274-294`). They survive the downgrade.
Whether every reader of the old code accepts them was not checked. The runbook gives the count query, makes the
episode list a check after rollback, and gives the delete statement as a step that needs Eugene's yes.

### 3.4 Mixed versions during the deploy

`deploy.md` stands: drain first, worker before api. Two additions for this release:

- **Schema.** The worker never migrates (F2). A new worker that starts before the new API has booted sees a
  database without the `039` tables. With the queue drained nothing runs; an upload in that window would finish
  with a site-detector WARNING and no detector state. Uploads stay paused until the API is healthy.
- **Railway deploys on the merge.** With `checkSuites: true` (F5) all three services build from the new `main`
  commit when its CI is green. Which branch Railway tracks is not in `railway.ts`; the runbook task confirms it.
  If it is `main`, Eugene's merge **is** the deploy: backup and drain come before the merge click, and the
  worker-first order holds only if the runbook finds a way to hold the api deploy. If it cannot, the drained
  queue is what makes the order irrelevant (`deploy.md:103-105`).

## 4. What needs Eugene's yes

| Step | Who acts | Eugene |
|---|---|---|
| Merge `RD-1` to `RD-4` PRs into `release/detection-v2` | Eugene merges per PR | yes, per PR (as today) |
| Backup, pause uploads, drain | Eugene, or the orchestrator on his word (agents are denied Railway mutating commands, `devops-lead.md:20`) | **yes** |
| Merge the PR `agent/RD-5` → `main` | Eugene | **yes** — and it starts the deploy (§3.4) |
| Deploy to production | Railway, after CI on `main` | covered by the merge yes; a separate yes only if auto-deploy is off |
| Smoke test (`RD-4` list) | orchestrator with the MCP, read-only checks plus one upload to a test tenant | no; the upload check uses a test tenant only |
| L1 kill switch | Eugene sets the variable | his own act |
| L3 rollback, and deleting alert rows (§3.3) | Eugene, or the orchestrator on his word | **yes**, each |
| Tag `v-pilot-2026-12-11` | orchestrator | **yes, on his ask only** (§7) |

## 5. Decision (c): the kill switch — `SITE_DETECTOR_ALERTING_FORCE_OFF`

An environment variable read once at import in `src/config.py` (ml-engineer). It can only switch alerting
**off**.

| Value | Effect on `SITE_DETECTOR_ALERTING_ENABLED` |
|---|---|
| unset, empty, blanks | none: the dict is as merged (the gate record) |
| `all` (any case) | every id False |
| `stuck_tolerant`, or a comma list of ids | those ids False, the others as merged |
| anything else in the list (a typo, an unknown id) | **every** id False, and a WARNING |

A non-empty value always logs one WARNING at import that names the variable and the ids forced off.

Why this shape:

- **Off only.** A True still needs a recorded gate (ADR-030 §9.1, §12). The function returns `merged and not
  forced` per id, so no value of the variable can produce a True that the dict does not hold. This amends the
  sentence "no env override" in ADR-030 §9.1 and in the comment at `config.py:3001`: no override *towards on*.
- **One owner, one file.** The runner and the route read the dict (F6). Changing the dict itself, right after
  the literal, needs no edit in `src/api/`. The literal lines stay as they are, so the gate record is still
  readable in one place and `test_enabled_ids_equal_the_gate_record` is untouched (CI does not set the variable).
- **A typo fails to the safe side.** The variable is set under stress. A misspelt id that silently did nothing
  would be the worst outcome; alerts off with a WARNING is the cheapest wrong outcome.
- **Per id, not one boolean.** The risk Eugene named is `stuck_tolerant` (F9); `pair_air_canopy` can stay on.

| Alternative | Cost |
|---|---|
| **Env variable applied to the dict in `src/config.py` (chosen)** | Takes effect at process start: each service restarts once. Not instant |
| A database flag read at each run | No restart, but a new table or column (a fourth migration in this release), a new read in the runner (backend), two owners, and more to roll back |
| Revert the `PR-16` commit | A PR, CI and a full deploy: the slowest path, and exactly what "without a redeploy" excludes |
| A boolean `…_DISABLED=1` for all kinds | Simpler, but switches off `pair_air_canopy` with no reason |

**"Without a redeploy", precisely.** No commit, no PR, no build of new code. A process cannot see a changed
variable without starting again, so each of the two services restarts once; Railway does that itself when a
variable changes (to be confirmed by `RD-3`). The API restart runs `upgrade head` (a no-op) and resumes live
scopes at boot; with one replica the API is away for the length of a boot.

**Both services.** Site detectors run in the API (sync uploads, the timer) and in the worker (queued uploads).
The variable set on one service only leaves the other alerting.

**What it does not do** (F7, F8): it does not remove alert rows already written, and it acts at the next run of
each site (next upload, or next timer tick), not on restart alone. Verification after the flip:
`GET /api/greenhouses/{id}/detectors` shows `alerting_enabled: false` for the id at once (the route reads the
dict), and `state: shadow`, `state_reason: "shadow: alerting not enabled"` after the next run.

**Default = as merged.** `RD-1` changes no value of the dict. If Eugene prefers to *start* production with
`stuck_tolerant` off and switch it on after a look at the shadow output, he sets the variable before the merge;
no code differs. The architect recommends exactly that for the first days (§8, risk 2); it is his decision and
not built into the default.

## 6. Decision (d), (e): the merge task and the smoke list

**`RD-5`, the merge (backend-engineer).** The branch starts at `origin/release/detection-v2` and merges
`origin/main` into it; the PR then goes from `agent/RD-5` to `main`.

| Alternative | Cost |
|---|---|
| **Start at the release tip, merge `main` in, PR to `main` (chosen)** | The verifier's diff is what `main` gained since `REL-M1`: small. `depends_on` works, because `RD-1` to `RD-4` land on the release branch, which is this task's base (`dispatch.sh:130-147`) |
| Start at `origin/main`, merge the release branch in | The same tree, but the verifier's diff is the whole release (every file since the branch point) and `depends_on` cannot be used: the `RD` branches are not ancestors of `main` |
| PR `release/detection-v2` → `main` with no task | Right only when `main` has nothing new and nothing conflicts; `RD-5` reports exactly that case and then makes no commit |

Conflict policy, scope and verifier commands are those of ADR-053 §3 (hand edits only in backend paths and
`tests/`, as the pure union with every line of `main` kept; anything else: `git merge --abort` and `blocked`).
Merge only: no renumbering, no fix, no refactor. The orchestrator's two checks before dispatch are those of
ADR-053 §5, points 1 and 2.

**`RD-4`, the smoke list (devops-lead, `docs/runbooks/`).** A list the orchestrator can run with an MCP or with
curl: each check is one request or one page, with the expected result and what a failure means. The API has no
public domain (F11), so the checks go through the web app and its BFF (`/api/bff/...`), signed in. Minimum:
health; `alembic current` = `039`; site detectors read API (states, episodes, channels); one upload of a
committed fixture to a **test tenant**; the episode list before and after; the detector states after the upload;
the kill-switch read-back. The repo names no MCP server; the list is written tool-neutral (architect's
assumption: a browser or HTTP tool against the web domain).

**`RD-2`, the downgrade on PostgreSQL (devops-lead, CI).** "Tested on a scratch DB": the SQLite chain already has
it (`test_downgrade_drops_tables`, `test_site_detectors_migration.py:135-148`). Production is PostgreSQL, and CI
has a scratch PostgreSQL that is upgraded to head on every PR (F10). One step there seeds a row in each of the
three tables, downgrades to `038`, checks tables and stamp, and upgrades again. It runs on the PR that adds it
and on the merge PR (R4). No new pytest: a `postgres`-marked test that downgrades the shared `test_db` would
pull the schema from under the other tests of that job.

## 7. Decision (f): the tag

`v-pilot-2026-12-11` is an annotated tag on the `main` commit that Railway deployed and that passed the `RD-4`
smoke list. The orchestrator creates and pushes it only when Eugene asks, after the smoke result is reported.

- Smoke fails and L3 is used: no tag. The tag name stays free for the next attempt.
- L1 is in use at tag time: the tag is still made on the same commit (the code is the same); the tag message
  says which ids are forced off.
- The tag is the rollback anchor of the next release: "the previous deployment" then has a name.
- No task: a tag is not a file. Nothing in the repo reads tags (grep over `.github/`, `scripts/`: no match).

## 8. Risks

| # | Risk | Likelihood / effect | Answer |
|---|---|---|---|
| 1 | **Database at `039`, old code** | Certain to break the API at boot if the order is wrong (F1) | §3.1: downgrade first, with the new image; the runbook says it in its first line of "Rollback" |
| 2 | **Alert noise from `stuck_tolerant`** | Harness: median 16 per clean week (F9). In production a site alerts only while its own out-of-fold budget holds (median ≤ 1, p90 ≤ 3) and is demoted after two weeks over p90 (`site_detection_runner.py:588-612`); so the harness figure is the unguarded rate, not the forecast. A site that passes its budget on four clean weeks can still be noisy for up to two weeks | L1 (§5). Recommended: start with `SITE_DETECTOR_ALERTING_FORCE_OFF=stuck_tolerant`, read the shadow episodes of the pilot site, then unset |
| 3 | **Single replica** | Every restart is downtime: the deploy, each L1 flip, each L3 step. Live scopes self-resume at boot | Never scale the API as a fix (`CLAUDE.md`). Flip L1 once, on both services together |
| 4 | Worker ahead of the API on the schema | Small with a drained queue (§3.4) | Uploads paused until the API is healthy |
| 5 | Alert rows unreadable by old code after L3 | Unknown (§3.3) | Episode list is a post-rollback check; delete on Eugene's yes |
| 6 | The variable is added in the dashboard but not in `.railway/railway.ts` | The next `railway config apply` removes it (`deploy.md:176-181`): alerting comes back silently | §9, point 1 |
| 7 | First timer run after deploy calibrates every live site at once | Load on one replica; not measured | Smoke list watches API health for the first timer period |

## 9. Open points

1. **`.railway/railway.ts` has no owner row** in `CLAUDE.md`. The kill-switch variable must be declared there
   (`preserve()`, for api and worker) before any later `railway config apply`, or that apply deletes it (risk
   6). No task was created for the edit: an edit point without an owner is reported, not assigned by the
   architect. Until an owner is named, the runbook carries the warning.
2. **Which branch Railway deploys** and whether a variable change restarts the service by itself: not in the
   repo. `RD-3` confirms both or marks them unverified.
3. **`PR 267`** (`agent/PR-16` with `PR-16T`, `PR-16R`): `RD-1` needs the `PR-G3` values on the release branch
   and stops if they are not there.
4. **Remaining ADR-030 tasks after the merge** (`PR-17` to `PR-21`, `PR-23`, gates `PR-G2`, `PR-G4`): `PR-16`
   and `PR-21` name `origin/release/detection-v2` literally in their acceptance (ADR-042 §2). If the release
   branch is retired (§10), those two lines are re-worded first. Not changed here.

## 10. Advice: keep deploying `main`, retire the release branch

Eugene's question 5. Recommendation: **production stays on `main`; `release/detection-v2` is frozen after the
merge and deleted once the tag exists.**

| Option | For | Against |
|---|---|---|
| **Deploy `main`, retire the release branch (recommended)** | CI runs on every push to `main` and Railway waits for it (F5); one line of history; the tag and "previous deployment" mean one thing; no second merge direction | The open ADR-030 tasks move their base ref to `main` (§9, point 4): one small re-wording |
| Point Railway at `release/detection-v2` | No merge today | `backend-tests` and `postgres-tests` run on `push` for `main` only, so a push to the release branch has no CI run for Railway to wait for: it deploys untested, or not at all. `main` falls behind production, and every hotfix needs two merges |
| Keep both, merge release → `main` for each deploy | Unfinished work stays off `main` | The cost paid this week (ADR-051, ADR-053, ADR-054: two merge tasks, a migration renumber, a contradicting test) recurs at every deploy. The alerting switch and the shadow mode already keep unfinished detectors off for users, which is what the branch was for |
