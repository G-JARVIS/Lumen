import NumberFlow from '@number-flow/react';

import { durations, easeOutExpo } from '../design/tokens';
import { cn } from '../lib/cn';
import { formatMoney, moneyParts, type FormatMoneyOptions } from '../lib/money';
import { usePrefersReducedMotion } from './prefs';

const EASE = `cubic-bezier(${easeOutExpo.join(', ')})`;
const timing = (reduced: boolean) => ({
  transformTiming: { duration: reduced ? 0 : durations.slow, easing: EASE },
  spinTiming: { duration: reduced ? 0 : durations.slow, easing: EASE },
  opacityTiming: { duration: reduced ? 0 : durations.fast, easing: 'ease-out' },
});

interface AnimatedNumberProps {
  value: number;
  /** Accessible text for the settled value; defaults to the Indian-grouped integer. */
  label?: string;
  className?: string;
  /** Announce changes politely (only for values the user is waiting on). */
  announce?: boolean;
}

/**
 * Integer that rolls to its new value over 600ms with tabular digits (no layout shift). The
 * animated glyphs are hidden from assistive tech; screen readers get only the settled value.
 */
export function AnimatedNumber({ value, label, className, announce }: AnimatedNumberProps) {
  const reduced = usePrefersReducedMotion();
  return (
    <span className={cn('num relative inline-block', className)}>
      <span aria-hidden="true">
        <NumberFlow value={value} locales="en-IN" {...timing(reduced)} willChange={false} />
      </span>
      <span className="sr-only" aria-live={announce ? 'polite' : undefined}>
        {label ?? new Intl.NumberFormat('en-IN').format(value)}
      </span>
    </span>
  );
}

interface AnimatedMoneyProps extends Pick<FormatMoneyOptions, 'sign' | 'paise'> {
  /** Integer paise. */
  minor: number;
  className?: string;
  announce?: boolean;
}

/**
 * Money that animates between values. Only whole rupees (an integer, rounded half-up when paise
 * are hidden) are animated; sign, ₹ and paise are static text, so no float ever carries money.
 */
export function AnimatedMoney({
  minor,
  sign,
  paise = 'never',
  className,
  announce,
}: AnimatedMoneyProps) {
  const reduced = usePrefersReducedMotion();
  const parts = moneyParts(minor, { sign, paise });
  return (
    <span className={cn('num relative inline-block whitespace-nowrap', className)}>
      <span aria-hidden="true">
        <NumberFlow
          value={parts.rupees}
          locales="en-IN"
          prefix={`${parts.sign}₹`}
          suffix={parts.paise === null ? undefined : `.${parts.paise}`}
          {...timing(reduced)}
          willChange={false}
        />
      </span>
      <span className="sr-only" aria-live={announce ? 'polite' : undefined}>
        {formatMoney(minor, { sign, paise })}
      </span>
    </span>
  );
}
