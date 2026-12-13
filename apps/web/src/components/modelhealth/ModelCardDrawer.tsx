import { ShieldCheck } from 'lucide-react';

import { fmtDay } from '../../lib/format';
import { useModelDetail, type ModelDetail, type ModelSummary } from '../../lib/queries';
import { LoadState, SkeletonLines, fromQuery } from '../ui/panel';
import { SlideOver } from '../ui/sheet';
import { describeMetric } from './format';
import { StatusBadge, trainedText } from './ModelCards';

function Bullets({ title, items }: { title: string; items: readonly string[] }) {
  return (
    <section>
      <h3 className="text-h3 font-semibold">{title}</h3>
      <ul className="mt-2 flex list-disc flex-col gap-1.5 pl-5 text-body-sm text-ink marker:text-ink-muted">
        {items.map((text) => (
          <li key={text}>{text}</li>
        ))}
      </ul>
    </section>
  );
}

function Fact({ label, value, mono }: { label: string; value: string | null; mono?: boolean }) {
  return (
    <div className="flex flex-col gap-0.5 py-2">
      <dt className="text-caption text-ink-muted">{label}</dt>
      <dd className={mono && value ? 'font-mono text-caption break-all' : 'text-body-sm'}>
        {value ?? 'Not recorded'}
      </dd>
    </div>
  );
}

function Body({ summary: m, card }: ModelDetail) {
  const manifest = m.manifest;
  const metrics = Object.entries(manifest?.metrics ?? {}).filter(
    ([key]) => !key.startsWith('val_class_f1.'), // on the page, per category
  );
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <StatusBadge status={m.status} />
        <span className="text-body-sm text-ink-muted">{m.status_reason}</span>
      </div>
      {card ? (
        <>
          <Bullets title="Intended use" items={card.intended_use} />
          <Bullets title="Limitations" items={card.limitations} />
          <Bullets title="Data sources" items={card.data_sources} />
          <Bullets title="What is simulated" items={card.simulated} />
        </>
      ) : (
        <p className="text-body-sm text-ink-muted">This model has no written model card.</p>
      )}
      {manifest ? (
        <>
          <section>
            <h3 className="text-h3 font-semibold">Measurements</h3>
            {manifest.metrics_note ? (
              <p className="mt-1 text-body-sm text-ink-muted">{manifest.metrics_note}</p>
            ) : null}
            <dl className="mt-2 divide-y divide-hairline text-body-sm">
              {metrics.map(([key, value]) => {
                const { label, text } = describeMetric(key, value);
                return (
                  <div key={key} className="flex items-baseline justify-between gap-4 py-2">
                    <dt className="text-ink-muted">{label}</dt>
                    <dd className="num shrink-0 font-medium">{text}</dd>
                  </div>
                );
              })}
            </dl>
          </section>
          <section>
            <h3 className="text-h3 font-semibold">Where this version comes from</h3>
            <dl className="mt-1 divide-y divide-hairline">
              <Fact label="Version" value={manifest.model_version} mono />
              <Fact label="Trained" value={trainedText(m)} />
              <Fact
                label="Exported"
                value={
                  manifest.exported_at
                    ? fmtDay(new Date(manifest.exported_at), 'd MMM yyyy, HH:mm')
                    : null
                }
              />
              <Fact label="Git commit" value={manifest.git_commit} mono />
              <Fact label="MLflow run ID" value={manifest.mlflow_run_id} mono />
              <Fact label="Manifest SHA-256" value={manifest.manifest_sha256} mono />
              {manifest.artifact_sha256 ? (
                <Fact label="Model file SHA-256" value={manifest.artifact_sha256} mono />
              ) : null}
              <Fact label="Thresholds version" value={manifest.thresholds_version} mono />
              {Object.entries(manifest.data_hashes).map(([path, hash]) => (
                <Fact key={path} label={path} value={hash} mono />
              ))}
            </dl>
          </section>
        </>
      ) : null}
      <p className="flex items-start gap-2 text-body-sm text-ink-muted">
        <ShieldCheck className="mt-0.5 size-4 shrink-0" aria-hidden />
        This model runs locally. No data leaves the system.
      </p>
    </div>
  );
}

/** What a model is for, where it fails, what it learned from, and the exact files behind it. */
export function ModelCardDrawer({
  model,
  open,
  onOpenChange,
}: {
  /** Kept while the drawer closes, so it does not empty out under the reader. */
  model: ModelSummary | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const detail = useModelDetail(open && model ? model.name : null);
  if (!model) return null;
  return (
    <SlideOver
      open={open}
      onOpenChange={onOpenChange}
      title={model.title}
      description={model.purpose}
    >
      <LoadState
        state={fromQuery(detail)}
        errorTitle="The model card could not be loaded"
        skeleton={<SkeletonLines lines={9} />}
        empty={null}
      >
        {(d) => <Body {...d} />}
      </LoadState>
    </SlideOver>
  );
}
