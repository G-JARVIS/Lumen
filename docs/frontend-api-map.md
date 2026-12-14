# Frontend → API map

Which endpoint feeds each widget, through which hook. Every call goes through the typed client
(`apps/web/src/lib/api/client.ts`, generated from `openapi.json`) and a TanStack Query hook in
`apps/web/src/lib/queries/`. Components never call `fetch`.

**Money:** every amount is an integer number of paise from the API (`*_minor`) to the screen.
`formatMoney` formats integers; `parseMoney` turns typed input into integer paise. There is no float
arithmetic on money anywhere in the client.

**States:** each widget takes a `Loadable<T>` built by `fromQuery(query)`:

- pending → skeleton (`aria-busy`)
- error with no data → inline error with **Try again** (`refetch`)
- data that fails a refetch stays on screen
- empty → an empty state that says why

"Limited data" comes from the API's own flags (`low_data_confidence`, `low_confidence`), never from
a client guess.

**Date ranges** (`lib/dates.ts`):

- `/analytics/daily` and `/analytics/flows` take local calendar days (`yyyy-MM-dd`); the server
  buckets them in the user's timezone.
- `summary`, `category-breakdown`, `monthly-trend` and `/transactions` compare instants with
  `>= start` and `<= end`. The client sends local midnight → 23:59:59.999 with the UTC offset.

## Dashboard (`/`) — `pages/DashboardPage.tsx`

| Widget | Endpoint(s) | Hook | Notes |
|---|---|---|---|
| StatCard "Net worth" | `GET /analytics/summary` | `useAnalyticsSummary` | `net_worth_minor` (sum of ledger-derived wallet balances); no sparkline: there is no net-worth history endpoint |
| StatCard "Spent this month" | `GET /analytics/summary` ×2, `GET /analytics/monthly-trend?months=6` | `useAnalyticsSummary`, `useMonthlyTrend` | Delta compares month-to-date with the same days of last month; no delta when last month is zero |
| StatCard "Income this month" | same as above | same | |
| StatCard "Savings rate" | `GET /analytics/summary` | `useAnalyticsSummary` | Hidden ("No income recorded this month yet") when income is 0 |
| ForecastRibbon | `GET /ml/forecast?horizon=30`, `GET /analytics/daily` (last 30 local days) | `useForecast`, `useDailyTotals` | The headline is the API's `total_p10_minor`–`total_p90_minor` (not a sum of daily bounds), plus `total_p50_minor` as the central estimate. "Limited data" chip from `low_data_confidence` with `history_days`. Actuals are optional context: the ribbon renders without them. |
| BudgetTides | `GET /budgets?month=yyyy-MM`, `GET /ml/budget-risk?month=yyyy-MM` | `useBudgets`, `useBudgetRisk` | Ledger first: spent past the limit is "Over budget" whatever the model says. The range reads "Likely ₹a–₹b by month end", or "Likely about ₹a" when it collapses; "(limited data)" from the item's `low_data_confidence`. |
| Recent activity (TransactionRow ×8) | `GET /transactions?limit=8`, `GET /categories`, `GET /wallets` | `useTransactions`, `useCategories`, `useWallets` | Category state from the row's `prediction` (band contract below) |
| Review Stack | `GET /ml/review-queue?limit=20`, `GET /categories`; answers via `POST /ml/feedback`, undo via `POST /ml/feedback/{id}/undo` | `useReviewQueue`, `useCategories`, `useFeedbackActions` | See "Category feedback" below; E opens the WhyDrawer |
| Wallets (WalletCard ×3) | `GET /wallets` | `useWallets` | Card opens `/transactions?wallet=<id>` |
| InsightStories "Worth a look" | `GET /insights?status=open&limit=12`; `POST /insights/{id}/feedback` | `useInsights`, `useInsightActions` | See "Insights" below |

## Wallets (`/wallets`) — `pages/WalletsPage.tsx`

| Widget | Endpoint | Hook | Notes |
|---|---|---|---|
| WalletCard (all types) | `GET /wallets` | `useWallets` | Net worth in the header is the sum of `balance_minor`; credit cards show utilisation from `credit_utilization_percent` |

## Transactions (`/transactions`) — `pages/TransactionsPage.tsx`

| Widget | Endpoint | Hook | Notes |
|---|---|---|---|
| TransactionRow list (cursor-paginated, "Load more") | `GET /transactions?start_date&end_date&type&category_id&wallet_id&search&limit=50&cursor` | `useTransactions` (infinite) | Filters live in the URL (`from,to,type,category,wallet,q`), so charts deep-link here; search is debounced 300 ms |
| Category / wallet filter options | `GET /categories`, `GET /wallets` | `useCategories`, `useWallets` | |

**Band contract** (`categoryState` in `TransactionRow.tsx`), from `TransactionResponse.prediction`:

| Band | Row shows |
|---|---|
| `auto_apply` | The applied category plus the AI badge, only while the category still equals the model's label. |
| `review` | The label with "Needs review". |
| `suggest_only` | "Suggested: X" and nothing applied. The API stores these with `category_id = null` and `needs_review = true`, so the band is checked first. |

## Category feedback (rows, Review Stack, WhyDrawer)

`lib/queries/feedback.ts` + `components/ai/FeedbackProvider.tsx`, used by the dashboard, `/transactions` and the Review Stack.

| Action | Endpoint | Behaviour |
|---|---|---|
| Confirm (Y, or the row's ✓) / Change (N, or the WhyDrawer picker) | `POST /ml/feedback` `{transaction_id, prediction_id, category_id}` | Optimistic: the transactions and review-queue caches are patched first and rolled back on error. One request in flight per transaction, so a double press sends one POST. The server also dedupes: a repeat of the latest active answer returns `200` with `created: false` instead of a new row. |
| Undo (toast "Undo (Z)", or Z while the toast is open) | `POST /ml/feedback/{feedback_id}/undo` | **New in Stage 4C.** Restores the transaction's category and review flag, plus the merchant override and "seen merchant" state when no later answer depends on them, and excludes the answer from retraining. Undo is idempotent and works on the latest answer per transaction only; an older one returns `409 FEEDBACK_SUPERSEDED`, and another user's id returns `404`. |
| After either | — | Invalidates `transactions`, `ml` (review queue, predictions), `budgets` and `analytics`, so the new category and its totals show everywhere. The toast is the screen-reader announcement (sonner's live region). |

## Budgets (`/budgets`) — `pages/BudgetsPage.tsx`

| Widget | Endpoint | Hook | Notes |
|---|---|---|---|
| BudgetTides (this month) | `GET /budgets?month`, `GET /ml/budget-risk?month` | `useBudgets`, `useBudgetRisk` | As on the dashboard |
| New budget form | `POST /budgets` `{category_id, month, amount_minor, rollover_enabled: false}` | `useCreateBudget` | `amount_minor` from `parseMoney`; categories that already have a budget this month are left out. Invalidates `budgets` and `ml`. |

## Insights (`/insights`) — `pages/InsightsPage.tsx`

| Widget | Endpoint | Hook | Notes |
|---|---|---|---|
| InsightCard grid ("Open" / "All", `?view=all`) | `GET /insights?status=open&limit=100` or `GET /insights?limit=100` | `useInsights` | `payload` validated with Zod; a malformed payload shows the card without ML detail |
| Correct / Not useful / Dismiss | `POST /insights/{id}/feedback` `{feedback}` | `useInsightFeedback` via `useInsightActions` | Optimistic status change with rollback, one request per insight in flight, result toast. The server is idempotent too: repeating the latest answer returns `created: false`, writes nothing and does not lower the anomaly weight again. `payload.low_confidence` → muted dashed card without the aurora edge. |

## Recurring (`/recurring`) — `pages/RecurringPage.tsx`

| Widget | Endpoint | Hook | Notes |
|---|---|---|---|
| SubscriptionCard, grouped To confirm / Confirmed / Not recurring | `GET /recurring/detected` | `useRecurring` | "Around" for the inferred next date until confirmed. The yearly total sums the API's `annualised_cost_minor` for confirmed items (integer paise). |
| It’s recurring / Not recurring | `POST /recurring/{id}/confirm`, `POST /recurring/{id}/reject` | `useRecurringDecision` via `useRecurringActions` | Optimistic move between groups with rollback, one request per candidate in flight, result toast |

## Analytics (`/analytics`) — `pages/AnalyticsPage.tsx`

| Widget | Endpoint | Hook | Notes |
|---|---|---|---|
| MoneyRiver | `GET /analytics/flows?start_date&end_date` (days) | `useMoneyFlows` | Node click → `/transactions` filtered by wallet or category |
| HeatCalendar | `GET /analytics/daily?start_date&end_date` (days) | `useDailyTotals` | Day description includes `top_merchant` when not null; click → that day's expenses |
| CategoryDonut | `GET /analytics/category-breakdown?type=expense&start_date&end_date` (instants) | `useCategoryBreakdown` | Top 5 plus an integer "Other" |
| SpendingTrend | `GET /analytics/monthly-trend?months=6\|12` | `useMonthlyTrend` | Buckets by UTC month on the server (known, deferred since Stage 0) |

## Goals (`/goals`) — `pages/GoalsPage.tsx`

| Widget | Endpoint | Hook | Notes |
|---|---|---|---|
| GoalRing (+ what-if slider) | `GET /goals` | `useGoals` | What-if is client arithmetic on integer paise, labelled as such |
| New goal form | `POST /goals` | `useCreateGoal` | `target_amount_minor` from `parseMoney` |
| Add money form | `POST /goals/{id}/contributions` | `useAddGoalContribution` | |

## Model health (`/model-health`), demo account only — `pages/ModelHealthPage.tsx`

All endpoints are under `/api/v1/admin/models` and read-only (ADR-0019). `{name}` is `categorizer` on this page, except for the cards and the drawer. Other accounts see an explanation, and no request is sent. Live data refreshes every 30 s; stored test results do not.

| Widget | Endpoint | Hook | Notes |
|---|---|---|---|
| ModelCards | `GET /admin/models` | `useModels` | The status badge and its reason come from the API |
| ModelCardDrawer | `GET /admin/models/{name}` | `useModelDetail` | The four lists come from `ml/model_cards/*.md` |
| VersionTimeline | `GET /admin/models/{name}/history` | `useModelHistory` | Decision, reason, gate metrics and MLflow run ID; a metric the entry lacks reads "Not recorded" |
| DriftChart | `GET /admin/models/{name}/drift` | `useModelDrift` | Threshold and minimum rows come from the response |
| ConfidenceBands | `GET /admin/models/{name}/confidence` | `useConfidenceHistogram` | The live version's first predictions over 91 days |
| OnlineAccuracyPanel | `GET /admin/models/{name}/online-accuracy` | `useOnlineAccuracy` | Labelled "Replayed demo data" |
| ReliabilityCurve | `GET /admin/models/{name}/calibration?version` | `useModelCalibration` | |
| ClassTable, ConfusionMatrix | `GET /admin/models/{name}/evaluation?version&split` | `useModelEvaluation` | |
| AuditLogPanel | `GET /admin/audit?action&before&limit` | `useAuditLog` | Not under `/admin/models`; newest first, older entries through `next_before` (ADR-0020) |

## Settings (`/settings`), development builds only

| Widget | Endpoint | Hook | Notes |
|---|---|---|---|
| Demo data → Simulate 30/90 days | `POST /demo/simulate` | `useSimulateDemo` | `simulator` TransactionSource; history ends yesterday (the simulator can write times later than now on the current day) |

## API gaps found while wiring (not faked)

| Gap | Effect in the UI |
|---|---|
| `UserResponse` has no `timezone` | Instant ranges use the browser's timezone; day-bucketed endpoints use the server's. They agree when both are the same zone. |
| No net-worth history endpoint | The net-worth StatCard has no sparkline. |
| No `needs_review` filter on `GET /transactions` | The review backlog is reached through `/ml/review-queue` (Review Stack), not as a list filter. |
| No undo for insight feedback or recurring decisions | No Undo in those toasts; only category feedback has one. |
| No trained date for the forecaster, anomaly and recurring models | Their cards say so instead of showing a date. The forecaster is fitted per user, and the other two are rules. |
| No stored predictions for those three models | No drift, confidence, calibration or accuracy; the status is "Not monitored". |
| The oldest retrain has no feedback metrics | Its timeline entry reads "Not recorded" for the p-value. It was judged by an earlier gate that did not compute one. |
| `monthly-trend` buckets by UTC month | Month edges can differ from the daily view for late-night transactions (deferred since Stage 0). |

## API fixes made during Phase 9 (were gaps, now covered by tests)

| Fix | Test |
|---|---|
| `POST /insights/{id}/feedback` is idempotent. The insight row is locked (`FOR UPDATE`). Status, feedback row and weight change are written in one commit, and a repeat of the latest answer returns `created: false`. | `test_insight_feedback_is_idempotent_and_scoped_to_owner` |
| Budget create, update and delete publish `BudgetChanged`. The forecast service clears that user's cached `/ml/budget-risk`, so a new or edited limit shows immediately instead of after the 1 h cache TTL. | `test_budget_writes_invalidate_budget_risk_cache_per_user` (fails without the fix) |
