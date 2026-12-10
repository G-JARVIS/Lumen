/**
 * Async import progress: the watcher polls GET /imports/{id} while the batch is processing, shows
 * one updating toast, refreshes the data once it completes, then stops polling.
 */
import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { Toaster } from 'sonner';
import { beforeEach, describe, expect, it } from 'vitest';

import { API, count, server, setupMswServer } from '../test/msw';
import { TEST_USER } from '../test/renderApp';
import type { components } from '../lib/api/schema';
import { session } from '../lib/api/session';
import { activeImports, createQueryClient, qk } from '../lib/queries';
import { ImportWatcher } from './ImportWatcher';

type Batch = components['schemas']['ImportBatchStatusResponse'];

const BATCH_ID = '00000000-0000-4000-8000-0000000000b1';
const batch = (over: Partial<Batch>): Batch => ({
  id: BATCH_ID,
  source: 'simulator',
  filename: 'simulator-salaried-90d-seed42',
  status: 'processing',
  total_rows: 437,
  imported_rows: 437,
  processed_rows: 0,
  errors: [],
  created_at: '2026-12-10T10:00:00Z',
  completed_at: null,
  ...over,
});

setupMswServer();
beforeEach(() => {
  activeImports.clear();
  session.signIn('test-token', TEST_USER);
});

function renderWatcher() {
  const qc = createQueryClient();
  qc.setQueryData(qk.transactions.all, []);
  render(
    <QueryClientProvider client={qc}>
      <ImportWatcher />
      <Toaster />
    </QueryClientProvider>,
  );
  return qc;
}

describe('ImportWatcher', () => {
  it('shows progress while processing, then completes, refreshes data and stops polling', async () => {
    const answers = [
      batch({ processed_rows: 256 }),
      batch({ status: 'completed', processed_rows: 437, completed_at: '2026-12-10T10:00:04Z' }),
    ];
    server.use(
      http.get(`${API}/imports/:id`, () => HttpResponse.json(answers.shift() ?? answers.at(-1))),
    );
    const qc = renderWatcher();
    activeImports.add(BATCH_ID);

    expect(await screen.findByText('Categorising 256 of 437 transactions…')).toBeInTheDocument();
    expect(
      await screen.findByText(
        'Imported 437 transactions, categorised and analysed',
        {},
        { timeout: 3_000 },
      ),
    ).toBeInTheDocument();

    expect(activeImports.get()).toEqual([]);
    expect(qc.getQueryState(qk.transactions.all)?.isInvalidated).toBe(true);
    const polls = count(`GET /imports/${BATCH_ID}`);
    expect(polls).toBe(2);
    await new Promise((r) => setTimeout(r, 1_300));
    expect(count(`GET /imports/${BATCH_ID}`)).toBe(polls); // no polling after completion
  });

  it('reports a failed batch with its error', async () => {
    server.use(
      http.get(`${API}/imports/:id`, () =>
        HttpResponse.json(
          batch({ status: 'failed', processed_rows: 256, errors: ['RuntimeError: boom'] }),
        ),
      ),
    );
    renderWatcher();
    activeImports.add(BATCH_ID);
    expect(await screen.findByText('RuntimeError: boom')).toBeInTheDocument();
    await waitFor(() => expect(activeImports.get()).toEqual([]));
  });

  it('forgets running imports when the session ends', () => {
    activeImports.add(BATCH_ID);
    session.signOut();
    expect(activeImports.get()).toEqual([]);
  });
});
