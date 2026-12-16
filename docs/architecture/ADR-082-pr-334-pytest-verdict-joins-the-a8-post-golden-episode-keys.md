# ADR-082: PR 334 pytest failure — `verdict` joins the A8 test's post-golden episode keys; the golden is not regenerated

- Status: Proposed (2026-12-16; architect's plan on the orchestrator's goal brief; no decision of Eugene's is needed to start EV-13)
- Date: 2026-12-16
- Deciders: architect
- Relates to: ADR-014 (A8, `sensor_readings.fault_type`), ADR-022 (post-golden keys), ADR-038 (golden comparison), ADR-077 D2 (`verdict` on `/episodes`)
- Tasks: EV-13 (qa-engineer) in `.agents/tasks.json`, stacked on agent/EV-12

## 1. Context

CI `pytest (unit + integration)` on PR 334 fails two tests of `tests/api/test_a8_fault_type_column.py`:
`test_labels_match_pre_change_golden` and `test_pre_change_null_rows_keep_their_label`, both with
`$['episodes']['episodes'][0]['verdict']: extra key, actual None` (from `_golden_mismatches`, `:62-63`).

EV-2 added `verdict` to `AnomalyEpisodeSummary` (`src/api/schemas/anomaly_episodes.py:134-137`, ADR-077 D2). The
golden `tests/api/golden/a8_fault_labels.json` was recorded before the A8 column and before every
record/explanation field; it holds no `verdict` key (and no `explanation_status`). The test strips fields added after
the golden from each `/episodes` item through `_POST_GOLDEN_EPISODE_KEYS` (`:40-47`, applied at `:117-119`);
`verdict` is not in that tuple. Line numbers are of the main checkout read on 2026-12-16.

## 2. Decision

Add `"verdict"` to `_POST_GOLDEN_EPISODE_KEYS`, with a comment naming ADR-077 D2 and the reason: it is a review
field joined from `episode_verdicts`, `None` when the episode has no linked row or the row has no verdict, and it does
not depend on `fault_type`, which is what the golden guards.

| Option | For | Against |
|---|---|---|
| **Extend the post-golden tuple (chosen)** | The ADR-022 pattern already used for four fields; the golden keeps proving "byte-identical to the code before migration 032" | The tuple grows with each new summary field |
| Regenerate the golden (`A8_WRITE_GOLDEN=1`) | No list to keep | The golden would no longer be the pre-change output; ADR-014's guarantee would silently become "equal to today's code" |
| Strip every key not in the golden | No future edits | Hides a real new key or a renamed one anywhere in the snapshot; weakens the extra-key check of ADR-038 |

The `verdict` key is stripped from the `/episodes` items only, as the other four are. If the worker finds `verdict`
as an extra key under another snapshot path (`upload_response_episodes`, `enriched`, `groups_*`), it stops and
reports; that would be a different change and needs its own decision.

The worker also searches `tests/` for any other test that compares the summary's key set exactly and reports what it
finds; the architect's read (2026-12-16, ripgrep for `likely_cause_label`, `explanation_status`, `drift_input_kind`
and key-set comparisons in `tests/`) found none besides this file. Fixing any other such test is out of EV-13's
scope and comes back to the architect.

## 3. Consequences

- One test file changes; the golden and every other assertion stay as they are.
- The CI full suite on PR 334 is the gate; locally the worker runs this file and `scripts/agents/affected-tests.sh`.
- Single replica: nothing here touches the API, a writer or scaling.

## 4. Not run

No command was run in the planning session; the CI log was not read, only the brief's summary of it.
