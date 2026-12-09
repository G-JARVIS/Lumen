import { format, parse } from 'date-fns';
import { useState } from 'react';
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipContentProps,
} from 'recharts';
import type { NameType, ValueType } from 'recharts/types/component/DefaultTooltipContent';

import type { components } from '../../lib/api/schema';
import { formatMoney, formatMoneyCompact } from '../../lib/money';
import { ChartReveal } from '../../motion';
import { EmptyState } from '../layout/states';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';
import { SegmentedControl } from '../ui/segmented';

type Month = components['schemas']['MonthlyTrendItemResponse'];

const monthLabel = (m: string, pattern = 'MMM') => format(parse(m, 'yyyy-MM', new Date()), pattern);
const rupees = (m: number) => formatMoney(m, { paise: 'never' });

function TrendTooltip({ active, payload }: TooltipContentProps<ValueType, NameType>) {
  const row = payload?.[0]?.payload as Month | undefined;
  if (!active || !row) return null;
  return (
    <div className="rounded-sm border border-hairline bg-surface px-3 py-2 text-caption shadow-overlay">
      <p className="mb-1 font-semibold text-ink">{monthLabel(row.month, 'MMMM yyyy')}</p>
      <dl className="num grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5">
        <dt className="text-ink-muted">Spent</dt>
        <dd className="text-right text-ink">{rupees(row.expense_minor)}</dd>
        <dt className="text-ink-muted">Income</dt>
        <dd className="text-right text-ink">{rupees(row.income_minor)}</dd>
        <dt className="text-ink-muted">Saved</dt>
        <dd className="text-right text-ink">
          {formatMoney(row.net_savings_minor, { paise: 'never' })}
        </dd>
      </dl>
    </div>
  );
}

function Chart({ months }: { months: Month[] }) {
  return (
    <ChartReveal points={months.length * 2}>
      <div className="h-[240px] w-full" aria-hidden>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart
            data={months}
            margin={{ top: 8, right: 4, bottom: 0, left: 0 }}
            accessibilityLayer={false}
          >
            <CartesianGrid vertical={false} stroke="var(--hairline)" />
            <XAxis
              dataKey="month"
              tickFormatter={(m: string) => monthLabel(m)}
              tickLine={false}
              axisLine={{ stroke: 'var(--hairline)' }}
              tick={{ fill: 'var(--ink-muted)', fontSize: 12 }}
            />
            <YAxis
              width={56}
              tickFormatter={(v: number) => (v === 0 ? '₹0' : formatMoneyCompact(Math.round(v)))}
              tickLine={false}
              axisLine={false}
              tick={{ fill: 'var(--ink-muted)', fontSize: 12 }}
              tickCount={4}
            />
            <Tooltip
              content={TrendTooltip}
              cursor={{ fill: 'var(--surface-2)' }}
              isAnimationActive={false}
            />
            <Bar
              dataKey="expense_minor"
              name="Spent"
              fill="var(--expense-mark)"
              radius={[4, 4, 0, 0]}
              maxBarSize={28}
              isAnimationActive={false}
            />
            <Line
              dataKey="income_minor"
              name="Income"
              type="monotone"
              stroke="var(--ink)"
              strokeWidth={2}
              dot={{ r: 3.5, fill: 'var(--surface)', stroke: 'var(--ink)', strokeWidth: 2 }}
              activeDot={{ r: 5, fill: 'var(--surface)', stroke: 'var(--ink)', strokeWidth: 2 }}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </ChartReveal>
  );
}

function TrendTable({ months }: { months: Month[] }) {
  return (
    <table className="w-full text-body-sm">
      <caption className="sr-only">Income and spending by month</caption>
      <thead>
        <tr className="border-b border-hairline text-caption text-ink-muted">
          <th scope="col" className="py-2 text-left font-medium">
            Month
          </th>
          <th scope="col" className="py-2 text-right font-medium">
            Income
          </th>
          <th scope="col" className="py-2 text-right font-medium">
            Spent
          </th>
          <th scope="col" className="py-2 text-right font-medium">
            Saved
          </th>
        </tr>
      </thead>
      <tbody className="num">
        {months.map((m) => (
          <tr key={m.month} className="border-b border-hairline last:border-0">
            <th scope="row" className="py-2 text-left font-normal">
              {monthLabel(m.month, 'MMM yyyy')}
            </th>
            <td className="py-2 text-right">{rupees(m.income_minor)}</td>
            <td className="py-2 text-right">{rupees(m.expense_minor)}</td>
            <td className="py-2 text-right font-medium">
              {formatMoney(m.net_savings_minor, { paise: 'never', sign: 'always' })}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/**
 * Monthly spending (bars) against income (line). Different marks *and* lightness separate the two
 * series: moss vs terracotta fails protan colour-blind separation (ΔE 5.8), so income is drawn in ink.
 */
export function SpendingTrend(state: Loadable<Month[]>) {
  const [view, setView] = useState<'chart' | 'table'>('chart');
  return (
    <Panel
      title="Income and spending"
      description="By month"
      action={
        <SegmentedControl
          aria-label="View"
          value={view}
          onValueChange={setView}
          options={[
            { value: 'chart', label: 'Chart' },
            { value: 'table', label: 'Table' },
          ]}
        />
      }
    >
      <LoadState
        state={state}
        errorTitle="The monthly trend could not be loaded"
        skeleton={<Skeleton className="h-[240px] w-full rounded-sm" />}
        isEmpty={(d) => d.length === 0}
        empty={
          <EmptyState
            illustration="chart"
            title="No months to compare yet"
            body="A month of income and spending will start the trend."
          />
        }
      >
        {(months) =>
          view === 'table' ? (
            <TrendTable months={months} />
          ) : (
            <>
              <Chart months={months} />
              <ul className="mt-3 flex gap-5 text-caption text-ink-muted" aria-hidden>
                <li className="flex items-center gap-1.5">
                  <span className="size-2.5 rounded-[2px] bg-expense-mark" /> Spent
                </li>
                <li className="flex items-center gap-1.5">
                  <span className="relative h-0.5 w-4 rounded-full bg-ink">
                    <span className="absolute top-1/2 left-1/2 size-2 -translate-1/2 rounded-full border-2 border-ink bg-surface" />
                  </span>{' '}
                  Income
                </li>
              </ul>
              <p className="sr-only">
                {months
                  .map(
                    (m) =>
                      `${monthLabel(m.month, 'MMMM')}: income ${rupees(m.income_minor)}, spent ${rupees(m.expense_minor)}`,
                  )
                  .join('. ')}
              </p>
            </>
          )
        }
      </LoadState>
    </Panel>
  );
}
