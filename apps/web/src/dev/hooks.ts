import { useEffect, useState } from 'react';

export { useTheme } from '../design/useTheme';
export { usePrefersReducedMotion } from '../motion';

export function useFontsReady(): boolean {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let alive = true;
    Promise.all([
      document.fonts.load('400 48px "Newsreader Variable"', '₹0123456789'),
      document.fonts.load('400 16px "Geist Variable"', '₹0123456789'),
      document.fonts.load('400 16px "Geist Mono Variable"', '₹0123456789'),
    ])
      .then(() => document.fonts.ready)
      .then(() => alive && setReady(true));
    return () => {
      alive = false;
    };
  }, []);
  return ready;
}

/** Solve a CSS cubic-bezier(x1, y1, x2, y2) for progress t in [0, 1] (Newton + bisection fallback). */
export function cubicBezier(x1: number, y1: number, x2: number, y2: number) {
  const bez = (t: number, a: number, b: number) =>
    3 * a * t * (1 - t) ** 2 + 3 * b * t ** 2 * (1 - t) + t ** 3;
  const dx = (t: number) =>
    3 * x1 * (1 - t) ** 2 + 6 * (x2 - x1) * t * (1 - t) + 3 * (1 - x2) * t ** 2;
  return (x: number): number => {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let t = x;
    for (let i = 0; i < 8; i++) {
      const err = bez(t, x1, x2) - x;
      const d = dx(t);
      if (Math.abs(err) < 1e-6) return bez(t, y1, y2);
      if (Math.abs(d) < 1e-6) break;
      t -= err / d;
    }
    let lo = 0;
    let hi = 1;
    t = x;
    while (hi - lo > 1e-6) {
      if (bez(t, x1, x2) < x) lo = t;
      else hi = t;
      t = (lo + hi) / 2;
    }
    return bez(t, y1, y2);
  };
}
