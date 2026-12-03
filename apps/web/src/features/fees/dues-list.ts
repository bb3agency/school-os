import { addDays } from "@/lib/days";
import { toPaise, type Dues } from "./data";

/**
 * Narrowing and ordering the dues list in the browser (FR-UI-072). The API returns every
 * overdue account of the chosen class and years at once, so "whom do I call today" needs no
 * second request. What is typed (a name) stays in memory; the rest are fixed words that may be
 * in the address and in a saved view (SEC-008).
 */
export type DuesRow = Dues["rows"][number];

export const FOLLOWUP_FILTERS = ["broken", "due", "none", "paused"] as const;
export type FollowupFilter = (typeof FOLLOWUP_FILTERS)[number];
export const DUES_ORDERS = ["oldest", "largest", "class"] as const;
export type DuesOrder = (typeof DUES_ORDERS)[number];

export function isFollowupFilter(value: string | undefined): value is FollowupFilter {
  return (FOLLOWUP_FILTERS as readonly string[]).includes(value ?? "");
}

export function isDuesOrder(value: string | undefined): value is DuesOrder {
  return (DUES_ORDERS as readonly string[]).includes(value ?? "");
}

/** The same days the API counts with: no contact, or the last one before `days` days ago. */
export function noRecentContact(row: DuesRow, asOf: string, days: number): boolean {
  return !row.last_contact_on || row.last_contact_on < addDays(asOf, -days);
}

const fold = (text: string) => text.normalize("NFC").toLocaleLowerCase("en-IN");

export function narrowDues(
  rows: readonly DuesRow[],
  {
    text = "",
    followup,
    order = "oldest",
    asOf,
    noContactDays,
  }: {
    text?: string;
    followup?: FollowupFilter | undefined;
    order?: DuesOrder | undefined;
    asOf: string;
    noContactDays: number;
  },
): DuesRow[] {
  const words = fold(text.trim()).split(/\s+/).filter(Boolean);
  const kept = rows.filter((row) => {
    if (followup === "broken" && row.promise_status !== "broken") return false;
    if (followup === "due" && row.promise_status !== "due") return false;
    if (followup === "paused" && !row.paused_until) return false;
    if (followup === "none" && !noRecentContact(row, asOf, noContactDays)) return false;
    if (words.length === 0) return true;
    const all = fold(`${row.display_name ?? ""} ${row.admission_no ?? ""}`);
    return words.every((word) => all.includes(word));
  });
  if (order === "largest") {
    return kept.sort((a, b) => (toPaise(b.overdue) ?? 0) - (toPaise(a.overdue) ?? 0));
  }
  if (order === "class") {
    return kept.sort((a, b) =>
      (a.class_section ?? "").localeCompare(b.class_section ?? "", "en-IN", { numeric: true }),
    );
  }
  return kept;
}
