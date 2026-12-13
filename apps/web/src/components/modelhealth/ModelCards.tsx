import { Ban, CircleCheck, CircleDashed, CircleOff, TriangleAlert } from 'lucide-react';
import type { ComponentProps } from 'react';

import { fmtDay } from '../../lib/format';
import type { ModelSummary } from '../../lib/queries';
import { EmptyState } from '../layout/states';
import { Button } from '../ui/button';
import { Chip } from '../ui/chip';
import { LoadState, Skeleton, type Loadable } from '../ui/panel';

type Status = ModelSummary['status'];

const STATUS: Record<
  Status,
  { label: string; tone: ComponentProps<typeof Chip>['tone']; Icon: typeof Ban }
> = {
  healthy: { label: 'Healthy', tone: 'income', Icon: CircleCheck },
  drifting: { label: 'Drifting', tone: 'caution', Icon: TriangleAlert },
  limited_data: { label: 'Limited data', tone: 'info', Icon: CircleDashed },
  not_monitored: { label: 'Not monitored', tone: 'neutral', Icon: CircleOff },
  unavailable: { label: 'Unavailable', tone: 'expense', Icon: Ban },
};

export function StatusBadge({ status }: { status: Status }) {
  const { label, tone, Icon } = STATUS[status];
  return (
    <Chip tone={tone}>
      <Icon aria-hidden />
      {label}
    </Chip>
  );
}

/** When the model was trained, or why it has no such date. */
export function trainedText(m: ModelSummary): string {
  if (m.trained_at) return fmtDay(new Date(m.trained_at), 'd MMM yyyy');
  if (m.manifest?.training === 'fitted_per_user') return 'Per user, on their own history';
  if (m.manifest?.training === 'rules') return 'Not trained: fixed rules';
  return 'Not recorded';
}

function ModelCard({ model: m, onOpen }: { model: ModelSummary; onOpen: () => void }) {
  return (
    <article
      aria-label={m.title}
      className="flex min-w-0 flex-col gap-4 rounded-md border border-hairline bg-surface p-5"
    >
      <div className="flex flex-col items-start gap-2">
        <StatusBadge status={m.status} />
        <div>
          <h2 className="text-h3 font-semibold text-ink">{m.title}</h2>
          <p className="mt-0.5 text-body-sm text-ink-muted">{m.purpose}</p>
        </div>
      </div>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-body-sm">
        <dt className="text-ink-muted">Version</dt>
        <dd className="font-mono break-words text-ink">{m.served_version ?? 'None'}</dd>
        <dt className="text-ink-muted">Trained</dt>
        <dd className="num text-ink">{trainedText(m)}</dd>
      </dl>
      <div className="flex flex-1 flex-col gap-1 text-caption text-ink-muted">
        <p>{m.status_reason}</p>
        {m.warnings.map((w) => (
          <p key={w} className="flex items-start gap-1.5 text-caution">
            <TriangleAlert className="mt-px size-3.5 shrink-0" aria-hidden />
            {w}
          </p>
        ))}
      </div>
      <Button
        size="sm"
        className="self-start"
        onClick={onOpen}
        aria-label={`Model card: ${m.title}`}
      >
        Model card
      </Button>
    </article>
  );
}

const grid = 'grid grid-cols-1 gap-4 sm:grid-cols-2 sm:gap-6 lg:grid-cols-4';

export function ModelCards({
  onOpen,
  ...state
}: Loadable<ModelSummary[]> & { onOpen: (model: ModelSummary) => void }) {
  return (
    <LoadState
      state={state}
      errorTitle="The models could not be loaded"
      skeleton={
        <div className={grid}>
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-64 rounded-md" />
          ))}
        </div>
      }
      isEmpty={(d) => d.length === 0}
      empty={<EmptyState title="No models" body="No model has been exported yet." />}
    >
      {(models) => (
        <div className={grid}>
          {models.map((m) => (
            <ModelCard key={m.name} model={m} onOpen={() => onOpen(m)} />
          ))}
        </div>
      )}
    </LoadState>
  );
}
