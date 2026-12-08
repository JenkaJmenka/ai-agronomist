# Verify task {{id}} — {{title}}

You are the verifier. You see the spec, the acceptance criteria and the diff.
You do not see the worker's reasoning or report, and you must not look for it.
Worktree: `{{worktree}}` (branch `{{branch}}`).

## Spec
{{spec}}

## Acceptance criteria
{{acceptance}}

## files_scope
{{files_scope}}

## The diff
Read it yourself: `git -C {{worktree}} diff {{base}}...HEAD` and
`git -C {{worktree}} status --short`.

## Write your verdict
JSON to `{{done_file}}`, format in `{{main}}/.claude/agents/verifier.md`. Edit nothing else. Scripts: `{{main}}/scripts/agents/` (affected-tests.sh --full, venv-python.sh).
