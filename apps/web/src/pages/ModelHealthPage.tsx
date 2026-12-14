import { ShieldCheck } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { Link } from 'react-router';

import { PageHeader } from '../components/layout/PageHeader';
import { EmptyState } from '../components/layout/states';
import { AuditLogPanel } from '../components/modelhealth/AuditLogPanel';
import { ConfidenceBands } from '../components/modelhealth/ConfidenceBands';
import { DriftChart } from '../components/modelhealth/DriftChart';
import { ClassTable, ConfusionMatrix } from '../components/modelhealth/Evaluation';
import { ModelCardDrawer } from '../components/modelhealth/ModelCardDrawer';
import { ModelCards } from '../components/modelhealth/ModelCards';
import { OnlineAccuracyPanel } from '../components/modelhealth/OnlineAccuracyPanel';
import { ReliabilityCurve } from '../components/modelhealth/ReliabilityCurve';
import { VersionTimeline } from '../components/modelhealth/VersionTimeline';
import { fromQuery } from '../components/ui/panel';
import { SegmentedControl } from '../components/ui/segmented';
import { useSession } from '../lib/api/session';
import {
  useAuditLog,
  useConfidenceHistogram,
  useModelCalibration,
  useModelDrift,
  useModelEvaluation,
  useModelHistory,
  useModels,
  useOnlineAccuracy,
  type EvaluationSplit,
  type ModelSummary,
} from '../lib/queries';

/** The only trained, versioned model: drift, calibration and retraining apply to it. */
const CATEGORIZER = 'categorizer';

function SectionHeading({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mt-12 mb-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <h2 className="font-display text-h2">{title}</h2>
      {children}
    </div>
  );
}

function PrivacyNote() {
  return (
    <p
      role="note"
      className="mb-6 flex items-start gap-3 rounded-md border border-hairline bg-surface px-5 py-4 text-body-sm text-ink"
    >
      <ShieldCheck className="mt-0.5 size-4 shrink-0 text-ink-muted" aria-hidden />
      <span>
        <strong className="font-semibold">Your data stays here.</strong> All models run locally,
        beside the app. No data leaves the system.
      </span>
    </p>
  );
}

/** Reliability, per-category scores and confusion matrix of one version, under one set of filters. */
function TestResults({ liveRegistryVersion }: { liveRegistryVersion: string | null }) {
  const [version, setVersion] = useState<string | undefined>();
  const [split, setSplit] = useState<EvaluationSplit>('final_test');
  const calibration = useModelCalibration(CATEGORIZER, version);
  const evaluation = useModelEvaluation(CATEGORIZER, split, version);
  const versions = calibration.data?.versions ?? [];
  return (
    <section aria-labelledby="test-results">
      <div className="mt-12 mb-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <h2 id="test-results" className="font-display text-h2">
          Test results
        </h2>
        <div className="flex max-w-full flex-wrap gap-3">
          {versions.length > 1 ? (
            <SegmentedControl
              aria-label="Version"
              value={version ?? calibration.data?.registry_version ?? ''}
              onValueChange={setVersion}
              options={[...versions].reverse().map((v) => ({
                value: v,
                label: v === liveRegistryVersion ? `#${v}, in use` : `#${v}`,
              }))}
            />
          ) : null}
          <SegmentedControl<EvaluationSplit>
            aria-label="Test data"
            className="max-sm:[&>*]:h-auto max-sm:[&>*]:min-h-8 max-sm:[&>*]:whitespace-normal"
            value={split}
            onValueChange={setSplit}
            options={[
              { value: 'final_test', label: 'Held-out test (merchants seen in training)' },
              { value: 'validation', label: 'Validation' },
            ]}
          />
        </div>
        {split === 'final_test' ? (
          <p className="w-full text-body-sm text-ink-muted">
            Simulator-heavy; scores are higher than on new merchants.
          </p>
        ) : null}
      </div>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2 [&>*]:min-w-0">
        <ReliabilityCurve {...fromQuery(calibration)} split={split} />
        <ClassTable {...fromQuery(evaluation)} />
        <div className="lg:col-span-2">
          <ConfusionMatrix {...fromQuery(evaluation)} />
        </div>
      </div>
    </section>
  );
}

function Health() {
  const models = useModels();
  const history = useModelHistory(CATEGORIZER);
  const drift = useModelDrift(CATEGORIZER);
  const confidence = useConfidenceHistogram(CATEGORIZER);
  const accuracy = useOnlineAccuracy(CATEGORIZER);
  const audit = useAuditLog();
  const [card, setCard] = useState<ModelSummary | null>(null);
  const [open, setOpen] = useState(false);
  const categorizer = models.data?.models.find((m) => m.name === CATEGORIZER);

  return (
    <>
      <ModelCards
        {...fromQuery(models)}
        data={models.data?.models}
        onOpen={(m) => {
          setCard(m);
          setOpen(true);
        }}
      />
      <SectionHeading title="Categoriser">
        <p className="text-body-sm text-ink-muted">
          The one model that learns from corrections, so it is the one tracked over time.
        </p>
      </SectionHeading>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 [&>*]:min-w-0">
        <div className="lg:col-span-12">
          <VersionTimeline {...fromQuery(history)} liveVersion={categorizer?.served_version} />
        </div>
        <div className="flex flex-col lg:col-span-7 [&>*]:flex-1">
          <DriftChart {...fromQuery(drift)} />
        </div>
        <div className="flex flex-col lg:col-span-5 [&>*]:flex-1">
          <ConfidenceBands {...fromQuery(confidence)} />
        </div>
        <div className="lg:col-span-12">
          <OnlineAccuracyPanel {...fromQuery(accuracy)} />
        </div>
      </div>
      <TestResults liveRegistryVersion={categorizer?.manifest?.registry_version ?? null} />
      <div className="mt-12">
        <AuditLogPanel {...fromQuery(audit)} />
      </div>
      <ModelCardDrawer model={card} open={open} onOpenChange={setOpen} />
    </>
  );
}

export default function ModelHealthPage() {
  const { user } = useSession();
  return (
    <>
      <PageHeader
        title="Model health"
        description="Which models are in use, how they were checked, and whether recent data still looks like what they learned from."
      />
      <PrivacyNote />
      {user?.is_demo ? (
        <Health />
      ) : (
        <div className="rounded-md border border-hairline bg-surface">
          <EmptyState
            illustration="chart"
            title="Only in the demo account"
            body="This page describes the app’s models, not your money, so it is shown in the demo account only."
            action={
              <Link to="/" className="text-body-sm font-medium text-accent-text underline">
                Back to the dashboard
              </Link>
            }
          />
        </div>
      )}
    </>
  );
}
