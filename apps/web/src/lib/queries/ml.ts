/** Forecast, budget risk and the categorisation review queue (answers: ./feedback). */
import { useQuery } from '@tanstack/react-query';

import { api, unwrap } from '../api/client';
import type { components } from '../api/schema';
import { qk } from './keys';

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
