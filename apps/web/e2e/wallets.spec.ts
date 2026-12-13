/**
 * Wallets on the real stack: a fresh user creates two wallets through the UI, transfers between
 * them, sees both balances change while net worth does not, then overdraws one. The server's
 * ledger is checked through the API after each step.
 */
import { expect, request, test, type APIRequestContext, type Page } from '@playwright/test';

const API = `${process.env.E2E_API_URL ?? 'http://localhost:8000'}/api/v1`;

interface Wallet {
  id: string;
  name: string;
  balance_minor: number;
  is_overdrawn: boolean;
}
interface Txn {
  wallet_id: string;
  amount_minor: number;
  direction: string | null;
  transfer_group_id: string | null;
}

async function get<T>(api: APIRequestContext, path: string): Promise<T> {
  const res = await api.get(`${API}${path}`);
  expect(res.ok()).toBe(true);
  return (await res.json()) as T;
}

const card = (page: Page, name: string) =>
  page.getByRole('main').getByRole('listitem').filter({ hasText: name });
const netWorth = (page: Page) => page.getByRole('main').getByText(/^Net worth ₹/);

test('create two wallets, transfer between them, and overdraw one', async ({ page }) => {
  const email = `e2e.wallets.${Date.now()}@example.com`;
  const password = 'e2e-wallets-Passw0rd';

  const anon = await request.newContext();
  const reg = await anon.post(`${API}/auth/register`, {
    data: { email, password, full_name: 'E2E Wallets' },
  });
  expect(reg.status()).toBe(201);
  const login = await anon.post(`${API}/auth/login`, { data: { email, password } });
  const { access_token } = (await login.json()) as { access_token: string };
  await anon.dispose();
  const api = await request.newContext({
    extraHTTPHeaders: { Authorization: `Bearer ${access_token}` },
  });

  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: /sign in|log in/i }).click();

  // Wallet 1: the app asks for one before anything else.
  await expect(page).toHaveURL(/\/onboarding$/);
  await page.getByLabel('Name').fill('E2E Bank');
  await page.getByLabel('Opening balance (₹)').fill('20,000');
  await page.getByRole('button', { name: 'Create wallet and continue' }).click();
  await expect(page).toHaveURL(/\/$/);

  // Wallet 2: from the Wallets page.
  await page.getByRole('link', { name: 'Wallets', exact: true }).first().click();
  await expect(page.getByRole('heading', { name: 'Wallets', level: 1 })).toBeVisible();
  await page.getByRole('button', { name: 'Add wallet' }).click();
  const add = page.getByRole('dialog', { name: 'Add wallet' });
  await add.getByLabel('Type').selectOption('upi');
  await add.getByLabel('Name').fill('E2E UPI');
  await add.getByLabel('Opening balance (₹)').fill('1,000');
  await add.getByRole('button', { name: 'Add wallet' }).click();
  await expect(card(page, 'E2E UPI')).toContainText('₹1,000');
  await expect(netWorth(page)).toContainText('₹21,000');

  // Transfer ₹5,000.50, with the new balances shown before it is made.
  await page.getByRole('button', { name: 'Transfer' }).click();
  const form = page.getByRole('dialog', { name: 'Transfer money' });
  await form.getByLabel('From').selectOption({ label: 'E2E Bank · ₹20,000 available' });
  await form.getByLabel('To').selectOption({ label: 'E2E UPI' });
  await form.getByLabel('Amount (₹)').fill('5,000.50');
  const preview = form.getByRole('region', { name: 'Balances after this transfer' });
  await expect(preview).toContainText('₹14,999.50');
  await expect(preview).toContainText('₹6,000.50');
  await form.getByRole('button', { name: 'Transfer' }).click();

  const done = page.getByRole('dialog', { name: 'Transfer complete' });
  await expect(
    done.getByRole('list', { name: 'Linked entries' }).getByRole('listitem'),
  ).toHaveCount(2);
  await expect(done).toContainText('₹21,000 before and after, unchanged');
  await done.getByRole('button', { name: 'Done' }).click();

  await expect(card(page, 'E2E Bank')).toContainText('₹15,000'); // 14,999.50 in whole rupees
  await expect(card(page, 'E2E UPI')).toContainText('₹6,001');
  await expect(netWorth(page)).toContainText('₹21,000');

  // The ledger agrees: two rows, one group, opposite directions, the same amount.
  let wallets = await get<Wallet[]>(api, '/wallets');
  expect(Object.fromEntries(wallets.map((w) => [w.name, w.balance_minor]))).toEqual({
    'E2E Bank': 14_999_50,
    'E2E UPI': 6_000_50,
  });
  const { items } = await get<{ items: Txn[] }>(api, '/transactions?type=transfer');
  expect(items).toHaveLength(2);
  expect(new Set(items.map((t) => t.transfer_group_id)).size).toBe(1);
  expect(items.map((t) => t.direction).sort()).toEqual(['inflow', 'outflow']);
  expect(items.every((t) => t.amount_minor === 5_000_50)).toBe(true);

  // Spend more than the UPI wallet has: warned, saved, and shown as overdrawn.
  await page.getByRole('button', { name: 'Add transaction' }).click();
  const sheet = page.getByRole('dialog', { name: 'Add transaction' });
  await sheet.getByLabel('Amount (₹)').fill('7,500');
  await sheet.getByLabel('Wallet').selectOption({ label: 'E2E UPI' });
  await expect(sheet.getByText('₹1,499.50 more than this wallet has')).toBeVisible();
  await sheet.getByRole('button', { name: 'Add transaction' }).click();
  await expect(sheet).toBeHidden();
  await expect(card(page, 'E2E UPI').getByText('Overdrawn')).toBeVisible();
  await expect(card(page, 'E2E UPI')).toContainText('−₹1,500');
  await expect(card(page, 'E2E Bank').getByText('Overdrawn')).toHaveCount(0);
  await expect(netWorth(page)).toContainText('₹13,500');
  wallets = await get<Wallet[]>(api, '/wallets');
  expect(wallets.find((w) => w.name === 'E2E UPI')).toMatchObject({
    balance_minor: -1_499_50,
    is_overdrawn: true,
  });

  // The wallet's own page, opened with the keyboard: paise, and only its rows.
  await page.getByRole('link', { name: 'E2E UPI' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'E2E UPI', level: 1 })).toBeVisible();
  await expect(page.getByRole('main')).toContainText('−₹1,499.50');
  await expect(page.getByText('Transfer in')).toBeVisible();
  await expect(page.getByText('Transfer out')).toHaveCount(0);
  await api.dispose();
});
