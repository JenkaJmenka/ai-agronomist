# ADR-095: AG3-1 review notes N1 to N6 applied in the same PR (AG3-R, PR 354)

- Status: **Accepted, 2026-12-22.** Planned as task `AG3-3`.
- Date: 2026-12-22
- Deciders: Eugene (the goal: every review note goes in the same PR, and N1 is done before the paid AG3-2 run; the
  merge); architect (everything below)
- Amends: ADR-094 §4.2 (the resume identity now includes the price), §4.3 (the price must be above 0; one token
  rule), §4.4 (the report's cost comes from the run meta and carries the failed-call caveat).
- Review: `docs/review/claude-project-thread-75x6lh.md` (AG3-1, PASS WITH NOTES, 2026-12-19). That review cites
  line numbers of its diff. The references below are to the files on the AG3-1 branch in the working checkout,
  read on 2026-12-22.
- **Number.** 095 is the next free number. `docs/architecture/ADR-09*` here runs to 094, and the Glob
  `**/docs/architecture/ADR-09[5-9]*` found nothing (2026-12-22). I did not list `origin/main` because I had no
  shell. Before committing, the orchestrator runs `git ls-tree --name-only origin/main docs/architecture/ | grep
  ADR-095`. If that prints anything, this file takes the next free number.

## 1. Context

The review passed AG3-1 and left six notes. N1 is the one that matters for safety. AG3-2 runs 95 paid calls under
a hard ceiling of USD 20, and today a `--resume` with a lower price, or a price of 0, weakens that ceiling or turns
it off. Eugene's rule is that every note goes in the same PR. Every edit point is under
`tests/research/ai_review_eval/` (qa-engineer, the `tests/` row). The goal also requires that no file under
`tests/research/kb_eval/` changes. So one task, `AG3-3`, stacks on `agent/AG3-1` with no `depends_on`. This is
the AG4-2 / ADR-093 pattern: the orchestrator merges `agent/AG3-3` into the PR 354 branch only after the
verifier passes it (lessons.md, T3). `AG3-2` now depends on `AG3-3` as well, so the paid run starts only after
the fixes are on `origin/main`.

## 2. Decisions, note by note

| # | Note | Decision | Trade-off |
|---|---|---|---|
| N1 | Resume accepts another price; a price of 0 is accepted (`run.py:116`, `:321`, `:481-488`, `:589-590`) | **(a)** `price_input` and `price_output` join `IDENTITY_KEYS` and the `identity` dict (`run.py:546-553`). They go in as `float(pin)` and `float(pout)`, which is the form the meta already writes. The separate `price_input` / `price_output` lines of `write_meta` (`:589-590`) are dropped because `**identity` now writes them under the same key names. A resume with another price is refused (exit 2, `refused:` line naming the key) before any file is touched, as the other identity keys already are. **(b)** `_price` accepts only a finite value strictly above 0. It refuses `0`, negative values, `nan`, `inf`, `-inf` and `1/0`, and argparse exits 2 with nothing read or called. `Fraction` already raises on `nan`/`inf`, but the rule is stated and tested so that a later parser change cannot drop it. | A console price that changes between segments now forces a fresh run, not a resume. That is intended, because the meta keeps one price for the whole run. |
| N2 | A null token count is counted three ways (`run.py:340-351` bound; `:598-601` and `score.py:227-228` as 0) | **One rule: a record without a token count is counted at its bound.** A null input count is the call's estimate (`inputs.tokens[episode_id]`), and a null output count is `MAX_OUTPUT_TOKENS`. The ceiling has to use that rule, so it is the only safe one. In `run.py`, one helper gives a record's `(input, output)` tokens under that rule. `spend()` and the meta's `tokens` both use it, and `tokens` gains `records_without_counts` (an int). The values in the verdict file stay as measured (null stays null). `score.py` cannot compute the estimate because it has no cards, so its `cost.input_tokens`, `cost.output_tokens` and `cost.usd` are **taken from the meta** (`tokens.input`, `tokens.output`, `spend_usd`), and `cost.records_without_counts` is counted from the verdict file. A meta without these fields as numbers is refused (exit 2). The Markdown cost line says how many records were counted at their bound. | The report no longer recomputes cost from the verdict file. It shows the runner's figure, so the report and the meta always agree. **Open for Eugene:** AG3-2 acceptance 4 sums the verdict file's tokens. It holds exactly when `records_without_counts` is 0. The goal does not allow AG3-2 to change, so its verifier will see a mismatch if a null record ever occurs, and the report shows that count. |
| N3 | Failed calls are not in `spend_usd` | One constant `SPEND_NOTE` in `run.py`: **"spend_usd covers recorded answers only; a failed call may still be billed by the provider; the provider's bill is the authority."** The runner prints it on stderr as the last line of every live run that reached its calls (exits 0, 1 and 3). `score.py` imports it and writes it as `cost.note` in the JSON and as a line of the Markdown cost section. It also writes `cost.failed_calls` from the meta's `calls.failed`. | The figure stays a lower bound of the bill, and now it says so wherever it appears. The note contains no gate word (`test_report_has_no_gate_word` still applies). |
| N4 | Four helpers copied from `run_ab.py` (`run.py:294-306`, `:362-373`) | **Imported, no copies kept.** `_non_empty`, `check_egress_all`, `_failure_kind` and `_fatal_cause` come from `tests.research.kb_eval.run_ab` (`run_ab.py:679`, `:751`, `:965`, `:972`), and so does `_ends_without_newline` for N6 (`:724`). The local `FATAL_HTTP_STATUS` (`run.py:106`) goes, because run_ab's own `(401, 403)` (`run_ab.py:208`) is the one in use. `check_egress_all` reads only `.episode_id` of each planned call and `.packs` of the inputs, and both exist here. Its `run_ab.Refused` is already caught by `main` (`run.py:635`), so the `refused:` line and exit 2 stay the same. No file under `tests/research/kb_eval/` changes. The goal's fallback (keep copies and record that in ADR-094) is not needed. If an import fails at runtime, the worker stops and reports and does not restore a copy. | Static types differ (`run_ab.Inputs` vs this package's `Inputs`). No CI job runs a type checker over `tests/` (Grep of `.github/` for `mypy`: none, 2026-12-22). Duck typing is accepted for research code. |
| N5 | Only `Blocked` is caught in `cards.main` (`cards.py:322-342`) | `cards.main` also catches `Exception` (not `BaseException`) from its first input read (`:323`) to its last file write (`:375`). It prints **one** stderr line, `error: <ExceptionClass>; nothing more is printed because the text can quote channel levels`, without the exception's text, chained causes or a traceback, and returns `EXIT_ERROR = 1`. `Blocked` keeps exit 3. The `finally` blocks in `run()` (`:253-262`) still run first. | A real bug in the upload now shows only its class name. The operator re-runs under a debugger outside the repository to see the rest. That is the price of keeping channel levels out of the AG3-2 report. |
| N6 | A torn last line in `--verdicts` blocks `--resume` (`run.py:556` uses `run_ab.read_records`, which raises on any non-JSON line) | On `--resume` only: when `--verdicts` does not end in a newline (`run_ab._ends_without_newline`), its last line is **torn**. It is skipped whether or not it parses, and one stderr line warns `warning: the last line of --verdicts has no newline; it is skipped and its call is made again`, with no line content. Every other line is read as before, and a non-JSON line elsewhere is still refused (exit 2, every file keeps its bytes). **Repair:** the torn bytes are cut from `--verdicts` (truncate to just after its last newline, or to 0 bytes) only after every refusal has passed, right before the first meta write of the segment, so a refused resume still leaves every file unchanged. If `--raw-out` does not end in a newline, one `\n` is written to it before its first new line. Raw lines are read by no tool, and the raw file stays outside the repository. | Redoing one paid call (about USD 0.05) is cheaper than deciding whether a line that lost only its newline is whole. Truncating is needed because the file is opened in append mode, so the next record would otherwise join the torn bytes. |

## 3. Consequences

- PR 354 carries AG3-1 plus AG3-3. The merge gate is the CI full suite, as for AG3-1. The new tests run in it
  (`testpaths = tests`).
- The run meta keeps its key names. `price_input` and `price_output` are still top-level keys and now also part
  of the identity. `tokens` gains `records_without_counts`. AG3-2's acceptance 2, 3, 5 and 7 are unaffected.
  Acceptance 4: see N2.
- `AG3-2` now depends on `AG3-1` and `AG3-3`. Nothing else in AG3-2 changes. The review also proposed two
  brief notes for AG3-2's brief (N3, the stated `spend_usd` caveat; N5, report a traceback by class only).
  After AG3-3, the code does both, so the brief does not need them.
- No change under `src/`, `kb/`, `web/`, `tests/research/kb_eval/` or `tests/research/product/`.
