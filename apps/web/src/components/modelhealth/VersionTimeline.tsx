import { Check, Flag, Undo2, X } from 'lucide-react';
import type { ComponentProps, ReactNode } from 'react';

import { fmtDay } from '../../lib/format';
import type { ModelHistory, ModelHistoryEntry } from '../../lib/queries';
import { EmptyState } from '../layout/states';
import { Chip } from '../ui/chip';
import { LoadState, Panel, SkeletonLines, type Loadable } from '../ui/panel';
import { orMissing, percent, pValue, signed } from './format';

const DECISION: Record<
  string,
  { label: string; tone: ComponentProps<typeof Chip>['tone']; Icon: typeof Check }
> = {
  promoted: { label: 'Promoted', tone: 'income', Icon: Check },
  rejected: { label: 'Rejected', tone: 'expense', Icon: X },
  registered: { label: 'First version', tone: 'neutral', Icon: Flag },
  restored: { label: 'Restored', tone: 'info', Icon: Undo2 },
};

function Metric({ label, children, note }: { label: string; children: ReactNode; note?: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-caption text-ink-muted">{label}</dt>
      <dd className="num text-body-sm font-medium">{children}</dd>
      {note ? <dd className="num text-caption text-ink-muted">{note}</dd> : null}
    </div>
  );
}

function Gate({ gate: g }: { gate: NonNullable<ModelHistoryEntry['gate']> }) {
  const accuracy =
    g.production_feedback_accuracy !== null && g.candidate_feedback_accuracy !== null
      ? `Right on corrected merchants: ${percent(g.production_feedback_accuracy)} before, ${percent(g.candidate_feedback_accuracy)} after`
      : undefined;
  const allowance =
    g.delta_macro_f1_allowance !== null
      ? `May fall by at most ${g.delta_macro_f1_allowance.toFixed(6)}`
      : undefined;
  return (
    <dl className="mt-3 grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-3">
      <Metric label="Feedback check, p-value" note={accuracy}>
        {orMissing(g.feedback_p_value, pValue)}
        {g.feedback_p_value !== null && g.feedback_alpha !== null
          ? ` (needs < ${g.feedback_alpha})`
          : ''}
      </Metric>
      <Metric label="Global macro-F1 change" note={allowance}>
        {orMissing(g.delta_macro_f1, signed)}
      </Metric>
      <Metric label="Corrections used">
        {orMissing(g.corrections, String)}
        {g.corrected_merchants !== null ? ` from ${g.corrected_merchants} merchants` : ''}
      </Metric>
    </dl>
  );
}

function Entry({ entry: e, live }: { entry: ModelHistoryEntry; live: boolean }) {
  const d = DECISION[e.decision] ?? { label: e.decision, tone: 'neutral' as const, Icon: Flag };
  return (
    <li className="relative pb-6 pl-6 last:pb-0 before:absolute before:top-3 before:bottom-[-12px] before:left-[5px] before:w-px before:bg-hairline last:before:hidden">
      <span
        aria-hidden
        className="absolute top-2 left-0 size-[11px] rounded-full border-2 border-border-strong bg-surface"
      />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Chip tone={d.tone}>
          <d.Icon aria-hidden />
          {d.label}
        </Chip>
        <span className="font-mono text-body-sm text-ink">
          {e.registry_version ? `#${e.registry_version} · ` : ''}
          {e.model_version ?? 'unknown version'}
        </span>
        {live ? <Chip tone="outline">In use</Chip> : null}
        <span className="num text-body-sm text-ink-muted">
          {e.at ? (
            <time dateTime={e.at}>{fmtDay(new Date(e.at), 'd MMM yyyy, HH:mm')}</time>
          ) : (
            'Date not recorded'
          )}
        </span>
      </div>
      {e.reasons.map((r) => (
        <p key={r} className="mt-1.5 text-body-sm text-ink">
          {r.charAt(0).toUpperCase() + r.slice(1)}.
        </p>
      ))}
      {e.gate ? <Gate gate={e.gate} /> : null}
      <p className="mt-2 text-caption text-ink-muted">
        MLflow run <span className="font-mono break-all">{e.mlflow_run_id ?? 'not recorded'}</span>
      </p>
    </li>
  );
}

/** Every version the retraining produced, newest first, with the decision and the numbers behind it. */
export function VersionTimeline({
  liveVersion,
  ...state
}: Loadable<ModelHistory> & { liveVersion?: string | null }) {
  return (
    <Panel
      level={3}
      title="Version history"
      description="A retrained version replaces the live one only if it learned the corrections and did not get worse elsewhere."
    >
      <LoadState
        state={state}
        errorTitle="The version history could not be loaded"
        skeleton={<SkeletonLines lines={6} />}
        isEmpty={(d) => d.entries.length === 0}
        empty={
          <EmptyState
            illustration="ledger"
            title="No versions recorded"
            body="The first retrain will start the history."
          />
        }
      >
        {(d) => (
          <ol aria-label="Versions, newest first">
            {d.entries.map((e, i) => (
              <Entry
                key={`${e.at}-${e.event}-${i}`}
                entry={e}
                live={!!liveVersion && e.model_version === liveVersion && e.decision !== 'rejected'}
              />
            ))}
          </ol>
        )}
      </LoadState>
    </Panel>
  );
}
