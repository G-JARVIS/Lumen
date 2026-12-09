import '@testing-library/jest-dom/vitest';

import { cleanup, configure } from '@testing-library/react';
import { afterEach } from 'vitest';

import { session } from '../lib/api/session';
import { installMatchMedia, resetMedia } from './media';

// Routes are lazy modules: the first render of a page transforms its whole widget tree in jsdom,
// which can take longer than Testing Library's 1 s default on a cold run.
configure({ asyncUtilTimeout: 5000 });

afterEach(() => {
  cleanup();
  session.reset();
  resetMedia();
  try {
    localStorage.clear();
  } catch {
    /* ignore */
  }
});

// jsdom lacks matchMedia; components read reduced motion and breakpoints through it.
installMatchMedia();

// Browser APIs Radix and cmdk touch that jsdom does not implement.
if (typeof window.ResizeObserver === 'undefined') {
  window.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
}
Element.prototype.scrollIntoView ??= function scrollIntoView() {};
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.releasePointerCapture ??= () => {};
