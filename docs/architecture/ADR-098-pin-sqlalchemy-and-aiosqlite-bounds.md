# ADR-098: Bound SQLAlchemy and aiosqlite in requirements.txt

- Status: accepted (Eugene's goal of 2026-12-22)
- Date: 2026-12-22
- Task: DEP-1 (backend-engineer)
- Related: ADR-017 (the pin pattern for fastapi/pydantic), ADR-096 / AG3-5 step 2 (the research cards step)

## 1. Context

`requirements.txt:18` reads `sqlalchemy[asyncio]>=2.0` and `requirements.txt:20`
reads `aiosqlite>=0.19`. Both are open ranges, so a venv resolves whatever pair
pip finds on the day it is built or upgraded.

Eugene's Mac (Python 3.11), measured by Eugene on 2026-12-22:

| SQLAlchemy | aiosqlite | research cards step |
|---|---|---|
| 2.0.23 | 0.22.1 | fails with `IllegalStateChangeError` |
| 2.0.59 | 0.21.0 | passes |

The cards step is `tests/research/ai_review_eval/cards.py:259-286`: a scratch
`sqlite+aiosqlite` engine, `async_sessionmaker`, and `engine.dispose()` on a
private event loop (the same shape as `tests/research/kb_eval/cards.py`). It is
the step 2 of AG3-5 that runs on the Mac before any paid call.

CI is not exposed today in the same way only by luck: `.github/actions/python-deps/action.yml:35`
keys the venv cache on the hash of `requirements*.txt`, so CI keeps whatever pair
it resolved when the file last changed.

**What the evidence does not show:** the two rows change both packages at once.
It is not known whether the old SQLAlchemy, the new aiosqlite, or only the
combination causes the error. The progress log (2026-12-08, leak-guard-LEAK-1)
shows `IllegalStateChangeError` has been seen before on this project with an
unconfirmed cause.

## 2. Decision

Bound both packages in `requirements.txt`, nothing else:

- `sqlalchemy[asyncio]>=2.0.44`
- `aiosqlite>=0.19,<0.22`

with a comment above them that names this ADR and the failing pair, as
`requirements.txt:7-11` does for fastapi.

Both bounds, not one: since the evidence cannot separate the two variables,
bounding only one of them could leave a failing pair resolvable. The lower
bound 2.0.44 keeps any fresh resolve well clear of 2.0.23 and is covered by the
passing pair (2.0.59). The upper bound `<0.22` excludes the 0.22 line, where
the failing aiosqlite version sits; 0.21.0 is the passing version. The old
lower bound `>=0.19` stays.

Ranges, not `==` pins: no file shows that SQLAlchemy needs an exact version,
and an exact pin would freeze security fixes in the 2.0 line. The fastapi pin
(ADR-017) is exact because a byte-for-byte artifact (`web/openapi.json`)
depends on it; nothing here does.

## 3. Trade-offs

- `aiosqlite<0.22` holds back the async SQLite driver used for dev and test
  (`requirements.txt:20`) and by the API when `DATABASE_URL` is SQLite
  (`docker/start-api.sh:11`). Production on Railway uses PostgreSQL through
  asyncpg, which is unaffected. Lifting the cap needs its own task that proves
  the cards step and the suite green on aiosqlite 0.22.x.
- Changing `requirements.txt` busts CI's venv cache (`action.yml:35`), so the CI
  full suite of the PR runs on a fresh resolve within the new bounds. That
  run is the merge gate; it is also the first CI run on whatever newest
  SQLAlchemy 2.0.x pip resolves that day.
- Existing local venvs do not move by themselves. Anyone with aiosqlite 0.22.x
  installed must run `pip install -r requirements.txt` again (pip downgrades
  to satisfy `<0.22`). The worker does not edit any runbook; the orchestrator
  tells Eugene.
- Root cause stays unknown. This ADR fixes the symptom by excluding the failing
  pair; it does not claim which package is at fault.

## 4. Verification (DEP-1)

The worker builds a temporary venv from the changed `requirements.txt` the way
CI does (CPU torch first, then `pip install -r requirements.txt`) and runs the
offline cards tests and their neighbours there. It also measures, without
gating, whether the failing pair (2.0.23 + 0.22.1) reproduces the error on the
worker's machine, so the report says whether these tests can catch the
regression at all on Linux. If it does not reproduce, that is reported, not
worked around; the Mac remains the only place the failure was seen.
