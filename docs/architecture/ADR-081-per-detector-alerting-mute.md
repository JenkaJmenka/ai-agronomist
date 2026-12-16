# ADR-081: Per-detector alerting mute (addendum to ADR-030 §9.1 and ADR-045 §5)

- Status: Accepted in principle by Eugene (mute-only toggle on Sensors & coverage, 2026-12-16); defaults below are the
  architect's and wait for his read
- Date: 2026-12-16
- Related: ADR-030 §9.1 (code switch), ADR-045 §5 (env kill switch), ADR-038 §7 q1 (annotation keys);
  review `docs/review/pr-328-mute-operator-location-code-review.md` (H1, M1-M5, L5)
- Code read: `src/api/services/site_detector_mutes.py`, `alembic/versions/044_site_detector_mutes.py`,
  `src/api/services/site_detection_runner.py:84-86, 507-517, 681-733`, `src/api/routes/site_channels.py:128-168`
  (commits `b6d86eb`, `cb04670`, PR 328)
- Tasks: none. This ADR records the decision; the open items in §4 need tasks before merge.

## 1. Decision

Operators can **mute** a detector kind at one greenhouse from the detectors table. A mute can only take alerting
away. Effective alerting is:

    code switch (SITE_DETECTOR_ALERTING_ENABLED) AND NOT env kill switch AND NOT muted

`effective_alerting` (`site_detector_mutes.py:125-133`) is the one place a reader combines the three inputs.

**Purpose.** Stop a noisy detector in minutes, without a Railway deploy or an env change (which restarts the
service). The gate record for turning alerting **on** stays in code (ADR-030 §9.1, §12).

**Devil's advocate.** ADR-045 §5 rejected "a database flag read at each run" (new table, new runner read, two
owners). That still holds for the *kill switch*, which must work when the database or UI is the problem. The mute
is a different tool: an operator's daily control, scoped to one greenhouse. Both stay; neither replaces the other.

## 2. Defaults

| Topic | Default |
|---|---|
| Scope | One row per (tenant, greenhouse, detector_id). Covers **every binding** of that kind at that greenhouse; no per-binding mute |
| Who may mute or unmute | Any signed-in operator of the tenant. No role check (there are no roles yet) |
| Operator id | Taken from the session by the BFF and written into the request, like `tenant_id`. The browser value is never trusted |
| Effect of mute | From the next run the kind runs in **shadow** (`state_reason: shadow: muted by operator`) and writes no new alert-mode episodes and no new alert rows |
| Alert already open | Not rewritten or closed. It gets **no new anomaly rows** after the mute (no new link, no LLM enqueue); it ends on its own |
| Unmute | Removes the mute row only. It re-arms the code switch; alerting resumes at the **next run** and only if the code switch is on, the kill switch does not force it off and the site is within budget. Over-budget demotion is not cleared |
| Clear all data | Deletes the greenhouse's mutes with the rest of its detector data |
| `muted_by` (an email) | Personal data. Stored only while muted; deleted on unmute or wipe; never logged at INFO (log the detector, tenant and greenhouse only) |
| Unknown detector id | 404; only keys of `SITE_DETECTOR_ALERTING_ENABLED` can be muted |

## 3. Alternatives rejected

| Alternative | Why not |
|---|---|
| UI toggle that can also **enable** alerting | Bypasses the recorded gate (ADR-030 §9.1, §12). An operator could turn on a kind that never passed its budget |
| Env-only (`SITE_DETECTOR_ALERTING_FORCE_OFF`) | Needs Railway access and a restart; per kind for all greenhouses, not one site. Stays as the emergency switch |
| Per-binding mute | More rows and UI for a rare need; a kind that is noisy on one channel is usually noisy on its siblings. Revisit if asked |
| Keep mutes across Clear all data | A wiped greenhouse would recalibrate silently muted under a stale name |

## 4. Consequences and open items

- One new table (migration `044`), one write route, one runner reason. Rollback: drop the table; alerting falls
  back to code switch plus kill switch.
- The table's state text must not promise more than the runner does: "Alerting on" only when `state` is
  `alerting`; unmute says "resumes on the next run if within budget" (review M5).
- Gaps at `cb04670` that these defaults require (tasks to be planned): BFF overwrites `operator_id` from the session
  (M1); no email in INFO logs (M2); wipe deletes mutes (M3); `write_alert_rows` skips linking alert episodes of a
  muted kind (M4); concurrent mute returns 200, not 500 (L1). Owners: backend-engineer (`src/api/`), frontend-engineer
  (`web/`), qa-engineer for the missing tests.
- Unmute uses the same two-step confirm as mute (review L5, `web/AGENTS.md` rule); built in PR 328.
- No audit history: once unmuted, who muted is gone. Accepted to keep personal data short-lived.

## 5. Reversal of ADR-038 §7 q1

The annotation keys `anomaly_columns` and `anomaly_detectors` are **no longer inventory channels** (Eugene,
2026-12-16: "they are not sensors"). They are hidden in `list_site_channels` (SQL filter on `ANNOTATION_KEYS`) and
excluded from the inventory refresh, so detector bindings, F2 mapping and evidence packs never see them. Stored rows
are hidden, not deleted. Open: the declaration route and the events reader still reach them by key (review L4).

## 6. When the kill switch may come off (Eugene, 2026-12-16)

On 2026-12-16 `SITE_DETECTOR_ALERTING_FORCE_OFF=all` is set on the Railway api service. The worker service must carry the
same value, because site detectors run in both (`src/config.py`, ADR-045 §5). Eugene wants to keep the switch on until
the conditions below hold. This section is the checklist for taking it off. The tracked item is BACKLOG-38.

Take the switch off only when all of these are true:

1. **The noise is measured again and accepted.** The CTX-5 recheck runner (`tests/research/product/run_real_data_recheck.py`)
   on the real tenant file shows, per detector kind, a false-episode share Eugene accepts. Open before that:
   `stuck_tolerant` on `humidity` (136 false episodes after PR 301) and `pipe_*` channels, and `pair_air_canopy`
   over budget (BACKLOG-36).
2. **Each site is inside its own budget.** The existing rule applies: median at most 1 and p90 at most 3 episodes per
   clean week (`SITE_DETECTOR_BUDGET_*`). A site that is over budget stays in shadow even with the switch off.
3. **Eugene records a go per detector kind** (gate `PR-G3` of ADR-030 §12). The code table
   `SITE_DETECTOR_ALERTING_ENABLED` is still the first switch; the mute (this ADR) is the per-greenhouse stop.
4. **An operator can react.** Someone reads the Anomaly page or the feedback queue, and the mute toggle works
   (it can stop one noisy detector without a deploy).

How to take it off: remove the variable from the api **and** the worker, let both redeploy, then check the Detectors
table: the "Forced off by server" note must be gone and the state text must read "Alerting on" only for rows in
`alerting`. To go back, set the variable to `all` on both services again. A partial state (api forced off, worker not)
is a defect: the worker can still alert.

