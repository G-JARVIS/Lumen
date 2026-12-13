/**
 * Day ranges → API query strings. Two shapes exist in the API:
 * - /analytics/daily and /analytics/flows take local calendar days (`yyyy-MM-dd`, inclusive) and
 *   bucket them in the user's timezone on the server;
 * - summary, category-breakdown, monthly-trend and /transactions take instants and compare with
 *   `occurred_at >= start` / `<= end`, so a bare date as `end_date` would drop most of that day.
 *   Those get local midnight → local end of day, with the offset written out.
 *
 * Known gap: /auth/me does not expose the user's timezone, so instant ranges use the browser's.
 */
import {
  endOfDay,
  format,
  getDate,
  getDaysInMonth,
  setDate,
  startOfDay,
  startOfMonth,
  subMonths,
} from 'date-fns';

export interface DayRange {
  from: Date;
  to: Date;
}

const ISO_LOCAL = "yyyy-MM-dd'T'HH:mm:ss.SSSxxx";

/** For date-time query params: [local 00:00:00.000, local 23:59:59.999] with the UTC offset. */
export const toInstantRange = (r: DayRange) => ({
  start_date: format(startOfDay(r.from), ISO_LOCAL),
  end_date: format(endOfDay(r.to), ISO_LOCAL),
});

/** For calendar-day query params (/analytics/daily, /analytics/flows). */
export const toDayRange = (r: DayRange) => ({
  start_date: format(r.from, 'yyyy-MM-dd'),
  end_date: format(r.to, 'yyyy-MM-dd'),
});

export const monthToDate = (today: Date): DayRange => ({ from: startOfMonth(today), to: today });

/**
 * The same days of the previous month (1st → today's day-of-month, clamped to that month's
 * length), so "spent this month" compares like with like.
 */
export function sameDaysLastMonth(today: Date): DayRange {
  const prev = subMonths(startOfMonth(today), 1);
  const day = Math.min(getDate(today), getDaysInMonth(prev));
  return { from: prev, to: setDate(prev, day) };
}

/** Today as `yyyy-MM-dd` in local time (the default and the maximum of the form date fields). */
export const todayLocal = () => format(new Date(), 'yyyy-MM-dd');

/** A date picked today records the current time; another day records local noon of that day. */
export function occurredAtFor(date: string): string {
  if (date === todayLocal()) return new Date().toISOString();
  const [y, m, d] = date.split('-').map(Number);
  return new Date(y, m - 1, d, 12, 0, 0).toISOString();
}

/** `yyyy-MM-dd` ↔ local Date at midnight (URL params). */
export const dayParam = (d: Date) => format(d, 'yyyy-MM-dd');
export function parseDayParam(s: string | null): Date | null {
  if (!s || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return null;
  const [y, m, d] = s.split('-').map(Number);
  const out = new Date(y, m - 1, d);
  return out.getMonth() === m - 1 ? out : null;
}
