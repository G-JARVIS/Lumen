/**
 * Typed API client (openapi-fetch over the generated schema) with in-memory auth.
 *
 * 401 handling: refresh through the httpOnly cookie, then retry the original request ONCE.
 * One refresh is shared by everyone who needs it at that moment. Within a tab: one promise (React
 * StrictMode's double effects and parallel 401s collapse into one call). Across tabs: the tab that
 * holds the Web Lock refreshes and posts the result on a BroadcastChannel; the tabs waiting for
 * the lock take that result instead of refreshing again. The message reaches this origin's open
 * tabs only and is never stored.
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
/** The lock can reach a waiting tab just before the message does. */
const SHARED_RESULT_WAIT_MS = 100;

/** A refresh the server answered. Failures to get an answer are not shared: the next tab tries. */
type RefreshResult = { accessToken: string; user: AuthResponse['user'] } | 'signed-out';

type RefreshChannel = Pick<BroadcastChannel, 'postMessage' | 'addEventListener' | 'close'>;

function openRefreshChannel(): RefreshChannel | null {
  return typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(REFRESH_LOCK);
}

/** The next result another tab posts; `within` gives up after a while. */
function listenForResult(channel: RefreshChannel | null) {
  const next = new Promise<RefreshResult>((resolve) => {
    channel?.addEventListener('message', (e) => resolve((e as MessageEvent<RefreshResult>).data));
  });
  return {
    within: (ms: number): Promise<RefreshResult | null> =>
      Promise.race([next, new Promise<null>((resolve) => setTimeout(() => resolve(null), ms))]),
  };
}

export interface ApiClientOptions {
  baseUrl: string;
  /** Injected in tests; defaults to globalThis.fetch. */
  fetchImpl?: (input: Request) => Promise<Response>;
  /** Cross-tab lock manager; defaults to navigator.locks when available. Pass null to disable. */
  locks?: Pick<LockManager, 'request'> | null;
  /** Opens the channel that carries a refresh result to the other tabs. Injected in tests. */
  openChannel?: () => RefreshChannel | null;
}

export function createApiClient({
  baseUrl,
  fetchImpl,
  locks,
  openChannel = openRefreshChannel,
}: ApiClientOptions) {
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

  function apply(result: RefreshResult): boolean {
    if (result === 'signed-out') session.signOut();
    else session.signIn(result.accessToken, result.user);
    return result !== 'signed-out';
  }

  async function performRefresh(channel: RefreshChannel | null = null): Promise<boolean> {
    let res: Response;
    try {
      res = await doFetch(
        new Request(`${baseUrl}/api/v1/auth/refresh`, { method: 'POST', credentials: 'include' }),
      );
    } catch {
      return transientFailure();
    }
    let result: RefreshResult;
    // 204: no refresh cookie, so nobody is signed in. 401/403: it is expired, revoked or reused.
    if (res.status === 204 || res.status === 401 || res.status === 403) {
      result = 'signed-out';
    } else if (res.ok) {
      const body = (await res.json()) as AuthResponse;
      result = { accessToken: body.access_token, user: body.user };
    } else {
      return transientFailure();
    }
    channel?.postMessage(result);
    return apply(result);
  }

  async function refreshAcrossTabs(manager: Pick<LockManager, 'request'>): Promise<boolean> {
    const channel = openChannel();
    const shared = listenForResult(channel);
    try {
      const own = await manager.request(REFRESH_LOCK, { ifAvailable: true }, async (lock) =>
        lock ? performRefresh(channel) : null,
      );
      if (own !== null) return own;
      // Another tab is refreshing right now: wait for it and use its result.
      return await manager.request(REFRESH_LOCK, async () => {
        const result = await shared.within(SHARED_RESULT_WAIT_MS);
        return result ? apply(result) : performRefresh(channel);
      });
    } finally {
      channel?.close();
    }
  }

  /** Refresh the session; concurrent callers share one request. Resolves false when signed out. */
  function refreshSession(): Promise<boolean> {
    if (!inflight) {
      const run = lockManager ? refreshAcrossTabs(lockManager) : performRefresh();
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
