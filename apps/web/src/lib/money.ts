/**
 * Money formatting and parsing for INR amounts held as integer paise (minor units).
 *
 * Integer arithmetic only: amounts are safe integers, rounding uses quotient/remainder,
 * and no value is ever divided into a float. Grouping follows the Indian system
 * (1,23,45,678), and the minus sign is U+2212 for typography.
 */

export const MINUS = '−';
const RUPEE = '₹';

export type SignMode = 'auto' | 'always' | 'never';
export type PaiseMode = 'auto' | 'always' | 'never';

export interface FormatMoneyOptions {
  /** auto: "−" only for negatives (default) · always: "+"/"−" · never: absolute value */
  sign?: SignMode;
  /** auto: show paise only when non-zero (default) · always: two decimals · never: round to rupees */
  paise?: PaiseMode;
  /** Omit the ₹ symbol (e.g. in a column whose header already says ₹). */
  symbol?: boolean;
}

function assertMinor(minor: number): void {
  if (!Number.isSafeInteger(minor)) {
    throw new TypeError(`Money must be an integer number of paise; got ${minor}`);
  }
}

/** Round a non-negative integer quotient half-up (away from zero for the absolute value). */
function divRoundHalfUp(n: number, d: number): number {
  const q = Math.floor(n / d);
  const r = n - q * d;
  return r * 2 >= d ? q + 1 : q;
}

/** "1234567" → "12,34,567" (Indian grouping). Input is a non-negative integer. */
export function groupIndian(whole: number): string {
  const s = String(whole);
  if (s.length <= 3) return s;
  const last3 = s.slice(-3);
  const rest = s.slice(0, -3);
  return `${rest.replace(/\B(?=(\d{2})+(?!\d))/g, ',')},${last3}`;
}

function signPrefix(negative: boolean, isZero: boolean, mode: SignMode): string {
  if (mode === 'never' || isZero) return '';
  if (negative) return MINUS;
  return mode === 'always' ? '+' : '';
}

export interface MoneyParts {
  /** "−", "+" or "" according to the sign mode (zero is never signed). */
  sign: string;
  /** Whole rupees as an integer (already rounded half-up when paise are hidden). */
  rupees: number;
  /** Two-digit paise string, or null when not shown. */
  paise: string | null;
}

/** Split integer paise into display parts, with integer arithmetic only. */
export function moneyParts(
  minor: number,
  options: Pick<FormatMoneyOptions, 'sign' | 'paise'> = {},
): MoneyParts {
  assertMinor(minor);
  const { sign = 'auto', paise = 'auto' } = options;
  const abs = Math.abs(minor);
  let rupees: number;
  let p: string | null = null;
  if (paise === 'never') {
    rupees = divRoundHalfUp(abs, 100);
  } else {
    rupees = Math.floor(abs / 100);
    const rem = abs - rupees * 100;
    if (paise === 'always' || rem !== 0) p = String(rem).padStart(2, '0');
  }
  const isZero = rupees === 0 && (p === null || p === '00');
  return { sign: signPrefix(minor < 0, isZero, sign), rupees, paise: p };
}

/** Format integer paise as INR: formatMoney(48235000) → "₹4,82,350". */
export function formatMoney(minor: number, options: FormatMoneyOptions = {}): string {
  const { sign, rupees, paise } = moneyParts(minor, options);
  const body = paise === null ? groupIndian(rupees) : `${groupIndian(rupees)}.${paise}`;
  return `${sign}${options.symbol === false ? '' : RUPEE}${body}`;
}

const COMPACT_UNITS = [
  { paise: 100 * 1_00_00_000, suffix: 'Cr' }, // crore = 1,00,00,000 rupees
  { paise: 100 * 1_00_000, suffix: 'L' }, //      lakh  = 1,00,000 rupees
  { paise: 100 * 1_000, suffix: 'K' },
] as const;

/**
 * Short form for tight spaces: ₹4.8L, ₹1.2Cr, ₹45K (one decimal, half-up, ".0" trimmed).
 * Below ₹1,000 it falls back to whole rupees. Always pair with the full value in a tooltip.
 */
export function formatMoneyCompact(
  minor: number,
  options: Pick<FormatMoneyOptions, 'sign'> = {},
): string {
  assertMinor(minor);
  const negative = minor < 0;
  const abs = Math.abs(minor);
  let idx = COMPACT_UNITS.findIndex((u) => abs >= u.paise);
  if (idx === -1) return formatMoney(minor, { sign: options.sign, paise: 'never' });

  // Tenths of the unit, half-up. If rounding reaches 100 units (₹99,960 → "100K"), and a larger
  // unit exists, re-round in that unit instead ("1L"). Units grow by exactly 100×, so one step suffices.
  let tenths = divRoundHalfUp(abs * 10, COMPACT_UNITS[idx].paise);
  if (tenths >= 1000 && idx > 0) {
    idx -= 1;
    tenths = divRoundHalfUp(abs * 10, COMPACT_UNITS[idx].paise);
  }
  const whole = Math.floor(tenths / 10);
  const frac = tenths - whole * 10;
  const value = frac === 0 ? groupIndian(whole) : `${groupIndian(whole)}.${frac}`;
  return `${signPrefix(negative, false, options.sign ?? 'auto')}${RUPEE}${value}${COMPACT_UNITS[idx].suffix}`;
}

/**
 * Parse user input into integer paise. Accepts "₹4,82,350.50", "4,82,350", " 1200 ", "-50", "−50".
 * Returns null for anything that is not a plain amount with at most two decimals.
 */
export function parseMoney(input: string): number | null {
  const cleaned = input.trim().replace(/^₹\s*/, '').replace(/\s+/g, '');
  const m = /^([+\-−])?₹?(\d{1,3}(?:,\d{2,3})*|\d+)(?:\.(\d{1,2}))?$/.exec(cleaned);
  if (!m) return null;
  const [, sign, wholeRaw, fracRaw = ''] = m;
  const whole = Number(wholeRaw.replace(/,/g, ''));
  const frac = Number(fracRaw.padEnd(2, '0'));
  const minor = whole * 100 + frac;
  if (!Number.isSafeInteger(minor)) return null;
  return sign === '-' || sign === MINUS ? -minor : minor;
}
