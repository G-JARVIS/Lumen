// Wallets page screenshots and layout measurements against the real stack (no mocks).
//
//   node scripts/wallets-shots.mjs <label> [persona]
//
// Registers a throwaway user through the API, fills it with 90 days of simulated transactions
// (omit the persona to use the API's default), then captures /wallets at 1440, 1024 and 390 px in
// light and dark into docs/screenshots/wallets/<label>/, plus a wallet detail page when the app
// has one. layout.json holds what was measured: columns, row heights, and the baseline spread of
// the balances in each row.
//
// With "states" as the persona nothing is simulated: it creates wallets in every state (overdrawn,
// card near and over its limit, a long name) and also captures the add and transfer dialogs.
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { chromium, request } from '@playwright/test';

const [label = 'after', persona] = process.argv.slice(2);
const here = dirname(fileURLToPath(import.meta.url));
const OUT = resolve(here, '../../../docs/screenshots/wallets', label);
const WEB = process.env.E2E_BASE_URL ?? 'http://localhost:5173';
const API = `${process.env.E2E_API_URL ?? 'http://localhost:8000'}/api/v1`;
const WIDTHS = [1440, 1024, 390];
const THEMES = ['light', 'dark'];
mkdirSync(OUT, { recursive: true });

const email = `shots.wallets.${Date.now()}@example.com`;
const password = 'shots-Wallets-pass1';
const anon = await request.newContext();
const ok = async (res) => {
  if (!res.ok()) throw new Error(`${res.url()} answered ${res.status()}: ${await res.text()}`);
  return res.json();
};
await ok(
  await anon.post(`${API}/auth/register`, { data: { email, password, full_name: 'Asha Rao' } }),
);
const { access_token } = await ok(
  await anon.post(`${API}/auth/login`, { data: { email, password } }),
);
const api = await request.newContext({
  extraHTTPHeaders: { Authorization: `Bearer ${access_token}` },
});
const STATES = [
  { name: 'HDFC Savings', type: 'bank', opening_balance_minor: 84_250_40, account_last4: '4821' },
  {
    name: 'State Bank of India Joint Household Savings Account',
    type: 'savings',
    opening_balance_minor: 12_40_000_00,
    account_last4: '0093',
  },
  { name: 'PhonePe UPI', type: 'upi', opening_balance_minor: 500_00 },
  {
    name: 'ICICI Credit Card',
    type: 'credit_card',
    opening_balance_minor: -85_300_00,
    credit_limit_minor: 1_00_000_00,
    account_last4: '7730',
  },
  {
    name: 'Axis Credit Card',
    type: 'credit_card',
    opening_balance_minor: -1_51_814_46,
    credit_limit_minor: 1_00_000_00,
    account_last4: '1188',
  },
];
const states = persona === 'states';
if (states) {
  for (const data of STATES) await ok(await api.post(`${API}/wallets`, { data }));
  const upi = (await ok(await api.get(`${API}/wallets`))).find((w) => w.type === 'upi');
  await ok(
    await api.post(`${API}/transactions`, {
      data: {
        wallet_id: upi.id,
        type: 'expense',
        amount_minor: 2_150_00,
        occurred_at: new Date().toISOString(),
        merchant_raw: 'Chai Point',
      },
    }),
  );
}
const start = new Date(Date.now() - 90 * 86_400_000).toISOString().slice(0, 10);
const sim = states
  ? null
  : await ok(
      await api.post(`${API}/demo/simulate`, {
        data: { days: 90, seed: 42, start_date: start, ...(persona ? { persona } : {}) },
        timeout: 300_000,
      }),
    );
for (let i = 0; sim && i < 180; i++) {
  const b = await ok(await api.get(`${API}/imports/${sim.batch.id}`));
  if (b.status !== 'processing' && b.status !== 'pending') break;
  await new Promise((r) => setTimeout(r, 1_000));
}
const wallets = await ok(await api.get(`${API}/wallets`));

const browser = await chromium.launch();
const context = await browser.newContext({ baseURL: WEB, reducedMotion: 'reduce' });
const page = await context.newPage();
const problems = [];
page.on('console', (m) => m.type() === 'error' && problems.push(m.text().slice(0, 300)));
page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));

await page.goto('/login');
await page.getByLabel('Email').fill(email);
await page.getByLabel('Password').fill(password);
await page.getByRole('button', { name: /sign in|log in/i }).click();
await page.waitForURL(`${WEB}/`);

const settle = async () => {
  await page.waitForLoadState('networkidle');
  await page.waitForFunction(() => !document.querySelector('main [aria-busy="true"]'));
  await page.waitForTimeout(900);
};

/** Geometry of the card grid, read from the rendered page. */
const measure = () =>
  page.evaluate(() => {
    const list = document.querySelector('main ul');
    const rows = new Map();
    for (const li of list?.children ?? []) {
      const card = li.firstElementChild.getBoundingClientRect();
      const money = [...li.querySelectorAll('p, span')].find((e) =>
        /leading-8/.test(e.className?.toString?.() ?? ''),
      );
      const key = Math.round(li.getBoundingClientRect().top);
      const row = rows.get(key) ?? { heights: [], widths: [], balanceTops: [] };
      row.heights.push(Math.round(card.height));
      row.widths.push(Math.round(card.width));
      if (money) row.balanceTops.push(Math.round(money.getBoundingClientRect().top - card.top));
      rows.set(key, row);
    }
    return {
      listWidth: Math.round(list?.getBoundingClientRect().width ?? 0),
      cardsPerRow: [...rows.values()].map((r) => r.heights.length),
      rows: [...rows.values()],
      horizontalOverflow: document.documentElement.scrollWidth > window.innerWidth,
    };
  });

const layout = {};
for (const theme of THEMES) {
  await page.evaluate((t) => localStorage.setItem('lumen.theme', t), theme);
  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: width > 600 ? 900 : 844 });
    // Full loads restore the session (POST /auth/refresh, limited to 10 a minute per client).
    await page.waitForTimeout(6_500);
    await page.goto('/wallets');
    await settle();
    await page.screenshot({ path: join(OUT, `wallets-${theme}-${width}.png`), fullPage: true });
    if (theme === 'light') layout[width] = await measure();
    if (states) {
      await page.getByRole('main').getByRole('button', { name: 'Add wallet' }).click();
      await page.getByRole('dialog').getByLabel('Type').selectOption('credit_card');
      await page.waitForTimeout(400);
      await page.screenshot({ path: join(OUT, `add-${theme}-${width}.png`) });
      await page.keyboard.press('Escape');
      await page.getByRole('button', { name: 'Transfer' }).click();
      const form = page.getByRole('dialog');
      await form.getByLabel('To').selectOption({ label: 'ICICI Credit Card' });
      await form.getByLabel('Amount (₹)').fill('90,000');
      await form.getByText('more than this wallet has').waitFor();
      await page.waitForTimeout(400);
      await page.screenshot({ path: join(OUT, `transfer-${theme}-${width}.png`) });
      await page.keyboard.press('Escape');
    }
    const detail = page.locator('main a[href^="/wallets/"]').first();
    if (!states && (await detail.count())) {
      await detail.click();
      await page.waitForURL(/\/wallets\/.+/);
      await settle();
      await page.screenshot({ path: join(OUT, `detail-${theme}-${width}.png`), fullPage: true });
    }
  }
}
const report = {
  label,
  persona: persona ?? 'API default',
  wallets: wallets.map((w) => ({
    name: w.name,
    type: w.type,
    opening_minor: w.opening_balance_minor,
    balance_minor: w.balance_minor,
  })),
  netWorthMinor: wallets.reduce((s, w) => s + w.balance_minor, 0),
  layout,
  problems,
};
writeFileSync(join(OUT, 'layout.json'), `${JSON.stringify(report, null, 2)}\n`);
console.log(JSON.stringify(report, null, 1));
await browser.close();
await api.dispose();
await anon.dispose();
