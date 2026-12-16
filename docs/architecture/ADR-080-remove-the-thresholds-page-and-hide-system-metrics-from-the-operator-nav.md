# ADR-080: Remove the Thresholds page; hide System Metrics from the operator nav

- Status: Accepted (Eugene, 2026-12-16: decisions 1 and 2 below are his; the architect chose how)
- Date: 2026-12-16
- Deciders: Eugene (what goes); architect (the minimal way, the task split)
- Tasks: TH-1 (frontend-engineer), TH-2 (backend-engineer, docs), TH-3 (qa-engineer), TH-4 (backend-engineer,
  docs review follow-up), TH-5 (frontend-engineer, renumbering of two e2e comments)
- Number: 080, renumbered on 2026-12-16 (Eugene). This file was first merged as ADR-076, which clashed with
  `ADR-076-kb-11u-...` (the KB third-pilot ADR) on `main`. The KB file keeps 076, and every ADR-076 reference in
  ADR-072/074/075 and in the KB tasks means the KB ADR. 077-079 and 081 are reserved by other threads. The file
  was renamed with `git mv`; tasks TH-1..TH-4 in `.agents/tasks.json` were updated to ADR-080 by the architect;
  the two comments in `web/test/e2e/smoke.spec.ts` (`:143`, `:154`) are TH-5. Cost: links or notes outside the
  repo that say "ADR-076" for this decision now point to the KB ADR; none are known.

## 1. Context (read on 2026-12-16 in the main checkout)

- The web Thresholds page is three files under `web/app/thresholds/` (`page.tsx`, `loading.tsx`, `error.tsx`)
  and one view, `web/features/thresholds/ThresholdsView.tsx`. Nothing else imports the view (grep). It reuses
  `ThresholdControl` from `web/features/anomalies/components/ThresholdControl.tsx` (imported at
  `ThresholdsView.tsx:10`), which Monitoring and Anomaly Detection also use.
- The sidebar is `NAV_SECTIONS` in `web/features/shell/nav.ts:15-53`; the two entries are `:29` (Thresholds) and
  `:30` (System Metrics). `web/features/shell/Sidebar.tsx:21-53` renders every entry; there is no per-entry
  visibility rule.
- The e2e smoke file `web/test/e2e/smoke.spec.ts` names both pages in `NAV_TARGETS` (`:107`, `:108`), has a
  Thresholds page test (`:317-343`), and already has a direct-URL test for `/metrics`
  (`"metrics page renders both islands"`, `:370-375`, it uses `page.goto("/metrics")`, not the sidebar).
- The System Metrics page is `web/app/metrics/page.tsx` → `web/features/metrics/MetricsView.tsx`; it reads
  `GET /api/bff/monitoring/metrics` (`MetricsView.tsx:22`), served by `src/api/routes/monitoring.py:11-17`. The
  route has no role check of its own.
- Roles in `web/`: there is none for operators. The only role is the knowledge-base reviewer: a guarded BFF
  route checks the signed-in email against `auth.kb_reviewers` on every call, with its own API key
  (`web/app/api/bff/_lib/kbReviewRouteHandler.ts:11-28`, ADR-066 §15.5, ADR-070 D5). The generic BFF route
  forwards every other path with the one shared `API_KEY`.
- The Streamlit page `src/dashboard/views/3_thresholds.py` is registered at `src/dashboard/app.py:32` and
  tested by `tests/dashboard/test_thresholds_page.py` (five tests, all on that page; `_PAGE` at `:9`). No other
  test names the page (grep of `tests/`).
- Docs that describe the two pages: `docs/USER_GUIDE.md` (`:25-26`, `:171`, `:219-222`, `:253`, `:462-463`,
  §11 `:543-577`, `:1203-1204`, `:1208`, `:1258-1260`) and the root `README.md:173-174`.

## 2. Decisions

**D1. The Thresholds page is deleted, not hidden.** Eugene's decision. Delete `web/app/thresholds/` and
`web/features/thresholds/`, remove `nav.ts:29`, remove its `NAV_TARGETS` row and its page test. `/thresholds`
then answers Next's 404. **No redirect** to `/anomalies`: the route was a what-if page with no stored state
(the `saved` value came from the URL, ADR-005), so a bookmark loses nothing a redirect would keep, and a
redirect is one more rule to carry. Cost: an operator with a bookmark sees a 404 once. If Eugene wants the
redirect, it is one entry in `web/next.config.*` (frontend-engineer), not planned.

**D2. `ThresholdControl.tsx` and the shared `threshold` URL key stay.** Monitoring and Anomaly Detection use
both. The thread "Replace anomaly score chart with episode views" owns `ThresholdControl.tsx`; TH-1 must not
edit it.

**D3. System Metrics leaves the sidebar; the route stays reachable by URL.** Remove `nav.ts:30` and its
`NAV_TARGETS` row. Keep `web/app/metrics/`, `web/features/metrics/`, the BFF path and
`GET /api/monitoring/metrics` unchanged. The existing direct-URL test `:370-375` stays as the guard that the
route still renders; TH-1 adds a test that the sidebar shows neither label.

This is **hiding, not access control**: any signed-in operator who types `/metrics` sees the page, and the
BFF forwards `monitoring/metrics` with the shared key. That is acceptable today because the page shows
aggregate detection counters of the operator's own tenant scope, the same data the API already serves to
any key holder. Options rejected:

| Option | Why not now |
|---|---|
| Admin gating now (see §3) | Needs a role store, a session check and an API scope; three owners, a migration of `auth.*`; more than "hide from the nav" |
| A hidden "Admin" nav section shown by an env flag | A build-time flag is not a person; it hides nothing from a curious operator and adds a code path to test |
| Delete `/metrics` too | Eugene asked to keep the route and the endpoint |

**D4. What real admin gating would need (not planned; for a later decision).** Follow the reviewer pattern
that already exists, so there is one way to gate a person:
1. A role store: `auth.admins` (or a `role` column on `auth.user_tenants`) in `web/lib/auth/schema.sql`,
   matched as `lower(btrim(email))` like `auth.kb_reviewers` (ADR-070 D4). Owner: frontend-engineer
   (`web/lib/auth/`).
2. A per-request check in the BFF, never a claim baked into the session token (a removed row must stop working
   at once, ADR-066 §15.5): a guarded route for `monitoring/metrics`, plus a fence in the generic catch-all so
   the path cannot be reached around it (the `isKbReviewUpstreamPath` pattern, ADR-070 D5).
3. A page guard: `web/app/metrics/` checks the role server-side and answers 404 (not 403, so the page is not
   advertised), and `nav.ts` gains an optional per-entry role so the entry can come back for admins.
4. Defence in depth at the API: a key scope for `/api/monitoring/metrics` (the `kb_review` scope is the
   precedent), owned by backend-engineer (`src/api/`), and its own BFF key.
5. Tests: role present / absent / lookup failure (503, nothing forwarded), the fence, and e2e with the BFF
   mocked.
Effort: about the size of KB-6a + KB-6r (two to three tasks, two owners). Open question for Eugene then: who
the first admins are and who adds them.

**D5. `src/dashboard/` is not edited: it has no owner** (CLAUDE.md, "Boundaries that are easy to miss"). The
Streamlit page `src/dashboard/views/3_thresholds.py` and its registration `src/dashboard/app.py:32` stay until
Eugene assigns an owner. No task is planned for them. Once an owner exists, the task is: delete the view file
and the `st.Page` line, nothing else.

**D6. The Streamlit test is deleted first, in its own qa task (TH-3).** Eugene asked for its removal. Order
matters: deleting the test while the page still exists breaks nothing (the page is unused code without a test
until D5's task runs); deleting the page while the test exists would turn CI red. So TH-3 has no dependency
and must land **before or with** the later `src/dashboard/` task. Cost: for that interval the Streamlit page
has no test; it is being removed and is not the operator UI (`web/` replaced it).

**D7. The docs follow in the same PR (TH-2).** `docs/USER_GUIDE.md` and `README.md` are backend-engineer's
(top-level docs and root `*.md`). They describe the Thresholds page and list System Metrics in the sidebar;
left alone they tell operators to use a page that 404s. `MIGRATION_PLAN.md:26` is a delivery-history row
("P3 … shipped") and stays as written. `web/AGENT_MEMORY.md` is an archive and stays.

## 3. Tasks

| Id | Owner | What | Depends on |
|---|---|---|---|
| TH-1 | frontend-engineer | Delete the web Thresholds page, remove both nav entries, update the smoke spec and the stale comments in `web/` | — |
| TH-2 | backend-engineer | Update `docs/USER_GUIDE.md` and `README.md` | — |
| TH-3 | qa-engineer | Delete `tests/dashboard/test_thresholds_page.py` | — |
| TH-4 | backend-engineer | Docs review follow-up (user-guide sidebar diagram, catalog anchor) | — |
| TH-5 | frontend-engineer | Renumber the two `ADR-076` comments in `web/test/e2e/smoke.spec.ts` to `ADR-080` | — |

The three share no file and can run in parallel; they belong in one PR. Not planned: the `src/dashboard/`
deletion (D5, no owner), a `/thresholds` redirect (D1), admin gating (D4).

## 4. Open points for Eugene

1. Assign an owner for `src/dashboard/` so the Streamlit page and its `app.py:32` line can go (D5).
2. Whether `/thresholds` should redirect to `/anomalies` instead of 404 (D1).
3. When System Metrics should be admin-only for real (D4).
