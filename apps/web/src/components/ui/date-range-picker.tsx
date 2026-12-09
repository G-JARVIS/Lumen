import {
  differenceInCalendarDays,
  endOfMonth,
  format,
  isSameDay,
  startOfMonth,
  subDays,
  subMonths,
} from 'date-fns';
import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react';
import { useState } from 'react';
import { DayPicker, type DateRange as PickerRange } from 'react-day-picker';

import { cn } from '../../lib/cn';
import { useIsMobile } from '../../lib/useMediaQuery';
import { Button } from './button';
import { PopoverContent, PopoverRoot, PopoverTrigger } from './overlays';

/** A whole-day range in the user's local calendar (inclusive). */
export interface DayRange {
  from: Date;
  to: Date;
}

/** The API's `start_date`/`end_date` query strings (yyyy-MM-dd, inclusive). */
export const toApiRange = (r: DayRange) => ({
  start_date: format(r.from, 'yyyy-MM-dd'),
  end_date: format(r.to, 'yyyy-MM-dd'),
});

export function formatDayRange(r: DayRange): string {
  if (isSameDay(r.from, r.to)) return format(r.from, 'd MMM yyyy');
  const sameYear = r.from.getFullYear() === r.to.getFullYear();
  return `${format(r.from, sameYear ? 'd MMM' : 'd MMM yyyy')} – ${format(r.to, 'd MMM yyyy')}`;
}

export function rangePresets(today: Date) {
  const lastMonth = subMonths(today, 1);
  return [
    { id: 'this-month', label: 'This month', range: { from: startOfMonth(today), to: today } },
    {
      id: 'last-month',
      label: 'Last month',
      range: { from: startOfMonth(lastMonth), to: endOfMonth(lastMonth) },
    },
    { id: '30d', label: 'Last 30 days', range: { from: subDays(today, 29), to: today } },
    { id: '90d', label: 'Last 90 days', range: { from: subDays(today, 89), to: today } },
  ] as const;
}

const sameRange = (a: DayRange, b: DayRange) => isSameDay(a.from, b.from) && isSameDay(a.to, b.to);

interface DateRangePickerProps {
  value: DayRange;
  onValueChange: (range: DayRange) => void;
  /** Injected for deterministic rendering; defaults to now. Future days are disabled. */
  today?: Date;
  /** Longest selectable span in days (the API caps some ranges). */
  maxDays?: number;
  className?: string;
}

/** Presets + a two-month calendar (one on phones). Applies when both ends are chosen. */
export function DateRangePicker({
  value,
  onValueChange,
  today = new Date(),
  maxDays,
  className,
}: DateRangePickerProps) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<PickerRange | undefined>(value);
  const mobile = useIsMobile();
  const presets = rangePresets(today);
  const active = presets.find((p) => sameRange(p.range, value));
  const tooLong =
    maxDays !== undefined && draft?.from && draft.to
      ? differenceInCalendarDays(draft.to, draft.from) + 1 > maxDays
      : false;

  const apply = (r: DayRange) => {
    onValueChange(r);
    setOpen(false);
  };

  return (
    <PopoverRoot
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (o) setDraft(value);
      }}
    >
      <PopoverTrigger asChild>
        <Button variant="secondary" className={cn('justify-start', className)}>
          <CalendarDays aria-hidden />
          <span className="num">{active ? active.label : formatDayRange(value)}</span>
          <span className="sr-only">, change date range</span>
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-auto max-w-[calc(100vw-24px)] p-0">
        <div className="flex flex-col sm:flex-row">
          <ul
            aria-label="Quick ranges"
            className="flex gap-1 overflow-x-auto border-b border-hairline p-2 sm:w-40 sm:flex-col sm:border-r sm:border-b-0"
          >
            {presets.map((p) => (
              <li key={p.id}>
                <button
                  type="button"
                  aria-pressed={active?.id === p.id}
                  onClick={() => apply(p.range)}
                  className={cn(
                    'h-8 w-full whitespace-nowrap rounded-xs px-2.5 text-left text-body-sm',
                    active?.id === p.id
                      ? 'bg-accent-soft font-medium text-accent-text'
                      : 'text-ink hover:bg-surface-2',
                  )}
                >
                  {p.label}
                </button>
              </li>
            ))}
          </ul>
          <div className="p-3">
            <DayPicker
              mode="range"
              selected={draft}
              onSelect={setDraft}
              numberOfMonths={mobile ? 1 : 2}
              defaultMonth={subMonths(value.to, mobile ? 0 : 1)}
              weekStartsOn={1}
              disabled={{ after: today }}
              endMonth={today}
              showOutsideDays={false}
              components={{
                Chevron: ({ orientation }) =>
                  orientation === 'left' ? (
                    <ChevronLeft className="size-4" aria-hidden />
                  ) : (
                    <ChevronRight className="size-4" aria-hidden />
                  ),
              }}
              classNames={{
                root: 'relative',
                months: 'flex flex-col gap-4 sm:flex-row sm:gap-6',
                month: 'flex flex-col gap-2',
                month_caption: 'flex h-8 items-center justify-center text-body-sm font-semibold',
                nav: 'absolute inset-x-0 top-0 flex h-8 items-center justify-between',
                button_previous:
                  'z-10 inline-flex size-8 items-center justify-center rounded-xs text-ink-muted hover:bg-surface-2 disabled:opacity-40',
                button_next:
                  'z-10 inline-flex size-8 items-center justify-center rounded-xs text-ink-muted hover:bg-surface-2 disabled:opacity-40',
                month_grid: 'border-collapse',
                weekdays: '',
                weekday: 'size-9 text-caption font-medium text-ink-muted',
                week: '',
                day: 'size-9 p-0 text-center text-body-sm',
                day_button:
                  'num inline-flex size-9 items-center justify-center rounded-xs hover:bg-surface-2 focus-visible:outline-offset-0',
                today: 'font-semibold underline decoration-accent-mark underline-offset-4',
                outside: 'text-ink-muted',
                disabled: 'pointer-events-none opacity-35',
                // Outside-month days are hidden but still carry range modifiers; keep them blank.
                hidden: 'invisible',
                selected: '',
                range_start:
                  '[&>button]:bg-accent [&>button]:text-on-accent rounded-l-xs bg-accent-soft',
                range_end:
                  '[&>button]:bg-accent [&>button]:text-on-accent rounded-r-xs bg-accent-soft',
                range_middle:
                  'bg-accent-soft [&>button]:rounded-none [&>button]:hover:bg-accent-soft',
              }}
            />
            <div className="mt-3 flex items-center justify-between gap-3 border-t border-hairline pt-3">
              <p className="num text-caption text-ink-muted" aria-live="polite">
                {tooLong
                  ? `Choose at most ${maxDays} days.`
                  : draft?.from && draft.to
                    ? formatDayRange({ from: draft.from, to: draft.to })
                    : draft?.from
                      ? 'Choose an end date'
                      : 'Choose a start date'}
              </p>
              <Button
                size="sm"
                variant="primary"
                disabled={!draft?.from || !draft.to || tooLong}
                onClick={() => draft?.from && draft.to && apply({ from: draft.from, to: draft.to })}
              >
                Apply
              </Button>
            </div>
          </div>
        </div>
      </PopoverContent>
    </PopoverRoot>
  );
}
