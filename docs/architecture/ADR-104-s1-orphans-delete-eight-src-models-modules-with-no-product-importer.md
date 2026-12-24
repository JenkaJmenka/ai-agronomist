# ADR-104: S1-ORPHANS — delete eight `src/models/` modules that no product code imports

- Status: **Proposed, 2026-12-23.** Plan only: one task, `S1-ORPHANS`, in `.agents/tasks.json`. This ADR changes
  no code.
- Date: 2026-12-23
- Deciders: Eugene (the goal: one small pure-simplification task); architect (D1 to D7 below)
- Related: ADR-101 §8.3 and §8.4 (simplification is kept apart from changes of behaviour; group A is "no product
  effect"), ADR-102 (control set; D10: its tests run in CI without the tenant file), ADR-014 B1 (the clock list
  of the golden corpus). Source of the list: the backend view of
  `analysis/detection-refactor/independent-reviews-2026-12-23.md`, group A, first item ("PR order: 1 orphan
  modules").
- Hard limits: no behaviour change; no file under `src/` other than the eight deleted ones changes; no other
  task is edited.

## 1. Context

ADR-101 §8.4 ends with: "Simplification proper [...]: [R] group A (orphan modules, ...). That list is [R]'s and
was not re-verified here." This ADR re-verifies the first item of group A and plans its removal. It is the first
step of the prune order of the review and the only one that needs no decision of ADR-101 §9: the operator, the
API and the stored data see nothing.

## 2. What was read (2026-12-23, working checkout, Grep and Read; the architect has no shell)

Nothing was run. `origin/main` was not fetched: the facts below are of the checkout the architect was given,
which the goal says matches `main`. The worker repeats the search on its own base and stops if it differs (D6).

| Module (`src/models/`) | Importers found outside the module | Imports from `src/` |
|---|---|---|
| `hour_of_day_residual.py` | none, tests included | `src.config` only |
| `anomaly_embedding.py` | `tests/models/test_anomaly_embedding.py:23`; `tests/models/test_inference_enriched.py:15`; by name in `tests/parity/_golden_corpus.py:257` | `src.config` only |
| `explainability.py` | `tests/unit/test_explainability.py:8` | none |
| `postprocessing.py` | `tests/unit/test_postprocessing.py:5` | none |
| `baseline_analyzer.py` | `tests/models/test_baseline_analyzer.py:4` | none |
| `anomaly.py` | `tests/unit/test_explainability.py:7` | none |
| `embedding_utils.py` | `tests/models/test_embedding_utils.py:17` | `src.config` only |
| `checkpoint_manager.py` | `tests/models/test_training.py:7`; `tests/models/test_checkpoint_manager.py:8` | `src.config` only |

Searches, over the whole checkout except `docs/` and the frozen `AGENT_MEMORY.md`:

- the eight module names as words (covers `src.models.<name>`, `from .<name> import`, strings, path forms);
- `from src.models import` (one hit in `src/`: `scoring/window_stages.py:97`, `bocpd_detector`) and
  `from . import` / `from .<name> import` for the eight names (no hit);
- `import_module` and `__import__` (no hit in `src/`; in `tests/` the only one that reaches a listed module is
  the golden-corpus clock list);
- the public class names (`AnomalyEmbedding`, `EnrichedAnomalyResult`, `SHAPExplainer`, `BaselineAnalyzer`,
  `CheckpointManager`, `HourOfDayResidualDetector`): outside the modules and their tests, one hit, a docstring
  sentence in `src/models/inference.py:121`;
- the function names of `postprocessing.py` and `embedding_utils.py`, and `\bAnomaly\b` as a class: no caller in
  `src/`, `scripts/`, `web/`.
- The eight names do not occur in `web/`, `scripts/`, `alembic/`, `docker/`, `.github/`, `.coveragerc` or
  `.agents/tasks.json`. No coverage threshold is configured (`.coveragerc` has none; no `--cov` flag in
  `.github/` or `scripts/`), so removing fully covered modules cannot trip a gate.

Not read: files ignored by git; `docs/` for prose that describes these modules (a Grep of `docs/` for the module
file names found none).

## 3. Decisions

### D1. Delete all eight modules in one task

One pull request, deletions only under `src/`. The eight modules import nothing from each other except through
tests, and nothing in `src/` imports them, so the order of deletion does not matter and splitting them would
give eight verifier runs for the same proof.

Trade-off: the code is lost from the tree (`git` keeps it). Three of the modules were written for features that
never shipped (embedding similarity and clustering, "SHAP" explanations by lookup table, a per-hour residual
detector). If one is wanted later it is restored from history and wired on purpose, under the taxonomy of
ADR-101 (one type, one owner).

### D2. Their own unit tests go with them

Deleted: `tests/models/test_anomaly_embedding.py`, `tests/unit/test_explainability.py`,
`tests/unit/test_postprocessing.py`, `tests/models/test_baseline_analyzer.py`,
`tests/models/test_embedding_utils.py`, `tests/models/test_checkpoint_manager.py`. The CI test count drops; no
target count is briefed (the worker reports the number of tests removed as measured).

### D3. `tests/models/test_training.py` is deleted, not edited (differs from the goal's wording)

The goal says to edit it "minimally so it no longer imports" `checkpoint_manager`. The file was read in full
(141 lines): every one of its tests constructs `CheckpointManager`, and nothing in it touches
`src/models/training.py` despite the file name. After removing the import nothing that can run is left. A file
of fixtures with no test is dead code in `tests/`, so the minimal edit that leaves a working file is deletion.

Alternative rejected: keep the file and skip its tests. A skipped test of deleted code can never run again.

### D4. `tests/models/test_inference_enriched.py` is kept; one test is re-pointed (differs from the goal's "if")

The goal allows deleting it "if it only tests the embedding". It does not: it tests
`AnomalyDetector.predict_batch_enriched` (`src/models/inference.py:111`), which is production code
(`src/api/routes/inference.py:105`, `src/api/services/upload_portions.py:569`, `score_backfill.py:210`,
`comprehensive_pipeline.py:2099`). Fourteen tests; one, `test_embeddings_match_encoder_mu` (:73-78), uses
`AnomalyEmbedding.embed_batch` as the reference for "the returned embedding is the encoder mean".

Decision: keep the test and its name, and compute the reference the way `embed_batch` did
(`anomaly_embedding.py:91-97`, `:269-276`): `detector.model.encode` on the float32 batch under
`torch.no_grad()`, taking `mu`. The import of `AnomalyEmbedding` (:15) goes. No other test of the file changes.

Trade-off: this is the one place where the task writes a few lines instead of deleting. The alternative, dropping
the test, would remove the only direct pin of the embedding contract of a production function, in a task whose
promise is "nothing changes". The verifier checks that the re-pointed test can fail (mutation in a scratch copy).

### D5. `tests/parity/_golden_corpus.py`: remove one line

`_CLOCK_MODULES` (:248-258) lists `"src.models.anomaly_embedding"`; `frozen_clock` (:261-269),
`tests/parity/test_clock_b1.py:77-78` and `test_clock_b1_batch.py:68-69` import each name and patch its
`datetime`. With the module gone the import fails, so line 257 is removed. No result moves: the module's only
clock read is a dataclass default (`anomaly_embedding.py:287`) of a class nothing on the three paths builds.
Proof in the acceptance: `tests/fixtures/` is unchanged and `tests/parity` passes.

### D6. The worker repeats the importer search first and stops on any non-test importer

The table of §2 is a reading of one checkout by Grep. The worker runs the search with `git grep` on its base
before the first deletion; a non-test importer (in `src/`, `scripts/`, `alembic/`, `docker/`, `web/`,
`.github/`, by import, relative import, string, `importlib` or registry) means status `blocked` and no change.
A test importer outside `files_scope` also means `blocked`: the scope is then wrong and the architect re-plans.
The verifier repeats the search independently.

### D7. Owner and scope

Owner: ml-engineer (`src/models/`). The nine test paths are in `files_scope` as the tests of this change
(`CLAUDE.md`, File ownership), `tests/parity/_golden_corpus.py` included: it is one line, and the deletion cannot
be merged without it. `files_scope` names exact files, no prefix.

## 4. Left alone on purpose (found while planning, not planned)

- `src/models/inference.py:121`: the docstring of `predict_batch_enriched` says its uncertainty convention
  "matches AnomalyEmbedding.embed_with_uncertainty". After the task the sentence names a class that no longer
  exists. It stays: the goal allows no change under `src/` beyond the eight deletions. A later ml-engineer text
  task can reword it.
- Constants in `src/config.py` read only by the deleted modules (for example `DEFAULT_EMBEDDING_CLUSTERS`,
  `EMBEDDING_CONFIDENCE_THRESHOLD`, the hour-of-day residual constants; the full list was not established). They
  become unused. Candidates for a later simplification task, with their own importer search and their tests in
  `tests/test_config.py`.
- `requirements*.txt`: libraries that only the deleted modules used, if any (`umap` is imported lazily in
  `embedding_utils.py:168`). Not checked; backend-engineer's files.
- Prose under `docs/` and the frozen `AGENT_MEMORY.md` that describes these modules: a doc owner reports drift;
  this task edits no doc.
- The rest of group A (Mahalanobis, the dead bias detector, CUSUM and EMA parts, upload window stages, ensemble,
  `FaultClassifier.classify`, the live LSTM-gate mode): each has a product importer or sits inside a product
  file. Not part of this ADR.

## 5. Risks

| Risk | Why it is small | What catches it |
|---|---|---|
| An importer the Grep did not see (dynamic name, script outside the searched roots) | Three kinds of search in §2; the module names are distinctive, except `anomaly`, which was also searched as `models.anomaly`, as a relative import and as the class `Anomaly` | D6 (worker), the verifier's own search, the collection check of the acceptance, the CI full suite |
| The checkout read differs from `origin/main` | The goal states the facts were re-verified on `main` today | D6 runs on the worker's base |
| The re-pointed test of D4 is vacuous | It compares two arrays computed by different code paths | The verifier's mutation check |
| The control set or the golden corpus moves | Neither imports a listed module, apart from the one name of D5 | Acceptance: `tests/fixtures/` unchanged, `tests/parity` and `tests/research/control_set` pass |

## 6. Limits of this ADR

- Nothing was run; no test result and no test count is claimed. Line counts of the modules are the goal's and
  were not re-counted.
- Whether `tests/research/control_set` and the tests that `scripts/agents/affected-tests.sh` selects by file name
  (`test_anomaly*.py` for the deleted `anomaly.py`) are green on `origin/main` today was not checked. If one
  fails the same way on `origin/main`, the worker reports it and stops; it does not fix it.
- The merge gate is the CI full suite, as always.

## 7. Task

`S1-ORPHANS` (ml-engineer, no dependency): the spec, acceptance and exact `files_scope` are in
`.agents/tasks.json`.
