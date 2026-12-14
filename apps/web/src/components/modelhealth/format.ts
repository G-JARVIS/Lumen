/** Wording and number formats shared by the Model Health widgets. */
import { BAND_LABEL, type Band } from '../ai/band';

export const BANDS: readonly Band[] = ['auto_apply', 'review', 'suggest_only'];

/** What the app does with a prediction in each band. */
export const BAND_ACTION: Record<Band, string> = {
  auto_apply: 'applied by itself',
  review: 'sent to review',
  suggest_only: 'suggestion only',
};

export const bandTitle = (band: Band) => `${BAND_LABEL[band]} confidence`;

export const rowsLabel = (n: number) => `${n.toLocaleString('en-IN')} ${n === 1 ? 'row' : 'rows'}`;

export const percent = (v: number, digits = 0) => `${(v * 100).toFixed(digits)}%`;

/** A missing number stays visibly missing: never a zero. */
export const orMissing = (v: number | null | undefined, show: (v: number) => string) =>
  v === null || v === undefined ? 'Not recorded' : show(v);

export const pValue = (p: number) => (p < 0.001 ? '< 0.001' : p.toFixed(3));

/** "+0.001200" / "−0.000139", with a real minus sign. Six digits: the gate decides on the last ones. */
export const signed = (v: number, digits = 6) =>
  `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(digits)}`;

/** Fewer rows than this say little about a rate. Matches the API's minimum for a drift verdict. */
export const FEW_ROWS = 30;

const METRICS: Record<string, string> = {
  'sealed_test.macro_f1': 'Macro-F1, held-out test',
  'sealed_test.weighted_f1': 'Weighted F1, held-out test',
  val_macro_f1: 'Macro-F1, validation',
  val_weighted_f1: 'Weighted F1, validation',
  folds: 'Test periods',
  interval_coverage: 'Days inside the likely range',
  interval_coverage_target: 'Target for days inside the range',
  latency_ms: 'Time per forecast',
  mase: 'Error against a naive forecast (MASE, below 1 is better)',
  smape_pct: 'Typical daily error (sMAPE)',
  anomaly_prevalence: 'Share of unusual transactions in the test',
  event_recall: 'Unusual transactions found',
  event_recall_ci_low: 'Found, 95% interval from',
  event_recall_ci_high: 'Found, 95% interval to',
  false_alerts_per_user_month: 'False alerts per user and month',
  flag_rate: 'Share of transactions flagged',
  test_users: 'Simulated test users',
  next_date_mae_days: 'Error of the next date, in days',
  precision: 'Precision',
  recall: 'Recall',
};
const SHARES =
  /^(interval_coverage|anomaly_prevalence|event_recall|flag_rate|precision$|recall$|sealed_test|val_)/;

/** One manifest metric in words. An unknown key is shown as it is, not dropped. */
export function describeMetric(key: string, value: number): { label: string; text: string } {
  const type = /^event_recall_by_type\.(.+)$/.exec(key)?.[1];
  const label = type ? `Found: ${type.replace(/_/g, ' ')}` : (METRICS[key] ?? key);
  const text = SHARES.test(key)
    ? percent(value, 1)
    : key === 'smape_pct'
      ? `${value.toFixed(1)}%`
      : key === 'latency_ms'
        ? `${Math.round(value)} ms`
        : Number.isInteger(value)
          ? String(value)
          : value.toFixed(3);
  return { label, text };
}
