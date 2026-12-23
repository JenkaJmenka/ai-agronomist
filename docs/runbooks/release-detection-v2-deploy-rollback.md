# Release `detection-v2`: deploy to production, and roll it back

**Decision record:** `docs/architecture/ADR-045-release-detection-v2-to-production.md` (sections 3, 4, 5, 8).
**Base runbook:** `docs/runbooks/deploy.md`. This file links to it and adds only what this release changes.
**Reader:** Eugene, or the orchestrator acting on his word. Agents never run a Railway mutating command.

What this release adds: migration `039` (three tables `site_detectors`, `site_detector_events`,
`site_detector_episodes`), per-site detectors that run in the API and in the worker, a read API
`GET /api/greenhouses/{greenhouse_id}/detectors`, and alert rows in `anomaly_episodes` for the detector kinds whose
switch is on. The kill switch `SITE_DETECTOR_ALERTING_FORCE_OFF` comes with task `RD-1`.

**Marks.** Every Railway command and every Railway dashboard path below carries one of two marks:

- `verified 2026-12-10 (<source>)`: read in this repo at the file and line named, or stated by Eugene on that date.
  No Railway command was run for this runbook: the Railway CLI is not installed in the agent environment and
  Railway's documentation site was not reachable from it.
- `UNVERIFIED: confirm before use`: not run and not found in the repo. Check it in the dashboard before you rely on it.

**Placeholders.** `OLD_HEAD` is the alembic revision you record in step 2.1. `<tenant>` and `<greenhouse>` are a
tenant id and a greenhouse id of the pilot site.

**Two helpers used below.** Both run in a shell inside the running `ai-agronomist-api` container. How to get that
shell: step 2.1.

Helper A, alembic with the same `DATABASE_URL` rewrite as `docker/start-api.sh:9-18`. Alembic needs it: with a plain
`postgresql://` URL `alembic/env.py:94-103` takes the sync engine path, and the image installs `asyncpg`, not
`psycopg2` (`Dockerfile:16`).

```bash
cd /app
export DATABASE_URL="$(python -c 'import os; u = os.environ["DATABASE_URL"]; s, r = u.split("://", 1); print("postgresql+asyncpg://" + r if s in ("postgres", "postgresql") else u)')"
alembic current
```

Helper B, one SQL statement through the app's own session (`src/db/session.py:17-29` rewrites the URL itself; the
same pattern as `docker/start-worker.sh:23-41`). The API image has no `psql` and no `pg_dump` (`Dockerfile:6-10`).

```bash
cd /app && SQL="<statement>" python - <<'PY'
import asyncio, os
from sqlalchemy import text
from src.db.session import AsyncSessionLocal

async def main():
    async with AsyncSessionLocal() as s:
        res = await s.execute(text(os.environ["SQL"]))
        if res.returns_rows:
            for row in res.all():
                print(tuple(row))
        else:
            print("rows affected:", res.rowcount)
        await s.commit()

asyncio.run(main())
PY
```

---

## 1. Who says yes

From ADR-045 section 4. A bold **yes** means: nobody acts before Eugene says yes for that step.

| Step | Who acts | Eugene's yes |
|---|---|---|
| Merge the `RD-1` to `RD-4` PRs into `release/detection-v2` | Eugene, per PR | yes, per PR (as today) |
| Backup, pause uploads, drain the queues (section 2) | Eugene, or the orchestrator on his word. Agents are denied Railway mutating commands | **yes** |
| Merge the PR `agent/RD-5` → `main` (step 3.1) | Eugene | **yes**. This merge starts the deploy (step 2.6) |
| Deploy to production | Railway, after CI on `main` | covered by the merge yes. A separate yes only if auto-deploy is off |
| Smoke test (`docs/runbooks/release-detection-v2-smoke.md`) | the orchestrator, read-only checks plus one upload to a test tenant | no. The upload uses a test tenant only |
| Kill switch, level 1 (section 4) | Eugene sets the variable and presses Redeploy | his own act |
| Back to the old code, level 3 (section 6) | Eugene, or the orchestrator on his word | **yes** |
| Delete the alert rows (section 6, "Alert rows that stay") | Eugene, or the orchestrator on his word | **yes**, separately from level 3 |
| Tag `v-pilot-2026-12-11` (section 8) | the orchestrator | **yes, on his ask only** |

The API stays at **one replica** through every step of this runbook. Never scale `ai-agronomist-api` beyond one
replica, not as a fix and not for the deploy (`CLAUDE.md`, "Deployment constraint").

---

## 2. Before the merge

Everything in this section happens **before** Eugene merges the PR into `main`. Railway deploys from `main`, so
the merge **is** the deploy (step 2.6). The steps are in the order to run them. The kill-switch decision (2.2) comes
before the deployment ids (2.3) because setting the variable ends with a Redeploy, which creates new deployment ids.

**2.1 Record the production alembic revision (OLD_HEAD).**

1. Open a shell in the running `ai-agronomist-api` service. Command: `railway ssh --service ai-agronomist-api`. `UNVERIFIED: confirm before use` (no source in the repo; the dashboard may offer the same under ai-agronomist-api → the active deployment → SSH / shell, also `UNVERIFIED: confirm before use`).
2. Run Helper A (`alembic current`).
3. Expected: one line `038 (head)`. `038` is the head of `origin/main` today (`alembic/versions/038_episode_verdicts.py` is the newest file there).
4. Write the revision down. It is **OLD_HEAD** in the rest of this runbook.
5. If it is not `038`, or the command fails: **stop and tell Eugene.** Do not merge. The level-3 rollback in section 6 depends on this value.

**2.2 Decide the kill-switch start value.**

1. Check that the merge carries the kill switch: `git fetch origin && git show origin/agent/RD-5:src/config.py | grep -n SITE_DETECTOR_ALERTING_FORCE_OFF`. Expected: at least one line. If it prints nothing, the kill switch of section 4 does not exist in the code you are about to deploy: stop and tell Eugene.
2. Eugene decides. ADR-045 recommends starting with `SITE_DETECTOR_ALERTING_FORCE_OFF=stuck_tolerant` on both services, reading the shadow episodes of the pilot site, then unsetting it (ADR-045 section 8, risk 2). The reason: on the research harness `stuck_tolerant` gave a median of 16 episodes per clean test week (`tests/research/results/product_stuck.md:35-38`). That is the unguarded rate, not a forecast for production (ADR-045 section 8).
3. If Eugene chooses a value: set it on **both** `ai-agronomist-api` and `ai-agronomist-worker`, as in section 4, steps 2 to 4. Dashboard: service → Variables → New Variable. `UNVERIFIED: confirm before use`.
4. **Eugene must press Redeploy** on each of the two services after setting the variable: a variable change does not restart a service; Railway detects the new variable and asks for Redeploy. `verified 2026-12-10 (Eugene, 2026-12-10 19:52Z)`. The old code ignores the variable, so this costs one API boot of downtime and changes nothing else. Press it anyway: whether a variable that was set but not redeployed goes into the merge's deploy is `UNVERIFIED: confirm before use`.
5. If Eugene chooses no value: leave the variable unset. Write down the choice either way.

**2.3 Record the current deployment ids (the "previous deployment" of the rollback).**

1. For each of `ai-agronomist-worker`, `ai-agronomist-api` and `web`: dashboard: service → Deployments → the active (top) deployment → copy its id and commit. Path to the Deployments list: `verified 2026-12-10 (docs/runbooks/deploy.md:150)`; where the id is shown on it: `UNVERIFIED: confirm before use`.
2. Expected: three ids, all on the same `main` commit (the one before the merge). If the commits differ, write all three down anyway and tell Eugene before the merge.
3. Write the three ids down as `PREV_WORKER`, `PREV_API`, `PREV_WEB`. Section 6 redeploys exactly these.

**2.4 Take a backup of `ai-agronomist-db` and write down its id or file name.**

The database has a private network endpoint only (`.railway/railway.ts:8`, no TCP proxy), so `pg_dump` from a
laptop does not reach it. Use one of these, in this order of preference:

1. Volume backup of `postgres-volume`: dashboard: ai-agronomist-db → Backups → create a backup now. `UNVERIFIED: confirm before use`. Expected: a new backup entry with a time stamp. Write down its name or id.
2. If there is no Backups tab: `pg_dump` from inside the private network, in a shell of the `ai-agronomist-db` service (the API image has no `pg_dump`, `Dockerfile:6-10`). Shell: `railway ssh --service ai-agronomist-db`, `UNVERIFIED: confirm before use`. Then `pg_dump -Fc -f /tmp/pre-detection-v2-$(date -u +%Y%m%dT%H%MZ).dump "$DATABASE_URL"`, then copy the file off the container. The way to copy it out is `UNVERIFIED: confirm before use`.
3. `railway connect ai-agronomist-db` is named in `docs/security/deploy-runbook-phase2.md:46`, but that file records no run of it and the database has no public endpoint. `UNVERIFIED: confirm before use`.
4. If none of these works: **stop and tell Eugene.** Do not merge without a backup.

The backup is for damage this plan does not foresee. The level-3 rollback does not use it (section 6, "Do not").

**2.5 Pause uploads and drain the queues.**

1. Follow `docs/runbooks/deploy.md`, section "Pre-deploy: drain the upload queue", steps 1 to 3. Do not continue until its three checks are 0.
2. Two notes on that section for this release. `MAINTENANCE_MODE` is not read anywhere under `src/` (searched 2026-12-10), so its step 1 flag does nothing. Its other way to pause, suspending the API (dashboard path in `docs/runbooks/deploy.md:42-43`, `UNVERIFIED: confirm before use`), conflicts with this release: the API must be running when the merge deploys it, because the API boot runs the migration (step 3.4). If you suspend the API, Eugene decides when it comes back before the merge.
3. Uploads stay paused until step 3.6.

**2.6 Know which branch Railway deploys and when.**

1. Railway deploys from `main`. `verified 2026-12-10 (Eugene, 2026-12-10 19:52Z)`.
2. `ai-agronomist-api`, `ai-agronomist-worker` and `web` build from GitHub with `checkSuites: true`, so Railway waits for the GitHub checks on the new `main` commit before it deploys. `verified 2026-12-10 (.railway/railway.ts:13, :35, :48)`. Whether Railway needs every check green or only the ones it watches: `UNVERIFIED: confirm before use`, dashboard: service → Settings → Source. `UNVERIFIED: confirm before use`.
3. Result: when CI on `main` is green, the deploy starts by itself. Everything above happens before the merge click.

---

## 3. Deploy

**3.1 Merge.** Eugene merges the PR `agent/RD-5` → `main`, after his yes (section 1) and only when ADR-045 section 2
(R1 to R6) holds. Write down the merge commit as `NEW_SHA`.

**3.2 Watch CI on `main`.** GitHub → Actions, filter branch `main`, commit `NEW_SHA`. These workflows run on a push to
`main`: `backend-tests`, `research-tests`, `PostgreSQL Integration Tests`, `web-ci`, `openapi-drift`,
`agent-orchestration` (`.github/workflows/*.yml`, `on.push.branches`). Expected: all green. If one fails: the deploy
should not start (step 2.6). Uploads stay paused. Tell Eugene; the fix is level 2 (section 5).
`research-tests` (job `pytest (research)`, offline research spikes in `tests/research`) is not the merge gate; it
has its own workflow so a research failure does not turn `backend-tests` red. If only `research-tests` is red, still
tell Eugene before going on.

**3.3 Watch the three Railway builds.** Dashboard: each service → Deployments → the new deployment on `NEW_SHA`. `verified 2026-12-10 (docs/runbooks/deploy.md:150, Deployments list)`.

1. `ai-agronomist-api` and `ai-agronomist-worker` build when the merge changes a file under their watch patterns (`src/**`, `alembic/**` and others, `.railway/railway.ts:14`, `:49`). This merge changes `src/` and `alembic/`, so both build.
2. `web` builds only if the merge changes a file under `web/` (`.railway/railway.ts:36`). If it does not, `web` keeps `PREV_WEB` and there is nothing to watch for it.
3. **Order.** `docs/runbooks/deploy.md`, section "Deploy order", asks for worker, then api, then web. With auto-deploy on, all three build from the same commit at the same time. No way to hold the api build back was found in the repo: `UNVERIFIED: confirm before use`. What makes the order safe is the drained queue and the paused uploads: with nothing in flight, the order does not matter (`docs/runbooks/deploy.md:103-105`).
4. **Schema.** The worker runs no migration; it only waits for the `jobs` table (`docker/start-worker.sh:20-41`). A new worker that is up before the new API has booted sees a database without the `039` tables. With the queue drained nothing runs there. An upload in that window would finish with a site-detector WARNING and no detector state. This is why uploads stay paused until the API is healthy (ADR-045 section 3.4).

**3.4 Read the API boot log.** Dashboard: ai-agronomist-api → the new deployment → Deploy Logs (`UNVERIFIED: confirm before use`), or `railway logs -s ai-agronomist-api` (`verified 2026-12-10 (.claude/skills/perf-investigation/SKILL.md:125)`). Expected, in this order:

1. `Running database migrations...` (`docker/start-api.sh:20`).
2. alembic's line for the upgrade to 039: `Running upgrade 038 -> 039` (alembic's own log format; the revision ids are from `alembic/versions/039_site_detectors.py:18-19`).
3. `Starting API on dual-stack fd bind, port ...` (`docker/start-api.sh:24`).
4. If you set the kill switch in step 2.2: one WARNING that names `SITE_DETECTOR_ALERTING_FORCE_OFF` and the ids forced off (ADR-045 section 5). If it is missing, the variable is not applied: see section 4, step 6.

If the log stops after line 1 with an alembic error, the API does not start (`set -e`, `docker/start-api.sh:2`). With
one replica that is an outage. Uploads stay paused. Tell Eugene at once; the choice is level 2 or level 3.

**3.5 Check the revision.** In a shell of the new `ai-agronomist-api` (step 2.1, item 1), run Helper A. Expected:
`039 (head)`. If it is anything else: uploads stay paused, tell Eugene.

**3.6 Re-enable uploads.** Undo what you did in step 2.5 (`docs/runbooks/deploy.md`, section "Deploy order", item 4).
Only after the API is healthy and step 3.5 printed `039 (head)`.

**3.7 Smoke test.** Run the list in `docs/runbooks/release-detection-v2-smoke.md` (written by task `RD-4`). If a check
fails, the list says what it means; the answer is section 4, 5 or 6 of this runbook.

---

## 4. Kill switch (rollback level 1)

Use it when a site detector raises too many alerts and everything else works. No commit, no PR, no build. It can only
switch alerting **off**.

**What the values do** (ADR-045 section 5; the code is in `src/config.py`, from task `RD-1`). The ids are the keys of
`SITE_DETECTOR_ALERTING_ENABLED` (`src/config.py:3007-3012`): `stuck_tolerant`, `pair_psychrometric`,
`pair_air_canopy`, `pair_redundant`.

| `SITE_DETECTOR_ALERTING_FORCE_OFF` value | Effect |
|---|---|
| unset, empty, or only blanks | none: alerting as merged (`stuck_tolerant` and `pair_air_canopy` on) |
| `all` (any case) | every detector kind off |
| one id, e.g. `stuck_tolerant`, or a comma list, e.g. `stuck_tolerant,pair_air_canopy` | those kinds off, the others as merged |
| a list with anything that is not a known id (a typo) | **every** kind off, and a WARNING |

Any non-empty value logs one WARNING at start-up that names the variable and the ids it forced off.

**It must be set on both services.** Site detectors run in the API (sync uploads,
`src/api/services/cold_run_upload.py:428`, and the timer started at `src/api/main.py:188-193`) and in the worker
(queued uploads, `src/workers/upload_consumer.py:704`). Set on one service only, the other keeps alerting.

**Steps.**

1. Eugene decides the value from the table above. Write it down.
2. Dashboard: ai-agronomist-api → Variables → New Variable: name `SITE_DETECTOR_ALERTING_FORCE_OFF`, the value from step 1. `UNVERIFIED: confirm before use`. Setting it does not restart the service: Eugene must press Redeploy afterwards (step 4).
3. Dashboard: ai-agronomist-worker → Variables → New Variable: same name, same value. `UNVERIFIED: confirm before use`. Eugene must press Redeploy afterwards (step 4).
4. **Eugene presses Redeploy** on ai-agronomist-api and on ai-agronomist-worker. Setting the variable alone does not restart a service: Railway detects the new variable and asks for Redeploy. `verified 2026-12-10 (Eugene, 2026-12-10 19:52Z)`. Press both together, so the switch flips once (ADR-045 section 8, risk 3).
5. Each service restarts once. The API is away for the length of one boot (one replica). It runs `alembic upgrade head` again (a no-op) and resumes live scopes at boot.
6. Verify, sign 1: the boot log of **each** service shows one WARNING that names `SITE_DETECTOR_ALERTING_FORCE_OFF` and the ids forced off. Logs: `railway logs -s ai-agronomist-api` (`verified 2026-12-10 (.claude/skills/perf-investigation/SKILL.md:125)`) and `railway logs -s ai-agronomist-worker` (`UNVERIFIED: confirm before use`, same form, other service). If a service shows no WARNING, its variable is not applied: check the name and press Redeploy on that service again.
7. Verify, sign 2, at once: `GET /api/greenhouses/{greenhouse_id}/detectors?tenant_id=<tenant>` shows `alerting_enabled: false` for every row of a forced-off kind (`src/api/routes/site_channels.py:69-101` reads the switch at request time). The API has no public domain, so call it through the web app's BFF while signed in: `/api/bff/greenhouses/<greenhouse>/detectors?tenant_id=<tenant>` (`web/app/api/bff/[...path]/route.ts`). If it still shows `true`: the API did not restart with the variable; go back to step 6.
8. Verify, sign 3, after the next run of the site: rows of a forced-off kind show `state: shadow` and `state_reason: shadow: alerting not enabled` (`src/api/services/site_detection_runner.py:80`, `:388-394`). The next run is the next upload of that site, or the next timer tick (first tick 300 s after boot, then every 900 s, unless `SITE_DETECTOR_TIMER_*` is set; `src/api/services/site_detection_settings.py:21-22`).

**What it does not do.**

- Alert rows already written to `anomaly_episodes` stay. The switch stops new alerts only.
- A site changes state at its next run (step 8), not at the restart.

**Switch back.**

1. Dashboard: ai-agronomist-api → Variables → delete `SITE_DETECTOR_ALERTING_FORCE_OFF`. `UNVERIFIED: confirm before use`. Eugene must press Redeploy afterwards (step 3).
2. Dashboard: ai-agronomist-worker → Variables → delete `SITE_DETECTOR_ALERTING_FORCE_OFF`. `UNVERIFIED: confirm before use`. Eugene must press Redeploy afterwards (step 3).
3. **Eugene presses Redeploy** on both services. `verified 2026-12-10 (Eugene, 2026-12-10 19:52Z)`.
4. Verify: no WARNING about the variable in either boot log; `alerting_enabled: true` again for `stuck_tolerant` and `pair_air_canopy` in the detectors read API.

**Warning: a later `railway config apply` removes the variable.** `SITE_DETECTOR_ALERTING_FORCE_OFF` is not declared in `.railway/railway.ts` (the api env list is at `:18`, the worker's at `:53`). That file owns the whole project, so an apply removes what it does not declare, and alerting comes back silently. `railway config apply` and its rule: `verified 2026-12-10 (docs/runbooks/deploy.md:176-181, :198-200)`, section "RULE - never apply a plan unless it reports 0 to destroy". **Do not run an apply while the switch is in use.** `.railway/railway.ts` has no owner row in `CLAUDE.md` yet (ADR-045 section 9, point 1).

---

## 5. Fix forward (rollback level 2)

For a defect with a small, clear fix: the normal loop (task, PR to `main`, CI green, Eugene merges), which deploys like
section 3. Use the kill switch (section 4) meanwhile if the defect is alert noise.

---

## 6. Back to the old code (rollback level 3)

**Downgrade the database BEFORE redeploying the old code, and run the downgrade with the NEW code still deployed.**

Why. The API runs `alembic upgrade head` at every boot under `set -e` (`docker/start-api.sh:2`, `:21`). The old
image has no revision `039`, so on a database at `039` its `upgrade head` fails, the old API does not start, and with
one replica that is an outage. Only the new image holds `039`'s downgrade (`alembic/versions/039_site_detectors.py:127-132`).

This follows `docs/runbooks/deploy.md`, section "Rollback" (pause, drain, redeploy the previous worker, then api),
and adds one thing this release needs: the database downgrade before the redeploy (steps 2 to 6 below).

This needs Eugene's **yes**. Have `OLD_HEAD` (step 2.1) and `PREV_WORKER`, `PREV_API`, `PREV_WEB` (step 2.3) at hand.
If `OLD_HEAD` was not recorded, stop and tell Eugene: do not type `038` from memory.

**Steps.**

1. Pause uploads and drain the queues: `docs/runbooks/deploy.md`, section "Pre-deploy: drain the upload queue" (with the notes of step 2.5). Do not continue until its three checks are 0.
2. Open a shell in the running **new** `ai-agronomist-api`: `railway ssh --service ai-agronomist-api`, `UNVERIFIED: confirm before use` (or the dashboard shell of step 2.1, `UNVERIFIED: confirm before use`). A one-off run of the new image works too if it gets the same `DATABASE_URL`; that way is `UNVERIFIED: confirm before use`.
3. Run the first two lines of Helper A (the `DATABASE_URL` rewrite of `docker/start-api.sh:9-18`), then `alembic current`. Expected: `039 (head)`. If not, stop and tell Eugene.
4. Run `alembic downgrade OLD_HEAD`, with the value you recorded, e.g. `alembic downgrade 038`. Expected: alembic's line `Running downgrade 039 -> 038`, no error.
5. Verify the revision: `alembic current`. Expected: `OLD_HEAD` (for `038` without `(head)`, because the new code's head is still `039`).
6. Verify the tables with Helper B, `SQL="SELECT table_name FROM information_schema.tables WHERE table_name IN ('site_detectors', 'site_detector_events', 'site_detector_episodes', 'episode_verdicts')"`. Expected: exactly one row, `('episode_verdicts',)`. If a `site_detector*` table is still listed, or `episode_verdicts` is missing: stop and tell Eugene. Do not redeploy.
7. Redeploy the previous deployment of the **worker**: dashboard: ai-agronomist-worker → Deployments → `PREV_WORKER` → Redeploy. `verified 2026-12-10 (docs/runbooks/deploy.md:150)`. Wait until it is active. Expected log: `Database schema ready.`, then `Starting queue worker...` (`docker/start-worker.sh:33`, `:43`).
8. Redeploy the previous deployment of the **api**: dashboard: ai-agronomist-api → Deployments → `PREV_API` → Redeploy. `verified 2026-12-10 (docs/runbooks/deploy.md:150-151)`. Expected boot log: `Running database migrations...`, no `Running upgrade` line (`upgrade head` is a no-op at `OLD_HEAD`), then `Starting API on dual-stack fd bind, port ...`. If the boot fails on alembic, the database is not at the old head: tell Eugene at once.
9. Redeploy the previous deployment of **web** if step 3.3 built a new one: dashboard: web → Deployments → `PREV_WEB` → Redeploy. `verified 2026-12-10 (docs/runbooks/deploy.md:150, same path)`.
10. Health checks: each service shows healthy in the Railway dashboard (`verified 2026-12-10 (docs/runbooks/deploy.md:120-121)`), and the API `/health` returns 200 (`docs/runbooks/deploy.md`, section "Post-deploy", step 1; healthcheck paths `.railway/railway.ts:16`, `:38`). Run Helper A again in the old API: expected `OLD_HEAD (head)`.
11. Check the alert rows (below, "Alert rows that stay") before you re-enable uploads.
12. Re-enable uploads (undo step 1).

**Expected noise between step 4 and step 8.** The new code runs without its tables. Each site-detector run logs a
WARNING `site detectors failed for tenant=... greenhouse=... trigger=...` and returns 0
(`src/api/services/site_detection_runner.py:750-760`); with the queue drained, only the API timer runs.
`GET .../detectors` answers 500. Both are expected. Keep the window short.

### What is lost

The three tables `site_detectors`, `site_detector_events`, `site_detector_episodes` and their rows
(`alembic/versions/039_site_detectors.py:127-132`). They are recomputed from stored readings after the next deploy of
the new code. Nothing else: `039` touches no other table.

### Alert rows that stay

Rows the site detectors wrote to `anomaly_episodes` survive the downgrade. They carry `detector` = one of the
detector ids, `severity` = `unclassified` and `peak_score` NULL (`src/api/services/site_detection_alerts.py:52`,
`:274-294`). Whether every reader in the old code accepts them was not checked (ADR-045 section 3.3).

1. Count them with Helper B: `SQL="SELECT detector, count(*) FROM anomaly_episodes WHERE detector IN ('stuck_tolerant', 'pair_psychrometric', 'pair_air_canopy', 'pair_redundant') GROUP BY detector"`. Write the counts down. No rows: nothing more to do.
2. Open the anomalies page of the web app (`/anomalies`, on the old code) for the pilot site. Expected: the episode list loads.
3. If it does not load: **needs Eugene's yes.** Then, with Helper B: `SQL="DELETE FROM anomaly_episodes WHERE detector IN ('stuck_tolerant', 'pair_psychrometric', 'pair_air_canopy', 'pair_redundant') AND severity = 'unclassified' AND peak_score IS NULL"`. Expected: `rows affected:` equal to the sum of step 1. The delete also removes their `episode_explanations` and `episode_verdicts` rows (`ON DELETE CASCADE`, `alembic/versions/035_episode_explanations.py:30`, `038_episode_verdicts.py:32`). Reload the anomalies page.

### Do not

- Do not redeploy the old code on a database at `039`. The old API does not start (see "Why" above).
- Do not use `alembic stamp` as a shortcut. The tables stay, and the next deploy of the new code fails on "table already exists".
- Do not restore the backup of step 2.4 for anything but damaged data. A restore loses every reading and upload since the backup.
- Do not scale the API beyond one replica (`CLAUDE.md`, "Deployment constraint").

---

## 7. Risks

From ADR-045 section 8, shortened.

| Risk | Sign | Answer |
|---|---|---|
| Database at `039`, old code | old API boot fails on alembic; API down | section 6: downgrade first, with the new code |
| Alert noise from `stuck_tolerant` | many new `stuck_tolerant` rows in the episode list (harness median 16 per clean week, `tests/research/results/product_stuck.md:35-38`) | kill switch, section 4; ADR recommends starting with `stuck_tolerant` forced off (step 2.2) |
| Single replica | every restart is downtime: the deploy, each kill-switch Redeploy, each level-3 step | never scale the API; flip the switch once, on both services together |
| Worker ahead of the API on the schema | site-detector WARNING on an upload before the API booted | uploads paused until the API is healthy (step 3.6) |
| Alert rows unreadable by old code after level 3 | anomalies page does not load | count, check, delete on Eugene's yes (section 6) |
| Variable set in the dashboard, not in `.railway/railway.ts` | alerting back after a config apply; no WARNING in the boot log | no apply while the switch is in use (section 4) |
| First timer run calibrates every live site at once | API slow or unhealthy about 300 s after boot | the smoke list watches API health for the first timer period |

---

## 8. After a good deploy

The tag `v-pilot-2026-12-11` is an annotated tag on the deployed `main` commit (`NEW_SHA`). The orchestrator makes it
**only when Eugene asks**, after the smoke result is reported (ADR-045 section 7).

- Smoke failed and level 3 was used: no tag. The name stays free for the next attempt.
- The kill switch is in use at tag time: tag the same commit; the tag message says which ids are forced off.
