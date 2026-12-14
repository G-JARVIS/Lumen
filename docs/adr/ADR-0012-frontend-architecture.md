# ADR-0012: Frontend Architecture (Phase 9)

- **Status**: Accepted
- **Date**: 2026-12-10
- **Builds on**: ADR-0011 (frontend data contract additions)

## Context
Phase 9 turns the `apps/web` scaffold into the Lumen app on the real API. The project rules that shape it:
- money is integer paise everywhere;
- no widget may show data the API does not provide (fixtures only on `/dev` pages);
- every user's data is isolated;
- ML output is shown as an uncertain suggestion, never as fact.

## Decision

### Stack
React 19, Vite 6, Tailwind 4 (CSS-first tokens), Radix primitives restyled to the tokens, React Router (data router with lazy routes), TanStack Query v5, React Hook Form + Zod, d3-scale/shape/sankey and Recharts for charts, and `motion` reached only through `src/motion`.

### API layer
- **Types come from the API.** `openapi-typescript` generates them from the API's OpenAPI document into `src/lib/api/schema.d.ts`; calls go through `openapi-fetch`.
- **Access token in memory only.** The refresh token is the API's httpOnly cookie.
- **Refresh on 401.** A 401 triggers one refresh, then **one** retry of the original request.
  - Refresh is single-flight per tab (one shared promise).
  - Across tabs it is serialised with the Web Locks API. The backend revokes the whole token family when an old refresh token is reused, so two concurrent refreshes would sign the user out.
- **Components never call `fetch`.** All data goes through query hooks in `src/lib/queries`, which own the key factory (`qk`), stale times and the retry policy (4xx is not retried; 5xx is retried twice).

### Tenant isolation in the browser
`bindCacheToSession` clears the whole query cache when the session ends or a different user signs in, so one user's cached data cannot render for another in the same tab. On the server, every endpoint remains user-scoped, with isolation tests.

### Money
- `formatMoney` and `parseMoney` work on integer paise, with en-IN grouping and compact lakh/crore forms.
- Rounding to rupees is for display only, and no money path divides a float.
- Forecasts and budget risk are shown as ranges (p10 to p90), never as a single promised number.

### AI UI contract
- **Bands.** The API's `auto_apply`, `review` and `suggest_only` bands become: applied with an AI badge; "Needs review" with one-click confirm or change; and "Suggested: X", which is **never shown as applied**.
- **Limited data.** `low_data_confidence` shows a "Limited data" badge.
- **Aurora.** The aurora accent appears only inside `[data-ai]` elements, and a test enforces this.
- **Category answers** all go through one `FeedbackProvider`:
  - optimistic, with rollback on failure;
  - one request per transaction while one is in flight;
  - server-side dedupe (`created: false`);
  - undo through `POST /ml/feedback/{id}/undo` from the toast, the Review Stack, or the Z key;
  - afterwards it refetches transactions, the ML queue, budgets and analytics.
- **Insight and recurring answers** use the same optimistic and single-flight pattern.

### Fixtures boundary
Typed fixtures (`src/dev/fixtures`) are checked against the generated schema types. ESLint forbids importing them outside `/dev` pages and tests, and `scripts/check-dist.mjs` fails the build if fixture strings reach the production bundle.

### Performance
- The shell and all pages are lazy routes, with vendor chunks for React and TanStack Query.
- Below-the-fold dashboard panels mount on approach or when the browser is idle.
- `scripts/check-size.mjs` fails the build when one of these exceeds its budget:

  | Budget | Limit |
  |---|---|
  | Entry script | 350 KiB raw |
  | Initial JavaScript | 210 KiB gzip |
  | Any lazy chunk | 500 KiB raw |
  | CSS | 80 KiB raw, all files together |

### Tests
| Kind | What it covers |
|---|---|
| Vitest + Testing Library | units, widgets, keyboard paths and motion preferences |
| MSW v3 | every query hook (success, error, empty), and the Review Stack with a stateful fake API |
| Playwright | one end-to-end test against the real compose stack, with no mocks |

CI runs lint, format, typecheck, the Vitest suite and the build with both gates. The Playwright test needs the running stack, so it runs locally (`npm run e2e`).

## Consequences
- **Two backend fixes were found by wiring the UI to real data**, both covered by tests that fail without them (they amend the API described in [ADR-0011](ADR-0011-frontend-data-contract-additions.md)):
  - insight feedback is now idempotent;
  - budget writes invalidate the cached budget risk.
- **API gaps were listed, not faked** (`docs/frontend-api-map.md`):
  - no user timezone on `/auth/me`;
  - no net-worth history;
  - no `needs_review` filter on transactions;
  - monthly trend is bucketed by UTC month;
  - no undo for insight or recurring answers.
- **The dashboard's mobile Lighthouse performance is about 50** (median 48 light, 51 dark) under simulated slow 4G with a 4× slower CPU. Desktop is 90 light and 91 dark, `/login` is 86 mobile and 99 desktop, and accessibility is 100 on every audited page (`docs/frontend-performance.md`).
- **Bulk imports are slow (deferred).** An import runs every row's event handlers inside the request, at about 0.5 s a row on the local stack. That is about 4 minutes for a 437-row simulator or CSV import, during which the request is open. The fix (batch dispatch after commit) belongs to the ingestion service.
