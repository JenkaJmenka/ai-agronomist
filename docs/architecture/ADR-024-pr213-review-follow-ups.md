# ADR-024: Follow-ups from the PR #213 code review (record join, writer ownership, live episode span)

- Status: Accepted (2026-12-08, Eugene). §8 (review pass 2 of PR #214) was added on the same day, on Eugene's
  instruction.
- Date: 2026-12-08
- Deciders: architect (for Eugene)
- Source: `docs/review/claude-project-thread-x2tyku.md` (code-reviewer, PR #213 = T3+T4+T5+T13+F1-a, merged
  into `main` as `f110d5d`). Its blocking note B1 was closed by T5 before the merge. This ADR decides the
  non-blocking notes N1–N5, the open notes of its Security, Performance, Type hints, Dead code, Test quality and
  Docs sections, and the WARN items of its guardrail table.
- Related: ADR-018 §6, §7.2, §7.3 and §11 (amended in place, with pointers to this ADR); ADR-021 (episode list
  query budget); ADR-022 §4 (production default sink); ADR-010 (synthetic `source` marker).
- Tasks: T14–T20 in `.agents/tasks.json`. Dependency changes on T8, F1-b and F1-c (§6). T20 and the T19
  additions come from §8.

Line references were read on the working tree at `f110d5d`.

## 1. N1: which persisted row a reading episode links to (task T14)

**Problem.** `_attach_record_and_explanation` (`src/api/services/anomaly_episode_service.py:173-255`) links a
query-time reading episode to the persisted row with the same channel, an overlapping span and the earliest
`onset_ts`. The record query (`:203-222`) and the match loop (`:238-246`) ignore `path`, `source` and
`detector`. So:

- a drift-watch row (`path='drift_watch'`) that started earlier on the same channel wins, and the reading
  episode shows the drift explanation;
- a synthetic row (`source` `synthetic:*`, ADR-010) can win, though the drift feed already hides such rows
  (`:497-500`);
- a row of another detector on the same channel with an earlier onset wins over the row of the episode's own
  detector.

T8 will show `likely_cause_label` from this link on every row, so a wrong link would show a wrong cause.

**Decision.**

1. For a reading episode, a record is eligible only if `path != 'drift_watch'` and `source` is NULL or does not
   start with `SYNTHETIC_SOURCE_PREFIX`.
2. Among eligible records with the same channel and an overlapping span (rule unchanged), a record whose
   detector matches the episode is preferred. A record matches when `record.detector == d` or `d` is in
   `record.detectors`. Here `d` is the episode detector mapped by `_PERSISTED_DETECTOR`
   (`src/api/services/anomaly_episode_writer.py:276`), so `lstm+statistical` matches a `statistical` row (T13).
3. Within the preferred group, the earliest `onset_ts` wins, then the lowest id. If no record matches the
   detector, the same rule picks from the other eligible records.
4. Drift episodes keep matching their own row by id (`:165-166`, `:236-237`).
5. The filters run in Python on the one existing statement. They do not go into SQL, because the drift episodes
   need their `drift_watch` rows from the same result. This keeps ADR-021's four statements per page.

**Trade-offs.**

- *Prefer the detector (chosen) or require it.* Live rows store the first rule detector of the open tick
  (`src/live/episode_store.py:81`). That name can differ from the `trigger_detector` on the readings of the same
  excursion. If the detector were required, such live episodes would never link and would never show their
  explanation. The cost of preferring: when no row of the episode's detector exists, the episode can still show
  the explanation of another detector's row on the same channel and time. That row describes the same channel at
  the same time, so this is accepted.
- *Exclude synthetic rows (chosen).* An episode built only from injected test readings then shows no
  explanation. Synthetic injection is a test tool, and the drift feed already applies the same rule.
- *Python filter (chosen) or SQL.* With SQL we would need either a second statement (this breaks ADR-021) or an
  `OR id IN (...)` clause for the drift rows. P1 (below) accepts O(episodes × records) at today's volumes.

T14 also adds the missing test for "earliest onset wins" (review Test-quality T1), because it changes that
ordering.

## 2. N2 and N3: a writer updates only rows of its own path (tasks T15, T16)

**Problem.** Every writer upserts on the same key `(tenant_id, greenhouse_id, channel, detector, onset_ts)`.
When two pipelines produce that key, the later writer overwrites the other one's row:

- **N2, live over upload.** The live upsert (`src/live/episode_store.py:216-225`) overwrites `fault_type`,
  `channels`, `detectors`, `end_ts`, `duration_seconds`, `peak_score` and `is_ongoing` of an upload row. That row
  keeps its old `id`, so no row has the live `seq` as its id. F1-c enqueues "for that seq", and the explanation is
  then skipped with no error.
- **N3, upload over live.** After T13 (N6), a re-upload no longer rewrites `fault_type` or `path`. It still
  overwrites `end_ts`, `detected_ts`, `duration_seconds`, `severity`, `peak_score`, `is_ongoing`, `source`,
  `channels` and `detectors` of a live row (`anomaly_episode_writer.py:281-284`, `:372-378`). The stuck-fault
  writer (`_EPISODE_UPDATE_COLS`, `:62-66`) does the same to a live row whose detector is `stuck_fault`. Live
  detector names come from `evaluate_rules`' `detector_scores` keys (`src/live/enrichment.py:154`), so this key
  can occur. ADR-018 §6 says a re-upload "does not relabel" such a row. That is true only for the label.

**Decision.** Each writer updates only rows of its own `path`. When a row with another path holds the conflict
key, that row stays unchanged.

- **Live (T15).** The live upsert gets `ON CONFLICT ... DO UPDATE ... WHERE anomaly_episodes.path = 'live'`.
  `fault_type` leaves its update columns, because it is fixed at open. `_write` returns whether a row was inserted
  or updated (row count 1). When the write of a seq changes no row, the sink logs one INFO line per seq. F1-c uses
  this result: it enqueues a live seq only when the write of its `opened` change returned true (pointer in F1-c).
  The other pipeline's row gets its explanation from its own writer.
- **Upload (T16).** Both upload writers pass their update columns as `case_update_cols` of `bulk_upsert_rows`:
  `CASE WHEN anomaly_episodes.path = 'upload' THEN excluded.col ELSE col END`. This is the same pattern as the
  provenance rule (`src/db/provenance.py:78-82`), so `src/db/upsert.py` does not change. A stuck-fault carry
  across files (`StuckCarry`) still updates its own upload rows.
- **Drift watch.** No change. Its rows have detector `drift_watch`, which the live and upload writers do not
  write. Its update branch selects by that detector (`drift_watch_alerts.py:319-325`).

**Trade-offs.**

- *Own-path rule (chosen) or the reviewer's narrower fixes* (drop `fault_type` from the live update, or skip only
  rows with `path != 'live'`). One rule for all three writers closes N2 and N3 together, and future writers can
  follow it. The cost: when two pipelines see the same excursion with the same onset, only the first writer's row
  exists. The second pipeline's view (for example a longer live `end_ts`) is not stored. The reviewer calls this
  case rare (it needs an identical onset timestamp). One row per key is what the unique constraint already allows.
- *A conflict `WHERE` for live, a CASE for upload.* The live sink needs the row count to know whether its seq
  has a row. A CASE update always reports one updated row, so it cannot give that. `bulk_upsert_rows` has no
  conflict `WHERE`. So the live sink keeps its own statement, and the reviewer's suggestion to reuse
  `bulk_upsert_rows` there (guardrail "code duplication", 2 copies, under the threshold) is declined.
  Upload keeps the shared helper. Both forms run on SQLite (CI) and PostgreSQL (production).
- Rows that were already taken over before this change are left as they are. Nothing reads explanations yet
  (F1-c is not built), so no data migration is needed.

## 3. N4: a live episode's span, peak and channels (task T17)

**Problem.** `LiveEpisodeSink.closed()` moves `end_ts` to the tick that closes the episode
(`episode_store.py:110-111`). That tick comes `RULE_EPISODE_QUIET_TICKS` clean ticks after the last anomalous
tick (`scoring.py:612-617`). `LiveScorer.close()` passes the last window timestamp or the wall clock
(`scoring.py:355-357`). So `end_ts` and `duration_seconds` include a quiet tail. Also, `extended()` runs only on
the debounced re-emit (`scoring.py:606-609`). `peak_score`, `channels` and `detectors` of the anomalous ticks
between re-emits are lost. F1 sends duration and peak to the model as evidence (ADR-018 §4.1), so both must be
right before F1-b.

**Decision.**

- `closed()` keeps `end_ts` at the last absorbed tick, which is an anomalous one. Its `timestamp` parameter
  stays in the signature and no longer moves `end_ts`.
- A new sink method `observed(seq, timestamp, decision, lstm_score)` absorbs a tick the way `extended()` does,
  but enqueues no write. `_handle_rule_episode` calls it on every anomalous tick inside an episode that is not a
  re-emit. This is one `else` branch in `scoring.py`, and nothing else changes there (ADR-018 §6: keep the diff
  small for ADR-016 P2b). The next re-emit or close write carries the absorbed state.

**Trade-offs.**

- *Absorb in memory, write at the existing points (chosen)* or write on every anomalous tick. Writing on every
  tick would make the DB write rate equal to the tick rate. On SQLite, every write takes the scope lock
  (ADR-022). With the chosen design the write rate stays at open, re-emit and close.
- Cost: between re-emits, the stored row lags the in-memory state by up to `LIVE_ANOMALY_REEMIT_SECONDS`. If the
  process dies, the absorbed ticks since the last write are lost. This case already leaves `is_ongoing=True`
  (ADR-018 §6 known gaps, BACKLOG-7).
- An episode with one anomalous tick gets `duration_seconds = 0`. This matches the upload grouper, where
  `end_ts - start_ts` spans only the flagged rows.

## 4. N5: `LiveScorer` persists by default (accepted, no task)

ADR-022 §4 requires that the production caller (`src/live/runtime_builder.py:159`) gets a working sink without
passing one. Tests that build a `LiveScorer` with no database start writer tasks. Those tasks fail and log
warnings. The warnings are noise only: no assertion depends on them, and scoring is isolated from the failure
(`test_db_failure_does_not_break_scoring`). Changing the default would undo ADR-022 §4. Adding a no-op sink
fixture to many test modules is churn with no defect behind it. **Accepted.**

## 5. Triage of the other notes

| Note | Decision |
|---|---|
| Security: no cross-tenant / cross-greenhouse test for the list join | **T19** (qa-engineer), with Test-quality T2 and T3 |
| Performance P1: O(episodes × records), no row limit on the record query | **Accepted** at today's volumes. The episode count is capped by `episode_max`. Revisit with a measured list latency (tech-lead). T14 adds no statement |
| Performance P2: one synthetic-source query per merged row | **Accepted** (already dropped as N7 in ADR-018 §14) |
| Performance P3, P4 | No action. P3 confirms ADR-021. P4 is documented in the schema and the detail route is uncached |
| Type hints: `src/db/models.py:936`, `:940` bare `dict` | **T18** (`dict[str, Any]`) |
| Type hints: `src/live/episode_store.py:43` `_merge(items: Any)` | **T15** (`Iterable[str]`), because T15 edits that file |
| Type hints: `tests/live/test_live_episode_store.py:25`, `:65`, `:80` | **T15**, because it edits that test file |
| Type hints: `tests/api/test_episode_explanations_api.py`, `tests/db/test_episode_explanations_migration.py`, `tests/mq/test_llm_explain_mq.py` helpers | **Dropped.** Test-only annotations in files no open task touches. Same rule as ADR-018 §14 (`_seed_at_033`). Do them when a task next edits these files |
| Dead code: `get_explanation_summaries` (`episode_explanation_service.py:25-49`), no caller, no test | **T18: delete it.** The list must use the inline join for ADR-021's budget. F1-c reads rows by id. Untested code drifts |
| Test quality T1: "earliest onset wins" untested | **T14**, because T14 changes the ordering |
| Test quality T2: no `record_id` / `explanation_status` assertion on a drift episode | **T19** |
| Test quality T3: no cross-tenant / cross-greenhouse test | **T19** |
| Test quality T4 | No action (the reviewer accepts it) |
| Docs: ADR-018:242 escape lost | **Fixed in ADR-018 §4.3** (amendment 2, R6). The first edit only joined the broken line; review pass 2 (R2-D4) found the escaped form still missing. Line 243 now reads ``a@bü.example`` is ``a@b\u00fc.example`` (§8.2) |
| WARN hard-coded thresholds: `episode_store.py:24-25` `_QUEUE_MAX`, `_DRAIN_TIMEOUT_SECONDS` | **Accepted.** These are internals of the sink's queue and shutdown. They are not detector or live-scoring thresholds, so `src/config.py` (ml-engineer) is not their place. Moving them needs a second owner for no behaviour change |
| WARN code duplication: live upsert vs `bulk_upsert_rows` | **Declined** (§2 trade-off: the live sink needs a conflict `WHERE` and its row count) |
| WARN silent failure: `episode_store.py:131-134` `except BaseException: pass` swallows a cancellation aimed at the caller of `aclose()` | **T15.** Swallow only the writer task's own result. A cancellation of the caller propagates. The gateway and guard items in the same row are deliberate and logged (no action) |
| Red flag 1: `tasks.json` edits come from `agent-role: architect` commits | No action. CI `check-tasks` enforces this |

## 6. Plan and dependency changes

| Task | Owner | Depends on | What |
|---|---|---|---|
| T14 | backend-engineer | — | N1 record join: skip drift and synthetic rows, prefer the matching detector, test "earliest onset wins" (§1) |
| T15 | backend-engineer | — | Live sink: own-path upsert with the result returned and logged, `aclose()` cancellation, type hints (§2) |
| T16 | backend-engineer | — | Both upload writers: own-path CASE update (§2) |
| T17 | backend-engineer | T15 | Live span: `end_ts` = last anomalous tick, `observed()` on every anomalous tick (§3) |
| T18 | backend-engineer | — | Delete `get_explanation_summaries`, `dict[str, Any]` on `EpisodeExplanation` |
| T19 | qa-engineer | T14, T15, T16 | List-join tests: drift `record_id`/status, cross-tenant, cross-greenhouse, foreign explanation; plus the pass-2 test fixes R2-T1–R2-T3 and test type hints (§8.3) |
| T20 | devops-lead | — | Runbook wording R2-D1, R2-D2 in `docs/runbooks/llm-gateway.md` (§8.3) |

- **T8 depends on T14.** The explanation line must not reach the UI before the link is right (N1).
- **F1-b depends on T17.** The evidence pack reads a live row's duration, peak, channels and detectors. One-line
  pointer added to its spec. T15 is reached through T17.
- **F1-c depends on T15, T16 and T17.** It edits `episode_store.py` and `anomaly_episode_writer.py` after them,
  and its live enqueue uses T15's write result. One-line pointer added to its spec.
- T9 and F1-d are unchanged. F1-d depends on F1-c.
- T15 and T17 edit the same files, so T17 runs after T15. T14, T15, T16 and T18 touch different files and can
  run in parallel. T19 edits the test file that T14 creates.

## 7. Consequences

- A reading episode links only to an upload or live row of real data, preferably from its own detector. The cause
  T8 shows belongs to the episode on screen.
- One persisted row per conflict key keeps the values of the writer that created it. No pipeline relabels or
  re-spans another pipeline's row. Every live seq either has its own row or has a logged reason why it does not.
- Live rows describe the anomalous span and its true peak. F1 evidence and the list show the same duration.
- ADR-018 §6 and §7.2 carry amendment paragraphs that point here. Its §11 table lists T14–T19.

## 8. Amendment 2026-12-08: review pass 2 of PR #214

Source: the top section of `docs/review/claude-project-thread-x2tyku.md` (code-reviewer, PASS WITH NOTES, notes
`R2-*`). It reviewed T14, T15, T16, T18, T9 and this ADR on `claude/project-thread-x2tyku`. Line references in
this section were read on that branch's working tree.

### 8.1 R2-C3: which writer enqueues an explanation when an upload hits a live row's key

**Problem.** F1-c (2) makes `persist_upload_episodes` (`src/api/services/anomaly_episode_writer.py:301`) return
the persisted row ids, "on conflict, the existing row's id", and the upload call sites enqueue them. Since T16 an
upload that hits the key of a `path='live'` row leaves that row unchanged (`_own_path_updates`, `:74-82`). Its
id would still come back, and the upload would enqueue an explanation for a row the live sink owns. The live sink
enqueued that seq already when its own `opened` write inserted the row (§2, F1-c (3)). §2 avoids a double
enqueue only on the live side (T15's `False` result when an upload row holds the key).

**Decision.** The explanation is enqueued by the writer whose `path` the row has: the writer that created it.

- **Upload.** `persist_upload_episodes` returns only the ids of rows whose `path` is `'upload'` after its write.
  An episode whose key is held by a row of another path contributes no id, so the upload enqueues nothing for
  it.
- **Live.** Unchanged from §2: the sink enqueues a seq only when the write of its `opened` change returned
  `True`.
- **Result.** For each conflict key, exactly one pipeline enqueues, whichever wrote first. The other pipeline
  neither enqueues nor changes the row.

**Trade-offs.**

- *Skip non-upload ids (chosen; the reviewer's recommendation)* or let the upload enqueue every id and rely on
  `ON CONFLICT (episode_id) DO NOTHING` in `enqueue_explanations`. The duplicate insert would be harmless when
  the live row's pending row already exists. But the live enqueue can still be waiting (the sink's queue, then
  `LLM_LIVE_SETTLE_SECONDS` in the consumer). An upload that enqueues first would then insert the pending row with
  reason `'upload'`, so the live settle time would be skipped. It would also spend the upload's
  `LLM_EXPLAIN_MAX_PER_UPLOAD` cap on a row the upload did not write.
- *Filter in the writer (chosen)* or at the call sites. The writer is the only place that knows which rows it
  wrote, and both call sites (`cold_run_upload.py`, `upload_consumer.py`) then stay the same.
- Cost: the writer needs the `path` of the rows at its keys after the upsert. `bulk_upsert_rows` returns a
  count, so this is one extra `SELECT` per call (not per row). It runs only on the persist path.

### 8.2 R2-D4: ADR-018 escape

ADR-018 §4.3 amendment 2 (R6) now shows the escaped form: ``a@bü.example`` is ``a@b\u00fc.example`` in the
serialised text. The §5 row says what was wrong.

### 8.3 Triage of the other pass-2 notes

| Note | Decision |
|---|---|
| R2-D3: this ADR still `Proposed` | **Done**: Eugene accepted it on 2026-12-08 (status line) |
| R2-T1: `test_earliest_onset_wins_among_matching_detector` ids sort like the onsets | **T19**: ids against the onset order |
| R2-T2: `test_reupload_does_not_touch_live_row` relies on garbage collection | **T19**: `db.expire_all()` before the read-back, and a strong reference to the seeded object so the test proves it |
| R2-T3: `test_live_upsert_does_not_take_over_upload_row` asserts only some columns | **T19**: compare the full column dict before and after; move its `logging` import to module level (review nit) |
| Type hints in `tests/api/test_episode_record_join.py` (`:44`, `:59`, `:70`, `:85`), `tests/api/test_upload_episode_persistence.py:223`, `tests/live/test_live_episode_store.py:345` | **T19**, because it edits these three files |
| Type hint `anomaly_episode_writer.py:79` `_builder` (`Any`) | **Dropped** (the reviewer calls it cosmetic; the dict's value type already says it). Do it when a task next edits that function |
| R2-C1: `_PERSISTED_DETECTOR` imported as a private name | **No action** now. A public alias when that module is next touched |
| R2-C2 minor: `_unpersisted` keeps a seq after a failed or dropped closing write | **Accepted.** It leaks one string per such seq, only on a conflict followed by a DB error or a full queue. A `finally` around the discard closes it when a task next edits `_drain` |
| R2-D1: runbook misses `outcome=LlmSchemaError` | **T20** (devops-lead) |
| R2-D2: runbook says bad values "raise at start-up" | **T20** (devops-lead) |
| ADR-018 §7.2 amendment line break | **No action**. It renders correctly |

**T19 now depends on T14, T15 and T16.** The tests it fixes were added by T15 (`test_live_upsert_does_not_take_over_upload_row`)
and T16 (`test_reupload_does_not_touch_live_row`). All three are `done` and ship in PR #214 with T14, so this
adds no wait.

**T19 and T17 share `tests/live/test_live_episode_store.py`.** T19 changes only
`test_live_upsert_does_not_take_over_upload_row`, the `stubborn` annotation and the module imports. T17 only adds
new tests. The edits do not overlap, so neither task waits for the other. Whichever merges second rebases.

**T20 base.** The runbook is not on `origin/main` yet: it is on `claude/project-thread-x2tyku` (PR #214). T20
has no dependency and runs from that branch (`base_ref`).
