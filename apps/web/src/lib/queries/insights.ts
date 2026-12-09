/**
 * Insights. The API types `payload` as an open dict, so it is validated here with Zod: a payload
 * that does not match becomes `null` and the UI shows the insight without ML detail rather than
 * guessing.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';

import { api, unwrap } from '../api/client';
import type { components } from '../api/schema';
import { qk, type InsightFilters } from './keys';
import { invalidateAll, optimisticPatch, singleFlight } from './optimistic';

type InsightResponse = components['schemas']['InsightResponse'];

// Built on first use: a top-level schema call is a side effect the bundler must keep, which would
// pull zod into every chunk that imports this module (including the shell).
const buildSchema = () =>
  z.looseObject({
    reasons: z.array(z.string()).default([]),
    contributions: z.record(z.string(), z.number()).default({}),
    score: z.number().min(0).optional(),
    anomaly_type: z.string().optional(),
    low_confidence: z.boolean().default(false),
    merchant_norm: z.string().nullable().optional(),
    amount_minor: z.number().int().optional(),
  });
let schema: ReturnType<typeof buildSchema> | undefined;
export const insightPayloadSchema = () => (schema ??= buildSchema());
export type InsightPayload = z.infer<ReturnType<typeof buildSchema>>;

export type InsightFeedback = 'correct' | 'not_useful' | 'dismiss';
export type InsightStatus = 'open' | 'correct' | 'not_useful' | 'dismissed';
export type Insight = Omit<InsightResponse, 'payload' | 'status'> & {
  status: InsightStatus | (string & {});
  payload: InsightPayload | null;
};

export function parseInsight(raw: InsightResponse): Insight {
  const parsed = insightPayloadSchema().safeParse(raw.payload);
  if (!parsed.success && import.meta.env.DEV) {
    console.warn('[insights] payload failed validation', raw.id, parsed.error.issues);
  }
  return { ...raw, payload: parsed.success ? parsed.data : null };
}

const statusAfter = (f: InsightFeedback): InsightStatus => (f === 'dismiss' ? 'dismissed' : f);

export function useInsights(filters: InsightFilters = {}) {
  return useQuery({
    queryKey: qk.insights.list(filters),
    queryFn: async ({ signal }) =>
      (await unwrap(api.GET('/api/v1/insights', { params: { query: filters }, signal }))).map(
        parseInsight,
      ),
  });
}

export interface InsightFeedbackInput {
  id: string;
  feedback: InsightFeedback;
}

/**
 * Correct / Not useful / Dismiss. Optimistic: the cached status changes at once and is rolled back
 * if the API refuses. `submit` sends one request per insight at a time, so a double press is one
 * piece of feedback. `pending` names the answer in flight, for the button spinner.
 */
export function useInsightFeedback() {
  const qc = useQueryClient();
  const mutation = useMutation({
    mutationFn: ({ id, feedback }: InsightFeedbackInput) =>
      unwrap(
        api.POST('/api/v1/insights/{insight_id}/feedback', {
          params: { path: { insight_id: id } },
          body: { feedback },
        }),
      ),
    onMutate: ({ id, feedback }) =>
      optimisticPatch<Insight[]>(qc, qk.insights.all, (list) =>
        list.map((i) => (i.id === id ? { ...i, status: statusAfter(feedback) } : i)),
      ),
    onError: (_e, _vars, ctx) => ctx?.rollback(),
    onSettled: () => invalidateAll(qc, [qk.insights.all, qk.notifications.all]),
  });

  const submit = (input: InsightFeedbackInput) =>
    singleFlight(qc, `insight-feedback:${input.id}`, () => mutation.mutateAsync(input));

  return {
    submit,
    pending: mutation.isPending ? (mutation.variables ?? null) : null,
    error: mutation.error,
  };
}
