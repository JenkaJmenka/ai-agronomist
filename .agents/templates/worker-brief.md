# Task {{id}} — {{title}}

You are the {{assignee}} agent. Model: {{model}}. Attempt: {{attempt}}.
Worktree: `{{worktree}}` (branch `{{branch}}`). Work only there.

## Goal
{{spec}}

## Read first
- `{{main}}/.agents/rules/common.md`, `{{main}}/.agents/rules/worker.md`, `{{main}}/.agents/lessons.md`
- The files named in the goal, and anything they import that you change.
{{context_files}}

## files_scope — you may edit ONLY these
{{files_scope}}
The PreToolUse hook blocks writes outside this list. If the real edit point is
outside it, stop and report.

## Acceptance criteria
{{acceptance}}

## Commands to run before you finish
- `{{main}}/scripts/agents/affected-tests.sh --full` (foreground)
- every command named in the acceptance criteria
{{retry_evidence}}
## Output format
Write your report as JSON to `{{done_file}}`:
`{"agent":"{{assignee}}","task":"{{id}}","status":"done"|"failed"|"blocked","summary":"<=3 sentences","measured":{"name":"value"},"git_status":"<raw git status --short>"}`
Do not claim tests passed: the verifier decides that.

## Stop condition
Stop when every acceptance criterion is met and the commands above are green,
or when you are blocked. If blocked: write `"status":"blocked"` with the reason.
Do not guess, do not widen scope, do not change the acceptance criteria.
