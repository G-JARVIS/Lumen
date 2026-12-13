import { QueryClient } from '@tanstack/react-query';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeAll, describe, expect, it } from 'vitest';

import { bindCacheToSession } from '../app/providers';
import { safeNext } from '../app/guards';
import { session } from '../lib/api/session';
import { setMedia } from '../test/media';
import { renderApp, stubApi, TEST_USER, TEST_WALLET } from '../test/renderApp';

const signedInApi = (extra: Record<string, unknown> = {}) =>
  stubApi({
    'GET /api/v1/wallets': [TEST_WALLET],
    'GET /api/v1/notifications': [],
    'GET /api/v1/categories': [],
    'GET /api/v1/auth/me': TEST_USER,
    ...extra,
  });

// The dashboard route pulls in the widget tree; transform it once up front (several seconds cold in
// jsdom) so each test's waits measure the app, not the module transform.
beforeAll(async () => {
  await import('../pages/DashboardPage');
}, 60_000);

describe('command palette (Ctrl/Cmd + K)', () => {
  it('opens with Ctrl+K, filters, navigates on Enter and closes', async () => {
    session.signIn('token', TEST_USER);
    signedInApi();
    const user = userEvent.setup();
    const { router } = renderApp('/');
    await screen.findByRole('heading', {
      level: 1,
      name: /good (morning|afternoon|evening), asha/i,
    });

    await user.keyboard('{Control>}k{/Control}');
    const dialog = await screen.findByRole('dialog', { name: 'Command palette' });
    const input = within(dialog).getByRole('combobox');
    expect(input).toHaveFocus();

    await user.type(input, 'budg');
    const options = within(dialog).getAllByRole('option');
    expect(options.map((o) => o.textContent)).toEqual(['Budgets']);

    await user.keyboard('{Enter}');
    await waitFor(() => expect(router.state.location.pathname).toBe('/budgets'));
    expect(screen.queryByRole('dialog', { name: 'Command palette' })).not.toBeInTheDocument();
    expect(await screen.findByRole('heading', { level: 1, name: 'Budgets' })).toBeInTheDocument();
  });

  it('matches page keywords and closes on Escape', async () => {
    session.signIn('token', TEST_USER);
    signedInApi();
    const user = userEvent.setup();
    renderApp('/');
    await screen.findByRole('heading', { level: 1 });

    await user.keyboard('{Meta>}k{/Meta}');
    const dialog = await screen.findByRole('dialog', { name: 'Command palette' });
    await user.type(within(dialog).getByRole('combobox'), 'subscriptions');
    expect(
      within(dialog)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Recurring']);

    await user.keyboard('{Escape}');
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Command palette' })).not.toBeInTheDocument(),
    );
  });

  it('is also reachable from the top-bar search button', async () => {
    session.signIn('token', TEST_USER);
    signedInApi();
    const user = userEvent.setup();
    renderApp('/');
    // Two triggers share the name (wide field ≥ 640px, icon on phones); CSS shows one of them.
    const [wide] = await screen.findAllByRole('button', { name: /search or jump to/i });
    await user.click(wide);
    expect(await screen.findByRole('dialog', { name: 'Command palette' })).toBeInTheDocument();
  });
});

describe('sign-in options from GET /auth/config', () => {
  const signedOut = (config: { registration_enabled: boolean; demo_enabled: boolean }) => ({
    'POST /api/v1/auth/refresh': new Response('{}', { status: 401 }),
    'GET /api/v1/auth/config': config,
  });

  it('hides sign-up when registration is closed and enters the demo without a password', async () => {
    const demoUser = { ...TEST_USER, email: 'demo@example.com', is_demo: true };
    const { calls } = stubApi({
      ...signedOut({ registration_enabled: false, demo_enabled: true }),
      'POST /api/v1/auth/demo': { access_token: 'demo-token', expires_in: 900, user: demoUser },
      'GET /api/v1/wallets': [TEST_WALLET],
      'GET /api/v1/notifications': [],
      'GET /api/v1/categories': [],
      'GET /api/v1/auth/me': demoUser,
    });
    const user = userEvent.setup();
    const { router } = renderApp('/login');
    const enter = await screen.findByRole('button', { name: 'Enter demo' });
    expect(screen.queryByRole('link', { name: 'Create an account' })).not.toBeInTheDocument();

    await user.click(enter);
    await waitFor(() => expect(router.state.location.pathname).toBe('/'));
    expect(calls).toContain('POST /api/v1/auth/demo');
    expect(await screen.findByRole('note')).toHaveTextContent(/replayed from held-out/i);
  });

  it('offers sign-up and no demo when registration is open and demo mode is off', async () => {
    stubApi(signedOut({ registration_enabled: true, demo_enabled: false }));
    renderApp('/login');
    expect(await screen.findByRole('link', { name: 'Create an account' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Enter demo' })).not.toBeInTheDocument();
  });

  it('shows "Sign-up is closed" instead of the form on /register', async () => {
    stubApi(signedOut({ registration_enabled: false, demo_enabled: true }));
    renderApp('/register');
    expect(await screen.findByRole('heading', { name: 'Sign-up is closed' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Create account' })).not.toBeInTheDocument();
  });
});

describe('held-out replay panel (Settings, demo account only)', () => {
  const demoUser = { ...TEST_USER, email: 'demo@example.com', is_demo: true };

  it('labels the data as replayed, replays 60 days and shows accuracy per band', async () => {
    session.signIn('token', demoUser);
    const { calls } = stubApi({
      'GET /api/v1/wallets': [TEST_WALLET],
      'GET /api/v1/notifications': [],
      'GET /api/v1/categories': [],
      'GET /api/v1/auth/me': demoUser,
      'GET /api/v1/demo/replay/live': null,
      'GET /api/v1/demo/replay/accuracy': {
        labelled_rows: 10,
        scored_rows: 10,
        bands: [
          { model_version: 'v3.0', band: 'auto_apply', rows: 6, correct: 5, accuracy: 0.8333 },
          { model_version: 'v3.0', band: 'review', rows: 4, correct: 2, accuracy: 0.5 },
        ],
      },
      'POST /api/v1/demo/replay': {
        batch: null,
        total_rows: 312,
        imported_rows: 0,
        duplicates_skipped: 312,
        labels_stored: 0,
        provenance: 'simulated timeline, replayed from held-out dataset rows',
      },
    });
    const user = userEvent.setup();
    renderApp('/settings');
    const panel = (await screen.findByRole('heading', { name: 'Replay held-out data' })).closest(
      'section',
    )!;
    expect(panel).toHaveTextContent(/never trained on/i);
    const table = await within(panel).findByRole('table');
    expect(within(table).getByText('Auto-applied')).toBeInTheDocument();
    expect(within(table).getByText('83%')).toBeInTheDocument();

    await user.click(within(panel).getByRole('button', { name: 'Replay 60 days' }));
    await waitFor(() => expect(calls).toContain('POST /api/v1/demo/replay'));
  });

  it('is not shown to a regular account', async () => {
    session.signIn('token', TEST_USER);
    signedInApi();
    renderApp('/settings');
    expect(await screen.findByRole('heading', { name: 'Security' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Replay held-out data' })).not.toBeInTheDocument();
  });
});

describe('route guards', () => {
  it('sends a signed-out visitor to /login, keeping where they were going', async () => {
    stubApi({ 'POST /api/v1/auth/refresh': new Response('{}', { status: 401 }) });
    const { router } = renderApp('/transactions?type=expense');
    await screen.findByRole('heading', { name: 'Welcome back' });
    expect(router.state.location.pathname).toBe('/login');
    expect(router.state.location.search).toBe(
      `?next=${encodeURIComponent('/transactions?type=expense')}`,
    );
  });

  it('shows a retry screen, not the login page, when the refresh is rate-limited', async () => {
    let refreshCalls = 0;
    stubApi({
      'POST /api/v1/auth/refresh': () =>
        ++refreshCalls === 1
          ? new Response(JSON.stringify({ error: { code: 'RATE_LIMITED', message: 'x' } }), {
              status: 429,
            })
          : {
              access_token: 'fresh',
              token_type: 'bearer',
              expires_in: 900,
              user: TEST_USER,
            },
      'GET /api/v1/wallets': [TEST_WALLET],
      'GET /api/v1/notifications': [],
    });
    const user = userEvent.setup();
    const { router } = renderApp('/settings');

    await screen.findByRole('heading', { name: /couldn't reach lumen/i });
    expect(router.state.location.pathname).toBe('/settings');

    await user.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Settings' })).toBeInTheDocument();
  });

  it('restores the session from the refresh cookie on boot', async () => {
    stubApi({
      'POST /api/v1/auth/refresh': {
        access_token: 'fresh',
        token_type: 'bearer',
        expires_in: 900,
        user: TEST_USER,
      },
      'GET /api/v1/wallets': [TEST_WALLET],
      'GET /api/v1/notifications': [],
    });
    renderApp('/');
    expect(await screen.findByRole('heading', { level: 1, name: /asha/i })).toBeInTheDocument();
  });

  it('sends a user with no wallets to onboarding', async () => {
    session.signIn('token', TEST_USER);
    signedInApi({ 'GET /api/v1/wallets': [] });
    const { router } = renderApp('/');
    expect(
      await screen.findByRole('heading', { name: 'Add your first wallet' }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/onboarding');
  });

  it('keeps a user whose wallets are all archived in the app, where they can restore one', async () => {
    session.signIn('token', TEST_USER);
    signedInApi({
      'GET /api/v1/wallets': [{ ...TEST_WALLET, is_archived: true }],
      'GET /api/v1/wallets/balance-history': [],
    });
    renderApp('/wallets');
    expect(await screen.findByText('No active wallets')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Restore HDFC Savings' })).toBeEnabled();
  });

  it.each([
    ['/budgets', '/budgets'],
    ['/transactions?type=income', '/transactions?type=income'],
    ['//evil.example', '/'],
    ['https://evil.example', '/'],
    ['/\\evil.example', '/'],
    [null, '/'],
  ])('safeNext(%j) → %j', (raw, expected) => expect(safeNext(raw)).toBe(expected));
});

describe('session-bound cache', () => {
  it('clears cached data on sign-out and when a different user signs in', () => {
    const qc = new QueryClient();
    session.signIn('t1', TEST_USER);
    const unbind = bindCacheToSession(qc);

    qc.setQueryData(['wallets'], [TEST_WALLET]);
    session.signIn('t2', TEST_USER); // same user, token rotated: keep the cache
    expect(qc.getQueryData(['wallets'])).toBeDefined();

    session.signIn('t3', { ...TEST_USER, id: '00000000-0000-0000-0000-0000000000a2' });
    expect(qc.getQueryData(['wallets'])).toBeUndefined();

    qc.setQueryData(['wallets'], [TEST_WALLET]);
    session.signOut();
    expect(qc.getQueryData(['wallets'])).toBeUndefined();
    unbind();
  });
});

describe('responsive shell', () => {
  it('uses the bottom tab bar below 640px and the sidebar above', async () => {
    session.signIn('token', TEST_USER);
    signedInApi();
    setMedia({ width: 390 });
    renderApp('/');
    await screen.findByRole('heading', { level: 1 });
    const navs = screen.getAllByRole('navigation', { name: 'Primary' });
    // Both are in the DOM (CSS decides visibility); the phone bar carries Add + More.
    const bottom = navs.find((n) => within(n).queryByRole('button', { name: 'More' }));
    expect(bottom).toBeDefined();
    expect(within(bottom!).getByRole('button', { name: 'Add transaction' })).toBeInTheDocument();
  });

  it('shows the collapsed icon rail between 640 and 1023px', async () => {
    session.signIn('token', TEST_USER);
    signedInApi();
    setMedia({ width: 800 });
    renderApp('/');
    await screen.findByRole('heading', { level: 1 });
    const sidebar = screen.getByRole('complementary', { name: 'Primary' });
    expect(sidebar).toHaveClass('w-[72px]');
    // The active page is still marked in the rail (regression: tooltip slot dropped it).
    const active = within(sidebar).getByRole('link', { name: 'Dashboard' });
    expect(active).toHaveAttribute('aria-current', 'page');
    expect(active).toHaveClass('bg-accent-soft', 'text-accent-text');
    expect(
      within(sidebar).queryByRole('button', { name: /collapse sidebar/i }),
    ).not.toBeInTheDocument();
  });
});
