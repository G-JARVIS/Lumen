import { scaleLinear } from 'd3-scale';
import { line } from 'd3-shape';
import { useState } from 'react';

import { fmtDay, parseDay } from '../../lib/format';
import type { OnlineAccuracy } from '../../lib/queries';
import { BAND_LABEL } from '../ai/band';
import { EmptyState } from '../layout/states';
import { Chip } from '../ui/chip';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';
import { BANDS, FEW_ROWS, bandTitle, percent, rowsLabel } from './format';
import { DataTable, ScrubChart, YGrid, type Plot } from './ScrubChart';
import { ViewToggle, type View } from './ViewToggle';

type Period = OnlineAccuracy['points'][number];
type Scored = Period & { accuracy: number; ci_low: number; ci_high: number };
const scored = (p: Period | undefined): p is Scored => !!p && p.accuracy !== null;

function AccuracyPlot({
  plot: { w, h, x, active },
  points,
}: {
  plot: Plot;
  points: ReadonlyArray<Period | undefined>;
}) {
  const y = scaleLinear().domain([0, 1]).range([h, 0]);
  const path = line<Period | undefined>()
    .defined(scored)
    .x((_, i) => x(i))
    .y((p) => y((p as Scored).accuracy))(points as Array<Period | undefined>);
  return (
    <>
      <YGrid w={w} lines={[0, 0.5, 1].map((v) => ({ y: y(v), text: percent(v) }))} />
      {points.map((p, i) =>
        scored(p) ? (
          <line
            key={p.period_start}
            x1={x(i)}
            x2={x(i)}
            y1={y(p.ci_low)}
            y2={y(p.ci_high)}
            strokeWidth={6}
            strokeLinecap="round"
            className="stroke-info-mark"
            opacity={0.25}
          />
        ) : null,
      )}
      <path d={path ?? ''} fill="none" strokeWidth={2} className="stroke-info-mark" />
      {points.map((p, i) =>
        scored(p) ? (
          <circle
            key={p.period_start}
            cx={x(i)}
            cy={y(p.accuracy)}
            r={i === active ? 5.5 : 4}
            strokeWidth={2}
            className="fill-surface stroke-info-mark"
          />
        ) : null,
      )}
    </>
  );
}

function Figure({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div>
      <dt className="text-body-sm text-ink-muted">{label}</dt>
      <dd className="num font-display-optical text-h1">{value}</dd>
      <dd className="num text-caption text-ink-muted">{note}</dd>
    </div>
  );
}

function Accuracy({ data, view }: { data: OnlineAccuracy; view: View }) {
  const starts = [...new Set(data.points.map((p) => p.period_start))].sort();
  const point = (band: string, start: string) =>
    data.points.find((p) => p.band === band && p.period_start === start);
  const end = (start: string) =>
    data.points.find((p) => p.period_start === start)?.period_end ?? start;
  const period = (start: string) => `${fmtDay(start)} to ${fmtDay(end(start))}`;
  const value = (p: Period | undefined) =>
    scored(p) ? `${percent(p.accuracy)} of ${rowsLabel(p.rows)}` : 'no rows';
  const describe = (i: number) =>
    `Right, ${period(starts[i])}: ${BANDS.map((b) => `${BAND_LABEL[b]} ${value(point(b, starts[i]))}`).join(', ')}.`;

  const overall = (band: string) => data.bands.find((b) => b.band === band);
  const all = overall('all');
  const review = overall('review');
  const times = starts.map((s) => parseDay(s).getTime());
  const span = times[times.length - 1] - times[0];
  const at = times.map((t) => (span > 0 ? (t - times[0]) / span : 0.5));

  return (
    <>
      <dl className="mb-5 flex flex-wrap gap-x-10 gap-y-3">
        <Figure
          label="Wrong in the review band"
          value={data.review_band_error_rate === null ? '—' : percent(data.review_band_error_rate)}
          note={review ? `${review.rows - review.correct} of ${rowsLabel(review.rows)}` : 'No rows'}
        />
        <Figure
          label="Right in all bands"
          value={all && all.accuracy !== null ? percent(all.accuracy) : '—'}
          note={all ? `${all.correct} of ${rowsLabel(all.rows)}` : 'No rows'}
        />
      </dl>
      {view === 'table' ? (
        <DataTable
          caption="Share of right predictions by period and band, with 95% intervals"
          columns={['Period', ...BANDS.map((b) => BAND_LABEL[b])]}
          rows={[...starts].reverse().map((s) => [
            period(s),
            ...BANDS.map((b) => {
              const p = point(b, s);
              return scored(p)
                ? `${percent(p.accuracy)} (${percent(p.ci_low)}–${percent(p.ci_high)}), ${rowsLabel(p.rows)}`
                : '—';
            }),
          ])}
        />
      ) : (
        <ScrubChart
          label="Share of right predictions over time"
          at={at}
          ticks={starts.map((s, i) => ({ at: at[i], text: fmtDay(s) }))}
          height={168}
          className="lg:grid-cols-3"
          describe={describe}
          hint={`Each point covers ${data.period_days} days from the date shown. The shaded bar is the 95% interval: a long bar means few rows.`}
          panels={BANDS.map((b) => {
            const o = overall(b);
            return {
              key: b,
              title: bandTitle(b),
              note: o && o.accuracy !== null ? `${percent(o.accuracy)} right overall` : 'No rows',
              draw: (plot) => <AccuracyPlot plot={plot} points={starts.map((s) => point(b, s))} />,
            };
          })}
        />
      )}
      <p className="sr-only">
        {BANDS.map((b) => {
          const o = overall(b);
          return o && o.accuracy !== null
            ? `${BAND_LABEL[b]}: ${percent(o.accuracy)} of ${rowsLabel(o.rows)} right.`
            : `${BAND_LABEL[b]}: no rows.`;
        }).join(' ')}
      </p>
    </>
  );
}

/** Accuracy on replayed rows, whose true category the app never sees. */
export function OnlineAccuracyPanel(state: Loadable<OnlineAccuracy>) {
  const [view, setView] = useState<View>('chart');
  const rows = state.data?.bands.find((b) => b.band === 'all')?.rows ?? 0;
  const from = state.data?.points.map((p) => p.period_start).sort()[0];
  return (
    <Panel
      level={3}
      title="Accuracy in use"
      description={`First predictions, checked against true categories the app never sees.${
        from
          ? ` All ${rowsLabel(rows)} replayed, in ${state.data?.period_days}-day periods from ${fmtDay(from)}. Confidence and drift cover other windows.`
          : ''
      }`}
      action={<ViewToggle label="Accuracy" value={view} onChange={setView} />}
    >
      <div className="mb-4 flex flex-wrap gap-2">
        <Chip tone="info">Replayed demo data</Chip>
        {rows > 0 && rows < FEW_ROWS ? (
          <Chip tone="info">Limited data: {rowsLabel(rows)}</Chip>
        ) : null}
      </div>
      <LoadState
        state={state}
        errorTitle="Accuracy could not be loaded"
        skeleton={<Skeleton className="h-[260px] w-full rounded-sm" />}
        isEmpty={(d) => !d.available || d.points.length === 0}
        empty={
          <EmptyState
            illustration="target"
            title="Nothing replayed yet"
            body={
              state.data?.reason ??
              'Only replayed rows have a known true category. Replay some in Settings.'
            }
          />
        }
      >
        {(d) => <Accuracy data={d} view={view} />}
      </LoadState>
    </Panel>
  );
}
