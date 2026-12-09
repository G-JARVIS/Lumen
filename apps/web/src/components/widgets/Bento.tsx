import type { ReactNode } from 'react';

import { cn } from '../../lib/cn';

/** 4 columns on phones, 8 from 640px, 12 from 1024px (DESIGN_DIRECTION §7). */
export function BentoGrid({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={cn('grid grid-cols-4 gap-4 sm:grid-cols-8 sm:gap-6 lg:grid-cols-12', className)}
    >
      {children}
    </div>
  );
}

// Static class maps: Tailwind only compiles class names it can see in source.
const MD: Record<number, string> = {
  4: 'sm:col-span-4',
  8: 'sm:col-span-8',
};
const LG: Record<number, string> = {
  3: 'lg:col-span-3',
  4: 'lg:col-span-4',
  5: 'lg:col-span-5',
  6: 'lg:col-span-6',
  7: 'lg:col-span-7',
  8: 'lg:col-span-8',
  12: 'lg:col-span-12',
};

/**
 * A grid cell. Every cell is full width on phones (4/4); `md` is 4 or 8 of 8; `lg` is 3–12 of 12.
 * Order on phones follows source order, so put the highest-priority card first.
 */
export function BentoCell({
  md = 8,
  lg = 12,
  children,
  className,
}: {
  md?: 4 | 8;
  lg?: 3 | 4 | 5 | 6 | 7 | 8 | 12;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn('col-span-4 flex min-w-0 flex-col [&>*]:flex-1', MD[md], LG[lg], className)}>
      {children}
    </div>
  );
}
