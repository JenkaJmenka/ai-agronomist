# ADR-033: Relation residual detector — humidity only, shadow only (after RR-8)

**Status:** Proposed (2026-12-09). Plan only. It takes effect when gate `PR-G1` records Eugene's go in ADR-030 §12.
**Requested by:** Eugene, 2026-12-09, decision "Go for humidity only, then re-decide" (as quoted in the
architect's brief of 2026-12-09).
**Scope:** the relation product tasks `PR-19`, `PR-20`, `PR-21`, `PR-23` and the gate `PR-G1` of ADR-030.
No other task is changed. No new task.
**Related:** ADR-029 (spike; §6 stop rule, §9A second iteration), ADR-030 (product plan; §5 storage, §8 relation
detector, §9 shadow to alerts, §12 gates, §13 decisions, §15 release branch), ADR-016 (§2 inventory, §4.4 budget).
**Supersedes:** ADR-030 §5 ("If RR-4 selects boosted trees … the architect amends the storage decision") and the
sentences of ADR-030 §8 that name RR-4's configuration and a relation target on every `indoor_sensor` channel,
where they differ from this ADR. ADR-030 itself gets one line (§13, decision 4).

**Sources read (2026-12-09, main checkout).** `tests/research/results/relation_spike_v2.md` (all) and
`relation_spike_v2.json` (`meta`, `settings`, `selected`, `verdict`, the selected configuration's plan and budgets);
`tests/research/relation/models.py`, `rule_v2.py`, `response_v2.py`, `channels.py`,
`tables/tenant_1_s_roles.json`; ADR-029 §0–§2, §6–§9A; ADR-030 (all); the task records `RR-8`, `PR-2`, `PR-5`,
`PR-7`–`PR-10`, `PR-12`, `PR-17`, `PR-G1`, `PR-19`–`PR-21`, `PR-G4`, `PR-23`; `scripts/agents/tasktool.py:36-182`;
`src/vendors/channel_roles.py:46-47`; `requirements.txt:36-39`.
**Not checked.** This agent has no shell and no interpreter. (1) The scikit-learn attributes named in §3 are
recalled from the library's source, not read from the installed version (`relation_spike_v2.json` records
scikit-learn 1.9.1; `requirements.txt:39` says `>=1.3`). `PR-19` checks them first. (2) `tasktool.py check` was not
run; the task file was checked by reading against `schema_errors` (`tasktool.py:97-130`). (3) `src/models/site_detection/`
does not exist in this checkout (`PR-2` … `PR-9` are `todo`), so every interface named below is a task spec, not code.

---

## 0. The result and the decision

RR-8 read the stop rule once (ADR-029 §9A.8), on commit `9db5573`, 2026-12-09, test weeks:

| | Figure |
|---|---|
| Selected configuration | `boosted_trees:S-roles:12h:m0.95:d0`, k 2.25 (boosted trees, window 720 min, share 0.95, no minimum episode length) |
| Stop rule | **pass** |
| Budget | episodes per clean test week: median 0, p90 1, max 2; all 5 episodes are on humidity |
| Beats the rules | met by `humidity_offset` only: 43/96 against the rules' 9/96, own clean coincidence 6/96 |
| `decouple_temp_up` | 0/72 (rules 36/72) |
| `decouple_light_down` | 0/48 (rules 0/48); light is a covariate, so 0 by construction |
| `humidity_stuck` (jitter) | 4/144 (rules 62/144) |
| Response test | not usable on this site: 18041 of 19046 alert windows (94.7 %) read `undefined` after the fix; humidity 100 % |

Eugene's decision (2026-12-09): **"Go for humidity only, then re-decide"** — go for the relation detector in shadow
mode, scope limited to humidity channels, reviewed again after two weeks of shadow data.

The evidence is weaker than a first-read pass (ADR-029 §9A.9: the test weeks were not unseen, 96 configurations on
13 weeks, one site). Shadow data is the real check. That is why the scope is narrow and the re-decision is dated.

## 1. "Humidity only" means: targets of quantity `relative_humidity`

| Option | For | Against |
|---|---|---|
| **Targets = usable `indoor_sensor` channels whose quantity is in a config tuple, today `('relative_humidity',)` (chosen)** | Bound by role and quantity from the inventory, so no channel name enters the code (ADR-030 §0.1). Widening later is one constant plus a gate. `humidity` has this quantity in the interim map (`channel_roles.py:47`) | A site whose humidity probe is declared with another quantity gets no relation detector, and says so (`missing: indoor_sensor/relative_humidity`) |
| Keep all `indoor_sensor` targets, store only humidity episodes | The spike's k (counted over three targets) is reproduced | Fits and calibrates models whose output is thrown away; the protocol calibrates per binding (`PR-2`, `PR-5`), so a shared k does not fit it; the budget of a kind would count targets that never report |
| Include `humidity_deficit` as a "humidity channel" | Wider | RR-8 measured no such target. Not covered by the decision |

**The humidity deficit is never an input of a `relative_humidity` target.** The spike's table marks it `derived`
from temperature and humidity (`tenant_1_s_roles.json:10`), so the spike's humidity model never saw it. The product
inventory declares it `indoor_sensor` / `humidity_deficit` (`PR-1`) and may give it status `measured`. As an input
it carries the target inside it: RR-8's optimistic run reads 96/96 for `humidity_offset`, a figure that only says the
injection edited one column. The exclusion is data in `src/config.py`
(`RELATION_RESIDUAL_EXCLUDED_INPUT_QUANTITIES`), keyed by quantity, and it is physics (the deficit is a function of
T and RH), not a site relation.

## 2. Configuration used in product

The configuration RR-8 selected on calibration-week events. Nothing is re-selected in product (ADR-030 §8).

| Constant (`src/config.py`, ml-engineer) | Value | Source |
|---|---|---|
| Model | `HistGradientBoostingRegressor`, 200 iterations, learning rate 0.1, no early stopping, seed 0 | `models.py:37-39`, `:170-176` |
| Lags of the inputs | 5, 15, 30, 60 min; no lag of the target | ADR-029 §2.2 |
| Window `L`, share `m` | 720 min, 0.95 | `selected` in `relation_spike_v2.json` |
| Minimum episode length | none (`D` = 0) | same |
| k grid | 1.0 to 30.0, step 0.25 | ADR-029 §9A.5 |
| Response window | 1440 min | the only candidate longer than `L` (`response_v2.py:58`, `:213`) |

`k` is **not** a constant: it is calibrated per site from clean data (§4). The 2.25 of the spike is a result.
`PR-8`'s `RESIDUAL_RULE_*` constants (windows 60/180/360, share 0.8, k 2.0–8.0) stay as they are for the pair
checks; the relation detector passes its own values to the same functions.

## 3. Storing a boosted-tree model

ADR-030 §5 allows JSON params only and left this case to the architect.

| Option | For | Against |
|---|---|---|
| **Export the fitted trees as numbers into `params`; `detect` walks them in numpy (chosen)** | No pickle is stored or loaded; `detect` needs no scikit-learn and cannot be broken by a library upgrade; a round-trip test pins "stored numbers give the estimator's predictions"; no migration, no new table | The export reads private attributes of the estimator (not checked, see header); a library change can break `calibrate`, which the round-trip test then shows in CI. About 200 trees per binding: `params` grows to an estimated few hundred kB (not measured; `PR-19` reports the size). The detector-state API does not return `params` (`PR-10`) |
| Pickle or joblib in the database | One line | Loading a pickle executes code; it ties stored state to a library version; ADR-030 §5 forbids it |
| Ridge instead (coefficients are plain JSON) | Readable, small | Not the configuration that passed: `ridge:S-roles:12h:m0.95:d0` scored 0.0481 on the calibration weeks against 0.5673. Shipping it would ship an unmeasured detector under a measured one's name |
| `GradientBoostingRegressor` (public `tree_` arrays) | No private attribute | A different estimator from the measured one; exact splits are far slower to fit |
| Store a recipe and refit at detection time | Nothing large stored | `detect(bound, frame, params)` sees only the detection frame (`PR-2`); it has no clean weeks to fit on |
| A separate artifact table or file store (ADR-029 §8 wording) | Clean separation | A migration and backend work in `PR-3`, which this goal does not touch; not needed at this size |

**Consequence of an existing rule.** The runner validates `params` with `assert_json_value` (`PR-5`), which rejects
any list longer than `SITE_DETECTOR_EVIDENCE_MAX_LIST` = 8 (`PR-2`). So `PR-19` stores each long numeric array as
base64 text of a fixed-width little-endian array, and a digest of the ordered input keys instead of the list. This
is numbers as text, not a serialised object: decoding yields arrays and executes nothing. It is less readable than
lists. See open point 2.

**No per-input contribution in the evidence.** ADR-030 §8 thought of ridge, where coefficient × value is a
contribution. A tree model has no additive one. Nothing is stored rather than something that only looks like it.

If the installed scikit-learn does not expose the node arrays, `PR-19` stops as blocked. It does not fall back to
pickle or to ridge; that would be a new decision.

## 4. k: per binding, two clean checks

| Option | For | Against |
|---|---|---|
| **k per humidity binding; smallest grid value that meets the budget on both RR-8 checks (all weeks out of fold, and forward: fit on the earlier half of the clean weeks, score the later half) (chosen)** | Fits the protocol (`calibrate` is per binding). Keeps the check that RR-4 lacked and that RR-8 added because the alert rate rose with the season (ADR-029 §9A.2). For the harness's 13 weeks the split is RR-8's own (7 fitted, 6 scored) | **k can come out below 2.25.** The spike counted the budget over three targets; humidity had 0 out-of-fold calibration episodes at 2.25, so on humidity alone a smaller k may already meet both checks. RR-8 did not measure that level, and ADR-029 §9A.5 left a per-target k out on purpose ("one more way to fit 13 weeks"). `PR-20` reports both values and the test-week budget at the product's k |
| The spike's k rule over all `indoor_sensor` targets | Same k as measured | See §1, second row |
| Type 2.25 into the code | Same k as measured | A typed level for one site; wrong for the next (ADR-030 §0.3) |
| All-weeks check only (the `PR-8` `calibrate_k` as it is) | No extra code | This is the RR-4 rule; it failed the test weeks (p90 6.7) |

With the minimum of 4 clean weeks the forward check fits on 2 weeks and scores 2. Its p90 is then coarse. Stated,
not solved: shadow and the site's own out-of-fold budget (`PR-5`) are the control.

## 5. The response verdict is a label

RR-8: on humidity the verdict is `undefined` in every alert window and in every clean window, also over 24 h.
So the verdict stays what ADR-029 §9A.4 item 3 made it, a label on an episode:

- it never creates, drops or delays an episode;
- no acceptance criterion of `PR-19` or `PR-20` requires `stuck` or `offset` (the tests
  `test_humidity_stuck_with_jitter_reads_stuck` and `test_humidity_offset_reads_offset` are dropped from `PR-19`);
- no stop-rule line and no gate reads it; `PR-20` reports the counts as information.

It is still computed (response window 1440 min) and stored, because it costs little and a second site may differ.
At tenant_1 expect `undefined`.

## 6. What the relation layer does not cover

| Fault | RR-8, relation | Who covers it | Measured? |
|---|---|---|---|
| Humidity offset | 43/96 | Relation detector (shadow) | Yes, in the spike; `PR-20` on the product path |
| Humidity stuck, with jitter | 4/144 | `stuck_tolerant` (`PR-7`) and today's exact rule | Rules 62/144; `stuck_tolerant` by `PR-12` |
| Temperature up while light falls | 0/72 | Today's rules (noise rule), `stuck_tolerant`, the pair checks where the channels exist | Rules 36/72. No figure yet for the new checks on this family |
| Light down, temperature as measured | 0/48 | Nothing in the relation layer. Light is a covariate, never a target | Rules 0/48. **No planned check has a measured figure for it** |

The relation layer claims nothing for the last three rows. `PR-19` has no decoupling test, `PR-20`'s "beats the
rules" line reads `humidity_offset` only and lists the other families under "not covered". The last row is an
honest gap, not a covered fault: the light channel has role `exogenous_weather`, which is not a scorable role
(ADR-030 §4), so the stuck and pair checks do not bind it either.

## 7. Shadow only, and the re-decision

- `PR-19` registers the detector with its alerting switch off. `PR-23` changes no detector and no switch.
- `PR-21` (alerting) stays in the plan, on hold behind `PR-G4`. It now also requires that the `PR-G4` evidence
  paragraph reports at least two production shadow weeks, and it may not widen the target quantities.
- **The re-decision** is Eugene's, after two weeks of production shadow episodes, with `product_relation.md`
  (`PR-20`). Its outcomes: (a) alert on humidity → `PR-G4` records `go`, `PR-21` runs; (b) keep in shadow, or widen
  the targets, or stop → the architect records it and re-plans. `PR-G4` was not edited (the goal changes no other
  task); the orchestrator dispatches it no earlier than two weeks after the detector first writes shadow episodes
  in production.

## 8. Task changes (2026-12-09)

| Task | Change |
|---|---|
| `PR-G1` | Reads `relation_spike_v2.json` as the binding verdict, RR-4 beside it as the first read. Records per-family lines and the response result in ADR-029 §10. The `go` row must carry: boosted trees, `S-roles`, humidity only, shadow, re-decide after two weeks. The storage question is answered here, so it no longer blocks |
| `PR-23` | Role map unchanged (it agrees with the spike's table, read 2026-12-09). The channels are inputs of the humidity model only; none becomes a relation target. The spike table's path and the expected differences are now named |
| `PR-19` | Targets by quantity (§1), configuration of §2, tree export (§3), two-check k (§4), label-only verdict (§5), no decoupling or stuck/offset-verdict tests (§6) |
| `PR-20` | Compares with RR-8's selected configuration; "beats the rules" on `humidity_offset` only; k comparison; "not covered" section; calibration wall time |
| `PR-21` | On hold until the re-decision; humidity only |

In these four product tasks the criteria that named `origin/main` as the diff base now say "the base ref of your
brief" (ADR-030 §15.4 item 1). Gate reads stay on `origin/main` on purpose.

## 9. Open points and risks

1. **Calibration cost on the upload path.** One `calibrate` call with n clean weeks makes n + ceil(n/2) + 2 fits
   (22 for 13 weeks). The runner's out-of-fold budget calls it n more times (`PR-5`): about 280 fits for 13 weeks,
   inside `run_site_detectors`, which the sync upload calls inline (`PR-6`). The time is not measured; `PR-19` and
   `PR-20` report it. If it is minutes, the runner needs a change (backend-engineer) before the release branch
   merges. Not planned here.
2. **The list cap on `params`** (§3) also meets the per-hour scale of the pair checks (`PR-9`, 24 buckets). Those
   tasks were not changed. A cap on `evidence` only would be simpler; that is a `PR-2`/`PR-5` change for the
   orchestrator to request.
3. **Private scikit-learn attributes** (§3), unchecked. `PR-19` blocks rather than improvise.
4. **"Two weeks of shadow data" needs data.** Shadow episodes appear only after the release branch is in `main`
   (ADR-030 §15: after Eugene's yes, not before 2026-12-11), for a site with a `relative_humidity` channel, at
   least 4 clean weeks stored, and rows that keep arriving. No live source is Connext (ADR-030 §4.1), so at
   tenant_1 new rows come from uploads. If no rows arrive, two weeks pass with nothing to read.
5. **`PR-17`'s relation template** expects "the inputs that contributed most". `PR-19` stores none (§3). `PR-17`
   then uses its generic sentence (its own note). Irrelevant while the detector is in shadow: shadow episodes are
   never explained.
6. **`PR-G4`** still says "both stop-rule lines"; `PR-20` keeps exactly two lines with the same names, so it reads
   correctly. Its text does not mention the two weeks; §7 and `PR-21` carry that.
7. **New stuck bindings from `PR-23`** (pipe temperatures) can reach `alerting` through the site budget if
   `PR-16` has switched `stuck_tolerant` on before `PR-23` merges (ADR-030 §13, follow-up 2). Unchanged by this
   ADR; the orchestrator should know when ordering the two.

## 10. Consequences

- The product gets one learned detector for one fault the rules miss (a humidity probe reading off), in shadow.
- Light-down stays unwatched and coverage must keep saying so.
- A second kind of stored params (packed tree arrays) and a dependency on scikit-learn internals in `calibrate`.
- The product's k may differ from the spike's; `PR-20` is the measurement that counts, and the shadow weeks after it.
- One dated decision point instead of an open-ended shadow period.
