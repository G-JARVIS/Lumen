import { QueryClient } from '@tanstack/react-query';

import { ApiError } from '../api/errors';

/** 4xx answers are final (the 401 refresh already happened inside the fetch layer). */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false;
  return failureCount < 2;
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { staleTime: 30_000, gcTime: 5 * 60_000, retry: shouldRetry },
      mutations: { retry: false },
    },
  });
}
