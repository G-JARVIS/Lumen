import { useState } from 'react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipContentProps,
} from 'recharts';
import type { NameType, ValueType } from 'recharts/types/component/DefaultTooltipContent';

import { fmtDay } from '../../lib/format';
import { formatMoney, formatMoneyCompact } from '../../lib/money';
import { useWalletHistory, type Wallet } from '../../lib/queries';
import { balanceFigure } from '../../lib/wallets';
import { ChartReveal } from '../../motion';
import { EmptyState } from '../layout/states';
import { LoadState, Panel, Skeleton, fromQuery } from '../ui/panel';
import { SegmentedControl } from '../ui/segmented';

interface Point {
  day: string;
  /** What is plotted: the balance, or the amount owed for a credit card. */
  value: number;
  balance: number;
}

const RANGES = [
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
  { value: '365', label: '1 year' },
] as const;
type Range = (typeof RANGES)[number]['value'];

const axisMoney = (v: number) => (v === 0 ? '₹0' : formatMoneyCompact(Math.round(v)));

function HistoryTooltip({
  active,
  payload,
  type,
}: TooltipContentProps<ValueType, NameType> & { type: Wallet['type'] }) {
  const row = payload?.[0]?.payload as Point | undefined;
  if (!active || !row) return null;
  const f = balanceFigure(type, row.balance);
  return (
    <div className="rounded-sm border border-hairline bg-surface px-3 py-2 text-caption shadow-overlay">
      <p className="font-semibold text-ink">{fmtDay(row.day, 'd MMM yyyy')}</p>
      <p className="num text-ink-muted">
        {f.label} <span className="text-ink">{formatMoney(f.minor)}</span>
      </p>
    </div>
  );
}

function Chart({ points, wallet: w }: { points: Point[]; wallet: Wallet }) {
  const belowZero = points.some((p) => p.value < 0);
  const limit = w.type === 'credit_card' ? w.credit_limit_minor : null;
  // The limit is drawn only once the amount owed gets near it; far away it would flatten the line.
  const nearLimit = limit !== null && Math.max(...points.map((p) => p.value)) >= limit * 0.6;
  return (
    <ChartReveal points={points.length}>
      <div className="h-[240px] w-full" aria-hidden>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart
            data={points}
            margin={{ top: 12, right: 12, bottom: 0, left: 0 }}
            accessibilityLayer={false}
          >
            <CartesianGrid vertical={false} stroke="var(--hairline)" />
            <XAxis
              dataKey="day"
              tickFormatter={(d: string) => fmtDay(d, points.length > 120 ? 'MMM' : 'd MMM')}
              minTickGap={48}
              tickLine={false}
              axisLine={{ stroke: 'var(--hairline)' }}
              tick={{ fill: 'var(--ink-muted)', fontSize: 12 }}
            />
            <YAxis
              width={60}
              domain={[(min: number) => Math.min(min, 0), 'auto']}
              tickFormatter={axisMoney}
              tickLine={false}
              axisLine={false}
              tick={{ fill: 'var(--ink-muted)', fontSize: 12 }}
              tickCount={5}
            />
            {belowZero ? <ReferenceLine y={0} stroke="var(--border-strong)" /> : null}
            {nearLimit && limit !== null ? (
              <ReferenceLine
                y={limit}
                ifOverflow="extendDomain"
                stroke="var(--border-strong)"
                strokeDasharray="4 4"
                label={{
                  value: `Limit ${axisMoney(limit)}`,
                  position: 'insideBottomRight',
                  fill: 'var(--ink-muted)',
                  fontSize: 12,
                }}
              />
            ) : null}
            <Tooltip
              content={(props: TooltipContentProps<ValueType, NameType>) => (
                <HistoryTooltip {...props} type={w.type} />
              )}
              cursor={{ stroke: 'var(--border-strong)' }}
              isAnimationActive={false}
            />
            <Line
              dataKey="value"
              type="linear"
              stroke="var(--info-mark)"
              strokeWidth={2}
              dot={false}
              activeDot={{
                r: 4,
                fill: 'var(--surface)',
                stroke: 'var(--info-mark)',
                strokeWidth: 2,
              }}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </ChartReveal>
  );
}

const extreme = (points: Point[], better: (a: number, b: number) => boolean) =>
  points.reduce((best, p) => (better(p.value, best.value) ? p : best));

/** The same figures in words: start, end, lowest and highest. Visible, and the chart's text form. */
function Summary({ points, type }: { points: Point[]; type: Wallet['type'] }) {
  const items = [
    { label: 'Start', p: points[0] },
    { label: 'Lowest', p: extreme(points, (a, b) => a < b) },
    { label: 'Highest', p: extreme(points, (a, b) => a > b) },
    { label: 'Now', p: points[points.length - 1] },
  ];
  return (
    <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 border-t border-hairline pt-4 sm:grid-cols-4">
      {items.map(({ label, p }) => (
        <div key={label}>
          <dt className="text-caption text-ink-muted">
            {label}, {fmtDay(p.day)}
          </dt>
          <dd className="num text-body-sm font-medium text-ink">
            {formatMoney(balanceFigure(type, p.balance).minor)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** Every Nth day so a year stays readable as a table; the newest day is always included. */
function HistoryTable({ points, type }: { points: Point[]; type: Wallet['type'] }) {
  const step = points.length > 120 ? 30 : points.length > 45 ? 7 : 1;
  const rows = points.filter((_, i) => (points.length - 1 - i) % step === 0).reverse();
  const every = step === 30 ? 'every 30 days' : step === 7 ? 'every week' : 'every day';
  return (
    <div className="max-h-[320px] overflow-y-auto">
      <table className="w-full text-body-sm">
        <caption className="pb-2 text-left text-caption text-ink-muted">
          End-of-day balance, {every}, newest first
        </caption>
        <thead>
          <tr className="border-b border-hairline text-caption text-ink-muted">
            <th scope="col" className="py-2 text-left font-medium">
              Day
            </th>
            <th scope="col" className="py-2 text-right font-medium">
              {type === 'credit_card' ? 'Outstanding' : 'Balance'}
            </th>
          </tr>
        </thead>
        <tbody className="num">
          {rows.map((p) => (
            <tr key={p.day} className="border-b border-hairline last:border-0">
              <th scope="row" className="py-2 text-left font-normal">
                {fmtDay(p.day, 'd MMM yyyy')}
              </th>
              <td className="py-2 text-right">{formatMoney(p.value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A wallet's end-of-day balance over time, as a line or a table. */
export function BalanceHistory({ wallet: w }: { wallet: Wallet }) {
  const [range, setRange] = useState<Range>('90');
  const [view, setView] = useState<'chart' | 'table'>('chart');
  const history = useWalletHistory(w.id, Number(range));
  const card = w.type === 'credit_card';
  const points = history.data?.points.map((p): Point => ({
    day: p.day,
    balance: p.balance_minor,
    value: card ? -p.balance_minor || 0 : p.balance_minor,
  }));
  return (
    <Panel
      title={card ? 'Outstanding over time' : 'Balance over time'}
      description="At the end of each day"
      action={
        <div className="flex flex-wrap gap-2">
          <SegmentedControl<Range>
            aria-label="Period"
            value={range}
            onValueChange={setRange}
            options={RANGES}
          />
          <SegmentedControl
            aria-label="View"
            value={view}
            onValueChange={setView}
            options={[
              { value: 'chart', label: 'Chart' },
              { value: 'table', label: 'Table' },
            ]}
          />
        </div>
      }
    >
      <LoadState
        state={{ ...fromQuery(history), data: points }}
        errorTitle="The balance history could not be loaded"
        skeleton={<Skeleton className="h-[240px] w-full rounded-sm" />}
        isEmpty={(d) => d.length < 2}
        empty={
          <EmptyState
            illustration="chart"
            title="No history yet"
            body="The line starts with this wallet's first transactions."
          />
        }
      >
        {(d) => (
          <>
            {view === 'table' ? (
              <HistoryTable points={d} type={w.type} />
            ) : (
              <Chart points={d} wallet={w} />
            )}
            <Summary points={d} type={w.type} />
          </>
        )}
      </LoadState>
    </Panel>
  );
}
