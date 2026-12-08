# ADR-017 — Pin the packages that shape the OpenAPI schema

- Status: accepted
- Date: 2026-12-08
- Deciders: architect (for Eugene)
- Tasks: T1 in `.agents/tasks.json`

## Context

`web/openapi.json` is a committed snapshot of `app.openapi()`
(`scripts/dump_openapi.py:26-36`). `.github/workflows/openapi-drift.yml:74-100`
regenerates it and fails on any byte difference.

The JSON Schema FastAPI emits for an `UploadFile = File(...)` parameter
depends on the installed FastAPI/pydantic versions, not on our code. The
committed snapshot uses
`{"type": "string", "contentMediaType": "application/octet-stream"}` for all
four upload bodies (`web/openapi.json:8696-8699`, `:8724-8727`, `:8763-8766`,
`:8788-8791`). These come from `src/api/routes/upload.py:31`,
`src/api/routes/bootstrap.py:56` and `src/api/routes/inference.py:214`, `:323`.

`requirements.txt` only gives lower bounds: `fastapi>=0.104` (line 7),
`starlette>=1.0` (line 9), `pydantic>=2.5` (line 20). The CI venv is cached
under a key that hashes `requirements*.txt`
(`.github/actions/python-deps/action.yml:35`). While the hash stays the same,
CI reuses a venv resolved around the last cache-bust
(`requirements.txt:4`, `# cache-bust: 2026-07-01`). Any edit to
`requirements*.txt` triggers a fresh resolve to the newest releases. Those
releases emit `format: binary` for the upload bodies, so openapi-drift fails
on a PR that never touched the API. The Dockerfile (`Dockerfile:15-17`) also
resolves fresh on every build, so production may already run versions other
than the ones the snapshot was made with.

## Decision

1. Pin `fastapi` and `pydantic` in `requirements.txt` with `==`, to the
   versions that reproduce the committed `web/openapi.json` byte for byte.
   `pydantic` pins `pydantic-core` exactly, so it needs no separate line.
   Keep `starlette>=1.0` unless the measurement shows a starlette version
   changes the dump. If it does, pin starlette too and note why in the
   comment.
2. The worker measures the versions. They are not chosen in this ADR (see
   "Measurement" below). The current snapshot is the reference. It is not
   regenerated.
3. Each pin gets a comment above it, like the `streamlit==1.58.0` comment
   (`requirements.txt:32-34`). The comment states that the pin keeps
   `web/openapi.json` reproducible, and that a bump must regenerate it
   (`pnpm --dir web gen:api:refresh`) in the same PR.

### Measurement (for the worker)

- Start with the main checkout's `venv/`, which is the venv that produced the
  snapshot: record `pip show fastapi pydantic pydantic-core starlette`, run
  `scripts/dump_openapi.py`, and check `git diff --exit-code web/openapi.json`.
- If that venv does not reproduce the snapshot, bisect FastAPI releases (then
  pydantic) in a scratch venv until the dump matches. The newest release that
  matches wins.
- `fastapi-cache2[redis]==0.2.1` (`requirements.txt:60`) sets its own FastAPI
  range. The pins must resolve together with it.

## Alternatives considered

| Option | For | Against |
|---|---|---|
| **Pin fastapi + pydantic (chosen)** | Smallest change, reproduces the current snapshot, one owner (backend-engineer) | Upgrades become deliberate PRs; other unpinned deps can still drift |
| Regenerate the snapshot with the newest releases (`format: binary`) | Uses current upstream | Touches `web/` (another owner) and fixes nothing: the next upstream change breaks it again |
| Full lock file (pip-tools / `constraints.txt` / `uv.lock`) | Fully reproducible, Docker included | Large change across CI, the Dockerfile and dev setup; needs devops-lead. Out of scope here, possible follow-up |
| Normalise the schema in `dump_openapi.py` | No dependency change | Hides real contract changes from the drift check, which defeats its purpose |

## Consequences

- A cache-busting edit to `requirements*.txt` no longer makes openapi-drift
  fail on upload bodies.
- The Docker image gets the same FastAPI/pydantic as CI.
- Upgrading FastAPI or pydantic needs a PR that bumps the pin and regenerates
  `web/openapi.json` + `web/lib/api-types.gen.ts`. That needs both the backend
  and frontend owners, or a `web/` follow-up task.
- Remaining risk: other unpinned packages could still shift the schema
  (starlette, annotated-types, pydantic-settings). If that happens, reopen the
  lock-file option.
