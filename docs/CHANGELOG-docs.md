# Documentation changelog

Tracks which merged changes the documentation already covers. The tech writer
(skill `grovsen-tech-writer`) reads this file, lists merges after
`last_documented`, updates the docs and moves the marker.

last_documented: 338dd108  (main, 2026-12-16)

## What each document covers

| Document | Covers up to | Notes |
|----------|--------------|-------|
| `docs/USER_GUIDE.md`, `README.md` | 338dd108 | Updated 2026-12-16 |
| User guide PDF (project files, `agro-roadmap/`) | v2 (about 2026-12-11) | v3 not built yet. Screenshots from prod after PR 339 is live |
| System explainer doc (EN + UA tabs) | 338dd108 | Updated 2026-12-16: detection status, LSTM-VAE off, KB retired |
| Plan board | 2026-12-16 | Last week and This week rows updated |
| Demo docs (`agro-roadmap/`): one-pager, how it works, pilot proposal PDFs; pitch, Q&A, review form, validation summary; `ua/` | v2 files, 2026-12-16 | New files with `-v2`. Old files are kept. Archive: old user guide, 01/02/05/06, `one-pager-options/` |
| Follow-up doc to AmpliAqua (Claude Doc) | 2026-12-16 | Layers, false alarms, attachment names |

## Log

| Date | PRs | Documents changed |
|------|-----|-------------------|
| 2026-12-16 | #328, #335 shared full-height side panel; #329 Thresholds page removed, System Metrics hidden; #330 Monitoring labels, swatches, badges; #334 episode views and Unclear verdict; #282, #284 AI conclusion pill and panel; #297 `LSTM_VAE_ENABLED`; #336, #337 KB retired; #338 alerting-off conditions; site-detector alerting forced off; Sensors & coverage with detector mute (ADR-081) | USER_GUIDE (feature status, nav, sections 7, 10, 12a, 12b, 15), README |

Skipped as internal (no user-visible change): test, ADR, task-state and
research-result merges.

Note 2026-12-16: PR 339 (Y axes by unit, Normalize 0-100 % toggle on charts with 3+ units) merged after `last_documented`. It is not in the repo guide yet. Cover it in the next run.
