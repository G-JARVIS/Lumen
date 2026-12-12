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

  it('serializes refresh across tabs through the Web Locks API', async () => {
    const fake = fakeApi();
    const requested: string[] = [];
    const locks = {
      request: vi.fn(async (name: string, cb: () => Promise<boolean>) => {
        requested.push(name);
        return cb();
      }),
    } as unknown as Pick<LockManager, 'request'>;
    const { client } = createApiClient({ baseUrl: BASE, fetchImpl: fake.fetchImpl, locks });

    await client.GET('/api/v1/wallets');

    expect(requested).toEqual(['lumen-auth-refresh']);
  });
});
