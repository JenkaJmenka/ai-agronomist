# Backlog

Items BACKLOG-1 to BACKLOG-35 stay in the frozen `AGENT_MEMORY.md` (read-only archive; index under its
"Backlog index" heading). Numbering continues in this file, from BACKLOG-36. Each item has one entry below plus one
row in the index table. When an item's status changes, change it in both places of this file: the index row and the
entry's Status line.

## Index

| # | item | status | evidence |
|---|---|---|---|
| 36 | [BACKLOG-36](#backlog-36--detection-v2-site-detector-noise-on-the-real-tenant-file-2026-12-11) Detection V2 site-detector noise on the real tenant file | OPEN | `tests/research/results/real_data_recheck_ctx7.md` (CTX-7, 2026-12-11) |
| 37 | [BACKLOG-37](#backlog-37--primary-sensor-choice-per-quantity-and-location-2026-12-16) Primary sensor choice per quantity and location | OPEN | Eugene, 2026-12-16 (thread "Improve Sensors and coverage page"); `src/models/site_detection/pair_checks.py` |

## BACKLOG-36 — Detection V2 site-detector noise on the real tenant file (2026-12-11)

**Status:** OPEN.

**Alerting:** forced off by Eugene in Railway with `SITE_DETECTOR_ALERTING_FORCE_OFF` (the value `all`, or
`stuck_tolerant,pair_air_canopy`). It must be set on the api AND the worker service (ADR-045 §5). It STAYS OFF until
this item is fixed. Turning it back on is Eugene's decision on a gate card, not an agent's.

**Evidence** — from `tests/research/results/real_data_recheck_ctx7.md` (the CTX-7 recheck of the real tenant_1 file,
2026-12-11, code default operational config; verdicts by the REAL-1 rules):

- `stuck_tolerant` wrote 411 episodes in each of the arms no_config, day_window_only, season_map_only and full:
  33 true / 357 false / 21 unclear. Every one of its bindings is in shadow, reason "budget not yet met".
- `stuck_tolerant` per channel, arm full:
  - `humidity` (resting at the edge of its range): 168 episodes, of which 150 false (8 true, 10 unclear);
  - `measured_hd` (resting at the edge of its range): 119 episodes, of which 108 false (0 true, 11 unclear);
  - `measured_pipe_1_temp` (heating pipe at rest): 40 episodes, of which 32 false (8 true, 0 unclear);
  - `measured_pipe_2_temp` (heating pipe at rest): 75 episodes, of which 67 false (8 true, 0 unclear).
  The false pipe episodes are false by REAL-1 rule S3: the channel rests at the same level again and again.
- `pair_air_canopy`, arm full: 62 episodes, 23 true / 3 false / 36 unclear. 20 of REAL-1's 41 true episodes are lost.
  Its binding is in shadow, reason "over budget".

**Candidate fixes** — options, not decisions:

1. A per-pipe rest rule tied to the heating setpoint or the outdoor temperature (started: ADR-055 §4, tasks HR-0 to
   HR-2).
2. A minimum duration per channel class.
3. A per-quantity physical-limit table (ADR-048 D5 is the first, for saturation only).
4. Learning labels from Operator Feedback.
5. A longer clean calibration that includes a winter baseline.
6. A site-specific alert budget.

**How progress is measured:** the CTX-5 recheck runner (`tests/research/product/run_real_data_recheck.py`) on the
tenant file after each fix, compared with the CTX-7 result.

**Links:** ADR-047, ADR-048 §9, ADR-055.


## BACKLOG-37 — Primary sensor choice per quantity and location (2026-12-16)

**Status:** OPEN. Eugene agreed on 2026-12-16: no free field-to-field mapping UI now; this choice comes later.

**Problem:** a greenhouse can have two or more sensors for the same quantity in the same location, for example two air
temperature sensors in one compartment. The pair detectors take the first channel of the inventory for that
(quantity, location) (`src/models/site_detection/pair_checks.py`, `_plan_by_location`). The operator cannot say which
sensor is the main one. If the first sensor is the weaker one, the pair checks use the wrong signal.

**What exists today:** each channel has an editable role, quantity, unit and location (Sensors & coverage page, ADR-041).
The AI role suggestion (F2) only proposes. There is no live connector, so data comes from file upload.

**Candidate fix — an option, not a decision:** a "primary sensor" mark per (quantity, location) in the channel edit
panel. The pair checks use the marked channel and fall back to the inventory order when none is marked. A free mapping
UI of CSV or API fields (Priva style) is not needed until a real greenhouse and a live connector require it.

**Open questions:** where the mark is stored (declaration row or a new table); whether the other sensors stay as
redundant checks (`pair_redundant`); what the UI shows when two sensors disagree.

**Links:** ADR-041, ADR-030, `docs/architecture/ADR-081-per-detector-alerting-mute.md` (same PR thread).

