# Post-deploy smoke list — release/detection-v2

Run this list once, right after `release/detection-v2` is deployed to
production (ADR-045 §6, task RD-4; `docs/architecture/ADR-045-release-detection-v2-to-production.md`,
which lands with the release plan). Each check is **one request or one page**.
A browser tool, an HTTP tool or `curl` can run any check marked **MCP**; a
check marked **operator** needs the Railway dashboard (logs, service health)
and is done by a person.

- **stop** — the check failed: end the smoke test here and go to
  `docs/runbooks/release-detection-v2-deploy-rollback.md`.
- **continue** — record the failure in the result form (§I) and go on.

This list never deletes data. The only writing check is the upload in §E, and
it goes to a **test tenant**.

---

## How to reach the API

The API (`ai-agronomist-api`) has **no public domain** (`docs/runbooks/deploy.md`,
"Follow-ups: security audit Phase 3", item 1). Every MCP check therefore goes
through the web app at:

```
https://web-production-cd280.up.railway.app
```

(the `web` service domain in `.railway/railway.ts`, `serviceDomains`).

**Sign in first.** Open `/login` on that domain and sign in as a user of the
test tenant. Without a session, a page redirects to `/login` and a BFF request
answers 401 (`web/proxy.ts`, header comment). A browser tool keeps the session
cookie by itself; an HTTP tool or `curl` must send the session cookie of a
signed-in browser.

**BFF path rule** (`web/app/api/bff/[...path]/route.ts` with
`web/app/api/bff/_lib/forwardToUpstream.ts`): everything after the BFF prefix
is joined and sent to the API under its own API prefix, with the query string
kept. Example: the browser path `/api/bff/feedback/review-queue?tenant_id=x`
reaches the API as `/api/feedback/review-queue?tenant_id=x`. So an API path
`/api/greenhouses/{greenhouse_id}/detectors` is written
`/api/bff/greenhouses/{greenhouse_id}/detectors`. Two details of that route:

- **The tenant is always the session's.** If the query has a `tenant_id`
  parameter, the BFF overwrites it with the signed-in user's tenant; it never
  adds one. Write `tenant_id=<TENANT_ID>` anyway (the API requires it on every
  route below); the value the API answers with is the session tenant.
- Only API routes under the API prefix are reachable. `/health` and
  `alembic current` are not: they are **operator** checks below.

The upload goes through its own route, `/api/bff/inference/upload-async`
(`web/app/api/bff/inference/upload-async/route.ts`), not the catch-all; it
takes the tenant from the session too.

In the paths below, replace `{greenhouse_id}` with `<GREENHOUSE_ID>` and
`{job_id}` with the job id of §E.

---

## A. Before you start

Fill in once, at the top of your result form (§I):

| Item | Value |
|---|---|
| `<TENANT_ID>` | a **test tenant, never a grower's** (as `docs/runbooks/deploy.md`, "Step 2 — Smoke test") — the tenant of the user you sign in as |
| `<GREENHOUSE_ID>` | a greenhouse id of that test tenant that will receive the upload of §E. Best: one with no site-detector rows yet, so §D sees the "no rows" case |
| Kill-switch start value | the value of `SITE_DETECTOR_ALERTING_FORCE_OFF` chosen at deploy time on **both** `ai-agronomist-api` and `ai-agronomist-worker`: `unset`, `all`, or the comma list of ids forced off (ADR-045 §5; the variable is added by task RD-1). S16, S17 and S19 depend on it |
| Deployed commit | the `main` commit Railway deployed |

Web pages take the scope from the URL: `?gh=<GREENHOUSE_ID>`; the tenant
defaults to the session's (`web/lib/useScope.ts`). Do not add a `tenant=`
parameter that differs from the session tenant: the upload of §E would then be
refused with 403 (`src/api/auth.py`, `enforce_tenant_access`).

---

## B. Is it up — every check: **stop** on failure

### S1 — API health
- **Who:** operator
- **Where:** Railway dashboard → `ai-agronomist-api` → the latest deployment is
  *Active* and its health check passed. The health check path is `/health`
  (`.railway/railway.ts`, `ai-agronomist-api` `healthcheck`; route in
  `src/api/routes/health.py`). The BFF cannot reach it: it sits outside
  the API prefix.
- **Input:** none
- **Expected:** deployment active, health check green; `/health` answers
  `{"status": "ok"}`.
- **A failure means:** the API did not boot (often a migration error, see S4)
  or crashes at start.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

### S2 — Web health
- **Who:** MCP
- **Request:** `GET https://web-production-cd280.up.railway.app/api/health`
  (no sign-in needed: `web/lib/auth/routeAuthDecision.ts`, `PUBLIC_PATH_PREFIXES`)
- **Input:** none
- **Expected:** HTTP 200, body `{"status":"ok"}` (`web/app/api/health/route.ts`).
- **A failure means:** the web service is down or did not deploy. Nothing
  else in this list can run.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

### S3 — Sign-in page
- **Who:** MCP
- **Page:** `https://web-production-cd280.up.railway.app/login`
  (`web/app/login/page.tsx`), then sign in as a test-tenant user.
- **Input:** the test user's sign-in.
- **Expected:** the page renders; after sign-in the home page opens.
- **A failure means:** the web auth setup is broken (auth database or email
  provider variables). Without a session, no MCP check below can run.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

### S4 — Migration to 039 in the API boot log
- **Who:** operator
- **Where:** Railway → `ai-agronomist-api` → the deploy logs of the new
  deployment. `docker/start-api.sh` prints `Running database migrations...`
  and runs `alembic upgrade head`, then prints `Starting API on dual-stack fd
  bind, port …`.
- **Input:** none
- **Expected:** between those two lines, alembic logs `Running upgrade 038 ->
  039` (`alembic/versions/039_site_detectors.py`: `revision = "039"`,
  `down_revision = "038"`); if production was below 038, the `037 -> 038` step
  comes first (`alembic/versions/038_episode_verdicts.py`). No `Traceback`
  anywhere in the boot log. If a Railway shell on the API is used instead,
  `alembic current` prints `039 (head)`.
- **A failure means:** the schema is not at 039: the site-detector tables are
  missing, and §D will answer 500.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

### S5 — Worker start lines
- **Who:** operator
- **Where:** Railway → `ai-agronomist-worker` → the deploy logs of the new
  deployment.
- **Input:** none
- **Expected:** `Database schema ready.` (`docker/start-worker.sh:33`) and then
  `Starting queue worker...` (`docker/start-worker.sh:43`); no `Traceback`.
- **A failure means:** the worker cannot reach the database or crashes at
  start. Queued uploads (§E) would never finish.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

---

## C. Old behaviour still works — every check: **stop** on failure

### S6 — Home page
- **Who:** MCP
- **Page:** `https://web-production-cd280.up.railway.app/?gh=<GREENHOUSE_ID>`
  (`web/app/page.tsx` → `HomeView`)
- **Input:** signed in (S3).
- **Expected:** the page renders its content (no error card, no redirect to
  `/login`).
- **A failure means:** the release broke the read path the dashboard uses.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

### S7 — Anomalies page
- **Who:** MCP
- **Page:** `https://web-production-cd280.up.railway.app/anomalies?gh=<GREENHOUSE_ID>`
  (`web/app/anomalies/page.tsx` → `AnomaliesView`)
- **Input:** signed in.
- **Expected:** the page renders; an empty greenhouse shows the "no sensor
  readings in the selected window" message, which is a pass.
- **A failure means:** the anomalies read path is broken.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

### S8 — Anomaly episodes API
- **Who:** MCP
- **Request:**
  `GET /api/bff/anomalies/episodes?tenant_id=<TENANT_ID>&greenhouse_id=<GREENHOUSE_ID>&start=2026-12-14T00:00:00Z&end=2026-12-26T00:00:00Z`
  (`src/api/routes/anomalies.py:120`; `start` and `end` are required, a `Z`
  suffix is accepted: `src/api/query_params.py`). The window is the §E
  fixture's: its rows run from `14.12.2026 00:00` to `26.12.2026 00:00`
  (`tests/fixtures/native_dec_stuck_fault.csv`, first and last row;
  `docs/runbooks/native-dec-fixture-baseline.md:8-9`).
- **Input:** as above.
- **Expected:** HTTP 200, JSON with `episodes` (a list, empty before the
  upload), `episode_count`, `anomaly_count`, `threshold`,
  `score_scale_version` (`src/api/schemas/anomaly_episodes.py`,
  `AnomalyEpisodesResponse`).
- **A failure means:** 500 — the old episode read path is broken by the
  release; 401 — the session is gone (sign in again, re-run).
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

### S9 — Review queue
- **Who:** MCP
- **Request:** `GET /api/bff/feedback/review-queue?tenant_id=<TENANT_ID>&greenhouse_id=<GREENHOUSE_ID>`
  (`src/api/routes/review_queue.py:34`, router prefix in the same file)
- **Input:** as above.
- **Expected:** HTTP 200, JSON with `items` (a list) and `open_count`
  (`src/api/schemas/review_queue.py`, `ReviewQueueResponse`).
- **A failure means:** migration 038 (`alembic/versions/038_episode_verdicts.py`)
  or its route is broken.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

---

## D. New read API on a site with no detector rows yet

All three routes are in `src/api/routes/site_channels.py` (router prefix in
that file). Each docstring says an unknown greenhouse gives an empty list, so
an empty list is a pass here.

### S10 — Site detectors, before the upload
- **Who:** MCP
- **Request:** `GET /api/bff/greenhouses/{greenhouse_id}/detectors?tenant_id=<TENANT_ID>`
- **Input:** `<GREENHOUSE_ID>`.
- **Expected:** HTTP 200, JSON `{"tenant_id": <session tenant>,
  "greenhouse_id": "<GREENHOUSE_ID>", "detectors": [...]}`; `detectors` is
  empty on a greenhouse without detector rows.
- **A failure means:** 500 — the 039 tables are missing (see S4): **stop** → `docs/runbooks/release-detection-v2-deploy-rollback.md`.
  401 — no session (`web/proxy.ts`): sign in, re-run. Not found — the release
  code is not deployed: **stop**.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

### S11 — Site detector episodes, before the upload
- **Who:** MCP
- **Request:** `GET /api/bff/greenhouses/{greenhouse_id}/detectors/episodes?tenant_id=<TENANT_ID>`
  (optional filters: `mode` = `shadow` or `alert`, `detector_id`, `since`,
  `limit`)
- **Input:** `<GREENHOUSE_ID>`.
- **Expected:** HTTP 200, JSON with `tenant_id`, `greenhouse_id` and
  `episodes` (a list; empty before the upload). `mode` accepts only `shadow`
  or `alert` (a validation error otherwise, not a deploy failure).
- **A failure means:** 500 — the 039 tables are missing: **stop** → `docs/runbooks/release-detection-v2-deploy-rollback.md`. Not found —
  the release code is not deployed: **stop**.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

### S12 — Site channels, before the upload
- **Who:** MCP
- **Request:** `GET /api/bff/greenhouses/{greenhouse_id}/channels?tenant_id=<TENANT_ID>`
- **Input:** `<GREENHOUSE_ID>`.
- **Expected:** HTTP 200, JSON with `tenant_id`, `greenhouse_id` and
  `channels` (a list; empty for a greenhouse never uploaded to).
- **A failure means:** 500 — the site inventory tables
  (`alembic/versions/036_site_channels.py`) or the release code are broken:
  **stop**.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

---

## E. One upload — the only writing check (test tenant only)

### S13 — Upload the stuck-fault fixture
- **Who:** MCP (browser tool: it needs a file picker)
- **Page:** `https://web-production-cd280.up.railway.app/operations?gh=<GREENHOUSE_ID>`
  (`web/app/operations/page.tsx` → `UploadPanel`)
- **Input:** the file `tests/fixtures/native_dec_stuck_fault.csv` (committed
  in the repo; the fixture of `docs/runbooks/deploy.md` "Step 2 — Smoke
  test"). Under "After upload" choose **"Ingest data"**
  (`web/features/operations/components/UploadPanel.tsx`, `MODE_LABELS`), then
  confirm. Upload to the **test tenant** only, never a grower's tenant.
- **Why "Ingest data":** it sends `persist_data=true` through
  `/api/bff/inference/upload-async` (`web/features/operations/hooks/useCsvUpload.ts`,
  `web/features/operations/api/operations.ts`). The site inventory and the
  site detectors run on the worker only for a persisted upload
  (`src/workers/upload_consumer.py`, the `if payload.get("persist_data")`
  block that calls `refresh_site_inventory` and then `run_site_detectors`).
  "Find anomalies (no persistence)" runs neither.
- **Expected:** HTTP 202 with `job_id`, `portion_count`, `poll_url`
  (`src/api/routes/inference.py`, `run_inference_from_csv_async`;
  `src/api/schemas/jobs.py`, `UploadJobAcceptedResponse`). Record the
  `job_id`.
- **A failure means:** 403 — the URL scope tenant differs from the session
  tenant (§A; `src/api/auth.py`): fix the URL and upload again, this is not a
  deploy failure. 500 — the API could not store the file or publish to the
  queue (`src/api/routes/inference.py`, `run_inference_from_csv_async`;
  check the API log): **stop**. Site detection is not involved yet; it runs
  later on the worker.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md` (except the 403 case above).

### S14 — Follow the job to its end state
- **Who:** MCP
- **Page:** `https://web-production-cd280.up.railway.app/jobs`
  (`web/app/jobs/page.tsx` → `JobsView`), or
  **Request:** `GET /api/bff/jobs/{job_id}` (`src/api/routes/jobs.py`,
  `get_job_status`); the list is
  `GET /api/bff/jobs?tenant_id=<TENANT_ID>&greenhouse_id=<GREENHOUSE_ID>`.
- **Input:** the `job_id` of S13. Re-read until the status is final.
- **Expected:** `status` reaches `completed`. The final statuses are
  `completed`, `failed`, `partially_failed` (`src/api/routes/jobs.py`,
  `_TERMINAL_STATUSES`). Then compare the old-detector result with
  `docs/runbooks/deploy.md:134-137`, read the way that runbook's Step 2
  describes; those counts **still apply** to this release:
  - 4 urgent humidity stuck-fault alerts, onsets 12-14, 12-15, 12-16, 12-18,
    each `detected_ts` = onset + 6 h (`docs/runbooks/deploy.md:135`)
  - 0 false-positive humidity statistical hits (`docs/runbooks/deploy.md:136`)
  - 102 non-humidity statistical hits (`docs/runbooks/deploy.md:137`)
  The full job result (`result`) is in `GET /api/bff/jobs/{job_id}`; the list
  strips the heavy keys.
- **A failure means:** `failed` or `partially_failed` — read `error` and the
  worker log (a schema-version error is the case of `deploy.md` "Rollback").
  Different old-detector counts — the release changed the old detectors.
  Site detection never fails the job (`run_site_detectors` is wrapped, see
  the same block of `src/workers/upload_consumer.py`).
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md`.

**Do not expect a count for the site detectors.** None is measured on
production. Record what §F shows instead.

**Cleanup (optional, test tenant only).** `DELETE /api/bff/upload/data?tenant_id=<TENANT_ID>&greenhouse_id=<GREENHOUSE_ID>`
(`src/api/routes/upload.py`, `clear_tenant_data`) deletes **all** data of that
greenhouse, site-detector rows included (`src/api/services/tenant_data_wipe.py`,
`wipe_tenant_data`). It is not part of this smoke test; run it only on the test
tenant, only after §I is filled in, and never on a grower's greenhouse.

---

## F. After the upload

### S15 — Channels after the upload
- **Who:** MCP
- **Request:** `GET /api/bff/greenhouses/{greenhouse_id}/channels?tenant_id=<TENANT_ID>`
- **Input:** `<GREENHOUSE_ID>`.
- **Expected:** HTTP 200; `channels` now lists the fixture's channels, each
  with `channel_key`, `role` and a `status` among the literals of
  `ck_site_channels_status` (`alembic/versions/036_site_channels.py`):
  `measured`, `placeholder`, `flatlined`, `sparse`, `duplicate`, `derived`,
  `imputed`, `unclassified`, `absent`, `calibrating`, `suspect`.
- **A failure means:** an empty list — the worker did not run the inventory
  refresh (job not `completed`, or uploaded without "Ingest data").
- **On failure:** continue (record it).

### S16 — Detectors after the upload
- **Who:** MCP
- **Request:** `GET /api/bff/greenhouses/{greenhouse_id}/detectors?tenant_id=<TENANT_ID>`
- **Input:** `<GREENHOUSE_ID>`.
- **Expected:** HTTP 200; `detectors` lists one row per detector kind and
  binding (kinds: `stuck_tolerant`, `pair_psychrometric`, `pair_air_canopy`,
  `pair_redundant` — `src/models/site_detection/stuck_tolerant.py`,
  `src/models/site_detection/pair_checks.py`). Each row has `detector_id`,
  `binding_key`, `channels`, `state`, `state_reason`, `clean_weeks_used`,
  `budget`, `evaluated_to`, `alerting_enabled`
  (`src/api/routes/site_channels.py`, `get_site_detectors`). `state` is one
  of `inactive`, `calibrating`, `shadow`, `alerting`, `suspended`
  (`ck_site_detectors_state`, `alembic/versions/039_site_detectors.py`).
- **What each state means after a first upload**
  (`src/api/services/site_detection_runner.py`):
  - `inactive` — the site lacks a channel the kind needs; nothing to score.
  - `calibrating` — **expected for this fixture, not a failure.** It holds
    fewer than `SITE_DETECTOR_MIN_CLEAN_WEEKS` = 4 clean weeks
    (`src/config.py`); the fixture spans 14.12.2026 to 26.12.2026
    (`tests/fixtures/native_dec_stuck_fault.csv`). `state_reason` reads
    `calibrating: <n> of 4 clean weeks` (`src/api/services/site_detection_runner.py`,
    `_calibrating_reason`; the 4 is from `src/config.py`).
  - `shadow` — calibrated, episodes stored with `mode` shadow, no alert;
    `state_reason` says why (`shadow: alerting not enabled`, `shadow: budget
    not yet met`, `shadow: over budget`).
  - `alerting` — calibrated, switched on and within its budget; episodes get
    `mode` alert.
  - `suspended` — a bound channel is `suspect`; `state_reason` names it.
- **A failure means:** an empty list after a `completed` "Ingest data" job —
  the site detectors did not run: check the worker log for `Site detectors
  failed after upload` (`src/workers/upload_consumer.py`) and `site detectors
  failed` (`src/api/services/site_detection_runner.py:751-757`). A `state`
  outside the five — impossible by the check constraint; report it.
- **Record:** each row's `detector_id`, `binding_key`, `state`,
  `state_reason`.
- **On failure:** continue (record it).

### S17 — Site detector episodes after the upload
- **Who:** MCP
- **Request:** `GET /api/bff/greenhouses/{greenhouse_id}/detectors/episodes?tenant_id=<TENANT_ID>`,
  then the same with `&mode=alert`
- **Input:** `<GREENHOUSE_ID>`.
- **Expected:** HTTP 200 both times; `episodes` is a list (it may be empty:
  `calibrating` detectors write no episodes).
- **A failure means:** 500 — the episode read path is broken: continue,
  report it.
- **Record:** the number of rows with `mode` alert (the second request) and
  the total number of rows. Do not judge them against any expected count.
- **On failure:** continue (record it).

### S18 — Anomalies page after the upload
- **Who:** MCP
- **Page:** `https://web-production-cd280.up.railway.app/anomalies?gh=<GREENHOUSE_ID>&from=2026-12-14T00:00:00Z&to=2026-12-26T00:00:00Z`
  (`web/lib/useDateRange.ts`: `from`, `to`; the window is the fixture's,
  `tests/fixtures/native_dec_stuck_fault.csv`)
- **Input:** signed in.
- **Expected:** the page renders and shows the upload's readings and
  episodes, among them the humidity stuck-fault episodes of S14.
- **Note:** `/api/anomalies/episodes` is cached for `REDIS_CACHE_EXPIRE_SECONDS`
  (default 300 s in `src/config.py`; production may set its own value, see
  `.railway/railway.ts`). If S8 asked for the same window less than that ago,
  an empty answer can be the cached one: wait it out and reload.
- **A failure means:** the page breaks on data that holds site-detector rows.
- **On failure:** continue (record it).

---

## G. Kill-switch read-back

### S19 — `alerting_enabled` matches `SITE_DETECTOR_ALERTING_FORCE_OFF`
- **Who:** MCP
- **Request:** the S16 response (`GET /api/bff/greenhouses/{greenhouse_id}/detectors?tenant_id=<TENANT_ID>`);
  the route reads `config.SITE_DETECTOR_ALERTING_ENABLED` at request time
  (`src/api/routes/site_channels.py`, `get_site_detectors`).
- **Input:** the kill-switch start value of §A.
- **Expected:**
  - Variable **unset**: `alerting_enabled` is `true` for `stuck_tolerant` and
    `pair_air_canopy`, `false` for `pair_psychrometric` and `pair_redundant`
    (the PR-G3 gate record in `src/config.py`, `SITE_DETECTOR_ALERTING_ENABLED`).
  - Variable **set**: every id it names shows `false`; `all`, or any unknown
    id in the list, makes every id `false` (ADR-045 §5). The variable can
    never turn an id on.
- **A failure means:** the variable is not set on `ai-agronomist-api`, or the
  API did not restart after it was set. The worker must carry the same value
  (ADR-045 §5): check its variables in the dashboard too.
- **On failure:** continue — **not a stop**, but report it before any tag is
  asked for.

---

## H. Watch

### S20 — API health after the first site-detection timer period
- **Who:** operator
- **Where:** as S1, plus Railway → `ai-agronomist-api` → logs.
- **When:** the timer sleeps `SITE_DETECTOR_TIMER_FIRST_DELAY_SECONDS`
  (default 300 s) after boot, then runs a tick every
  `SITE_DETECTOR_TIMER_SECONDS` (default 900 s)
  (`src/api/services/site_detection_settings.py`, `DEFAULT_TIMER_FIRST_DELAY_SECONDS`,
  `DEFAULT_TIMER_SECONDS`; loop in `src/api/services/site_detection_timer.py`,
  `site_detection_timer_loop`). Check at least 300 s + 900 s = 1200 s after the
  API boot (defaults of `src/api/services/site_detection_settings.py`), unless
  the service sets other values for these variables.
- **Expected:**
  - the API is still healthy (as S1) and did not restart;
  - one line per tick `Site detector timer: <n> scope(s) due, <n> ok, <n>
    failed, <n> episode(s) written` at INFO
    (`src/api/services/site_detection_timer.py`, `run_timer_once`);
  - no WARNING `site detectors failed for tenant=…`
    (`src/api/services/site_detection_runner.py:751-757`) and no WARNING
    `site detector <id> detection failed for tenant=…`
    (`src/api/services/site_detection_runner.py:686-693`).
- **A failure means:** an unhealthy or restarting API — the first tick
  calibrates every live site at once on the single replica (ADR-045 §8, risk
  7): **stop**. The WARNINGs alone — one site or one detector fails while the
  rest goes on: continue, record the tenant/greenhouse and detector named.
- **On failure:** stop → `docs/runbooks/release-detection-v2-deploy-rollback.md` if the API is unhealthy; otherwise continue.

---

## I. Result

Copy, fill in, and report:

```
Smoke test — release/detection-v2
Commit deployed:            <sha>
Time (UTC):                 <start> – <end>
Test tenant / greenhouse:   <TENANT_ID> / <GREENHOUSE_ID>
Kill switch (FORCE_OFF):    unset | all | <ids>   (api: …, worker: …)

S1  API health              pass | fail
S2  web /api/health         pass | fail
S3  sign-in page            pass | fail
S4  migration to 039        pass | fail
S5  worker start lines      pass | fail
S6  home page               pass | fail
S7  anomalies page          pass | fail
S8  anomaly episodes API    pass | fail
S9  review queue            pass | fail
S10 detectors (before)      pass | fail
S11 detector episodes (b.)  pass | fail
S12 channels (before)       pass | fail
S13 upload (job_id: …)      pass | fail
S14 job end state: …        pass | fail   old-detector counts as deploy.md: yes | no
S15 channels (after)        pass | fail
S16 detectors (after)       pass | fail
S17 detector episodes (a.)  pass | fail
S18 anomalies page (after)  pass | fail
S19 kill-switch read-back   pass | fail
S20 watch                   pass | fail

Recorded (F):
  detectors: <detector_id> / <binding_key> / <state> / <state_reason>   (one line each)
  site-detector episodes: total <n>, mode alert <n>

smoke passed: yes/no
```

`smoke passed: yes` needs every **stop** check to pass. A failed **continue**
check is reported with the result, S19 above all.

The tag `v-pilot-2026-12-11` (ADR-045 §7) is created only when Eugene asks for
it, and he asks only after `smoke passed: yes`. If the smoke test fails and the
rollback is used, there is no tag.
