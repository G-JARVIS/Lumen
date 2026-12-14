/**
 * The Model health page over MSW: the real page, query client and fetch layer against the shapes
 * the API documents. Numbers are small on purpose, so each assertion can be checked by hand.
 */
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { beforeEach, describe, expect, it } from 'vitest';

import { AppProviders } from '../app/providers';
import { session } from '../lib/api/session';
import type { components } from '../lib/api/schema';
import { createQueryClient } from '../lib/queries';
import { NAV_ITEMS, navItemsFor } from '../shell/nav';
import { setMedia } from '../test/media';
import { API, apiError, count, requests, server, setupMswServer } from '../test/msw';
import { TEST_USER } from '../test/renderApp';
import ModelHealthPage from './ModelHealthPage';

type S = components['schemas'];

setupMswServer();

const BASE = `${API}/admin/models`;
const CAT = `${BASE}/categorizer`;
const AUDIT_URL = `${API}/admin/audit`;

const manifest: S['ModelManifestResponse'] = {
  manifest_sha256: 'a'.repeat(64),
  model_version: 'v3.0',
  training: 'trained',
  exported_at: '2026-12-12T10:20:20Z',
  registry_version: '1',
  artifact_sha256: 'b'.repeat(64),
  mlflow_run_id: 'run-1',
  git_commit: 'c0ffee',
  metrics: { 'sealed_test.macro_f1': 0.98997, 'val_class_f1.Rent': 1 },
  metrics_note: null,
  thresholds_version: '3.1',
  thresholds_sha256: null,
  thresholds: {},
  data_hashes: { 'train.parquet': 'd'.repeat(64) },
};

const model = (over: Partial<S['ModelSummaryResponse']>): S['ModelSummaryResponse'] => ({
  name: 'categorizer',
  title: 'Categoriser',
  purpose: 'Suggests a category for each transaction.',
  status: 'drifting',
  status_reason: 'Recent data differs from training in amount.',
  served_version: 'v3.0',
  manifest,
  registered: null,
  trained_at: '2026-12-06T07:05:30Z',
  trained_at_basis: 'model file',
  warnings: [],
  ...over,
});

const MODELS: S['ModelListResponse'] = {
  scope: 'account',
  models: [
    model({}),
    model({
      name: 'recurring',
      title: 'Recurring detector',
      status: 'not_monitored',
      status_reason: 'No drift check exists for this model.',
      served_version: 'regularity-1.0',
      trained_at: null,
      manifest: { ...manifest, training: 'rules' },
    }),
  ],
};

const gate: S['GateResultResponse'] = {
  rule: null,
  feedback_p_value: 0.015625,
  feedback_alpha: 0.05,
  feedback_passed: true,
  feedback_examples: 6,
  production_feedback_accuracy: 0,
  candidate_feedback_accuracy: 1,
  production_val_macro_f1: 0.995488,
  candidate_val_macro_f1: 0.99535,
  delta_macro_f1: -0.000139,
  delta_macro_f1_allowance: 0.000101,
  min_class_delta: -0.001,
  corrections: 43,
  corrected_merchants: 6,
};

const entry = (over: Partial<S['ModelHistoryEntryResponse']>): S['ModelHistoryEntryResponse'] => ({
  at: '2026-12-12T16:43:26Z',
  event: 'retrain',
  decision: 'rejected',
  registry_version: '3',
  model_version: 'v-three',
  mlflow_run_id: 'run-3',
  git_commit: 'c0ffee',
  reasons: ['global validation macro-F1 fell by more than bootstrap noise'],
  gate,
  ...over,
});

const HISTORY: S['ModelHistoryResponse'] = {
  name: 'categorizer',
  entries: [
    entry({}),
    entry({
      registry_version: '2',
      model_version: 'v-two',
      mlflow_run_id: 'run-2',
      gate: { ...gate, feedback_p_value: null, feedback_alpha: null },
    }),
    entry({
      event: 'bootstrap',
      decision: 'registered',
      registry_version: '1',
      model_version: 'v3.0',
      mlflow_run_id: 'run-1',
      reasons: [],
      gate: null,
    }),
  ],
};

const FEATURES = ['text_length', 'amount_minor', 'category', 'confidence'];
const driftPoint = (
  feature: string,
  band: string,
  day: string,
  psi: number,
  level: S['DriftPointResponse']['level'],
): S['DriftPointResponse'] => ({
  feature,
  band,
  window_start: '2026-11-01',
  window_end: day,
  live_rows: level === 'insufficient_data' ? 12 : 125,
  reference_rows: 17_694,
  psi,
  noise_limit: 0.1,
  level,
  counts: [],
});

const DRIFT: S['ModelDriftResponse'] = {
  monitored: true,
  reason: null,
  model_version: 'v3.0',
  status: 'drifting',
  computed_at: '2026-12-13T14:00:00Z',
  watch_threshold: 0.1,
  drift_threshold: 0.2,
  min_rows: 30,
  window_days: 30,
  reference_source: 'training rows with an amount',
  reference_rows: 17_694,
  features: {},
  points: [
    ...FEATURES.map((f) => driftPoint(f, 'all', '2026-12-06', 0.05, 'stable')),
    ...FEATURES.map((f) => driftPoint(f, 'all', '2026-12-13', 1.71, 'drift')),
    ...FEATURES.map((f) => driftPoint(f, 'review', '2026-12-13', 0.9, 'insufficient_data')),
  ],
};

const CONFIDENCE: S['ConfidenceHistogramResponse'] = {
  available: true,
  reason: null,
  model_version: 'v3.0',
  buckets: 10,
  window_days: 91,
  rows: 40,
  counts: [
    { band: 'auto_apply', bucket: 9, rows: 30 },
    { band: 'review', bucket: 7, rows: 10 },
  ],
};

const rate = (band: string, rows: number, correct: number): S['AccuracyCount'] => ({
  band,
  rows,
  correct,
  accuracy: rows ? correct / rows : null,
  ci_low: rows ? 0.4 : null,
  ci_high: rows ? 0.9 : null,
});
const ACCURACY: S['OnlineAccuracyResponse'] = {
  available: true,
  reason: null,
  basis: 'replayed demo data',
  period_days: 14,
  model_versions: ['v3.0'],
  bands: [
    rate('all', 40, 30),
    rate('auto_apply', 30, 24),
    rate('review', 10, 6),
    rate('suggest_only', 0, 0),
  ],
  review_band_error_rate: 0.4,
  points: [
    { ...rate('auto_apply', 30, 24), period_start: '2026-11-30', period_end: '2026-12-13' },
    { ...rate('review', 10, 6), period_start: '2026-11-30', period_end: '2026-12-13' },
  ],
};

const bin = { lower: 0.9, upper: 1, rows: 100, mean_confidence: 0.95, accuracy: 0.9 };
const calibration = (version: string): S['CalibrationResponse'] => ({
  available: true,
  reason: null,
  registry_version: version,
  model_version: version === '1' ? 'v3.0' : 'v-three',
  versions: ['3', '1'],
  splits: [
    { split: 'final_test', used_for_calibration: false, rows: 100, ece: 0.05, bins: [bin] },
    { split: 'validation', used_for_calibration: true, rows: 80, ece: 0.002, bins: [bin] },
  ],
});

const evaluation = (split: string): S['ModelEvaluationResponse'] => ({
  available: true,
  reason: null,
  registry_version: '1',
  model_version: 'v3.0',
  versions: ['3', '1'],
  split,
  rows: 10,
  correct: 8,
  labels: ['Food', 'Rent'],
  classes: [
    { label: 'Rent', support: 4, predicted: 6, precision: 0.6667, recall: 1, f1: 0.8 },
    { label: 'Food', support: 6, predicted: 4, precision: 1, recall: 0.6667, f1: 0.79 },
  ],
  confusion: [
    [4, 2],
    [0, 4],
  ],
});

const CARD: S['ModelCardResponse'] = {
  path: 'ml/model_cards/categorizer.md',
  intended_use: ['Suggest a category.'],
  limitations: ['Weak on new merchants.'],
  data_sources: ['Public and simulated rows.'],
  simulated: ['Part of the training rows.'],
};

const auditEntry = (over: Partial<S['AuditEntryResponse']>): S['AuditEntryResponse'] => ({
  id: 'e1',
  at: '2026-12-13T08:00:00Z',
  action: 'wallet.created',
  actor: 'user',
  user_id: 'u1',
  target_type: 'wallet',
  target_id: 'w1',
  request_id: 'req-abc',
  metadata: {},
  ...over,
});
const AUDIT: S['AuditLogResponse'] = {
  entries: [
    auditEntry({
      action: 'feedback.submitted',
      metadata: { suggested_label: 'Others', label: 'Groceries', transaction_id: 'txn-id' },
    }),
    auditEntry({
      id: 'e2',
      action: 'model.rejected',
      actor: 'trainer',
      request_id: null,
      metadata: { registry_version: '3', reason: 'macro-F1 fell' },
    }),
  ],
  next_before: null,
};

/** Every endpoint of the page; `over` replaces single reports. */
function api(over: Record<string, object> = {}) {
  const body: Record<string, object> = {
    [BASE]: MODELS,
    [CAT]: { summary: MODELS.models[0], card: CARD },
    [`${CAT}/history`]: HISTORY,
    [`${CAT}/drift`]: DRIFT,
    [`${CAT}/confidence`]: CONFIDENCE,
    [`${CAT}/online-accuracy`]: ACCURACY,
    [AUDIT_URL]: AUDIT,
    ...over,
  };
  server.use(
    ...Object.entries(body).map(([url, json]) =>
      http.get(url, () => HttpResponse.json(json as Record<string, unknown>)),
    ),
    http.get(`${CAT}/calibration`, ({ request }) =>
      HttpResponse.json(calibration(new URL(request.url).searchParams.get('version') ?? '1')),
    ),
    http.get(`${CAT}/evaluation`, ({ request }) =>
      HttpResponse.json(evaluation(new URL(request.url).searchParams.get('split') ?? '')),
    ),
  );
}

function open(isDemo = true) {
  session.signIn('token', { ...TEST_USER, is_demo: isDemo });
  const router = createMemoryRouter([{ path: '*', element: <ModelHealthPage /> }]);
  return render(
    <AppProviders client={createQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
}

const panel = (name: string) => screen.findByRole('region', { name });
const user = userEvent.setup();

describe('model health page', () => {
  beforeEach(() => api());

  it('shows each model with its version, status in words and training date', async () => {
    open();
    const card = await screen.findByRole('article', { name: 'Categoriser' });
    expect(card).toHaveTextContent('Drifting');
    expect(card).toHaveTextContent('v3.0');
    expect(card).toHaveTextContent('6 Dec 2026');
    const rules = screen.getByRole('article', { name: 'Recurring detector' });
    expect(rules).toHaveTextContent('Not monitored');
    expect(rules).toHaveTextContent('Not trained: fixed rules');
    expect(screen.getByRole('note')).toHaveTextContent('No data leaves the system');
  });

  it('lists decisions with the gate numbers, and says when one was not recorded', async () => {
    open();
    const list = await screen.findByRole('list', { name: 'Versions, newest first' });
    const [third, second, first] = within(list).getAllByRole('listitem');
    expect(third).toHaveTextContent('Rejected#3 · v-three');
    expect(third).toHaveTextContent('0.016 (needs < 0.05)');
    expect(third).toHaveTextContent('−0.000139');
    expect(third).toHaveTextContent('May fall by at most 0.000101');
    expect(third).toHaveTextContent('43 from 6 merchants');
    expect(third).toHaveTextContent('run-3');
    expect(second).toHaveTextContent('Feedback check, p-valueNot recorded');
    expect(first).toHaveTextContent('First version');
    await waitFor(() => expect(first).toHaveTextContent('In use'));
    expect(third).not.toHaveTextContent('In use');
  });

  it('reads the drift chart point by point with the keyboard, per band', async () => {
    open();
    const drift = await panel('Drift from the training data');
    const chart = await within(drift).findByRole('slider', { name: /^Drift over time, all/ });
    expect(chart.getAttribute('aria-valuetext')).toContain('13 Dec, 125 rows: text length 1.71');
    expect(drift).toHaveTextContent('Newest window: 30 days to 13 Dec, 125 rows');
    expect(drift).toHaveTextContent('describe the newest window, the 30 days to 13 Dec.');
    chart.focus();
    await user.keyboard('{ArrowLeft}{ArrowLeft}');
    expect(chart).toHaveAttribute('aria-valuenow', '0');
    expect(chart.getAttribute('aria-valuetext')).toContain('amount 0.05 (stable)');
    await user.keyboard('{End}');
    expect(chart.getAttribute('aria-valuetext')).toContain('amount 1.71 (drift)');

    await user.click(within(drift).getByRole('radio', { name: 'Medium' }));
    const medium = within(drift).getByRole('slider', { name: /Medium confidence/ });
    expect(medium.getAttribute('aria-valuetext')).toContain('12 rows');
    expect(medium.getAttribute('aria-valuetext')).toContain('too few rows');

    await user.click(within(drift).getByRole('radio', { name: 'Table' }));
    const table = within(drift).getByRole('table', { name: /stability index/ });
    expect(within(table).getAllByRole('row')).toHaveLength(3);
  });

  it('lists audit entries with who did it, the request and what changed', async () => {
    open();
    const list = await screen.findByRole('list', { name: 'Audit entries, newest first' });
    const [corrected, rejected] = within(list).getAllByRole('listitem');
    expect(corrected).toHaveTextContent('Category corrected · Others to Groceries');
    expect(corrected).toHaveTextContent('Request req-abc');
    expect(corrected).toHaveTextContent('You');
    expect(corrected).not.toHaveTextContent('txn-id');
    expect(rejected).toHaveTextContent('Model rejected · version 3, macro-F1 fell');
    expect(rejected).toHaveTextContent('none (background job)');
    expect(rejected).toHaveTextContent('Trainer');
  });

  it('labels live accuracy as replayed demo data and gives the review-band error rate', async () => {
    open();
    const accuracy = await panel('Accuracy in use');
    expect(accuracy).toHaveTextContent('Replayed demo data');
    expect(await within(accuracy).findByText('40%')).toBeInTheDocument();
    expect(accuracy).toHaveTextContent('4 of 10 rows');
    expect(accuracy).toHaveTextContent('High: 80% of 30 rows right.');
    expect(accuracy).toHaveTextContent('Low: no rows.');
    expect(accuracy).toHaveTextContent('All 40 rows replayed, in 14-day periods from 30 Nov.');
  });

  it('gives a text summary of the confidence histogram', async () => {
    open();
    const confidence = await panel('Confidence of recent predictions');
    expect(await within(confidence).findByRole('slider')).toBeInTheDocument();
    expect(confidence).toHaveTextContent('High (applied by itself): 30 rows, 75%');
    expect(confidence).toHaveTextContent('Low (suggestion only): 0 rows, 0%');
    expect(confidence).toHaveTextContent('40 rows from the last 91 days, version in use only.');
  });

  it('switches every test result to another version and data split', async () => {
    open();
    const reliability = await panel('Reliability of the confidence');
    expect(await within(reliability).findByText('5.0%')).toBeInTheDocument();
    expect(reliability).toHaveTextContent('Said 95% sure: right 90% of the time (100 rows).');

    const classes = await panel('Precision and recall by category');
    const rows = await within(classes).findAllByRole('row');
    expect(rows[1]).toHaveTextContent('Food100.0%66.7%79.0%6'); // weakest first
    const matrix = await panel('Confusion matrix');
    expect(matrix).toHaveTextContent('Food taken for Rent: 2 of 6 rows (33.3%).');
    expect(within(matrix).getByRole('rowheader', { name: 'Food' })).toBeInTheDocument();

    const note = 'Simulator-heavy; scores are higher than on new merchants.';
    expect(
      screen.getByRole('radio', { name: 'Held-out test (merchants seen in training)' }),
    ).toBeChecked();
    expect(screen.getByText(note)).toBeInTheDocument();

    const asked: string[] = [];
    server.events.on('request:start', ({ request }) => asked.push(new URL(request.url).search));
    await user.click(screen.getByRole('radio', { name: '#3' }));
    await user.click(screen.getByRole('radio', { name: 'Validation' }));
    expect(screen.queryByText(note)).not.toBeInTheDocument();
    expect(await within(reliability).findByText('0.2%')).toBeInTheDocument();
    expect(reliability).toHaveTextContent('looks better than it is');
    await waitFor(() => expect(asked).toContain('?version=3&split=validation'));
    expect(asked).toContain('?version=3');
  });

  it('opens the model card from the keyboard and gives the focus back', async () => {
    open();
    const button = await screen.findByRole('button', { name: 'Model card: Categoriser' });
    button.focus();
    await user.keyboard('{Enter}');
    const drawer = await screen.findByRole('dialog', { name: 'Categoriser' });
    for (const title of ['Intended use', 'Limitations', 'Data sources', 'What is simulated'])
      expect(await within(drawer).findByRole('heading', { name: title })).toBeInTheDocument();
    expect(drawer).toHaveTextContent('Macro-F1, held-out test99.0%');
    expect(drawer).toHaveTextContent(manifest.manifest_sha256);
    expect(drawer).toHaveTextContent('No data leaves the system');
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await waitFor(() => expect(button).toHaveFocus());
  });

  it('fades charts in instead of drawing them under reduced motion', async () => {
    setMedia({ reducedMotion: true });
    const { container } = open();
    await screen.findByRole('slider', { name: /^Drift over time/ });
    const reveals = [...container.querySelectorAll('[data-reveal]')];
    expect(reveals.length).toBeGreaterThan(0);
    expect(reveals.every((r) => r.getAttribute('data-reveal') === 'fade')).toBe(true);
  });
});

describe('model health states', () => {
  it('announces loading, then shows an error with a working retry', async () => {
    api();
    server.use(
      http.get(`${CAT}/drift`, () =>
        HttpResponse.json(apiError('FORBIDDEN', 'Not allowed'), { status: 403 }),
      ),
    );
    open();
    const drift = await panel('Drift from the training data');
    expect(drift.querySelector('[aria-busy="true"]')).toHaveTextContent('Loading');
    const alert = await within(drift).findByRole('alert');
    expect(alert).toHaveTextContent('Drift could not be loadedNot allowed');
    // The other panels are unaffected.
    expect(await screen.findByRole('list', { name: 'Versions, newest first' })).toBeInTheDocument();

    server.use(http.get(`${CAT}/drift`, () => HttpResponse.json(DRIFT)));
    await user.click(within(alert).getByRole('button', { name: 'Try again' }));
    expect(await within(drift).findByRole('slider')).toBeInTheDocument();
  });

  it('says what is missing when there is no data, and invents no number', async () => {
    api({
      [`${CAT}/history`]: { name: 'categorizer', entries: [] },
      [`${CAT}/drift`]: { ...DRIFT, points: [] },
      [`${CAT}/confidence`]: { ...CONFIDENCE, rows: 0, counts: [] },
      [AUDIT_URL]: { entries: [], next_before: null },
      [`${CAT}/online-accuracy`]: {
        ...ACCURACY,
        available: false,
        reason: 'No replayed transactions yet.',
        bands: [],
        points: [],
        review_band_error_rate: null,
      },
    });
    server.use(
      http.get(`${CAT}/calibration`, () =>
        HttpResponse.json({ ...calibration('1'), available: false, versions: [], splits: [] }),
      ),
      http.get(`${CAT}/evaluation`, () =>
        HttpResponse.json({ ...evaluation('final_test'), available: false, rows: 0 }),
      ),
    );
    open();
    for (const text of [
      'No versions recorded',
      'No drift result yet',
      'No predictions yet',
      'No replayed transactions yet.',
      'Nothing recorded yet',
    ])
      expect(await screen.findByText(text)).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText('No stored predictions')).toHaveLength(3));
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();
  });

  it('flags limited data', async () => {
    api({
      [BASE]: { ...MODELS, models: [model({ status: 'limited_data' })] },
      [`${CAT}/confidence`]: {
        ...CONFIDENCE,
        rows: 12,
        counts: [{ band: 'review', bucket: 7, rows: 12 }],
      },
      [`${CAT}/online-accuracy`]: { ...ACCURACY, bands: [rate('all', 12, 6)] },
    });
    open();
    expect(await screen.findByRole('article', { name: 'Categoriser' })).toHaveTextContent(
      'Limited data',
    );
    expect(await screen.findAllByText('Limited data: 12 rows')).toHaveLength(2);
  });

  it('asks for nothing outside the demo account, and hides the page from its navigation', async () => {
    open(false);
    expect(await screen.findByText('Only in the demo account')).toBeInTheDocument();
    expect(requests).toEqual([]);
    expect(count('GET /admin/models')).toBe(0);
    const demoOnly = NAV_ITEMS.find((n) => n.to === '/model-health');
    expect(navItemsFor({ is_demo: true })).toContain(demoOnly);
    expect(navItemsFor({ is_demo: false })).not.toContain(demoOnly);
    expect(navItemsFor(null)).not.toContain(demoOnly);
  });
});
