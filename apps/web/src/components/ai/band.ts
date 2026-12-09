/**
 * The categoriser's decision band → UI wording (DESIGN_DIRECTION §8). The label follows the model's
 * own ConfidenceBand rather than a separate threshold on the raw score, so the UI never disagrees
 * with the decision the backend already made.
 */
export type Band = 'auto_apply' | 'review' | 'suggest_only';
export type ConfidenceLabel = 'High' | 'Medium' | 'Low';

export const BAND_LABEL: Record<Band, ConfidenceLabel> = {
  auto_apply: 'High',
  review: 'Medium',
  suggest_only: 'Low',
};

const BANDS = new Set<string>(Object.keys(BAND_LABEL));

/** The API types `band` as a string; anything unknown is treated as "not applied". */
export function asBand(band: string): Band {
  return BANDS.has(band) ? (band as Band) : 'suggest_only';
}

/** "0.87": two decimals, for the hover/focus detail only. Never shown as a percentage of certainty. */
export function formatConfidence(confidence: number): string {
  return Math.min(Math.max(confidence, 0), 1).toFixed(2);
}

export interface NGram {
  kind: 'word' | 'char';
  text: string;
}

/**
 * The model explains a prediction with its top TF-IDF features, named `word__amazon` or
 * `char__cha`. Word features read as words; character n-grams are shown in mono with spaces
 * made visible.
 */
export function parseFeature(feature: string): NGram {
  const m = /^(word|char)(?:_wb)?__(.*)$/s.exec(feature);
  if (!m) return { kind: 'word', text: feature };
  return { kind: m[1] as NGram['kind'], text: m[2] };
}

export const showSpaces = (s: string) => s.replace(/ /g, '␣');
