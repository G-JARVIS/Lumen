/** Session-adjacent resources: me, wallets (+ transfers), categories, notifications, demo data. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, unwrap } from '../api/client';
import type { components } from '../api/schema';
import { activeImports, isImportRunning } from './imports';
import { TRANSACTION_DEPENDENTS, qk } from './keys';
import { invalidateAll, optimisticPatch } from './optimistic';

type S = components['schemas'];
export type Wallet = S['WalletResponse'];
export type WalletHistory = S['WalletBalanceHistoryResponse'];
export type TransferResult = S['TransferResponse'];
export type Category = S['CategoryResponse'];
export type Notification = S['NotificationResponse'];

export function useMe() {
  return useQuery({
    queryKey: qk.me,
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/auth/me', { signal })),
    staleTime: 5 * 60_000,
  });
}

/** Public sign-in options (works signed out): is sign-up open, is there a demo to enter. */
export function useAuthConfig() {
  return useQuery({
    queryKey: qk.authConfig,
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/auth/config', { signal })),
    staleTime: 10 * 60_000,
  });
}

export function useChangePassword() {
  return useMutation({
    mutationFn: (body: S['ChangePasswordRequest']) =>
      unwrap(api.POST('/api/v1/auth/change-password', { body })),
  });
}

export function useDeleteAccount() {
  return useMutation({
    mutationFn: (body: S['DeleteAccountRequest']) =>
      unwrap(api.DELETE('/api/v1/auth/account', { body })),
  });
}

export function useWallets() {
  return useQuery({
    queryKey: qk.wallets.all,
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/wallets', { signal })),
  });
}

/** End-of-day balances of every wallet, for the sparklines. */
export function useWalletsHistory(days = 30) {
  return useQuery({
    queryKey: qk.wallets.history(days),
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/v1/wallets/balance-history', { params: { query: { days } }, signal })),
  });
}

/** End-of-day balances of one wallet. */
export function useWalletHistory(id: string, days: number) {
  return useQuery({
    queryKey: qk.wallets.history(days, id),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/v1/wallets/{wallet_id}/balance-history', {
          params: { path: { wallet_id: id }, query: { days } },
          signal,
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useCreateWallet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: S['WalletCreateRequest']) => unwrap(api.POST('/api/v1/wallets', { body })),
    onSettled: () => invalidateAll(qc, [qk.wallets.all, qk.analytics.all]),
  });
}

export function useUpdateWallet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: S['WalletUpdateRequest'] }) =>
      unwrap(
        api.PATCH('/api/v1/wallets/{wallet_id}', { params: { path: { wallet_id: id } }, body }),
      ),
    onSettled: () => invalidateAll(qc, [qk.wallets.all, qk.analytics.all]),
  });
}

/**
 * Both balances after a transfer, without making it. A read despite being a POST, so it is a query:
 * it follows the form as it changes and drops answers for values already replaced.
 */
export function useTransferPreview(
  p: { fromId: string; toId: string; amountMinor: number } | null,
) {
  return useQuery({
    queryKey: qk.wallets.preview(p?.fromId ?? '', p?.toId ?? '', p?.amountMinor ?? 0),
    queryFn: ({ signal }) =>
      unwrap(
        api.POST('/api/v1/wallets/{wallet_id}/transfer/preview', {
          params: { path: { wallet_id: p!.fromId } },
          body: { to_wallet_id: p!.toId, amount_minor: p!.amountMinor },
          signal,
        }),
      ),
    enabled: p !== null,
    staleTime: 0,
    gcTime: 0,
  });
}

export function useTransfer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ fromId, body }: { fromId: string; body: S['TransferRequest'] }) =>
      unwrap(
        api.POST('/api/v1/wallets/{wallet_id}/transfer', {
          params: { path: { wallet_id: fromId } },
          body,
        }),
      ),
    onSettled: () => invalidateAll(qc, TRANSACTION_DEPENDENTS),
  });
}

export function useCategories() {
  return useQuery({
    queryKey: qk.categories.all,
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/categories', { signal })),
    staleTime: 5 * 60_000,
  });
}

export function useCreateCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: S['CategoryCreateRequest']) =>
      unwrap(api.POST('/api/v1/categories', { body })),
    onSettled: () => invalidateAll(qc, [qk.categories.all]),
  });
}

export function useNotifications() {
  return useQuery({
    queryKey: qk.notifications.all,
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/notifications', { signal })),
    refetchInterval: 60_000,
  });
}

export function useMarkNotificationRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.PATCH('/api/v1/notifications/{notification_id}/read', {
          params: { path: { notification_id: id } },
        }),
      ),
    onMutate: (id) =>
      optimisticPatch<Notification[]>(qc, qk.notifications.all, (list) =>
        list.map((n) => (n.id === id ? { ...n, is_read: true } : n)),
      ),
    onError: (_e, _id, ctx) => ctx?.rollback(),
    onSettled: () => invalidateAll(qc, [qk.notifications.all]),
  });
}

/**
 * Dev/demo only: ingest simulated history through the `simulator` TransactionSource. The API stores
 * the rows and answers 202 at once; categorisation and analysis continue in the background, which
 * the shell's import watcher polls (GET /imports/{id}) and refreshes the data after.
 */
export function useSimulateDemo() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: S['DemoSimulateRequest']) =>
      unwrap(api.POST('/api/v1/demo/simulate', { body })),
    onSuccess: (r) => {
      if (isImportRunning(r.batch)) activeImports.add(r.batch.id);
    },
    // The new rows are listed immediately (uncategorised until the batch finishes).
    onSettled: () => invalidateAll(qc, [...TRANSACTION_DEPENDENTS, qk.notifications.all]),
  });
}

/**
 * Demo account only: replay held-out dataset rows on a simulated timeline. The rows' true categories
 * stay on the server (evaluation table) and only come back as online accuracy.
 */
export function useReplayDays() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: S['ReplayRequest']) => unwrap(api.POST('/api/v1/demo/replay', { body })),
    onSuccess: (r) => {
      if (r.batch && isImportRunning(r.batch)) activeImports.add(r.batch.id);
    },
    onSettled: () =>
      invalidateAll(qc, [...TRANSACTION_DEPENDENTS, qk.notifications.all, qk.replay.all]),
  });
}

export function useReplayStream(enabled: boolean) {
  return useQuery({
    queryKey: qk.replay.stream,
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/demo/replay/live', { signal })),
    enabled,
  });
}

export function useStartReplayStream() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: S['ReplayStreamStartRequest']) =>
      unwrap(api.POST('/api/v1/demo/replay/live/start', { body })),
    onSuccess: (stream) => qc.setQueryData(qk.replay.stream, stream),
  });
}

export function useStopReplayStream() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/demo/replay/live/stop')),
    onSuccess: (stream) => qc.setQueryData(qk.replay.stream, stream),
  });
}

/** Ingests the live-replay rows that have fallen due. Polled while the live feed runs. */
export function useReplayTick() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/demo/replay/live/tick')),
    onSuccess: (tick) => {
      qc.setQueryData(qk.replay.stream, tick.stream);
      if (tick.ingested > 0) {
        if (tick.batch_id) activeImports.add(tick.batch_id);
        void invalidateAll(qc, [...TRANSACTION_DEPENDENTS, qk.replay.accuracy]);
      }
    },
  });
}

export function useReplayAccuracy(enabled: boolean) {
  return useQuery({
    queryKey: qk.replay.accuracy,
    queryFn: ({ signal }) => unwrap(api.GET('/api/v1/demo/replay/accuracy', { signal })),
    enabled,
  });
}
