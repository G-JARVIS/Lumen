/**
 * MSW for hook and integration tests: real `fetch` through the real API client, answered by
 * request handlers. Use `setupMswServer()` at the top of a test file; unhandled requests fail the
 * test, so a missing handler is never silently a network error.
 */
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll } from 'vitest';

/** The client's base URL in tests (VITE_API_URL is unset, so the default applies). */
export const API = 'http://localhost:8000/api/v1';

export const server = setupServer();

/** "METHOD /path" for every request the client made, in order (query strings dropped). */
export const requests: string[] = [];
server.events.on('request:start', ({ request }) => {
  requests.push(`${request.method} ${new URL(request.url).pathname.replace('/api/v1', '')}`);
});

export const count = (call: string) => requests.filter((r) => r === call).length;

export function setupMswServer() {
  beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
  afterEach(() => {
    server.resetHandlers();
    requests.length = 0;
  });
  afterAll(() => server.close());
}

/** The API's error envelope. */
export const apiError = (code: string, message = code) => ({ error: { code, message } });
