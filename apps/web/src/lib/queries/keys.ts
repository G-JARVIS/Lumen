/**
 * Query-key factory. Every key starts with its resource name so a mutation can invalidate a whole
 * resource (`qk.transactions.all`) without knowing which filtered lists are cached.
 */
import type { paths } from '../api/schema';

type QueryOf<P extends keyof paths> = paths[P] extends { get: { parameters: { query?: infer Q } } }
  ? NonNullable<Q>
  : never;

export type TransactionFilters = Omit<QueryOf<'/api/v1/transactions'>, 'cursor'>;
export type DateRange = QueryOf<'/api/v1/analytics/summary'>;
export type MonthlyTrendParams = QueryOf<'/api/v1/analytics/monthly-trend'>;
export type BreakdownParams = QueryOf<'/api/v1/analytics/category-breakdown'>;
export type InsightFilters = QueryOf<'/api/v1/insights'>;
export type RecurringStatus = QueryOf<'/api/v1/recurring/detected'>['status'];

export const qk = {
  me: ['me'] as const,
  authConfig: ['auth-config'] as const,
  replay: {
    all: ['replay'] as const,
    stream: ['replay', 'stream'] as const,
    accuracy: ['replay', 'accuracy'] as const,
  },
  wallets: {
    all: ['wallets'] as const,
    /** One wallet's daily balances, or every wallet's when no id is given. */
    history: (days: number, id?: string) => ['wallets', 'history', id ?? null, days] as const,
    preview: (fromId: string, toId: string, amountMinor: number) =>
      ['wallets', 'preview', fromId, toId, amountMinor] as const,
  },
  categories: { all: ['categories'] as const },
  transactions: {
    all: ['transactions'] as const,
    list: (filters: TransactionFilters) => ['transactions', 'list', filters] as const,
    detail: (id: string) => ['transactions', 'detail', id] as const,
  },
  analytics: {
    all: ['analytics'] as const,
    summary: (range: DateRange) => ['analytics', 'summary', range] as const,
    monthlyTrend: (params: MonthlyTrendParams) => ['analytics', 'monthly-trend', params] as const,
    daily: (range: DateRange) => ['analytics', 'daily', range] as const,
    flows: (range: DateRange) => ['analytics', 'flows', range] as const,
    breakdown: (params: BreakdownParams) => ['analytics', 'breakdown', params] as const,
  },
  budgets: {
    all: ['budgets'] as const,
    list: (month?: string) => ['budgets', 'list', month ?? null] as const,
  },
  ml: {
    all: ['ml'] as const,
    budgetRisk: (month?: string) => ['ml', 'budget-risk', month ?? null] as const,
    forecast: (horizon: number) => ['ml', 'forecast', horizon] as const,
    reviewQueue: (limit: number) => ['ml', 'review-queue', limit] as const,
  },
  modelHealth: {
    all: ['model-health'] as const,
    models: ['model-health', 'models'] as const,
    audit: ['model-health', 'audit'] as const,
    report: (name: string, report: string, version?: string) =>
      ['model-health', name, report, version ?? null] as const,
  },
  insights: {
    all: ['insights'] as const,
    list: (filters: InsightFilters) => ['insights', 'list', filters] as const,
  },
  recurring: {
    all: ['recurring'] as const,
    list: (status?: RecurringStatus) => ['recurring', 'list', status ?? null] as const,
  },
  notifications: { all: ['notifications'] as const },
  imports: {
    all: ['imports'] as const,
    detail: (batchId: string) => ['imports', batchId] as const,
  },
  goals: {
    all: ['goals'] as const,
    detail: (id: string) => ['goals', 'detail', id] as const,
    contributions: (id: string) => ['goals', 'contributions', id] as const,
  },
} as const;

/** Everything a new/edited/deleted transaction can change. */
export const TRANSACTION_DEPENDENTS = [
  qk.transactions.all,
  qk.wallets.all,
  qk.analytics.all,
  qk.budgets.all,
  qk.ml.all,
  qk.insights.all,
  qk.recurring.all,
  qk.goals.all,
] as const;
