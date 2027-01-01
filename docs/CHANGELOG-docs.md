# Documentation changelog

Tracks which merged changes the documentation already covers. The tech writer
(skill `grovsen-tech-writer`) reads this file, lists merges after
`last_documented`, updates the docs and moves the marker.

last_documented: ce7f9c68  (main, 2026-12-31)

## What each document covers

| Document | Covers up to | Notes |
|----------|--------------|-------|
| `docs/USER_GUIDE.md`, `README.md` | ce7f9c68 | Updated 2026-12-31 |
| User guide PDF (project files, `agro-roadmap/`) | v5 (2026-12-27) | Light-mode prod screenshots 2026-12-27 added to v4 pages: episode evidence on Monitoring, Greenhouse Profile periods, Upload & Operations. Shots in `agro-roadmap/guide-v4-shots/`. Prod read OK after PR 441 (config and episode pages load) |
| System explainer doc (EN + UA tabs) | 4736e917 | Updated 2026-12-27: statistical rule narrowing, regime periods, episode evidence |
| Plan board | 2026-12-16 | Last week and This week rows updated |
| Demo docs (`agro-roadmap/`): one-pager, how it works, pilot proposal PDFs; pitch, Q&A, review form, validation summary; `ua/` | v2 files, 2026-12-16 | New files with `-v2`. Old files are kept. Archive: old user guide, 01/02/05/06, `one-pager-options/` |
| Follow-up doc to AmpliAqua (Claude Doc) | 2026-12-16 | Layers, false alarms, attachment names |

## Log

| Date | PRs | Documents changed |
|------|-----|-------------------|
| 2026-12-16 | #328, #335 shared full-height side panel; #329 Thresholds page removed, System Metrics hidden; #330 Monitoring labels, swatches, badges; #334 episode views and Unclear verdict; #282, #284 AI conclusion pill and panel; #297 `LSTM_VAE_ENABLED`; #336, #337 KB retired; #338 alerting-off conditions; site-detector alerting forced off; Sensors & coverage with detector mute (ADR-081) | USER_GUIDE (feature status, nav, sections 7, 10, 12a, 12b, 15), README |

| 2026-12-19 | #339 Y axes by unit; #343 Drift Watch review-first; #345 sort and filter of episodes; #352 Show this day keeps the period; #351 AI review panel in Operator Feedback (flag off) | USER_GUIDE (feature status, sections 6, 7, 10, 10a, 15) |

| 2026-12-25 | #359, #361, #362 site-detector episodes and evidence on Monitoring; #375 delete all models, retrain checkbox; #387 empty and no-crop periods; #418 humidity rest levels (shadow); #444 statistical rule alerts only on air temperature and humidity | USER_GUIDE (feature status, 7, 12, 13, 16), README |

| 2026-12-31 | #468 Drift Watch charts layout K on a full-width page; #454, #461, #463, #465, #467 two new site episode kinds (setpoint_not_reached, pinned_at_limit), alerting switch in code, prod still forced off | USER_GUIDE (feature status, 10a) |

Skipped as internal (no user-visible change): test, ADR, task-state and
research-result merges.

| 2026-12-31 | #471, #474 Drift Watch full-width page: gap note, window-end line, darker gap fill; guide v6 PDF (12 p) with prod screenshots | USER_GUIDE 10a |

| 2027-01-01 | Nothing to document: #477-#489 are plans, tests, research results and one AI-review request fix (#489, flag off, no UI or claim change) | none |

Skipped 2026-12-31 (tests, plans, ADRs): #449-#453, #455-#460, #462, #464, #466, #470, #472, #473, #475. Guide v6 PDF built after PR 474.

Skipped 2026-12-25 (not visible or no claim change): #354-356, #360, #368, #377-#383, #385, #395-#403 AI review runs and KB retest research; #357, #363-#374, #378 build, CI, dead-code and API cleanup; #358 relation discovery research code; #366, #369, #372, #376, #379, #381, #393, #394, #404-#417, #419-#440, #441-#443, #445, #446 control set, refactors, plans, tests, ADRs and internal table; #384-#392, #398, #406, #409 dead code removal. Guide v5 screenshots taken 2026-12-27.

Skipped 2026-12-19 (not visible in the UI, no change to claims): #342, #344 repeat facts (backend, no UI of its own), #346, #347 humidity research and ADR, #348, #350 AI review backend (flag off), #349 ADR-092 plan.

Note 2026-12-16 (done 2026-12-19): PR 339 (Y axes by unit, Normalize 0-100 % toggle on charts with 3+ units) merged after `last_documented`. It is not in the repo guide yet. Cover it in the next run.
