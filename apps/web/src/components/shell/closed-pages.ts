/**
 * Pages whose screens cannot say themselves that a role does not include them (FR-SHW-001): opened
 * by somebody else they were a list, or several, saying "We couldn't load this information". The
 * shell draws "You can't open this page" there instead. Most screens have words of their own that
 * name who to ask ("Fee records are shown only to the principal, accountant ..."); they are better
 * and stay: such a page is not listed here. Found by e2e/live-crawl.spec.ts.
 *
 * `reads` names the calls the page opens with; nav-access.test.ts checks for every role that the
 * page is closed exactly to those the API would refuse.
 */
export interface ClosablePage {
  href: string;
  permission: string | readonly string[];
  reads: readonly string[];
}

export const CLOSABLE_PAGES: readonly ClosablePage[] = [
  { href: "/imports", permission: "import.run", reads: ["GET /api/v1/imports"] },
  {
    href: "/register-photos",
    permission: "import.run",
    reads: ["GET /api/v1/extraction-batches"],
  },
  {
    href: "/certificates/tc-requests",
    permission: ["certificate.read", "certificate.issue", "certificate.approve"],
    reads: ["GET /api/v1/tc-requests"],
  },
  {
    href: "/attendance-eligibility",
    permission: "attendance_eligibility.read",
    reads: ["GET /api/v1/attendance-eligibility"],
  },
  {
    href: "/attendance-eligibility/condonations",
    permission: "attendance_eligibility.read",
    reads: ["GET /api/v1/attendance-condonations"],
  },
  {
    href: "/attendance-eligibility/letters",
    permission: "attendance_eligibility.read",
    reads: ["GET /api/v1/attendance-letters"],
  },
  {
    href: "/exam-schedule/rooms",
    permission: "exam.schedule.read",
    reads: ["GET /api/v1/exam-rooms"],
  },
  { href: "/audit", permission: "audit.read", reads: ["GET /api/v1/audit/events"] },
  {
    href: "/support",
    permission: "support.ticket.create",
    reads: ["GET /api/v1/support/tickets"],
  },
  {
    href: "/certificates",
    permission: ["certificate.read", "certificate.issue", "certificate.approve"],
    reads: ["GET /api/v1/certificates"],
  },
  {
    href: "/change-requests",
    permission: ["student.identity_change.request", "student.identity_change.approve"],
    reads: ["GET /api/v1/change-requests"],
  },
  {
    href: "/fees/reconcile/online",
    permission: ["fee.reconcile", "finance.read"],
    reads: ["GET /api/v1/fees/reconciliation/online"],
  },
  {
    href: "/settings/billing",
    permission: "tenant.billing.read",
    reads: ["GET /api/v1/tenant/billing"],
  },
  {
    href: "/findings",
    permission: "dq.findings.read",
    reads: ["GET /api/v1/dq/findings", "GET /api/v1/dq/summary"],
  },
  {
    href: "/findings/rules",
    permission: "dq.findings.read",
    reads: ["GET /api/v1/dq/rules"],
  },
  {
    href: "/findings/readiness",
    permission: "dq.readiness.read",
    reads: ["GET /api/v1/dq/readiness/{profile_key}"],
  },
  {
    href: "/findings/readiness/apaar-board",
    permission: "dq.readiness.read",
    reads: ["GET /api/v1/dq/apaar-board"],
  },
  {
    href: "/findings/readiness/follow-ups",
    permission: "dq.readiness.read",
    reads: ["GET /api/v1/dq/readiness/{profile_key}/follow-ups"],
  },
  {
    href: "/findings/calendar",
    permission: "dq.readiness.read",
    reads: ["GET /api/v1/dq/calendar"],
  },
  {
    href: "/findings/udise-todo",
    permission: "dq.readiness.read",
    reads: ["GET /api/v1/dq/udise-todo"],
  },
];

/**
 * The pages closed to the holder of `permissions`. Unknown permissions (null) and a paused school
 * (none at all; its banner says why) close nothing.
 */
export function closedPages(permissions: readonly string[] | null): string[] {
  if (permissions === null || permissions.length === 0) return [];
  return CLOSABLE_PAGES.filter(
    ({ permission }) =>
      !(typeof permission === "string" ? [permission] : permission).some((key) =>
        permissions.includes(key),
      ),
  ).map((page) => page.href);
}
