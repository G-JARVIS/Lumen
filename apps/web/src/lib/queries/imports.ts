import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useSyncExternalStore } from 'react';

import { api, unwrap } from '../api/client';
import type { components } from '../api/schema';
import { session } from '../api/session';
import { TRANSACTION_DEPENDENTS, qk } from './keys';
import { invalidateAll } from './optimistic';

export type ImportBatchStatus = components['schemas']['ImportBatchStatusResponse'];

/** How often a running import is polled. Imports of a few hundred rows finish in seconds. */
export const IMPORT_POLL_MS = 1_000;

export const isImportRunning = (b: { status: string } | undefined): boolean =>
  b === undefined || b.status === 'pending' || b.status === 'processing';

/**
 * Imports this tab started that are still being categorised. A tiny external store (not query
 * cache) so the shell-level watcher, Settings and the command palette all see the same list.
 */
let active: readonly string[] = [];
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

export const activeImports = {
  get: () => active,
  add(batchId: string) {
    if (!active.includes(batchId)) {
      active = [...active, batchId];
      emit();
    }
  },
  remove(batchId: string) {
    if (active.includes(batchId)) {
      active = active.filter((id) => id !== batchId);
      emit();
    }
  },
  clear() {
    if (active.length) {
      active = [];
      emit();
    }
  },
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
};

// Another user's batch must never be polled with this user's token.
session.subscribe(() => {
  if (session.get().status === 'anonymous') activeImports.clear();
});

export function useActiveImports(): readonly string[] {
  return useSyncExternalStore(activeImports.subscribe, activeImports.get, activeImports.get);
}

/** GET /imports/{id}, polled every second while the batch is still processing. */
export function useImportBatch(batchId: string | null) {
  return useQuery({
    queryKey: qk.imports.detail(batchId ?? ''),
    enabled: batchId !== null,
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/imports/{batch_id}', { params: { path: { batch_id: batchId ?? '' } } }),
      ),
    refetchInterval: (q) => (isImportRunning(q.state.data) ? IMPORT_POLL_MS : false),
  });
}

/** Refresh everything an import changes once its categorisation and analysis are done. */
export function useInvalidateAfterImport() {
  const qc = useQueryClient();
  return useCallback(
    () => invalidateAll(qc, [...TRANSACTION_DEPENDENTS, qk.notifications.all]),
    [qc],
  );
}
