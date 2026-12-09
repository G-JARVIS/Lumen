import type { ReactNode } from 'react';

import { motionLimits } from '../design/tokens';
import { cn } from '../lib/cn';
import { usePrefersReducedMotion } from './prefs';

interface ChartRevealProps {
  /** Number of plotted points; above 500 the chart renders without animation (rule §6.2). */
  points: number;
  /** Background the chart sits on, so the receding cover matches it. */
  surface?: 'surface' | 'paper';
  className?: string;
  children: ReactNode;
}

/**
 * First-view reveal for charts: an opaque cover shrinks right-to-left (scaleX, transform only),
 * uncovering the plot from the left. It runs once per mount; data refreshes do not re-animate
 * because the cover is gone after the first run. Reduced motion → a plain fade.
 */
export function ChartReveal({
  points,
  surface = 'surface',
  className,
  children,
}: ChartRevealProps) {
  const reduced = usePrefersReducedMotion();
  const animate = points > 0 && points <= motionLimits.chartAnimationMaxPoints;
  return (
    <div
      className={cn('relative', animate && reduced && 'animate-fade-in', className)}
      data-reveal={!animate ? 'none' : reduced ? 'fade' : 'draw'}
    >
      {children}
      {animate && !reduced && (
        <div
          aria-hidden="true"
          className={cn(
            'pointer-events-none absolute inset-0 origin-right animate-cover-out',
            surface === 'surface' ? 'bg-surface' : 'bg-paper',
          )}
        />
      )}
    </div>
  );
}
