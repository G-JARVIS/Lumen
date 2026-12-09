import type { Transition } from 'motion/react';

import { durations, easeOutExpo, spring } from '../design/tokens';

const s = (ms: number) => ms / 1000;

/** motion/react transitions built from the design tokens (never inline durations elsewhere). */
export const transitions = {
  instant: { duration: s(durations.instant), ease: easeOutExpo },
  fast: { duration: s(durations.fast), ease: easeOutExpo },
  page: { duration: s(durations.page), ease: easeOutExpo },
  base: { duration: s(durations.base), ease: easeOutExpo },
  slow: { duration: s(durations.slow), ease: easeOutExpo },
  spring,
} satisfies Record<string, Transition>;
