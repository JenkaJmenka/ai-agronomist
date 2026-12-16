# ADR-079: Renumber the episode-views ADRs to ADR-077 and ADR-078, and their references in the EV stack

- Status: Accepted (plan amendment, 2026-12-16)
- Date: 2026-12-16
- Deciders: Eugene (goal of 2026-12-16: renumber 076 → 077 and 077 → 078, keep the slugs); architect (task split)
- Amends: ADR-077 (was ADR-076) §8, ADR-078 (was ADR-077)
- Tasks: EV-8 (backend-engineer), EV-9 (frontend-engineer) in `.agents/tasks.json`; the text of EV-1 .. EV-7 updated

## Context

The knowledge-base work landed its own ADR-076 on `origin/main`, so the number 076 is taken twice there: by the KB
ADR and by the episode-views ADR (`ADR-076-anomaly-page-episode-views-replace-the-score-timeline.md`), whose
amendment took 077 (`ADR-077-ev-4-scope-includes-the-feedback-e2e-spec.md`). The KB ADR merged first, so the
episode-views pair moves. This was stated by Eugene in the goal; the architect did not inspect `origin/main` (no
shell in this session) and did not see the KB ADR-076 in the main checkout or in `.claude/worktrees/EV-7`.

References to the two numbers, read 2026-12-16 (`.claude/worktrees/EV-7`, which holds the whole EV stack; ripgrep for
`ADR-07[67]`, also case-insensitive variants `adr 076`, `ADR076`: none):

- No `ADR-077` reference exists in the stack's code. Every `ADR-076` reference there belongs to the episode-views
  work: no KB ADR-076 file or reference is in the stack (its base predates the KB ADR).
- Backend (`src/`, `alembic/`, `tests/`): 23 lines in 12 files (listed in EV-8).
- Web (`web/`): 14 lines in 12 hand-written files (listed in EV-9), plus 5 lines in `web/lib/api-types.gen.ts` and
  5 in `web/openapi.json`. Those two are generated from backend docstrings and `Field(description=...)`
  (`openapi-drift.yml` regenerates and diffs them), so they change only by regeneration after EV-8.
- Main checkout: only the two ADR files and the EV-1 .. EV-7 text and the goal in `.agents/tasks.json`.

## Decision

1. **Files.** `docs/architecture/ADR-077-anomaly-page-episode-views-replace-the-score-timeline.md` and
   `docs/architecture/ADR-078-ev-4-scope-includes-the-feedback-e2e-spec.md` hold the two ADRs with their headings and
   cross-references renumbered (ADR-078 now amends ADR-077 and cites ADR-077 D3). The architect also added one
   "Amended by" / "Renumbered" header line to each and the rows EV-8, EV-9 to ADR-077 §8. No decision of either ADR
   changes.
2. **Task text.** Every `ADR-076` in EV-1 .. EV-7 and in the goal becomes `ADR-077`, every `ADR-077` becomes
   `ADR-078` (EV-4 only). EV-7's notes say the head of the stack is now EV-9. Status, passes and attempts are untouched.
3. **Code, two tasks on top of the stack.** One owner per task (`CLAUDE.md` ownership): EV-8 (backend-engineer,
   `src/`, `alembic/`, and the tests of the stack's own change under `tests/`, as EV-1 and EV-2 did) on `agent/EV-7`;
   EV-9 (frontend-engineer, `web/`) on `agent/EV-8`. EV-9 regenerates the OpenAPI snapshot with the EV-3 commands
   (never hand-edited). EV-9 becomes the head of the stack and the pull request.
4. **Comment-only rule.** In the listed files the only change is the text `ADR-076` → `ADR-077` (and `ADR-077` →
   `ADR-078`, of which there is none today) in lines the EV stack added. No other character changes. The replacement
   has the same length, so no line moves. Docstrings, comments, `Field(description=...)` strings and test titles
   (the vitest `describe` title in `web/features/anomalies/api/episodes.test.ts:145`) are the only kinds of text
   touched; no assertion, no behaviour, no test body changes. The OpenAPI descriptions change by the same text.
5. **No rewrite of history.** Earlier commits of EV-1 .. EV-7 keep the old number in their messages; the done files
   and verdicts in `tasks/done/` are not edited.

## Trade-offs

| Option | For | Against |
|---|---|---|
| **Renumber the EV pair and the code references (chosen)** | One number, one ADR, everywhere; a reader of `ADR-077 D1` in a docstring finds the right file | Two extra tasks; `web/openapi.json` and the types change by text only |
| Renumber only the two ADR files, leave the code saying ADR-076 | No code task | Every docstring then points to the KB ADR-076; silent wrong references |
| Renumber the KB ADR instead | EV stack unchanged | The KB ADR is already on `origin/main` and referenced there; Eugene chose the EV pair |
| Fold the renames into EV-7 or a single task | One task | Spans two owners (`src/` backend, `web/` frontend); forbidden by the ownership rule |

## Consequences

- The EV stack's pull request is `agent/EV-9`. The orchestrator merges no base before that task's verifier PASS.
- EV-8 alone leaves `openapi-drift` red on `agent/EV-8` (the descriptions changed, the snapshot not yet); EV-9 fixes
  it. The drift check is acceptance of EV-9, not of EV-8.
- **Open, for the orchestrator:** this session had no shell, so the two old files
  `docs/architecture/ADR-076-anomaly-page-episode-views-replace-the-score-timeline.md` and
  `docs/architecture/ADR-077-ev-4-scope-includes-the-feedback-e2e-spec.md` still exist in the main checkout and must
  be removed with `git rm` in the architect-plan commit (they are byte-for-byte superseded by the new files, apart
  from the renumbering). Until then the number 077 exists twice in the checkout.
- `origin/main` was not inspected: whether 077 .. 079 are free there was not checked; the goal says only 076 is
  taken twice.
