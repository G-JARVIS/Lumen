import { useSyncExternalStore } from 'react';

import { durations, motionLimits, type DurationToken } from '../design/tokens';

const REDUCE = '(prefers-reduced-motion: reduce)';

function subscribe(notify: () => void): () => void {
  const mq = window.matchMedia(REDUCE);
  mq.addEventListener('change', notify);
  return () => mq.removeEventListener('change', notify);
}

export function usePrefersReducedMotion(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(REDUCE).matches,
    () => false,
  );
}

export interface MotionPrefs {
  reduced: boolean;
  /** Token duration in ms; under reduced motion everything except `instant` shrinks to 120ms. */
  duration: (token: DurationToken) => number;
  /** Movement distance in px; zero under reduced motion (rule §6.8). */
  distance: (px: number) => number;
  /** Delay for the i-th staggered row: the first 12 step by 30ms, later rows arrive with row 12. */
  staggerDelay: (index: number) => number;
}

export function motionPrefsFor(reduced: boolean): MotionPrefs {
  return {
    reduced,
    duration: (token) =>
      reduced ? (token === 'spring' ? 0 : Math.min(durations[token], 120)) : durations[token],
    distance: (px) => (reduced ? 0 : px),
    staggerDelay: (index) =>
      reduced
        ? 0
        : Math.min(Math.max(index, 0), motionLimits.staggerMaxRows - 1) *
          motionLimits.staggerStepMs,
  };
}

export function useMotionPrefs(): MotionPrefs {
  return motionPrefsFor(usePrefersReducedMotion());
}
