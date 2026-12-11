# ADR-046: Site-detector episodes in the Anomaly Episodes list

- Status: proposed (2026-12-10)
- Goal owner: Eugene
- Touches: ADR-030 §9.3 (site-detector alert rows), ADR-013 §4 (drift alert rows), ADR-018 §7.2 (record and explanation join)
- Task: `UI-DET-1` in `.agents/tasks.json`

## 0. What was read, and where

The architect has no shell and cannot read `origin/main` directly. The main checkout
is on an older branch that has no site-detector code. Everything below was read on
2026-12-10 in `.claude/worktrees/RD-5` (branch `agent/RD-5`, the release tip merged
with main, which became the PR into `main`). `origin/main` is `dc17af5`; the RD-5
branch is `e3e86bc`. Line numbers can differ by a few lines on `origin/main`: the
worker finds every place by content and stops if the content is not there.

## 1. The bug

Detection V2 is live. On the Anomaly Detection page, an episode of a site detector
(`pair_air_canopy`, `stuck_tolerant`) shows `0 samples`, a score chip `0.000`, the
word `steady`, and an empty body when expanded.

Cause, by reading:

1. `src/api/services/site_detection_alerts.py:274-295` writes the `anomaly_episodes`
   row with `peak_score: None` and `severity: 'unclassified'`. There is no score: the
   LSTM score is not an input to these detectors (ADR-014 B9).
2. `src/api/services/anomaly_episode_service.py:668-705` (`_site_detector_episode_dict`)
   turns the row into a feed episode with `sample_count: 0`, `peak_score: 0.0`,
   `trend: 'flat'`, `movement: 'steady'`, `first_value/last_value/peak_value: None`,
   `samples: []`. These are placeholders, because the response model requires the
   fields (`src/api/schemas/anomaly_episodes.py:48-49`, `:65`, `:68`).
3. `web/features/anomalies/components/EpisodeSummary.tsx:68-78` hides the sample count
   and the score only when `isDriftWatchEpisode(episode)`. `'unclassified'` is a known
   severity, so the placeholder is drawn as a chip.
4. `web/features/anomalies/components/EpisodeTable.tsx:228-255` draws a body only for a
   drift episode (`DriftAlertCard`) or when `samples` is not empty.

## 2. Audit of the other detectors (asked in the goal)

| Episode source | `sample_count` | `peak_score` | Body when expanded | Verdict |
|---|---|---|---|---|
| Flagged readings: `statistical`, `lstm`, `lstm+statistical`, `spike_mad`, `out_of_bounds`, `unknown` | number of flagged rows, at least 1 (`anomaly_episode_grouping.py:227`) | highest row score (`:228`); every row passed `anomaly_score >= threshold` | the top rows | correct |
| `stuck_fault` (exact rule) | set to 1: one alert per freeze (`anomaly_episode_service.py:468`) | the alert row's score; the pipeline writes `1.0` (`comprehensive_pipeline.py:1919`, `:1962`) | the one alert row | correct: `1 sample`, `1.000` |
| `drift_watch` | 0 placeholder (`:573`) | 0.0 placeholder (`:575`) | `DriftAlertCard` | count and score already hidden; the word `steady` is the same placeholder and is still shown |
| Site detectors: `stuck_tolerant`, `pair_air_canopy`, and `pair_psychrometric`, `pair_redundant` once their alerting switch is on (`registry.py:16-21`) | 0 placeholder | 0.0 placeholder | nothing | **the bug** |
| Relation detector | — | — | — | writes no row into this feed: shadow only (ADR-033), tasks PR-19..PR-21 are `todo` |

One edge was seen and is left alone: a flagged row with a non-finite score gives
`peak_score 0.0` (`anomaly_episode_grouping.py:228`). Such a row cannot pass the
`>= threshold` filter for a positive threshold. Not part of this fix.

So the defect is one class: an episode that **is** a persisted `anomaly_episodes` row
and has no flagged readings behind it. Today that is drift watch (handled) and the
four site-detector kinds (not handled).

## 3. Decisions

### D1. Recognise the class by its structure, in the frontend only

A new pure predicate in `web/features/anomalies/lib/`:

    hasNoSamples(episode) = episode.sample_count === 0 && episode.samples.length === 0

An episode built from readings always has `sample_count >= 1` (§2), so the predicate
is true exactly for the record-backed episodes. Where it is true, the list shows no
`N samples`, no score, and no trend word.

Alternatives:

| Option | For | Against | Choice |
|---|---|---|---|
| Structural predicate (chosen) | No API change, one owner, one small PR. A new site-detector kind, or any later record-backed source, is right without a frontend change | Depends on the backend keeping `sample_count 0` for "no samples". Both writers do, and the meaning is natural | **yes** |
| A list of detector ids in the frontend | Explicit | A copy of `registry.py` in TypeScript; the next kind shows `0 samples` again until someone remembers | no |
| A new API field (`kind`, or `peak_score: null`) | The honest contract in the long run | Backend task + OpenAPI regeneration + frontend task, two owners, two PRs, for a prod bug the frontend can fix alone. `peak_score: null` also changes the type every reader depends on | not now; see §5 |

### D2. The summary line of a site-detector episode

For an episode where `hasNoSamples` is true and that is not a drift episode:

- no sample count, no score chip (D1);
- the label reads `<Channel> sensor check` instead of `<Channel> anomaly`;
- the trend word is not shown (it would say `steady`, a placeholder);
- the detector id stays, as today.

The drift row keeps its label `<Channel> drift`; it only loses the placeholder
`steady`, because the same predicate governs it. Span, duration, the Zoom button,
the setpoint line and the explanation line are unchanged for every kind.

### D3. The expanded body: a `DetectorEpisodeCard`

A new component, drawn by `EpisodeTable` where `DriftAlertCard` is drawn for drift,
when `hasNoSamples` is true and the episode is not a drift episode. It shows only
what the response already carries:

- the detector (a readable name for the four known ids, plus the id itself);
- the channels: `affected_sensors` (the row's `channels`, `anomaly_episode_service.py:672`, `:696`);
- onset, end and duration (`start_ts`, `end_ts`, `duration_seconds`);
- why it fired: the backend `headline` as given, one fixed sentence per detector kind
  that says what the check compares (no threshold, no number), a neutral sentence for
  an unknown id, and the likely cause when `explanation_status` is `explained`;
- one line that says this kind of alert has no per-reading score.

Trade-off: the per-kind sentence is UI copy that describes a detector owned by
ml-engineer. It is kept to what the detector class docstrings say
(`pair_checks.py:308`, `:335`, `:352`; `stuck_tolerant.py:1-7`) and holds no
threshold, so it cannot drift on a tuning change. A new kind falls back to the
neutral sentence until copy is added.

Rejected: reuse `DriftAlertCard` (its text and link are about Drift Watch); fetch
`GET /api/greenhouses/{id}/detectors/episodes` for richer evidence (a second request
per expand and a join the page does not have; not "minimal").

### D4. CSV export

`buildExportRows` (`EpisodeTable.tsx:81-95`) writes `samples` and `peak_score` as
they come, so the export says `0` and `0` for these rows. For an episode where
`hasNoSamples` is true both cells are written empty. Same class of defect, same
predicate, two cells.

### D5. No backend task

Nothing the fix needs is missing from the response. The goal allowed a backend task
"only if the API must expose a field"; it need not.

## 4. Scope and gate

One task, `UI-DET-1`, frontend-engineer, `web/features/anomalies/` only, based on
`origin/main`. Unit tests with vitest; no e2e test (CI-only suite, and the change is
covered at component level). Merge: verifier PASS, code review, CI green on the PR,
then **Eugene confirms the merge**. The merge into `main` deploys the web service.

## 5. Open points (reported, not solved here)

1. `_site_detector_episode_dict` sets `fault_type` and `is_ongoing`
   (`anomaly_episode_service.py:678-679`), but `AnomalyEpisodeSummary` declares
   neither, so the response does not carry them. The card therefore cannot say
   "ongoing". If Eugene wants that, it is a backend task (schema field + OpenAPI
   regeneration) and a small frontend follow-up.
2. The longer-term contract (`peak_score` nullable, or an explicit `kind`) from D1.
   Worth doing when the next record-backed source is added, not for this fix.
3. Evidence per episode (the residual, the tolerance) lives in
   `site_detector_episodes` and is not in this feed. A richer "why" needs a decision
   on which endpoint serves it.
4. The architect ran nothing and did not read `origin/main` itself (§0).
