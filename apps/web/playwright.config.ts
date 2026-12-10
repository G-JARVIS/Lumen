import { defineConfig, devices } from '@playwright/test';

/**
 * End-to-end tests against the real stack (no mocks): the API, Postgres, Redis and the ML worker
 * from `docker compose up`, and the web dev server (`npm run dev`, port 5173: the API's CORS
 * allows that origin, and the demo-data controls exist only in development builds).
 * Not part of `npm test` (Vitest only collects src/**); run with `npm run e2e`.
 */
export default defineConfig({
  testDir: './e2e',
  timeout: 480_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  outputDir: './test-results',
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:5173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
