# Compute capacity — current state and extension options

**Last updated:** 2026-11-29 (devops-lead, branch docs/infra-cpu-extension)

---

## 1. Current state

### Services on Railway

All app services build from the `JenkaJmenka/ai-agronomist` repo. API and Worker
share one Dockerfile; `web` builds with Railpack/Node 20.

| Service | Region | Replicas | Start command | Health endpoint |
|---------|--------|----------|---------------|-----------------|
| ai-agronomist-api | europe-west4 | 1 (fixed — see constraint below) | `docker/start-api.sh` | `GET /health` |
| ai-agronomist-worker | europe-west4 | 1 (variable) | `docker/start-worker.sh` | none |
| web | europe-west4 | 1 | `pnpm start` | `GET /api/health` |
| PostgreSQL | europe-west4 | 1 | managed plugin | — |
| Redis | europe-west4 | 1 | managed plugin | — |
| RabbitMQ | sfo | 1 | managed plugin | — |

Volumes: `redis-volume` 5 GB, `postgres-volume` 5 GB, `rabbitmq-volume` 500 MB.
RabbitMQ runs in `sfo`; all app services and the databases run in `europe-west4`.
Cross-region latency for the broker is a known configuration fact, not a bug.

### vCPU and RAM limits

Limits are set in Railway Settings → Resources per service and are not encoded in
`.railway/railway.ts`. The figures below come from `docs/deployment/railway.md`:

| Service | vCPU limit | RAM limit | Notes |
|---------|------------|-----------|-------|
| Worker | 8 vCPU | 8 GB | LSTM training; portion scoring |
| API | 2–4 vCPU | 4 GB | I/O-bound; small synchronous-upload path only |
| PostgreSQL | 4–8 vCPU | 8 GB | Readings + portion upserts |
| Redis | 1 vCPU | 1 GB | Cache |
| RabbitMQ | 1–2 vCPU | 2 GB | Broker |
| web | unknown | unknown | Node/Next.js; not on the PyTorch path |

**These are maximums, not allocations.** Railway's cgroup CPU quota reflects what
was actually set via the UI for each deployment. That distinction is what caused
the thread-oversubscription finding below.

### Single-replica constraint on the API (ADR-009 §0.3, BACKLOG-7)

The `ai-agronomist-api` service is permanently fixed at 1 replica. The live-feed
deduplication relies on `ON CONFLICT (tenant_id, greenhouse_id, timestamp) DO
NOTHING` in `src/live/persistence.py`. That guard does not work across replicas:
`ChannelMerger._emit_bucket` timestamps each bucket from the first raw reading's
`datetime.now(timezone.utc)`, which is microsecond-precise and non-deterministic.
Two replicas therefore produce different timestamps for the same logical bucket and
both rows insert, silently, at N× the row rate with no error.

Scaling the API beyond 1 replica is blocked until one of the following is resolved
(BACKLOG-7): floor the bucket timestamp in `_emit_bucket` (changes persisted
timestamps — deliberately not done), add a Redis leader lock around boot resume, or
move the live connectors into `src/workers/` with a single instance.

Do not propose replica scale-out as a performance fix for the API until BACKLOG-7
is resolved and the deduplication invariant is re-verified.

---

## 2. The thread-oversubscription finding and the code fix

### What happened

On 2026-11-29 the `ai-agronomist-api` container reported `nproc` = 48 and
`os.cpu_count()` = 48, while its cgroup CPU quota was 8 vCPU
(`/sys/fs/cgroup/cpu.max` = `800000 100000`). This is a known Linux container
behaviour: `os.cpu_count()` reads from `/proc/cpuinfo`, which reflects the host
machine's physical core count, not the cgroup quota.

`src/config.py` line 45 sets:

```python
TORCH_NUM_THREADS: int = int(os.environ.get("TORCH_NUM_THREADS", str(os.cpu_count() or 4)))
```

When `TORCH_NUM_THREADS` is not set in the Railway environment for the API service,
this defaults to 48. PyTorch launched 48 intra-op threads against an 8 vCPU quota.
The result: a cold-start training run on the API did not complete in 12+ minutes
at 48 threads; the same run took 53 seconds at `TORCH_NUM_THREADS=2`.

The Worker service was not affected because `docker/thread-env.sh` defaults
`TORCH_NUM_THREADS=8` using shell `:=` assignment before Python starts, and that
env var was set in Railway for the Worker.

### Code fix (ml-engineer, separate PR)

ml-engineer is changing `src/config.py` to default `TORCH_NUM_THREADS` to the
cgroup quota when available, capped to a sane ceiling, rather than to
`os.cpu_count()`. The fix reads `/sys/fs/cgroup/cpu.max` and derives the vCPU
allocation from the quota / period ratio.

### What to verify after the fix is deployed

1. **Startup log line.** Both API and Worker emit this line from `thread-env.sh`:
   ```
   Thread env: TORCH_NUM_THREADS=<N> OMP_NUM_THREADS=<N>
   ```
   For the API, `<N>` must match the vCPU limit set in Settings → Resources (not 48).
   For the Worker, `<N>` must be 8 (or whatever the Worker's vCPU limit is).

2. **PyTorch confirmation.** The startup code in the Worker also logs:
   ```
   PyTorch CPU threads configured: intra_op=<N> ...
   ```
   Both log lines must agree.

3. **Timing check.** Run a cold-start training upload on the API
   (or trigger a retrain via the Worker) and grep Railway logs for:
   ```
   PROFILE phase=bootstrap.pass2.train ok=1 elapsed_ms=...
   ```
   A cold-start train that previously timed out at 12+ minutes should now complete
   well under 2 minutes at the correct thread count. The 53 s figure at
   `TORCH_NUM_THREADS=2` is a lower bound; with 8 threads correctly set the time
   may be similar (LSTM-VAE is small and additional threads may not help much, but
   they also should not block).

4. **No regression on the Worker.** Worker behaviour was already correct. Confirm
   the PROFILE train phase timing for a standard retrain job is unchanged.

### Immediate mitigation (available now, before the code fix lands)

Set `TORCH_NUM_THREADS=<vCPU limit>` explicitly in Railway Settings → Variables
for the API service. This overrides the `os.cpu_count()` default without any code
change and takes effect on the next restart.

---

## 3. Infrastructure extension options

### Option A — Dedicated training/batch worker service on Railway

**What it is:** A new Railway service using the same Dockerfile and
`docker/start-worker.sh`, but sized for CPU-intensive training work (8 vCPU /
8 GB) and consuming only training-related queues (`upload.prepare`, the retrain
queue). The existing Worker keeps the portions scoring queue
(`upload.portions`) and can be sized down.

**What it unblocks:** Cold-start training and retrain jobs leave the API entirely.
The API's vCPU allocation can be reduced to 1–2 vCPU (I/O bound). The API can then
serve live scoring and HTTP requests without competing for CPU with training.

**Cost:** One additional Railway service. At current Railway pricing, an 8 vCPU /
8 GB service runs continuously — cost depends on plan tier and usage credits.
*Needs cost approval.*

**Complexity:** Low. The Dockerfile and start script already work. The queue routing
(`RABBITMQ_URL`, queue names) must be coordinated so the new worker only consumes
training queues. Requires a brief change to the consumer entrypoint or separate
queue binding.

**Risk:** Low. The Worker pattern is already proven. Queue routing is explicit.

### Option B — Raise vCPU/RAM limits on existing services

**What it is:** In Railway Settings → Resources, increase the API vCPU limit from
2–4 to 8, and/or increase Worker RAM above 8 GB to allow larger training batches.

**What it unblocks:** Provides headroom for concurrent upload jobs without
restructuring the service topology.

**Cost:** Directly increases Railway usage charges. Railway's Hobby plan caps
services; the Pro plan has higher limits. *Current plan limits: unknown — needs
verification in the Railway dashboard.*

**Complexity:** Minimal. No code change. Effective after a service restart.

**Risk:** Low for the Worker. The API has the single-replica constraint (§1), so
raising its vCPU does not help scalability; it only helps if training is kept on
the API path (not recommended — see Option A).

**Recommendation:** Use Option B as a quick relief for the Worker if training jobs
are queueing. It does not solve the architectural problem of training running in the
API.

### Option C — GPU or external training job

**What it is:** Run model training on a GPU instance (Railway GPU service, a
scheduled Cloud Run job, or a managed ML platform) triggered by the existing
RabbitMQ retrain queue or a cron schedule.

**What it unblocks:** Meaningful only if model size or training time grows beyond
what a single CPU Worker can handle in an acceptable window. The current LSTM-VAE
(`input_dim=4, hidden_dims=[64,32], latent_dim=8, seq_len=20`) is small. A cold-
start run measured at 53 s with 2 threads does not justify a GPU.

**Cost:** Significantly higher than CPU options. GPU instances on managed platforms
start at an order of magnitude above CPU costs for the same wall-clock time for a
model this size.

**Complexity:** High. Requires model serialization/deserialization across process
boundaries, credential handling for an external service, and monitoring.

**Risk:** Medium. Adds an external dependency to the training path.

**Verdict:** Not justified for the current model. Re-evaluate if per-tenant model
count grows beyond ~50 tenants or if model architecture expands substantially.

### Option D — Multiple API replicas (blocked by BACKLOG-7)

**What it is:** Set `replicas` for `ai-agronomist-api` above 1 in
`.railway/railway.ts`.

**What it unblocks:** Horizontal scale for HTTP request handling and live-feed
scoring under high tenant load.

**Blocked by:** The live deduplication constraint (§1 above, BACKLOG-7). Before
this can be enabled, one of the following must be completed and re-verified:

- Floor the bucket timestamp in `ChannelMerger._emit_bucket` to a stable granularity
  (changes persisted timestamps — deliberate decision to defer).
- Add a Redis leader lock around the boot-resume path so only one replica starts
  streaming per scope.
- Move the live connectors into `src/workers/` with a singleton process.

Do not set replicas > 1 on the API until BACKLOG-7 is closed and the fix has been
acceptance-tested under a multi-replica deploy.

**Cost:** Proportional to replica count. Railway bills per active replica.

**Complexity:** High (BACKLOG-7 is a non-trivial correctness fix). The replica
configuration change itself is a one-line edit in `.railway/railway.ts`.

### Option E — Observability: CPU / memory / latency monitoring

**What it is:** Enable Railway's metrics view for all services, and add structured
log-based alerting on the PROFILE phase lines already emitted by the Worker and API.

**Current state:** Railway metrics did not render on the current plan at the time
of writing. It is not confirmed whether this is a plan-tier restriction or a
dashboard rendering issue. *Needs verification.*

**What it unblocks:** Without metrics, thread-oversubscription went undetected
until a training timeout surfaced it. CPU saturation, memory pressure, and
training-phase regressions need active monitoring, not post-incident discovery.

**Minimum viable monitoring (available now, no plan change):**

1. Use the existing `PROFILE phase=...` log lines in Railway's log search to track
   training duration per job. Set a manual threshold: if `bootstrap.pass2.train`
   exceeds 5 minutes, investigate.

2. Set `PROFILE_LOGGING_ENABLED=true` on both API and Worker (already the default
   in the env block; confirm it is set in Railway Variables).

3. Consider exporting logs to a free-tier log aggregator (Papertrail, Logtail) to
   enable alert rules on the PROFILE lines.

**Full monitoring (needs cost approval):** Upgrade Railway plan to one that renders
the metrics dashboard, or instrument with an external APM (Datadog, Grafana Cloud
free tier) via the existing log stream.

---

## 4. Recommendation and sequence

The sequence below is ordered by impact-to-effort ratio for a pilot client deployment.

**Step 1 — Apply the code fix and set the env var immediately (no cost, no plan change).**
Set `TORCH_NUM_THREADS` explicitly in Railway Variables for the API service to match
its vCPU limit while the ml-engineer PR is in review. After the PR lands, verify the
startup log line shows the correct thread count. This unblocks reliable cold-start
training on the API.

**Step 2 — Move training off the API onto the existing Worker (Option A, low cost).**
Route cold-start and retrain jobs to the Worker by ensuring `TORCH_NUM_THREADS=8` is
set there (already the default) and that the API does not trigger synchronous training
on the HTTP path. If a dedicated training Worker service is needed (separate from the
portions Worker), that is a low-risk addition once queue routing is defined.
*Needs decision: should training always go through the Worker queue, or is synchronous
training on the API acceptable for single-tenant pilot?*

**Step 3 — Enable PROFILE log monitoring (no cost).**
Confirm `PROFILE_LOGGING_ENABLED=true` is set. Use Railway log search to baseline
training phase durations after Step 1. This gives an early warning if training
regresses before the pilot client is live.

**Step 4 — Raise Worker vCPU/RAM if training queues grow (Option B, cost decision).**
If the pilot onboards multiple tenants and Worker training jobs queue, raise the Worker
vCPU limit in Railway Settings. No code change required.
*Needs cost approval before doing this.*

**Step 5 — Resolve BACKLOG-7 before scaling the API (Option D).**
If HTTP load from the pilot client requires more API throughput, unblock
multi-replica by implementing one of the BACKLOG-7 fixes. Do not raise API
replicas before the deduplication invariant is restored.

**Step 6 — Add external monitoring (Option E, cost decision).**
Before the second pilot client onboards, establish metric-based alerting. Railway
plan upgrade or an external log aggregator. *Needs cost approval.*

**GPU (Option C): defer.** Not justified for the current model at current tenant count.

---

**Items that need a user decision before proceeding:**

| Item | Decision needed |
|------|----------------|
| Step 2 | Is synchronous training on the API acceptable for the pilot, or should a dedicated training Worker service be created now? |
| Step 4 | Approve Railway resource limit increase for Worker (cost TBD — check Railway dashboard for plan limits and pricing). |
| Step 5 | Prioritise BACKLOG-7 fix: which of the three candidate approaches (timestamp floor, Redis lock, move connectors)? |
| Step 6 | Approve external monitoring spend or Railway plan upgrade. |
