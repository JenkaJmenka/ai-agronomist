# Knowledge base sources

The register of every source code that a file under `kb/` may name in its `source` front matter and in its
`Basis:` lines (ADR-069 D4). Ingest skips this file by name.

- **Kind:** `own` (a Grovsen document or committed result in this repository), `open` (an external source
  that, as far as the writer saw, is open access), `cited-only` (an external source that is paid, restricted,
  or whose terms were not seen: no reuse right is known).
- **Licence as the source states it:** what the source page itself shows, copied by the writer; `not stated`
  when the page shows none; `not seen` when the page could not be opened.
- **Licence checked by:** the name of the person who read the licence, and the date, in the form
  `<name>, <YYYY-MM-DD>` (for example `A. Person, 2027-01-10`). **Empty in every row: no person has checked a
  licence yet** (ADR-069 §4 item 1). An agent never fills this column. The steps are in `README.md`, section
  "Licence check by a person".
- Written on 2026-12-15 by the backend-engineer agent (task `KB-8`). In that session the network allowed none
  of the external hosts below except `library.oapen.org`, which answered with an automated bot-check page and
  no book text. So no external source was read, and no chunk rests on one.

## Register

| Code | Title | Address or repository path | Kind | Licence as the source states it | Opened by the writer | Licence checked by | Used by |
|---|---|---|---|---|---|---|---|
| ADR-016 | ADR-016: detection from available sensors | `docs/architecture/ADR-016-detection-from-available-sensors.md` | own | own (Grovsen) | yes, 2026-12-15 | | `alert_playbooks/pair-air-canopy.md`, `sensor_relations/temperature.md`, `sensor_relations/ventilation.md` |
| ADR-030 | ADR-030: detection product plan | `docs/architecture/ADR-030-detection-product-plan.md` | own | own (Grovsen) | yes, 2026-12-15 | | `alert_playbooks/stuck-tolerant.md`, `alert_playbooks/pair-air-canopy.md`, `fault_patterns/sensor-faults.md` |
| ADR-048 | ADR-048: site detectors use the operational config | `docs/architecture/ADR-048-site-detectors-use-the-operational-config.md` | own | own (Grovsen) | yes, 2026-12-15 | | `alert_playbooks/stuck-tolerant.md`, `alert_playbooks/stuck-tolerant-relative-humidity.md`, `alert_playbooks/pair-air-canopy.md`, `fault_patterns/sensor-faults.md`, `sensor_relations/temperature.md` |
| ADR-055 | ADR-055: site detector noise backlog, LSTM switch and pipe heating rest | `docs/architecture/ADR-055-site-detector-noise-backlog-lstm-switch-and-pipe-heating-rest.md` | own | own (Grovsen) | yes, 2026-12-15 | | `alert_playbooks/stuck-tolerant.md`, `fault_patterns/sensor-faults.md`, `sensor_relations/temperature.md` |
| ADR-061 | ADR-061: limit rest without explanation and minimum duration for `stuck_tolerant` | `docs/architecture/ADR-061-backlog-36-limit-rest-without-explanation-and-minimum-duration-for-stuck-tolerant.md` | own | own (Grovsen) | yes, 2026-12-15 | | `alert_playbooks/stuck-tolerant.md`, `alert_playbooks/stuck-tolerant-relative-humidity.md` |
| ADR-064 | ADR-064: sensor relation discovery, catalogue, validation on site data | `docs/architecture/ADR-064-sensor-relation-discovery-catalogue-llm-hypotheses-and-validation-on-site-data.md` | own | own (Grovsen) | yes, 2026-12-15 | | `sensor_relations/temperature.md`, `sensor_relations/humidity.md`, `sensor_relations/ventilation.md`, `sensor_relations/light.md`, `fault_patterns/sensor-faults.md` |
| ADR-065 | ADR-065: humidity false alarms, three ideas before any build | `docs/architecture/ADR-065-humidity-false-alarms-three-ideas-before-any-build.md` | own | own (Grovsen) | yes, 2026-12-15 | | `alert_playbooks/stuck-tolerant.md` |
| AGRO-KB1 | AI agronomist report: what separates a stuck humidity probe from held humidity (AI review, not a human agronomist) | `docs/agronomy/kb-stuck-humidity-knowledge.md` | own | own (Grovsen) | yes, 2026-12-23 | | `alert_playbooks/stuck-tolerant-relative-humidity.md` |
| ANOMALY-CATALOG | Grovsen anomaly catalog | `docs/ANOMALY_CATALOG.md` | own | own (Grovsen) | yes, 2026-12-15 | | `fault_patterns/sensor-faults.md`, `crop_climate/humidity-deficit-and-vpd.md` |
| RG-8 | Relation graph result of task `RG-8` (one greenhouse, 2026), committed report | `tests/research/results/relation_graph.md` | own | own (Grovsen) | yes, 2026-12-15 | | `sensor_relations/temperature.md`, `sensor_relations/humidity.md`, `sensor_relations/ventilation.md`, `sensor_relations/light.md` |
| WUR-GH | Greenhouse Horticulture (Wageningen textbook). Two claims, unresolved: ADR-069 Annex A calls it open access; Eugene's coordinator reports it is a paid textbook | https://library.oapen.org/handle/20.500.12657/105316 | cited-only | not seen | no: 2026-12-15, the address answered with an automated bot-check page, no book text | | none: cited only, not read, no chunk |
| MDPI-AGH | Advanced Greenhouse Horticulture (MDPI book named in Eugene's brief) | address not known to the writer; https://www.mdpi.com/books/book/advanced-greenhouse-horticulture was tried | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| VAN | Vanthoor greenhouse climate model, Wageningen thesis | https://edepot.wur.nl/170301 | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| GL | GreenLight open-source greenhouse model | https://edepot.wur.nl/520969 | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| LEAF | Leaf-air temperature difference (article) | https://pmc.ncbi.nlm.nih.gov/articles/PMC4598144 | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| CAN | Canopy against ambient climate in a greenhouse (article) | https://pmc.ncbi.nlm.nih.gov/articles/PMC7259515 | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| WUR-LT | Better view on crop temperatures (Wageningen web page) | https://wur.nl/en/research-results/research-institutes/plant-research/greenhouse-horticulture/show-greenhouse/better-view-on-crop-temperatures.htm | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| SCR1 | Thermal curtain study, Turkey (article) | https://doaj.org/article/baf4881abe444f7aa42c111bb4ceea9c | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| SCR2 | Aluminised screen on roses, Greece (article) | https://ir.lib.uth.gr/xmlui/handle/11615/29479 | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| SHADE | Energy and shade screen systems for greenhouses (UMass fact sheet) | https://www.umass.edu/agriculture-food-environment/greenhouse-floriculture/fact-sheets/energy-shade-screen-systems-for-greenhouses | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| WIND1 | Venlo six-span wind tunnel study (record) | https://agris.fao.org/search/ar/records/647236a453aa8c8963025985 | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| WIND2 | Vent configuration and wind speed, multi-span greenhouse (publication page) | https://experts.arizona.edu/en/publications/effect-of-vent-configuration-and-wind-speed-on-three-dimensional-/ | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| WIND3 | Single-span ventilation and wind study, 2024 (record) | https://agris.fao.org/search/en/records/67599497c7a957febdfd124e | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| HUM1 | Reducing humidity in the greenhouse (UMass fact sheet) | https://www.umass.edu/agriculture-food-environment/ht/greenhouse-floriculture/fact-sheets/reducing-humidity-in-greenhouse | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| HUM2 | Tomato greenhouse dehumidification, dissertation (University of Saskatchewan) | https://harvest.usask.ca/bitstream/10388/9176/1/HAN-DISSERTATION-2018.pdf | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |
| HUM3 | Good humidity control in glasshouses (AHDB) | https://horticulture.ahdb.org.uk/knowledge-library/good-humidity-control-in-glasshouses-how-to-achieve-better-results | cited-only | not seen | no: 2026-12-15, host refused by the session's network | | none: cited only, not read, no chunk |

The external rows are kind `cited-only` because nothing about their terms was seen: no reuse right is known.
That is not a finding that they are paid. A person who opens a source may move its row to `open` and record
the licence the page shows; ADR-069 D3 prefers open-access CC BY sources.

The code ADR-061 means only
`docs/architecture/ADR-061-backlog-36-limit-rest-without-explanation-and-minimum-duration-for-stuck-tolerant.md`.
A second file carries the number 061, `docs/architecture/ADR-061-sdx-3-review-notes-n1-n5-applied-in-the-same-pr.md`;
it is not a source of any chunk. A reviewer who looks up a place such as "ADR-061 §3" opens the first file.

## Left out

Planned items of ADR-069 D1 and its Annex A that have no chunk, and why.

Relation rows of ADR-069 Annex A (catalogue ids of ADR-064 §3) with no chunk. Each has no committed result in
`tests/research/results/relation_graph.md` (the entry gave no hypothesis at the site: no channel of the needed
role and quantity), and the external sources Annex A names for it could not be opened:

- Row 12, `outdoor_rh_drives_indoor_rh`: not tested at the site; source VAN not opened.
- Row 16, `ventilation_setpoint_closes_vent`: not tested at the site; Annex A names no source.
- Row 17, `rain_closes_vent`: not tested at the site; Annex A names no source.
- Row 19, `vent_lowers_co2`: not tested at the site; source WUR-GH not read.
- Row 23, `outdoor_light_drives_indoor_light`: not tested at the site; source VAN not opened.
- Row 24, `screen_dims_indoor_light`: not tested at the site; source SHADE not opened.
- Row 25, `radiation_lowers_co2`: not tested at the site; source WUR-GH not read.
- Row 26, `co2_setpoint_lifts_co2`: not tested at the site; Annex A names no source.

Parts of the 18 written relation chunks that were left out:

- Every statement Annex A attributes to an external source (VAN, GL, WUR-GH, LEAF, CAN, WUR-LT, SCR1, SCR2,
  SHADE, WIND1, WIND2, WIND3, HUM1, HUM2, HUM3), including the numbers in Annex A's source list (screen gains
  in °C and % RH, heat saving, the 1 m/s wind remark): no source opened.
- Annex A's "Reading" column wherever ADR-064 does not state the same: for example "add the condition: outside
  drier than inside" (row 13), "consider striking or marking weak" (row 18), "check data first" (row 20). A
  reading appears in a chunk only where ADR-064 §3, §12 or §15.2 states it.
- Annex A's measurement figures: every measured line was taken from `relation_graph.md` itself, never from
  Annex A.

Alert playbooks:

- `pair_air_canopy`: the external parts from LEAF, CAN and WUR-LT (how far a leaf normally sits from air
  temperature, and what drives that gap): no source opened. So there is no file with external licence values.
- `pair_air_canopy`: the one-site counts of ADR-048 §9.1 (episodes per arm): left out as figures of one run
  that say little about what the alert means.
- `stuck_tolerant`: whether its alerts are switched on today. The documents describe a state that changes
  (ADR-030 §9, ADR-048 §9.2, ADR-061 §7); a chunk would go stale. Unsure, left out.

Crop climate:

- Humidity and VPD rules for greenhouse crops in general (targets, ranges, how venting and heating lower
  humidity, dehumidification at night): their sources HUM1, HUM2, HUM3, WUR-GH and MDPI-AGH could not be
  opened or read. `crop_climate/` therefore holds only Grovsen's own definitions.
- The plant effects that Grovsen's anomaly catalogue attaches to its VPD band breaches (Part 2 table: air
  too dry or too wet, stomata, transpiration, disease risk): an agronomic claim with no read external source,
  and ADR-069 D1 allows only the definitions from Grovsen's own documents in this collection.

Fault patterns:

- `docs/ANOMALY_CATALOG.md` Part 3 (climate-control anomalies such as under-heating or dehumidification
  failure) and Parts 4 to 6: outside the scope of Part 1 that the task names.
- Detector parameters and measured detection rates of Part 1 (window lengths, thresholds, counts): they
  describe Grovsen's detectors, which change, and belong to the detector's owner, not to a fault pattern.
  The hard limits of `docs/ANOMALY_CATALOG.md` Part 1 §2 are quoted in the chunk `out-of-bounds` and are tied
  to `OOB_LIMITS` of `src/config.py` by the test `test_detector_figures_in_chunks_match_config`.
