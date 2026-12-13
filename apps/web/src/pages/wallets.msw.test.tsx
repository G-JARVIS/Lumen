/**
 * The wallet pages over MSW: the real pages, query client and fetch layer against a small stateful
 * fake of the wallet endpoints. Amounts the fake returns are worked out by the same rules the API
 * documents (available, shortfall, blocked), so the pages are tested on what they do with them.
 */
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { AppProviders } from '../app/providers';
import { FeedbackProvider } from '../components/ai/FeedbackProvider';
import { WalletCard } from '../components/widgets/WalletCard';
import { wallets as fixtures } from '../dev/fixtures';
import type { components } from '../lib/api/schema';
import { createQueryClient } from '../lib/queries';
import { AddTransactionSheet } from '../shell/AddTransactionSheet';
import { API, apiError, count, server, setupMswServer } from '../test/msw';
import { setMedia } from '../test/media';
import WalletDetailPage from './WalletDetailPage';
import WalletsPage from './WalletsPage';

type S = components['schemas'];
type Wallet = S['WalletResponse'];

setupMswServer();

// Needs the Web Animations API, which jsdom lacks. The settled value is in the sr-only text.
vi.mock('@number-flow/react', () => ({ default: () => null }));

const uuid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;

/** Fills in the derived fields the way the API does. */
function wallet(n: number, over: Partial<Wallet> & Pick<Wallet, 'name' | 'type'>): Wallet {
  const balance = over.balance_minor ?? 0;
  const limit = over.credit_limit_minor ?? null;
  const card = over.type === 'credit_card';
  const owed = card ? Math.max(-balance, 0) : 0;
  return {
    ...fixtures[0],
    id: uuid(n),
    opening_balance_minor: balance,
    balance_minor: balance,
    credit_limit_minor: limit,
    account_last4: null,
    month_in_minor: 0,
    month_out_minor: 0,
    available_minor: card
      ? limit === null
        ? null
        : Math.max(limit + balance, 0)
      : Math.max(balance, 0),
    outstanding_minor: owed,
    over_limit_minor: limit === null ? 0 : Math.max(owed - limit, 0),
    credit_utilization_percent: limit === null ? null : (owed * 100) / limit,
    is_overdrawn: !card && balance < 0,
    ...over,
  };
}

function txn(n: number, w: string, over: Partial<S['TransactionResponse']>) {
  return {
    id: uuid(n),
    user_id: uuid(1),
    wallet_id: w,
    category_id: null,
    type: 'transfer',
    direction: null,
    amount_minor: 0,
    occurred_at: '2026-12-10T06:00:00Z',
    merchant_raw: null,
    merchant_norm: null,
    description: null,
    source: 'manual',
    needs_review: false,
    prediction: null,
    splits: [],
    tags: [],
    transfer_group_id: null,
    created_at: '2026-12-10T06:00:00Z',
    updated_at: '2026-12-10T06:00:00Z',
    ...over,
  } as S['TransactionResponse'];
}

const worth = (list: Wallet[]) =>
  list.filter((w) => !w.is_archived).reduce((s, w) => s + w.balance_minor, 0);

function fakeApi(initial: Wallet[]) {
  const state = {
    wallets: initial,
    created: [] as S['WalletCreateRequest'][],
    patched: [] as S['WalletUpdateRequest'][],
    transfers: [] as S['TransferRequest'][],
    transactions: [] as S['TransactionCreateRequest'][],
  };
  const find = (id: unknown) => state.wallets.find((w) => w.id === id)!;
  const points = (w: Wallet) => ({
    wallet_id: w.id,
    points: ['2026-12-10', '2026-12-11', '2026-12-12'].map((day, i) => ({
      day,
      balance_minor: w.balance_minor + (2 - i) * 100_00,
    })),
  });
  server.use(
    http.get(`${API}/wallets`, () => HttpResponse.json(state.wallets)),
    http.get(`${API}/wallets/balance-history`, () => HttpResponse.json(state.wallets.map(points))),
    http.get(`${API}/wallets/:id/balance-history`, ({ params }) =>
      HttpResponse.json(points(find(params.id))),
    ),
    http.get(`${API}/categories`, () => HttpResponse.json([])),
    http.get(`${API}/transactions`, ({ request }) => {
      const id = new URL(request.url).searchParams.get('wallet_id')!;
      return HttpResponse.json({
        items: [
          txn(700, id, {
            type: 'expense',
            amount_minor: 250_50,
            merchant_raw: 'Chai Point',
            merchant_norm: 'chai point',
          }),
        ],
        next_cursor: null,
        has_more: false,
      });
    }),
    http.post(`${API}/transactions`, async ({ request }) => {
      const body = (await request.json()) as S['TransactionCreateRequest'];
      state.transactions.push(body);
      return HttpResponse.json(
        txn(701, body.wallet_id, { type: 'expense', amount_minor: body.amount_minor }),
        { status: 201 },
      );
    }),
    http.post(`${API}/wallets`, async ({ request }) => {
      const body = (await request.json()) as S['WalletCreateRequest'];
      state.created.push(body);
      const w = wallet(50 + state.created.length, {
        name: body.name,
        type: body.type,
        balance_minor: body.opening_balance_minor,
        credit_limit_minor: body.credit_limit_minor ?? null,
        allow_overdraft: body.allow_overdraft,
        account_last4: body.account_last4 ?? null,
      });
      state.wallets = [...state.wallets, w];
      return HttpResponse.json(w, { status: 201 });
    }),
    http.patch(`${API}/wallets/:id`, async ({ params, request }) => {
      const body = (await request.json()) as S['WalletUpdateRequest'];
      state.patched.push(body);
      const w = { ...find(params.id) };
      if (body.name) w.name = body.name;
      if (body.is_archived !== undefined && body.is_archived !== null)
        w.is_archived = body.is_archived;
      state.wallets = state.wallets.map((x) => (x.id === w.id ? w : x));
      return HttpResponse.json(w);
    }),
    http.post(`${API}/wallets/:id/transfer/preview`, async ({ params, request }) => {
      const body = (await request.json()) as S['TransferRequest'];
      const from = find(params.id);
      const to = find(body.to_wallet_id);
      const after = from.balance_minor - body.amount_minor;
      const shortfall = Math.max(body.amount_minor - (from.available_minor ?? Infinity), 0);
      return HttpResponse.json({
        from_wallet_id: from.id,
        to_wallet_id: to.id,
        amount_minor: body.amount_minor,
        currency: 'INR',
        from_balance_before_minor: from.balance_minor,
        from_balance_after_minor: after,
        to_balance_before_minor: to.balance_minor,
        to_balance_after_minor: to.balance_minor + body.amount_minor,
        shortfall_minor: shortfall,
        blocked: shortfall > 0 && !from.allow_overdraft,
      });
    }),
    http.post(`${API}/wallets/:id/transfer`, async ({ params, request }) => {
      const body = (await request.json()) as S['TransferRequest'];
      state.transfers.push(body);
      const before = worth(state.wallets);
      const change = (w: Wallet, by: number) =>
        wallet(0, {
          id: w.id,
          name: w.name,
          type: w.type,
          credit_limit_minor: w.credit_limit_minor,
          balance_minor: w.balance_minor + by,
        });
      state.wallets = state.wallets.map((w) =>
        w.id === params.id
          ? change(w, -body.amount_minor)
          : w.id === body.to_wallet_id
            ? change(w, body.amount_minor)
            : w,
      );
      const group = uuid(900);
      const leg = (n: number, id: string, direction: 'outflow' | 'inflow') =>
        txn(n, id, {
          direction,
          amount_minor: body.amount_minor,
          transfer_group_id: group,
          description: body.description ?? null,
        });
      return HttpResponse.json(
        {
          transfer_group_id: group,
          outflow_transaction: leg(800, String(params.id), 'outflow'),
          inflow_transaction: leg(801, body.to_wallet_id, 'inflow'),
          from_balance_after_minor: find(params.id).balance_minor,
          to_balance_after_minor: find(body.to_wallet_id).balance_minor,
          net_worth_before_minor: before,
          net_worth_after_minor: worth(state.wallets),
        },
        { status: 201 },
      );
    }),
  );
  return state;
}

function renderAt(path: string) {
  const router = createMemoryRouter(
    [
      { path: '/wallets', element: <WalletsPage /> },
      { path: '/wallets/:walletId', element: <WalletDetailPage /> },
    ],
    { initialEntries: [path] },
  );
  render(
    <AppProviders client={createQueryClient()}>
      <FeedbackProvider>
        <RouterProvider router={router} />
      </FeedbackProvider>
    </AppProviders>,
  );
  return router;
}

const bank = wallet(1, { name: 'HDFC Savings', type: 'bank', balance_minor: 50_000_00 });
const cash = wallet(2, { name: 'Cash', type: 'cash', balance_minor: 2_000_75 });
const cardItem = async (name: string) =>
  (await screen.findByRole('link', { name })).closest('li') as HTMLElement;

beforeEach(() => setMedia({ reducedMotion: true }));

describe('wallet cards', () => {
  it('shows whole rupees, and net worth as assets minus what is owed', async () => {
    fakeApi([
      bank,
      cash,
      wallet(3, {
        name: 'HDFC Card',
        type: 'credit_card',
        balance_minor: -12_000_00,
        credit_limit_minor: 1_00_000_00,
      }),
    ]);
    renderAt('/wallets');
    const item = await cardItem('Cash');
    expect(within(item).getByText('₹2,001')).toBeInTheDocument();
    expect(within(item).queryByText(/\.75/)).toBeNull();
    expect(screen.getByText('₹40,001')).toBeInTheDocument();
    expect(screen.getByText('₹52,001 in assets, ₹12,000 owed')).toBeInTheDocument();
    const card = await cardItem('HDFC Card');
    expect(within(card).getByText('Outstanding')).toBeInTheDocument();
    expect(within(card).getByText('₹88,000 available')).toBeInTheDocument();
    expect(within(card).queryByText(/−/)).toBeNull();
  });

  it('explains net worth in a tooltip reachable by keyboard', async () => {
    fakeApi([bank, cash]);
    renderAt('/wallets');
    const info = await screen.findByRole('button', { name: 'How net worth is worked out' });
    info.focus();
    expect(await screen.findByRole('tooltip')).toHaveTextContent(
      'Net worth is assets minus liabilities',
    );
  });

  it('marks an overdrawn wallet with a word and an icon', async () => {
    fakeApi([bank, wallet(4, { name: 'GPay', type: 'upi', balance_minor: -25_745_40 })]);
    renderAt('/wallets');
    const chip = within(await cardItem('GPay')).getByText('Overdrawn');
    expect(chip.querySelector('svg')).not.toBeNull();
    expect(within(await cardItem('HDFC Savings')).queryByText('Overdrawn')).toBeNull();
  });

  it.each([
    [-50_000_00, 'ok', '₹50,000 available', false],
    [-80_000_00, 'near', 'Near limit, ₹20,000 available', true],
    [-1_00_000_00, 'over', 'Limit reached', true],
    [-1_51_814_46, 'over', 'Over limit by ₹51,814', true],
  ])('card at %s paise: %s', (balance, level, text, icon) => {
    render(
      <AppProviders client={createQueryClient()}>
        <WalletCard
          wallet={wallet(5, {
            name: 'Card',
            type: 'credit_card',
            balance_minor: balance,
            credit_limit_minor: 1_00_000_00,
          })}
        />
      </AppProviders>,
    );
    const meter = screen.getByRole('meter', { name: 'Credit limit used' });
    expect(meter).toHaveAttribute('data-level', level);
    expect(meter).toHaveAttribute('aria-valuetext', expect.stringContaining(text));
    const line = screen.getByText(text).parentElement!;
    expect(line.querySelector('svg') !== null).toBe(icon);
    expect(screen.queryByText(/−/)).toBeNull();
  });
});

describe('add, edit and archive', () => {
  it('validates, then creates a credit card with the amount owed as a negative balance', async () => {
    const user = userEvent.setup();
    const api = fakeApi([bank]);
    renderAt('/wallets');
    await user.click(await screen.findByRole('button', { name: 'Add wallet' }));
    const dialog = within(await screen.findByRole('dialog', { name: 'Add wallet' }));
    await user.selectOptions(dialog.getByLabelText('Type'), 'credit_card');
    await user.type(dialog.getByLabelText('Last 4 digits'), '12');
    await user.click(dialog.getByRole('button', { name: 'Add wallet' }));
    expect(await dialog.findByText('Give the wallet a name')).toBeInTheDocument();
    expect(dialog.getByText('Enter a limit above ₹0, like 1,00,000')).toBeInTheDocument();
    expect(dialog.getByText('Enter exactly four digits, or leave this empty')).toBeInTheDocument();
    expect(api.created).toHaveLength(0);

    await user.type(dialog.getByLabelText('Name'), 'ICICI Card');
    await user.type(dialog.getByLabelText('Last 4 digits'), '34');
    await user.type(dialog.getByLabelText('Amount owed today (₹)'), '2,500.50');
    await user.type(dialog.getByLabelText('Credit limit (₹)'), '1,00,000');
    await user.click(dialog.getByRole('switch', { name: 'Never go over the limit' }));
    await user.click(dialog.getByRole('button', { name: 'Add wallet' }));
    expect(await cardItem('ICICI Card')).toBeInTheDocument();
    expect(api.created).toEqual([
      {
        name: 'ICICI Card',
        type: 'credit_card',
        currency: 'INR',
        opening_balance_minor: -2_500_50,
        credit_limit_minor: 1_00_000_00,
        allow_overdraft: false,
        account_last4: '1234',
      },
    ]);
  });

  it('refuses a cash wallet that starts below zero', async () => {
    const user = userEvent.setup();
    const api = fakeApi([bank]);
    renderAt('/wallets');
    await user.click(await screen.findByRole('button', { name: 'Add wallet' }));
    const dialog = within(await screen.findByRole('dialog'));
    await user.selectOptions(dialog.getByLabelText('Type'), 'cash');
    await user.type(dialog.getByLabelText('Name'), 'Cash');
    await user.type(dialog.getByLabelText('Opening balance (₹)'), '-5');
    await user.click(dialog.getByRole('button', { name: 'Add wallet' }));
    expect(await dialog.findByText('Enter ₹0 or more')).toBeInTheDocument();
    expect(api.created).toHaveLength(0);
  });

  it('edits from the detail page, archives after a confirmation, and restores', async () => {
    const user = userEvent.setup();
    const api = fakeApi([bank, cash]);
    renderAt(`/wallets/${bank.id}`);
    await user.click(await screen.findByRole('button', { name: 'Edit' }));
    const dialog = within(await screen.findByRole('dialog', { name: 'Edit wallet' }));
    const name = dialog.getByLabelText('Name');
    expect(name).toHaveValue('HDFC Savings');
    await user.clear(name);
    await user.type(name, 'HDFC Joint');
    await user.click(dialog.getByRole('button', { name: 'Save changes' }));
    expect(await screen.findByRole('heading', { name: 'HDFC Joint' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Archive' }));
    const confirm = within(await screen.findByRole('alertdialog'));
    expect(confirm.getByText(/net worth goes down by ₹50,000/)).toBeInTheDocument();
    await user.click(confirm.getByRole('button', { name: 'Archive wallet' }));
    await user.click(await screen.findByRole('button', { name: 'Restore' }));
    expect(await screen.findByRole('button', { name: 'Archive' })).toBeInTheDocument();
    expect(api.patched.map((p) => p.is_archived)).toEqual([undefined, true, false]);
  });

  it('keeps the form open with the reason when the API refuses', async () => {
    const user = userEvent.setup();
    fakeApi([bank]);
    server.use(
      http.post(`${API}/wallets`, () =>
        HttpResponse.json(apiError('WALLET_INVALID_NAME', 'Wallet name cannot be empty.'), {
          status: 422,
        }),
      ),
    );
    renderAt('/wallets');
    await user.click(await screen.findByRole('button', { name: 'Add wallet' }));
    const dialog = within(await screen.findByRole('dialog'));
    await user.type(dialog.getByLabelText('Name'), 'X');
    await user.click(dialog.getByRole('button', { name: 'Add wallet' }));
    expect(await dialog.findByRole('alert')).toHaveTextContent('Wallet name cannot be empty.');
  });
});

describe('transfer', () => {
  const open = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(await screen.findByRole('button', { name: 'Transfer' }));
    return within(await screen.findByRole('dialog', { name: 'Transfer money' }));
  };

  it('previews both balances, moves the money and shows two linked rows', async () => {
    const user = userEvent.setup();
    const api = fakeApi([bank, cash]);
    renderAt('/wallets');
    const form = await open(user);
    await user.selectOptions(form.getByLabelText('To'), cash.id);
    await user.type(form.getByLabelText('Amount (₹)'), '5,000');
    await user.type(form.getByLabelText('Note'), 'ATM');
    const preview = form.getByRole('region', { name: 'Balances after this transfer' });
    expect(await within(preview).findByText('₹45,000')).toBeInTheDocument();
    expect(within(preview).getByText('₹7,000.75')).toBeInTheDocument();
    expect(api.transfers).toHaveLength(0);

    await user.click(form.getByRole('button', { name: 'Transfer' }));
    const done = within(await screen.findByRole('dialog', { name: 'Transfer complete' }));
    const rows = within(done.getByRole('list', { name: 'Linked entries' })).getAllByRole(
      'listitem',
    );
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent(/Transfer out.*HDFC Savings.*ATM.*−₹5,000/);
    expect(rows[1]).toHaveTextContent(/Transfer in.*Cash.*ATM.*\+₹5,000/);
    expect(done.getByText('before and after, unchanged').parentElement).toHaveTextContent(
      '₹52,000.75',
    );
    expect(done.getByRole('button', { name: 'Done' })).toHaveFocus();
    expect(api.transfers).toHaveLength(1);

    await user.click(done.getByRole('button', { name: 'Done' }));
    await waitFor(async () =>
      expect(within(await cardItem('Cash')).getByText('₹7,001')).toBeInTheDocument(),
    );
    expect(within(await cardItem('HDFC Savings')).getByText('₹45,000')).toBeInTheDocument();
  });

  it('says at once when both wallets are the same, and asks the API nothing', async () => {
    const user = userEvent.setup();
    const api = fakeApi([bank, cash]);
    renderAt('/wallets');
    const form = await open(user);
    await user.selectOptions(form.getByLabelText('To'), bank.id);
    await user.type(form.getByLabelText('Amount (₹)'), '100');
    expect(form.getByRole('alert')).toHaveTextContent('Choose a different wallet');
    await user.click(form.getByRole('button', { name: 'Transfer' }));
    expect(api.transfers).toHaveLength(0);
    expect(count(`POST /wallets/${bank.id}/transfer/preview`)).toBe(0);
  });

  it('warns about an overdraft but still lets it through', async () => {
    const user = userEvent.setup();
    const api = fakeApi([bank, cash]);
    renderAt(`/wallets/${cash.id}`);
    const form = await open(user);
    expect(form.getByLabelText('From')).toHaveValue(cash.id);
    await user.selectOptions(form.getByLabelText('To'), bank.id);
    await user.type(form.getByLabelText('Amount (₹)'), '3000.75');
    expect(await form.findByText('₹1,000 more than this wallet has')).toBeInTheDocument();
    expect(form.getByText(/will show as overdrawn/)).toBeInTheDocument();
    await user.click(form.getByRole('button', { name: 'Transfer' }));
    await screen.findByRole('dialog', { name: 'Transfer complete' });
    expect(api.transfers).toHaveLength(1);
  });

  it('blocks it when the wallet is set to no-overdraft', async () => {
    const user = userEvent.setup();
    const api = fakeApi([bank, { ...cash, allow_overdraft: false }]);
    renderAt(`/wallets/${cash.id}`);
    const form = await open(user);
    await user.selectOptions(form.getByLabelText('To'), bank.id);
    await user.type(form.getByLabelText('Amount (₹)'), '5000');
    expect(await form.findByRole('alert')).toHaveTextContent('set to never go below zero');
    expect(form.getByRole('button', { name: 'Transfer' })).toBeDisabled();
    expect(api.transfers).toHaveLength(0);
  });
});

describe('wallet page', () => {
  it('shows paise, the balance history as a table, and this wallet’s transactions', async () => {
    const user = userEvent.setup();
    fakeApi([bank, cash]);
    renderAt(`/wallets/${cash.id}`);
    expect(await screen.findByRole('heading', { name: 'Cash' })).toBeInTheDocument();
    expect((await screen.findAllByText('₹2,000.75')).length).toBeGreaterThan(0);
    expect(await screen.findByText('Chai Point')).toBeInTheDocument();
    expect(await screen.findByText('Highest, 10 Dec')).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'Table' }));
    expect(await screen.findByRole('row', { name: '12 Dec 2026 ₹2,000.75' })).toBeInTheDocument();
  });

  it('says so when the wallet is not one of the user’s', async () => {
    fakeApi([bank]);
    renderAt(`/wallets/${uuid(999)}`);
    expect(await screen.findByText('Wallet not found')).toBeInTheDocument();
  });
});

describe('add transaction', () => {
  const sheet = () =>
    render(
      <AppProviders client={createQueryClient()}>
        <AddTransactionSheet open onOpenChange={() => {}} />
      </AppProviders>,
    );

  it('warns when an expense is larger than the balance, and saves it anyway', async () => {
    const user = userEvent.setup();
    const api = fakeApi([cash]);
    sheet();
    await screen.findByRole('option', { name: 'Cash' });
    await user.type(screen.getByLabelText('Amount (₹)'), '2500');
    expect(await screen.findByText('₹499.25 more than this wallet has')).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'Income' }));
    expect(screen.queryByText(/more than this wallet has/)).toBeNull();
    await user.click(screen.getByRole('radio', { name: 'Expense' }));
    await user.click(screen.getByRole('button', { name: 'Add transaction' }));
    await waitFor(() => expect(api.transactions).toHaveLength(1));
  });

  it('cannot be saved from a no-overdraft wallet', async () => {
    const user = userEvent.setup();
    fakeApi([{ ...cash, allow_overdraft: false }]);
    sheet();
    await screen.findByRole('option', { name: 'Cash' });
    await user.type(screen.getByLabelText('Amount (₹)'), '2500');
    expect(await screen.findByRole('alert')).toHaveTextContent('can’t be saved');
    expect(screen.getByRole('button', { name: 'Add transaction' })).toBeDisabled();
  });
});
