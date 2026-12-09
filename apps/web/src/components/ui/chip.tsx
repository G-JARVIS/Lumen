import { cva, type VariantProps } from 'class-variance-authority';
import type { HTMLAttributes } from 'react';

import { cn } from '../../lib/cn';

/**
 * Small status/label pill. Tone colours come from the -text/-soft token pairs (≥ 4.5:1), and a
 * semantic tone is always paired with an icon or a word by the caller: never colour alone.
 */
export const chipVariants = cva(
  'inline-flex h-6 shrink-0 items-center gap-1 whitespace-nowrap rounded-full px-2 text-caption font-medium [&_svg]:size-3.5 [&_svg]:shrink-0',
  {
    variants: {
      tone: {
        neutral: 'bg-surface-2 text-ink-muted',
        income: 'bg-income-soft text-income',
        expense: 'bg-expense-soft text-expense',
        caution: 'bg-caution-soft text-caution',
        info: 'bg-info-soft text-info',
        ai: 'bg-ai-soft text-ai',
        outline: 'border border-hairline text-ink-muted',
      },
    },
    defaultVariants: { tone: 'neutral' },
  },
);

export interface ChipProps
  extends HTMLAttributes<HTMLSpanElement>, VariantProps<typeof chipVariants> {}

export function Chip({ className, tone, ...props }: ChipProps) {
  return <span className={cn(chipVariants({ tone }), className)} {...props} />;
}
