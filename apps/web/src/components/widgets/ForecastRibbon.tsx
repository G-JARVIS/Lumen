import { scaleLinear, scaleTime } from 'd3-scale';
import { area, curveMonotoneX, line } from 'd3-shape';
import { Info, Loader, RefreshCw } from 'lucide-react';
import { useId, useMemo, useState, type KeyboardEvent, type PointerEvent } from 'react';

import type { components } from '../../lib/api/schema';
import { fmtDay, parseDay } from '../../lib/format';
import { formatMoney, formatMoneyCompact } from '../../lib/money';
import { useElementSize } from '../../lib/useElementWidth';
import { ChartReveal } from '../../motion';
import { EmptyState } from '../layout/states';
import { Chip } from '../ui/chip';
import { Hint } from '../ui/overlays';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';

type Forecast = components['schemas']['MlForecastResponse'];
type DailyTotal = components['schemas']['DailyTotalsItemResponse'];

type Day =
  | { kind: 'actual'; date: Date; spent: number }
  | { kind: 'forecast'; date: Date; p10: number; p50: number; p90: number };

const MIN_H = 240;
const M = { top: 16, right: 12, bottom: 28, left: 52 };
const rupees = (m: number) => formatMoney(m, { paise: 'never' });

/** Plain-language readout for one day (never "will": forecasts are likely ranges). */
export function describeDay(d: Day): string {
  const day = fmtDay(d.date, 'EEE d MMM');
  return d.kind === 'actual'
    ? `${day}: you spent ${rupees(d.spent)}`
    : `${day}: likely ${rupees(d.p10)}–${rupees(d.p90)}`;
}

const fmtComputed = (iso: string) => fmtDay(new Date(iso), 'd MMM, HH:mm');

/** What the panel says about where the numbers come from (ADR-0015). Null when nothing to flag. */
export function forecastState(
  f: Forecast,
): { label: string; hint: string; tone: 'info' | 'neutral'; busy: boolean } | null {
  if (f.status === 'computing') {
    return {
      label: 'Computing',
      tone: 'info',
      busy: true,
      hint: 'A quick estimate from your 28-day average while the full forecast is computed. This updates on its own.',
    };
  }
  if (f.status === 'stale') {
    return {
      label: 'Updating',
      tone: 'neutral',
      busy: true,
      hint: `Showing the forecast from ${fmtComputed(f.computed_at)}. A newer one with your latest changes is on its way.`,
    };
  }
  if (f.low_data_confidence) {
    return {
      label: 'Limited data',
      tone: 'info',
      busy: false,
      hint: `Based on ${f.history_days} days of history. Ranges are wider until there is more. Updated ${fmtComputed(f.computed_at)}.`,
    };
  }
  return null;
}

export function forecastHeadline(f: Forecast): string {
  return `Next ${f.horizon} days: likely ${rupees(f.total_p10_minor)}–${rupees(f.total_p90_minor)} in total`;
}

function Chart({ forecast, actuals }: { forecast: Forecast; actuals: DailyTotal[] }) {
  const [ref, { width, height }] = useElementSize<HTMLDivElement>();
  const H = Math.max(height, MIN_H);
  const [active, setActive] = useState<number | null>(null);
  const gradId = `aurora-${useId().replace(/[^a-zA-Z0-9-]/g, '')}`;

  const days: Day[] = useMemo(() => {
    const firstFc = forecast.daily.length ? parseDay(forecast.daily[0].day) : null;
    return [
      ...actuals
        .map((a) => ({ kind: 'actual' as const, date: parseDay(a.day), spent: a.expense_minor }))
        .filter((a) => !firstFc || a.date < firstFc),
      ...forecast.daily.map((d) => ({
        kind: 'forecast' as const,
        date: parseDay(d.day),
        p10: d.p10_minor,
        p50: d.p50_minor,
        p90: d.p90_minor,
      })),
    ];
  }, [forecast, actuals]);

  const innerW = Math.max(width - M.left - M.right, 0);
  const innerH = H - M.top - M.bottom;
  const x = scaleTime()
    .domain([days[0].date, days[days.length - 1].date])
    .range([0, innerW]);
  const yMax = Math.max(...days.map((d) => (d.kind === 'actual' ? d.spent : d.p90)), 1);
  const y = scaleLinear().domain([0, yMax]).nice(3).range([innerH, 0]);

  const actual = days.filter((d): d is Extract<Day, { kind: 'actual' }> => d.kind === 'actual');
  const fc = days.filter((d): d is Extract<Day, { kind: 'forecast' }> => d.kind === 'forecast');
  const actualPath = line<(typeof actual)[number]>()
    .x((d) => x(d.date))
    .y((d) => y(d.spent))
    .curve(curveMonotoneX)(actual);
  const band = area<(typeof fc)[number]>()
    .x((d) => x(d.date))
    .y0((d) => y(d.p10))
    .y1((d) => y(d.p90))
    .curve(curveMonotoneX)(fc);
  const edge = (key: 'p10' | 'p50' | 'p90') =>
    line<(typeof fc)[number]>()
      .x((d) => x(d.date))
      .y((d) => y(d[key]))
      .curve(curveMonotoneX)(fc) ?? '';
  const todayX = fc.length && actual.length ? x(actual[actual.length - 1].date) : null;

  const nearest = (px: number) => {
    let best = 0;
    for (let i = 1; i < days.length; i++) {
      if (Math.abs(x(days[i].date) - px) < Math.abs(x(days[best].date) - px)) best = i;
    }
    return best;
  };
  const onPointer = (e: PointerEvent<SVGRectElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    setActive(nearest(e.clientX - rect.left));
  };
  const onKey = (e: KeyboardEvent) => {
    const cur = active ?? (todayX !== null ? actual.length - 1 : 0);
    const next =
      e.key === 'ArrowRight'
        ? cur + 1
        : e.key === 'ArrowLeft'
          ? cur - 1
          : e.key === 'Home'
            ? 0
            : e.key === 'End'
              ? days.length - 1
              : null;
    if (next === null) return;
    e.preventDefault();
    setActive(Math.min(Math.max(next, 0), days.length - 1));
  };

  const sel = active !== null ? days[active] : null;
  const valueText = sel ? describeDay(sel) : forecastHeadline(forecast);
  const readout = sel
    ? valueText
    : `Central estimate ${rupees(forecast.total_p50_minor)}. Point at the chart or use ←/→ for each day.`;

  return (
    <div className="flex flex-1 flex-col gap-3">
      <div
        ref={ref}
        role="slider"
        tabIndex={0}
        aria-label="Daily spending, recent and forecast. Use arrow keys to move between days."
        aria-valuemin={0}
        aria-valuemax={days.length - 1}
        aria-valuenow={active ?? Math.max(actual.length - 1, 0)}
        aria-valuetext={valueText}
        onKeyDown={onKey}
        onBlur={() => setActive(null)}
        className="relative min-h-[240px] flex-1 rounded-sm"
      >
        <ChartReveal points={days.length} className="absolute inset-0">
          <svg width={width} height={H} className="block overflow-visible" aria-hidden>
            <defs>
              <linearGradient id={gradId} x1="0" x2="1" y1="0" y2="0">
                <stop offset="0%" stopColor="var(--ai-violet)" />
                <stop offset="100%" stopColor="var(--ai-cyan)" />
              </linearGradient>
            </defs>
            {innerW > 0 ? (
              <g transform={`translate(${M.left},${M.top})`}>
                {y.ticks(3).map((t) => (
                  <g key={t} transform={`translate(0,${y(t)})`}>
                    <line x2={innerW} className="stroke-hairline" />
                    <text
                      x={-10}
                      dy="0.32em"
                      textAnchor="end"
                      className="num fill-ink-muted text-caption"
                    >
                      {t === 0 ? '₹0' : formatMoneyCompact(Math.round(t))}
                    </text>
                  </g>
                ))}
                {x.ticks(Math.max(Math.floor(innerW / 110), 2)).map((t) => (
                  <text
                    key={t.toISOString()}
                    x={x(t)}
                    y={innerH + 20}
                    textAnchor="middle"
                    className="fill-ink-muted text-caption"
                  >
                    {fmtDay(t)}
                  </text>
                ))}

                {/* AI: likely range (band + ≥3:1 edges) and central estimate. */}
                <g data-ai="">
                  <path
                    d={band ?? ''}
                    fill={`url(#${gradId})`}
                    style={{ opacity: 'var(--aurora-band-opacity)' }}
                  />
                  <path d={edge('p10')} fill="none" strokeWidth={1} className="stroke-ai-cyan" />
                  <path d={edge('p90')} fill="none" strokeWidth={1} className="stroke-ai-cyan" />
                  <path
                    d={edge('p50')}
                    fill="none"
                    strokeWidth={2}
                    strokeDasharray="5 4"
                    strokeLinecap="round"
                    className="stroke-ai-mark"
                  />
                </g>
                <path
                  d={actualPath ?? ''}
                  fill="none"
                  strokeWidth={2}
                  strokeLinecap="round"
                  className="stroke-ink"
                />

                {todayX !== null ? (
                  <g transform={`translate(${todayX},0)`}>
                    <line y1={0} y2={innerH} className="stroke-border-strong" strokeWidth={1} />
                    <text y={-4} textAnchor="middle" className="fill-ink-muted text-caption">
                      Today
                    </text>
                  </g>
                ) : null}

                {sel ? (
                  <g transform={`translate(${x(sel.date)},0)`} className="pointer-events-none">
                    <line y1={0} y2={innerH} className="stroke-ink-muted" strokeWidth={1} />
                    {sel.kind === 'actual' ? (
                      <circle
                        cy={y(sel.spent)}
                        r={4}
                        strokeWidth={2}
                        className="fill-surface stroke-ink"
                      />
                    ) : (
                      <>
                        <circle
                          cy={y(sel.p50)}
                          r={4}
                          strokeWidth={2}
                          className="fill-surface stroke-ai-mark"
                        />
                        <circle cy={y(sel.p10)} r={2.5} className="fill-ai-cyan" />
                        <circle cy={y(sel.p90)} r={2.5} className="fill-ai-cyan" />
                      </>
                    )}
                  </g>
                ) : null}

                <rect
                  width={innerW}
                  height={innerH}
                  fill="transparent"
                  onPointerMove={onPointer}
                  onPointerDown={onPointer}
                  onPointerLeave={() => setActive(null)}
                  className="touch-pan-y"
                />
              </g>
            ) : null}
          </svg>
        </ChartReveal>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <p className="num text-body-sm text-ink" aria-hidden>
          {readout}
        </p>
        <ul className="flex items-center gap-4 text-caption text-ink-muted" aria-hidden>
          <li className="flex items-center gap-1.5">
            <span className="h-0.5 w-4 rounded-full bg-ink" /> Spent
          </li>
          <li className="flex items-center gap-1.5">
            <span className="h-0 w-4 border-t-2 border-dashed border-ai-mark" /> Likely
          </li>
          <li className="flex items-center gap-1.5">
            <span className="aurora-fill h-2.5 w-4 rounded-xs opacity-40" /> Range
          </li>
        </ul>
      </div>
    </div>
  );
}

interface ForecastRibbonProps extends Loadable<Forecast> {
  /** Recent daily totals from /analytics/daily, drawn as the solid "spent" line. */
  actuals?: DailyTotal[];
}

/** Dashboard hero: recent daily spending, then the model's likely range for the coming days. */
function StateChip({ label, hint, tone, busy }: NonNullable<ReturnType<typeof forecastState>>) {
  const Icon = !busy ? Info : label === 'Computing' ? Loader : RefreshCw;
  return (
    <Hint content={hint}>
      <span tabIndex={0} className="rounded-full" aria-label={`${label}. ${hint}`}>
        <Chip tone={tone}>
          <Icon
            aria-hidden
            className={busy ? 'animate-spin motion-reduce:animate-none' : undefined}
          />
          {label}
        </Chip>
      </span>
    </Hint>
  );
}

export function ForecastRibbon({ actuals = [], ...load }: ForecastRibbonProps) {
  const f = load.data;
  const state = f ? forecastState(f) : null;
  return (
    <Panel
      ai
      bodyClassName="flex flex-col"
      title="Spending forecast"
      description={
        f?.daily.length ? (
          <span className="num">{forecastHeadline(f)}</span>
        ) : (
          'What the coming days are likely to cost.'
        )
      }
      action={state ? <StateChip {...state} /> : null}
    >
      <LoadState
        state={load}
        errorTitle="The forecast could not be loaded"
        skeleton={<Skeleton className="h-[272px] w-full flex-1 rounded-sm" />}
        isEmpty={(d) => d.daily.length === 0}
        empty={
          <EmptyState
            illustration="chart"
            title="Not enough history yet"
            body="After a couple of weeks of spending, Lumen can estimate the days ahead."
          />
        }
      >
        {(data) => (
          <>
            <Chart forecast={data} actuals={actuals} />
            <p className="sr-only">
              {forecastHeadline(data)}. Central estimate {rupees(data.total_p50_minor)}.
              {data.status === 'computing'
                ? ' A quick estimate while the full forecast is computed.'
                : data.status === 'stale'
                  ? ` From ${fmtComputed(data.computed_at)}; an update is on its way.`
                  : data.low_data_confidence
                    ? ' Based on limited history.'
                    : ''}
            </p>
          </>
        )}
      </LoadState>
    </Panel>
  );
}
