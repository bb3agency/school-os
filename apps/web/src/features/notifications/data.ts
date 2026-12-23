import type { components } from "@schoolos/api-client";
import type { IconName } from "@/components/ui/Icon";
import { formatDate } from "@/lib/format";

/** Notification helpers (FR-NOT-001). Plain module: no React, safe for tests. */

export type Notification = components["schemas"]["NotificationOut"];

export const NOTIFICATION_KEYS = {
  all: ["staff", "notifications"],
  unread: ["staff", "notifications", "unread-count"],
  latest: ["staff", "notifications", "latest"],
  list: (unreadOnly: boolean) => ["staff", "notifications", "list", unreadOnly] as const,
} as const;

/** Normal polling interval of the bell (the badge is not urgent). */
export const BELL_POLL_MS = 60_000;
/** Longest wait between polls while the server keeps failing. */
export const BELL_MAX_POLL_MS = 15 * 60_000;

/**
 * Wait before the next unread-count poll: every minute, doubling after each failure in a row
 * (1, 2, 4, 8 … minutes, at most 15) so a struggling server or a patchy office connection is
 * not hammered. Polling stops while the tab is hidden (TanStack Query pauses intervals in the
 * background and refetches when the tab is visible again) and after 401/403 (signed out or
 * the school is paused).
 */
export function bellPollDelay(consecutiveFailures: number): number {
  const factor = 2 ** Math.min(Math.max(consecutiveFailures, 0), 10);
  return Math.min(BELL_POLL_MS * factor, BELL_MAX_POLL_MS);
}

/** Screens that notifications may open. Other resource types are shown without a link. */
const LINKS: Record<string, (id: string, item: LinkSource) => string> = {
  change_request: (id) => `/change-requests/${id}`,
  // US-1102: TC approvals and decisions open the certificate.
  certificate: (id) => `/certificates/${id}`,
  dq_run: (id) => `/findings/runs/${id}`,
  breakglass_grant: (id) => `/break-glass/${id}`,
  export: (id) => `/exports/${id}`,
  // FR-ADM-001: the full data export has one screen (status, download, history).
  tenant_export: () => "/settings/data-export",
  import_batch: (id) => `/imports/${id}`,
  extraction_batch: (id) => `/register-photos/${id}`,
  // document.quarantined: the document screen explains why the file was blocked.
  document: (id) => `/documents/${id}`,
  // M4: a circular's reading is ready or needs manual review; a task was given or is due.
  circular: (id) => `/circulars/${id}`,
  // A task whose owner left (FR-DDA-165) is not among the reader's own.
  task: (_id, item) => (item.template_key === "task.owner_left" ? "/tasks?view=all" : "/tasks"),
  // M5 (FR-EW-006): a flag was raised, given to you or is overdue.
  insight_flag: (id) => `/flags/${id}`,
  // M6 (FR-TALLY-009): a Tally agent went silent; the connector screen shows its status.
  tally_device: () => "/settings/tally",
  // R2-1C (FR-MSG-007, FR-MSG-021): sending paused, or a template moved out of utility.
  messaging_account: () => "/settings/whatsapp",
  // R2-2D (FR-PAY-010..012): online payments stopped or expiring; refunds that failed and the
  // morning's exceptions are on the online reconciliation screen.
  payment_connection: () => "/settings/payments",
  fee_refund: () => "/fees/reconcile/online",
  fee_reconciliation_run: () => "/fees/reconcile/online",
  // FR-DDA-553: the school's UPI ID or payee name was changed (owner and principal).
  upi_settings: () => "/settings/upi",
  // R3-1B (ADR-0050): a breach duty is due or overdue, or SchoolOS reported a breach.
  breach_record: (id) => `/privacy/breaches/${id}`,
  // FC-12 (ADR-0059): a legal hold is due for review; the holds list shows it.
  legal_hold: () => "/privacy/holds",
  // FA-05 (FR-BRF-010): the Monday notice opens that week's stored brief.
  weekly_brief: (id) => `/brief?week=${id}`,
  // FC-01 (FR-COMP-011): a school certificate lapses soon or has lapsed.
  compliance_certificate: () => "/compliance",
  // FC-09 (FR-COMP-051): a safety check falls due soon or is overdue.
  compliance_check: () => "/compliance/checks",
  // FC-05 (FR-CMT-018): a committee term ends or its next meeting is due.
  committee: (id) => `/compliance/committees/${id}`,
  // FR-WEL-013: the staff wellbeing training reminder.
  wellbeing_session: () => "/compliance/wellbeing",
  // ADR-0067 (FR-STF-018): a staff verification is due for re-verification; the person's page.
  staff_member: (id) => `/staff-register/${id}`,
  // FC-10 (FR-COMP-061): a policy review is due; (FR-COMP-064) a member is asked to read one.
  compliance_policy: (id) => `/compliance/policies/${id}`,
  compliance_policy_ack: () => "/compliance/acknowledge",
  // R2-1B (FR-FEE-026): a waiting fee request opens the approvals inbox; a decided one opens the
  // student's fee account, where the maker reads the decision and its reason (WF-01).
  fee_request: (_id, item) => {
    const account = item.params?.["account_id"];
    return item.template_key === "fee.request_decided" &&
      typeof account === "string" &&
      UUID.test(account)
      ? `/fees/accounts/${account}`
      : "/fees/approvals";
  },
  // R3-1D (FR-RDY-006; ADR-0053): a portal window is closing (resource id: the academic year).
  portal_calendar: () => "/findings/calendar",
  // FT-14 (FR-ATT-023, FR-MRK-023): a reminder to finish a section's attendance or marks.
  section: (_id, item) => (item.params?.["kind"] === "attendance" ? "/attendance" : "/marks"),
  // F12 (ADR-0077, FR-IAM-028): a colleague's sign-in was paused; their staff account screen
  // offers "Unlock sign-in" (the resource id is the staff member's user id).
  staff_account: (id) => `/settings/users/${id}`,
  // FR-WALK-006: SchoolOS answered a support ticket.
  support_ticket: (id) => `/support/${id}`,
};

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Screens for notifications about a list rather than one record: they carry no resource id
 * (counts only, e.g. the daily privacy reminder) and always open the same screen.
 */
const LIST_LINKS: Record<string, string> = {
  // R3-1A (FR-DPDP-006): the daily "privacy requests to answer" reminder.
  privacy_request_list: "/privacy/requests",
  // ADR-0061 (FR-ENQ-018): admission follow-ups due today or overdue (counts only).
  admissions_desk: "/admissions/today",
  // FR-CERT-045 (Q4-1, D103): the daily overdue TC request count opens the TC request log.
  tc_request_list: "/certificates/tc-requests",
  // Wave F10 (FR-FEE-266..275): families that now qualify under the sibling rule (counts only).
  fee_sibling_suggestions: "/fees/siblings",
  // ADR-0038 follow-up, FR-PLT-021 (D57): AI answer quota and plan-limit alerts open the plan
  // and billing page, where the counts are shown (owner and principal hold tenant.billing.read).
  plan_billing: "/settings/billing",
};

type LinkSource = Pick<Notification, "resource_type" | "resource_id"> &
  Partial<Pick<Notification, "template_key" | "params">>;

export function notificationHref(item: LinkSource) {
  if (item.resource_type && item.resource_type in LIST_LINKS) {
    return LIST_LINKS[item.resource_type] ?? null;
  }
  if (!item.resource_type || !item.resource_id || !UUID.test(item.resource_id)) return null;
  const link = LINKS[item.resource_type];
  return link ? link(item.resource_id, item) : null;
}

/** What a notification is about: a word and an icon, so a list is scanned without reading it. */
const TOPIC_ICONS = {
  requests: "swap",
  certificates: "receipt",
  checks: "checkCircle",
  supportAccess: "key",
  exports: "file",
  imports: "upload",
  documents: "folder",
  circulars: "megaphone",
  followUp: "flag",
  attendance: "check",
  marks: "chart",
  messages: "message",
  fees: "creditCard",
  privacy: "lock",
  compliance: "shieldCheck",
  staff: "users",
  calendar: "calendar",
  admissions: "clipboard",
  brief: "chart",
  plan: "receipt",
  support: "lifeBuoy",
  other: "bell",
} as const satisfies Record<string, IconName>;

export type NotificationTopic = keyof typeof TOPIC_ICONS;
export const NOTIFICATION_TOPICS = Object.keys(TOPIC_ICONS) as NotificationTopic[];

const TOPICS: Record<string, NotificationTopic> = {
  change_request: "requests",
  certificate: "certificates",
  tc_request_list: "certificates",
  dq_run: "checks",
  portal_calendar: "calendar",
  breakglass_grant: "supportAccess",
  export: "exports",
  tenant_export: "exports",
  import_batch: "imports",
  extraction_batch: "imports",
  document: "documents",
  circular: "circulars",
  task: "circulars",
  insight_flag: "followUp",
  tally_device: "fees",
  payment_connection: "fees",
  fee_refund: "fees",
  fee_request: "fees",
  fee_reconciliation_run: "fees",
  upi_settings: "fees",
  fee_sibling_suggestions: "fees",
  messaging_account: "messages",
  breach_record: "privacy",
  legal_hold: "privacy",
  privacy_request_list: "privacy",
  compliance_certificate: "compliance",
  compliance_check: "compliance",
  compliance_policy: "compliance",
  compliance_policy_ack: "compliance",
  committee: "compliance",
  wellbeing_session: "compliance",
  staff_member: "staff",
  staff_account: "staff",
  weekly_brief: "brief",
  admissions_desk: "admissions",
  plan_billing: "plan",
  support_ticket: "support",
};

export function topicOf(item: LinkSource): { id: NotificationTopic; icon: IconName } {
  const id =
    item.resource_type === "section"
      ? item.params?.["kind"] === "attendance"
        ? "attendance"
        : "marks"
      : ((item.resource_type ? TOPICS[item.resource_type] : undefined) ?? "other");
  return { id, icon: TOPIC_ICONS[id] };
}

/** Today and yesterday in India, as the day headings write them. */
export function recentDays(): { today: string | null; yesterday: string | null } {
  const now = new Date();
  const before = new Date(now.getTime() - 24 * 60 * 60 * 1000);
  return { today: formatDate(now.toISOString()), yesterday: formatDate(before.toISOString()) };
}

/** So many of one kind in a day become one line that opens (FR-FIT-131). */
export const SAME_KIND_FROM = 3;

/**
 * A day's notices with the ones of the same kind together: five "New task for you" are one line,
 * where the newest of them stood. Fewer than three stay as they are.
 */
export function sameKindTogether(items: readonly Notification[]): Notification[][] {
  const kinds = new Map<string, Notification[]>();
  for (const item of items) {
    const key = `${item.template_key}|${item.title}`;
    kinds.set(key, [...(kinds.get(key) ?? []), item]);
  }
  const out: Notification[][] = [];
  for (const item of items) {
    const kind = kinds.get(`${item.template_key}|${item.title}`) ?? [item];
    if (kind.length < SAME_KIND_FROM) out.push([item]);
    else if (kind[0] === item) out.push(kind);
  }
  return out;
}

export interface DayGroup {
  /** The day as shown (school date format, IST). */
  day: string;
  items: Notification[];
}

/** Newest-first notifications grouped by their day (IST), keeping the API's order. */
export function groupByDay(rows: readonly Notification[]): DayGroup[] {
  const groups: DayGroup[] = [];
  for (const item of rows) {
    const day = formatDate(item.created_at) ?? "";
    const last = groups.at(-1);
    if (last && last.day === day) last.items.push(item);
    else groups.push({ day, items: [item] });
  }
  return groups;
}
