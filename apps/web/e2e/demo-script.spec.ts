/**
 * Steps 6 to 17 of docs/DEMO_SCRIPT.md on the real stack, in the order they are recorded. Each step
 * prints what it saw, so a run gives the results to write down.
 *
 * Run it after steps 1 to 5 (stack up, model built, demo account seeded). It adds rows to the demo
 * account and a version to the model registry, so use a throwaway stack. `E2E_COMPOSE` is the
 * compose command of that stack; it runs the operator commands a presenter types.
 */
import { execSync } from 'node:child_process';
import { expect, request, test, type APIRequestContext, type Page } from '@playwright/test';

const API = `${process.env.E2E_API_URL ?? 'http://localhost:8000'}/api/v1`;
const COMPOSE = process.env.E2E_COMPOSE ?? 'docker compose';

interface Review {
  transaction_id: string;
  prediction_id: string;
  merchant_norm: string | null;
  predicted_label: string;
}
interface Wallet {
  id: string;
  name: string;
  balance_minor: number;
  is_archived: boolean;
}
interface Drift {
  status: string;
  points: Array<{ window_end: string; band: string; feature: string; psi: number; rows: number }>;
}

const note = (step: number, text: string) => console.log(`STEP ${step}: ${text}`);

async function get<T>(api: APIRequestContext, path: string): Promise<T> {
  const res = await api.get(`${API}${path}`);
  expect(res.ok(), `${path}: ${res.status()}`).toBe(true);
  return (await res.json()) as T;
}

/** An operator command in a service container; returns its JSON summary (the end of stdout). */
function operator(command: string): Record<string, unknown> {
  const out = execSync(`${COMPOSE} ${command}`, { encoding: 'utf8', stdio: 'pipe' });
  return JSON.parse(out.slice(out.indexOf('{'))) as Record<string, unknown>;
}

async function open(page: Page, name: string) {
  await page.getByRole('link', { name, exact: true }).first().click();
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();
}

/** The category a person would give these misspelt merchants, from the name alone. */
function categoryFor(merchant: string): string | null {
  if (/saravan|bbq|barbe/.test(merchant)) return 'Food & Dining';
  if (/liciou/.test(merchant)) return 'Groceries';
  if (/yatri/.test(merchant)) return 'Transport';
  return null;
}

async function reviewQueue(api: APIRequestContext): Promise<Review[]> {
  const items: Review[] = [];
  for (let total = 1; items.length < total;) {
    const page = await get<{ total: number; items: Review[] }>(
      api,
      `/ml/review-queue?limit=50&offset=${items.length}`,
    );
    total = page.total;
    items.push(...page.items);
    if (!page.items.length) break;
  }
  return items;
}

test('the recorded demo, steps 6 to 17', async ({ page }) => {
  test.setTimeout(1_200_000);
  const anon = await request.newContext();
  const login = await anon.post(`${API}/auth/demo`);
  expect(login.status(), 'seed the demo account first').toBe(200);
  const { access_token } = (await login.json()) as { access_token: string };
  const api = await request.newContext({
    extraHTTPHeaders: { Authorization: `Bearer ${access_token}` },
  });

  await test.step('6. enter the demo', async () => {
    await page.goto('/login');
    await page.getByRole('button', { name: 'Enter demo' }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole('region', { name: 'Wallets' })).toBeVisible();
    note(6, `${(await get<Wallet[]>(api, '/wallets')).length} wallets on the dashboard`);
  });

  await test.step('7. replay 60 days', async () => {
    await open(page, 'Settings');
    await page.getByRole('button', { name: 'Replay 60 days' }).click();
    const done = page.getByText(/^Done: \d+ transactions/);
    await expect(done).toBeVisible({ timeout: 180_000 });
    note(7, (await done.innerText()).replace(/\s+/g, ' '));
  });

  await test.step('8. transactions were categorised', async () => {
    await open(page, 'Transactions');
    const { total } = await get<{ total: number }>(api, '/transactions?limit=1');
    const queue = await reviewQueue(api);
    expect(total).toBeGreaterThan(100);
    expect(queue.length).toBeGreaterThan(0);
    note(8, `${total} transactions, ${queue.length} waiting for review`);
  });

  await test.step('9. correct a suggestion in the Review Stack, then undo', async () => {
    await page.getByRole('link', { name: 'Dashboard', exact: true }).first().click();
    const stack = page.getByRole('region', { name: 'Review stack' });
    await stack.scrollIntoViewIfNeeded();
    const card = (await stack.getByRole('article').last().getAttribute('aria-label')) ?? '';
    const [merchant, suggested] = card.split(', suggested ');
    const chosen = suggested === 'Groceries' ? 'Shopping' : 'Groceries';
    await stack.focus();
    await page.keyboard.press('n');
    await stack.getByRole('combobox', { name: 'Correct category' }).selectOption({ label: chosen });
    const saved = page.waitForResponse(
      (r) => r.url().endsWith('/api/v1/ml/feedback') && r.request().method() === 'POST',
    );
    await stack.getByRole('button', { name: 'Save' }).click();
    expect((await saved).status()).toBe(201);
    await expect(page.getByText(`${merchant}: ${chosen}`)).toBeVisible();
    const undone = page.waitForResponse((r) => r.url().endsWith('/undo'));
    await expect(stack).toBeFocused();
    await page.keyboard.press('z');
    expect((await undone).status()).toBe(200);
    await expect(page.getByText(`Undone: ${merchant} is back in review`)).toBeVisible();
    note(9, `${merchant}: ${suggested} corrected to ${chosen}, then undone`);
  });

  await test.step('10. create a wallet, move money, archive the wallet', async () => {
    const worth = async () =>
      (await get<Wallet[]>(api, '/wallets'))
        .filter((w) => !w.is_archived)
        .reduce((sum, w) => sum + w.balance_minor, 0);
    const name = `Trip fund ${Date.now() % 100_000}`;
    await open(page, 'Wallets');
    await page.getByRole('button', { name: 'Add wallet' }).click();
    const add = page.getByRole('dialog', { name: 'Add wallet' });
    await add.getByLabel('Type').selectOption('upi');
    await add.getByLabel('Name').fill(name);
    await add.getByLabel('Opening balance (₹)').fill('1,000');
    await add.getByRole('button', { name: 'Add wallet' }).click();
    await expect(add).toBeHidden();
    const before = await worth();

    await page.getByRole('button', { name: 'Transfer' }).first().click();
    const form = page.getByRole('dialog', { name: 'Transfer money' });
    const from = form.getByLabel('From');
    const bank = await from.locator('option', { hasText: 'available' }).allInnerTexts();
    await from.selectOption({ label: bank.find((o) => !o.startsWith(name))! });
    await form.getByLabel('To').selectOption({ label: name });
    await form.getByLabel('Amount (₹)').fill('500');
    await form.getByRole('button', { name: 'Transfer' }).click();
    const done = page.getByRole('dialog', { name: 'Transfer complete' });
    await expect(done).toContainText('before and after, unchanged');
    await done.getByRole('button', { name: 'Done' }).click();
    expect(await worth()).toBe(before);

    await page.getByRole('link', { name }).click();
    await page.getByRole('button', { name: 'Archive' }).click();
    await page.getByRole('button', { name: 'Archive wallet' }).click();
    await expect(page.getByText(`${name} archived`)).toBeVisible();
    expect(await worth()).toBe(before - 150_000);
    note(10, `net worth ${before / 100} before and after the transfer; 1500 less once archived`);
  });

  await test.step('11. forecast and budget risk', async () => {
    await page.goto('/');
    const forecast = page.getByRole('region', { name: 'Spending forecast' });
    await expect(forecast.getByRole('slider')).toBeVisible({ timeout: 60_000 });
    await page.goto('/budgets');
    await expect(page.getByText(/by month end/).first()).toBeVisible({ timeout: 60_000 });
    const f = await get<{ model_version?: string; low_data_confidence?: boolean }>(
      api,
      '/ml/forecast?horizon=30',
    );
    note(11, `forecast by ${f.model_version}, limited data: ${f.low_data_confidence}`);
  });

  await test.step('12. insights and recurring payments', async () => {
    await open(page, 'Insights');
    const insights = await get<Array<{ type: string }>>(api, '/insights');
    const types = [...new Set(insights.map((i) => i.type))].join(', ');
    await open(page, 'Recurring');
    const recurring = await get<unknown[]>(api, '/recurring');
    expect(insights.length + recurring.length).toBeGreaterThan(0);
    note(12, `${insights.length} insights (${types}), ${recurring.length} recurring payments`);
  });

  await test.step('13. model health: accuracy, drift and test results', async () => {
    await open(page, 'Model health');
    const accuracy = page.getByRole('region', { name: 'Accuracy in use' });
    await expect(accuracy.getByText('Replayed demo data')).toBeVisible();
    const drift = page.getByRole('region', { name: 'Drift from the training data' });
    await expect(drift.getByRole('slider')).toBeVisible({ timeout: 120_000 });
    await expect(page.getByRole('region', { name: /Precision and recall/ })).toBeVisible();
    const rows = await get<{ bands: Array<{ band: string; rows: number; correct: number }> }>(
      api,
      '/admin/models/categorizer/online-accuracy',
    );
    const d = await get<Drift>(api, '/admin/models/categorizer/drift');
    const newest = d.points
      .map((p) => p.window_end)
      .sort()
      .at(-1);
    note(13, `accuracy ${rows.bands.map((b) => `${b.band} ${b.correct}/${b.rows}`).join(', ')}`);
    note(
      13,
      `drift ${d.status}: ${d.points
        .filter((p) => p.band === 'all' && p.window_end === newest)
        .map((p) => `${p.feature} ${p.psi.toFixed(2)}`)
        .join(', ')}`,
    );
  });

  await test.step('14. correct the same wrong merchants three times or more', async () => {
    const groups = new Map<string, Review[]>();
    for (const item of await reviewQueue(api)) {
      const right = item.merchant_norm ? categoryFor(item.merchant_norm) : null;
      if (!item.merchant_norm || !right || right === item.predicted_label) continue;
      groups.set(item.merchant_norm, [...(groups.get(item.merchant_norm) ?? []), item]);
    }
    const categories = await get<Array<{ id: string; name: string }>>(api, '/categories');
    let sent = 0;
    const merchants = [...groups].filter(([, items]) => items.length >= 3);
    for (const [name, items] of merchants) {
      const category_id = categories.find((c) => c.name === categoryFor(name))!.id;
      for (const { transaction_id, prediction_id } of items) {
        const data = { transaction_id, prediction_id, category_id };
        expect((await api.post(`${API}/ml/feedback`, { data })).status()).toBe(201);
        sent += 1;
      }
    }
    expect(merchants.length).toBeGreaterThanOrEqual(5);
    note(14, `${sent} corrections of ${merchants.length} merchants`);
  });

  await test.step('15. retrain, and see the decision arrive', async () => {
    const versions = page.getByRole('list', { name: 'Versions, newest first' });
    await expect(versions.getByRole('listitem').first()).toBeVisible();
    const before = await versions.getByRole('listitem').count();
    const run = operator('exec -T api python -m lumen_api.cli retrain --wait 600') as {
      state: string;
      result: { promoted: boolean; registry_version: string; reasons?: string[] };
    };
    expect(run.state).toBe('SUCCESS');
    await expect(versions.getByRole('listitem')).toHaveCount(before + 1, { timeout: 60_000 });
    await expect(versions.getByRole('listitem').first()).toContainText(
      run.result.promoted ? 'Promoted' : 'Rejected',
    );
    note(15, (await versions.getByRole('listitem').first().innerText()).replace(/\s+/g, ' '));
  });

  await test.step('16. the audit log has all of it', async () => {
    const log = page.getByRole('list', { name: 'Audit entries, newest first' });
    await log.scrollIntoViewIfNeeded();
    const decision = log.getByText(/^Model (promoted|rejected)$/);
    await expect(decision.first()).toBeVisible({ timeout: 90_000 });
    for (const text of ['Retrain requested', 'Category corrected'])
      await expect(log.getByText(text).first()).toBeVisible();
    const { entries } = await get<{ entries: Array<{ action: string }> }>(
      api,
      '/admin/audit?limit=200',
    );
    const counts = new Map<string, number>();
    for (const e of entries) counts.set(e.action, (counts.get(e.action) ?? 0) + 1);
    for (const action of [
      'feedback.undone',
      'wallet.transferred',
      'wallet.archived',
      'demo.seeded',
    ])
      expect([...counts.keys()]).toContain(action);
    expect((await anon.get(`${API}/admin/audit`)).status()).toBe(401);
    note(16, [...counts].map(([a, n]) => `${a} ${n}`).join(', '));
  });

  await test.step('17. MLflow is not needed, and a reset takes a backup first', async () => {
    execSync(`${COMPOSE} stop mlflow`, { stdio: 'pipe' });
    const health = await anon.get(API.replace('/api/v1', '/health'));
    expect(health.status()).toBe(200);
    const { model } = (await health.json()) as { model: Record<string, string> };
    expect(model.source).toBe('manifest');
    execSync(`${COMPOSE} start mlflow`, { stdio: 'pipe' });
    const reset = operator('exec -T api python -m lumen_api.cli reset-demo --yes') as {
      backup: string | null;
      purged_rows: Record<string, number>;
    };
    expect(reset.backup).toBeTruthy();
    const { entries } = await get<{ entries: Array<{ action: string }> }>(api, '/admin/audit');
    expect(entries[0].action).toBe('demo.reset');
    const rows = Object.values(reset.purged_rows).reduce((a, b) => a + b, 0);
    note(
      17,
      `model ${model.model_version} served without MLflow; ${rows} rows backed up and reset`,
    );
  });

  await api.dispose();
  await anon.dispose();
});
