/**
 * Typed API client (openapi-fetch over the generated schema) with in-memory auth.
 *
 * 401 handling: refresh through the httpOnly cookie, then retry the original request ONCE.
 * Refresh is single-flight per tab (one shared promise — React StrictMode's double effects and
 * parallel 401s collapse into one call) and serialized across tabs with the Web Locks API.
 * This matters because the backend rotates refresh tokens and revokes the whole token family
 * when an old one is reused: two concurrent refreshes would log the user out.
 */
import createClient from 'openapi-fetch';

import { ApiError } from './errors';
import type { components, paths } from './schema';
import { session } from './session';

type AuthResponse = components['schemas']['AuthResponse'];

const AUTH_ENDPOINTS = [
  '/auth/login',
  '/auth/register',
  '/auth/demo',
  '/auth/refresh',
  '/auth/logout',
];
const REFRESH_LOCK = 'lumen-auth-refresh';

export interface ApiClientOptions {
  baseUrl: string;
  /** Injected in tests; defaults to globalThis.fetch. */
  fetchImpl?: (input: Request) => Promise<Response>;
  /** Cross-tab lock manager; defaults to navigator.locks when available. Pass null to disable. */
  locks?: Pick<LockManager, 'request'> | null;
}

export function createApiClient({ baseUrl, fetchImpl, locks }: ApiClientOptions) {
  const doFetch = fetchImpl ?? ((input: Request) => globalThis.fetch(input));
  const lockManager =
    locks !== undefined
      ? locks
      : typeof navigator !== 'undefined'
        ? (navigator.locks ?? null)
        : null;
  let inflight: Promise<boolean> | null = null;

  /**
   * A refresh that could not be answered (429 rate limit, 5xx, network) says nothing about the
   * session: keep an authenticated session as it is, and on boot report "unavailable" so the UI
   * can retry rather than sending a signed-in user to the login page.
   */
  function transientFailure(): false {
    const { status } = session.get();
    if (status === 'unknown' || status === 'unavailable') session.markUnavailable();
    return false;
  }

  async function performRefresh(): Promise<boolean> {
    let res: Response;
    try {
      res = await doFetch(
        new Request(`${baseUrl}/api/v1/auth/refresh`, { method: 'POST', credentials: 'include' }),
      );
    } catch {
      return transientFailure();
    }
    if (res.status === 401 || res.status === 403) {
      session.signOut(); // the refresh token is missing, expired, revoked or reused
      return false;
    }
    if (!res.ok) return transientFailure();
    const body = (await res.json()) as AuthResponse;
    session.signIn(body.access_token, body.user);
    return true;
  }

  async function refreshUnderLock(manager: Pick<LockManager, 'request'>): Promise<boolean> {
    // lib.dom types this as Promise<Promise<boolean>>; awaiting flattens it without a cast.
    return await manager.request(REFRESH_LOCK, performRefresh);
  }

  /** Refresh the session; concurrent callers share one request. Resolves false when signed out. */
  function refreshSession(): Promise<boolean> {
    if (!inflight) {
      const run = lockManager ? refreshUnderLock(lockManager) : performRefresh();
      inflight = run
        .catch(() => transientFailure())
        .finally(() => {
          inflight = null;
        });
    }
    return inflight;
  }

  async function authFetch(request: Request): Promise<Response> {
    const isAuthEndpoint = AUTH_ENDPOINTS.some((p) => new URL(request.url).pathname.endsWith(p));
    const retry = request.clone(); // the body can only be read once; keep a copy for the retry
    const send = (req: Request) => {
      const token = session.token();
      if (token && !isAuthEndpoint) req.headers.set('Authorization', `Bearer ${token}`);
      return doFetch(req);
    };

    const response = await send(request);
    if (response.status !== 401 || isAuthEndpoint) return response;
    const refreshed = await refreshSession();
    return refreshed ? send(retry) : response; // one retry only, never a loop
  }

  const client = createClient<paths>({ baseUrl, fetch: authFetch, credentials: 'include' });

  async function login(email: string, password: string): Promise<AuthResponse> {
    const { data, error, response } = await client.POST('/api/v1/auth/login', {
      body: { email, password },
    });
    if (!data) throw await ApiError.fromResponse(response, error);
    session.signIn(data.access_token, data.user);
    return data;
  }

  async function register(
    email: string,
    password: string,
    fullName?: string,
  ): Promise<AuthResponse> {
    const { data, error, response } = await client.POST('/api/v1/auth/register', {
      body: { email, password, full_name: fullName ?? null },
    });
    if (!data) throw await ApiError.fromResponse(response, error);
    session.signIn(data.access_token, data.user);
    return data;
  }

  /** Sign in to the shared demo account. The server holds its credentials; the browser never does. */
  async function enterDemo(): Promise<AuthResponse> {
    const { data, error, response } = await client.POST('/api/v1/auth/demo');
    if (!data) throw await ApiError.fromResponse(response, error);
    session.signIn(data.access_token, data.user);
    return data;
  }

  async function logout(): Promise<void> {
    try {
      await client.POST('/api/v1/auth/logout');
    } finally {
      session.signOut();
    }
  }

  return { client, authFetch, refreshSession, login, register, enterDemo, logout };
}

export const API_BASE_URL: string = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';

const instance = createApiClient({ baseUrl: API_BASE_URL });
export const api = instance.client;
export const { refreshSession, login, register, enterDemo, logout } = instance;

/** Unwrap an openapi-fetch result: return data or throw ApiError. */
export async function unwrap<T>(
  result: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await result;
  if (response.ok && data !== undefined) return data;
  if (response.ok && response.status === 204) return undefined as T;
  throw await ApiError.fromResponse(response, error);
}
