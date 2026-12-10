import { useState } from 'react';
import { Pie, PieChart, Sector } from 'recharts';

import type { components } from '../../lib/api/schema';
import { cn } from '../../lib/cn';
import { formatMoney } from '../../lib/money';
import { ChartReveal } from '../../motion';
import { EmptyState } from '../layout/states';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';

type Item = components['schemas']['CategoryBreakdownItemResponse'];
export interface Slice {
  key: string;
  name: string;
  amount_minor: number;
  /** Share of the total in whole-percent tenths, for display only. */
  share: number;
}

/** Top N categories plus "Other" (integer sum of the rest), shares computed from integer paise. */
export function toSlices(items: readonly Item[], top = 5): Slice[] {
  const sorted = [...items]
    .filter((i) => i.total_amount_minor > 0)
    .sort((a, b) => b.total_amount_minor - a.total_amount_minor);
  const total = sorted.reduce((s, i) => s + i.total_amount_minor, 0);
  if (total === 0) return [];
  const head = sorted.slice(0, top);
  const rest = sorted.slice(top).reduce((s, i) => s + i.total_amount_minor, 0);
  const slices = head.map((i) => ({
    key: i.category_id ?? `name:${i.category_name}`,
    name: i.category_name,
    amount_minor: i.total_amount_minor,
  }));
  if (rest > 0) slices.push({ key: 'other', name: 'Other', amount_minor: rest });
  return slices.map((s) => ({ ...s, share: Math.round((s.amount_minor * 1000) / total) / 10 }));
}

const rupees = (m: number) => formatMoney(m, { paise: 'never' });

function Donut({ slices, onSelect }: { slices: Slice[]; onSelect?: (s: Slice) => void }) {
  const [active, setActive] = useState<number | null>(null);
  const total = slices.reduce((s, x) => s + x.amount_minor, 0);
  const cur = active !== null ? slices[active] : null;

  return (
    <div className="flex flex-col items-center gap-6 sm:flex-row sm:items-start">
      <ChartReveal points={slices.length} className="relative size-[184px] shrink-0">
        <PieChart width={184} height={184} accessibilityLayer={false} aria-hidden>
          <Pie
            data={slices}
            dataKey="amount_minor"
            nameKey="name"
            innerRadius={62}
            outerRadius={90}
            paddingAngle={1.2}
            cornerRadius={3}
            startAngle={90}
            endAngle={-270}
            stroke="var(--surface)"
            strokeWidth={2}
            isAnimationActive={false}
            // The chart is aria-hidden (the table below is the accessible view); Recharts would
            // otherwise make the sectors focusable (rootTabIndex defaults to 0).
            rootTabIndex={-1}
            onMouseEnter={(_, i) => setActive(i)}
            onMouseLeave={() => setActive(null)}
            shape={(props) => {
              // Recharts passes `key` inside the props object; React requires it as its own attribute.
              const { key, ...rest } = props as typeof props & { key?: string };
              return (
                <Sector
                  key={key}
                  {...rest}
                  fill="var(--expense-mark)"
                  fillOpacity={active === null ? 0.85 : active === props.index ? 1 : 0.28}
                  className="transition-[fill-opacity] duration-[var(--dur-fast)]"
                />
              );
            }}
          />
        </PieChart>
        <div
          className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center px-10 text-center"
          aria-hidden
        >
          <span className="max-w-full truncate text-caption text-ink-muted">
            {cur ? cur.name : 'Total'}
          </span>
          <span className="num text-body font-semibold text-ink">
            {rupees(cur ? cur.amount_minor : total)}
          </span>
          {cur ? <span className="num text-caption text-ink-muted">{cur.share}%</span> : null}
        </div>
      </ChartReveal>

      <table className="w-full text-body-sm">
        <caption className="sr-only">Spending by category</caption>
        <thead className="sr-only">
          <tr>
            <th>Category</th>
            <th>Amount</th>
            <th>Share</th>
          </tr>
        </thead>
        <tbody>
          {slices.map((s, i) => (
            <tr
              key={s.key}
              onPointerEnter={() => setActive(i)}
              onPointerLeave={() => setActive(null)}
              className={cn(
                'border-b border-hairline last:border-0',
                active === i && 'bg-surface-2',
              )}
            >
              <th scope="row" className="py-2 pr-3 text-left font-normal">
                {onSelect ? (
                  <button
                    type="button"
                    onClick={() => onSelect(s)}
                    onFocus={() => setActive(i)}
                    onBlur={() => setActive(null)}
                    className="flex items-center gap-2 rounded-xs text-left hover:underline"
                  >
                    <Swatch />
                    {s.name}
                  </button>
                ) : (
                  <span className="flex items-center gap-2">
                    <Swatch />
                    {s.name}
                  </span>
                )}
              </th>
              <td className="num py-2 text-right font-medium">{rupees(s.amount_minor)}</td>
              <td className="num w-14 py-2 text-right text-ink-muted">{s.share}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const Swatch = () => (
  <span aria-hidden className="size-2.5 shrink-0 rounded-full bg-expense-mark" />
);

interface CategoryDonutProps extends Loadable<Item[]> {
  onSelectCategory?: (slice: Slice) => void;
  title?: string;
}

/**
 * Where the money went, by category. One hue for every slice: identity comes from the table beside
 * it (always visible), and hovering or focusing a row emphasises its slice.
 */
export function CategoryDonut({
  onSelectCategory,
  title = 'Spending by category',
  ...state
}: CategoryDonutProps) {
  return (
    <Panel title={title}>
      <LoadState
        state={state}
        errorTitle="The category breakdown could not be loaded"
        skeleton={
          <div className="flex items-center gap-6">
            <Skeleton className="size-[184px] rounded-full" />
            <div className="flex flex-1 flex-col gap-3">
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-2/3" />
            </div>
          </div>
        }
        isEmpty={(d) => toSlices(d).length === 0}
        empty={
          <EmptyState
            illustration="chart"
            title="No spending in this period"
            body="Categorised expenses will appear here."
          />
        }
      >
        {(items) => <Donut slices={toSlices(items)} onSelect={onSelectCategory} />}
      </LoadState>
    </Panel>
  );
}
