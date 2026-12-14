import { scaleLinear } from 'd3-scale';
import { useState } from 'react';

import type { ConfidenceHistogram } from '../../lib/queries';
import { BAND_LABEL } from '../ai/band';
import { EmptyState } from '../layout/states';
import { Chip } from '../ui/chip';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';
import { BANDS, BAND_ACTION, FEW_ROWS, bandTitle, percent, rowsLabel } from './format';
import { DataTable, ScrubChart, type Plot } from './ScrubChart';
import { ViewToggle, type View } from './ViewToggle';

function Bars({
  plot: { w, h, active },
  counts,
  max,
}: {
  plot: Plot;
  counts: readonly number[];
  max: number;
}) {
  const y = scaleLinear()
    .domain([0, max])
    .range([0, h - 12]);
  const slot = w / counts.length;
  return (
    <g data-ai="">
      <line x2={w} y1={h} y2={h} className="stroke-hairline" />
      {counts.map((n, i) => {
        const height = n ? Math.max(y(n), 2) : 0;
        const r = Math.min(4, height);
        const left = i * slot + 1;
        const width = Math.max(slot - 2, 1);
        return n ? (
          <g key={i} opacity={active === null || active === i ? 1 : 0.55}>
            <path
              d={`M${left},${h} v${-(height - r)} q0,${-r} ${r},${-r} h${width - 2 * r} q${r},0 ${r},${r} v${height - r} z`}
              className="fill-ai-mark"
            />
            <text
              x={left + width / 2}
              y={h - height - 4}
              textAnchor="middle"
              className="num fill-ink-muted text-caption"
            >
              {n}
            </text>
          </g>
        ) : null;
      })}
    </g>
  );
}

function Histogram({ data, view }: { data: ConfidenceHistogram; view: View }) {
  const n = data.buckets;
  const buckets = Array.from({ length: n }, (_, i) => i);
  const count = (band: string, bucket: number) =>
    data.counts.find((c) => c.band === band && c.bucket === bucket)?.rows ?? 0;
  const total = (band: string) => buckets.reduce((sum, b) => sum + count(band, b), 0);
  const max = Math.max(...data.counts.map((c) => c.rows), 1);
  const range = (i: number) => `${(i / n).toFixed(1)}–${((i + 1) / n).toFixed(1)}`;
  const describe = (i: number) =>
    `Confidence ${range(i)}: ${BANDS.map((b) => `${BAND_LABEL[b]} ${count(b, i)}`).join(', ')}.`;
  const summary = BANDS.map(
    (b) =>
      `${BAND_LABEL[b]} (${BAND_ACTION[b]}): ${rowsLabel(total(b))}, ${percent(total(b) / data.rows)}`,
  ).join('. ');

  return (
    <>
      {view === 'table' ? (
        <DataTable
          caption="Predictions by confidence and band"
          columns={['Confidence', ...BANDS.map((b) => BAND_LABEL[b])]}
          rows={buckets.map((i) => [range(i), ...BANDS.map((b) => count(b, i))])}
        />
      ) : (
        <ScrubChart
          label="Predictions by confidence"
          at={buckets.map((i) => (i + 0.5) / n)}
          ticks={[0, 0.2, 0.4, 0.6, 0.8, 1].map((v) => ({ at: v, text: v.toFixed(1) }))}
          height={120}
          describe={describe}
          hint="Confidence from 0 to 1. Point at a bar or use ←/→."
          panels={BANDS.map((b) => ({
            key: b,
            title: bandTitle(b),
            note: `${rowsLabel(total(b))}, ${percent(total(b) / data.rows)}, ${BAND_ACTION[b]}`,
            draw: (plot) => <Bars plot={plot} counts={buckets.map((i) => count(b, i))} max={max} />,
          }))}
        />
      )}
      <p className="sr-only">{summary}.</p>
    </>
  );
}

/** How sure the model was about recent transactions, and what the app did with each answer. */
export function ConfidenceBands(state: Loadable<ConfidenceHistogram>) {
  const [view, setView] = useState<View>('chart');
  const data = state.data;
  return (
    <Panel
      ai
      level={3}
      title="Confidence of recent predictions"
      description={
        data?.rows
          ? `${rowsLabel(data.rows)} from the last ${data.window_days} days, version in use only. Accuracy and drift cover other windows.`
          : 'How sure the model is, and what happens next.'
      }
      action={<ViewToggle label="Confidence" value={view} onChange={setView} />}
    >
      <LoadState
        state={state}
        errorTitle="Confidences could not be loaded"
        skeleton={<Skeleton className="h-[360px] w-full rounded-sm" />}
        isEmpty={(d) => d.rows === 0}
        empty={
          <EmptyState
            illustration="chart"
            title="No predictions yet"
            body={data?.reason ?? 'They appear as soon as transactions are categorised.'}
          />
        }
      >
        {(d) => (
          <>
            {d.rows < FEW_ROWS ? (
              <Chip tone="info" className="mb-3">
                Limited data: {rowsLabel(d.rows)}
              </Chip>
            ) : null}
            <Histogram data={d} view={view} />
          </>
        )}
      </LoadState>
    </Panel>
  );
}
