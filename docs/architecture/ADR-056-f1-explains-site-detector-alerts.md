# ADR-056: F1 explains alert-mode site-detector episodes (tasks `SDX-1` to `SDX-3`)

- Status: Proposed (2026-12-11). Goal by Eugene, 2026-12-11 (architect brief)
- Date: 2026-12-11
- Deciders: Eugene (goal: run F1 for `pair_air_canopy` and `stuck_tolerant` alerts, fixed pair text, confidence
  cap, unknown on thin evidence, no equipment claim from a pair check); architect (everything else below)
- Amends: ADR-030 §10 (the template text, the prompt, where the enqueue happens); ADR-018 §5.3 (three validator
  rules for site detectors). Keeps: ADR-018 §4 (pack allowlist, guard), §7.3 (commit before publish), ADR-031 §1
  (enqueue in its own savepoints after the caller's commit), ADR-035..ADR-037 (enqueue filters and summary log).
- Tasks: `SDX-1`, `SDX-2` (backend-engineer), `SDX-3` (qa-engineer). `PR-17` is cancelled (replaced by these);
  `PR-18` now depends on `SDX-1` and `SDX-2` and drops the two tests `SDX-3` writes (§7).
- **Number.** 055 is held for the draft ADR-048 (`ADR-NUMBERING-2026-12-11.md` D4), so this is 056. If `origin/main`
  already holds a 056, the orchestrator renumbers this file before the PR (the architect cannot run git).

## 0. What was read

No shell; nothing was run. Read in the main checkout: `src/api/services/site_detection_runner.py:828-892`,
`site_detection_alerts.py:198-332`, `site_detection_timer.py:102-173`, `site_channel_declaration.py:200-254`,
`cold_run_upload.py:390-456`, `src/workers/upload_consumer.py:663-731`, `src/api/services/llm/explain_enqueue.py`,
`evidence.py`, `f1.py`, `types.py`, `src/workers/llm_explain_consumer.py:115-122,153,183`,
`src/live/episode_store.py:285-304`, `src/models/site_detection/registry.py`, `pair_checks.py:1-25,285-330`,
`stuck_tolerant.py:760-788`, `src/config.py:3003-3059`, the doubles in `tests/api/test_site_detection_triggers.py`,
`test_site_channel_declaration_api.py:493-561`, `tests/research/product/test_site_run_detector.py:55`,
`test_real_data_check.py:453`. Every task starts with a STEP 0 that checks its edit points on `origin/main` by content.

## 1. Problem

`write_alert_rows` already returns the ids of the `anomaly_episodes` rows it inserted
(`site_detection_alerts.py:198-205`, `:315-332`). `run_site_detectors` calls it and drops the list
(`site_detection_runner.py:878-881`); it returns only the count of upserted detector episodes. No caller can pass
the new alert rows to `enqueue_explanations`, so no alert of `stuck_tolerant` or `pair_air_canopy` (both switched
on, `src/config.py:3011-3016`) is ever explained. ADR-030 §10 also planned reasoning strings with numbers and "no
new prompt"; the first conflicts with ADR-018 §4.3 (free text from templates, "never from raw values"), the second
with what a pair check can honestly claim.

## 2. Decisions

**D1. `run_site_detectors` hands the ids out through a keyword-only list; its `int` return stays.**
New parameter `alert_episode_ids: list[str] | None = None`. When given, the ids `write_alert_rows` returned are
appended to it after the run's outer SAVEPOINT closed without error; on any error (swallowed or raised) nothing is
appended. *Why not a result object:* about twelve assertions (`written == N` in `test_site_detection_runner.py`,
`_context.py`, `_agreement.py`), the timer's `int(written or 0)` and six test doubles (`**kw` → `int`) rely on the
int; the research spies forward `**kw` to the real function, so a keyword list passes through every one of them
unchanged and a double simply leaves it empty. *Why not enqueue inside `write_alert_rows`:* it runs inside the run's
SAVEPOINT, before the caller's commit (ADR-018 §7.3, ADR-031 §1 forbid publishing an uncommitted row). *Why not
re-query "alert rows without an explanation row" at the call site:* it would offer rows of other runs on every
upload, and it needs a new query for a gap this run already knows.

**D2. Who enqueues, with which reason and caps.** Unchanged `enqueue_explanations` (`explain_enqueue.py:170`),
so `LLM_ENABLED`, the per-upload cap, the daily cap, re-queue and the summary line behave as today.

| Call site | When | `reason` | Ids |
|---|---|---|---|
| `cold_run_upload.py` (sync upload) | the existing call after `persist_db.commit()` (`:449-456`) | `upload` | one call: `upload_episode_ids`, then the alert ids not already in it |
| `upload_consumer.py` (async finalize) | the existing call after `db.commit()` (`:724-731`) | `upload` | same |
| `site_detection_timer.py` `_run_scope` | after `await db.commit()` (`:128`), only when the list is non-empty | `live` | the alert ids |
| `site_channel_declaration.py` `_rerun_once` | after `await db.commit()` (`:254`), only when non-empty | `live` | the alert ids |

- One upload call, not two: `LLM_EXPLAIN_MAX_PER_UPLOAD` then bounds the upload as a whole ("same caps"). Exact-rule
  episodes come first because the pair check is still noisy (§5); an alert cut by the cap is offered again on a
  re-upload only if it has no row yet, as any other episode.
- `live` has no per-call cap, only the daily cap, exactly like the live sink (`episode_store.py:292-300`); the
  consumer's settle wait for `live` (`llm_explain_consumer.py:117-122`) applies. A new scope's first timer span (up
  to 7 days) can offer several alerts at once; the daily cap and the site's own alert budget bound it.
- The declaration re-run is **not in the goal's list**. It writes alert rows with trigger `timer` (ADR-041 §6); a row
  inserted there is linked at once, so no later run returns its id and it would never be explained. Same cause,
  same owner, four lines: included.
- The timer and the declaration re-run import `enqueue_explanations` inside the function, as the upload sites and the
  live sink do, and log-and-swallow any exception, so an enqueue problem never fails a scope or a re-run.

**D3. Pair-check reasoning is fixed text, no numbers, no extra query.** In `build_f1_evidence` the `RuleHit` of a
pair-check detector id gets, instead of `Detector {d} contributed to this episode` (`evidence.py:213-219`):

- every pair check: `Pair check {d}: two readings differ, the check cannot say which probe is wrong.`
- `pair_air_canopy` adds: ` This check still raises many false episodes at night.`

`{d}` is the registered detector id (an identifier token). No residual, band, share or regime value enters the text
(ADR-018 §4.3). Every other detector id, `stuck_tolerant` included, keeps today's sentence, so every exact-rule pack,
its golden fixture and its evidence hash are unchanged. *Rejected:* joining `site_detector_episodes` by
`anomaly_episode_id` to quote the stored evidence (PR-17's plan) — numbers in free text break §4.3, and the `regime`
word alone does not justify a new query path now; a follow-up may add the regime as a token.

**D4. One place names the site-detector ids.** New `src/api/services/llm/site_detectors.py`:
`SITE_DETECTOR_IDS` = the ids of `registered_detectors()` (`src/models/site_detection/registry.py:24`), read at
import, never copied (the `ALLOWED_CAUSE_CODES` pattern, `f1.py:22-25`); `PAIR_CHECK_IDS` = those starting with
`pair_` (ADR-030 §7 naming); `PAIR_CHECK_REASONING` = the sentence of D3 without the prefix; the night sentence. A
relation detector, once registered, is a site detector automatically and keeps the generic sentence.

**D5. The F1 prompt gets one rule for site detectors.** `F1_SYSTEM_PROMPT` (`f1.py:74-96`) gains rule 8, built from
D4's sets: when `episode.detector_ids` contains a site-detector id, every confidence is "low"; the likely cause
must cite at least one channel window or weather item that has readings in the episode window, otherwise the answer
is "unknown"; these checks only say that readings look wrong. When every detector id is a pair check, two readings
differ and the check cannot say which probe is wrong: the likely cause is `sensor_fault` (without naming one probe),
`external_weather` or `other_unlisted`, never an equipment, actuator or control fault; `pair_air_canopy` often raises
false episodes at night. `PROMPT_VERSION` changes (stored per row, `llm_explain_consumer.py:183`). No new cause code.

**D6. The validator enforces D5; it rejects, it never edits the answer.** After today's checks
(`f1.py:202-226`, unchanged order) and only when `pack.episode.detector_ids` contains a site-detector id:

| Rule (`ungrounded_output:<rule>`) | Fails when |
|---|---|
| `site_confidence_above_low` | any `likely_cause.confidence` or `hypotheses[].confidence` is not `"low"` (any status) |
| `site_thin_evidence` | status `explained` and the union of `supports` of the hypotheses whose `code` equals the likely cause's holds no ref of a `channel_windows` or `weather` item whose `episode` stats have `count > 0` |
| `pair_equipment_claim` | every detector id is a pair check, status `explained`, and the likely cause's code is not one of `sensor_fault`, `external_weather`, `other_unlisted` |

A failure becomes `unknown` with the raw answer kept, as every §5.3 rule. *Why reject, not clamp a "medium" to
"low":* the stored parsed answer would differ from the stored raw text, and a model that ignores rule 8 should not
be trusted on the rest of its answer either. *Why only the likely cause for `pair_equipment_claim`:* hypotheses are
ranked low-confidence alternatives; the grower is told the likely cause as the claim. Exact-rule episodes are
untouched: none of the three rules runs for them.

**D7. Rules that hold.** The LLM never detects: it is offered only rows that `write_alert_rows` wrote for an
`alerting` binding; shadow episodes have no `anomaly_episodes` row and are never offered. Only the typed
`EvidencePack` leaves: no new pack field, no change to `types.py`, `guard.py` or `explain_enqueue.py`, no series,
no tenant or greenhouse id.

## 3. Edit points and owners

| Edit point | Owner (CLAUDE.md) | Task |
|---|---|---|
| `src/api/services/site_detection_runner.py` (`run_site_detectors`, D1) | backend-engineer | SDX-1 |
| `src/api/services/cold_run_upload.py`, `src/workers/upload_consumer.py` (D2) | backend-engineer | SDX-1 |
| `src/api/services/site_detection_timer.py`, `site_channel_declaration.py` (D2) | backend-engineer | SDX-1 |
| `src/api/services/site_detection_alerts.py` | backend-engineer | none: already returns the ids |
| `src/api/services/llm/site_detectors.py` (new), `evidence.py`, `f1.py` (D3-D6) | backend-engineer | SDX-2 |
| `src/models/site_detection/registry.py`, `pair_checks.py`, `src/config.py` | ml-engineer | none: read only |
| `tests/api/test_site_detection_enqueue.py` (new) and listed existing tests | qa-engineer row; written by the backend worker for its own change (CLAUDE.md "a worker may include the tests for its own change") | SDX-1 |
| `tests/api/llm/test_f1_site_detectors.py` (new) | same rule | SDX-2 |
| `tests/api/llm/test_f1_site_detector_alerts_e2e.py` (new) | qa-engineer | SDX-3 |

No edit point is without an owner. `SDX-1` and `SDX-2` share no file and can run in parallel; `SDX-3` needs both
merged. `SDX-1` edits `cold_run_upload.py` and `upload_consumer.py`, like `PR-23` (ADR-031 §11.2): not in parallel
with it.

## 4. Consequences

- Every alert of an `alerting` site binding gets one F1 call, inside the existing caps. With rule 8 and D6 most pair
  answers will be `unknown` or low-confidence `sensor_fault`; that is the honest answer for a pair check.
- `PROMPT_VERSION` changes for every F1 row written after the deploy. Rows already `explained` are not re-run
  (re-queue covers only `failed` and changed `unknown`, ADR-037).
- The pack of a pair-check episode differs from the generic one only in one `RuleHit.reasoning`; no such pack was
  ever built, so no stored hash changes.

## 5. Not solved here

1. `pair_air_canopy` is still noisy (many false night episodes). This ADR only makes F1 say so and stay low; the
   detector and its budget are ml-engineer's (ADR-048). If the noise must not reach growers at all, the kill switch
   `SITE_DETECTOR_ALERTING_FORCE_OFF=pair_air_canopy` (ADR-045 §5) stops its alerts, and with them its F1 calls,
   without a deploy. Eugene decides.
2. A regime token (`day`/`night`) in the pair reasoning (D3 rejected alternative) is a follow-up.
3. `PR-21`'s text says relation alerts get "PR-17's relation template"; after this ADR they get the generic sentence
   (D4) until a relation template is planned.

## 6. Alternatives (summary)

| Option | Why not chosen |
|---|---|
| **Keyword list out of `run_site_detectors`, enqueue at the trigger sites after commit (chosen)** | Keeps the int contract and every double; respects commit-before-publish |
| Result object returned by `run_site_detectors` | ~12 assertions and 6 doubles change for no behaviour gain |
| `write_alert_rows` enqueues itself | Publishes before the caller's commit (ADR-018 §7.3) |
| Numeric reasoning from stored evidence (ADR-030 §10, PR-17) | Numbers in free text break ADR-018 §4.3; needs a join |
| Clamp confidence to "low" in the validator | Stored parsed answer would differ from the raw text |
| A second prompt for site detectors | Two prompts to keep grounded; one conditional rule suffices |

## 7. Task changes

- New: `SDX-1` (D1, D2), `SDX-2` (D3-D6), `SDX-3` (end to end).
- `PR-17`: title marked CANCELLED, `status: failed`, not dispatched (the `F1-UPLOAD-CAP` convention). Other task
  texts that name PR-17 (`PR-16` notes, `PR-21`, `PR-23`, `F1R-B1` notes) now mean `SDX-1`/`SDX-2`.
- `PR-18`: `depends_on` `PR-17` → `SDX-1`, `SDX-2`; its tests `test_pair_alert_reaches_provider_once` and
  `test_shadow_episode_never_reaches_provider` are dropped (written by `SDX-3`); a note says so.
