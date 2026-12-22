# Documentation changelog

Tracks which merged changes the documentation already covers. The tech writer
(skill `grovsen-tech-writer`) reads this file, lists merges after
`last_documented`, updates the docs and moves the marker.

last_documented: 83074bd0  (main, 2026-12-19)

## What each document covers

| Document | Covers up to | Notes |
|----------|--------------|-------|
| `docs/USER_GUIDE.md`, `README.md` | 83074bd0 | Updated 2026-12-19 |
| User guide PDF (project files, `agro-roadmap/`) | v4 (2026-12-22) | Light-mode prod screenshots 2026-12-22 (Home and Monitoring Y axes, episodes sort and filter, Drift Watch, AI panels). Shots in `agro-roadmap/guide-v4-shots/` |
| System explainer doc (EN + UA tabs) | 338dd108 | Updated 2026-12-16: detection status, LSTM-VAE off, KB retired |
| Plan board | 2026-12-16 | Last week and This week rows updated |
| Demo docs (`agro-roadmap/`): one-pager, how it works, pilot proposal PDFs; pitch, Q&A, review form, validation summary; `ua/` | v2 files, 2026-12-16 | New files with `-v2`. Old files are kept. Archive: old user guide, 01/02/05/06, `one-pager-options/` |
| Follow-up doc to AmpliAqua (Claude Doc) | 2026-12-16 | Layers, false alarms, attachment names |

## Log

| Date | PRs | Documents changed |
|------|-----|-------------------|
| 2026-12-16 | #328, #335 shared full-height side panel; #329 Thresholds page removed, System Metrics hidden; #330 Monitoring labels, swatches, badges; #334 episode views and Unclear verdict; #282, #284 AI conclusion pill and panel; #297 `LSTM_VAE_ENABLED`; #336, #337 KB retired; #338 alerting-off conditions; site-detector alerting forced off; Sensors & coverage with detector mute (ADR-081) | USER_GUIDE (feature status, nav, sections 7, 10, 12a, 12b, 15), README |

| 2026-12-19 | #339 Y axes by unit; #343 Drift Watch review-first; #345 sort and filter of episodes; #352 Show this day keeps the period; #351 AI review panel in Operator Feedback (flag off) | USER_GUIDE (feature status, sections 6, 7, 10, 10a, 15) |

Skipped as internal (no user-visible change): test, ADR, task-state and
research-result merges.

Skipped 2026-12-19 (not visible in the UI, no change to claims): #342, #344 repeat facts (backend, no UI of its own), #346, #347 humidity research and ADR, #348, #350 AI review backend (flag off), #349 ADR-092 plan.

Note 2026-12-16 (done 2026-12-19): PR 339 (Y axes by unit, Normalize 0-100 % toggle on charts with 3+ units) merged after `last_documented`. It is not in the repo guide yet. Cover it in the next run.
