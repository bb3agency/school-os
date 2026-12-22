import type { Locale } from "@/i18n/routing";
import {
  formatDisplayDate,
  formatDisplayDateTime,
  schoolDateFormat,
  type DateFormat,
} from "./date-format";
import { addDays } from "./days";

/**
 * Indian conventions (PRD §8): dates in the school's date format (DD/MM/YYYY by default,
 * FR-TEN-012), times in IST, rupees with lakh/crore grouping. Digits stay Latin in both
 * languages, as on school registers.
 */
const NUMBER_LOCALE: Record<Locale, string> = { en: "en-IN", te: "te-IN" };

/** `2026-06-01` or an RFC 3339 timestamp → `01/06/2026` (IST; the school's date format). */
export function formatDate(
  value: string | null | undefined,
  format: DateFormat = schoolDateFormat(),
): string | null {
  return formatDisplayDate(value, format);
}

/**
 * The last day of a billed period (FR-DDA-152). The billing API's `period_end` is the first day
 * not billed; the invoice itself names the day before it.
 */
export function formatLastDay(periodEnd: string | null | undefined): string | null {
  return periodEnd ? formatDate(addDays(periodEnd, -1)) : null;
}

/** RFC 3339 timestamp → `01/06/2026 14:05` (IST, 24-hour; the school's date format). */
export function formatDateTime(
  value: string | null | undefined,
  format: DateFormat = schoolDateFormat(),
): string | null {
  return formatDisplayDateTime(value, format);
}

/** "Thursday, 3 December 2026" in India, in the reader's language (the home's first line). */
export function todayInWords(locale: Locale, now = new Date()): string {
  return new Intl.DateTimeFormat(NUMBER_LOCALE[locale], {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    numberingSystem: "latn",
    timeZone: "Asia/Kolkata",
  }).format(now);
}

/** `2026-11` → `November 2026` in the reader's language. */
export function formatMonth(value: string, locale: Locale): string {
  return new Intl.DateTimeFormat(NUMBER_LOCALE[locale], {
    month: "long",
    year: "numeric",
    numberingSystem: "latn",
    timeZone: "UTC",
  }).format(new Date(`${value}-01T00:00:00Z`));
}

/** Decimal string from the API (numeric(14,2)) → `₹1,23,456.00`. */
export function formatInr(
  value: string | number | null | undefined,
  locale: Locale,
): string | null {
  if (value === null || value === undefined || value === "") return null;
  const amount = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(amount)) return null;
  return new Intl.NumberFormat(NUMBER_LOCALE[locale], {
    style: "currency",
    currency: "INR",
    numberingSystem: "latn",
  }).format(amount);
}

/**
 * `part` of `whole` in whole per cent, half up, but never "100" while something is still
 * missing (199 of 200 is 99). Multiplied first: (23 / 40) * 100 is 57.49999… in floating point.
 */
export function wholePercent(part: number, whole: number): number {
  const percent = Math.round((part * 100) / whole);
  return part < whole ? Math.min(percent, 99) : percent;
}

export function formatCount(value: number | null | undefined, locale: Locale): string | null {
  if (value === null || value === undefined || !Number.isFinite(value)) return null;
  return new Intl.NumberFormat(NUMBER_LOCALE[locale], { numberingSystem: "latn" }).format(value);
}

/** ["Owner", "Principal"] → "Owner and Principal" in the reader's language. */
export function formatList(items: readonly string[], locale: Locale): string {
  return new Intl.ListFormat(NUMBER_LOCALE[locale], { style: "long", type: "conjunction" }).format(
    items,
  );
}

const BYTE_UNITS = ["byte", "kilobyte", "megabyte", "gigabyte", "terabyte"] as const;

export function formatBytes(value: number | null | undefined, locale: Locale): string | null {
  if (value === null || value === undefined || !Number.isFinite(value) || value < 0) return null;
  // From a kilobyte up: "831 byte" is no size anybody compares.
  let unitIndex = 1;
  let amount = value === 0 ? 0 : Math.max(0.1, value / 1024);
  while (amount >= 1024 && unitIndex < BYTE_UNITS.length - 1) {
    amount /= 1024;
    unitIndex += 1;
  }
  return new Intl.NumberFormat(NUMBER_LOCALE[locale], {
    style: "unit",
    unit: BYTE_UNITS[unitIndex] ?? "byte",
    unitDisplay: "short",
    maximumFractionDigits: 1,
    numberingSystem: "latn",
  }).format(amount);
}
