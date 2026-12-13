// Rapid page reloads against the real stack: does the session survive, and does anything return 429?
//
//   E2E_BASE_URL=http://localhost:5174 E2E_API_URL=http://localhost:8010 node scripts/reloads.mjs
//
// Needs an API with registration open. Creates its own account through the UI, then:
//   settled      20 reloads, each waiting for the page to render before the next
//   interrupted  20 reloads, each cutting the previous page off during its session refresh
//   two tabs     5 rounds of reloading two tabs at the same moment
// Prints the /auth/refresh statuses and the console errors of each part. Exits 1 on any 429, on a
// lost session, or on a console error on the register page.
import { chromium } from '@playwright/test';

const WEB = process.env.E2E_BASE_URL ?? 'http://localhost:5173';
const RELOADS = 20;

const browser = await chromium.launch();
const context = await browser.newContext({ baseURL: WEB, viewport: { width: 1280, height: 900 } });
let statuses = {};
let errors = [];
let refreshesSent = 0;

function watch(page) {
  page.on('request', (r) => {
    if (r.url().endsWith('/auth/refresh') && r.method() === 'POST') refreshesSent++;
  });
  page.on('response', (r) => {
    const refresh = r.url().endsWith('/auth/refresh') && r.request().method() === 'POST';
    if (refresh) statuses[r.status()] = (statuses[r.status()] ?? 0) + 1;
    else if (r.status() === 429) statuses['429 elsewhere'] = (statuses['429 elsewhere'] ?? 0) + 1;
  });
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push(m.text().slice(0, 160));
  });
}

let failed = false;
function report(name, ok, startedAt) {
  const seconds = ((Date.now() - startedAt) / 1000).toFixed(1);
  const uniqueErrors = [...new Set(errors)];
  console.log(
    `${ok ? 'ok  ' : 'FAIL'} ${name}: ${seconds}s, refresh requests ${refreshesSent}, ` +
      `responses ${JSON.stringify(statuses)}, console errors ${errors.length}` +
      (uniqueErrors.length ? ` ${JSON.stringify(uniqueErrors)}` : ''),
  );
  if (!ok) failed = true;
  statuses = {};
  errors = [];
  refreshesSent = 0;
}
const limited = () => Object.keys(statuses).some((s) => s.startsWith('429'));

const page = await context.newPage();
watch(page);
const signedIn = (p) => p.getByRole('heading', { name: 'Wallets', level: 1 });

let t = Date.now();
await page.goto('/register');
await page.getByRole('button', { name: 'Create account' }).waitFor();
await page.waitForLoadState('networkidle');
report('register page, no session', errors.length === 0, t);

await page.getByLabel('Name').fill('Asha Rao');
await page.getByLabel('Email').fill(`reloads.${Date.now()}@example.com`);
await page.getByLabel('Password').fill('reloads-Check-pass1');
await page.getByRole('button', { name: 'Create account' }).click();
await page.waitForURL(/\/onboarding$/);
await page.getByLabel('Name').fill('Savings');
await page.getByLabel('Opening balance (₹)').fill('50000');
await page.getByRole('button', { name: 'Create wallet and continue' }).click();
await page.waitForURL(`${WEB}/`);
await page.goto('/wallets');
await signedIn(page).waitFor();
report('sign-up and first wallet', true, t);

async function sessionSurvives(p) {
  await p.waitForTimeout(1_500);
  return signedIn(p).isVisible();
}

t = Date.now();
for (let i = 0; i < RELOADS; i++) {
  await page.reload();
  await Promise.race([signedIn(page).waitFor(), page.waitForTimeout(3_000)]);
}
report(`${RELOADS} settled reloads`, (await sessionSurvives(page)) && !limited(), t);

if (await signedIn(page).isVisible()) {
  t = Date.now();
  for (let i = 0; i < RELOADS; i++) {
    const sent = page
      .waitForRequest((r) => r.url().endsWith('/auth/refresh'), { timeout: 3_000 })
      .catch(() => null);
    await page.reload({ waitUntil: 'commit' });
    await sent; // the refresh has left the browser: reload again without waiting for its answer
  }
  report(`${RELOADS} interrupted reloads`, (await sessionSurvives(page)) && !limited(), t);
}

if (await signedIn(page).isVisible()) {
  const second = await context.newPage();
  watch(second);
  await second.goto('/wallets');
  await signedIn(second).waitFor();
  statuses = {};
  refreshesSent = 0;
  t = Date.now();
  for (let i = 0; i < 5; i++) {
    await Promise.all([page.reload(), second.reload()]);
    await Promise.all([signedIn(page).waitFor(), signedIn(second).waitFor()]).catch(() => null);
  }
  const ok = (await sessionSurvives(page)) && (await sessionSurvives(second)) && !limited();
  report('two tabs reloaded together, 5 rounds', ok, t);
}

await browser.close();
process.exit(failed ? 1 : 0);
