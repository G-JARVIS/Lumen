// Model Health screenshots against a running stack (no mocks).
//
//   node scripts/model-health-shots.mjs [output folder]
//
// Enters the demo account, so the API needs DEMO_MODE_ENABLED=true and a seeded demo account. It
// changes nothing: replay the data first (Settings, or e2e/model-health.spec.ts). Captures the whole
// page and the model-card drawer at 1440 and 390 px in light and dark, and fails on a console
// error or on horizontal page scroll.
import { mkdirSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { chromium } from '@playwright/test';

const here = dirname(fileURLToPath(import.meta.url));
const OUT = resolve(process.argv[2] ?? join(here, '../../../docs/screenshots/model-health'));
const WEB = process.env.E2E_BASE_URL ?? 'http://localhost:5173';
mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const context = await browser.newContext({ baseURL: WEB, reducedMotion: 'reduce' });
const page = await context.newPage();
const problems = [];
page.on('console', (m) => m.type() === 'error' && problems.push(m.text().slice(0, 300)));
page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));

await page.goto('/login');
await page.getByRole('button', { name: 'Enter demo' }).click();
await page.waitForURL(`${WEB}/`);
problems.length = 0; // the signed-out refresh on /login answers 401, as it should

for (const theme of ['light', 'dark']) {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await page.evaluate((t) => localStorage.setItem('lumen.theme', t), theme);
    await page.goto('/model-health');
    await page.getByRole('heading', { name: 'Confusion matrix' }).waitFor();
    await page.waitForLoadState('networkidle');
    await page.waitForFunction(() => !document.querySelector('main [aria-busy="true"]'));
    await page.waitForTimeout(600);
    const applied = await page.evaluate(() => document.documentElement.dataset.theme);
    if (applied !== theme) problems.push(`theme is ${applied}, expected ${theme}`);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    if (overflow > 0) problems.push(`${theme} ${width}: page scrolls sideways by ${overflow}px`);
    // A viewport as tall as the page: the fixed phone tab bar then sits at the end, not over content.
    const size = page.viewportSize();
    const height = await page.evaluate(() => document.documentElement.scrollHeight);
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(300);
    await page.screenshot({ path: join(OUT, `page-${theme}-${width}.png`) });
    await page.setViewportSize(size);

    await page.getByRole('button', { name: 'Model card: Categoriser' }).click();
    await page.getByRole('heading', { name: 'Intended use' }).waitFor();
    await page.waitForTimeout(400);
    await page.screenshot({ path: join(OUT, `card-${theme}-${width}.png`) });
    await page.keyboard.press('Escape');
    console.log(`${theme} ${width}: ok`);
  }
}
await browser.close();
if (problems.length) {
  console.error(problems.join('\n'));
  process.exit(1);
}
