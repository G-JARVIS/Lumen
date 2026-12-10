// Phase 9 smoke gate against the real stack (no mocks, no fixtures).
//
//   node scripts/smoke.mjs [outDir]       (defaults to ../../docs/screenshots/phase9)
//
// Needs `docker compose up` (api, worker, postgres, redis) and the web dev server on
// E2E_BASE_URL (default http://localhost:5173). Everything a user would do goes through the UI:
// register, first wallet, 90 days of simulated transactions, three budgets and a goal with a
// contribution. A second API session is used only to wait for the categoriser to finish. Then
// each page is captured full-page in light and dark at 1440 and 390 px wide. Writes
// smoke-report.json: every API call (method + path template, count, statuses) and every console
// error or failed request.
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { chromium, request } from '@playwright/test';

const here = dirname(fileURLToPath(import.meta.url));
const OUT = resolve(process.argv[2] ?? join(here, '../../../docs/screenshots/phase9'));
const WEB = process.env.E2E_BASE_URL ?? 'http://localhost:5173';
const API = `${process.env.E2E_API_URL ?? 'http://localhost:8000'}/api/v1`;
const PAGES = [
  ['dashboard', '/'],
  ['transactions', '/transactions'],
  ['wallets', '/wallets'],
  ['budgets', '/budgets'],
  ['goals', '/goals'],
  ['recurring', '/recurring'],
  ['analytics', '/analytics'],
  ['insights', '/insights'],
];
const THEMES = ['light', 'dark'];
const WIDTHS = [1440, 390];
const BUDGETS = [
  ['Food & Dining', '6000'],
  ['Transport', '2500'],
  ['Shopping', '5000'],
];

mkdirSync(OUT, { recursive: true });
const t0 = Date.now();
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)}s]`, ...a);
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;

const browser = await chromium.launch();
const context = await browser.newContext({ baseURL: WEB, viewport: { width: 1440, height: 900 } });
const page = await context.newPage();

const calls = new Map();
const problems = [];
page.on('response', (r) => {
  const req = r.request();
  const u = new URL(r.url());
  if (!u.pathname.startsWith('/api/') || req.method() === 'OPTIONS') return;
  const key = `${req.method()} ${u.pathname.replace(UUID, '{id}')}`;
  const e = calls.get(key) ?? { count: 0, statuses: {} };
  e.count++;
  e.statuses[r.status()] = (e.statuses[r.status()] ?? 0) + 1;
  calls.set(key, e);
});
page.on('console', (m) => {
  if (m.type() === 'error') problems.push(`console.error ${page.url()}: ${m.text().slice(0, 300)}`);
});
page.on('pageerror', (e) => problems.push(`pageerror ${page.url()}: ${e.message}`));
page.on('requestfailed', (r) => {
  // Aborted refetches on navigation are normal; anything else is reported.
  if (r.failure()?.errorText !== 'net::ERR_ABORTED')
    problems.push(`requestfailed ${r.url()}: ${r.failure()?.errorText}`);
});

// Every full page load restores the session with POST /auth/refresh, and the API limits auth
// calls to 10 a minute per client. Space loads out so the capture stays under that limit like a
// person would, and retry (reported) if the "couldn't reach Lumen" screen shows anyway.
const LOAD_GAP_MS = 6_500;
let lastLoad = 0;
async function load(path) {
  const wait = lastLoad + LOAD_GAP_MS - Date.now();
  if (wait > 0) await page.waitForTimeout(wait);
  lastLoad = Date.now();
  await page.goto(path);
}
const unavailable = () => page.getByText("We couldn't reach Lumen just now");

const email = `smoke.phase9.${Date.now()}@example.com`;
const password = 'smoke-Phase9-pass';

// 1. Register and the first wallet.
await load('/register');
await page.getByLabel('Name').fill('Asha Rao');
await page.getByLabel('Email').fill(email);
await page.getByLabel('Password').fill(password);
await page.getByRole('button', { name: 'Create account' }).click();
await page.waitForURL(/\/onboarding$/);
await page.getByLabel('Name').fill('HDFC Savings');
await page.getByLabel('Opening balance (₹)').fill('50000');
await page.getByRole('button', { name: 'Create wallet and continue' }).click();
await page.waitForURL(`${WEB}/`);
log('registered', email);

// 2. Ninety days of simulated transactions (the simulator TransactionSource).
await load('/settings');
await page.getByRole('button', { name: 'Simulate 90 days' }).click();
const imported = page.getByText(/^Imported \d+ transactions/);
await imported.waitFor({ timeout: 600_000 });
const importedText = (await imported.textContent()).trim();
const importSeconds = Math.round((Date.now() - t0) / 1000);
log(importedText);

// 3. Wait for the worker to categorise every non-transfer row (read-only API session).
const anon = await request.newContext();
const login = await (await anon.post(`${API}/auth/login`, { data: { email, password } })).json();
await anon.dispose();
const api = await request.newContext({
  extraHTTPHeaders: { Authorization: `Bearer ${login.access_token}` },
});
async function predictionCoverage() {
  let cursor = null;
  let total = 0;
  let withPrediction = 0;
  do {
    const q = new URLSearchParams({ limit: '100', ...(cursor ? { cursor } : {}) });
    const pageBody = await (await api.get(`${API}/transactions?${q}`)).json();
    for (const t of pageBody.items) {
      if (t.type === 'transfer') continue;
      total++;
      if (t.prediction) withPrediction++;
    }
    cursor = pageBody.has_more ? pageBody.next_cursor : null;
  } while (cursor);
  return { total, withPrediction };
}
for (let i = 0; ; i++) {
  const c = await predictionCoverage();
  if (c.total > 0 && c.withPrediction === c.total) {
    log(`categorised ${c.withPrediction}/${c.total}`);
    break;
  }
  if (i % 6 === 0) log(`categorising ${c.withPrediction}/${c.total}`);
  if (i > 180) throw new Error(`worker did not finish: ${c.withPrediction}/${c.total}`);
  await page.waitForTimeout(5_000);
}
await api.dispose();

// 4. Budgets and a goal through their dialogs.
await load('/budgets');
for (const [category, amount] of BUDGETS) {
  await page.getByRole('button', { name: 'New budget' }).click();
  const dialog = page.getByRole('dialog', { name: 'New budget' });
  await dialog.getByLabel('Category').selectOption({ label: category });
  await dialog.getByLabel('Monthly limit').fill(amount);
  await dialog.getByRole('button', { name: 'Create budget' }).click();
  await dialog.waitFor({ state: 'hidden' });
}
log('budgets created');
await load('/goals');
await page
  .getByRole('button', { name: /new goal/i })
  .first()
  .click();
const goalDialog = page.getByRole('dialog', { name: 'New goal' });
await goalDialog.getByLabel('Name').fill('Emergency fund');
await goalDialog.getByLabel('Target amount').fill('200000');
const nextYear = new Date();
nextYear.setFullYear(nextYear.getFullYear() + 1);
await goalDialog.getByLabel('Target date').fill(nextYear.toISOString().slice(0, 10));
await goalDialog.getByRole('button', { name: 'Create goal' }).click();
await goalDialog.waitFor({ state: 'hidden' });
await page.getByRole('button', { name: 'Add money' }).first().click();
const addDialog = page.getByRole('dialog', { name: /Add money/ });
await addDialog.getByLabel('Amount').fill('35000');
await addDialog.getByRole('button', { name: 'Add money' }).click();
await addDialog.waitFor({ state: 'hidden' });
log('goal created with a contribution');

// 5. Screenshots: every page, both themes, both widths, full page.
async function settle() {
  await page.waitForLoadState('networkidle');
  // Bring lazily mounted panels into view, then wait for every placeholder to resolve.
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0; y < height; y += 600) {
    await page.evaluate((top) => window.scrollTo(0, top), y);
    await page.waitForTimeout(120);
  }
  await page.evaluate(() => window.scrollTo(0, 0));
  await page
    .waitForFunction(() => !document.querySelector('[aria-busy="true"]'), null, {
      timeout: 20_000,
    })
    .catch(() => problems.push(`still loading after 20 s: ${page.url()}`));
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(1_500); // fonts, layout and chart sizing
}

// Captured with reduced motion: chart reveals and number roll-ups then render their final frame
// at once, so a screenshot cannot catch one mid-animation (the end state is the same).
await page.emulateMedia({ reducedMotion: 'reduce' });
const shots = [];
for (const theme of THEMES) {
  await page.evaluate((t) => localStorage.setItem('lumen.theme', t), theme);
  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: width > 600 ? 900 : 844 });
    for (const [name, path] of PAGES) {
      await load(path);
      await settle();
      for (let attempt = 1; attempt <= 3 && (await unavailable().isVisible()); attempt++) {
        problems.push(`session unavailable on ${path} (${theme} ${width}), retry ${attempt}`);
        await load(path);
        await settle();
      }
      const file = `${name}-${theme}-${width}.png`;
      await page.screenshot({ path: join(OUT, file), fullPage: true });
      shots.push(file);
    }
    log(`captured ${theme} ${width}`);
  }
}

const report = {
  measuredAt: new Date().toISOString(),
  web: WEB,
  user: email,
  imported: importedText,
  secondsUntilImportDone: importSeconds,
  screenshots: shots,
  apiCalls: Object.fromEntries([...calls].sort(([a], [b]) => a.localeCompare(b))),
  problems,
};
writeFileSync(join(OUT, 'smoke-report.json'), `${JSON.stringify(report, null, 2)}\n`);
log(`done: ${shots.length} screenshots, ${calls.size} endpoints, ${problems.length} problems`);
await browser.close();
