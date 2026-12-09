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

// Per QueryClient, so tests (one client each) never share in-flight state.
const flights = new WeakMap<QueryClient, Map<string, Promise<unknown>>>();

/**
 * At most one request per `key` at a time: a repeat while one is in flight (a double press) gets
 * the same promise instead of sending a second request.
 */
export function singleFlight<T>(qc: QueryClient, key: string, run: () => Promise<T>): Promise<T> {
  let inflight = flights.get(qc);
  if (!inflight) flights.set(qc, (inflight = new Map()));
  const existing = inflight.get(key);
  if (existing) return existing as Promise<T>;
  const map = inflight;
  const p = run().finally(() => map.delete(key));
  map.set(key, p);
  return p;
}

export function invalidateAll(qc: QueryClient, keys: readonly QueryKey[]): Promise<void> {
  return Promise.all(keys.map((queryKey) => qc.invalidateQueries({ queryKey }))).then(() => {});
}
