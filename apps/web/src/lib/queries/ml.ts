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

/** Forecasts are precomputed off the request path (ADR-0015). While the stored one is missing
 * ("computing": a moving-average stand-in) or older than the latest changes ("stale"), poll until
 * the worker's result is in. Each poll is a cheap read: the API never fits a model. */
export const PENDING_FORECAST_POLL_MS = 5_000;
type HasStatus = { status: Forecast['status'] };
export function pollWhilePending<T extends HasStatus>(data: T | undefined): number | false {
  return data && data.status !== 'ready' ? PENDING_FORECAST_POLL_MS : false;
}

export function useForecast(horizon = 30) {
  return useQuery({
    queryKey: qk.ml.forecast(horizon),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/ml/forecast', { params: { query: { horizon } }, signal })),
    staleTime: 5 * 60_000,
    refetchInterval: (query) => pollWhilePending(query.state.data),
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
    refetchInterval: (query) => pollWhilePending(query.state.data),
  });
}

export function useReviewQueue(limit = 50) {
  return useQuery({
    queryKey: qk.ml.reviewQueue(limit),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/ml/review-queue', { params: { query: { limit } }, signal })),
  });
}
