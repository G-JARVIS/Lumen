import { scaleLog } from 'd3-scale';
import { line } from 'd3-shape';
import { useMemo, useState } from 'react';

import { cn } from '../../lib/cn';
import { fmtDay, parseDay } from '../../lib/format';
import type { ModelDrift } from '../../lib/queries';
import { BAND_LABEL, type Band } from '../ai/band';
import { EmptyState } from '../layout/states';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';
import { SegmentedControl } from '../ui/segmented';
import { BANDS, rowsLabel } from './format';
import { DataTable, ScrubChart, YGrid, type Plot } from './ScrubChart';
import { ViewToggle, type View } from './ViewToggle';

type Point = ModelDrift['points'][number];
type BandChoice = 'all' | Band;

const FEATURES = [
  { key: 'text_length', title: 'Text length' },
  { key: 'amount_minor', title: 'Amount' },
  { key: 'category', title: 'Predicted category' },
  { key: 'confidence', title: 'Confidence' },
] as const;

export const LEVEL: Record<Point['level'], string> = {
  stable: 'stable',
  watch: 'small shift',
  drift: 'drift',
  insufficient_data: 'too few rows',
};

// PSI runs from about 0.01 to 10: on a log axis the limit sits at the same height in every plot.
const LOW = 0.01;
const HIGH = 10;

function DriftPlot({
  plot: { w, h, x, active },
  points,
  limit,
}: {
  plot: Plot;
  points: ReadonlyArray<Point | undefined>;
  limit: number;
}) {
  const y = scaleLog().domain([LOW, HIGH]).range([h, 0]).clamp(true);
  const at = (p: Point) => y(Math.max(p.psi, LOW));
  const enough = (p: Point | undefined): p is Point => !!p && p.level !== 'insufficient_data';
  const path = line<Point | undefined>()
    .defined(enough)
    .x((_, i) => x(i))
    .y((p) => at(p!))(points as Array<Point | undefined>);
  return (
    <>
      <YGrid w={w} lines={[0.01, 0.1, 1, 10].map((v) => ({ y: y(v), text: String(v) }))} />
      <line
        x2={w}
        y1={y(limit)}
        y2={y(limit)}
        strokeDasharray="4 3"
        strokeWidth={1.5}
        className="stroke-caution-mark"
      />
      <path d={path ?? ''} fill="none" strokeWidth={2} className="stroke-info-mark" />
      {points.map((p, i) =>
        p ? (
          <circle
            key={p.window_end}
            cx={x(i)}
            cy={at(p)}
            r={enough(p) ? (i === active ? 5.5 : 4) : 2.5}
            strokeWidth={enough(p) ? 2 : 1.5}
            className={cn(
              enough(p) ? 'stroke-info-mark' : 'stroke-border-strong',
              p.level === 'drift' ? 'fill-info-mark' : 'fill-surface',
            )}
          />
        ) : null,
      )}
    </>
  );
}

function Drift({ data, band, view }: { data: ModelDrift; band: BandChoice; view: View }) {
  const dates = useMemo(() => [...new Set(data.points.map((p) => p.window_end))].sort(), [data]);
  const byKey = useMemo(
    () => new Map(data.points.map((p) => [`${p.band}|${p.feature}|${p.window_end}`, p])),
    [data],
  );
  const point = (feature: string, day: string) => byKey.get(`${band}|${feature}|${day}`);
  const times = dates.map((d) => parseDay(d).getTime());
  const span = times[times.length - 1] - times[0];
  const at = times.map((t) => (span > 0 ? (t - times[0]) / span : 0.5));

  const describe = (i: number) => {
    const day = dates[i];
    const found = FEATURES.map((f) => ({ f, p: point(f.key, day) }));
    const rows = found.find((x) => x.p)?.p?.live_rows ?? 0;
    const start = `30 days to ${fmtDay(day)}, ${rowsLabel(rows)}`;
    if (!rows) return `${start}.`;
    return `${start}: ${found
      .map(({ f, p }) =>
        p ? `${f.title.toLowerCase()} ${p.psi.toFixed(2)} (${LEVEL[p.level]})` : null,
      )
      .filter(Boolean)
      .join(', ')}.`;
  };

  if (view === 'table') {
    return (
      <DataTable
        caption="Population stability index by window"
        columns={['30 days to', 'Rows', ...FEATURES.map((f) => f.title)]}
        rows={[...dates].reverse().map((day) => {
          const found = FEATURES.map((f) => point(f.key, day));
          return [
            fmtDay(day, 'd MMM yyyy'),
            found.find(Boolean)?.live_rows ?? 0,
            ...found.map((p) => (p ? `${p.psi.toFixed(2)}, ${LEVEL[p.level]}` : '—')),
          ];
        })}
      />
    );
  }
  return (
    <>
      <ScrubChart
        label={`Drift over time, ${band === 'all' ? 'all predictions' : `${BAND_LABEL[band]} confidence`}`}
        at={at}
        ticks={dates.map((d, i) => ({ at: at[i], text: fmtDay(d) }))}
        className="sm:grid-cols-2"
        describe={describe}
        hint={`Newest window: ${describe(dates.length - 1)}`}
        panels={FEATURES.map((f) => {
          const points = dates.map((d) => point(f.key, d));
          const last = points[points.length - 1];
          return {
            key: f.key,
            title: f.title,
            note: last ? `Now ${last.psi.toFixed(2)}, ${LEVEL[last.level]}` : 'No rows now',
            draw: (plot) => <DriftPlot plot={plot} points={points} limit={data.drift_threshold} />,
          };
        })}
      />
      <ul className="mt-1 flex flex-wrap gap-x-5 gap-y-1 text-caption text-ink-muted" aria-hidden>
        <li className="flex items-center gap-1.5">
          <span className="h-0 w-4 border-t-2 border-dashed border-caution-mark" /> Drift limit{' '}
          {data.drift_threshold}
        </li>
        <li className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-full bg-info-mark" /> Drift
        </li>
        <li className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-full border-2 border-info-mark" /> No drift
        </li>
        <li className="flex items-center gap-1.5">
          <span className="size-1.5 rounded-full border border-border-strong" /> Under{' '}
          {data.min_rows} rows, no verdict
        </li>
      </ul>
      <p className="mt-3 text-caption text-ink-muted">
        Population stability index (PSI), log scale. Compared with{' '}
        {data.reference_rows?.toLocaleString('en-IN')} {data.reference_source}. The summary line,
        “Now” and the status all describe the newest window, the 30 days to{' '}
        {fmtDay(dates[dates.length - 1])}.
      </p>
    </>
  );
}

/** How far recent transactions and predictions have moved from the training data, per band. */
export function DriftChart(state: Loadable<ModelDrift>) {
  const [band, setBand] = useState<BandChoice>('all');
  const [view, setView] = useState<View>('chart');
  return (
    <Panel
      level={3}
      title="Drift from the training data"
      description="How far the last 30 days differ from household spending at the merchants it learned from. An alert means the data is different, not that the model got worse."
      action={<ViewToggle label="Drift" value={view} onChange={setView} />}
    >
      <LoadState
        state={state}
        errorTitle="Drift could not be loaded"
        skeleton={<Skeleton className="h-[320px] w-full rounded-sm" />}
        isEmpty={(d) => !d.monitored || d.points.length === 0}
        empty={
          <EmptyState
            illustration="chart"
            title="No drift result yet"
            body={
              state.data?.reason ??
              'The check runs every few minutes and needs transactions categorised by this version.'
            }
          />
        }
      >
        {(data) => (
          <>
            <SegmentedControl<BandChoice>
              aria-label="Confidence band"
              value={band}
              onValueChange={setBand}
              className="mb-4"
              options={[
                { value: 'all', label: 'All' },
                ...BANDS.map((b) => ({ value: b, label: BAND_LABEL[b] })),
              ]}
            />
            <Drift data={data} band={band} view={view} />
          </>
        )}
      </LoadState>
    </Panel>
  );
}
