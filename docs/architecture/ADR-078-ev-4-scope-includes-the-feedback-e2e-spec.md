# ADR-078: EV-4's scope includes the Operator Feedback e2e spec

- Status: Accepted (plan amendment, 2026-12-16)
- Date: 2026-12-16
- Deciders: architect (after the verifier FAIL of EV-4)
- Amends: ADR-077 §8 (task EV-4) and §5 (the e2e specs were grepped for the score timeline only)
- Tasks: EV-4 in `.agents/tasks.json` (amended). No other task changes.
- Renumbered from ADR-077 by ADR-079 (2026-12-16); the ADR it amends was ADR-076 before the same renumbering.

## Context

The verifier FAILED EV-4 with `tests_red` (`tasks/done/verifier-EV-4.json`). EV-4 makes the episode verdict request
send `verdict` and never `is_true_anomaly` (ADR-077 D3). The Playwright spec
`web/test/e2e/feedback.spec.ts:178` still asserts
`expect(episodeBody).toMatchObject({ episode_id: "ep-7", is_true_anomaly: false })`. CI runs the whole Playwright
suite (`.github/workflows/web-ci.yml:112`, `pnpm exec playwright test`), so the web-ci job would go red. EV-4's
`files_scope` was `web/features/feedback/` only, so the worker could not fix it. The plan's error, not the work's.

Read on 2026-12-16 (main checkout) of the rest of `web/test/e2e/`:

- `grep -rn is_true_anomaly web/test/e2e` → only `feedback.spec.ts:178`.
- The episode form in e2e: `feedback.spec.ts:167-168` opens `label-ep-7` and checks `getByLabel("False positive")`
  — still one unique label with three radios ("True anomaly", "False positive", "Unclear"). `feedback.spec.ts:190-191`
  submits the default, which EV-4 keeps as `confirmed_anomaly`. No other spec names the episode form, its labels or
  the episode-verdict route.
- The mocked response `EPISODE_VERDICT_OK.verdict` (`feedback.spec.ts:68`) is `"false_positive"`, valid under EV-4's
  `z.enum(EPISODE_VERDICTS)`.

## Decision

1. `web/test/e2e/feedback.spec.ts` joins EV-4's `files_scope`. Owner check: it lies under `web/`, the
   frontend-engineer's row in `CLAUDE.md`; EV-4 still has one owner.
2. The assertion at `:178` becomes `toMatchObject({ episode_id: "ep-7", verdict: "false_positive" })`, and the test
   adds `expect(episodeBody).not.toHaveProperty("is_true_anomaly")`, mirroring the vitest test
   'episode verdict sends verdict and no is_true_anomaly'. No other line of the spec changes; no assertion is removed.
3. The worker re-runs the grep over `web/test/e2e/` and reports any other use of `is_true_anomaly` or of the
   two-radio episode form; if it finds one the architect did not list above, it stops and reports.
4. Playwright cannot run on the agents' machine today (no chromium, per the verifier). The verifier runs the spec when
   browsers are available; otherwise the web-ci job on the pull request is the check, and the verifier says so.

## Trade-offs

- Adding a new e2e test for "Unclear" was rejected for this amendment: the vitest tests of EV-4 cover the choice and
  the body; the e2e change is kept to the minimum that keeps CI green.
- Widening EV-4 to all of `web/test/e2e/` was rejected: one file is enough, and EV-7 owns its own e2e mock additions.

## Consequences

- EV-5 .. EV-7 are unchanged: they stack on `agent/EV-4` and do not touch this spec. EV-7's acceptance ("any change
  under `web/test/e2e/` only adds a mock") is measured against `agent/EV-6`, so EV-4's edit is in its base.
- The FAIL was caused by the plan's scope, not the work. Whether that attempt counts toward the retry limit
  (`.agents/README.md`: attempts count FAILs caused by the work) is the orchestrator's call; the architect does not edit
  `attempts`.
