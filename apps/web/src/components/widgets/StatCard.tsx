import { scaleLinear } from 'd3-scale';
import { curveMonotoneX, line } from 'd3-shape';
import { ArrowDownRight, ArrowUpRight, Minus } from 'lucide-react';
import type { ReactNode } from 'react';

import { cn } from '../../lib/cn';
import { formatMoney } from '../../lib/money';
import { AnimatedMoney, AnimatedNumber } from '../../motion';
import { Skeleton } from '../ui/panel';

type Tone = 'income' | 'expense' | 'ink';

const STROKE: Record<Tone, string> = {
  income: 'stroke-income-mark',
  expense: 'stroke-expense-mark',
  ink: 'stroke-ink-muted',
};

/** Decorative trend line; the card's text summary carries the values. */
export function Sparkline({
  values,
  tone = 'ink',
  className,
}: {
  values: readonly number[];
  tone?: Tone;
  className?: string;
}) {
  const w = 120;
  const h = 32;
  if (values.length < 2) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const x = scaleLinear()
    .domain([0, values.length - 1])
    .range([2, w - 2]);
  const y = scaleLinear()
    .domain(min === max ? [min - 1, max + 1] : [min, max])
    .range([h - 3, 3]);
  const d = line<number>()
    .x((_, i) => x(i))
    .y((v) => y(v))
    .curve(curveMonotoneX)(values as number[]);
  const last = values[values.length - 1];
  return (
    <svg
      aria-hidden
      viewBox={`0 0 ${w} ${h}`}
      className={cn('h-8 w-[120px] shrink-0 overflow-visible', className)}
    >
      <path
        d={d ?? ''}
        fill="none"
        strokeWidth={2}
        strokeLinecap="round"
        className={STROKE[tone]}
      />
      <circle
        cx={x(values.length - 1)}
        cy={y(last)}
        r={3}
        className={cn('fill-surface', STROKE[tone])}
        strokeWidth={2}
      />
    </svg>
  );
}

export interface StatDelta {
  /** Change as a percentage of the previous value (display ratio, not money). */
  percent: number;
  /** Text after the figure, e.g. "vs November". */
  context: string;
  /** Whether an increase is good news (income) or not (spending). */
  goodWhen: 'up' | 'down';
}

interface StatCardProps {
  label: string;
  /** Integer paise for money KPIs. */
  minor?: number;
  /** A plain percentage (e.g. savings rate) when the KPI is not money. */
  percent?: number;
  delta?: StatDelta | null;
  /** Oldest → newest, one value per period (integer paise or a percentage). */
  trend?: readonly number[];
  trendTone?: Tone;
  /** Screen-reader description of the trend, e.g. "Last 6 months: ₹… to ₹…". */
  trendLabel?: string;
  footnote?: ReactNode;
  /** Beside the label, e.g. a button whose tooltip explains the figure. */
  info?: ReactNode;
  className?: string;
}

/** One KPI: label, the figure (animates on change), change vs the previous period, optional sparkline. */
export function StatCard({
  label,
  minor,
  percent,
  delta,
  trend,
  trendTone = 'ink',
  trendLabel,
  footnote,
  info,
  className,
}: StatCardProps) {
  return (
    <div
      className={cn(
        'flex min-w-0 flex-col gap-3 rounded-md border border-hairline bg-surface p-5',
        className,
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-1">
          <p className="text-body-sm font-medium text-ink-muted">{label}</p>
          {info}
        </div>
        {trend && trend.length > 1 ? (
          <Sparkline values={trend} tone={trendTone} className="-mt-1 w-24 shrink-0" />
        ) : null}
      </div>
      <div>
        <p className="font-display-optical text-[clamp(1.75rem,1.4rem+1.2vw,2.25rem)] leading-none tracking-[-0.01em]">
          {minor !== undefined ? (
            <AnimatedMoney minor={minor} />
          ) : percent !== undefined ? (
            <>
              <AnimatedNumber value={Math.round(percent)} label={`${Math.round(percent)}%`} />
              <span aria-hidden>%</span>
            </>
          ) : (
            '—'
          )}
        </p>
      </div>
      {trendLabel ? <p className="sr-only">{trendLabel}</p> : null}
      {delta ? <DeltaLine delta={delta} /> : null}
      {footnote ? <p className="text-caption text-ink-muted">{footnote}</p> : null}
    </div>
  );
}

function DeltaLine({ delta }: { delta: StatDelta }) {
  const rounded = Math.round(delta.percent);
  const flat = rounded === 0;
  const up = delta.percent > 0;
  const good = flat ? null : up === (delta.goodWhen === 'up');
  const Icon = flat ? Minus : up ? ArrowUpRight : ArrowDownRight;
  const words = flat ? 'About the same' : `${Math.abs(rounded)}% ${up ? 'higher' : 'lower'}`;
  return (
    <p
      className={cn(
        'flex flex-wrap items-center gap-x-1 text-body-sm',
        good === null ? 'text-ink-muted' : good ? 'text-income' : 'text-expense',
      )}
    >
      <span className="flex items-center gap-1 whitespace-nowrap">
        <Icon className="size-4" aria-hidden />
        <span className="num font-medium">{words}</span>
      </span>
      <span className="text-ink-muted">{delta.context}</span>
    </p>
  );
}

export function StatCardSkeleton({ className }: { className?: string }) {
  return (
    <div
      aria-busy="true"
      className={cn(
        'flex flex-col gap-3 rounded-md border border-hairline bg-surface p-5',
        className,
      )}
    >
      <span className="sr-only">Loading</span>
      <Skeleton className="h-4 w-24" />
      <Skeleton className="h-9 w-40" />
      <Skeleton className="h-4 w-32" />
    </div>
  );
}

/** "Last 6 months: ₹40,100, … ₹45,900": the sparkline's text equivalent for money series. */
export const moneyTrendLabel = (prefix: string, values: readonly number[]) =>
  `${prefix}: ${values.map((v) => formatMoney(v, { paise: 'never' })).join(', ')}`;

/** Percentage change, or null when the previous value is zero (no meaningful ratio). */
export function percentChange(current: number, previous: number): number | null {
  if (previous === 0) return null;
  return ((current - previous) / Math.abs(previous)) * 100;
}
