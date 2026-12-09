import type { QueryClient, QueryKey } from '@tanstack/react-query';

export interface Rollback {
  rollback: () => void;
}

/**
 * Optimistically rewrite every cached query under `prefix`, returning a rollback for onError.
 * Queries in flight are cancelled first so a late response cannot overwrite the optimistic value.
 */
export async function optimisticPatch<T>(
  qc: QueryClient,
  prefix: QueryKey,
  patch: (data: T) => T,
): Promise<Rollback> {
  await qc.cancelQueries({ queryKey: prefix });
  const snapshot = qc.getQueriesData<T>({ queryKey: prefix });
  for (const [key, data] of snapshot) {
    if (data !== undefined) qc.setQueryData<T>(key, patch(data));
  }
  return {
    rollback: () => {
      for (const [key, data] of snapshot) qc.setQueryData(key, data);
    },
  };
}

export function invalidateAll(qc: QueryClient, keys: readonly QueryKey[]): Promise<void> {
  return Promise.all(keys.map((queryKey) => qc.invalidateQueries({ queryKey }))).then(() => {});
}
