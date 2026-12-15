# ADR-070: KB-6 review notes N1-N6 are applied in the same PR (task `KB-6r`)

- Status: Accepted for build (2026-12-15). Eugene's standing rule and goal brief: every note of
  `docs/review/agent-KB-6.md` (PASS WITH NOTES, PR 315) is applied in the same pull request, not deferred;
  one task `KB-6r`, stacked on `agent/KB-6`.
- Date: 2026-12-15
- Deciders: Eugene (all notes in the same PR; one task; base `agent/KB-6`; N5 "fence, minimal and tested, or
  record why not" left to the architect); architect (how each note is applied, below)
- Follows: ADR-066 §15.5 (the gate in the web app). **D5 changes one sentence of the plan of `KB-6a`**
  ("Do not edit the generic route"); no decision of ADR-066 is reversed. ADR-066 §15.5 and §17 item 3 carry a
  pointer to this file.
- Tasks: `KB-6r` (frontend-engineer). Every other task is unchanged.
- **Number.** 069 is the highest ADR in this checkout and no `ADR-07*` exists in any worktree under
  `.claude/worktrees/` (Glob), so this is 070. `origin/main` was not listed (the architect has no shell).
  Before the commit the orchestrator runs
  `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep 'ADR-070'`; it must print
  nothing, otherwise this file takes the next free number.

## 0. What was read, what was not run

No shell: no test, no build, no git command ran. Everything about runtime behaviour is from reading.

Read on 2026-12-15 in the worktree `.claude/worktrees/KB-6` (its `HEAD` is `refs/heads/agent/KB-6`; the commit
was not read, and whether the worktree equals the pushed branch was not checked). **All `file:line` references
here and in `KB-6r` are of that tree.**

- `docs/review/agent-KB-6.md` (whole file).
- `web/app/api/bff/_lib/kbReviewRouteHandler.ts` and its test, `_lib/forwardToUpstream.ts`,
  `web/app/api/bff/[...path]/route.ts` and `route.test.ts`, `web/app/api/bff/kb/review/[...path]/route.ts`,
  `web/lib/auth/db.ts`, `web/lib/auth/schema.sql`, `web/lib/auth/tenantClaim.ts`, `web/lib/profileLog.ts`,
  `web/features/kb-review/api/kbReview.ts`, `components/ChunkHistory.tsx`, `components/ChunkDetail.test.tsx`,
  `web/vitest.config.ts`, `web/AGENTS.md` (whole files).
- In the main checkout: `src/api/routes/kb_review.py` (Grep: the three routes and `row_id: str`),
  `src/db/models.py:1821` (`kb_chunks.id` is `String(36)` with a UUID default), ADR-066 §15 to §17,
  `.claude/hooks/pre_tool_use.py:86-95` (scope entries are compared as plain paths, so `[...path]` is safe in
  `files_scope`).

Not read or not known:

- **How Next 16 hands a catch-all parameter to the route** (decoded or not, for `%2F`, `%5C`, `%2e`). The
  review could not read it either. D1 and D5 are built to hold in both cases.
- How the API server treats an encoded `/` in a path. The architect believes uvicorn percent-decodes the path
  once before routing and that Starlette does not collapse `..`; unverified. D5 decodes once for that reason.
- Whether `auth.kb_reviewers` already exists in production (ADR-066 §17 item 3 is a manual step).
- `web/proxy.ts` beyond a Grep; the e2e spec.

## 1. The six notes

| Note | Severity | What it says | Disposition |
|---|---|---|---|
| N1 | Medium, security | The path guard refuses only whole `""`, `.`, `..` segments; an encoded `/` or `\` may carry the review key out of `/api/kb/review/` | **D1** |
| N2 | Low | The default `reviewApiKey` never runs in a test, so a fallback to `API_KEY` would pass | **D2** |
| N3 | Low | A failed reviewer lookup is swallowed without a log line | **D3** |
| N4 | Low | An email stored with capitals or spaces never matches | **D4** |
| N5 | Info | The generic route does not fence off `kb/review/*` | **D5**: fenced |
| N6 | Info | `ChunkHistory` sorts `created_at` as a string | **D6** |

## 2. Decisions

### D1. N1: an allow-list per segment, not a deny-list

`isUnsafeSegment` (`kbReviewRouteHandler.ts:47-49`) refuses three exact strings; `:116` joins the segments
unencoded and `forwardToUpstream.ts:36` resolves the result with `new URL`. The WHATWG parser does more than
resolve `..`: for http it reads `\` as `/`, reads `%2e%2e` as `..`, and **removes tab and newline characters
before parsing**, so `".\n."` is a dot segment too. A list of forbidden characters has to know all of that.

**Rule.** A segment is forwarded only when it matches `^[A-Za-z0-9_-]{1,128}$`. Anything else, and an empty
path, is 404 with nothing forwarded. The check stays where it is in the order of ADR-066 §15.5
(405, 401, 503, 403/503, then 404).

- The three review routes need no more: `chunks`, `chunks/{row_id}`, `chunks/{row_id}/decision`, and `row_id`
  is a UUID (`src/db/models.py:1821`). No dot, no percent sign, no slash, no backslash and no control
  character passes, so no input can make `new URL` change the path, whether Next decodes the parameter or not.
- The rule lives in one pure function, `kbReviewApiPath(path)`, in a new module
  `web/app/api/bff/_lib/kbReviewPath.ts` that D5 shares.

| Option | For | Against | Choice |
|---|---|---|---|
| Allow-list of characters per segment (chosen) | Closed against every form above and against ones nobody listed; one regular expression | A later review route with another character in its path needs this line changed; a chunk row id in another form would be refused (STEP 0 of `KB-6r` checks) | **yes** |
| The review's fix: `encodeURIComponent` per segment plus refusing `/` and `\` | Keeps any id form working | Two mechanisms; the encoded form reaches the API, which decodes it again (unverified how), so the argument moves to another server | no |
| Also assert `new URL(...).pathname.startsWith("/api/kb/review/")` before forwarding | A second lock | With the allow-list no input reaches it, so no test can make it fail; an untestable guard is not added (lessons.md, vacuous tests) | no |
| Leave it: impact is small today | Nothing to build | The review key is a security control with a stated boundary; a second scope on that credential would turn the gap into privilege escalation | no |

### D2. N2: the default key dependency is tested

One new case builds the handler **without** `reviewApiKey`, so `() => process.env.KB_REVIEW_API_KEY`
(`kbReviewRouteHandler.ts:43`) runs: with `API_KEY` set and `KB_REVIEW_API_KEY` empty the answer is 503 and
nothing is forwarded; with `KB_REVIEW_API_KEY` set, the forwarded `apiKey` equals it and not `API_KEY`. The
existing case keeps its name and assertions. The mutation "fall back to `API_KEY`" must now fail a test.

### D3. N3: one log line with the error's name and code, nothing else

`catch { return 503 }` (`:84-85`) becomes a catch that writes one `console.error` line and then answers as
today. The line holds the fixed words `kbReview: reviewer lookup failed`, the error's `name`, and its `code`
when that is a short string of letters, digits and underscores (PostgreSQL's SQLSTATE such as `42P01` for a
missing table, Node's `ECONNREFUSED`, `ERR_INVALID_URL`).

**Not logged: the message, the stack, the error object, the email.** The review suggests
`console.error("...", err)`. That prints the whole object: an invalid `AUTH_DATABASE_URL` makes Node raise an
error whose `input` property is the URL, password included, and a driver message may quote a host or a user.

- Cost: less detail than a message. The code tells the three cases apart that the review names (wrong URL or
  server down, missing table, wrong password). If that proves too little, the next step is an allow-list of
  message patterns, not the raw message.
- `console.error`, not `emitProfileLog`: the profile logger is silent unless `PROFILE_LOGGING_ENABLED` is on
  (`web/lib/profileLog.ts:38`), and this line must reach the log always.
- The response body stays `{detail: "Reviewer lookup unavailable"}`: the browser learns nothing more.

### D4. N4: both sides of the match are trimmed and lowercased

- **Query side** (`web/lib/auth/db.ts:66`): `where lower(btrim(email)) = $1`, with the parameter trimmed and
  lowercased as today. A row typed as `Reviewer@Grovsen.com` now matches. This is the fix that always works,
  whatever the table holds.
- **Table side** (`web/lib/auth/schema.sql:75-78`): the `create table` statement gains
  `check (email = lower(btrim(email)))`, and the comment says how an email is stored. Why both: the primary
  key is on the raw text, so `A@x` and `a@x` could be two rows for one person, and removing one would leave
  the role in place, against "a removed row stops working at once" (ADR-066 §15.5).

| Option | For | Against | Choice |
|---|---|---|---|
| Normalise in the query and constrain the table (chosen) | Works on an existing table; a new table cannot hold the duplicate | The expression does not use the primary-key index (a table of a handful of rows); `create table if not exists` adds no constraint to a table that already exists | **yes** |
| Constraint only (the review's first suggestion) | Index used | Does nothing where the table already exists; an operator's typing mistake becomes an insert error only on new installs | no |
| A runbook line only | No code | The failure stays silent (403 with no reason) | no |

- Limits, accepted: `btrim` removes spaces only, JavaScript's `trim()` removes every whitespace character, so
  a stored email with a trailing tab still never matches. If the table already exists, the constraint is
  absent there; ADR-066 §17 item 3 now tells the person who fills the table to store lowercase.
- **Not changed: `auth.user_tenants` and `getTenantIdForEmail`** (`db.ts:51-57`). The review says it has the
  same trait, but it is the sign-in path of every operator, it is not in the diff under review, and the note's
  action is about the reviewer list. Open point 3.

### D5. N5: the generic route refuses review paths

The KB-6a plan forbade editing `web/app/api/bff/[...path]/route.ts`, and the review therefore asked for
nothing. That rule was a scope limit of one task, not a decision. **It is lifted for one check.**

**Rule.** The generic route answers 404 `{detail: "Not found"}` and forwards nothing when the path it would
send resolves to `/api/kb/review` or below. "Resolves" means: the path name that `new URL("/api/" + joined
path, base)` yields (the computation of `forwardToUpstream.ts:36`), percent-decoded once, with repeated
slashes read as one, compared without regard to case. The test is the pure function
`isKbReviewUpstreamPath(apiPath)` in `_lib/kbReviewPath.ts`.

- *Why:* ADR-066 §15.2 option (c) promises two independent checks, the scope on a separate key and the
  reviewer list. A request that reaches the generic route with a review path skips the list; only "the general
  key has no `kb_review` scope" still holds, and that is a setting in `API_CREDENTIALS_JSON`, kept by hand.
  The fence makes the web side hold on its own.
- *Why this form:* the same open question as N1 (does Next decode `%2F`) decides which inputs can arrive, so
  the check looks at what would be sent, not at the segments.
- 404, like the dedicated route's own refusal; placed after the existing 401 check, before anything is read
  from the request body.
- Stricter than the API in three ways (case, repeated slashes, one decoding): each can only refuse a path the
  API would not have served as a review route. A normal path never matches: `kb/reviewers` and `kb/search`
  pass (the tests pin it).

| Option | For | Against | Choice |
|---|---|---|---|
| Fence in the generic route, on the resolved path (chosen) | The web app's two checks no longer depend on a credential setting; a dozen lines and a table of cases | One more rule in the route every page uses; a mistake in it could refuse a normal call (the existing six tests of `route.test.ts` and two new pass-through cases guard that) | **yes** |
| Record why not, and a runbook check that the general key never carries `kb_review` (the review's action) | No code in the shared route | The protection is a sentence a person must remember at every credential change | no; the runbook check is kept **as well** (ADR-066 §17 item 3) |
| Fence in `web/proxy.ts` | Before any route | Not read by the architect; the matcher sees the raw URL, where the encoded forms differ again | no |

**Not solved, on purpose:** the generic route still forwards a path that resolves **outside `/api/`**
(`../../x`) with the general key. That is older than this PR, is not one of the six notes, and has its own
blast radius (every route of the app). Open point 2.

### D6. N6: the history is sorted by time, not by text

`ChunkHistory.tsx:16` compares the strings. It becomes a comparison of `Date.parse` values, newest first;
when either value is not a date, or both are equal, the string comparison of today decides, so the order is
always defined. The displayed text (`:34`) is not changed. A test uses two times with different offsets,
which the string order gets wrong.

### D7. One task, one owner, stacked on `agent/KB-6`

Every edit point is under `web/` (frontend-engineer in the ownership table of `CLAUDE.md`). No `src/` file is
needed: the API is not changed. So one task, `KB-6r`, no split.

- `base_ref: agent/KB-6`, `depends_on: ["KB-6"]`: the branch joins PR 315; `dispatch.sh` accepts the
  dependency because `agent/KB-6` is the base (the pattern of `KB-3r`).
- The orchestrator does not merge `agent/KB-6r` into `agent/KB-6` before the verifier PASS (lessons.md, T3).

## 3. Consequences

- PR 315 gains one branch: one new module with its test, two new test files, and edits to seven existing
  files, all under `web/`. No route added, no dependency, no `openapi.json` change, no API change.
- A review call whose path holds a character outside letters, digits, `_` and `-` is now 404 at the BFF.
- A call to `/api/bff/kb/review...` that Next would hand to the generic route is 404 there instead of the
  API's 403.
- A failed reviewer lookup writes one line to the web service's log.
- `schema.sql` changes inside a `create table if not exists` statement: re-running the file on a database
  that has the table changes nothing there.
- Whether the change needs a second review pass is the orchestrator's and Eugene's call.

## 4. Open points

1. How Next 16 decodes catch-all parameters is still unread. D1 and D5 do not depend on it; the worker reads
   `node_modules/next/dist/docs` (as `web/AGENTS.md` requires) and reports what it finds.
2. The generic route forwards paths that resolve outside `/api/` with the general key (D5, last paragraph).
   Not planned; Eugene decides whether it becomes a task.
3. `auth.user_tenants` matches emails as stored (D4). Not planned.
4. If `auth.kb_reviewers` already exists in production, the constraint of D4 is not there; adding it is one
   `alter table` by hand, or nothing, since the query normalises.
5. The runbook entry of ADR-066 §17 item 3 (devops-lead, `docs/runbooks/`) is still not a task; it now has two
   more lines to carry (emails lowercase; the general key never carries `kb_review`).
