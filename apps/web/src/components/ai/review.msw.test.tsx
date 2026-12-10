/**
 * Review Stack end to end over MSW: ReviewPanel + FeedbackProvider + the real query client and
 * fetch layer, against a stateful fake of the four endpoints the flow uses (review queue,
 * categories, POST /ml/feedback, POST /ml/feedback/{id}/undo). Covers the optimistic answer,
 * rollback on failure, undo from the stack and from the global Z key, keyboard paths, request
 * idempotency, server-side dedupe (created: false) and the refetch of dependent data.
 */
import { render, renderHook, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import type { ReactNode } from 'react';
import { toast } from 'sonner';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { AppProviders } from '../../app/providers';
import * as fx from '../../dev/fixtures';
import type { components } from '../../lib/api/schema';
import { session } from '../../lib/api/session';
import { createQueryClient, useBudgets } from '../../lib/queries';
import { useCategoryFeedback } from '../../lib/queries/feedback';
import { API, apiError, count, requests, server, setupMswServer } from '../../test/msw';
import { TEST_USER } from '../../test/renderApp';
import { FeedbackProvider, useFeedbackActions, type FeedbackActions } from './FeedbackProvider';
import { ReviewPanel } from './ReviewPanel';

type S = components['schemas'];

setupMswServer();

const [amazon, taxi] = fx.reviewQueue;
const categories: S['CategoryResponse'][] = fx.categories.map((c) => ({
  ...c,
  user_id: null,
  parent_id: null,
  is_system: true,
  icon: null,
  colour: null,
  created_at: '2026-11-01T00:00:00Z',
}));
const catId = (name: string) => categories.find((c) => c.name === name)!.id;

/** A small in-memory API: answered transactions leave the queue; undo puts them back. */
function fakeApi() {
  const state = {
    answered: new Map<string, { feedbackId: string; categoryId: string }>(),
    posted: [] as S['MlFeedbackRequest'][],
    seq: 0,
    /** Hold POST /ml/feedback until released (to observe the optimistic state). */
    gate: null as Promise<void> | null,
    failNext: false,
  };
  server.use(
    http.get(`${API}/categories`, () => HttpResponse.json(categories)),
    http.get(`${API}/budgets`, () => HttpResponse.json([])),
    http.get(`${API}/ml/review-queue`, () => {
      const items = fx.reviewQueue.filter((i) => !state.answered.has(i.transaction_id));
      return HttpResponse.json({ items, total: items.length });
    }),
    http.post(`${API}/ml/feedback`, async ({ request }) => {
      const body = (await request.json()) as S['MlFeedbackRequest'];
      state.posted.push(body);
      const categoryId = body.category_id;
      if (!categoryId)
        return HttpResponse.json(apiError('VALIDATION_ERROR', 'category_id is required'), {
          status: 422,
        });
      if (state.gate) await state.gate;
      if (state.failNext) {
        state.failNext = false;
        return HttpResponse.json(
          { error: { code: 'INTERNAL', message: 'Something went wrong' } },
          { status: 500 },
        );
      }
      const item = fx.reviewQueue.find((i) => i.transaction_id === body.transaction_id)!;
      const latest = state.answered.get(body.transaction_id);
      const created = !(latest && latest.categoryId === categoryId);
      const feedbackId = created
        ? `00000000-0000-4000-8000-${String(900 + ++state.seq).padStart(12, '0')}`
        : latest!.feedbackId;
      state.answered.set(body.transaction_id, { feedbackId, categoryId });
      const res: S['MlFeedbackResponse'] = {
        feedback_id: feedbackId,
        transaction_id: body.transaction_id,
        prediction_id: body.prediction_id ?? item.prediction_id ?? '',
        category_id: categoryId,
        user_label: categories.find((c) => c.id === categoryId)!.name,
        merchant_norm: item.merchant_norm,
        override_saved: true,
        seen_merchant_saved: true,
        created,
      };
      return HttpResponse.json(res, { status: created ? 201 : 200 });
    }),
    http.post(`${API}/ml/feedback/:id/undo`, ({ params }) => {
      const hit = [...state.answered].find(([, a]) => a.feedbackId === params.id);
      if (hit) state.answered.delete(hit[0]);
      const res: S['MlFeedbackUndoResponse'] = {
        feedback_id: String(params.id),
        transaction_id: hit?.[0] ?? amazon.transaction_id,
        category_id: null,
        needs_review: true,
        undone_at: new Date().toISOString(),
      };
      return HttpResponse.json(res);
    }),
  );
  return state;
}

/** Something else on the page that reads data an answer changes (budget spend). */
function BudgetsReader() {
  useBudgets();
  return null;
}

let actions: FeedbackActions | null = null;
function Probe() {
  actions = useFeedbackActions();
  return null;
}

function renderPanel(children: ReactNode = null) {
  const client = createQueryClient();
  render(
    <AppProviders client={client}>
      <FeedbackProvider>
        <ReviewPanel />
        <BudgetsReader />
        <Probe />
        {children}
      </FeedbackProvider>
    </AppProviders>,
  );
  return client;
}

const card = (name: RegExp) => screen.findByRole('article', { name });
const region = () => screen.getByRole('region', { name: 'Review stack' });

beforeEach(() => session.signIn('test-token', TEST_USER));
afterEach(() => {
  toast.dismiss();
  actions = null;
});

describe('Review Stack over the API', () => {
  it('Y answers optimistically, saves the suggested category, then refetches what depends on it', async () => {
    const api = fakeApi();
    let release!: () => void;
    api.gate = new Promise((r) => (release = r));
    renderPanel();
    await card(/Amazon/);
    await waitFor(() => expect(count('GET /budgets')).toBe(1));
    const user = userEvent.setup();
    region().focus();

    await user.keyboard('y');
    // The next card is up while the request is still held by the server.
    expect(await card(/Taxi Bar/)).toBeInTheDocument();
    expect(api.posted).toEqual([
      {
        transaction_id: amazon.transaction_id,
        prediction_id: amazon.prediction_id,
        category_id: catId('Shopping'),
      },
    ]);
    await waitFor(() =>
      expect(screen.queryByRole('article', { name: /Amazon/ })).not.toBeInTheDocument(),
    );
    expect(screen.queryByText(/Amazon.*: Shopping/)).not.toBeInTheDocument(); // not saved yet

    release();
    expect(await screen.findByText(/Amazon.*: Shopping/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Undo (Z)' })).toBeInTheDocument();
    // Settled: the review queue and the budgets reader were fetched again.
    await waitFor(() => expect(count('GET /ml/review-queue')).toBe(2));
    await waitFor(() => expect(count('GET /budgets')).toBe(2));
    expect(await card(/Taxi Bar/)).toBeInTheDocument();
  });

  it('a failed save puts the card back and says why', async () => {
    const api = fakeApi();
    api.failNext = true;
    renderPanel();
    await card(/Amazon/);
    const user = userEvent.setup();
    region().focus();

    await user.keyboard('y');
    expect(
      await screen.findByText(/Could not save the category for Amazon.*Something went wrong/),
    ).toBeInTheDocument();
    expect(await card(/Amazon/)).toBeInTheDocument();
    expect(api.answered.size).toBe(0);
    expect(count('POST /ml/feedback')).toBe(1);
  });

  it('Z in the stack undoes on the server and brings the card back', async () => {
    const api = fakeApi();
    renderPanel();
    await card(/Amazon/);
    const user = userEvent.setup();
    region().focus();

    await user.keyboard('y');
    await screen.findByText(/Amazon.*: Shopping/);
    const feedbackId = api.answered.get(amazon.transaction_id)!.feedbackId;

    await user.keyboard('z');
    expect(await card(/Amazon/)).toBeInTheDocument();
    await waitFor(() => expect(count(`POST /ml/feedback/${feedbackId}/undo`)).toBe(1));
    expect(await screen.findByText(/Undone: Amazon.* is back in review/)).toBeInTheDocument();
    expect(api.answered.has(amazon.transaction_id)).toBe(false);
    // After the refetch the server's queue has it again, so it stays.
    await waitFor(() => expect(count('GET /ml/review-queue')).toBeGreaterThanOrEqual(3));
    expect(await card(/Amazon/)).toBeInTheDocument();
  });

  it('Z anywhere on the page (outside the stack) undoes the latest answer while its toast is up', async () => {
    const api = fakeApi();
    renderPanel(<input aria-label="Search" />);
    await card(/Amazon/);
    const user = userEvent.setup();
    region().focus();
    await user.keyboard('y');
    await screen.findByText(/Amazon.*: Shopping/);
    const feedbackId = api.answered.get(amazon.transaction_id)!.feedbackId;

    // Typing a z in a text field is text, not undo.
    await user.click(screen.getByRole('textbox', { name: 'Search' }));
    await user.keyboard('z');
    expect(count(`POST /ml/feedback/${feedbackId}/undo`)).toBe(0);

    (document.activeElement as HTMLElement).blur();
    await user.keyboard('z');
    await waitFor(() => expect(count(`POST /ml/feedback/${feedbackId}/undo`)).toBe(1));
    expect(await card(/Amazon/)).toBeInTheDocument();
  });

  it('N then a category chosen by keyboard saves that category', async () => {
    const api = fakeApi();
    renderPanel();
    await card(/Amazon/);
    const user = userEvent.setup();
    region().focus();

    await user.keyboard('n');
    const picker = screen.getByRole('combobox', { name: 'Correct category' });
    expect(picker).toHaveFocus();
    await user.selectOptions(picker, 'Quick Commerce');
    await user.tab();
    expect(screen.getByRole('button', { name: 'Save' })).toHaveFocus();
    await user.keyboard('{Enter}');

    expect(await screen.findByText(/Amazon.*: Quick Commerce/)).toBeInTheDocument();
    expect(api.posted.map((p) => p.category_id)).toEqual([catId('Quick Commerce')]);
    expect(await card(/Taxi Bar/)).toBeInTheDocument();
  });

  it('arrows move between cards and E opens the explanation for the current one', async () => {
    fakeApi();
    renderPanel();
    await card(/Amazon/);
    const user = userEvent.setup();
    region().focus();

    await user.keyboard('{ArrowRight}');
    expect(await card(/Taxi Bar/)).toBeInTheDocument();
    await user.keyboard('{ArrowLeft}');
    expect(await card(/Amazon/)).toBeInTheDocument();
    await user.keyboard('{ArrowRight}');
    await card(/Taxi Bar/);

    await user.keyboard('e');
    const drawer = await screen.findByRole('dialog', { name: `Why ${taxi.predicted_label}?` });
    expect(drawer).toBeInTheDocument();
    expect(count('POST /ml/feedback')).toBe(0);
  });
});

describe('Category feedback idempotency', () => {
  it('two answers for one transaction while the first is in flight send one request', async () => {
    const api = fakeApi();
    let release!: () => void;
    api.gate = new Promise((r) => (release = r));
    const client = createQueryClient();
    const { result } = renderHook(() => useCategoryFeedback(), {
      wrapper: ({ children }) => <AppProviders client={client}>{children}</AppProviders>,
    });
    const input = { transactionId: amazon.transaction_id, categoryId: catId('Shopping') };
    const a = result.current.submit(input);
    const b = result.current.submit(input);
    expect(b).toBe(a);
    release();
    const [ra, rb] = await Promise.all([a, b]);
    expect(rb.feedback_id).toBe(ra.feedback_id);
    expect(count('POST /ml/feedback')).toBe(1);
  });

  it('a repeat the server dedupes (created: false) adds no second undo entry', async () => {
    const api = fakeApi();
    renderPanel();
    await card(/Amazon/);
    const decision = {
      transactionId: amazon.transaction_id,
      predictionId: amazon.prediction_id,
      categoryId: catId('Shopping'),
      merchant: 'Amazon',
      categoryName: 'Shopping',
    };
    const first = await actions!.decide(decision);
    const second = await actions!.decide(decision);
    expect([first.created, second.created]).toEqual([true, false]);
    expect(second.feedback_id).toBe(first.feedback_id);
    expect(count('POST /ml/feedback')).toBe(2);

    const user = userEvent.setup();
    (document.activeElement as HTMLElement | null)?.blur();
    await user.keyboard('z');
    await waitFor(() => expect(count(`POST /ml/feedback/${first.feedback_id}/undo`)).toBe(1));
    await screen.findByText(/Undone: Amazon/);
    // Nothing left to undo: a second Z sends nothing.
    await user.keyboard('z');
    await new Promise((r) => setTimeout(r, 50));
    expect(requests.filter((r) => r.endsWith('/undo'))).toHaveLength(1);
    expect(api.answered.size).toBe(0);
  });
});
