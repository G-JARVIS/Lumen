import { useMemo, useState } from 'react';

import type { ModelEvaluation } from '../../lib/queries';
import { EmptyState } from '../layout/states';
import { LoadState, Panel, Skeleton, SkeletonLines, type Loadable } from '../ui/panel';
import { orMissing, percent, rowsLabel } from './format';
import { DataTable } from './ScrubChart';

const empty = (data: ModelEvaluation | undefined) => (
  <EmptyState
    illustration="chart"
    title="No stored predictions"
    body={data?.reason ?? 'This version has no stored predictions for this data.'}
  />
);
const isEmpty = (d: ModelEvaluation) => !d.available || d.rows === 0;
const dash = (v: number | null) => (v === null ? '—' : percent(v, 1));

/** Precision and recall for every category, weakest first. */
export function ClassTable(state: Loadable<ModelEvaluation>) {
  return (
    <Panel
      level={3}
      title="Precision and recall by category"
      description="Precision: how many rows given this category belong there. Recall: how many of its rows were found."
    >
      <LoadState
        state={state}
        errorTitle="The category scores could not be loaded"
        skeleton={<SkeletonLines lines={12} />}
        isEmpty={isEmpty}
        empty={empty(state.data)}
      >
        {(d) => {
          const classes = [...d.classes].sort((a, b) => (a.f1 ?? -1) - (b.f1 ?? -1));
          const weakest = classes.find((c) => c.f1 !== null);
          return (
            <>
              <p className="num mb-3 text-body-sm text-ink">
                {percent(d.correct / d.rows, 1)} right on {rowsLabel(d.rows)}.
                {weakest
                  ? ` Weakest: ${weakest.label}, F1 ${orMissing(weakest.f1, (v) => percent(v, 1))}.`
                  : ''}
              </p>
              <DataTable
                full
                caption="Precision and recall by category, weakest first"
                columns={['Category', 'Precision', 'Recall', 'F1', 'Rows']}
                rows={classes.map((c) => [
                  c.label,
                  dash(c.precision),
                  dash(c.recall),
                  dash(c.f1),
                  c.support.toLocaleString('en-IN'),
                ])}
              />
            </>
          );
        }}
      </LoadState>
    </Panel>
  );
}

interface Cell {
  truth: number;
  guess: number;
}

/** Square root from a visible floor, so a mix-up of 1% still shows. Capped to keep the text legible. */
const tint = (share: number) =>
  `color-mix(in srgb, var(--info-mark) ${Math.round(8 + Math.sqrt(share) * 42)}%, var(--surface))`;

function Matrix({ data }: { data: ModelEvaluation }) {
  const { labels, confusion } = data;
  const [cell, setCell] = useState<Cell | null>(null);
  const totals = useMemo(() => confusion.map((r) => r.reduce((a, b) => a + b, 0)), [confusion]);
  const worst = useMemo(
    () =>
      confusion
        .flatMap((row, truth) => row.map((n, guess) => ({ truth, guess, n })))
        .filter((c) => c.truth !== c.guess && c.n > 0)
        .sort((a, b) => b.n - a.n)
        .slice(0, 3),
    [confusion],
  );
  const say = ({ truth, guess }: Cell) => {
    const n = confusion[truth][guess];
    const share = totals[truth] ? ` (${percent(n / totals[truth], 1)})` : '';
    const of = `${n.toLocaleString('en-IN')} of ${rowsLabel(totals[truth])}${share}`;
    return truth === guess
      ? `${labels[truth]}: ${of} right.`
      : `${labels[truth]} taken for ${labels[guess]}: ${of}.`;
  };
  return (
    <>
      <p className="num mb-4 text-body-sm text-ink">
        {worst.length
          ? `Most common mix-ups. ${worst.map(say).join(' ')}`
          : 'No category was mistaken for another.'}
      </p>
      <div
        role="region"
        aria-label="Confusion matrix, scrollable"
        tabIndex={0}
        className="relative overflow-x-auto rounded-xs"
        onPointerLeave={() => setCell(null)}
      >
        <table className="num w-full min-w-[820px] table-fixed border-separate border-spacing-0.5 text-caption">
          <caption className="sr-only">
            Rows: true category. Columns: predicted category. Cells: number of rows.
          </caption>
          <colgroup>
            <col className="w-32" />
            {labels.map((l) => (
              <col key={l} />
            ))}
          </colgroup>
          <thead>
            <tr>
              <th
                scope="col"
                className="sticky left-0 z-10 bg-surface pr-2 pb-1 text-left align-bottom font-normal text-ink-muted"
              >
                True ↓ Predicted →
              </th>
              {labels.map((l) => (
                <th
                  key={l}
                  scope="col"
                  className="h-28 pb-1 align-bottom font-normal text-ink-muted"
                >
                  <span className="mx-auto block rotate-180 text-left whitespace-nowrap [writing-mode:vertical-rl]">
                    {l}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {confusion.map((row, truth) => (
              <tr key={labels[truth]}>
                <th
                  scope="row"
                  className="sticky left-0 z-10 bg-surface pr-2 text-left font-normal text-ink"
                >
                  {labels[truth]}
                </th>
                {row.map((n, guess) => (
                  <td
                    key={guess}
                    onPointerEnter={() => setCell({ truth, guess })}
                    style={n ? { background: tint(n / totals[truth]) } : undefined}
                    className="h-8 rounded-[4px] text-center shadow-[inset_0_0_0_1px_var(--hairline)] text-ink"
                  >
                    {n || <span className="sr-only">0</span>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <p className="num min-h-5 text-body-sm text-ink" aria-hidden>
          {cell ? (
            say(cell)
          ) : (
            <span className="text-ink-muted">Point at a cell for its share of the row.</span>
          )}
        </p>
        <p
          className="num flex flex-wrap items-center gap-x-3 gap-y-1 text-caption text-ink-muted"
          aria-hidden
        >
          Share of the true category
          {[0.01, 0.1, 0.5, 1].map((v) => (
            <span key={v} className="flex items-center gap-1">
              <span className="size-3.5 rounded-[3px]" style={{ background: tint(v) }} />
              {percent(v)}
            </span>
          ))}
        </p>
      </div>
    </>
  );
}

/** Which categories are mistaken for which. A real table, so every count is readable as text. */
export function ConfusionMatrix(state: Loadable<ModelEvaluation>) {
  return (
    <Panel
      level={3}
      title="Confusion matrix"
      description="Each row is a true category; its cells show where the model put it. The diagonal is right."
    >
      <LoadState
        state={state}
        errorTitle="The confusion matrix could not be loaded"
        skeleton={<Skeleton className="h-[480px] w-full rounded-sm" />}
        isEmpty={isEmpty}
        empty={empty(state.data)}
      >
        {(d) => <Matrix data={d} />}
      </LoadState>
    </Panel>
  );
}
