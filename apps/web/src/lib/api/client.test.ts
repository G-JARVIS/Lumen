import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createApiClient } from './client';
import { session } from './session';

const BASE = 'http://api.test';
const user = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'a@example.in',
  full_name: 'A',
  is_active: true,
  is_demo: false,
  created_at: '2026-12-01T00:00:00Z',
};

type Call = { method: string; path: string; auth: string | null; body: string };

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

/** A fake API: `validToken` is accepted, everything else is 401; refresh issues `nextToken`. */
function fakeApi(
  opts: { refreshOk?: boolean; nextToken?: string; alwaysUnauthorized?: boolean } = {},
) {
  const { refreshOk = true, nextToken = 'fresh', alwaysUnauthorized = false } = opts;
  const calls: Call[] = [];
  let validToken = 'fresh';
  const fetchImpl = vi.fn(async (req: Request): Promise<Response> => {
    const path = new URL(req.url).pathname;
    const body = req.method === 'GET' ? '' : await req.text();
    calls.push({ method: req.method, path, auth: req.headers.get('Authorization'), body });
    await new Promise((r) => setTimeout(r, 1)); // keep requests genuinely concurrent
    if (path === '/api/v1/auth/refresh') {
      if (!refreshOk) return json(401, { error: { code: 'AUTH_INVALID_REFRESH', message: 'no' } });
      validToken = nextToken;
      return json(200, { access_token: nextToken, token_type: 'bearer', expires_in: 900, user });
    }
    if (path === '/api/v1/auth/login') {
      return json(401, { error: { code: 'AUTH_INVALID_CREDENTIALS', message: 'bad' } });
    }
    if (alwaysUnauthorized || req.headers.get('Authorization') !== `Bearer ${validToken}`) {
      return json(401, { error: { code: 'AUTH_TOKEN_EXPIRED', message: 'expired' } });
    }
    return json(200, path.endsWith('/wallets') ? [] : { ok: true, echo: body });
  });
  return {
    calls,
    fetchImpl,
    refreshes: () => calls.filter((c) => c.path.endsWith('/refresh')).length,
  };
}

beforeEach(() => {
  session.signIn('stale', user);
});

describe('401 → refresh → single retry', () => {
  it('refreshes once and retries the request with the new token', async () => {
    const fake = fakeApi();
    const { client } = createApiClient({ baseUrl: BASE, fetchImpl: fake.fetchImpl, locks: null });

    const { data, response } = await client.GET('/api/v1/wallets');

    expect(response.status).toBe(200);
    expect(data).toEqual([]);
    expect(fake.calls.map((c) => [c.method, c.path, c.auth])).toEqual([
      ['GET', '/api/v1/wallets', 'Bearer stale'],
      ['POST', '/api/v1/auth/refresh', null],
      ['GET', '/api/v1/wallets', 'Bearer fresh'],
    ]);
    expect(session.get()).toMatchObject({ status: 'authenticated', accessToken: 'fresh' });
  });

  it('retries only once: a second 401 is returned, not looped', async () => {
    const fake = fakeApi({ alwaysUnauthorized: true });
    const { client } = createApiClient({ baseUrl: BASE, fetchImpl: fake.fetchImpl, locks: null });

    const { error, response } = await client.GET('/api/v1/wallets');

    expect(response.status).toBe(401);
    expect(error).toMatchObject({ error: { code: 'AUTH_TOKEN_EXPIRED' } });
    expect(fake.refreshes()).toBe(1);
    expect(fake.calls.filter((c) => c.path === '/api/v1/wallets')).toHaveLength(2);
  });

  it('collapses parallel 401s into a single refresh (single-flight)', async () => {
    const fake = fakeApi();
    const { client } = createApiClient({ baseUrl: BASE, fetchImpl: fake.fetchImpl, locks: null });

    const results = await Promise.all([
      client.GET('/api/v1/wallets'),
      client.GET('/api/v1/categories'),
      client.GET('/api/v1/budgets'),
    ]);

    expect(results.map((r) => r.response.status)).toEqual([200, 200, 200]);
    expect(fake.refreshes()).toBe(1);
  });

  it('dedupes concurrent boot refreshes (React StrictMode runs effects twice)', async () => {
    session.reset();
    const fake = fakeApi();
    const { refreshSession } = createApiClient({
      baseUrl: BASE,
      fetchImpl: fake.fetchImpl,
      locks: null,
    });

    const [a, b] = await Promise.all([refreshSession(), refreshSession()]);

    expect([a, b]).toEqual([true, true]);
    expect(fake.refreshes()).toBe(1);
    expect(session.get().status).toBe('authenticated');
  });

  it('signs out when the refresh fails, without retrying', async () => {
    const fake = fakeApi({ refreshOk: false });
    const { client } = createApiClient({ baseUrl: BASE, fetchImpl: fake.fetchImpl, locks: null });

    const { response } = await client.GET('/api/v1/wallets');

    expect(response.status).toBe(401);
    expect(fake.calls.map((c) => c.path)).toEqual(['/api/v1/wallets', '/api/v1/auth/refresh']);
    expect(session.get()).toEqual({ status: 'anonymous', accessToken: null, user: null });
  });

  it.each([
    ['rate-limited (429)', 429],
    ['server error (503)', 503],
  ])('on boot, a %s refresh is "unavailable", not a logout', async (_label, status) => {
    session.reset();
    const fetchImpl = vi.fn(async () => json(status, { error: { code: 'X', message: 'x' } }));
    const { refreshSession } = createApiClient({ baseUrl: BASE, fetchImpl, locks: null });

    expect(await refreshSession()).toBe(false);
    expect(session.get().status).toBe('unavailable');
  });

  it('on boot, a network failure is "unavailable", not a logout', async () => {
    session.reset();
    const fetchImpl = vi.fn(async () => {
      throw new TypeError('Failed to fetch');
    });
    const { refreshSession } = createApiClient({ baseUrl: BASE, fetchImpl, locks: null });

    expect(await refreshSession()).toBe(false);
    expect(session.get().status).toBe('unavailable');
  });

  it('mid-session, a 429 on refresh keeps the user signed in and returns the original 401', async () => {
    const fetchImpl = vi.fn(async (req: Request) =>
      new URL(req.url).pathname.endsWith('/refresh')
        ? json(429, { error: { code: 'RATE_LIMITED', message: 'slow down' } })
        : json(401, { error: { code: 'AUTH_TOKEN_EXPIRED', message: 'expired' } }),
    );
    const { client } = createApiClient({ baseUrl: BASE, fetchImpl, locks: null });

    const { response } = await client.GET('/api/v1/wallets');

    expect(response.status).toBe(401);
    expect(session.get()).toMatchObject({ status: 'authenticated', accessToken: 'stale' });
  });

  it('a later successful refresh recovers from "unavailable"', async () => {
    session.reset();
    let call = 0;
    const fetchImpl = vi.fn(async () =>
      ++call === 1
        ? json(429, {})
        : json(200, { access_token: 'ok', token_type: 'bearer', expires_in: 900, user }),
    );
    const { refreshSession } = createApiClient({ baseUrl: BASE, fetchImpl, locks: null });

    await refreshSession();
    expect(session.get().status).toBe('unavailable');
    expect(await refreshSession()).toBe(true);
    expect(session.get()).toMatchObject({ status: 'authenticated', accessToken: 'ok' });
  });

  it('never refreshes on auth endpoints (a bad login is just a 401)', async () => {
    session.reset();
    const fake = fakeApi();
    const { login } = createApiClient({ baseUrl: BASE, fetchImpl: fake.fetchImpl, locks: null });

    await expect(login('a@example.in', 'wrong')).rejects.toMatchObject({
      status: 401,
      code: 'AUTH_INVALID_CREDENTIALS',
    });
    expect(fake.refreshes()).toBe(0);
  });

  it('replays the request body on the retry', async () => {
    const fake = fakeApi();
    const { client } = createApiClient({ baseUrl: BASE, fetchImpl: fake.fetchImpl, locks: null });

    const { response } = await client.POST('/api/v1/insights/{insight_id}/feedback', {
      params: { path: { insight_id: '00000000-0000-0000-0000-0000000000aa' } },
      body: { feedback: 'correct' },
    });

    expect(response.status).toBe(200);
    const posts = fake.calls.filter((c) => c.path.endsWith('/feedback'));
    expect(posts).toHaveLength(2);
    expect(posts[1].body).toBe(posts[0].body);
    expect(JSON.parse(posts[1].body)).toEqual({ feedback: 'correct' });
  });

  it('on boot without a refresh cookie (204), the visitor is simply signed out', async () => {
    session.reset();
    const fetchImpl = vi.fn(async () => new Response(null, { status: 204 }));
    const { refreshSession } = createApiClient({ baseUrl: BASE, fetchImpl, locks: null });

    expect(await refreshSession()).toBe(false);
    expect(session.get().status).toBe('anonymous');
  });
});

/** What the browser shares between the tabs of one origin: exclusive locks and a channel. */
function sharedBrowser() {
  let held: Promise<unknown> = Promise.resolve();
  let busy = 0;
  type Work = (lock: object | null) => Promise<unknown>;
  const locks = {
    async request(_name: string, a: { ifAvailable?: boolean } | Work, b?: Work) {
      const work = (typeof a === 'function' ? a : b) as Work;
      if (typeof a !== 'function' && a.ifAvailable && busy > 0) return work(null);
      busy++;
      const run = held.then(() => work({}));
      held = run.catch(() => undefined).finally(() => busy--);
      return run;
    },
  } as unknown as Pick<LockManager, 'request'>;

  const open = new Map<object, ((e: { data: unknown }) => void)[]>();
  const openChannel = () => {
    const listeners: ((e: { data: unknown }) => void)[] = [];
    const channel = {
      postMessage(data: unknown) {
        for (const [other, ls] of open) {
          if (other !== channel) setTimeout(() => ls.forEach((l) => l({ data })), 5);
        }
      },
      addEventListener: (_type: string, l: (e: { data: unknown }) => void) => listeners.push(l),
      close: () => open.delete(channel),
    };
    open.set(channel, listeners);
    return channel as unknown as BroadcastChannel;
  };
  return { locks, openChannel, openChannels: () => open.size };
}

/** A tab: its own copy of the client and session modules, on the shared locks and channel. */
async function openTab(
  browser: ReturnType<typeof sharedBrowser>,
  fetchImpl: (req: Request) => Promise<Response>,
) {
  vi.resetModules();
  const client = await import('./client');
  const { session: tabSession } = await import('./session');
  const { locks, openChannel } = browser;
  return {
    session: tabSession,
    ...client.createApiClient({ baseUrl: BASE, fetchImpl, locks, openChannel }),
  };
}

describe('one refresh shared across tabs', () => {
  it('three tabs and several callers at once send a single refresh request', async () => {
    const browser = sharedBrowser();
    const fake = fakeApi({ nextToken: 'shared' });
    const tabs = [];
    for (let i = 0; i < 3; i++) tabs.push(await openTab(browser, fake.fetchImpl));

    const results = await Promise.all(
      tabs.flatMap((t) => [t.refreshSession(), t.refreshSession()]),
    );

    expect(results).toEqual(Array(6).fill(true));
    expect(fake.refreshes()).toBe(1);
    expect(tabs.map((t) => t.session.token())).toEqual(['shared', 'shared', 'shared']);
    expect(browser.openChannels()).toBe(0);
  });

  it('a waiting tab is signed out too when the refresh token is refused', async () => {
    const browser = sharedBrowser();
    const fake = fakeApi({ refreshOk: false });
    const a = await openTab(browser, fake.fetchImpl);
    const b = await openTab(browser, fake.fetchImpl);

    expect(await Promise.all([a.refreshSession(), b.refreshSession()])).toEqual([false, false]);
    expect(fake.refreshes()).toBe(1);
    expect([a, b].map((t) => t.session.get().status)).toEqual(['anonymous', 'anonymous']);
  });

  it('a waiting tab refreshes itself when the first one got no answer', async () => {
    const browser = sharedBrowser();
    let call = 0;
    const fetchImpl = vi.fn(async () =>
      ++call === 1
        ? json(503, {})
        : json(200, { access_token: 'ok', token_type: 'bearer', expires_in: 900, user }),
    );
    const a = await openTab(browser, fetchImpl);
    const b = await openTab(browser, fetchImpl);

    expect(await Promise.all([a.refreshSession(), b.refreshSession()])).toEqual([false, true]);
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it('a later refresh is a new request, not the old result', async () => {
    const browser = sharedBrowser();
    const fake = fakeApi();
    const a = await openTab(browser, fake.fetchImpl);
    const b = await openTab(browser, fake.fetchImpl);

    await a.refreshSession();
    await b.refreshSession();

    expect(fake.refreshes()).toBe(2);
  });
});
