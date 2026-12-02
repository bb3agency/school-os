import { fromPaise, toPaise } from "./data";
import type { CollectionRegister } from "./period";

/**
 * The collections report as a picture (FR-UI-021): which days or months to draw and which earlier
 * period to compare with. Amounts are added in paise; dates are the API's IST calendar days.
 */

/** Past this many days a bar for each is thinner than a hair: one bar a month instead. */
export const MAX_DAY_BARS = 62;

const DAY_MS = 24 * 60 * 60 * 1000;

const asDate = (day: string) => new Date(`${day}T00:00:00Z`);
const asDay = (date: Date) => date.toISOString().slice(0, 10);

/** Calendar days from `from` to `to`, both counted. */
export function daysBetween(from: string, to: string): number {
  return Math.round((asDate(to).getTime() - asDate(from).getTime()) / DAY_MS) + 1;
}

export interface CollectionBucket {
  /** `YYYY-MM-DD`, or `YYYY-MM` when `by` is "month". */
  id: string;
  paise: number;
  /** The API's kind of amount ("1250.50"), for the same formatting as the rest of the page. */
  amount: string;
}

/** Every day (or month) of the period in order, the ones without receipts as zero. */
export function collectionBuckets(
  byDay: CollectionRegister["by_day"],
  from: string,
  to: string,
): { by: "day" | "month"; buckets: CollectionBucket[] } {
  const days = daysBetween(from, to);
  if (!Number.isFinite(days) || days < 1) return { by: "day", buckets: [] };
  const by = days > MAX_DAY_BARS ? "month" : "day";
  const sums = new Map<string, number>();
  for (let index = 0; index < days; index += 1) {
    const day = asDay(new Date(asDate(from).getTime() + index * DAY_MS));
    sums.set(by === "day" ? day : day.slice(0, 7), 0);
  }
  for (const row of byDay) {
    const id = by === "day" ? row.date : row.date.slice(0, 7);
    if (sums.has(id)) sums.set(id, (sums.get(id) ?? 0) + (toPaise(row.net) ?? 0));
  }
  return {
    by,
    buckets: [...sums].map(([id, paise]) => ({ id, paise, amount: fromPaise(paise) })),
  };
}

/**
 * The period to compare with: from the first of a month, the same dates of the month before
 * (fees come in by the month); otherwise the same number of days just before.
 */
export function earlierPeriod(from: string, to: string): { from: string; to: string } | null {
  const days = daysBetween(from, to);
  if (!Number.isFinite(days) || days < 1) return null;
  if (from.endsWith("-01") && from.slice(0, 7) === to.slice(0, 7)) {
    const start = asDate(from);
    const first = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() - 1, 1));
    const last = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), 0));
    // A whole month is compared with a whole month, also 28 days with 31.
    const monthEnd = asDay(new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0)));
    const day = to === monthEnd ? last.getUTCDate() : Math.min(days, last.getUTCDate());
    return { from: asDay(first), to: `${asDay(first).slice(0, 8)}${String(day).padStart(2, "0")}` };
  }
  const start = asDate(from).getTime();
  return { from: asDay(new Date(start - days * DAY_MS)), to: asDay(new Date(start - DAY_MS)) };
}
