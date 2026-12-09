import { useMemo, useRef, useState, type KeyboardEvent } from 'react';

import type { components } from '../../lib/api/schema';
import { cn } from '../../lib/cn';
import { fmtDay, parseDay, titleCase } from '../../lib/format';
import { formatMoney } from '../../lib/money';
import { EmptyState } from '../layout/states';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';

type DailyTotal = components['schemas']['DailyTotalsItemResponse'];

/** Sequential ramp: one hue (expense mark), light → dark, plus an empty step. */
const LEVEL_CLASS = [
  'bg-surface-2',
  'bg-expense-mark/25',
  'bg-expense-mark/45',
  'bg-expense-mark/70',
  'bg-expense-mark',
] as const;

/** Quartile thresholds over days that had spending, so the ramp adapts to the user's own range. */
export function spendLevels(values: readonly number[]): (v: number) => 0 | 1 | 2 | 3 | 4 {
  const spent = values.filter((v) => v > 0).sort((a, b) => a - b);
  const q = (p: number) => spent[Math.floor(p * (spent.length - 1))] ?? 0;
  const t = [q(0.25), q(0.5), q(0.75)];
  return (v) => (v <= 0 ? 0 : ((1 + t.filter((x) => v > x).length) as 1 | 2 | 3 | 4));
}

const rupees = (m: number) => formatMoney(m, { paise: 'never' });

export function describeSpendDay(d: DailyTotal): string {
  const day = fmtDay(d.day, 'EEE d MMM');
  if (d.transaction_count === 0) return `${day}: no transactions`;
  const n = `${d.transaction_count} transaction${d.transaction_count === 1 ? '' : 's'}`;
  if (d.expense_minor <= 0) return `${day}: nothing spent · ${n}`;
  const where = d.top_merchant ? ` · mostly at ${titleCase(d.top_merchant)}` : '';
  return `${day}: ${rupees(d.expense_minor)} spent${where} · ${n}`;
}

function Calendar({
  days,
  onSelectDay,
}: {
  days: DailyTotal[];
  onSelectDay?: (day: string) => void;
}) {
  const level = useMemo(() => spendLevels(days.map((d) => d.expense_minor)), [days]);
  // Monday-first weeks: pad the first column so rows line up with weekdays.
  const lead = (parseDay(days[0].day).getDay() + 6) % 7;
  const cells: (DailyTotal | null)[] = [...Array<null>(lead).fill(null), ...days];
  const cols = Math.ceil(cells.length / 7);
  const [active, setActive] = useState(cells.length - 1);
  const [shown, setShown] = useState<number | null>(null);
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  const move = (to: number) => {
    const clamped = Math.min(Math.max(to, lead), cells.length - 1);
    setActive(clamped);
    setShown(clamped);
    refs.current[clamped]?.focus();
  };
  const onKey = (e: KeyboardEvent, i: number) => {
    const delta: Record<string, number> = {
      ArrowUp: -1,
      ArrowDown: 1,
      ArrowLeft: -7,
      ArrowRight: 7,
    };
    if (e.key in delta) {
      e.preventDefault();
      move(i + delta[e.key]);
    } else if (e.key === 'Home') {
      e.preventDefault();
      move(lead);
    } else if (e.key === 'End') {
      e.preventDefault();
      move(cells.length - 1);
    }
  };

  const months = Array.from({ length: cols }, (_, c) => {
    const first = cells.slice(c * 7, c * 7 + 7).find((x): x is DailyTotal => x !== null);
    if (!first) return null;
    const prev =
      c > 0 ? cells.slice((c - 1) * 7, c * 7).find((x): x is DailyTotal => x !== null) : null;
    const m = fmtDay(first.day, 'MMM');
    return !prev || fmtDay(prev.day, 'MMM') !== m ? m : null;
  });

  const total = days.reduce((s, d) => s + d.expense_minor, 0);
  const busiest = days.reduce((a, b) => (b.expense_minor > a.expense_minor ? b : a), days[0]);
  const summary =
    total > 0
      ? `${rupees(total)} spent over ${days.length} days. Busiest: ${fmtDay(busiest.day, 'EEE d MMM')} (${rupees(busiest.expense_minor)}).`
      : `Nothing spent over these ${days.length} days.`;
  const shownDay = shown !== null ? cells[shown] : null;

  return (
    <div className="flex flex-col gap-3">
      <div className="overflow-x-auto pb-1">
        <div className="inline-grid grid-cols-[auto_1fr] gap-x-2">
          <span />
          <div
            className="grid gap-[3px]"
            style={{ gridTemplateColumns: `repeat(${cols}, 14px)` }}
            aria-hidden
          >
            {months.map((m, c) => (
              <span
                key={c}
                className="h-4 overflow-visible whitespace-nowrap text-caption text-ink-muted"
              >
                {m}
              </span>
            ))}
          </div>
          <div className="grid grid-rows-7 gap-[3px] text-caption text-ink-muted" aria-hidden>
            {['Mon', '', 'Wed', '', 'Fri', '', ''].map((d, i) => (
              <span key={i} className="flex h-[14px] items-center leading-none">
                {d}
              </span>
            ))}
          </div>
          <div
            role="group"
            aria-label="Daily spending calendar. Arrow keys move between days."
            className="grid grid-flow-col grid-rows-7 gap-[3px]"
            style={{ gridTemplateColumns: `repeat(${cols}, 14px)` }}
            onPointerLeave={() => setShown(null)}
          >
            {cells.map((d, i) =>
              d ? (
                <button
                  key={d.day}
                  ref={(el) => {
                    refs.current[i] = el;
                  }}
                  type="button"
                  tabIndex={i === active ? 0 : -1}
                  aria-label={describeSpendDay(d)}
                  onClick={() => onSelectDay?.(d.day)}
                  onFocus={() => {
                    setActive(i);
                    setShown(i);
                  }}
                  onPointerEnter={() => setShown(i)}
                  onKeyDown={(e) => onKey(e, i)}
                  className={cn(
                    'size-[14px] rounded-[3px] focus-visible:outline-offset-1',
                    LEVEL_CLASS[level(d.expense_minor)],
                    level(d.expense_minor) === 0 && 'shadow-[inset_0_0_0_1px_var(--hairline)]',
                    shown === i && 'ring-2 ring-ink ring-offset-1 ring-offset-surface',
                  )}
                />
              ) : (
                <span key={`pad-${i}`} aria-hidden />
              ),
            )}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <p className="num min-h-5 text-body-sm text-ink" aria-live="polite">
          {shownDay ? describeSpendDay(shownDay) : summary}
        </p>
        <div className="flex items-center gap-1.5 text-caption text-ink-muted" aria-hidden>
          Less
          {LEVEL_CLASS.map((c, i) => (
            <span
              key={c}
              className={cn(
                'size-3 rounded-[3px]',
                c,
                i === 0 && 'shadow-[inset_0_0_0_1px_var(--hairline)]',
              )}
            />
          ))}
          More
        </div>
      </div>
    </div>
  );
}

interface HeatCalendarProps extends Loadable<DailyTotal[]> {
  onSelectDay?: (day: string) => void;
}

/** Spending intensity per day (user's timezone, from /analytics/daily). Click a day to filter. */
export function HeatCalendar({ onSelectDay, ...state }: HeatCalendarProps) {
  return (
    <Panel title="Spending calendar" description="Darker days had more spending.">
      <LoadState
        state={state}
        errorTitle="Daily totals could not be loaded"
        skeleton={<Skeleton className="h-[150px] w-full max-w-[280px] rounded-sm" />}
        isEmpty={(d) => d.length === 0 || d.every((x) => x.transaction_count === 0)}
        empty={
          <EmptyState
            illustration="calendar"
            title="No spending in this period"
            body="Days with transactions will fill in here."
          />
        }
      >
        {(days) => (
          <Calendar key={`${days[0].day}-${days.length}`} days={days} onSelectDay={onSelectDay} />
        )}
      </LoadState>
    </Panel>
  );
}
