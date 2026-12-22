/**
 * The school audit log's filters (FR-AUD-005, US-1001): what users type in the filter bar
 * (kept in the URL) and the API query built from it. The viewer (`GET /audit/events`) and the
 * CSV download (`GET /audit/export`) use the same query, so the file holds exactly the events
 * the filters select.
 */
import { typedDateToIso } from "@/lib/date-format";

export interface AuditFilters {
  actor?: string | undefined;
  action?: string | undefined;
  from?: string | undefined;
  to?: string | undefined;
}

export interface AuditQuery {
  actor?: string;
  action?: string;
  from?: string;
  to?: string;
}

/**
 * A typed date → YYYY-MM-DD (API): as the school writes dates (`01/06/2026`, `01-06-2026`, the
 * day first) or ISO, typed or linked (D56); anything else, and dates that do not exist, are
 * ignored.
 */
export function toIsoDate(value: string | undefined): string | undefined {
  return typedDateToIso(value ?? "") ?? undefined;
}

/** Midnight of a day in India time: the API needs an explicit offset on its time filters. */
function istMidnight(iso: string | undefined): string | undefined {
  return iso ? `${iso}T00:00:00+05:30` : undefined;
}

/** The day after a real YYYY-MM-DD date. */
function nextDay(iso: string | undefined): string | undefined {
  if (!iso) return undefined;
  const date = new Date(`${iso}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + 1);
  return date.toISOString().slice(0, 10);
}

/**
 * The API query for the filters: blank values and dates that are not real are left out. The
 * API's time range is `[from, to)`, so "To date" is sent as the next day's midnight (India
 * time) and the chosen day itself is included.
 */
export function auditQuery(filters: AuditFilters): AuditQuery {
  const from = istMidnight(toIsoDate(filters.from));
  const to = istMidnight(nextDay(toIsoDate(filters.to)));
  return {
    ...(filters.actor?.trim() ? { actor: filters.actor.trim() } : {}),
    ...(filters.action?.trim() ? { action: filters.action.trim() } : {}),
    ...(from ? { from } : {}),
    ...(to ? { to } : {}),
  };
}

/** As the API takes them: an action code ("auth.login") and a user's whole id. */
/** Not from lib/validation: that brings the form library into this page (NFR-PERF-030). */
const USER_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const ACTION_CODE = /^[a-z_]+(\.[a-z_]+)+$/;

/**
 * Filters typed in a form the API refuses (422, shown as "could not be loaded"): the screen says
 * what to type instead and asks nothing.
 */
export function auditFilterProblems(filters: AuditFilters): Array<"action" | "actor"> {
  const { action, actor } = auditQuery(filters);
  return [
    ...(action && !(ACTION_CODE.test(action) && action.length <= 100) ? ["action" as const] : []),
    ...(actor && !USER_ID.test(actor) ? ["actor" as const] : []),
  ];
}
