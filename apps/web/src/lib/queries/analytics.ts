import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api, unwrap } from '../api/client';
import type { components } from '../api/schema';
import { qk, type BreakdownParams, type DateRange, type MonthlyTrendParams } from './keys';

type S = components['schemas'];
export type AnalyticsSummary = S['AnalyticsSummaryResponse'];
export type MonthlyTrendItem = S['MonthlyTrendItemResponse'];
export type DailyTotals = S['DailyTotalsItemResponse'];
export type MoneyFlows = S['MoneyFlowsResponse'];
export type CategoryBreakdownItem = S['CategoryBreakdownItemResponse'];

export function useAnalyticsSummary(range: DateRange = {}) {
  return useQuery({
    queryKey: qk.analytics.summary(range),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/analytics/summary', { params: { query: range }, signal })),
    placeholderData: keepPreviousData,
  });
}

export function useMonthlyTrend(params: MonthlyTrendParams = {}) {
  return useQuery({
    queryKey: qk.analytics.monthlyTrend(params),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/analytics/monthly-trend', { params: { query: params }, signal })),
    placeholderData: keepPreviousData,
  });
}

/** Per-day income/expense bucketed in the user's timezone; every day in range is present. */
export function useDailyTotals(range: DateRange = {}) {
  return useQuery({
    queryKey: qk.analytics.daily(range),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/analytics/daily', { params: { query: range }, signal })),
    placeholderData: keepPreviousData,
  });
}

/** income category → wallet → expense category graph (defaults to month-to-date). */
export function useMoneyFlows(range: DateRange = {}) {
  return useQuery({
    queryKey: qk.analytics.flows(range),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/analytics/flows', { params: { query: range }, signal })),
    placeholderData: keepPreviousData,
  });
}

export function useCategoryBreakdown(params: BreakdownParams = {}) {
  return useQuery({
    queryKey: qk.analytics.breakdown(params),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/analytics/category-breakdown', { params: { query: params }, signal }),
      ),
    placeholderData: keepPreviousData,
  });
}
