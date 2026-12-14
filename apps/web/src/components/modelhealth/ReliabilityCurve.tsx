import { scaleLinear } from 'd3-scale';
import { line } from 'd3-shape';
import { useState } from 'react';

import type { EvaluationSplit, ModelCalibration } from '../../lib/queries';
import { EmptyState } from '../layout/states';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';
import { percent, rowsLabel } from './format';
import { DataTable, ScrubChart, YGrid, type Plot } from './ScrubChart';
import { ViewToggle, type View } from './ViewToggle';

type Split = ModelCalibration['splits'][number];
type Bin = Split['bins'][number];

function Curve({ plot: { w, h, x, active }, bins }: { plot: Plot; bins: readonly Bin[] }) {
  const y = scaleLinear().domain([0, 1]).range([h, 0]);
  const path = line<Bin>()
    .x((_, i) => x(i))
    .y((b) => y(b.accuracy))(bins as Bin[]);
  return (
    <>
      <YGrid w={w} lines={[0, 0.5, 1].map((v) => ({ y: y(v), text: percent(v) }))} />
      <line
        x1={0}
        y1={h}
        x2={w}
        y2={0}
        strokeDasharray="4 3"
        strokeWidth={1.5}
        className="stroke-border-strong"
      />
      <path d={path ?? ''} fill="none" strokeWidth={2} className="stroke-info-mark" />
      {bins.map((b, i) => (
        <circle
          key={b.lower}
          cx={x(i)}
          cy={y(b.accuracy)}
          r={i === active ? 5.5 : 4}
          strokeWidth={2}
          className="fill-surface stroke-info-mark"
        />
      ))}
    </>
  );
}

function Reliability({ split, view }: { split: Split; view: View }) {
  const describe = (i: number) => {
    const b = split.bins[i];
    return `Said ${percent(b.mean_confidence)} sure: right ${percent(b.accuracy)} of the time (${rowsLabel(b.rows)}).`;
  };
  return (
    <>
      <p className="mb-4 text-body-sm">
        <span className="num mr-1 font-display-optical text-h1 text-ink">
          {percent(split.ece, 1)}
        </span>{' '}
        <span className="text-ink-muted">
          average gap between confidence and accuracy (ECE), {rowsLabel(split.rows)}
        </span>
      </p>
      {split.used_for_calibration ? (
        <p className="mb-4 text-body-sm text-ink">
          Confidence was tuned on these rows, so this looks better than it is. The held-out test is
          the fairer check.
        </p>
      ) : null}
      {view === 'table' ? (
        <DataTable
          caption="Confidence against accuracy"
          columns={['Confidence', 'Average', 'Right', 'Rows']}
          rows={split.bins.map((b) => [
            `${b.lower.toFixed(1)}–${b.upper.toFixed(1)}`,
            percent(b.mean_confidence, 1),
            percent(b.accuracy, 1),
            b.rows.toLocaleString('en-IN'),
          ])}
        />
      ) : (
        <>
          <ScrubChart
            label="Reliability curve: accuracy by stated confidence"
            at={split.bins.map((b) => b.mean_confidence)}
            ticks={[0, 0.25, 0.5, 0.75, 1].map((v) => ({ at: v, text: percent(v) }))}
            height={340}
            describe={describe}
            hint="Below the dashed line the model is too sure of itself. Point at the curve or use ←/→."
            panels={[{ key: 'curve', draw: (plot) => <Curve plot={plot} bins={split.bins} /> }]}
          />
          <ul className="flex flex-wrap gap-x-5 text-caption text-ink-muted" aria-hidden>
            <li className="flex items-center gap-1.5">
              <span className="h-0.5 w-4 rounded-full bg-info-mark" /> Measured
            </li>
            <li className="flex items-center gap-1.5">
              <span className="h-0 w-4 border-t-2 border-dashed border-border-strong" /> Perfect
              match
            </li>
          </ul>
        </>
      )}
      <p className="sr-only">{split.bins.map((_, i) => describe(i)).join(' ')}</p>
    </>
  );
}

/** Does "90% sure" mean right 90% of the time? From the version's stored predictions. */
export function ReliabilityCurve({
  split,
  ...state
}: Loadable<ModelCalibration> & { split: EvaluationSplit }) {
  const [view, setView] = useState<View>('chart');
  return (
    <Panel
      level={3}
      title="Reliability of the confidence"
      description="How sure it said it was, against how often it was right."
      action={<ViewToggle label="Reliability" value={view} onChange={setView} />}
    >
      <LoadState
        state={state}
        errorTitle="The reliability curve could not be loaded"
        skeleton={<Skeleton className="h-[420px] w-full rounded-sm" />}
        isEmpty={(d) => !d.splits.some((s) => s.split === split && s.bins.length > 0)}
        empty={
          <EmptyState
            illustration="chart"
            title="No stored predictions"
            body={state.data?.reason ?? 'This version has no stored predictions for this data.'}
          />
        }
      >
        {(d) => <Reliability split={d.splits.find((s) => s.split === split)!} view={view} />}
      </LoadState>
    </Panel>
  );
}
