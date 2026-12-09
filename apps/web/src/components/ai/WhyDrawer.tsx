import { Check, Info, X } from 'lucide-react';
import { useState } from 'react';

import type { components } from '../../lib/api/schema';
import { formatMoney } from '../../lib/money';
import { Button } from '../ui/button';
import { Field } from '../ui/field';
import { Select } from '../ui/input';
import { SlideOver } from '../ui/sheet';
import { AiBadge } from './AiBadge';
import { BAND_LABEL, asBand, formatConfidence, parseFeature, showSpaces } from './band';
import { ConfidenceChip } from './ConfidenceChip';

type Prediction = components['schemas']['TransactionPredictionResponse'];
type Category = Pick<components['schemas']['CategoryResponse'], 'id' | 'name'>;

/** The fields of a prediction the drawer explains (a review-queue item has the same subset). */
export type Explainable = Pick<
  Prediction,
  | 'predicted_label'
  | 'confidence'
  | 'band'
  | 'margin'
  | 'is_ambiguous'
  | 'unseen_score'
  | 'explanation'
  | 'model_version'
> &
  Partial<Pick<Prediction, 'model_name'>>;

interface WhyDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  prediction: Explainable;
  /** What was categorised, for context in the header. */
  subject?: { merchant: string; amount_minor: number };
  categories: readonly Category[];
  onConfirm: () => void;
  onCorrect: (categoryId: string) => void;
  busy?: boolean;
  /** Open with the category picker showing (a row's "change category"). Remount to re-apply. */
  startCorrecting?: boolean;
}

/** Per-prediction explanation: the words that drove it, the confidence, the model, and a way to disagree. */
export function WhyDrawer({
  open,
  onOpenChange,
  prediction: p,
  subject,
  categories,
  onConfirm,
  onCorrect,
  busy,
  startCorrecting = false,
}: WhyDrawerProps) {
  const [correcting, setCorrecting] = useState(startCorrecting);
  const [choice, setChoice] = useState('');
  const band = asBand(p.band);
  const grams = p.explanation.map(parseFeature);
  const verb = band === 'auto_apply' ? 'chose' : 'suggests';

  return (
    <SlideOver
      open={open}
      onOpenChange={(o) => {
        if (!o) setCorrecting(false);
        onOpenChange(o);
      }}
      title={`Why ${p.predicted_label}?`}
      description={
        subject
          ? `${subject.merchant} · ${formatMoney(-Math.abs(subject.amount_minor))}`
          : undefined
      }
      footer={
        correcting ? (
          <form
            className="flex items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (choice) onCorrect(choice);
            }}
          >
            <Field label="Correct category" className="flex-1">
              <Select value={choice} onChange={(e) => setChoice(e.target.value)} required>
                <option value="" disabled>
                  Choose…
                </option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Button type="submit" variant="primary" loading={busy} disabled={!choice}>
              Save
            </Button>
          </form>
        ) : (
          <div className="flex items-center justify-between gap-3">
            <p className="text-body-sm text-ink-muted">Is this right?</p>
            <div className="flex gap-2">
              <Button onClick={() => setCorrecting(true)} disabled={busy}>
                <X aria-hidden />
                Wrong
              </Button>
              <Button variant="primary" onClick={onConfirm} loading={busy}>
                <Check aria-hidden />
                Correct
              </Button>
            </div>
          </div>
        )
      }
    >
      <div data-ai="" className="relative flex flex-col gap-6">
        <span aria-hidden className="aurora-fill -mt-5 mb-1 h-px w-full rounded-full" />
        <div className="flex flex-wrap items-center gap-2">
          <AiBadge />
          <ConfidenceChip band={p.band} confidence={p.confidence} />
        </div>
        <p className="text-body text-ink">
          Lumen {verb} <strong className="font-semibold">{p.predicted_label}</strong> with{' '}
          {BAND_LABEL[band].toLowerCase()} confidence (
          <span className="num">{formatConfidence(p.confidence)}</span>)
          {band === 'suggest_only' ? ', so it was not applied.' : '.'}
        </p>

        {p.is_ambiguous ? (
          <p className="flex gap-2 rounded-sm bg-info-soft p-3 text-body-sm text-info">
            <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
            Another category scored almost as high, so this one needs your check.
          </p>
        ) : null}

        <section aria-labelledby="why-grams">
          <h3 id="why-grams" className="text-h3 font-semibold">
            What it noticed
          </h3>
          <p className="mt-1 text-body-sm text-ink-muted">
            The parts of the transaction text that weighed most for this category.
          </p>
          {grams.length ? (
            <ul className="mt-3 flex flex-wrap gap-2">
              {grams.map((g, i) => (
                <li
                  key={`${g.kind}-${g.text}-${i}`}
                  className="inline-flex h-7 items-center gap-1.5 rounded-xs border border-hairline bg-surface-2 px-2 text-body-sm"
                >
                  <span className="text-caption text-ink-muted">
                    {g.kind === 'word' ? 'word' : 'letters'}
                  </span>
                  <span className={g.kind === 'char' ? 'font-mono' : 'font-medium'}>
                    {g.kind === 'char' ? showSpaces(g.text) : g.text}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-body-sm text-ink-muted">No explanation was recorded.</p>
          )}
        </section>

        <section aria-labelledby="why-model">
          <h3 id="why-model" className="text-h3 font-semibold">
            Model details
          </h3>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-body-sm">
            {p.model_name ? (
              <>
                <dt className="text-ink-muted">Model</dt>
                <dd className="font-mono text-caption leading-5">{p.model_name}</dd>
              </>
            ) : null}
            <dt className="text-ink-muted">Version</dt>
            <dd className="font-mono text-caption leading-5">{p.model_version}</dd>
            <dt className="text-ink-muted">Confidence</dt>
            <dd className="num">{formatConfidence(p.confidence)}</dd>
            {p.margin !== null ? (
              <>
                <dt className="text-ink-muted">Lead over next category</dt>
                <dd className="num">{p.margin.toFixed(2)}</dd>
              </>
            ) : null}
            {p.unseen_score !== null ? (
              <>
                <dt className="text-ink-muted">Novelty score</dt>
                <dd className="num">{p.unseen_score.toFixed(2)}</dd>
              </>
            ) : null}
          </dl>
        </section>
      </div>
    </SlideOver>
  );
}
