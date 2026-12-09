/** Display helpers for text and dates (money lives in money.ts). */
import { format, parseISO } from 'date-fns';

/** "swiggy instamart" → "Swiggy Instamart". Normalised merchants are lower-case in the API. */
export function titleCase(s: string): string {
  return s.replace(/\b\p{L}/gu, (c) => c.toUpperCase());
}

/** The best human name for a transaction: normalised merchant, else raw text, else description. */
export function merchantName(t: {
  merchant_norm?: string | null;
  merchant_raw?: string | null;
  description?: string | null;
}): string {
  if (t.merchant_norm) return titleCase(t.merchant_norm);
  return t.merchant_raw || t.description || 'Transaction';
}

/** A yyyy-MM-dd day string from the API, read as a local calendar day (not UTC midnight). */
export const parseDay = (day: string): Date => parseISO(day);

export const fmtDay = (d: Date | string, pattern = 'd MMM') =>
  format(typeof d === 'string' ? parseISO(d) : d, pattern);
