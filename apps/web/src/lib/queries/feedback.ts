/**
 * Category answers (POST /ml/feedback) and their undo (POST /ml/feedback/{id}/undo).
 *
 * - Optimistic: the transaction shows the new category and leaves the review queue at once; a
 *   failed request puts both back.
 * - Idempotent: a second answer for a transaction while the first is in flight reuses the first
 *   request (a double press sends one POST). The server also dedupes a repeat of the latest answer.
 * - Undo restores the snapshot taken before the answer, optimistically, and the server restores
 *   the transaction, merchant rule and seen-merchant state.
 * Afterwards transactions, the review queue (ml), budgets and analytics are refetched.
 */
import {
  useMutation,
  useQueryClient,
  type InfiniteData,
  type QueryClient,
} from '@tanstack/react-query';

import { api, unwrap } from '../api/client';
import type { components } from '../api/schema';
import { qk } from './keys';
import { invalidateAll, type Rollback } from './optimistic';

type S = components['schemas'];
type Txn = S['TransactionResponse'];
type TxnPage = S['TransactionPageResponse'];
type Queue = S['MlReviewQueueResponse'];
type QueueItem = S['MlReviewQueueItemResponse'];
export type FeedbackResult = S['MlFeedbackResponse'];
export type UndoResult = S['MlFeedbackUndoResponse'];

/** Everything a category answer or its undo can change. */
export const FEEDBACK_DEPENDENTS = [
  qk.transactions.all,
  qk.ml.all,
  qk.budgets.all,
  qk.analytics.all,
] as const;

export interface FeedbackInput {
  transactionId: string;
  predictionId?: string | null;
  /** The category being applied. */
  categoryId: string;
}

interface Classification {
  category_id: string | null;
  needs_review: boolean;
}

/** What an answer replaced, kept until it is undone. */
export interface UndoSnapshot {
  transactionId: string;
  previous: Classification | null;
  queueItem: QueueItem | null;
}

// Per QueryClient, so tests (one client each) never share in-flight state.
const inflightByClient = new WeakMap<QueryClient, Map<string, Promise<FeedbackResult>>>();
const snapshotsByClient = new WeakMap<QueryClient, Map<string, UndoSnapshot>>();
const undoInflightByClient = new WeakMap<QueryClient, Map<string, Promise<UndoResult>>>();
function slot<V>(map: WeakMap<QueryClient, Map<string, V>>, qc: QueryClient): Map<string, V> {
  let m = map.get(qc);
  if (!m) map.set(qc, (m = new Map()));
  return m;
}

function patchTxnData(data: unknown, id: string, patch: Partial<Txn>): unknown {
  if (!data || typeof data !== 'object') return data;
  if ('pages' in data) {
    const d = data as InfiniteData<TxnPage>;
    return {
      ...d,
      pages: d.pages.map((p) => ({
        ...p,
        items: p.items.map((t) => (t.id === id ? { ...t, ...patch } : t)),
      })),
    };
  }
  return (data as Txn).id === id ? { ...(data as Txn), ...patch } : data;
}

function findTxn(qc: QueryClient, id: string): Txn | undefined {
  for (const [, data] of qc.getQueriesData<unknown>({ queryKey: qk.transactions.all })) {
    if (!data || typeof data !== 'object') continue;
    if ('pages' in data) {
      const hit = (data as InfiniteData<TxnPage>).pages
        .flatMap((p) => p.items)
        .find((t) => t.id === id);
      if (hit) return hit;
    } else if ((data as Txn).id === id) return data as Txn;
  }
  return undefined;
}

function findQueueItem(qc: QueryClient, id: string): QueueItem | undefined {
  for (const [, q] of qc.getQueriesData<Queue>({ queryKey: [...qk.ml.all, 'review-queue'] })) {
    const hit = q?.items.find((i) => i.transaction_id === id);
    if (hit) return hit;
  }
  return undefined;
}

/** Rewrite the transaction everywhere it is cached; returns the rollback. */
async function patchTransaction(
  qc: QueryClient,
  id: string,
  patch: Partial<Txn>,
): Promise<Rollback> {
  await qc.cancelQueries({ queryKey: qk.transactions.all });
  const snapshot = qc.getQueriesData<unknown>({ queryKey: qk.transactions.all });
  for (const [key, data] of snapshot) qc.setQueryData(key, patchTxnData(data, id, patch));
  return { rollback: () => snapshot.forEach(([key, data]) => qc.setQueryData(key, data)) };
}

async function patchQueue(qc: QueryClient, edit: (q: Queue) => Queue): Promise<Rollback> {
  const prefix = [...qk.ml.all, 'review-queue'];
  await qc.cancelQueries({ queryKey: prefix });
  const snapshot = qc.getQueriesData<Queue>({ queryKey: prefix });
  for (const [key, data] of snapshot) if (data) qc.setQueryData(key, edit(data));
  return { rollback: () => snapshot.forEach(([key, data]) => qc.setQueryData(key, data)) };
}

export function useCategoryFeedback() {
  const qc = useQueryClient();
  const mutation = useMutation({
    mutationFn: (input: FeedbackInput) =>
      unwrap(
        api.POST('/api/v1/ml/feedback', {
          body: {
            transaction_id: input.transactionId,
            prediction_id: input.predictionId ?? null,
            category_id: input.categoryId,
          },
        }),
      ),
    onMutate: async (input) => {
      const txn = findTxn(qc, input.transactionId);
      const queueItem = findQueueItem(qc, input.transactionId) ?? null;
      const previous = txn
        ? { category_id: txn.category_id, needs_review: txn.needs_review }
        : null;
      const txnRollback = await patchTransaction(qc, input.transactionId, {
        category_id: input.categoryId,
        needs_review: false,
      });
      const queueRollback = await patchQueue(qc, (q) => {
        const items = q.items.filter((i) => i.transaction_id !== input.transactionId);
        return { items, total: Math.max(q.total - (q.items.length - items.length), 0) };
      });
      return {
        snapshot: { transactionId: input.transactionId, previous, queueItem } as UndoSnapshot,
        rollback: () => {
          txnRollback.rollback();
          queueRollback.rollback();
        },
      };
    },
    onError: (_e, _input, ctx) => ctx?.rollback(),
    onSuccess: (res, _input, ctx) => {
      if (ctx && res.created) slot(snapshotsByClient, qc).set(res.feedback_id, ctx.snapshot);
    },
    onSettled: () => invalidateAll(qc, FEEDBACK_DEPENDENTS),
  });

  /** One request per transaction at a time: a repeat while in flight returns the same promise. */
  const submit = (input: FeedbackInput): Promise<FeedbackResult> => {
    const inflight = slot(inflightByClient, qc);
    const existing = inflight.get(input.transactionId);
    if (existing) return existing;
    const p = mutation.mutateAsync(input).finally(() => inflight.delete(input.transactionId));
    inflight.set(input.transactionId, p);
    return p;
  };

  return { submit, isPending: mutation.isPending };
}

export function useUndoFeedback() {
  const qc = useQueryClient();
  const mutation = useMutation({
    mutationFn: (feedbackId: string) =>
      unwrap(
        api.POST('/api/v1/ml/feedback/{feedback_id}/undo', {
          params: { path: { feedback_id: feedbackId } },
        }),
      ),
    onMutate: async (feedbackId) => {
      const snap = slot(snapshotsByClient, qc).get(feedbackId);
      if (!snap) return { rollback: () => {} };
      const txnRollback = snap.previous
        ? await patchTransaction(qc, snap.transactionId, snap.previous)
        : { rollback: () => {} };
      const item = snap.queueItem;
      const queueRollback = item
        ? await patchQueue(qc, (q) =>
            q.items.some((i) => i.transaction_id === item.transaction_id)
              ? q
              : { items: [item, ...q.items], total: q.total + 1 },
          )
        : { rollback: () => {} };
      return {
        rollback: () => {
          txnRollback.rollback();
          queueRollback.rollback();
        },
      };
    },
    onError: (_e, _id, ctx) => ctx?.rollback(),
    onSuccess: async (res, feedbackId) => {
      slot(snapshotsByClient, qc).delete(feedbackId);
      // The server's answer is the truth for the transaction.
      await patchTransaction(qc, res.transaction_id, {
        category_id: res.category_id,
        needs_review: res.needs_review,
      });
    },
    onSettled: () => invalidateAll(qc, FEEDBACK_DEPENDENTS),
  });

  /** Undo is idempotent on the server; locally a repeat while in flight reuses the request. */
  const undo = (feedbackId: string): Promise<UndoResult> => {
    const inflight = slot(undoInflightByClient, qc);
    const existing = inflight.get(feedbackId);
    if (existing) return existing;
    const p = mutation.mutateAsync(feedbackId).finally(() => inflight.delete(feedbackId));
    inflight.set(feedbackId, p);
    return p;
  };

  return { undo, isPending: mutation.isPending };
}
