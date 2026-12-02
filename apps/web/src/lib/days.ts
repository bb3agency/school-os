/**
 * Calendar days as `YYYY-MM-DD` text (docs/09 dates), worked out in UTC so the PC's time zone
 * never moves one. "Today" is the day in India, whatever the PC's clock says.
 */

/** Today in India (IST). */
export function todayInIndia(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

/** `YYYY-MM` of a day. */
export function monthOf(day: string): string {
  return day.slice(0, 7);
}

/** The month `by` months after `YYYY-MM`. */
export function shiftMonth(month: string, by: number): string {
  const [y, m] = month.split("-").map(Number) as [number, number];
  const index = y * 12 + (m - 1) + by;
  const year = Math.floor(index / 12);
  const mon = (index % 12) + 1;
  return `${String(year).padStart(4, "0")}-${String(mon).padStart(2, "0")}`;
}

/** Monday-first weekday (0 = Monday .. 6 = Sunday). */
export function weekdayOf(day: string): number {
  return (new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7;
}

/** The day `by` days after `day`. */
export function addDays(day: string, by: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + by);
  return date.toISOString().slice(0, 10);
}

/** The last day of `YYYY-MM`. */
export function monthEnd(month: string): string {
  return addDays(`${shiftMonth(month, 1)}-01`, -1);
}

/** The same day `by` months later; the 31st becomes the month's last day. */
export function addMonths(day: string, by: number): string {
  const month = shiftMonth(monthOf(day), by);
  const last = monthEnd(month);
  const same = `${month}${day.slice(7)}`;
  return same > last ? last : same;
}

/** The weeks (Monday to Sunday) that show `YYYY-MM`, with the days around it. */
export function monthWeeks(month: string): string[][] {
  const first = `${month}-01`;
  const last = monthEnd(month);
  const weeks: string[][] = [];
  for (let day = addDays(first, -weekdayOf(first)); day <= last; day = addDays(day, 7)) {
    weeks.push(Array.from({ length: 7 }, (_, index) => addDays(day, index)));
  }
  return weeks;
}
