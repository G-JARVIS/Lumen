import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';

import { api, unwrap } from '../api/client';
import type { components } from '../api/schema';
import { TRANSACTION_DEPENDENTS, qk, type TransactionFilters } from './keys';
import { invalidateAll } from './optimistic';

type S = components['schemas'];
export type Transaction = S['TransactionResponse'];
export type TransactionPrediction = NonNullable<Transaction['prediction']>;

const PAGE_SIZE = 50;

/** Cursor-paginated list; `data.pages.flatMap(p => p.items)` gives the rows. */
export function useTransactions(
  filters: TransactionFilters = {},
  options: { enabled?: boolean } = {},
) {
  return useInfiniteQuery({
    enabled: options.enabled ?? true,
    queryKey: qk.transactions.list(filters),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET('/api/v1/transactions', {
          params: {
            query: { limit: PAGE_SIZE, ...filters, ...(pageParam ? { cursor: pageParam } : {}) },
          },
          signal,
        }),
      ),
    getNextPageParam: (last) => (last.has_more && last.next_cursor ? last.next_cursor : null),
    placeholderData: keepPreviousData,
  });
}

export function useTransaction(id: string | undefined) {
  return useQuery({
    queryKey: qk.transactions.detail(id ?? ''),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/transactions/{transaction_id}', {
          params: { path: { transaction_id: id! } },
          signal,
        }),
      ),
    enabled: Boolean(id),
  });
}

export function useCreateTransaction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: S['TransactionCreateRequest']) =>
      unwrap(api.POST('/api/v1/transactions', { body })),
    onSettled: () => invalidateAll(qc, TRANSACTION_DEPENDENTS),
  });
}

export function useUpdateTransaction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: S['TransactionUpdateRequest'] }) =>
      unwrap(
        api.PATCH('/api/v1/transactions/{transaction_id}', {
          params: { path: { transaction_id: id } },
          body,
        }),
      ),
    onSettled: () => invalidateAll(qc, TRANSACTION_DEPENDENTS),
  });
}

export function useDeleteTransaction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE('/api/v1/transactions/{transaction_id}', {
          params: { path: { transaction_id: id } },
        }),
      ),
    onSettled: () => invalidateAll(qc, TRANSACTION_DEPENDENTS),
  });
}
