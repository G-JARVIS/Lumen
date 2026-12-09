import * as Slider from '@radix-ui/react-slider';
import { addMonths, differenceInCalendarMonths, format } from 'date-fns';
import { CircleCheck, Pause } from 'lucide-react';
import { useId, useState } from 'react';

import type { components } from '../../lib/api/schema';
import { cn } from '../../lib/cn';
import { parseDay } from '../../lib/format';
import { formatMoney } from '../../lib/money';
import { Button } from '../ui/button';
import { Chip } from '../ui/chip';
import { Skeleton } from '../ui/panel';

type Goal = components['schemas']['GoalResponse'];

const STEP = 50_000; // ₹500 in paise
const roundUpTo = (minor: number, step: number) => Math.ceil(minor / step) * step;
const rupees = (m: number) => formatMoney(m, { paise: 'never' });

/** Whole months needed to save `remaining` at `monthly` (integer paise in, a month count out). */
export function monthsToReach(remaining: number, monthly: number): number | null {
  if (remaining <= 0) return 0;
  if (monthly <= 0) return null;
  return Math.ceil(remaining / monthly);
}

/** Monthly amount (rounded up to ₹500) that reaches the goal by its target date. */
export function requiredMonthly(
  remaining: number,
  today: Date,
  target: Date | null,
): number | null {
  if (!target || remaining <= 0) return null;
  const months = Math.max(differenceInCalendarMonths(target, today), 1);
  return roundUpTo(Math.ceil(remaining / months), STEP);
}

/** Plain-language result of a what-if amount, relative to the target date when there is one. */
export function whatIf(
  remaining: number,
  monthly: number,
  today: Date,
  target: Date | null,
): string {
  const months = monthsToReach(remaining, monthly);
  if (months === null) return 'Add a monthly amount to see when you would reach it.';
  const when = addMonths(today, months);
  const base = `At ${rupees(monthly)} a month you would reach it in ${months} month${months === 1 ? '' : 's'}, around ${format(when, 'MMM yyyy')}`;
  if (!target) return `${base}.`;
  const diff = differenceInCalendarMonths(target, when);
  if (diff === 0) return `${base}, right on your target.`;
  return `${base}, about ${Math.abs(diff)} month${Math.abs(diff) === 1 ? '' : 's'} ${diff > 0 ? 'before' : 'after'} your target.`;
}

function Ring({ percent }: { percent: number }) {
  const r = 44;
  const c = 2 * Math.PI * r;
  const p = Math.min(Math.max(percent, 0), 100);
  return (
    <div className="relative size-[112px] shrink-0">
      <svg viewBox="0 0 112 112" className="size-full -rotate-90" aria-hidden>
        <circle cx="56" cy="56" r={r} fill="none" strokeWidth={8} className="stroke-surface-2" />
        {p > 0 ? (
          <circle
            cx="56"
            cy="56"
            r={r}
            fill="none"
            strokeWidth={8}
            strokeLinecap="round"
            strokeDasharray={`${(p / 100) * c} ${c}`}
            className="stroke-income-mark"
          />
        ) : null}
      </svg>
      <span className="num absolute inset-0 flex items-center justify-center text-h2 font-semibold">
        {Math.floor(p)}%
      </span>
    </div>
  );
}

interface GoalRingProps {
  goal: Goal;
  /** Injected for deterministic rendering; defaults to now. */
  today?: Date;
  onContribute?: () => void;
  className?: string;
}

/** Goal progress (ledger fact) plus a what-if slider: a calculation, not a prediction. */
export function GoalRing({ goal: g, today = new Date(), onContribute, className }: GoalRingProps) {
  const target = g.target_date ? parseDay(g.target_date) : null;
  const needed = requiredMonthly(g.remaining_minor, today, target);
  const max = Math.max(roundUpTo(Math.max(needed ?? 0, g.remaining_minor / 6) * 2, STEP), STEP * 4);
  const [monthly, setMonthly] = useState(() =>
    Math.min(Math.max(needed ?? roundUpTo(g.remaining_minor / 12, STEP), STEP), max),
  );
  const sliderLabel = useId();
  const done = g.status === 'completed' || g.remaining_minor <= 0;

  return (
    <div
      className={cn(
        'flex flex-col gap-5 rounded-md border border-hairline bg-surface p-5',
        className,
      )}
    >
      <div className="flex items-center gap-5">
        <Ring percent={g.progress_percent} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="truncate text-h3 font-semibold">{g.name}</h3>
            {done ? (
              <Chip tone="income">
                <CircleCheck aria-hidden />
                Reached
              </Chip>
            ) : g.status === 'paused' ? (
              <Chip>
                <Pause aria-hidden />
                Paused
              </Chip>
            ) : g.status === 'cancelled' ? (
              <Chip>Cancelled</Chip>
            ) : null}
          </div>
          <p className="num mt-1 text-body-sm text-ink">
            <span className="font-medium">{rupees(g.current_amount_minor)}</span>{' '}
            <span className="text-ink-muted">of {rupees(g.target_amount_minor)}</span>
          </p>
          <p className="num text-caption text-ink-muted">
            {done ? 'Goal reached' : `${rupees(g.remaining_minor)} to go`}
            {target ? ` · target ${format(target, 'd MMM yyyy')}` : ''}
          </p>
        </div>
      </div>

      {!done && g.status === 'active' ? (
        <div className="flex flex-col gap-3 border-t border-hairline pt-4">
          <div className="flex items-baseline justify-between gap-3">
            <p id={sliderLabel} className="text-body-sm font-medium">
              What if I save
            </p>
            <p className="num text-body-sm font-semibold">{rupees(monthly)} / month</p>
          </div>
          <Slider.Root
            min={STEP}
            max={max}
            step={STEP}
            value={[monthly]}
            onValueChange={([v]) => setMonthly(v)}
            className="relative flex h-5 touch-none items-center select-none"
          >
            <Slider.Track className="relative h-1.5 grow rounded-full bg-surface-2">
              <Slider.Range className="absolute h-full rounded-full bg-ink-muted" />
            </Slider.Track>
            <Slider.Thumb
              aria-labelledby={sliderLabel}
              aria-valuetext={`${rupees(monthly)} a month`}
              className="block size-5 rounded-full border-2 border-border-strong bg-surface shadow-[0_1px_2px_rgb(0_0_0/0.15)] focus-visible:outline-2"
            />
          </Slider.Root>
          <p className="num text-body-sm text-ink-muted" aria-live="polite">
            {whatIf(g.remaining_minor, monthly, today, target)}
          </p>
          {needed !== null ? (
            <p className="num text-caption text-ink-muted">
              To hit the target date: about {rupees(needed)} a month.
            </p>
          ) : null}
          {onContribute ? (
            <Button size="sm" className="self-start" onClick={onContribute}>
              Add money
            </Button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function GoalRingSkeleton() {
  return (
    <div
      aria-hidden
      className="flex items-center gap-5 rounded-md border border-hairline bg-surface p-5"
    >
      <Skeleton className="size-[112px] rounded-full" />
      <div className="flex flex-1 flex-col gap-2">
        <Skeleton className="h-5 w-32" />
        <Skeleton className="h-4 w-40" />
      </div>
    </div>
  );
}
