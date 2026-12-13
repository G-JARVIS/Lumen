import { render } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { vi } from 'vitest';

import { AppProviders } from '../app/providers';
import { routes } from '../app/routes';
import { createQueryClient } from '../lib/queries';

export const TEST_USER = {
  id: '00000000-0000-0000-0000-0000000000a1',
  email: 'asha@example.in',
  full_name: 'Asha Rao',
  is_active: true,
  is_demo: false,
  created_at: '2026-11-01T00:00:00Z',
};

export const TEST_WALLET = {
  id: '00000000-0000-0000-0000-0000000000b1',
  user_id: TEST_USER.id,
  name: 'HDFC Savings',
  type: 'bank',
  currency: 'INR',
  opening_balance_minor: 0,
  credit_limit_minor: null,
  is_archived: false,
  balance_minor: 0,
  available_credit_minor: null,
  credit_utilization_percent: null,
  account_last4: null,
  allow_overdraft: true,
  available_minor: 0,
  outstanding_minor: 0,
  over_limit_minor: 0,
  is_overdrawn: false,
  month_in_minor: 0,
  month_out_minor: 0,
  created_at: '2026-11-01T00:00:00Z',
  updated_at: '2026-11-01T00:00:00Z',
};

type Handler = unknown | ((req: Request) => unknown);
export type Handlers = Record<string, Handler>;

/** Route fetches by "METHOD /path"; unknown routes answer 404 so a missing stub is visible. */
export function stubApi(handlers: Handlers) {
  const calls: string[] = [];
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const req = input instanceof Request ? input : new Request(String(input));
    const key = `${req.method} ${new URL(req.url).pathname}`;
    calls.push(key);
    if (!(key in handlers)) {
      return new Response(JSON.stringify({ error: { code: 'NOT_STUBBED', message: key } }), {
        status: 404,
      });
    }
    const h = handlers[key];
    const body = typeof h === 'function' ? await (h as (r: Request) => unknown)(req) : h;
    if (body instanceof Response) return body;
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  return { spy, calls };
}

export function renderApp(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const client = createQueryClient();
  const utils = render(
    <AppProviders client={client}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { ...utils, router, client };
}
