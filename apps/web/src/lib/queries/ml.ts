/** Forecast, budget risk, and the categorisation review queue + feedback. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap } from '../api/client';
import type { components } from '../api/schema';
import { qk } from './keys';
import { invalidateAll, optimisticPatch } from './optimistic';

type S = components['schemas'];
export type Forecast = S['MlForecastResponse'];
export type BudgetRisk = S['MlBudgetRiskResponse'];
export type ReviewQueue = S['MlReviewQueueResponse'];
export type ReviewItem = S['MlReviewQueueItemResponse'];

export function useForecast(horizon = 30) {
  return useQuery({
    queryKey: qk.ml.forecast(horizon),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/ml/forecast', { params: { query: { horizon } }, signal })),
    staleTime: 5 * 60_000,
  });
}

export function useBudgetRisk(month?: string) {
  return useQuery({
    queryKey: qk.ml.budgetRisk(month),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/ml/budget-risk', { params: { query: month ? { month } : {} }, signal }),
      ),
    staleTime: 5 * 60_000,
  });
}

export function useReviewQueue(limit = 50) {
  return useQuery({
    queryKey: qk.ml.reviewQueue(limit),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/ml/review-queue', { params: { query: { limit } }, signal })),
  });
}

/**
 * Confirm or correct a categorisation. The item leaves the review queue immediately and comes
 * back if the request fails.
 */
export function useCategoryFeedback() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: S['MlFeedbackRequest']) => unwrap(api.POST('/api/v1/ml/feedback', { body })),
    onMutate: (body) =>
      optimisticPatch<ReviewQueue>(qc, [...qk.ml.all, 'review-queue'], (q) => {
        const items = q.items.filter((i) => i.transaction_id !== body.transaction_id);
        return { items, total: q.total - (q.items.length - items.length) };
      }),
    onError: (_e, _body, ctx) => ctx?.rollback(),
    onSettled: () => invalidateAll(qc, [qk.ml.all, qk.transactions.all, qk.analytics.all]),
  });
}
