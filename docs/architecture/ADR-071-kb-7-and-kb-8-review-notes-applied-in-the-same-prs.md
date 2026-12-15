# ADR-071: The KB-7 and KB-8 review notes are applied in the same pull requests (tasks `KB-7r`, `KB-8r`)

- Status: Accepted for build (2026-12-15). Eugene's standing rule and goal brief: every code-review note is
  applied in the same pull request, none deferred by choice. Two fix tasks, each stacked on its branch.
- Date: 2026-12-15
- Deciders: Eugene (all notes in the same PR; `KB-7r` on `agent/KB-7` inside the KB-7 file set; `KB-8r` on
  `agent/KB-8` inside `kb/` and `tests/api/kb/`; the three architect items of §4 B6, B7 and §5); architect
  (how each note is applied, below)
- Follows: ADR-068 (the Voyage embedder) and ADR-069 (the seed content). **Changes three sentences of
  ADR-069** (D3 last bullet, D4, D5: §5 below) and **adds two rules to ADR-068** (D4 key form, D5 pause
  length: §2 A1, A5). **Corrects one figure** in ADR-048 §9.1 and ADR-061 §4 (§5). Each of the four files
  carries a pointer to this one. The pattern is ADR-067 and ADR-070.
- Tasks: `KB-7r`, `KB-8r` (both backend-engineer). Every other task is unchanged.
- **Number.** 070 is the highest ADR in this checkout and no `ADR-071*` exists in any worktree under
  `.claude/worktrees/` (Glob), so this is 071. `origin/main` was not listed (the architect has no shell).
  Before the commit the orchestrator runs
  `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep 'ADR-071'`; it must print
  nothing, otherwise this file takes the next free number.

## 0. What was read, what was not run

No shell: no test, no git command and no Python ran. Everything about behaviour is from reading.

Read on 2026-12-15:

- `docs/review/agent-KB-7.md` and `docs/review/agent-KB-8.md` (whole files, main checkout).
- In the worktree `.claude/worktrees/KB-7` (the commit was not read; whether it equals the pushed branch was
  not checked): `src/api/services/kb/voyage.py`, `settings.py`, `embedder.py` (whole), `egress.py:1-40`,
  `tests/api/kb/test_voyage_embedder.py` (whole), `docs/handoff/kb-embedder.md` (whole). **All `file:line`
  references of `KB-7r` are of that tree.**
- In the worktree `.claude/worktrees/KB-8` (same caveat): every file under `kb/` (whole),
  `tests/api/kb/test_seed_content.py` (whole), `tests/research/results/relation_graph.md:1-45` and `:191`,
  `src/config.py:1637-1645`, `:3015`, `:3149-3152`, `:3183`. **All `file:line` references of `KB-8r` are of
  that tree.** The review cites line numbers of its diff file for the test (`:1026`, `:1063`, `:1116`); in
  the file they are `:148`, `:184`, `:240`.
- In the main checkout: ADR-068, ADR-069, ADR-070 (whole), ADR-067 `:1-40`, ADR-048 §9.1 (`:427-467`),
  ADR-061 (backlog-36 file) §1 (`:35-69`) and §4 (`:128-149`), ADR-066 by Grep for `licence_status`
  (`:200-201`, `:895`, `:914`), `scripts/agents/dispatch.sh` by Grep for `base_ref`, the tasks `KB-3r` to
  `KB-6r` in `.agents/tasks.json`.

Not read or not known:

- Whether Voyage sends a `Retry-After` header (A5). The header is standard HTTP; nothing about Voyage is
  claimed.
- How `httpx` behaves for a header value with a newline or a non-ASCII character. The review did not run it
  either (S-1). A1 makes the question moot: such a key no longer reaches `httpx`.
- ADR-016 §4.2 and ADR-055 §4 (B3 has the worker read them), ADR-061 §11 (B1).
- Where the goal's remark about "194 more false" came from: it is in neither review file. The two sentences
  and the table were read, and the remark is right (§5).

## 1. The KB-7 notes (`docs/review/agent-KB-7.md`, PASS WITH NOTES)

| Note | Severity | What it says | Disposition |
|---|---|---|---|
| S-1 | low | Whitespace in `VOYAGE_API_KEY` is not normalised; a pasted newline ends as "connection error" | **A1** |
| C-1, and the verifier's defect | low | An integer too large for a float raises `OverflowError`, which escapes as a traceback | **A2** |
| C-2 | low | `except httpx.HTTPError` throws away the error class; the line and `HTTP 3xx` are missing from the handoff | **A3** |
| C-3 | info | Nothing calls `close()`; no context manager | **A4** |
| C-4 | info | Fixed backoff, no `Retry-After`, no jitter | **A5**: `Retry-After` honoured, capped; no jitter, with the reason |
| T-1 | low | `value = None` after `value = int(...)`; `Optional` in one file and `X \| None` in the other | **A6** |
| Q-1 | low | Untested branches: four answer checks, connection error, request failed, exhaustion on a status, the retry WARNING line | **A7** |
| Documentation | - | Accurate apart from the gaps of S-1 and C-2 | with A1, A3, A4, A5 |
| Performance (three remarks) | - | The email pattern is quadratic at worst on 2257 characters; earlier batches are paid for when a later one fails; synchronous calls | No change asked. Each is the documented trade-off of ADR-068 D5 and D6 and the review calls each acceptable. Nothing to apply |

## 2. Decisions for `KB-7r`

### A1. S-1: the key is trimmed, a blank key is unset, any other odd character is a configuration error

One function in `settings.py`, `normalise_api_key`, used by `from_env` and again by `VoyageEmbedder.__init__`
(a settings object can be built without `from_env`):

- surrounding whitespace is removed (the pasted newline works instead of failing);
- nothing left: the key is unset, the same error as today;
- what is left must be printable ASCII with no space (`0x21` to `0x7E`). Otherwise `KbConfigError` with fixed
  words that name `VOYAGE_API_KEY`. **Never the value, a part of it or its length.**

| Option | For | Against | Choice |
|---|---|---|---|
| Trim, then refuse what cannot be a header value (chosen) | The common paste error is repaired; the rare one fails at the door with the variable's name, not as a retried "connection error" | A provider key with a non-ASCII character would be refused (none is known; the form of Voyage keys is unverified) | **yes** |
| Trim only | Smallest | A key with an inner newline or tab still reaches `httpx` and is reported as a network fault | no |
| Treat every key with whitespace as unset | One rule | "Not set" is a wrong message for a key that is set and malformed | no |

### A2. C-1 and the verifier's defect: an oversized integer is a bad response

`math.isfinite(value)` and `float(value)` (`voyage.py:80`, `:82`) raise `OverflowError` for an integer such as
1 followed by 400 zeros. `_parse_answer` catches it and raises `_BadResponse("vector_value")`, so the caller
sees `voyage: bad response (vector_value)`, the INFO line is written and no traceback is printed. Caught in
`_parse_answer`, not at `voyage.py:183`: the fault is a vector value and gets that check's name, not
`not_json`.

### A3. C-2: the error's class name goes into the message and the outcome

`voyage: request failed (<ClassName>)` and outcome `request_failed_<ClassName>`. The name is
`type(exc).__name__` when it is 1 to 40 letters, else `HTTPError`. A class name holds no request data. The
except block still only sets strings; the one `raise` stays after the loop. The handoff's failure table gains
this line and `voyage: HTTP 3xx` (a redirect is reported and never followed; a new test pins it).

### A4. C-3: the embedder is a context manager and refuses calls after `close()`

`__enter__` returns the embedder, `__exit__` closes it, `close()` may be called twice. After `close()` both
embed methods raise `KbEmbedderError("voyage: embedder is closed")` before any check or request: without that,
`httpx` raises a `RuntimeError`, which is a traceback in a command.

**Not changed: the two callers.** `ingest.py` and `search.py` are outside the KB-7 file set (goal brief), and
a command's process ends right after the call. The first long-lived caller (the async path of ADR-068 D5)
uses `with`.

### A5. C-4: `Retry-After` in seconds is honoured up to 60 s; no jitter

For a retried status (429, 5xx): when the response has a `Retry-After` header of 1 to 6 digits, the pause is
the larger of the backoff and that number, and never more than `MAX_RETRY_AFTER_SECONDS = 60`. Any other
form (a date, a sign, text) is ignored. The WARNING line gains `pause_s=<n>`.

- The cap is a constant in code, not a sixth variable: without one, a provider header could hold a command
  for hours. 60 is typed here; nothing was measured.
- The header is read on an error path. ADR-068 D7 forbids putting a header into an error or a log; an integer
  of at most 60 parsed from digits is a count, not header text.

| Option | For | Against | Choice |
|---|---|---|---|
| Honour seconds, capped (chosen) | A low account rate limit is waited out instead of failing after 1 s and 2 s | One more rule; whether Voyage sends the header is unknown (then nothing changes) | **yes** |
| Also the HTTP-date form | Complete | A clock comparison and a date parser for a form rate limiters rarely use | no |
| Jitter on every pause | Spreads many clients that retry at once | There is one client: a command run by a person, and the API is a single replica by rule (`CLAUDE.md`). Random pauses would also make the exact pause assertions of the tests impossible without another injected function | **no**. This is the one part of a note that is decided against, not applied; the review itself calls the fixed pause acceptable. If a second concurrent caller ever exists, it comes back with the async path |

### A6. T-1

`value: int | None` and `value: float | None` in `settings.py`; `voyage.py` uses `X | None` and no `Optional`
(the file has `from __future__ import annotations`).

### A7. Q-1: the untested branches get tests

New tests, named in the task: the four answer checks, the oversized integer, the connection-error path
(exhaustion and recovery), the request-failed branch, exhaustion on 429 and 503, the retry WARNING line in a
503-then-401 leak test, a 302, the two key rules, the context manager, `Retry-After`. Existing tests are not
edited.

## 3. The KB-8 notes (`docs/review/agent-KB-8.md`, NEEDS FIXES)

| Note | What it says | Disposition |
|---|---|---|
| F1 (required) | "No number is typed per quantity or per vendor" is superseded and contradicts two chunks of the same file | **B1** |
| N1 | 150 false and 136 false humidity episodes "at the one site", no run named | **B2** |
| N2 | Two ADR files carry the number 061 | **B4** (in `kb/`); the files are not renamed (§7 item 3) |
| N3 | Chunk bodies name documents that are not in the file's `source` | **B3**, with a test |
| N4 | The identity-link rule is in three chunks, the saturation clearance in two | **B4**: listed for the reviewer, with a test that the list stays true |
| N5 | Detector figures copied into chunks go stale silently | **B5**: a test ties them to `src/config.py` |
| N6 (architect) | Two tests block the person's licence step of ADR-069 §4 item 1 | **B6** |
| N7 (architect) | The prefix says "one season"; the result says "one year" | **B7** |
| N8 | Three weak guards: the conditional catalogue file, the cited-only branch without data, no check of r and lag | **B8** |

## 4. Decisions for `KB-8r`

ADR-069 D2 holds for every edited sentence: it states only what the place it names supports. The worker
reads the place; a sentence the place does not support is removed and reported, not reworded to fit.

### B1. F1: the sentence is limited to what is learned

In `kb/alert_playbooks/stuck-tolerant.md:21` the last sentence becomes the review's wording: window and
tolerance are learned, not typed per quantity or vendor; the exceptions are the saturation levels (ADR-048
D5) and the minimum duration on the humidity deficit (ADR-061 §11.2). The chunk's `Basis:` line names both
places; both codes are already in the file's `source`.

### B2. N1: each count names its run

The chunk `duration-does-not-separate` says its counts are of the run before the rule of ADR-061 D1. The two
chunks of `stuck-tolerant-relative-humidity.md` that carry 155 and 136 say theirs are of the run after it.
No count is changed.

### B3. N3: a code named in a body is in the file's `source`, and a test keeps it so

| Option | For | Against | Choice |
|---|---|---|---|
| Add the codes to `source` and `Basis:` after reading the places (chosen) | One mechanical rule a test can hold: every register code a body names is a code of its file's `source`. A reviewer who follows `source` finds every document | The worker must read ADR-016 §4.2, ADR-048 D3 and ADR-055 §4 and confirm each sentence there | **yes** |
| Write "as ADR-064 §15.2 reports from ADR-016 §4.2" | No new reading | The body still names a document outside `source`; no test can tell this case from a forgotten one | no |

The review lists four chunks. By reading there is a fifth: `outdoor-drives-indoor-temperature` names ADR-055
§4. The test finds whatever is left. The `Used by` column of `kb/SOURCES.md` follows.

### B4. N2 and N4: said in `kb/` for the reviewer

- `kb/SOURCES.md` says below the register that the code ADR-061 means the backlog-36 file only and that a
  second file numbered 061 (the SDX-3 review notes) is not a source.
- `kb/README.md` gains a section that lists the two statements held by more than one chunk, with the chunk
  references, so that a reviewer who rejects one knows the others. A test reads the references and fails
  when one no longer exists. The chunks are not merged: the review says each adds something of its own.

### B5. N5: quoted detector figures are tied to `src/config.py` by a test

A table in the test: chunk, constant, the words the chunk must hold. Four rows today: the 4 h minimum
(`SITE_STUCK_MIN_DURATION_HOURS`), the 4 clean weeks (`SITE_DETECTOR_MIN_CLEAN_WEEKS`), the hard limits
(`OOB_LIMITS`), the saturation levels (`SITE_SATURATION_REST_LEVELS`). A change of a constant then fails the
test and names the chunk. The README states the rule for authors: a chunk that quotes a value of
`src/config.py` gets a row.

| Option | For | Against | Choice |
|---|---|---|---|
| A test with a typed table (chosen) | A config change cannot leave a wrong chunk green | A new quoted figure is covered only if its author adds a row; no program can find a number in prose | **yes** |
| A sentence in the README only | No code | The failure the note describes stays silent | no |
| Remove the figures from the chunks | Nothing to go stale | "A minimum of 4 hours" is what the playbook is for | no |

The test only reads `src/config.py`. A red test after a detector change is fixed in the chunk by the owner
of `kb/`, never by changing the constant (`CLAUDE.md`, boundaries).

### B6. N6 (architect): `checked` is allowed for an external source once a person has signed the register

ADR-069 D3 said a test allows `checked` only with `licence: own`, and D4 that the column is empty. Both were
right for an agent's first write and wrong as standing rules: they turn the step of ADR-069 §4 item 1 red.
The rules become:

1. A file with **own sources only**: `licence: own`, `licence_status: checked`, `text_origin: own`. Unchanged.
2. A file that names **any external code**: `licence` is not `own`, `text_origin` is `paraphrase`. Unchanged.
   Its `licence_status` may be `checked` **only when every external code of its `source` has kind `open` and
   a filled `Licence checked by` cell** in `kb/SOURCES.md`. Otherwise it is `unchecked`. A filled cell does
   not force `checked`: the person may sign the register first and change the files later.
3. The cell is empty or `<name>, <YYYY-MM-DD>` with a real date. "yes" is not a signature.
4. A file that names a **cited-only** code stays `cited-only` and `unchecked`. Unchanged. A person who finds
   that such a source may be reused changes the row's kind to `open` and the file's `licence` to what the
   source states; then rule 2 applies. A source that stays cited-only never reaches a customer (ADR-066 §16).
5. `checked` with `licence: unknown` is already refused by the format (ADR-066 `:201`, `:895`).

| Option | For | Against | Choice |
|---|---|---|---|
| `checked` is tied to the register's signature (chosen) | The person's step is green when done as ADR-069 describes, and red when half done (a file set to `checked` without the name) | A test cannot know who typed the name | **yes** |
| Drop the two assertions | Smallest | An agent or a typo could set `checked` on an external source and nothing would fail | no |
| Keep them; the person edits the tests | Strictest today | The person who checks a licence is not a programmer; a red CI at the last step of a manual task | no |

**What no test can hold:** that a person, not an agent, filled the cell. `kb/README.md` and `kb/SOURCES.md`
say it; `KB-8r` itself must leave every cell empty, and its acceptance checks that.

So that the new branches are not dead code (no row is signed today, lessons.md on vacuous tests), each rule
is a function of a directory, and new tests run it on a changed copy of `kb/` under `tmp_path`: a signed
external file passes, the same file without the signature fails, a malformed cell fails.

### B7. N7 (architect): the prefix says "one year"

The line prefix of ADR-069 D5 becomes `Grovsen measurement (one greenhouse, one year, 2026): `.

- The result's own limits line says "One site, one vendor, one year" (`relation_graph.md:191`), and its
  weeks run from 0 to 42 (`:11`), which is several seasons. "One season" invites the reading that the result
  holds for one season only, which the data does not say.
- Limit, stated: weeks 0 to 42 are not twelve months. "One year" is the result file's wording, kept because
  a chunk states what its source states (ADR-069 D2).

Changed by `KB-8r`: the constant `MEASURED_PREFIX` in the test, `kb/README.md:48`, and the measured line of
every relation chunk. Changed here: ADR-069 D5 (§5).

### B8. N8: the three guards

- The test asserts that `relation_hypotheses_catalogue.json` and `relation_graph.md` exist. A removed file
  fails loudly instead of shrinking the check to `tenant_`.
- The cited-only rule runs on a changed copy of `kb/` (B6, last paragraph), so its per-chunk branch has data.
- A new test parses the table `## Source catalogue` of `relation_graph.md` and compares, for every relation
  chunk with a measured line, the status, each row's reason, r and lag with the line. A wrong figure fails
  in CI. The reason words are a typed map in the test (`weak`, `below_null`, `wrong_sign`, `unstable`).

## 5. What the architect changes in `docs/architecture/` (done with this ADR, not a task)

| File | Change |
|---|---|
| ADR-069 D3, last bullet | "a test allows `checked` only together with `licence: own`" is replaced by a pointer to B6 |
| ADR-069 D4 | "empty for every row in this task" stays true for `KB-8`; a sentence says the cell's form and that the test now accepts a signed row (B6) |
| ADR-069 D5 | The prefix reads "one year" (B7) |
| ADR-068 D4, D5 | Pointers to A1 (key form) and A5 (pause length) |
| ADR-048 §9.1 (`:446`) | "194 more false episodes than REAL-1" contradicts the table above it: 612 against 418 in total is 194 more **episodes**; false is 509 against 364, **145** more (true 8 more, unclear 41 more). The sentence now says so |
| ADR-061 (backlog-36) §4 options table (`:146`) | The same figure, quoted from ADR-048: corrected the same way |

The decision of ADR-048 §9.2 does not depend on which of the two numbers is quoted: both say the per-season
calibration made `stuck_tolerant` worse. The chunk `one-calibration-for-all-seasons` already quotes the table
(612 against 418, 509 against 364) and is not changed.

## 6. Two tasks, one owner each, stacked

- `KB-7r`: `base_ref: agent/KB-7`, `depends_on: ["KB-7"]`. Four of the eight KB-7 paths (`settings.py`,
  `voyage.py`, `test_voyage_embedder.py`, the handoff document); all backend-engineer's.
- `KB-8r`: `base_ref: agent/KB-8`, `depends_on: ["KB-8"]`. `kb/` and `tests/api/kb/test_seed_content.py`;
  backend-engineer's (`kb/` row of `CLAUDE.md`, and the test of its own change).
- The two share no file and may run in parallel. The orchestrator merges neither fix branch into its base
  before the verifier PASS (lessons.md, T3).

## 7. Consequences and open points

- KB-7's pull request gains: a stricter key rule, one more error line, a context manager, a longer pause on a
  provider's `Retry-After`, new tests. No new variable, no new dependency, no change to the protocol, the
  callers or the request shape.
- KB-8's pull request gains: text edits (the prefix in every relation chunk; the chunks of B3; four chunks
  for B1 and B2), a README section on shared statements and one on the person's licence step, new tests. No
  chunk is added or removed. Every edited chunk is still `unreviewed`.

Open, for people (none is a task):

1. **Jitter** was decided against (A5). Eugene may overrule; it is one injected function and one test.
2. The callers do not close the embedder (A4). Harmless for commands; the async path of ADR-068 D5 must.
3. Two ADR files are numbered 061 (N2). Renaming one would break references in other ADRs, in
   `.agents/tasks.json` and in `kb/`; B4 names the right file where the knowledge base uses the code. Eugene
   decides whether a rename is worth a task.
4. `test_every_chunk_is_unreviewed` stays as it is. If a later review signs chunks in the files (not only in
   the database), that test needs the same kind of decision as B6. Not a note of this review.
5. Whether the fix branches need a second review pass is the orchestrator's and Eugene's call.
