import { MotionConfig } from 'motion/react';
import type { ReactNode } from 'react';

import { transitions } from './transitions';

/**
 * App-wide motion defaults. `reducedMotion="user"` makes motion/react drop transform animations
 * (keeping opacity) when the OS asks for reduced motion; CSS tokens handle the rest.
 */
export function MotionProvider({ children }: { children: ReactNode }) {
  return (
    <MotionConfig reducedMotion="user" transition={transitions.base}>
      {children}
    </MotionConfig>
  );
}
