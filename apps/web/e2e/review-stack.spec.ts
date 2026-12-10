/**
 * The Review Stack on the real stack: a fresh user signs in, adds a wallet, simulates 30 days of
 * transactions, opens the Review Stack, corrects a suggestion with the keyboard only, sees the
 * new category, and undoes it. The server state is checked through the API after each step.
 */
import { expect, request, test, type APIRequestContext, type Locator } from '@playwright/test';

const API = `${process.env.E2E_API_URL ?? 'http://localhost:8000'}/api/v1`;

interface Txn {
  id: string;
  category_id: string | null;
  needs_review: boolean;
}

/** A separate API session for the same user, used only to read the server's state. */
async function apiSession(email: string, password: string): Promise<APIRequestContext> {
  const anon = await request.newContext();
  const res = await anon.post(`${API}/auth/login`, { data: { email, password } });
  expect(res.ok()).toBe(true);
  const { access_token } = (await res.json()) as { access_token: string };
  await anon.dispose();
  return request.newContext({ extraHTTPHeaders: { Authorization: `Bearer ${access_token}` } });
}

async function getTxn(api: APIRequestContext, id: string): Promise<Txn> {
  const res = await api.get(`${API}/transactions/${id}`);
  expect(res.ok()).toBe(true);
  return (await res.json()) as Txn;
}

test('correct a suggestion by keyboard in the Review Stack, see it applied, then undo', async ({
  page,
}) => {
  const email = `e2e.review.${Date.now()}@example.com`;
  const password = 'e2e-review-Passw0rd';

  // A fresh account (setup through the API; everything after this goes through the UI).
  const anon = await request.newContext();
  const reg = await anon.post(`${API}/auth/register`, {
    data: { email, password, full_name: 'E2E Review' },
  });
  expect(reg.status()).toBe(201);
  await anon.dispose();

  // Log in.
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: /sign in|log in/i }).click();

  // First wallet (the app asks for one before anything else).
  await expect(page).toHaveURL(/\/onboarding$/);
  await page.getByLabel('Name').fill('E2E Bank');
  await page.getByRole('button', { name: 'Create wallet and continue' }).click();
  await expect(page).toHaveURL(/\/$/);

  // Simulate 30 days through the simulator TransactionSource. The import request runs each row's
  // event handlers before it returns (measured at about 0.5 s a row on the local stack), so this
  // takes a minute or two.
  await page.goto('/settings');
  await page.getByRole('button', { name: 'Simulate 30 days' }).click();
  await expect(page.getByText(/^Imported \d+ transactions/)).toBeVisible({ timeout: 300_000 });

  // Open the Review Stack. The categoriser may still be working: reload until it has items.
  let stack!: Locator;
  await expect(async () => {
    await page.goto('/');
    stack = page.getByRole('region', { name: 'Review stack' });
    await stack.scrollIntoViewIfNeeded({ timeout: 15_000 });
    await expect(stack.getByRole('article')).toBeVisible({ timeout: 10_000 });
  }).toPass({ timeout: 120_000, intervals: [2_000, 5_000] });

  const article = stack.getByRole('article');
  const cardLabel = (await article.getAttribute('aria-label')) ?? '';
  const [merchant, suggested] = cardLabel.split(', suggested ');
  expect(merchant).toBeTruthy();

  // Keyboard only from here: focus the stack, N opens the picker, arrows choose, Tab+Enter save.
  await stack.focus();
  await page.keyboard.press('n');
  const picker = stack.getByRole('combobox', { name: 'Correct category' });
  await expect(picker).toBeFocused();
  let chosen = '';
  for (let i = 0; i < 40 && (!chosen || chosen === suggested); i++) {
    await page.keyboard.press('ArrowDown');
    chosen = await picker.evaluate((s: HTMLSelectElement) => s.selectedOptions[0]?.text ?? '');
  }
  expect(chosen).not.toBe('');
  expect(chosen).not.toBe(suggested);

  const feedbackPosted = page.waitForResponse(
    (r) => r.url().endsWith('/api/v1/ml/feedback') && r.request().method() === 'POST',
  );
  await page.keyboard.press('Tab');
  await expect(stack.getByRole('button', { name: 'Save' })).toBeFocused();
  await page.keyboard.press('Enter');

  const feedback = await feedbackPosted;
  expect(feedback.status()).toBe(201);
  const answer = (await feedback.json()) as {
    feedback_id: string;
    transaction_id: string;
    category_id: string;
    user_label: string;
  };
  expect(answer.user_label).toBe(chosen);

  // The new category is shown, and the card has left the stack.
  await expect(page.getByText(`${merchant}: ${chosen}`)).toBeVisible();
  await expect(stack.getByRole('article', { name: cardLabel })).toHaveCount(0);

  const api = await apiSession(email, password);
  const applied = await getTxn(api, answer.transaction_id);
  expect(applied).toMatchObject({ category_id: answer.category_id, needs_review: false });

  // Undo with Z (focus is back on the stack after the answer).
  await expect(stack).toBeFocused();
  const undone = page.waitForResponse((r) =>
    r.url().endsWith(`/api/v1/ml/feedback/${answer.feedback_id}/undo`),
  );
  await page.keyboard.press('z');
  expect((await undone).status()).toBe(200);
  await expect(page.getByText(`Undone: ${merchant} is back in review`)).toBeVisible();
  await expect(stack.getByRole('article', { name: cardLabel })).toBeVisible();

  const restored = await getTxn(api, answer.transaction_id);
  expect(restored.needs_review).toBe(true);
  expect(restored.category_id).not.toBe(answer.category_id);
  await api.dispose();
});
