/** Budgets, goals and recurring payments. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap } from '../api/client';
import type { components } from '../api/schema';
import { qk, type RecurringStatus } from './keys';
import { invalidateAll } from './optimistic';

type S = components['schemas'];
export type BudgetStatus = S['BudgetStatusResponse'];
export type Goal = S['GoalResponse'];
export type GoalContribution = S['GoalContributionResponse'];
export type RecurringCandidate = S['RecurringCandidateResponse'];

// ── Budgets ──────────────────────────────────────────────────────────────────

export function useBudgets(month?: string) {
  return useQuery({
    queryKey: qk.budgets.list(month),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/budgets', { params: { query: month ? { month } : {} }, signal })),
  });
}

export function useCreateBudget() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: S['BudgetCreateRequest']) => unwrap(api.POST('/api/v1/budgets', { body })),
    onSettled: () => invalidateAll(qc, [qk.budgets.all, qk.ml.all]),
  });
}

export function useUpdateBudget() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: S['BudgetUpdateRequest'] }) =>
      unwrap(
        api.PATCH('/api/v1/budgets/{budget_id}', { params: { path: { budget_id: id } }, body }),
      ),
    onSettled: () => invalidateAll(qc, [qk.budgets.all, qk.ml.all]),
  });
}

export function useDeleteBudget() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE('/api/v1/budgets/{budget_id}', { params: { path: { budget_id: id } } })),
    onSettled: () => invalidateAll(qc, [qk.budgets.all, qk.ml.all]),
  });
}

// ── Goals ────────────────────────────────────────────────────────────────────

export function useGoals() {
  return useQuery({
    queryKey: qk.goals.all,
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/goals', { signal })),
  });
}

export function useGoalContributions(goalId: string | undefined) {
  return useQuery({
    queryKey: qk.goals.contributions(goalId ?? ''),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/goals/{goal_id}/contributions', {
          params: { path: { goal_id: goalId! } },
          signal,
        }),
      ),
    enabled: Boolean(goalId),
  });
}

export function useCreateGoal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: S['GoalCreateRequest']) => unwrap(api.POST('/api/v1/goals', { body })),
    onSettled: () => invalidateAll(qc, [qk.goals.all]),
  });
}

export function useUpdateGoal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: S['GoalUpdateRequest'] }) =>
      unwrap(api.PATCH('/api/v1/goals/{goal_id}', { params: { path: { goal_id: id } }, body })),
    onSettled: () => invalidateAll(qc, [qk.goals.all]),
  });
}

export function useAddGoalContribution() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ goalId, body }: { goalId: string; body: S['GoalContributionCreateRequest'] }) =>
      unwrap(
        api.POST('/api/v1/goals/{goal_id}/contributions', {
          params: { path: { goal_id: goalId } },
          body,
        }),
      ),
    onSettled: () => invalidateAll(qc, [qk.goals.all]),
  });
}

// ── Recurring ────────────────────────────────────────────────────────────────

export function useRecurring(status?: RecurringStatus) {
  return useQuery({
    queryKey: qk.recurring.list(status),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/recurring/detected', {
          params: { query: status ? { status } : {} },
          signal,
        }),
      ),
  });
}

export function useRecurringDecision() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: 'confirm' | 'reject' }) =>
      decision === 'confirm'
        ? unwrap(
            api.POST('/api/v1/recurring/{candidate_id}/confirm', {
              params: { path: { candidate_id: id } },
            }),
          )
        : unwrap(
            api.POST('/api/v1/recurring/{candidate_id}/reject', {
              params: { path: { candidate_id: id } },
            }),
          ),
    onSettled: () => invalidateAll(qc, [qk.recurring.all, qk.insights.all]),
  });
}
