/**
 * The model lifecycle on the real stack: reset the demo account, replay 60 days of held-out rows,
 * correct predictions, trigger a retrain, and see its decision arrive on the Model health page.
 *
 * Needs DEMO_MODE_ENABLED, the `trainer` service and the admin token of the stack in
 * E2E_ADMIN_TOKEN. It WIPES the demo account and adds a version to the model registry (and may
 * promote it), so run it against a throwaway stack.
 */
import { expect, request, test, type APIRequestContext } from '@playwright/test';

const API = `${process.env.E2E_API_URL ?? 'http://localhost:8000'}/api/v1`;
const ADMIN_TOKEN = process.env.E2E_ADMIN_TOKEN ?? '';

interface ReviewItem {
  transaction_id: string;
  prediction_id: string;
  merchant_norm: string | null;
  predicted_label: string;
}
interface TrainingResult {
  promoted: boolean;
  registry_version: string;
  model_version: string;
  mlflow_run_id: string;
}
interface HistoryEntry {
  registry_version: string | null;
  decision: string;
  gate: { feedback_p_value: number | null; delta_macro_f1: number | null } | null;
}

async function get<T>(api: APIRequestContext, path: string): Promise<T> {
  const res = await api.get(`${API}${path}`);
  expect(res.ok(), `${path}: ${res.status()}`).toBe(true);
  return (await res.json()) as T;
}

/** The category a person would give a misspelt merchant of the replay, from its name alone. */
function categoryFor(merchant: string): string | null {
  if (/saravan|bbq/.test(merchant)) return 'Food & Dining';
  if (/liciou/.test(merchant)) return 'Groceries';
  if (/yatri/.test(merchant)) return 'Transport';
  return null;
}

/** Every item of the review queue whose suggestion is wrong, by merchant, three or more each. */
async function wrongSuggestions(api: APIRequestContext): Promise<Map<string, ReviewItem[]>> {
  const groups = new Map<string, ReviewItem[]>();
  for (let offset = 0, total = 1; offset < total; offset += 50) {
    const page = await get<{ total: number; items: ReviewItem[] }>(
      api,
      `/ml/review-queue?limit=50&offset=${offset}`,
    );
    total = page.total;
    for (const item of page.items) {
      const right = item.merchant_norm ? categoryFor(item.merchant_norm) : null;
      if (!item.merchant_norm || !right || right === item.predicted_label) continue;
      groups.set(item.merchant_norm, [...(groups.get(item.merchant_norm) ?? []), item]);
    }
  }
  return new Map([...groups].filter(([, items]) => items.length >= 3));
}

test('replay, correct, retrain, and see the decision on the Model health page', async ({
  page,
}) => {
  test.skip(!ADMIN_TOKEN, 'set E2E_ADMIN_TOKEN to the admin token of a throwaway stack');
  const admin = await request.newContext({ extraHTTPHeaders: { 'X-Admin-Token': ADMIN_TOKEN } });

  await test.step('reset the demo account', async () => {
    const res = await admin.post(`${API}/admin/demo/reset`, { data: { confirm: true } });
    expect(res.status(), await res.text()).toBe(200);
  });

  await test.step('enter the demo: nothing has been measured yet', async () => {
    await page.goto('/login');
    await page.getByRole('button', { name: 'Enter demo' }).click();
    await expect(page).toHaveURL(/\/$/);
    await page.getByRole('link', { name: 'Model health' }).click();
    await expect(page.getByText('No drift result yet')).toBeVisible();
    await expect(page.getByText('No predictions yet')).toBeVisible();
  });

  await test.step('replay 60 days of held-out rows', async () => {
    await page.getByRole('link', { name: 'Settings' }).click();
    await page.getByRole('button', { name: 'Replay 60 days' }).click();
    await expect(page.getByText(/^Done: \d+ transactions/)).toBeVisible({ timeout: 120_000 });
  });

  const login = await request.newContext();
  const demo = await login.post(`${API}/auth/demo`);
  const { access_token } = (await demo.json()) as { access_token: string };
  await login.dispose();
  const api = await request.newContext({
    extraHTTPHeaders: { Authorization: `Bearer ${access_token}` },
  });

  await test.step('correct wrong suggestions', async () => {
    const groups = await wrongSuggestions(api);
    expect(groups.size).toBeGreaterThanOrEqual(5);

    // One through the Review Stack with the keyboard: walk to a wrong suggestion, then fix it.
    await page.getByRole('link', { name: 'Dashboard', exact: true }).click();
    const stack = page.getByRole('region', { name: 'Review stack' });
    await stack.scrollIntoViewIfNeeded();
    await stack.focus();
    let merchant = '';
    for (let i = 0; i < 50 && !merchant; i++) {
      const label = (await stack.getByRole('article').last().getAttribute('aria-label')) ?? '';
      const name = label.split(', suggested ')[0].toLowerCase();
      if (groups.has(name)) merchant = name;
      else await page.keyboard.press('ArrowRight');
    }
    expect(merchant, 'a wrong suggestion in the stack').not.toBe('');
    await page.keyboard.press('n');
    await stack
      .getByRole('combobox', { name: 'Correct category' })
      .selectOption({ label: categoryFor(merchant)! });
    const saved = page.waitForResponse(
      (r) => r.url().endsWith('/api/v1/ml/feedback') && r.request().method() === 'POST',
    );
    await stack.getByRole('button', { name: 'Save' }).click();
    const first = (await (await saved).json()) as { transaction_id: string };

    // The rest through the same endpoint the stack uses.
    const categories = await get<Array<{ id: string; name: string }>>(api, '/categories');
    for (const [name, items] of groups) {
      const category = categories.find((c) => c.name === categoryFor(name))!;
      for (const item of items.filter((i) => i.transaction_id !== first.transaction_id)) {
        const res = await api.post(`${API}/ml/feedback`, {
          data: {
            transaction_id: item.transaction_id,
            prediction_id: item.prediction_id,
            category_id: category.id,
          },
        });
        expect(res.status(), await res.text()).toBe(201);
      }
    }
  });

  await test.step('the replay is measured, and labelled as replayed', async () => {
    await page.getByRole('link', { name: 'Model health' }).click();
    const accuracy = page.getByRole('region', { name: 'Accuracy in use' });
    await expect(accuracy.getByText('Replayed demo data')).toBeVisible();
    await expect(accuracy.getByRole('slider')).toBeVisible();
    // The worker checks drift after an import; the page picks the result up by itself.
    const drift = page
      .getByRole('region', { name: 'Drift from the training data' })
      .getByRole('slider', { name: /^Drift over time/ });
    await expect(drift).toBeVisible({ timeout: 60_000 });
    await expect(drift).toHaveAttribute('aria-valuetext', /text length \d+\.\d\d \(/);
  });

  const entries = page.getByRole('list', { name: 'Versions, newest first' }).getByRole('listitem');
  await expect(entries.first()).toBeVisible();
  const before = await entries.count();

  const result = await test.step('retrain through the admin API', async () => {
    const res = await admin.post(`${API}/admin/ml/retrain`);
    expect(res.status(), await res.text()).toBe(202);
    const { task_id } = (await res.json()) as { task_id: string };
    let task: { state: string; result: TrainingResult | null; error: string | null };
    await expect(async () => {
      task = await get(admin, `/admin/ml/tasks/${task_id}`);
      expect(['SUCCESS', 'FAILURE']).toContain(task.state);
    }).toPass({ timeout: 300_000, intervals: [3_000] });
    expect(task!.state, task!.error ?? '').toBe('SUCCESS');
    return task!.result!;
  });

  await test.step('the decision arrives on the open page, without a reload', async () => {
    await expect(entries).toHaveCount(before + 1, { timeout: 60_000 });
    const newest = entries.first();
    await expect(newest).toContainText(result.promoted ? 'Promoted' : 'Rejected');
    await expect(newest).toContainText(`#${result.registry_version} · ${result.model_version}`);
    await expect(newest).toContainText(result.mlflow_run_id);

    const history = await get<{ entries: HistoryEntry[] }>(
      api,
      '/admin/models/categorizer/history',
    );
    const stored = history.entries[0];
    expect(stored.registry_version).toBe(result.registry_version);
    expect(stored.decision).toBe(result.promoted ? 'promoted' : 'rejected');
    expect(stored.gate?.feedback_p_value).not.toBeNull();
    const p = stored.gate!.feedback_p_value!;
    await expect(newest).toContainText(p < 0.001 ? '< 0.001' : p.toFixed(3));
    console.log(`retrain #${result.registry_version}: ${stored.decision}`, stored.gate);
  });

  await test.step('the new version has stored test results to compare', async () => {
    await page.reload();
    await page.getByRole('radio', { name: new RegExp(`^#${result.registry_version}`) }).click();
    const classes = page.getByRole('region', { name: 'Precision and recall by category' });
    await expect(classes.getByRole('table')).toBeVisible();
  });

  await test.step('the model card opens and closes from the keyboard', async () => {
    const button = page.getByRole('button', { name: 'Model card: Categoriser' });
    await button.focus();
    await page.keyboard.press('Enter');
    const card = page.getByRole('dialog', { name: 'Categoriser' });
    await expect(card.getByRole('heading', { name: 'What is simulated' })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(card).toHaveCount(0);
    await expect(button).toBeFocused();
  });

  await api.dispose();
  await admin.dispose();
});
