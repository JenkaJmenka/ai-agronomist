# ADR-061 §6: tests the stuck_tolerant limit-rest and minimum-duration changes could pin (SN-1)

Date: 2026-12-14. Base commit: `50822bc` (= `origin/main`). Searched by commands in the worktree `.claude/worktrees/SN-1`. The only test file edited is `tests/api/test_site_detection_agreement.py` (STEP 1). No source file was edited.

## The two changes (ADR-061 §3 D1 and §4 D2)

- **(A) SN-2**: for a binding of inventory quantity `relative_humidity` (unit %) or `humidity_deficit`, a flat window whose median lies within `dwell_width` of 100 (or 0) is no longer flagged, with or without a light channel or a stored config.
- **(B) SN-4**: for a binding of one of these two quantities, a flagged run becomes an episode only once it has lasted 4 h from its onset; a shorter run is never reported and an ongoing run is reported by the first detector run after it reaches 4 h; onset and end do not move.

A test **pins A** when it expects an episode on a binding of one of the two quantities whose flat level is 100 % (or a deficit of 0), or compares the params or the context signature of such a binding built with a site context. A test **pins B** when, on a binding of one of the two quantities built with a site context, it expects an episode shorter than 4 h, expects an episode to exist less than 4 h after its flat run begins, or compares detected minus onset.

The quantity of a binding reaches `stuck_tolerant` only through `SiteContext.bindings` (`_limit_rest_spec` and `context_signature` return None without a context). A test that calibrates and detects without a context therefore cannot see A or B.

## STEP 0 (on the base, before any edit)

```
$ grep -c 'heating_rest' src/models/site_detection/stuck_tolerant.py
22
$ grep -cE 'SITE_LIMIT_REST_WITHOUT_EXPLANATION|SITE_STUCK_MIN_DURATION_HOURS' src/config.py
0
$ grep -cF 'FAULT_WEEK_START + DAY + 5 * HOUR,' tests/api/test_site_detection_agreement.py
1
$ test -e docs/coverage/adr-061-stuck-tolerant-pins.md; echo $?
1
$ scripts/agents/venv-python.sh -m pytest tests/api/test_site_detection_agreement.py tests/api/test_site_detection_invariance.py -q -p no:randomly
================== 12 passed, 1 warning in 213.97s (0:03:33) ===================
```

## STEP 1: the first timer cut

`tests/api/test_site_detection_agreement.py`, first entry of `TIMER_CUTS`:

```
-    FAULT_WEEK_START + DAY + 5 * HOUR,  # inside the humidity freeze
+    FAULT_WEEK_START + DAY + 7 * HOUR,  # 5 h into the 8 h humidity freeze: an air-moisture episode is reported after 4 h (ADR-061 D2)
```

`RH_FREEZE` runs from `FAULT_WEEK_START + DAY + 2 * HOUR` to `+ 10 * HOUR`. The new cut lies 5 h after the freeze starts and 3 h before it ends, so after start + 4 h and before the end. The first tick still ends inside the freeze, and the assertion that an ongoing fault at a cut is extended and not duplicated (`any(e.ongoing for e in after_tick[0])`, :476) still tests the same thing. Under B the old cut (3 h into the freeze) would leave no ongoing humidity episode after tick 0.

Same pytest command after the edit: `================== 12 passed, 1 warning in 218.37s (0:03:38) ===================`.

## STEP 2: the four commands and every hit

Each line gives file:line, the matched text, the verdict and the reason. The hit counts were taken on the branch after STEP 1. The new comment matches none of the four patterns, so the counts are the same as on the base. The four counts total 555 (a 86, b 205, c 157, d 107).

"Files that run the real detector" here means files whose tests run the real `StuckTolerantDetector` (directly, through `run_site_detectors`, the upload path or the timer). It also counts the product-harness modules those tests drive (`conftest.py`, `product_faults.py`, `site_run_detector.py`, `run_*`) and `tests/models/test_site_detection_pair_context.py`, which constructs the class. For `tests/api/test_site_detection_alerts.py`, only `test_no_rows_written_while_every_switch_is_false` (from :404) runs the real registry. Its other tests seed rows or use `FakeDetector`, and each hit says which applies.

A hit that would fail under both changes is marked `pins A and B`.

### Corrections to the architect's reading (ADR-061 §6 table)

- `tests/models/test_site_detection_stuck_context.py`: confirmed. A is pinned by `:189`, `:202`, `:249`, `:261`, `:289`, `:325` and `:348`. Of these, `:289`, `:325` and `:348` also pin B, because they compare params or a signature of a relative_humidity binding built with a context. **Not in the table:** `test_unknown_unit_or_quantity_gets_no_limit_rule` (`:233`, asserts at `:244`-`:245`) pins **B**. It builds (`relative_humidity`, unit `''`) with a site context and expects params equal to the no-context ones and no `site_context_signature`. D2 as ADR-061 §4 words it keys `min_duration_hours` by quantity alone, without the unit rule of D1. The file is ml-engineer's and is changed by SN-2 / SN-4. The autouse fixture those tasks add (it empties the new tuple and the duration table) covers this test too, so this is not an "other" pin. SN-4 must still decide whether D2 follows D1's unit rule.
- `tests/models/test_site_detection_stuck_heating.py:313-318`: confirmed. It pins A and B, and SN-2 / SN-4 handle it.
- `tests/api/test_site_detection_runner_context.py:593-595`: confirmed, does not pin.
- `tests/api/test_site_detection_agreement.py:396` with `:476`: confirmed, pins B. Fixed by STEP 1.
- The 8 h freezes of the agreement and invariance tests, the 8 h freeze of `test_site_detection_alerts.py` and the 8 h and 24 h holds of the product harness (`tests/research/product/product_faults.py:69` `HOLD_HOURS = (8, 24)`, `tests/research/injection/faults.py` `humidity_stuck` 8 h / 24 h): confirmed, do not pin B. All are longer than 4 h, and their levels are not at a limit (STEP 3).

### (a) `grep -rnE 'limit_rest|saturation' tests/ --include=*.py` — 86 hits

In files that run the real detector (or are part of the harness that runs it, or construct it): 34 hits, each below.

- `tests/research/product/run_real_data_recheck.py:33` `booleans (''regime'', ''seasonal'', ''limit_rest'', ''heating_rest'' in` — **does not pin**: module docstring
- `tests/research/product/test_real_data_recheck.py:196` `"limit_rest": {"level": 100.0, "dark_level": 5.0}})} for arm in arms}` — **does not pin**: _synthetic_arms: params_facts over a hand-made params dict; pure function
- `tests/research/product/test_real_data_recheck.py:233` `assert (b["params_has_regime"], b["params_has_seasonal"], b["params_has_limit_rest"]) == (True, True, True)` — **does not pin**: _synthetic_arms: params_facts over a hand-made params dict; pure function
- `tests/research/product/test_real_data_recheck.py:532` `with_rule = rr.params_facts({"limit_rest": {"level": 1.0}, "heating_rest": {"air": "temperature", "margin": 0.4}})` — **does not pin**: params_facts over hand-made params dicts; pure function
- `tests/research/product/test_real_data_recheck.py:533` `without = rr.params_facts({"limit_rest": {"level": 1.0}})` — **does not pin**: params_facts over hand-made params dicts; pure function
- `tests/research/product/test_real_data_recheck.py:537` `assert set(with_rule) == {"params_has_regime", "params_has_seasonal", "params_has_limit_rest",` — **does not pin**: params_facts over hand-made params dicts; pure function
- `tests/research/product/test_real_data_recheck.py:545` `assert keys[keys.index("params_has_limit_rest") + 1] == "params_has_heating_rest"` — **does not pin**: params_facts over hand-made params dicts; pure function
- `tests/api/test_site_detection_runner_context.py:593` `assert stuck.params["limit_rest"]["light"]["channel"] == "sun"` — **does not pin**: `limit_rest.light.channel == 'sun'`: A keeps the light part (ADR-061 §3, first bullet)
- `tests/api/test_site_detection_runner_context.py:594` `assert "dark_level" in stuck.params["limit_rest"]["light"]` — **does not pin**: `dark_level` in the light part: A keeps it; :595 (a signature exists) still holds, the signature only gains content
- `tests/models/test_site_detection_stuck_heating.py:314` `expected = site_context.context_signature({"limit_rest": light_only})` — **pins A and B**: pins, handled by SN-2 / SN-4: test_signature_unchanged_for_other_bindings_and_set_for_pipes builds the expected signature of a relative_humidity binding with a site context from `{'limit_rest': {level, side, light}}` (:313-:318); A adds `always: true` to that block and B adds `min_duration_hours` to the digest
- `tests/models/test_site_detection_stuck_heating.py:331` `def test_saturation_rule_unchanged_with_heating_bindings_present():` — **does not pin**: test_saturation_rule_unchanged_with_heating_bindings_present: `crowded == plain` for the same RH binding with the same light channel; A and B add the same keys to both, and `limit_rest` is still in plain
- `tests/models/test_site_detection_stuck_heating.py:334` `assert "limit_rest" in plain` — **does not pin**: same test as :331
- `tests/models/test_site_detection_stuck_context.py:3` `A flat rest at saturation (relative humidity 100 %, humidity deficit 0) is` — **does not pin**: module docstring
- `tests/models/test_site_detection_stuck_context.py:132` `# A night rest at saturation: 20:00 on TEST_DAY to 05:00 the next day.` — **does not pin**: comment defining NIGHT
- `tests/models/test_site_detection_stuck_context.py:151` `for key in ("limit_rest", "seasonal", "site_context_signature", "pooled_usable"):` — **does not pin**: test_no_context_is_todays_behaviour: calibrates and detects without a SiteContext; the quantity is only known from SiteContext.bindings (`_limit_rest_spec` returns None without a context), and ADR-061 §4 keeps params without a context key for key
- `tests/models/test_site_detection_stuck_context.py:168` `def test_night_rest_at_saturation_is_not_flagged_when_light_is_dark():` — **does not pin**: test_night_rest_at_saturation_is_not_flagged_when_light_is_dark: the night rest at 100 stays cleared under A; the flagged twin uses no-context params; the 70 % freeze lasts 9 h (> 4 h); level, side and light stay in limit_rest
- `tests/models/test_site_detection_stuck_context.py:174` `light = params["limit_rest"]["light"]` — **does not pin**: test_night_rest_at_saturation_is_not_flagged_when_light_is_dark: the night rest at 100 stays cleared under A; the flagged twin uses no-context params; the 70 % freeze lasts 9 h (> 4 h); level, side and light stay in limit_rest
- `tests/models/test_site_detection_stuck_context.py:176` `assert params["limit_rest"]["level"] == 100.0 and params["limit_rest"]["side"] == "upper"` — **does not pin**: test_night_rest_at_saturation_is_not_flagged_when_light_is_dark: the night rest at 100 stays cleared under A; the flagged twin uses no-context params; the 70 % freeze lasts 9 h (> 4 h); level, side and light stay in limit_rest
- `tests/models/test_site_detection_stuck_context.py:182` `assert "limit_rest" not in plain` — **does not pin**: test_night_rest_at_saturation_is_not_flagged_when_light_is_dark: the night rest at 100 stays cleared under A; the flagged twin uses no-context params; the 70 % freeze lasts 9 h (> 4 h); level, side and light stay in limit_rest
- `tests/models/test_site_detection_stuck_context.py:184` `# A freeze at a level that is not saturation, same hours, same params: flagged.` — **does not pin**: test_night_rest_at_saturation_is_not_flagged_when_light_is_dark: the night rest at 100 stays cleared under A; the flagged twin uses no-context params; the 70 % freeze lasts 9 h (> 4 h); level, side and light stay in limit_rest
- `tests/models/test_site_detection_stuck_context.py:189` `def test_day_rest_at_saturation_in_light_is_flagged():` — **pins A**: pins, handled by SN-2 / SN-4: test_day_rest_at_saturation_in_light_is_flagged expects an episode (:198) for an 8 h day rest at 100 % of a relative_humidity binding calibrated with a site context; A clears it
- `tests/models/test_site_detection_stuck_context.py:197` `assert "light" in with_context["limit_rest"]` — **pins A**: pins, handled by SN-2 / SN-4: test_day_rest_at_saturation_in_light_is_flagged expects an episode (:198) for an 8 h day rest at 100 % of a relative_humidity binding calibrated with a site context; A clears it
- `tests/models/test_site_detection_stuck_context.py:226` `assert params["limit_rest"]["level"] == 0.0 and params["limit_rest"]["side"] == "lower"` — **does not pin**: test_humidity_deficit_rest_at_zero_is_explained_too: with a context it expects no episode (still none under A); the flagged twin uses no-context params; the rest lasts 9 h
- `tests/models/test_site_detection_stuck_context.py:243` `assert "limit_rest" not in params` — **pins B**: pins, handled by SN-2 / SN-4: test_unknown_unit_or_quantity_gets_no_limit_rule builds (relative_humidity, unit '') with a site context and expects no `site_context_signature` and params equal to the no-context ones (:244-:245). A does not apply (the unit rule is unchanged), but B as ADR-061 §4 words it keys `min_duration_hours` by quantity alone, so params gain it. Not in the ADR §6 table
- `tests/models/test_site_detection_stuck_context.py:253` `assert "light" in params["limit_rest"]` — **pins A**: pins, handled by SN-2 / SN-4: test_missing_light_column_at_detection_explains_nothing expects an episode (:254, :256) for a 9 h night rest at 100 % with context params when the light column is missing or NaN; A clears it
- `tests/models/test_site_detection_stuck_context.py:261` `def test_setpoint_band_that_reaches_saturation_explains_the_rest():` — **pins A**: pins, handled by SN-2 / SN-4: test_setpoint_band_that_reaches_saturation_explains_the_rest: with a context, the band that ends at 80 must give no limit_rest (:278) and a flagged rest at 100 (:279), the malformed band a flagged rest (:286); A writes the block always and clears both rests (:271, :272, :284, :285 themselves still hold: the setpoint part is unchanged)
- `tests/models/test_site_detection_stuck_context.py:271` `assert params["limit_rest"]["setpoint"] == {"day_reaches": True, "night_reaches": True, "day_window": window}` — **pins A**: pins, handled by SN-2 / SN-4: test_setpoint_band_that_reaches_saturation_explains_the_rest: with a context, the band that ends at 80 must give no limit_rest (:278) and a flagged rest at 100 (:279), the malformed band a flagged rest (:286); A writes the block always and clears both rests (:271, :272, :284, :285 themselves still hold: the setpoint part is unchanged)
- `tests/models/test_site_detection_stuck_context.py:272` `assert "light" not in params["limit_rest"]` — **pins A**: pins, handled by SN-2 / SN-4: test_setpoint_band_that_reaches_saturation_explains_the_rest: with a context, the band that ends at 80 must give no limit_rest (:278) and a flagged rest at 100 (:279), the malformed band a flagged rest (:286); A writes the block always and clears both rests (:271, :272, :284, :285 themselves still hold: the setpoint part is unchanged)
- `tests/models/test_site_detection_stuck_context.py:278` `assert "limit_rest" not in params` — **pins A**: pins, handled by SN-2 / SN-4: test_setpoint_band_that_reaches_saturation_explains_the_rest: with a context, the band that ends at 80 must give no limit_rest (:278) and a flagged rest at 100 (:279), the malformed band a flagged rest (:286); A writes the block always and clears both rests (:271, :272, :284, :285 themselves still hold: the setpoint part is unchanged)
- `tests/models/test_site_detection_stuck_context.py:281` `# A night band that is present but malformed does not reach saturation.` — **pins A**: pins, handled by SN-2 / SN-4: test_setpoint_band_that_reaches_saturation_explains_the_rest: with a context, the band that ends at 80 must give no limit_rest (:278) and a flagged rest at 100 (:279), the malformed band a flagged rest (:286); A writes the block always and clears both rests (:271, :272, :284, :285 themselves still hold: the setpoint part is unchanged)
- `tests/models/test_site_detection_stuck_context.py:284` `assert params["limit_rest"]["setpoint"]["day_reaches"] is True` — **pins A**: pins, handled by SN-2 / SN-4: test_setpoint_band_that_reaches_saturation_explains_the_rest: with a context, the band that ends at 80 must give no limit_rest (:278) and a flagged rest at 100 (:279), the malformed band a flagged rest (:286); A writes the block always and clears both rests (:271, :272, :284, :285 themselves still hold: the setpoint part is unchanged)
- `tests/models/test_site_detection_stuck_context.py:285` `assert params["limit_rest"]["setpoint"]["night_reaches"] is False` — **pins A**: pins, handled by SN-2 / SN-4: test_setpoint_band_that_reaches_saturation_explains_the_rest: with a context, the band that ends at 80 must give no limit_rest (:278) and a flagged rest at 100 (:279), the malformed band a flagged rest (:286); A writes the block always and clears both rests (:271, :272, :284, :285 themselves still hold: the setpoint part is unchanged)
- `tests/models/test_site_detection_stuck_context.py:301` `for key in ("seasonal", "pooled_usable", "site_context_signature", "limit_rest"):` — **pins A and B**: pins, handled by SN-2 / SN-4: test_season_map_does_not_change_stuck_tolerant: a relative_humidity binding with a site context must give params equal to the no-context ones (:297-:300) and no limit_rest / site_context_signature (:301-:302); A adds limit_rest, B adds min_duration_hours
- `tests/models/test_site_detection_stuck_context.py:394` `assert params["limit_rest"]["setpoint"]["night_reaches"] is False` — **does not pin**: test_context_params_and_evidence_are_json_values: night_reaches stays False; the 70 % freeze lasts 9 h (> 4 h); params stay JSON values

In files that never run the real detector: 52 hits in 16 files; none pins.

- `tests/monitoring/test_prometheus_coverage.py` (1 hits): metric pattern names; no site detection
- `tests/research/product/real_data_check.py` (1 hits): table readers, measures, rule classifiers and report text of REAL-1; runs no detector itself (run_real_data_check.py does the one upload)
- `tests/research/product/real_data_recheck.py` (5 hits): pure functions of the recheck (params_facts, compare, reasons); no detector
- `tests/fixtures/test_native_fixtures.py` (1 hits): content of native fixtures; no site detection
- `tests/api/test_label_integrity.py` (1 hits): label scoring (TestScoreDesaturation); no site detection
- `tests/api/test_anomaly_type_fault_mapping.py` (1 hits): anomaly type -> fault type enum (HUMIDITY_SATURATION_RISK); no site detection
- `tests/unit/test_scada_detectors.py` (2 hits): SCADA detectors of the older pipeline; no site detection
- `tests/unit/test_setpoint_scada_detector.py` (2 hits): SCADA setpoint detector of the older pipeline; no site detection
- `tests/models/test_root_cause_reasoning_scale.py` (2 hits): root-cause reasoning of the older pipeline; no site detection
- `tests/models/test_root_cause_and_recommendations.py` (3 hits): root-cause analyzer of the older pipeline; no site detection
- `tests/models/test_psychrometric_table9.py` (2 hits): psychrometric functions; no site detection
- `tests/models/test_psychrometric_validator.py` (10 hits): psychrometric functions; no site detection
- `tests/models/test_psychrometric_hd_fix.py` (3 hits): psychrometric functions; no site detection
- `tests/models/test_pattern_detector.py` (13 hits): PatternDetector saturation score; no site detection
- `tests/models/test_fault_classifier.py` (3 hits): fault classifier of the older pipeline; no site detection
- `tests/live/test_derived.py` (2 hits): live VPD derivation (saturation vapour pressure); no site detection

### (b) `grep -rnE 'StuckTolerantDetector|stuck_tolerant' tests/ --include=*.py` — 205 hits

In files that run the real detector (or are part of the harness that runs it, or construct it): 86 hits, each below.

- `tests/research/product/run_product_stuck.py:1` `"""''stuck_tolerant'' on the RR-1 harness through the product path (ADR-030 §9.2, §6; PR-12).` — **does not pin**: module docstring
- `tests/research/product/run_product_stuck.py:8` `One ''SiteRunDetector(["stuck_tolerant"])'' is prepared once on the clean` — **does not pin**: module docstring
- `tests/research/product/run_product_stuck.py:16` `scratch ''site_detectors'' rows of ''stuck_tolerant'').` — **does not pin**: module docstring
- `tests/research/product/run_product_stuck.py:299` `"# stuck_tolerant on the RR-1 harness through the product path (PR-12)",` — **does not pin**: Markdown text
- `tests/research/product/run_product_stuck.py:310` `"the whole year. One alert per 'site_detector_episodes' row of 'stuck_tolerant' (any mode).",` — **does not pin**: Markdown text
- `tests/research/product/run_product_stuck.py:316` `"## Bindings of stuck_tolerant (scratch inventory)",` — **does not pin**: Markdown text
- `tests/research/product/run_product_stuck.py:334` `lines += ["", "## Budget of stuck_tolerant on the clean run (episodes per week)", "",` — **does not pin**: Markdown text
- `tests/research/product/product_faults.py:10` `* channels: every channel bound by a ''stuck_tolerant'' row of` — **does not pin**: docstring: channel_stuck goes on the channels of the stuck_tolerant rows minus RR-1's temperature and humidity; its holds are 8 h and 24 h (:69 HOLD_HOURS), more than 4 h
- `tests/research/product/product_faults.py:113` `"""Channels of the ''stuck_tolerant'' rows of ''site_detectors'' (a row's ''channels'' JSON)."""` — **does not pin**: reads the channels of the stuck_tolerant rows; asserts nothing
- `tests/research/product/product_faults.py:116` `if row.get("detector_id") != "stuck_tolerant":` — **does not pin**: same as :113
- `tests/research/product/test_real_data_check.py:60` `SiteDetectorEpisode(**common, detector_id="stuck_tolerant", binding_key="humidity",` — **does not pin**: test_site_episodes_lists_exactly_the_two_detector_ids: reads back rows it inserts by hand (onset, detected and end are stored values, not detector output)
- `tests/research/product/test_real_data_check.py:80` `assert [r["detector_id"] for r in rows] == ["pair_air_canopy", "stuck_tolerant"]` — **does not pin**: test_site_episodes_lists_exactly_the_two_detector_ids: reads back rows it inserts by hand (onset, detected and end are stored values, not detector output)
- `tests/research/product/test_real_data_check.py:83` `"detector_id": "stuck_tolerant", "binding_key": "humidity", "channel": "humidity", "channels": ["humidity"],` — **does not pin**: test_site_episodes_lists_exactly_the_two_detector_ids: reads back rows it inserts by hand (onset, detected and end are stored values, not detector output)
- `tests/research/product/test_real_data_check.py:234` `reason = rdc.classify_pair({**_pair_base(), "air_flat": True, "overlaps_stuck_tolerant": True}, "°C")[2]` — **does not pin**: classify_pair on a hand-made measure dict
- `tests/research/product/test_real_data_check.py:315` `("stuck_tolerant", "alert", 0, 0, 0, 0), ("stuck_tolerant", "shadow", 1, 1, 0, 2),` — **does not pin**: report / Markdown built from hand-made episode dicts; no detector
- `tests/research/product/test_real_data_check.py:322` `assert "| stuck_tolerant | shadow | 1 | 1 | 0 | 2 |" in lines` — **does not pin**: report / Markdown built from hand-made episode dicts; no detector
- `tests/research/product/test_real_data_check.py:337` `ep_lines = [ln for ln in lines if ln.startswith("| stuck_tolerant | humidity |")]` — **does not pin**: report / Markdown built from hand-made episode dicts; no detector
- `tests/research/product/run_real_data_recheck.py:15` `that the stuck_tolerant losses without a stored config are attributed` — **does not pin**: module docstring
- `tests/research/product/site_run_detector.py:105` `STUCK_DETECTOR_ID = "stuck_tolerant"` — **does not pin**: detector id constant
- `tests/research/product/test_real_data_recheck.py:258` `assert md.index("| before | stuck_tolerant | shadow | 2 |") < md.index("| no_config | stuck_tolerant | shadow |")` — **does not pin**: Markdown order of a report built from hand-made arms
- `tests/research/product/test_real_data_recheck.py:461` `"light rule or heating-rest rule of stuck_tolerant (no baseline recheck named)")` — **does not pin**: reason strings of the recheck attribution; pure function (SN-3 adds the new rules here, ADR-061 §6)
- `tests/research/product/test_real_data_recheck.py:478` `assert rr.REASON_HEATING_REST == "heating-rest rule of stuck_tolerant (ADR-055 section 4)"` — **does not pin**: reason strings of the recheck attribution; pure function (SN-3 adds the new rules here, ADR-061 §6)
- `tests/research/product/test_real_data_recheck.py:511` `"UNEXPECTED: stuck_tolerant lost without a stored config since the baseline recheck, on a binding without "` — **does not pin**: reason strings of the recheck attribution; pure function (SN-3 adds the new rules here, ADR-061 §6)
- `tests/research/product/test_site_run_detector.py:24` `from src.models.site_detection.stuck_tolerant import StuckTolerantDetector` — **does not pin**: import for the calibrate spy
- `tests/research/product/test_site_run_detector.py:48` `real_stuck_cal = StuckTolerantDetector.calibrate` — **does not pin**: the spy keeps the real calibrate
- `tests/research/product/test_site_run_detector.py:80` `mp.setattr(StuckTolerantDetector, "calibrate", stuck_cal_spy)` — **does not pin**: installs the calibrate spy
- `tests/research/product/test_site_run_detector.py:97` `det = srd.SiteRunDetector(("stuck_tolerant",))` — **does not pin**: the run fixture; the fault it injects is a 24 h freeze of the pipe channel (not one of the two quantities)
- `tests/research/product/test_site_run_detector.py:164` `assert all(a.detector == "stuck_tolerant" for a in run.fault_alerts)` — **does not pin**: all fault alerts come from stuck_tolerant; the only injected fault is the pipe freeze
- `tests/research/product/test_site_run_detector.py:174` `assert explicit, "calibrate_site_detectors did not calibrate stuck_tolerant"` — **does not pin**: the calibration spy saw a stuck_tolerant calibration; A and B keep calibration
- `tests/research/product/test_site_run_detector.py:189` `stuck_rows = [r for r in run.rows_after_prepare if r["detector_id"] == "stuck_tolerant"]` — **does not pin**: stuck rows: calibrated_from/to, clean_weeks_used and params['weeks']; A and B only add params keys
- `tests/research/product/test_site_run_detector.py:279` `det = srd.SiteRunDetector(("stuck_tolerant",))` — **does not pin**: bindings report: forbidden keys and {min_hours, tolerance_factor, dwell_values_count}; the report filters params through _REPORTABLE_PARAMS, so new keys never reach it
- `tests/research/product/run_heating_rest_losses.py:16` `stuck_tolerant heating-pipe bindings are kept in memory and the binding's` — **does not pin**: docstring; the run needs the tenant file (exit 3 without it) and reads pipe bindings only
- `tests/research/product/run_heating_rest_losses.py:21` `3. per binding, read-only, with stuck_tolerant's own functions: the finite` — **does not pin**: docstring; pipe bindings only
- `tests/research/product/run_heating_rest_losses.py:42` `from src.models.site_detection import stuck_tolerant as st` — **does not pin**: import of the module's helpers for pipe bindings
- `tests/research/product/run_heating_rest_losses.py:62` `"the heating_rest block's air, setpoint and outdoor channels; the explanation is stuck_tolerant._heating_explained "` — **does not pin**: report text
- `tests/research/product/run_heating_rest_losses.py:63` `"over stuck_tolerant._finite_series of the pipe channel, with the window start indices of "` — **does not pin**: report text
- `tests/research/product/run_heating_rest_losses.py:64` `"stuck_tolerant._rolling for the binding's min_hours"` — **does not pin**: report text
- `tests/research/product/run_heating_rest_losses.py:129` `"""The run's stuck_tolerant pipe episodes equal the recheck's no_config ones (binding, onset, end)."""` — **does not pin**: pipe episodes against the committed recheck; pipes are not one of the two quantities
- `tests/research/product/run_heating_rest_losses.py:165` `return _blocked("the run's stuck_tolerant pipe episodes differ from the recheck's no_config episodes")` — **does not pin**: same as :129
- `tests/research/product/conftest.py:23` `and ''heating_circuit''), so ''stuck_tolerant'' binds them next to` — **does not pin**: docstring of product_frame(); asserts nothing. The frame's humidity never comes within 1.0 of 100 and it has no deficit column (STEP 3)
- `tests/research/product/test_run_product_stuck.py:45` `assert frozen["test"]["hits"] == 2, "a 24 h hold of the pipe channel must be found by stuck_tolerant"` — **does not pin**: a 24 h hold of the pipe channel (pipe_temperature, not one of the two quantities)
- `tests/research/product/test_run_product_stuck.py:74` `assert "Budget of stuck_tolerant" in md and "Test weeks: median" in md` — **does not pin**: Markdown heading
- `tests/api/test_site_detection_alerts.py:53` `detector: str = "stuck_tolerant",` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:159` `assert row.detector == "stuck_tolerant"` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:161` `assert row.detectors == ["stuck_tolerant"]` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:215` `async def test_fault_type_stuck_for_stuck_tolerant_and_unknown_for_pair(db_session):` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:218` `_site_ep(detector="stuck_tolerant", channel="humidity"),` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:227` `assert by_detector["stuck_tolerant"].fault_type == "stuck_fault"` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:267` `async def test_stuck_tolerant_covered_by_exact_stuck_writes_no_row(db_session, caplog):` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:289` `assert [r.detector for r in await _alert_rows(db_session)] == ["stuck_tolerant"]` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:324` `monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, "stuck_tolerant", True)` — **does not pin**: the runner runs `FakeDetector('stuck_tolerant')`, not the real detector
- `tests/api/test_site_detection_alerts.py:326` `await _runner_run(db_session, [FakeDetector("stuck_tolerant", episodes=at(T_EP))], trigger="timer")` — **does not pin**: the runner runs `FakeDetector('stuck_tolerant')`, not the real detector
- `tests/api/test_site_detection_alerts.py:329` `assert [(r.detector, _utc(r.onset_ts), r.path) for r in rows] == [("stuck_tolerant", T_EP, "live")]` — **does not pin**: the runner runs `FakeDetector('stuck_tolerant')`, not the real detector
- `tests/api/test_site_detection_alerts.py:354` `assert ep["detector"] == "stuck_tolerant"` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:450` `e.detector_id == "stuck_tolerant" and _utc(e.onset_ts) < _FAULT_END for e in episodes` — **does not pin**: test_no_rows_written_while_every_switch_is_false runs the real registry, but its channel is declared with quantity 'humidity' (not relative_humidity / humidity_deficit, so neither A nor B applies) and its freeze lasts 8 h at about 60
- `tests/api/test_site_detection_alerts.py:468` `SiteDetector.detector_id == "stuck_tolerant",` — **does not pin**: test_no_rows_written_while_every_switch_is_false runs the real registry, but its channel is declared with quantity 'humidity' (not relative_humidity / humidity_deficit, so neither A nor B applies) and its freeze lasts 8 h at about 60
- `tests/api/test_site_detection_invariance.py:115` `"""stuck_tolerant episodes on one channel, without the row id."""` — **does not pin**: SiteResult.stuck docstring; the helper feeds the comparison at :232, see there
- `tests/api/test_site_detection_invariance.py:200` `"""The full site binds stuck_tolerant on the four indoor channels and finds both faults."""` — **does not pin**: docstring of the precondition: four stuck_tolerant bindings in state shadow; A and B change no state
- `tests/api/test_site_detection_invariance.py:202` `assert full.states[(STUCK, ch)].state == "shadow", f"stuck_tolerant on {ch} is not running"` — **does not pin**: asserts state == 'shadow' per binding; A and B change no state
- `tests/api/test_site_detection_invariance.py:220` `assert full.stuck(KEY_RH), "no stuck_tolerant episode on humidity in the full site"` — **does not pin**: expects a stuck_tolerant episode on humidity: the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/api/test_site_detection_invariance.py:229` `f"stuck_tolerant state/params on {ch} changed when {removed} was removed"` — **does not pin**: state/params of a binding with and without another channel: both sides of the comparison run the same detector on the same binding; A and B change both alike (the new blocks depend only on the binding's own quantity and unit, and this site has no light channel and no stored config)
- `tests/api/test_site_detection_invariance.py:232` `f"stuck_tolerant episodes on {ch} changed when {removed} was removed"` — **does not pin**: episodes of a binding with and without another channel: both sides of the comparison run the same detector on the same binding; A and B change both alike (the new blocks depend only on the binding's own quantity and unit, and this site has no light channel and no stored config)
- `tests/api/test_site_detection_invariance.py:339` `), "control: stuck_tolerant did not find the frozen channel once it had a scorable role"` — **does not pin**: control channel declared air_temperature, not one of the two quantities
- `tests/api/test_site_detection_invariance.py:346` `# Control: a measured co2 channel is bound by stuck_tolerant.` — **does not pin**: comment of the co2 control; co2 is not one of the two quantities
- `tests/api/test_site_detection_runner_context.py:590` `stuck = await _row(db_session, "stuck_tolerant", "rh")` — **does not pin**: reads the stuck_tolerant row of `rh`; see :593-:595
- `tests/api/test_site_detection_agreement.py:7` `registry (''stuck_tolerant'' and the three pair checks) through the real` — **does not pin**: module docstring; asserts nothing
- `tests/api/test_site_detection_agreement.py:87` `STUCK = "stuck_tolerant"` — **does not pin**: detector id constant
- `tests/api/test_site_detection_agreement.py:361` `), "the 8 h humidity freeze was not detected by stuck_tolerant"` — **does not pin**: assert_faults_detected message: the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/models/test_site_detection_stuck_tolerant.py:20` `from src.models.site_detection.stuck_tolerant import StuckTolerantDetector` — **does not pin**: import
- `tests/models/test_site_detection_stuck_tolerant.py:82` `def det() -> StuckTolerantDetector:` — **does not pin**: fixture
- `tests/models/test_site_detection_stuck_tolerant.py:83` `return StuckTolerantDetector()` — **does not pin**: fixture
- `tests/models/test_site_detection_stuck_tolerant.py:115` `assert det.detector_id == "stuck_tolerant"` — **does not pin**: detector id
- `tests/models/test_site_detection_stuck_tolerant.py:369` `accepts = getattr(StuckTolerantDetector, "accepts_site_context", False) is True` — **does not pin**: calibrate signature; A and B keep it
- `tests/models/test_site_detection_stuck_tolerant.py:372` `class_params = inspect.signature(StuckTolerantDetector.calibrate).parameters` — **does not pin**: calibrate signature; A and B keep it
- `tests/models/test_site_detection_stuck_heating.py:1` `"""stuck_tolerant: a heating pipe at rest while heating is not demanded (ADR-055 section 4; task HR-1).` — **does not pin**: module docstring
- `tests/models/test_site_detection_stuck_heating.py:28` `from src.models.site_detection import stuck_tolerant` — **does not pin**: import
- `tests/models/test_site_detection_stuck_heating.py:30` `from src.models.site_detection.stuck_tolerant import StuckTolerantDetector` — **does not pin**: import
- `tests/models/test_site_detection_stuck_heating.py:39` `DET = StuckTolerantDetector()` — **does not pin**: detector instance
- `tests/models/test_site_detection_stuck_heating.py:377` `assert stuck_tolerant._heating_rest_spec(bound, _context(bindings)) is None` — **does not pin**: heating spec of a pipe binding
- `tests/models/test_site_detection_pair_context.py:368` `from src.models.site_detection.stuck_tolerant import StuckTolerantDetector` — **does not pin**: imports StuckTolerantDetector only to read its class attribute `calibrates_per_season`; it never calibrates or detects
- `tests/models/test_site_detection_pair_context.py:372` `for cls in (PsychrometricPairCheck, RedundantPairCheck, StuckTolerantDetector):` — **does not pin**: same as :368
- `tests/models/test_site_detection_stuck_context.py:1` `"""stuck_tolerant with a site context (ADR-048 D5, section 9.2; tasks CTX-3, CTX-6).` — **does not pin**: module docstring
- `tests/models/test_site_detection_stuck_context.py:26` `from src.models.site_detection.stuck_tolerant import StuckTolerantDetector` — **does not pin**: import
- `tests/models/test_site_detection_stuck_context.py:35` `DET = StuckTolerantDetector()` — **does not pin**: detector instance
- `tests/models/test_site_detection_stuck_context.py:155` `assert list(inspect.signature(StuckTolerantDetector.detect).parameters) == ["self", "bound", "frame", "params"]` — **does not pin**: test_no_context_is_todays_behaviour: calibrates and detects without a SiteContext; the quantity is only known from SiteContext.bindings (`_limit_rest_spec` returns None without a context), and ADR-061 §4 keeps params without a context key for key
- `tests/models/test_site_detection_stuck_context.py:289` `def test_season_map_does_not_change_stuck_tolerant():` — **pins A and B**: pins, handled by SN-2 / SN-4: test_season_map_does_not_change_stuck_tolerant: a relative_humidity binding with a site context must give params equal to the no-context ones (:297-:300) and no limit_rest / site_context_signature (:301-:302); A adds limit_rest, B adds min_duration_hours

In files that never run the real detector: 119 hits in 17 files; none pins.

- `tests/research/product/real_data_check.py` (16 hits): table readers, measures, rule classifiers and report text of REAL-1; runs no detector itself (run_real_data_check.py does the one upload)
- `tests/research/product/test_product_faults.py` (13 hits): product fault registry and injection over hand-made site_detectors row dicts; no database, no detector
- `tests/research/product/test_product_stuck_report.py` (1 hits): the committed PR-12 report; no detector
- `tests/research/product/recheck_followup.py` (6 hits): pure functions over committed JSON reports; no detector
- `tests/research/product/heating_rest_losses.py` (7 hits): pure functions over the committed recheck; no detector
- `tests/research/product/test_recheck_followup.py` (3 hits): committed JSON reports; no detector
- `tests/research/product/real_data_recheck.py` (8 hits): pure functions of the recheck (params_facts, compare, reasons); no detector
- `tests/research/product/heating_rest_check.py` (8 hits): pure functions over committed JSON reports; no detector
- `tests/research/product/test_heating_rest_check.py` (5 hits): committed JSON reports; no detector
- `tests/api/test_site_detection_enqueue.py` (8 hits): runner with FakeDetector; upload, timer and declaration paths with `run_site_detectors` replaced by spies or fakes
- `tests/api/test_site_detectors_api.py` (19 hits): read API over hand-inserted site_detectors / site_detector_episodes rows
- `tests/api/llm/test_f1_site_detectors.py` (8 hits): F1 evidence over hand-inserted episode rows; reads registry ids only; no detector runs
- `tests/api/_site_detection_helpers.py` (3 hits): doubles for the runner tests (FakeDetector, hand-seeded episode rows, a `run_site_detectors` spy that writes one row); the real detector never runs
- `tests/models/test_site_detection_contracts.py` (1 hits): contracts helpers (scorable / by_quantity), a fake detector and the registry id order; stuck_tolerant never calibrates or detects
- `tests/models/test_site_detection_kill_switch.py` (5 hits): alerting switch values and the force-off env; no detector runs
- `tests/models/test_site_detection_pair_checks.py` (4 hits): the three pair checks and the registry id order; stuck_tolerant never runs
- `tests/models/test_site_detection_switch.py` (4 hits): alerting switch gate document; no detector runs

### (c) `grep -rnE 'relative_humidity|humidity_deficit' tests/ --include=*.py` — 157 hits

In files that run the real detector (or are part of the harness that runs it, or construct it): 16 hits, each below.

- `tests/research/product/product_faults.py:37` `deficit_offset     humidity_deficit     ''plus_1'', ''plus_2'' (g/m³)` — **does not pin**: deficit_offset is a pair-check fault (run_product_pairs), never scored by stuck_tolerant
- `tests/research/product/product_faults.py:80` `DEFICIT_OFFSET: ("humidity_deficit", (1.0, 2.0)),` — **does not pin**: same as :37
- `tests/api/test_site_detection_runner_context.py:530` `("rh", "indoor_sensor", "relative_humidity", "%", "house"),` — **does not pin**: inventory row of `rh` (relative_humidity, %); the test asserts on params keys only (:590-:599), never on an episode or on params equality
- `tests/api/test_site_detection_agreement.py:14` `- ''humidity''             indoor relative humidity      (indoor_sensor / relative_humidity)` — **does not pin**: docstring channel list; asserts nothing
- `tests/api/test_site_detection_agreement.py:17` `from the two probes above     (indoor_sensor / humidity_deficit)` — **does not pin**: docstring channel list; asserts nothing
- `tests/api/test_site_detection_agreement.py:59` `from src.models.psychrometric_validator import calculate_humidity_deficit` — **does not pin**: import used to build the measured_hd column; its levels are measured in STEP 3 (no 2 h window near 0)
- `tests/api/test_site_detection_agreement.py:123` `hd_true = np.array([calculate_humidity_deficit(float(a), float(b)) for a, b in zip(t_true, rh_true)])` — **does not pin**: builds hd_true for the frame; measured_hd never comes below 0.584 (STEP 3)
- `tests/models/test_site_detection_stuck_tolerant.py:331` `def b(key, role="indoor_sensor", quantity="relative_humidity", status="measured", unit="%"):` — **does not pin**: test_plan_binds_only_scorable_channels compares plan() output only; A and B change neither plan nor Bound
- `tests/models/test_site_detection_stuck_tolerant.py:335` `b("Temperature_Air", quantity="relative_humidity"),` — **does not pin**: same test as :331
- `tests/models/test_site_detection_stuck_heating.py:66` `RH_B = _binding(RH, "indoor_sensor", "relative_humidity", "%")` — **does not pin**: definition of RH_B (relative_humidity, %); the tests that use it are :313-:318 (pins) and :331 (does not pin)
- `tests/models/test_site_detection_pair_context.py:44` `_b(RH, "relative_humidity", unit="%"),` — **does not pin**: relative_humidity binding of the pair-check tests; stuck_tolerant does not run on it in this file
- `tests/models/test_site_detection_pair_context.py:45` `_b(HD, "humidity_deficit", unit="g/m3"),` — **does not pin**: humidity_deficit binding of the pair-check tests; stuck_tolerant does not run on it in this file
- `tests/models/test_site_detection_stuck_context.py:47` `RH_BINDING = _binding(RH, "indoor_sensor", "relative_humidity", "%")` — **does not pin**: definition of RH_BINDING; the tests using it are listed per line
- `tests/models/test_site_detection_stuck_context.py:49` `HD_BINDING = _binding(HD, "indoor_sensor", "humidity_deficit", "g/m³")` — **does not pin**: definition of HD_BINDING; the tests using it are listed per line
- `tests/models/test_site_detection_stuck_context.py:219` `def test_humidity_deficit_rest_at_zero_is_explained_too():` — **does not pin**: test_humidity_deficit_rest_at_zero_is_explained_too: with a context it expects no episode (still none under A); the flagged twin uses no-context params; the rest lasts 9 h
- `tests/models/test_site_detection_stuck_context.py:237` `_binding(RH, "indoor_sensor", "relative_humidity", ""),` — **pins B**: pins, handled by SN-2 / SN-4: test_unknown_unit_or_quantity_gets_no_limit_rule builds (relative_humidity, unit '') with a site context and expects no `site_context_signature` and params equal to the no-context ones (:244-:245). A does not apply (the unit rule is unchanged), but B as ADR-061 §4 words it keys `min_duration_hours` by quantity alone, so params gain it. Not in the ADR §6 table

In files that never run the real detector: 141 hits in 31 files; none pins.

- `tests/vendors/test_channel_roles.py` (4 hits): role / quantity tables; no detector
- `tests/vendors/test_channel_vocabulary.py` (1 hits): vocabulary row validation; no detector
- `tests/research/product/test_run_product_pairs.py` (5 hits): pair runner (pair checks only) and fault injection; no stuck_tolerant
- `tests/research/product/test_pair_faults.py` (5 hits): pair-fault registry and injection; no stuck_tolerant
- `tests/research/product/test_heating_rest_check.py` (1 hits): committed JSON reports; no detector
- `tests/research/f2_mapping/test_f2_harness.py` (2 hits): F2 mapping harness; no site detection
- `tests/fixtures/make_synthetic_humidity_freeze.py` (2 hits): fixture generator for the older pipeline; no site detection
- `tests/api/test_drift_info_cards.py` (3 hits): drift info cards; no site detection
- `tests/api/llm/test_f2_evidence.py` (1 hits): F2 mapping evidence pack; no site detection
- `tests/api/llm/test_f1_validator.py` (12 hits): F1 answer validator vocabulary; no site detection
- `tests/api/llm/test_f1_golden_packs.py` (2 hits): LLM F1 golden evidence packs; no site detection
- `tests/api/llm/test_f2_validator.py` (7 hits): F2 answer validator role/quantity pairs; no site detection
- `tests/api/test_channel_mapping_reaper.py` (1 hits): channel mapping reaper; no site detection
- `tests/api/test_site_channel_declaration_api.py` (11 hits): declaration API; the detector rerun is a MagicMock or is called with fake / failing / slow runners
- `tests/api/test_channel_mapping_api.py` (2 hits): channel mapping API; the detector rerun is a MagicMock
- `tests/api/test_connext_roles_f1_e2e.py` (3 hits): Connext roles -> F1 with a mock statistical detector; stuck_tolerant not run
- `tests/api/test_psychrometric_suppression.py` (9 hits): psychrometric suppression in the older pipeline; no site detection
- `tests/unit/test_sensor_columns.py` (2 hits): sensor column names; no site detection
- `tests/unit/test_csv_adapter.py` (2 hits): CSV adapter column mapping; no site detection
- `tests/models/test_site_detection_contracts.py` (3 hits): contracts helpers (scorable / by_quantity), a fake detector and the registry id order; stuck_tolerant never calibrates or detects
- `tests/models/test_psychrometric_table9.py` (6 hits): psychrometric functions; no site detection
- `tests/models/test_psychrometric_validator.py` (21 hits): psychrometric functions; no site detection
- `tests/models/test_site_detection_pair_checks.py` (10 hits): the three pair checks and the registry id order; stuck_tolerant never runs
- `tests/models/test_framework_spec_vectors.py` (4 hits): spec vectors; no site detection
- `tests/models/test_cold_run_detector_baseline.py` (1 hits): cold-run detector baseline; no site detection
- `tests/models/test_psychrometric_hd_fix.py` (8 hits): psychrometric functions; no site detection
- `tests/workers/test_baseline_exclusion.py` (3 hits): LSTM baseline exclusion; no site detection
- `tests/workers/test_llm_map_consumer.py` (3 hits): LLM map consumer; no site detection
- `tests/dashboard/test_diagnosis_enricher.py` (3 hits): dashboard diagnosis enricher; no site detection
- `tests/dashboard/test_monitoring_jump.py` (3 hits): dashboard monitoring; no site detection
- `tests/dashboard/test_review_queue.py` (1 hits): dashboard review queue; no site detection

### (d) `grep -rnE 'ongoing|detected' tests/api/test_site_detection_agreement.py tests/api/test_site_detection_invariance.py tests/api/test_site_detection_alerts.py tests/api/test_site_detection_enqueue.py tests/api/test_site_detectors_api.py tests/api/_site_detection_helpers.py tests/api/llm/test_f1_site_detectors.py tests/research/product/` — 107 hits

In files that run the real detector (or are part of the harness that runs it, or construct it): 65 hits, each below.

- `tests/api/test_site_detection_agreement.py:283` `ongoing: bool` — **does not pin**: field of the EpisodeRow record; asserts nothing
- `tests/api/test_site_detection_agreement.py:310` `ongoing=bool(r.is_ongoing),` — **does not pin**: reads `is_ongoing` into EpisodeRow; asserts nothing
- `tests/api/test_site_detection_agreement.py:348` `"""Everything a rerun must leave alone: id, key, end, ongoing, mode, trigger and evidence."""` — **does not pin**: row_state: compares one site's rows before and after a rerun of the same detector over the same rows
- `tests/api/test_site_detection_agreement.py:349` `return [(e.id, e.key, e.end, e.ongoing, e.mode, e.trigger, e.evidence) for e in rows]` — **does not pin**: same as :348
- `tests/api/test_site_detection_agreement.py:356` `def assert_faults_detected(rows: Sequence[EpisodeRow]) -> None:` — **does not pin**: assert_faults_detected: the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/api/test_site_detection_agreement.py:361` `), "the 8 h humidity freeze was not detected by stuck_tolerant"` — **does not pin**: assert_faults_detected message: the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/api/test_site_detection_agreement.py:364` `), "the 6 h canopy offset was not detected by pair_air_canopy"` — **does not pin**: the canopy offset is found by pair_air_canopy, not stuck_tolerant
- `tests/api/test_site_detection_agreement.py:379` `a_end = a.end if (a.end is not None and not a.ongoing) else dt.datetime.max.replace(tzinfo=UTC)` — **does not pin**: no two episodes of one binding overlap: B only drops runs shorter than 4 h and never moves onset or end
- `tests/api/test_site_detection_agreement.py:385` `# of them inside a fault (an ongoing episode must be extended, not duplicated).` — **does not pin**: comment over TIMER_CUTS; the claim it describes is asserted at :476 (below)
- `tests/api/test_site_detection_agreement.py:467` `assert_faults_detected(by_upload)` — **does not pin**: assert_faults_detected(by_upload): the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/api/test_site_detection_agreement.py:475` `# An ongoing fault at a cut is extended by the next tick, never duplicated.` — **does not pin**: comment; the assertion is :476
- `tests/api/test_site_detection_agreement.py:476` `assert any(e.ongoing for e in after_tick[0]), "the first tick should end inside the humidity freeze"` — **pins B**: with the first cut at FAULT_WEEK_START + DAY + 5 * HOUR (old :396) the first tick ends 3 h into the humidity freeze, and :476 expects an ongoing episode then; under B a humidity run is reported only after 4 h. Fixed by STEP 1: the cut is now + 7 * HOUR, 5 h into the freeze (start + 2 h, end + 10 h)
- `tests/api/test_site_detection_agreement.py:480` `assert {e.key: (e.end, e.ongoing) for e in by_timer} == {e.key: (e.end, e.ongoing) for e in by_upload}` — **does not pin**: upload and timer episodes compared by (detector, binding, channel, onset) -> (end, ongoing); B keeps onset and end and applies the same 4 h rule on both paths, and every timer frame reaches 12 h back (more than 4 h), so a run ongoing at a cut is reported by a later tick with the same onset
- `tests/api/test_site_detection_agreement.py:491` `assert_faults_detected(first)` — **does not pin**: assert_faults_detected(first): the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/api/test_site_detection_agreement.py:527` `assert_faults_detected(first)` — **does not pin**: assert_faults_detected(first): the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/api/test_site_detection_invariance.py:64` `assert_faults_detected,` — **does not pin**: import of assert_faults_detected: the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/api/test_site_detection_invariance.py:117` `(e.key, e.end, e.ongoing, e.mode, e.evidence)` — **does not pin**: SiteResult.stuck view (key, end, ongoing, mode, evidence) compared at :232: both sides of the comparison run the same detector on the same binding; A and B change both alike (the new blocks depend only on the binding's own quantity and unit, and this site has no light channel and no stored config)
- `tests/api/test_site_detection_invariance.py:196` `return [(e.key, e.end, e.ongoing, e.mode, e.trigger, e.evidence) for e in rows]` — **does not pin**: episode_view, compares two runs of the same detector on the same site: both sides of the comparison run the same detector on the same binding; A and B change both alike (the new blocks depend only on the binding's own quantity and unit, and this site has no light channel and no stored config)
- `tests/api/test_site_detection_invariance.py:205` `assert_faults_detected(full.episodes)` — **does not pin**: assert_faults_detected: the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/api/test_site_detection_invariance.py:386` `assert_faults_detected(result.episodes)` — **does not pin**: assert_faults_detected: the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/api/test_site_detection_invariance.py:457` `assert_faults_detected(without.episodes)` — **does not pin**: assert_faults_detected: the 8 h humidity freeze (RH_FREEZE, 02:00-10:00 of day 1) lasts more than 4 h, its onset does not move under B, and its level is below 92.45 % (STEP 3), so A does not clear it
- `tests/api/test_site_detection_alerts.py:59` `ongoing: bool = False,` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:71` `detected_ts=onset + HOUR,` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:73` `is_ongoing=ongoing,` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:89` `detected_ts=onset,` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:92` `is_ongoing=False,` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:163` `assert _utc(row.detected_ts) == ONSET + HOUR` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:166` `assert row.is_ongoing is False` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:234` `await _add(db_session, _site_ep(end=ONSET + 2 * HOUR, ongoing=True))` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:239` `site.is_ongoing = False` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:247` `assert row.is_ongoing is False` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:344` `await _add(db_session, _site_ep(ongoing=True))` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:356` `assert ep["is_ongoing"] is True` — **does not pin**: no detector runs in this test: it seeds `site_detector_episodes` rows by hand and calls `write_alert_rows` / the list endpoint
- `tests/api/test_site_detection_alerts.py:448` `# The fault was detected (shadow), so the check below is not vacuous.` — **does not pin**: test_no_rows_written_while_every_switch_is_false runs the real registry, but its channel is declared with quantity 'humidity' (not relative_humidity / humidity_deficit, so neither A nor B applies) and its freeze lasts 8 h at about 60
- `tests/research/product/run_product_stuck.py:160` `def detected(block: dict) -> bool:` — **does not pin**: detected(): a rule over hit counts, tested on hand-made counts
- `tests/research/product/run_product_stuck.py:228` `block["detected_on_test_weeks"] = detected(block)` — **does not pin**: writes detected() into the report; asserts nothing
- `tests/research/product/run_product_stuck.py:247` `"""Found / not found per family, channel, hold and jitter level (from ''detected'')."""` — **does not pin**: report docstring
- `tests/research/product/run_product_stuck.py:255` `(found if block["detected_on_test_weeks"] else missed).append(entry)` — **does not pin**: report grouping; asserts nothing
- `tests/research/product/run_product_stuck.py:368` `f"{'yes' if blk['detected_on_test_weeks'] else 'no'} |"` — **does not pin**: Markdown text
- `tests/research/product/test_real_data_check.py:62` `onset_ts=ts(1, 2).to_pydatetime(), detected_ts=ts(1, 4).to_pydatetime(),` — **does not pin**: test_site_episodes_lists_exactly_the_two_detector_ids: reads back rows it inserts by hand (onset, detected and end are stored values, not detector output)
- `tests/research/product/test_real_data_check.py:63` `end_ts=ts(1, 6).to_pydatetime(), is_ongoing=False,` — **does not pin**: test_site_episodes_lists_exactly_the_two_detector_ids: reads back rows it inserts by hand (onset, detected and end are stored values, not detector output)
- `tests/research/product/test_real_data_check.py:67` `onset_ts=ts(2, 10).to_pydatetime(), detected_ts=ts(2, 11).to_pydatetime(),` — **does not pin**: test_site_episodes_lists_exactly_the_two_detector_ids: reads back rows it inserts by hand (onset, detected and end are stored values, not detector output)
- `tests/research/product/test_real_data_check.py:68` `end_ts=None, is_ongoing=True, evidence={"k": 3.0}),` — **does not pin**: test_site_episodes_lists_exactly_the_two_detector_ids: reads back rows it inserts by hand (onset, detected and end are stored values, not detector output)
- `tests/research/product/test_real_data_check.py:71` `is_ongoing=False),` — **does not pin**: test_site_episodes_lists_exactly_the_two_detector_ids: reads back rows it inserts by hand (onset, detected and end are stored values, not detector output)
- `tests/research/product/test_real_data_check.py:84` `"mode": "shadow", "onset_ts": ts(1, 2), "detected_ts": ts(1, 4), "end_ts": ts(1, 6), "is_ongoing": False,` — **does not pin**: test_site_episodes_lists_exactly_the_two_detector_ids: reads back rows it inserts by hand (onset, detected and end are stored values, not detector output)
- `tests/research/product/test_real_data_check.py:88` `assert pair["is_ongoing"] is True and pair["end_ts"] is None and pair["evidence"] == {"k": 3.0}` — **does not pin**: test_site_episodes_lists_exactly_the_two_detector_ids: reads back rows it inserts by hand (onset, detected and end are stored values, not detector output)
- `tests/research/product/test_real_data_check.py:131` `afternoon = rdc.stuck_measures(start=ts(10, 13), end=ts(10, 17), ongoing=False, series=s,` — **does not pin**: stuck_measures on a hand-made series; pure function, no detector
- `tests/research/product/test_real_data_check.py:141` `quiet = rdc.stuck_measures(start=ts(12, 0), end=ts(12, 3.9), ongoing=False, series=s,` — **does not pin**: stuck_measures on a hand-made series; pure function, no detector
- `tests/research/product/test_real_data_check.py:292` `"detected": rdc.iso(onset), "end": rdc.iso(onset + pd.Timedelta(hours=hours)), "end_ts_stored": None,` — **does not pin**: report / Markdown built from hand-made episode dicts; no detector
- `tests/research/product/test_real_data_check.py:293` `"ongoing": False, "duration_hours": hours, "measures": measures,` — **does not pin**: report / Markdown built from hand-made episode dicts; no detector
- `tests/research/product/test_real_data_check.py:363` `"mode": "shadow", "onset_ts": ts(10, 13), "detected_ts": ts(10, 15), "end_ts": ts(10, 17), "is_ongoing": False,` — **does not pin**: report / Markdown built from hand-made episode dicts; no detector
- `tests/research/product/test_real_data_check.py:366` `"channels": ["temperature", "measured_plant_temp"], "mode": "alert", "onset_ts": ts(15, 8), "detected_ts": ts(15, 9),` — **does not pin**: report / Markdown built from hand-made episode dicts; no detector
- `tests/research/product/test_real_data_check.py:367` `"end_ts": None, "is_ongoing": True,` — **does not pin**: report / Markdown built from hand-made episode dicts; no detector
- `tests/research/product/site_run_detector.py:33` `upload detected on the clean file, ''parse_raw_rows'',` — **does not pin**: docstring of the adapter; asserts nothing
- `tests/research/product/site_run_detector.py:55` `5. one ''Alert(channel, detected_ts, detector_id)'' per` — **does not pin**: docstring: one Alert per episode row at its detected_ts; asserts nothing (under B a humidity alert sits at onset + 4 h or later, inside an 8 h or 24 h hold)
- `tests/research/product/site_run_detector.py:199` `# (detector_id, channel, channels, detected_ts) per episode row of the last alerts() call.` — **does not pin**: comment on the alert tuple; asserts nothing
- `tests/research/product/site_run_detector.py:552` `SiteDetectorEpisode.detected_ts,` — **does not pin**: selects detected_ts to build alerts; asserts nothing
- `tests/research/product/site_run_detector.py:560` `.order_by(SiteDetectorEpisode.detected_ts, SiteDetectorEpisode.channel)` — **does not pin**: orders alerts by detected_ts; asserts nothing
- `tests/research/product/test_run_product_stuck.py:46` `assert frozen["detected_on_test_weeks"] is True` — **does not pin**: same variant as :45
- `tests/research/product/test_run_product_stuck.py:81` `def test_detected_rule() -> None:` — **does not pin**: test_detected_rule: the count rule on hand-made blocks; no detector
- `tests/research/product/test_run_product_stuck.py:87` `assert rps.detected(blk(20, 0))` — **does not pin**: same as :81
- `tests/research/product/test_run_product_stuck.py:88` `assert not rps.detected(blk(0, 0))` — **does not pin**: same as :81
- `tests/research/product/test_run_product_stuck.py:89` `assert not rps.detected(blk(3, 3))` — **does not pin**: same as :81
- `tests/research/product/test_run_product_stuck.py:90` `assert not rps.detected(blk(2, 1))  # lower bound below the coincidence rate` — **does not pin**: same as :81
- `tests/research/product/test_run_product_stuck.py:91` `assert not rps.detected({"test": {"events": 0, "hits": 0, "clean_coincidence": 0,` — **does not pin**: same as :81

In files that never run the real detector: 42 hits in 9 files; none pins.

- `tests/api/test_site_detection_enqueue.py` (4 hits): runner with FakeDetector; upload, timer and declaration paths with `run_site_detectors` replaced by spies or fakes
- `tests/api/test_site_detectors_api.py` (3 hits): read API over hand-inserted site_detectors / site_detector_episodes rows
- `tests/api/_site_detection_helpers.py` (7 hits): doubles for the runner tests (FakeDetector, hand-seeded episode rows, a `run_site_detectors` spy that writes one row); the real detector never runs
- `tests/api/llm/test_f1_site_detectors.py` (2 hits): F1 evidence over hand-inserted episode rows; reads registry ids only; no detector runs
- `tests/research/product/real_data_check.py` (21 hits): table readers, measures, rule classifiers and report text of REAL-1; runs no detector itself (run_real_data_check.py does the one upload)
- `tests/research/product/test_product_stuck_report.py` (2 hits): the committed PR-12 report; no detector
- `tests/research/product/run_product_pairs.py` (1 hits): SiteRunDetector of the three pair checks only; stuck_tolerant not run
- `tests/research/product/real_data_recheck.py` (1 hits): pure functions of the recheck (params_facts, compare, reasons); no detector
- `tests/research/product/test_real_data_check_report.py` (1 hits): the committed REAL-1 report; no detector

### Tests in the same files that pin without a grep hit on their own lines

None of the four patterns matches these lines. They are listed so that the per-test reading above is complete.

- `tests/models/test_site_detection_stuck_context.py:202` `test_long_rest_is_flagged_once_light_outweighs_dark`: **pins A**, handled by SN-2 / SN-4. With a context, it expects exactly one episode for a 24 h rest at 100 %, and A clears it. Its `ep.detected >= second_day + 16 h` is a lower bound, so B does not break it.
- `tests/models/test_site_detection_stuck_context.py:325` `test_calibration_is_one_pool_over_all_given_weeks`: **pins A and B**, handled by SN-2 / SN-4. It asserts `params == plain` for a relative_humidity binding calibrated with a context (season map). A adds `limit_rest` and B adds `min_duration_hours`.
- `tests/models/test_site_detection_stuck_context.py:348` `test_signature_follows_light_and_setpoint_not_the_season_map`: **pins A and B**, handled by SN-2 / SN-4. It expects `context_signature` None and no `site_context_signature` for a relative_humidity binding with a context but without light or setpoint (`:363`, `:370`, `:373`-`:376`). Both new blocks give a digest.
- `tests/models/test_site_detection_stuck_tolerant.py:273` `test_detected_is_after_onset_by_min_hours`: **does not pin**. It compares detected minus onset, but calibrates and detects without a site context, so B cannot apply.

### Files on the detector run path that none of the four commands hits

From `grep -rlE 'run_site_detectors|run_timer_once|SITE_DETECTORS_ENABLED|calibrate_site_detectors|registered_detectors|SiteRunDetector' tests/ --include=*.py`, these files are not in any list above:

- `tests/api/test_channel_mapping_upload_e2e.py`: runs the real `run_site_detectors` behind a spy on the declaration re-run. It asserts only the call's kwargs and that no warning was logged. The confirmed binding is `actuator_state / screen_position`, never an episode of the two quantities. **Does not pin.**
- `tests/api/test_lstm_switch_upload.py`, `tests/api/test_site_detection_triggers.py`: `run_site_detectors` is replaced by spies or fakes. **Does not pin.**
- `tests/api/test_site_detection_runner.py`: the runner with `FakeDetector`. **Does not pin.**

## STEP 3: levels of the synthetic frames at the limits

The code, run as `PYTHONPATH=$PWD scripts/agents/venv-python.sh <file>` in the worktree, uses synthetic frames only and never the tenant file:

```python
import numpy as np

from tests.api.test_site_detection_agreement import KEY_HD, KEY_RH, build_site_frame
from tests.research.injection.conftest import RH_COL
from tests.research.product.conftest import product_frame

W = 24  # one 2 h window = 24 samples at the 5-minute step of both frames


def windows_within(s, level, width=1.0, w=W):
    near = (np.abs(s.to_numpy(dtype=float) - level) <= width).astype(int)
    full = np.convolve(near, np.ones(w, dtype=int), mode="valid")
    return int((full == w).sum())


a = build_site_frame()
print("agreement rows", len(a))
print("agreement humidity max", float(a[KEY_RH].max()), "| 2h windows all within 1.0 of 100:", windows_within(a[KEY_RH], 100.0))
print("agreement measured_hd min", float(a[KEY_HD].min()), "| 2h windows all within 1.0 of 0:", windows_within(a[KEY_HD], 0.0))
print("agreement measured_hd samples within 1.0 of 0:", int((a[KEY_HD].abs() <= 1.0).sum()))
p = product_frame()
print("product rows", len(p))
print("product humidity max", float(p[RH_COL].max()), "| 2h windows all within 1.0 of 100:", windows_within(p[RH_COL], 100.0))
print("product humidity-deficit columns:", [c for c in p.columns if "deficit" in c.lower()])
```

Output:

```
agreement rows 14112
agreement humidity max 92.45 | 2h windows all within 1.0 of 100: 0
agreement measured_hd min 0.584 | 2h windows all within 1.0 of 0: 0
agreement measured_hd samples within 1.0 of 0: 7
product rows 12096
product humidity max 95.8 | 2h windows all within 1.0 of 100: 0
product humidity-deficit columns: []
```

| Frame | relative humidity: max | 2 h windows within 1.0 of 100 | humidity deficit: min | 2 h windows within 1.0 of 0 |
|---|---|---|---|---|
| `tests/api/test_site_detection_agreement.py::build_site_frame()` (also used by the invariance test) | 92.45 | 0 | 0.584 (`measured_hd`) | 0 (7 single samples within 1.0 of 0, never 24 in a row) |
| `tests/research/product/conftest.py::product_frame()` | 95.8 | 0 | no deficit column | — |

No 2 h window of either frame lies within 1.0 of a limit, so neither frame has a possible pin of A. The humidity freeze of the agreement frame holds the value just before 02:00 of day 1, and that value is at most 92.45. RR-1's `humidity_stuck` holds the onset value of the product frame's humidity, which is at most 95.8. RR-1's `rh_offset` and `humidity_offset` clip at 100 and can therefore reach the limit. They run only through `run_product_pairs.py` (pair checks), never through `stuck_tolerant`, and no test reads a `stuck_tolerant` episode there.

Other pins found: none
