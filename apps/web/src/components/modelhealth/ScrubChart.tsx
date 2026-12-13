import { useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react';

import { cn } from '../../lib/cn';
import { useElementWidth } from '../../lib/useElementWidth';
import { ChartReveal } from '../../motion';

const M = { top: 10, right: 14, bottom: 22, left: 38 };

export interface Plot {
  /** Plot area in pixels. */
  w: number;
  h: number;
  /** Pixel position of point `i`. */
  x: (i: number) => number;
  active: number | null;
}

export interface ScrubPanel {
  key: string;
  title?: ReactNode;
  note?: ReactNode;
  draw: (plot: Plot) => ReactNode;
}

interface ScrubChartProps {
  /** Accessible name of the chart. */
  label: string;
  /** Position of every point along the shared x axis, 0 to 1, ascending. */
  at: readonly number[];
  ticks: ReadonlyArray<{ at: number; text: string }>;
  /** One plot, or several small ones over the same x axis. */
  panels: readonly ScrubPanel[];
  /** The values at point `i` in words. */
  describe: (i: number) => string;
  /** Shown under the chart while no point is selected. */
  hint: ReactNode;
  height?: number;
  className?: string;
}

/**
 * Small-multiple chart frame: one tab stop for all panels, ←/→/Home/End or the pointer picks a
 * point, and the readout below says its values in every panel. Panels share the x axis, so one
 * hue is enough: position and title tell the series apart, never colour.
 */
export function ScrubChart({
  label,
  at,
  ticks,
  panels,
  describe,
  hint,
  height = 120,
  className,
}: ScrubChartProps) {
  const [picked, setPicked] = useState<number | null>(null);
  const last = at.length - 1;
  const active = picked === null ? null : Math.min(picked, last);

  const onKey = (e: KeyboardEvent) => {
    const now = active ?? last + 1;
    const next = { ArrowRight: now + 1, ArrowLeft: now - 1, Home: 0, End: last }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    setPicked(Math.min(Math.max(next, 0), last));
  };

  return (
    <div>
      <div
        role="slider"
        tabIndex={0}
        aria-label={`${label}. Use the arrow keys to move between points.`}
        aria-valuemin={0}
        aria-valuemax={last}
        aria-valuenow={active ?? last}
        aria-valuetext={describe(active ?? last)}
        onKeyDown={onKey}
        onBlur={() => setPicked(null)}
        onPointerLeave={() => setPicked(null)}
        className={cn('grid gap-x-6 gap-y-4 rounded-sm', className)}
      >
        {panels.map((p) => (
          <div key={p.key} className="min-w-0">
            {p.title ? (
              <p className="flex flex-wrap items-baseline justify-between gap-x-3 text-body-sm">
                <span className="font-medium text-ink">{p.title}</span>
                {p.note ? <span className="num text-caption text-ink-muted">{p.note}</span> : null}
              </p>
            ) : null}
            <ChartReveal points={at.length}>
              <PlotArea
                at={at}
                ticks={ticks}
                height={height}
                active={active}
                onPick={setPicked}
                draw={p.draw}
              />
            </ChartReveal>
          </div>
        ))}
      </div>
      <p className="num mt-3 min-h-10 text-body-sm text-ink" aria-hidden>
        {active === null ? <span className="text-ink-muted">{hint}</span> : describe(active)}
      </p>
    </div>
  );
}

function PlotArea({
  at,
  ticks,
  height,
  active,
  onPick,
  draw,
}: Pick<ScrubChartProps, 'at' | 'ticks'> & {
  height: number;
  active: number | null;
  onPick: (i: number) => void;
  draw: ScrubPanel['draw'];
}) {
  const [ref, width] = useElementWidth<HTMLDivElement>();
  const w = Math.max(width - M.left - M.right, 0);
  const h = height - M.top - M.bottom;
  const x = (i: number) => at[i] * w;
  const onPointer = (e: PointerEvent<SVGRectElement>) => {
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
    let best = 0;
    for (let i = 1; i < at.length; i++) if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i;
    onPick(best);
  };
  // Labels need about 56px each; keep every k-th, counted from the newest.
  const step = Math.max(Math.ceil((ticks.length * 56) / Math.max(w, 1)), 1);
  return (
    <div ref={ref} style={{ height }}>
      <svg width={width} height={height} className="block overflow-visible" aria-hidden>
        {w > 0 ? (
          <g transform={`translate(${M.left},${M.top})`}>
            {active !== null ? (
              <line x1={x(active)} x2={x(active)} y2={h} className="stroke-ink-muted" />
            ) : null}
            {draw({ w, h, x, active })}
            {ticks.map((t, i) =>
              (ticks.length - 1 - i) % step === 0 ? (
                <text
                  key={t.text}
                  x={t.at * w}
                  y={h + 16}
                  textAnchor="middle"
                  className="num fill-ink-muted text-caption"
                >
                  {t.text}
                </text>
              ) : null,
            )}
            <rect
              width={w}
              height={h}
              fill="transparent"
              onPointerMove={onPointer}
              onPointerDown={onPointer}
              className="touch-pan-y"
            />
          </g>
        ) : null}
      </svg>
    </div>
  );
}

/** Horizontal grid lines with their labels. */
export function YGrid({
  w,
  lines,
}: {
  w: number;
  lines: ReadonlyArray<{ y: number; text: string }>;
}) {
  return (
    <>
      {lines.map((l) => (
        <g key={l.text} transform={`translate(0,${l.y})`}>
          <line x2={w} className="stroke-hairline" />
          <text x={-8} dy="0.32em" textAnchor="end" className="num fill-ink-muted text-caption">
            {l.text}
          </text>
        </g>
      ))}
    </>
  );
}

/** The same numbers as a chart, as a table. */
export function DataTable({
  caption,
  columns,
  rows,
  full,
}: {
  caption: string;
  /** Show every row instead of scrolling inside a fixed height. */
  full?: boolean;
  columns: readonly string[];
  /** First cell is the row header. */
  rows: ReadonlyArray<readonly ReactNode[]>;
}) {
  return (
    <div
      className={cn('relative overflow-auto rounded-xs', !full && 'max-h-[420px]')}
      tabIndex={0}
      role="region"
      aria-label={caption}
    >
      <table className="w-full text-caption sm:text-body-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-hairline text-caption text-ink-muted">
            {columns.map((c, i) => (
              <th
                key={c}
                scope="col"
                className={cn(
                  'py-2 pl-2 font-medium first:pl-0 sm:pl-3',
                  i ? 'text-right' : 'text-left',
                )}
              >
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="num">
          {rows.map((cells, r) => (
            <tr key={r} className="border-b border-hairline last:border-0">
              {cells.map((cell, i) =>
                i === 0 ? (
                  <th key={i} scope="row" className="py-2 text-left font-normal">
                    {cell}
                  </th>
                ) : (
                  <td key={i} className="py-2 pl-2 text-right whitespace-nowrap sm:pl-3">
                    {cell}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
