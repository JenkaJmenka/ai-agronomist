# F1 golden evidence packs (ADR-018 §4.1, §11 F1-d)

Each `*.json` file is the exact output of `EvidencePack.to_json()` (sorted keys, no whitespace, no trailing
newline) for a pack that `build_f1_evidence` built from one seed in `tests/api/llm/test_f1_golden_packs.py`
(tenant `tenant_acme_77`, greenhouse `gh_north_42`, onset 2026-12-01 10:00 UTC, `LLM_MAX_SERIES_LEN=8`, a fresh
SQLite schema per seed). `test_golden_packs_are_reproducible` rebuilds each one and compares it byte for byte;
`test_golden_packs_pass_guard` runs `check_egress` on each.

- `upload_rule_incident.json`: built from `_upload_rule_incident()`: an upload rule episode (`statistical` +
  `stuck_fault` on `air_temp`, `rh`, severity `high`, peak score 0.81), inventory `air_temp`, `rh`,
  `outside_temp` (weather) measured and `vent_position` placeholder, 4 h of readings, day/night setpoints, and
  an `Incident` (`ventilation_failure`) inside the span that becomes `baseline_hypothesis`. The Incident's
  details carry `pattern_type`, `fault_type`, `rule_votes` and `affected_sensors` next to free text
  (`reasoning`, `evidence`); the pack's baseline evidence holds only the four template strings
  (`Rule-based pattern: …`, `Rule-based fault type: …`, `Rule … fired on: …`, `Affected sensors: …`) and none
  of the free text (ADR-031 §6). Its two rule hits have `channel: null` (two-channel episode).

In every pack each rule hit has `rule_id` equal to its `detector_id` (no per-rule id is persisted), and each
window's `baseline` and `episode` carry `span_minutes` (ADR-031 §5, §6). Each baseline window is at least 6 h
long (`span_minutes` 360.0 for these short episodes), also when the seed's readings start later (ADR-039 §2).
- `rules_only_no_model.json`: built from `_rules_only_no_model()`: an upload `stuck_fault` episode on `rh` with
  no LSTM score (`lstm.skip_reason = "no_model"`), no `Incident`, no operational config.
- `live_episode.json`: built from `_live_episode()`: a live episode as `LiveEpisodeSink` writes it (uuid4-hex id,
  severity `unclassified`, ongoing, 45 min), inventory `air_temp`, `co2` and `outside_temp` (weather) measured.

Regenerate only after an intended builder change, then review the diff:
`F1D_GOLDEN_REGEN=1 scripts/agents/venv-python.sh -m pytest tests/api/llm/test_f1_golden_packs.py`
(that run writes the files and always fails; re-run without the variable to compare).

`f1_harness.py` is the shared end-to-end harness of the F1-d tests (episode -> `enqueue_explanations` ->
`handle_llm_explain` -> `build_f1_evidence` -> `LlmGateway` -> recording fake provider).
