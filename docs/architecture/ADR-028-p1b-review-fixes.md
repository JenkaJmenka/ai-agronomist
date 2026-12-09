# ADR-028: P1b review fixes (addendum to ADR-026)

- Status: Accepted (2026-12-09, Eugene's goal brief: every note of the P1b review is fixed now, none deferred)
- Date: 2026-12-09
- Deciders: architect (for Eugene)
- Source: `docs/review/review-p1b.md` (PASS WITH NOTES), notes N1 to N8 plus its "Type hints" and "Test quality" remarks.
- Related: ADR-026 §4.4, §5, §5.1, §5.3 (amended here); ADR-027 §2 (wording of the affected-tests criterion).
- Tasks: `P1bR-N1`, `P1bR-N2`, `P1bR-N378`, `P1bR-N5`, `P1bR-N4` (backend-engineer); `P1bR-QA-upload`,
  `P1bR-QA-service`, `P1bR-QA-live`, `P1bR-QA-hygiene`, `P1bR-QA-e2e` (qa-engineer).

N1 and N2 are design gaps in ADR-026, so they are decided here. N3 to N8 are implementation notes; this ADR records
only the choices they needed. All code references were read on the working tree on 2026-12-09.

## 1. N1: the upload trigger uses the span of the upload's own raw rows

**Problem.** Both upload paths pass the LSTM-sequence span to the refresh (`cold_run_upload.py:380-397`,
`upload_consumer.py:612-633`). The first sequence timestamp is row `seq_len - 1`
(`upload_portions.py:181-191`), so the first 19 rows are outside the span. A 24 h file (288 rows at 5 min) gives a
channel span of about 22.4 h, below `SITE_INVENTORY_MIN_DECISION_SPAN_HOURS = 24`. Every channel is stored as
`calibrating`, and the hold rule of ADR-026 §4.4 keeps it there. A site that uploads one-day files never gets a
decided status, including `placeholder`.

**Decision.** For `trigger='upload'`, `span_start` and `span_end` are the first and last timestamp of the raw rows of
this upload, normalised the way persistence stores them (`normalize_persist_timestamp`, `csv_persist.py:47-59`).

- Sync path: `run_cold_run_upload` tracks the minimum and maximum of `raw_df["timestamp"]` over the chunks it reads
  (`cold_run_upload.py:297-298`).
- Async path: each portion result carries two optional keys, `raw_first_ts` and `raw_last_ts` (ISO strings),
  computed from the portion's raw rows; `_finalize` takes the minimum and maximum over the completed portions.
  The keys are optional and `UPLOAD_PORTION_SCHEMA_VERSION` (`src/mq/schemas.py:28`) does not change. A result
  written by an older worker during a rolling deploy has no keys; if no portion has them, `_finalize` falls back to
  the sequence span. This is the rule `mad_hits`, `oob_hits` and `noise_hits` already follow
  (`upload_consumer.py:489-505`).
- The drift-watch call keeps the sequence span. The refresh stays inside the existing `if _dw_ts:` block, so the
  last sentence of ADR-026 §5.1 still holds (a file shorter than one LSTM sequence gets no refresh).

With the raw span, 288 samples at 5 min give a channel span of exactly 24.0 h (ADR-026 §4.1: last − first + median
interval), and rule 5 compares with `<`, so a one-day file is decided.

**Trade-offs.**

| Option | Why not chosen |
|---|---|
| **Raw span of the upload (chosen)** | It is what the file contains. Cost: two optional keys in the portion result payload. |
| Extend the sequence span back by `(seq_len − 1) ×` the sample interval | It guesses the interval and is wrong for files with gaps at the start. |
| Lower `SITE_INVENTORY_MIN_DECISION_SPAN_HOURS` to 22 h | It hides the cause, and it changes an ml-engineer constant that P1c owns. |
| Require files of at least 25.6 h | Nightly exports are 24 h. The site cannot be asked to change them. |
| Let the daily run decide instead | Its window is `[now − 26 h, now]` by wall clock and its run time is boot-relative (ADR-026 §5.3). A nightly export of yesterday lies only partly inside it. The daily trigger is not changed. |

## 2. N2: the daily run touches an absent channel only when it is `measured`, `suspect` or `calibrating`

**Problem.** The daily trigger adds every existing channel to its key set (`site_inventory.py:290-291`). A channel
with no sample in the window is computed as `sparse`. For a stored `imputed` or `placeholder` channel the generic
row of §4.4 then stores `sparse` with an event, and the next upload flips it back with another event. The row's
`metrics` are also overwritten with an empty set for every existing channel that is missing from the window, which
loses the statistics of a `placeholder`, `unclassified` or `derived` channel.

**Decision.** On `trigger='daily'` the key set is: the keys present in the window, plus the existing channels whose
stored status is `measured`, `suspect` or `calibrating`. Every other existing channel that has no key in the window
is not touched at all: no column changes and no event is written, the same as a channel outside an uploaded file
(ADR-026 §5, upload bullet).

Result per stored status, for a channel with no key in the daily window:

| Stored status | Daily result |
|---|---|
| `measured` | `suspect`, reason `check:sparse`, event (unchanged, ADR-026 §5) |
| `suspect` | stays `suspect`, no event (unchanged) |
| `calibrating` | `sparse`, event. A declared channel that never delivers is reported as such. |
| `imputed`, `placeholder`, `sparse`, `unclassified`, `derived`, `absent` | not touched |

A channel whose key is present in the window is classified as before, whatever its stored status. An `imputed`
channel that starts to deliver data becomes `measured` once its span reaches 24 h.

`apply_transition` and the table of ADR-026 §4.4 do not change. The fix is in the choice of channels, not in the
transitions.

**Trade-offs.**

| Option | Why not chosen |
|---|---|
| **Select by stored status (chosen)** | No trigger argument in the pure transition function, and the metrics of untouched channels are kept. |
| Keep `imputed`/`placeholder`/`unclassified` when the daily result is `sparse` | The transition needs to know the trigger, and the row's metrics, `calibrated_from`/`calibrated_to` and `updated_at` are still overwritten every day. |
| Touch only `measured` and `suspect` | A live-declared channel that never delivers a sample would stay `calibrating` forever. |

## 3. N5: the daily run does not count a failed refresh

**Decision.** `refresh_site_inventory` gets a keyword argument `raise_on_error: bool = False`. With `True` it logs
the failure as today and then re-raises, after the SAVEPOINT has rolled back. The daily run passes `True`, so its
existing `except Exception` (`site_inventory_daily.py:68-73`) sees the failure and does not count the scope. The
upload paths keep the default and still never fail an upload.

`run_daily_refresh_once` still returns the number of scopes whose refresh did not fail. A scope that was skipped
because its window had no rows counts as not failed. The run logs one summary line with the scopes listed, the
scopes without error, the scopes that failed and the events written; the level is WARNING when a scope failed. The
loop's own "done" line is removed.

**Trade-offs.** Returning `None` on failure (the reviewer's first option) changes the return type for every caller
and breaks `test_failure_rolls_back_only_inventory`, which asserts `[]`. A second function name would bypass the
`refresh_site_inventory` spies in `tests/api/test_site_inventory_daily.py`. The flag changes nothing for existing
callers and tests.

## 4. N3, N4, N7, N8 and the type hints

- **N3.** All work that grows with rows × keys moves into the `asyncio.to_thread` callable: the key discovery
  (`site_inventory.py:288-289`), the series (`:295-296`) and the metrics. The reviewer named `:295-296`; the key
  loop at `:288-289` has the same cost and moves with it.
- **N4.** `LiveRuntime` keeps its fire-and-forget tasks in a set and discards each in a done-callback. This covers
  the channel declaration (`runtime.py:262`) and the ring seed (`:241`), which has the same defect. `stop()` does
  not cancel them; that would be a behaviour change and is not part of the note.
- **N7.** `imputed_channels` is turned into a tuple once, inside the `try`.
- **N8.** One helper, `non_synthetic_source(column)`, in `src/db/provenance.py`, which already owns the synthetic
  marker for `src/db` (`provenance.py:1-10`). It replaces the four copies the note names: `site_inventory.py:266-269`,
  `site_inventory_daily.py:34-37`, `drift_watch_service.py:219-222` and `:349-352`. It builds the same SQL as today.
  Four more copies exist on other readers (`comprehensive_pipeline.py:473`, `scoring_history.py:132`,
  `ring_seed.py:113`, `gas_anomalies.py:36-38`). The note does not name them, they sit on the scoring and live
  paths, and they are not changed here.
- **Type hints.** `_in_list(column: str, values: tuple[str, ...])` (`src/db/models.py:1268`); the `session` fixtures
  in `tests/api/test_site_channels_api.py:41` and `tests/api/test_episode_explanations_api.py:57` are annotated
  `AsyncIterator[AsyncSession]`; the `_rows` helper in `tests/api/test_site_inventory_service.py:47` gets types.
  The route handlers returning `Any` stay (the review accepts them).
- **Test quality.** N6 is rewritten so the failure happens after rows were added. The seed
  `role="measured"` in `tests/api/test_site_channels_api.py:26` becomes a real role. The review's remark about one
  `AsyncSession` shared with `TestClient` is conditional ("if it turns flaky") and needs no change now.
- **Not a P1b change.** The review's exposure remark (validate `operator_override` on write) belongs to ADR-016 P3,
  which adds the write path.

## 5. Task structure and its limits

- **Owners.** Source changes are backend-engineer tasks with no test files in scope. Every new or changed test is a
  qa-engineer task (Eugene's brief). A backend task is therefore verified by the existing tests, static checks and
  its diff scope; the behaviour is pinned by the qa task stacked on it, with mutation checks.
- **One PR.** Tasks that need another task's change use `base_ref` (the P1b-g/P1b-h pattern), not `depends_on`,
  because `dispatch.sh` accepts a `depends_on` entry only when it is merged into `origin/main`. The orchestrator
  dispatches a stacked task only after its base task has a verifier PASS.
  - `P1bR-N2` → `P1bR-N378` → `P1bR-N5` are stacked because all three edit `site_inventory.py`.
  - `P1bR-N1` and `P1bR-N4` start from `origin/main` and are independent.
  - `P1bR-QA-upload` is based on `P1bR-N1`, `P1bR-QA-service` on `P1bR-N5`, `P1bR-QA-live` on `P1bR-N4`.
    `P1bR-QA-hygiene` starts from `origin/main`.
- **The e2e task waits.** `tests/api/test_site_inventory_e2e.py` (P1b-i) is not on `origin/main` yet, and the new
  e2e cases need both N1 and N2. `P1bR-QA-e2e` therefore has `depends_on: [P1b-i, P1bR-N1, P1bR-N2]` and starts from
  `origin/main` after all three are merged. It is the only task that cannot be built before a merge. So that N1
  and N2 are still pinned inside the first PR, the 288-row case also runs in `P1bR-QA-upload` (both upload paths)
  and the daily rule in `P1bR-QA-service`. If Eugene wants the e2e cases in the same PR as well, the architect can
  replace the three `depends_on` entries with a `base_ref` to a branch that contains P1b-i, `P1bR-N1` and
  `P1bR-N2`; the branch name is needed for that.

## 6. Consequences

- A site that uploads one-day files gets decided statuses from its first upload.
- The daily run writes no event for a channel the site does not send, and keeps the metrics of channels it does not
  touch. P1c and F2 can read `metrics` of a `placeholder` channel after a daily run.
- A stored `sparse` status now always comes from a channel that was declared or had a key in a span and delivered
  no finite sample.
- A daily run in which every scope failed is visible in one WARNING line.
- The portion result payload has two more optional keys. No queue, schema version or migration changes.
