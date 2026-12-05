# ADR-015: A default-band breach is a finding, not an anomaly

**Status:** Accepted
**Date:** 2026-12-05 (decision taken 2026-11-15)
**Scope:** Band-breach promotion on every scoring path.
**Related:** `src/models/scoring/precedence.py`, `src/api/services/comprehensive_pipeline.py`,
`tests/api/test_band_breach_default_profile.py`, ADR-014 §1 row 7 and B7.

## Decision

A breach of the default tomato band profile on a greenhouse with no saved operational overrides stays in
`scada_anomalies` but does not raise an anomaly.

## Context

- A greenhouse with no saved overrides is scored against the default tomato band profile. A summer
  afternoon above that profile is normal weather, not a fault.
- The decision was taken on 2026-11-15 on the user's behalf and listed for review in
  `docs/handoff/handover-2026-11-15.md` §3 item 1 ("not pinned by a test; no ADR written"). The pin test was
  added later (`tests/api/test_band_breach_default_profile.py`: noon, empty `get_raw_overrides`, temperature
  about 1.4 °C above the tomato day maximum → `TEMP_BAND_HIGH` on `scada_anomalies`, `is_anomaly` false,
  `fault_type` null). This ADR is the missing record.
- **B7 finding (#183).** With default bands, the band rule as an upload stage gives a median of 113 upload
  episodes per clean week (p90 136.8, 43 clean weeks of the tenant year). The upload budget is median ≤ 1,
  p90 ≤ 3 (ADR-014 §8). Recall could not be measured because clean hits occur in every span. The upload band
  stage stays off (`LEGACY_BAND_RULE_ENABLED["batch"] = False`, `src/config.py:2740-2744`).

## Implementation

- `band_promotion` (`src/models/scoring/precedence.py:408-437`) returns a profile only if all hold
  (`:427-434`): trusted band findings exist, `overrides_configured`, physics did not suppress, no rule
  fired, and the window is not already an anomaly. Otherwise it returns `None`. The first finding's
  `anomaly_type` picks the profile through `BAND_TYPE_TO_VOTE` (`:435-437`).
- `VoteKind.BAND` rows are not ranked; a band breach labels a window only through `band_promotion`
  (`precedence.py:62-70`).
- The caller sets `overrides_configured` from a non-empty raw override for the greenhouse
  (`comprehensive_pipeline.py:953-959`, `get_raw_overrides(customer_id, greenhouse_id)`), appends each band
  finding to `scada_anomalies` before any promotion (`:976-982`), and promotes only on a returned profile
  (`:1397-1419`). The live rules-only tick uses the same function (`_rules_only_result`, `:1702`).

## Consequences

- No band alerts for a greenhouse until its operator saves overrides. A real out-of-band climate on such a
  greenhouse is visible only as a `scada_anomalies` finding, not as an anomaly or alert.
- Band is the last resort even with overrides: any rule, physics suppression or earlier anomaly wins.
- The flag is per greenhouse and binary: any saved top-level override key (`operational_config_store.py:94-102`) enables promotion for every band.

## How to revisit

The path forward is per-greenhouse band overrides: when greenhouses save their own bands, promotion applies
to them with no code change. Re-measure the upload band stage (#183 method, episodes per clean week) on a
greenhouse with saved overrides before turning `LEGACY_BAND_RULE_ENABLED["batch"]` on. Revisit this ADR if
a crop-specific default profile replaces the tomato one, or if `overrides_configured` should become
per-channel.
