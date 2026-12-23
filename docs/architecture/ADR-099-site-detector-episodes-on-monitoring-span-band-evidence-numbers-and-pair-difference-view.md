# ADR-099: Site-detector episodes on Monitoring: span band, evidence numbers, and a difference view for pair checks

- Status: proposed (2026-12-23)
- Goal owner: Eugene
- Deciders: Eugene (goal; rules: one unified UI component across pages, no dependence on sensor names,
  right-side panel pattern if a panel is needed); architect (the decisions below)
- Touches: ADR-046 (site-detector episodes in the anomaly list; its open point 3 is closed here),
  ADR-030 §4/§7 (evidence holds aggregates only; pair checks), ADR-048 D4 (seasonal params),
  ADR-021 and ADR-040 §2.8 (pinned statement counts of the two lists: not changed),
  ADR-085 (per-episode endpoints `/repeats`; the shared side panel), ADR-088 (`SidePanel` is the only panel)
- Tasks: `SDE-1` .. `SDE-8` in `.agents/tasks.json`

## 0. What was read

Read on 2026-12-23 in the main checkout. The architect has no shell: no git command ran, so the state of
the checkout against `origin/main` is not verified. Workers find each place by content and stop when the
content is not there.

## 1. The problem

1. **No highlight on Monitoring.** A chart band is a run of readings with `anomaly_score >= threshold`
   (`web/features/monitoring/lib/anomalyBands.ts:30-32`, `:90-120`; used by
   `SensorTimeSeriesChart.tsx:94-102`). A site-detector episode is an alert row with no flagged reading
   (`anomaly_episode_service.py:772-809`: `sample_count 0`, `samples []`), so nothing is painted.
   `MonitoringJumpLink.tsx:44-56` passes only `from`, `to`, `channel`, `threshold`, `live`: Monitoring
   cannot know which span the operator came for.
2. **No numbers.** `_PairCheck._detect_one` computes `residual_mean`, `clean_band.median`,
   `clean_band.scale`, `share_beyond_k`, `k`, `window_minutes` (`pair_checks.py:305-317`) and they are
   stored in `site_detector_episodes.evidence`. The episode list response has no such field
   (`src/api/schemas/anomaly_episodes.py:21-137`), and the card says only what the check compares
   (`DetectorEpisodeCard.tsx:21-29`, by ADR-046 D3).
3. **No view of the difference.** A pair check judges the residual of its bound channels against a
   per-hour clean band. Monitoring shows the raw channels only; the operator cannot see the thing the
   detector judged.

Facts that shape the design:

- A site-detector feed episode **is** its `anomaly_episodes` row: `episode_id == record_id == row id`
  (`anomaly_episode_service.py:778-779`). The Feedback queue item id is the same row id
  (`EpisodeQueueRow.tsx:77`, `:86-90`).
- The alert row is linked from `site_detector_episodes.anomaly_episode_id`
  (`site_detection_alerts.py:338-346`); `episode_repeats.py:114-125` already reads that link.
- `GET /api/greenhouses/{id}/detectors/episodes` already returns the whole `evidence` JSON
  (`src/api/schemas/site_detectors.py:76-93`), so exposing these numbers discloses nothing new.
- Evidence never holds a series (ADR-030 §4, `contracts.py:153-186`), so the residual over time must be
  recomputed from `raw_readings`.
- The residual is the detector's own formula (`pair_checks.py:347-354`, `:487-492`, `:514-519`); the band
  is the per-hour centre and scale in the stored params (`:123-138`), per season for `pair_air_canopy`
  (`site_context.py:186-215`).

## 2. Decisions

### D1. The jump carries the episode: three URL keys, read only by the Monitoring views

`MonitoringJumpLink` gains an optional `record_id` on its `episode` prop. When given, the link also
writes `episodeId` (the `anomaly_episodes` id), `episodeFrom` and `episodeTo` (the episode span, ISO UTC).
The three keys are **not** added to `DASHBOARD_QUERY_KEYS` (`web/lib/dashboardQuery.ts:8-18`), so sidebar
navigation drops them: the band belongs to that one jump.

| Option | For | Against | Choice |
|---|---|---|---|
| Id **and** span in the URL (chosen) | The band paints on first paint with no request; reload reproduces the view (URL is the state); works for any persisted episode | Three keys instead of one | **yes** |
| Id only, span fetched | One key | The band waits on a request; an earlier band that arrived after first paint flashed and vanished (`anomalyBands.ts:65-73`) | no |
| Span only | No backend at all | Monitoring cannot show the numbers or the difference | no |

Callers that pass the id: `DetectorEpisodeCard` (Anomalies) and `EpisodeQueueRow` (Feedback, every queue
item is a persisted row). Sample-level links (`AnomalyTable`, `GroupedAnomalies`, `EpisodeSampleRow`) have
no persisted episode and are unchanged.

### D2. Monitoring paints the span as its own band

`SensorTimeSeriesChart` gets a prop `episodeBand`. It is painted whenever the URL keys are valid:
independent of `threshold`, of the `channel` focus and of `showAnomalyBands` (which can switch score
bands off, `anomalyHighlight.ts:52-63`). It uses the existing `--sev-warning` token with edge lines, so it
is told apart from the red score bands; the drawing function lives in `web/components/charts/` and is the
same one the difference chart uses (D6). A note above the chart names the span and has **Clear**, which
removes the three keys and nothing else.

Consequence, accepted: a Feedback queue row of a reading-based episode now also paints its span, beside
the score bands. The rule stays structural (any persisted episode), with no list of detector ids.

### D3. Evidence comes from one per-episode endpoint, not from the lists

`GET /api/anomalies/episodes/{episode_id}/detector-evidence?tenant_id&greenhouse_id`, keyed by the
`anomaly_episodes` id, modelled on `/repeats` (`src/api/routes/anomalies.py:288-330`): API key, tenant
check, not cached, 404 only when the row does not exist for the tenant and greenhouse.

| Option | For | Against | Choice |
|---|---|---|---|
| Per-episode endpoint (chosen) | One id works from Anomalies, Feedback and Monitoring, so one UI component serves all three; list statement counts stay pinned | One request per opened card | **yes** |
| Field on `AnomalyEpisodeSummary` | No extra request on Anomalies | One more statement on a pinned list (ADR-021); the Feedback queue is another endpoint with its own pin (ADR-040 §2.8); Monitoring has no list at all | no |
| Reuse `/api/greenhouses/{id}/detectors/episodes` with a new filter | No new route | Keyed by greenhouse, returns raw JSON with no typed pair block; the series (D5) needs a per-episode route anyway | no |

Response (`DetectorEvidenceResponse`):

- `available` false with `reason: "no_site_detector_episode"` when no `site_detector_episodes` row links
  to the alert row (a reading-based or drift episode). Still HTTP 200.
- Otherwise: `detector_id`, `binding_key`, `channels`, `mode`, `onset_ts`, `detected_ts`, `end_ts`,
  `is_ongoing`, `duration_hours`, `sample_count`.
- `pair`: a typed block `{residual_mean, clean_band_median, clean_band_scale, share_beyond_k, k,
  window_minutes, regime, season, calibration}`, set **by the shape of the evidence** (it holds
  `residual_mean`, `k` and a `clean_band` object), never by a detector id. Null otherwise.
- `facts`: every other top-level scalar of the evidence (for `stuck_tolerant`: `frozen_level`, `spread`,
  `tolerance`, `min_hours`). Nested objects and lists are left out. This is what makes the numbers of
  **any** site detector visible with no per-detector code.
- `residual_description`: the detector's own sentence for its residual (D4), or null.
- `has_difference_view`: true when `pair` is set and the registered detector offers `residual_view` (D4).

When two bindings share one alert row (`site_detection_alerts.py:284-287`) the lowest
`site_detector_episodes.id` is used, as `/repeats` does.

### D4. The detector, not the API, says what its residual and band are (ml-engineer)

`_PairCheck` gains, with **no change** to `calibrate`, `detect` or the evidence:

- `residual_formula`: a class text in role words (for example "canopy temperature − air temperature"),
  never a channel key;
- `residual_view(bound, frame, params, *, at) -> Optional[ResidualView]`: the residual with `centre`,
  `scale`, `lower = centre − k·scale`, `upper = centre + k·scale` per timestamp, and `k`. `at` (the
  episode onset) selects the params exactly as detection did: the season's own params, else the pooled
  ones, else nothing (`site_context.py:205-213`).

| Option | For | Against | Choice |
|---|---|---|---|
| Helper on the detector class (chosen) | One owner of the formula, the params layout and the season rule; a new pair kind gets the view by inheriting; a test ties the view to the evidence numbers | One more task and owner | **yes** |
| The API reads `params["hour_scale"]` and calls `residual` itself | No ml task | Copies the params layout and the season choice into `src/api`; breaks silently when a detector changes them (CLAUDE.md: detectors and thresholds are ml-engineer's) | no |
| A flat band from the evidence (`median ± k·scale`) | No recompute of the band | The band is per hour of day; a flat line is wrong outside the episode and blurred inside it | no |

### D5. The difference series is a second per-episode endpoint

`GET /api/anomalies/episodes/{episode_id}/detector-series?tenant_id&greenhouse_id&start&end`. It resolves
the linked episode as D3, loads the bound channels with `load_channel_frame`
(`site_detection_data.py:100-112`, non-synthetic readings), calls `residual_view` off the event loop and
returns `points[{ts, residual, centre, lower, upper}]`, `k`, `residual_description`, the episode span, the
served window and `calibrated_to`.

- `available` false with a reason (`no_site_detector_episode`, `no_difference_view`, `no_params`,
  `no_readings`) instead of an error: the UI then shows the numbers without the chart.
- Default window: the episode span padded by half its duration (at least one hour). A requested window
  longer than 31 days is cut around the episode (`window_clamped`), and more than 1500 rows are thinned by
  a fixed stride (`downsampled`). Both limits are API constants in the service module, not in
  `src/config.py` (ml-engineer's): they protect a request, they tune no detector.
- Read-only and stateless, so the single-replica constraint is not touched.

Trade-off, stated in the response and on the chart: the band is drawn from the **stored params of today**.
After a recalibration it can differ from the band at detection time; the numbers of D3 are the ones the
detector stored at detection. Storing a params snapshot per episode was rejected: a migration and a larger
evidence row for a display detail.

Split from D3 on purpose: the evidence is one cheap read per card; the series loads readings and runs
detector code, and is asked only by the Monitoring view.

### D6. One evidence component on three pages; the difference chart on Monitoring; no new panel

- `DetectorEvidence` (`web/features/anomalies/components/`, prop `recordId`) is the only place that
  renders these numbers: residual, clean band, the alert limits, share beyond k, window, plus the generic
  `facts`. It is mounted in `DetectorEpisodeCard` (Anomalies), in the existing AI review `SidePanel`
  (Feedback) and in the Monitoring episode card. It branches on `pair` and `available`, never on a
  detector id or a channel name.
- On Monitoring an "Episode" card sits under the time series: the span note with Clear (D2),
  `DetectorEvidence`, and, when `has_difference_view`, `EpisodeDifferenceChart`: the residual line, the
  centre, the clean band as a filled region and the episode span painted by the same function as on the
  main chart. It uses the page's `from`/`to`, so it lines up with the raw channels above it.
- No panel is added. A chart beside the raw channels needs the page width; `SidePanel` is 20–28 rem
  (`SidePanel.tsx:49`). Where a panel already exists (Feedback) it is the shared one.

Alternative rejected: the difference chart inside every card. One request that loads readings per expanded
row on a list page, for a view that needs the raw channels beside it to be read.

### D7. Delivery: three pull requests

1. `SDE-1` alone (frontend, from `origin/main`): goal (1), the band, needs no backend.
2. `SDE-2` → `SDE-3` → `SDE-4` → `SDE-5` → `SDE-6`, stacked, one PR: detector helper (ml), the two
   endpoints (backend), the test through the real detector path (qa), the OpenAPI snapshot (frontend;
   `openapi-drift.yml` needs it in the same PR).
3. `SDE-7` → `SDE-8` (frontend) after both are on `origin/main`: the shared component and the Monitoring
   card with the difference chart.

Each merge needs the verifier PASS, the CI full suite and Eugene.

## 3. Not changed

Detection, calibration, thresholds, the evidence that detectors store, the two list endpoints and their
statement counts, the alerting switches, the score bands and their focus rules, `DASHBOARD_QUERY_KEYS`,
`SidePanel`. No migration.

## 4. Open questions (for Eugene; none blocks SDE-1 to SDE-6)

1. **Band of today, not of detection (D5).** Accept the note on the chart, or plan a params snapshot per
   episode later? Recommendation: accept.
2. **No unit beside the numbers.** The evidence has no unit; the card shows plain numbers. A unit would
   come from the channel inventory in a follow-up. Recommendation: follow-up only if operators ask.
3. **Feedback rows of reading-based episodes also get the span band (D2).** Recommendation: keep; it is
   the same rule for every persisted episode.

## 5. Not verified by the architect

No command was run. Not checked: the checkout against `origin/main`; that ADR-099 is free on other
branches; the run time of a real pair calibration in a test (`SDE-5`); whether existing e2e specs open a
card or panel that will now request `/detector-evidence` (`SDE-7` adds the mock where one is needed).
