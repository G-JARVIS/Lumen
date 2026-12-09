import { QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, expectTypeOf, it, vi } from 'vitest';

import { ApiError } from '../api/errors';
import { session } from '../api/session';
import {
  createQueryClient,
  parseInsight,
  qk,
  shouldRetry,
  useCategoryFeedback,
  useInsightFeedback,
  useRecurringDecision,
  useTransactions,
  type Insight,
  type RecurringCandidate,
  type ReviewQueue,
  type Transaction,
} from './index';

const ID = (n: number) => `00000000-0000-0000-0000-${String(n).padStart(12, '0')}`;

function insight(n: number, payload: unknown = { reasons: ['3.1× your usual'], score: 0.8 }) {
  return {
    id: ID(n),
    user_id: ID(99),
    txn_id: ID(100 + n),
    type: 'anomaly_amount_spike',
    severity: 'medium',
    payload: payload as Record<string, unknown>,
    status: 'open',
    created_at: '2026-12-01T10:00:00Z',
  };
}

function reviewItem(n: number) {
  return {
    transaction_id: ID(n),
    prediction_id: ID(200 + n),
    merchant_raw: 'SWIGGY*1234',
    merchant_norm: 'swiggy',
    description: null,
    amount_minor: 45000,
    occurred_at: '2026-12-01T10:00:00Z',
    predicted_label: 'Food & Dining',
    confidence: 0.62,
    margin: 0.1,
    band: 'review',
    is_ambiguous: false,
    unseen_score: null,
    uncertainty: 0.38,
    explanation: [],
    model_version: 'v1',
  };
}

function setup() {
  const qc = createQueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return { qc, wrapper };
}

/** fetch that answers with `status` after `gate` resolves, so optimistic state is observable. */
function gatedFetch(status: number, body: unknown) {
  let open!: () => void;
  const gate = new Promise<void>((r) => (open = r));
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
    await gate;
    return new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  return { spy, open };
}

afterEach(() => vi.restoreAllMocks());

describe('insight payload validation', () => {
  it('keeps a well-formed payload and applies defaults', () => {
    const i = parseInsight(insight(1, { reasons: ['r'], anomaly_type: 'amount_spike' }));
    expect(i.payload).toMatchObject({
      reasons: ['r'],
      contributions: {},
      low_confidence: false,
      anomaly_type: 'amount_spike',
    });
  });

  it('nulls a malformed payload instead of guessing', () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    expect(parseInsight(insight(1, { reasons: 'not-a-list' })).payload).toBeNull();
    expect(parseInsight(insight(1, { amount_minor: 12.5 })).payload).toBeNull(); // paise must be int
  });
});

describe('useInsightFeedback (optimistic)', () => {
  it('updates the status immediately and rolls back when the API fails', async () => {
    session.signIn('t', { id: ID(99) } as never);
    const { qc, wrapper } = setup();
    const key = qk.insights.list({});
    qc.setQueryData<Insight[]>(key, [parseInsight(insight(1)), parseInsight(insight(2))]);
    const { open } = gatedFetch(500, { error: { code: 'BOOM', message: 'x' } });

    const { result } = renderHook(() => useInsightFeedback(), { wrapper });
    let done!: Promise<unknown>;
    act(() => {
      done = result.current.submit({ id: ID(1), feedback: 'dismiss' });
    });

    await waitFor(() =>
      expect(qc.getQueryData<Insight[]>(key)?.map((i) => i.status)).toEqual(['dismissed', 'open']),
    );
    expect(result.current.pending).toEqual({ id: ID(1), feedback: 'dismiss' });
    open();
    await expect(done).rejects.toBeInstanceOf(ApiError);
    await waitFor(() => expect(result.current.error).toBeInstanceOf(ApiError));
    expect(qc.getQueryData<Insight[]>(key)?.map((i) => i.status)).toEqual(['open', 'open']);
  });

  it('sends one request when the same insight is answered twice while in flight', async () => {
    session.signIn('t', { id: ID(99) } as never);
    const { qc, wrapper } = setup();
    qc.setQueryData<Insight[]>(qk.insights.list({}), [parseInsight(insight(1))]);
    const { spy, open } = gatedFetch(200, { feedback_id: ID(300) });

    const { result } = renderHook(() => useInsightFeedback(), { wrapper });
    let a!: Promise<unknown>;
    let b!: Promise<unknown>;
    act(() => {
      a = result.current.submit({ id: ID(1), feedback: 'correct' });
      b = result.current.submit({ id: ID(1), feedback: 'correct' });
    });
    expect(b).toBe(a);
    open();
    await a;
    const posts = spy.mock.calls.filter(([req]) => (req as Request).method === 'POST');
    expect(posts).toHaveLength(1);
  });
});

describe('useRecurringDecision (optimistic)', () => {
  it('moves the candidate at once and restores it when the API fails', async () => {
    session.signIn('t', { id: ID(99) } as never);
    const { qc, wrapper } = setup();
    const key = qk.recurring.list(undefined);
    qc.setQueryData<RecurringCandidate[]>(key, [
      { id: ID(1), status: 'detected' } as RecurringCandidate,
    ]);
    const { open } = gatedFetch(404, {
      error: { code: 'RECURRING_CANDIDATE_NOT_FOUND', message: 'x' },
    });

    const { result } = renderHook(() => useRecurringDecision(), { wrapper });
    let done!: Promise<unknown>;
    act(() => {
      done = result.current.submit({ id: ID(1), decision: 'confirm' });
    });
    await waitFor(() =>
      expect(qc.getQueryData<RecurringCandidate[]>(key)?.[0]?.status).toBe('confirmed'),
    );
    open();
    await expect(done).rejects.toBeInstanceOf(ApiError);
    expect(qc.getQueryData<RecurringCandidate[]>(key)?.[0]?.status).toBe('detected');
  });
});

describe('useCategoryFeedback (optimistic)', () => {
  it('removes the item from every cached review queue, keeping totals consistent', async () => {
    session.signIn('t', { id: ID(99) } as never);
    const { qc, wrapper } = setup();
    qc.setQueryData<ReviewQueue>(qk.ml.reviewQueue(50), {
      items: [reviewItem(1), reviewItem(2)],
      total: 7,
    });
    const { open } = gatedFetch(201, { feedback_id: ID(300), created: true });

    const { result } = renderHook(() => useCategoryFeedback(), { wrapper });
    let done!: Promise<unknown>;
    act(() => {
      done = result.current.submit({
        transactionId: ID(1),
        predictionId: ID(201),
        categoryId: ID(400),
      });
    });

    await waitFor(() =>
      expect(qc.getQueryData<ReviewQueue>(qk.ml.reviewQueue(50))).toMatchObject({
        items: [{ transaction_id: ID(2) }],
        total: 6,
      }),
    );
    open();
    await expect(done).resolves.toMatchObject({ feedback_id: ID(300) });
  });
});

describe('retry policy', () => {
  it('does not retry 4xx, retries 5xx/network twice', () => {
    expect(shouldRetry(0, new ApiError(404, 'NOT_FOUND', ''))).toBe(false);
    expect(shouldRetry(0, new ApiError(422, 'INVALID', ''))).toBe(false);
    expect(shouldRetry(0, new ApiError(503, 'DOWN', ''))).toBe(true);
    expect(shouldRetry(1, new TypeError('network'))).toBe(true);
    expect(shouldRetry(2, new TypeError('network'))).toBe(false);
  });
});

describe('hook types come from the OpenAPI schema', () => {
  it('useTransactions pages carry typed rows with the embedded prediction', () => {
    type Page = NonNullable<ReturnType<typeof useTransactions>['data']>['pages'][number];
    expectTypeOf<Page['items'][number]>().toEqualTypeOf<Transaction>();
    expectTypeOf<Transaction['amount_minor']>().toEqualTypeOf<number>();
    expectTypeOf<NonNullable<Transaction['prediction']>['band']>().not.toBeUnknown();
  });
});
