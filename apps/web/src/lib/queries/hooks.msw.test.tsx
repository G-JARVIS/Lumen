/**
 * Every query hook against MSW: success (typed body through the real client), error (the API's
 * error envelope becomes an ApiError; 4xx is not retried) and empty.
 */
import { QueryClientProvider, type UseQueryResult } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it } from 'vitest';

import * as fx from '../../dev/fixtures';
import { API, apiError, count, server, setupMswServer } from '../../test/msw';
import { TEST_USER } from '../../test/renderApp';
import { ApiError } from '../api/errors';
import type { components } from '../api/schema';
import { session } from '../api/session';
import {
  createQueryClient,
  useAnalyticsSummary,
  useBudgetRisk,
  useBudgets,
  useCategories,
  useCategoryBreakdown,
  useDailyTotals,
  useForecast,
  useGoalContributions,
  useGoals,
  useInsights,
  useMe,
  useMoneyFlows,
  useMonthlyTrend,
  useNotifications,
  useRecurring,
  useReviewQueue,
  useTransaction,
  useTransactions,
  useWallets,
} from './index';

type S = components['schemas'];

setupMswServer();
beforeEach(() => session.signIn('test-token', TEST_USER));

const category: S['CategoryResponse'] = {
  id: '00000000-0000-4000-8000-0000000000c1',
  user_id: null,
  parent_id: null,
  name: 'Food & Dining',
  is_system: true,
  icon: null,
  colour: null,
  created_at: '2026-11-01T00:00:00Z',
};
const notification: S['NotificationResponse'] = {
  id: '00000000-0000-4000-8000-0000000000d1',
  user_id: TEST_USER.id,
  type: 'budget_warning_80',
  title: 'Food & Dining is at 80%',
  body: '₹4,800 of ₹6,000 used',
  reference_key: null,
  is_read: false,
  read_at: null,
  created_at: '2026-12-01T00:00:00Z',
};
const contribution: S['GoalContributionResponse'] = {
  id: '00000000-0000-4000-8000-0000000000e1',
  user_id: TEST_USER.id,
  goal_id: fx.goals[0].id,
  wallet_id: null,
  amount_minor: 500_000,
  contributed_at: '2026-12-01T00:00:00Z',
  note: null,
  created_at: '2026-12-01T00:00:00Z',
};
const txn = fx.transactions[0];

interface Case {
  name: string;
  path: string;
  use: () => UseQueryResult<unknown>;
  ok: unknown;
  /** What the hook exposes for `ok` (most return the body as is). */
  expected?: (data: unknown) => void;
  empty?: unknown;
  expectedEmpty?: (data: unknown) => void;
}

const firstPage = (d: unknown) => (d as { pages: S['TransactionPageResponse'][] }).pages[0];

const cases: Case[] = [
  { name: 'useMe', path: '/auth/me', use: () => useMe(), ok: TEST_USER },
  { name: 'useWallets', path: '/wallets', use: () => useWallets(), ok: fx.wallets, empty: [] },
  {
    name: 'useCategories',
    path: '/categories',
    use: () => useCategories(),
    ok: [category],
    empty: [],
  },
  {
    name: 'useNotifications',
    path: '/notifications',
    use: () => useNotifications(),
    ok: [notification],
    empty: [],
  },
  {
    name: 'useTransactions (infinite)',
    path: '/transactions',
    use: () => useTransactions({ limit: 8 }),
    ok: { items: fx.transactions.slice(0, 3), next_cursor: null, has_more: false },
    expected: (d) =>
      expect(firstPage(d).items.map((t) => t.id)).toEqual(
        fx.transactions.slice(0, 3).map((t) => t.id),
      ),
    empty: { items: [], next_cursor: null, has_more: false },
    expectedEmpty: (d) => expect(firstPage(d).items).toEqual([]),
  },
  {
    name: 'useTransaction',
    path: '/transactions/:id',
    use: () => useTransaction(txn.id),
    ok: txn,
  },
  {
    name: 'useAnalyticsSummary',
    path: '/analytics/summary',
    use: () => useAnalyticsSummary({}),
    ok: fx.summary,
    empty: { ...fx.summary, total_income_minor: 0, total_expense_minor: 0, net_flow_minor: 0 },
  },
  {
    name: 'useMonthlyTrend',
    path: '/analytics/monthly-trend',
    use: () => useMonthlyTrend({ months: 6 }),
    ok: fx.monthlyTrend,
    empty: [],
  },
  {
    name: 'useDailyTotals',
    path: '/analytics/daily',
    use: () => useDailyTotals({ start_date: '2026-11-11', end_date: '2026-12-10' }),
    ok: fx.dailyActuals,
    empty: [],
  },
  {
    name: 'useMoneyFlows',
    path: '/analytics/flows',
    use: () => useMoneyFlows({}),
    ok: fx.flows,
    empty: { nodes: [], links: [] },
  },
  {
    name: 'useCategoryBreakdown',
    path: '/analytics/category-breakdown',
    use: () => useCategoryBreakdown({ type: 'expense' }),
    ok: fx.breakdown,
    empty: [],
  },
  {
    name: 'useForecast',
    path: '/ml/forecast',
    use: () => useForecast(30),
    ok: fx.forecast,
    empty: { ...fx.forecast, daily: [], by_category: [] },
  },
  {
    name: 'useBudgetRisk',
    path: '/ml/budget-risk',
    use: () => useBudgetRisk('2026-12'),
    ok: { month: '2026-12', items: fx.budgetRisks, cached: false },
    empty: { month: '2026-12', items: [], cached: false },
  },
  {
    name: 'useReviewQueue',
    path: '/ml/review-queue',
    use: () => useReviewQueue(20),
    ok: { items: fx.reviewQueue, total: fx.reviewQueue.length },
    empty: { items: [], total: 0 },
  },
  {
    name: 'useBudgets',
    path: '/budgets',
    use: () => useBudgets('2026-12'),
    ok: fx.budgets,
    empty: [],
  },
  { name: 'useGoals', path: '/goals', use: () => useGoals(), ok: fx.goals, empty: [] },
  {
    name: 'useGoalContributions',
    path: '/goals/:id/contributions',
    use: () => useGoalContributions(fx.goals[0].id),
    ok: [contribution],
    empty: [],
  },
  {
    name: 'useRecurring',
    path: '/recurring/detected',
    use: () => useRecurring(),
    ok: fx.recurringList,
    empty: [],
  },
  {
    name: 'useInsights (payload validated with Zod)',
    path: '/insights',
    use: () => useInsights({ status: 'open' }),
    ok: fx.insightsList.map((i) => ({ ...i, payload: i.payload ?? {} })),
    expected: (d) => {
      const list = d as { id: string; payload: { reasons: string[] } | null }[];
      expect(list.map((i) => i.id)).toEqual(fx.insightsList.map((i) => i.id));
      expect(list.every((i) => i.payload === null || Array.isArray(i.payload.reasons))).toBe(true);
    },
    empty: [],
  },
];

function hook(use: () => UseQueryResult<unknown>) {
  const qc = createQueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return renderHook(use, { wrapper });
}

describe.each(cases)('$name → GET $path', (c) => {
  it('success: returns the typed body', async () => {
    server.use(http.get(`${API}${c.path}`, () => HttpResponse.json(c.ok as object)));
    const { result } = hook(c.use);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    if (c.expected) c.expected(result.current.data);
    else expect(result.current.data).toEqual(c.ok);
  });

  it('error: surfaces the API error envelope as an ApiError, without retrying a 4xx', async () => {
    server.use(
      http.get(`${API}${c.path}`, () =>
        HttpResponse.json(apiError('NOT_FOUND', 'Not here'), { status: 404 }),
      ),
    );
    const { result } = hook(c.use);
    await waitFor(() => expect(result.current.isError).toBe(true));
    const err = result.current.error as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect([err.status, err.code, err.message]).toEqual([404, 'NOT_FOUND', 'Not here']);
    expect(result.current.data).toBeUndefined();
    expect(count(`GET ${c.path.replace(/:[a-z]+/g, '')}`.replace(/\/$/, ''))).toBeLessThanOrEqual(
      1,
    );
  });

  it.skipIf(c.empty === undefined)('empty: returns the empty shape, not an error', async () => {
    server.use(http.get(`${API}${c.path}`, () => HttpResponse.json(c.empty as object)));
    const { result } = hook(c.use);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    if (c.expectedEmpty) c.expectedEmpty(result.current.data);
    else expect(result.current.data).toEqual(c.empty);
  });
});

describe('retry policy over the network', () => {
  it('retries a 5xx twice, then reports the error', async () => {
    let hits = 0;
    server.use(
      http.get(`${API}/wallets`, () => {
        hits += 1;
        return HttpResponse.json(apiError('UNAVAILABLE'), { status: 503 });
      }),
    );
    const { result } = hook(() => useWallets());
    await waitFor(() => expect(result.current.isError).toBe(true), { timeout: 10_000 });
    expect(hits).toBe(3);
    expect((result.current.error as ApiError).status).toBe(503);
  });
});
