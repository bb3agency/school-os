import { describe, expect, it } from "vitest";
import { closedPlatformPages, platformNavGroups, visiblePlatformNav } from "./PlatformShell";
import routeMap from "./route-permissions.json";
import { SCHOOL_ACTIONS } from "./school-actions";
import { SCHOOL_SUBPAGES } from "./school-subpages";
import {
  type NavTranslate,
  type SchoolFeatures,
  closedSchoolPages,
  schoolNavGroups,
  visibleSchoolNav,
} from "./SchoolShell";

/**
 * FR-UX-NAV-001 (wave F13, D99): the sidebars and the palette offer a page exactly to the roles
 * the API lets use it.
 *
 * `route-permissions.json` is generated from the FastAPI app (`make route-permissions`; a pytest
 * freshness test keeps it current): each route's `require`/`require_any`/`require_platform`
 * permissions and whether a class/section-scoped grant passes, plus the grants of every system
 * role (`app/authz/roles.yaml`) and operator role (`app/platform/roles.yaml`).
 *
 * LANDING names, for every page an entry opens, the calls that make the page useful: one or more
 * alternatives (a reader's view, a setter's view, ...), each a list of routes that must ALL be
 * allowed. For every role: an entry it sees must open a page it can land on, and a page it can
 * land on must be offered (the reverse check).
 */

type Grants = Record<string, "school" | "scoped">;
interface RouteRule {
  any_of: string[];
  school_wide: boolean;
}
const ROUTES = routeMap.routes as Record<string, RouteRule>;
const ROLES = routeMap.roles as Record<string, Grants>;
const OPERATOR_ROLES = routeMap.operator_roles as Record<string, string[]>;

type Landing = ReadonlyArray<readonly string[]>;
const SECTIONS = "GET /api/v1/sections";
const READINESS = "GET /api/v1/dq/readiness/{profile_key}";

/** School pages: href -> alternatives of routes. */
const SCHOOL_LANDING: Record<string, Landing> = {
  "/": [["GET /api/v1/me"]],
  "/brief": [["GET /api/v1/brief/weekly"]],
  "/go-live": [["GET /api/v1/go-live"]],
  "/follow-up-counts": [["GET /api/v1/insights/counts"]],
  "/students": [["POST /api/v1/students/search"]],
  "/admissions": [["GET /api/v1/admissions/overview", "POST /api/v1/admissions/enquiries/search"]],
  "/admissions/reports": [["GET /api/v1/admissions/reports"]],
  // The desk's switch (admissions_enabled) is a school setting: PATCH /tenant.
  "/admissions/settings": [["PATCH /api/v1/tenant"]],
  "/consents": [["GET /api/v1/consents/summary"]],
  "/imports": [["GET /api/v1/imports"]],
  "/register-photos": [["GET /api/v1/extraction-batches"]],
  "/documents": [["GET /api/v1/documents"]],
  "/certificates": [["GET /api/v1/certificates"]],
  "/registers": [["GET /api/v1/registers/certificates"]],
  "/attendance": [[SECTIONS, "GET /api/v1/sections/{section_id}/attendance"]],
  "/marks": [
    ["GET /api/v1/exams", SECTIONS, "GET /api/v1/sections/{section_id}/exams/{exam_id}/marks"],
    ["GET /api/v1/exams", "POST /api/v1/exams"],
  ],
  "/completeness": [["GET /api/v1/completeness/attendance"]],
  "/report-cards": [[SECTIONS, "GET /api/v1/sections/{section_id}/results"]],
  "/hpc": [["GET /api/v1/hpc/formats", SECTIONS, "GET /api/v1/sections/{section_id}/hpc/progress"]],
  // The switch (PATCH /tenant) or each class's stage format (hpc.setup).
  "/hpc/setup": [
    ["PATCH /api/v1/tenant"],
    [
      "GET /api/v1/academic-years/{year_id}/hpc-formats",
      "PUT /api/v1/academic-years/{year_id}/classes/{class_id}/hpc-format",
    ],
  ],
  "/staff-register": [["GET /api/v1/staff-register"]],
  // The register's switch (staff_register_enabled) is a school setting: PATCH /tenant.
  "/staff-register/settings": [["PATCH /api/v1/tenant"]],
  "/ptm": [["GET /api/v1/ptm-events"]],
  "/year-end": [[SECTIONS, "GET /api/v1/sections/{section_id}/year-results"]],
  "/exam-schedule": [["GET /api/v1/exams", "GET /api/v1/invigilation-duties/mine"]],
  "/attendance-eligibility": [["GET /api/v1/attendance-eligibility"]],
  "/flags": [["GET /api/v1/insights/flags"]],
  "/findings": [["GET /api/v1/dq/findings"]],
  "/findings/readiness": [[READINESS]],
  "/students/board-candidates": [
    [
      "GET /api/v1/sections/{section_id}/board-candidates",
      "PUT /api/v1/sections/{section_id}/board-candidates",
    ],
    ["GET /api/v1/sections/{section_id}/board-candidates", READINESS],
  ],
  "/students/senior-subjects": [
    [
      "GET /api/v1/sections/{section_id}/senior-subjects",
      "PUT /api/v1/sections/{section_id}/senior-subjects",
    ],
    ["GET /api/v1/sections/{section_id}/senior-subjects", READINESS],
  ],
  "/students/senior-precheck": [
    ["GET /api/v1/senior-secondary/precheck", "PUT /api/v1/sections/{section_id}/senior-subjects"],
    ["GET /api/v1/senior-secondary/precheck", READINESS],
  ],
  "/students/senior-streams": [
    ["GET /api/v1/senior-secondary/streams", "POST /api/v1/senior-secondary/streams"],
  ],
  "/marks/board-marks": [["GET /api/v1/board-marks"]],
  "/marks/second-exam": [
    [
      "GET /api/v1/sections/{section_id}/second-exam",
      "PUT /api/v1/sections/{section_id}/second-exam",
    ],
    [
      "GET /api/v1/sections/{section_id}/second-exam",
      "GET /api/v1/exports/second-exam/{profile_key}/sheet",
    ],
  ],
  "/findings/udise-todo": [["GET /api/v1/dq/udise-todo"]],
  "/findings/calendar": [["GET /api/v1/dq/calendar"]],
  "/findings/udise-corrections": [["GET /api/v1/dq/udise-corrections"]],
  "/findings/fix-letters": [["GET /api/v1/dq/readiness/{profile_key}/fix-letters"]],
  "/change-requests": [["GET /api/v1/change-requests"]],
  "/apaar": [["GET /api/v1/apaar/consents/summary", "GET /api/v1/apaar/consents"]],
  "/exports": [
    ["GET /api/v1/exports", "POST /api/v1/exports"],
    ["GET /api/v1/exports", "POST /api/v1/exports/student-list"],
    // The list shows every export to export.read_all holders (checked in the service).
    ["GET /api/v1/exports", "perm:export.read_all"],
  ],
  "/exports/enrolment-statistics": [["GET /api/v1/reports/enrolment-statistics"]],
  "/exports/scheme-packs": [["GET /api/v1/scheme-packs"]],
  "/privacy/requests": [["POST /api/v1/privacy/requests/search"]],
  "/privacy/notices": [["GET /api/v1/privacy/notices"]],
  "/privacy/readiness": [["GET /api/v1/privacy/readiness"]],
  "/privacy/breaches": [["GET /api/v1/privacy/breaches"]],
  "/privacy/holds": [["GET /api/v1/privacy/holds"]],
  "/settings/consent-purposes": [["GET /api/v1/consent-purposes", "POST /api/v1/consent-purposes"]],
  "/ask": [["GET /api/v1/knowledge/usage", "GET /api/v1/knowledge/conversations"]],
  "/tasks": [["GET /api/v1/tasks"]],
  "/circulars": [["GET /api/v1/circulars"]],
  "/notices": [["GET /api/v1/notices"]],
  "/messages": [["POST /api/v1/messages/search"]],
  "/fees": [["GET /api/v1/tally/dues"]],
  "/fees/collect": [["GET /api/v1/fees/status", "POST /api/v1/fees/receipts"]],
  "/fees/receipts": [["GET /api/v1/fees/receipts"]],
  "/fees/tax-certificates": [["GET /api/v1/fees/tax-certificates"]],
  "/fees/approvals": [["GET /api/v1/fees/approvals"]],
  "/fees/daily": [["GET /api/v1/fees/reports/daily"]],
  "/fees/dues": [["GET /api/v1/fees/dues"]],
  "/fees/promises": [["GET /api/v1/fees/followups/promises"]],
  "/fees/addons": [["GET /api/v1/fees/addons"]],
  "/fees/before-exams": [["GET /api/v1/fees/before-exams/exams"]],
  "/fees/left-with-dues": [["GET /api/v1/fees/reports/left-with-dues"]],
  "/fees/reports/collections": [["GET /api/v1/fees/reports/collections"]],
  "/fees/reconcile": [["GET /api/v1/fees/bank-statements"]],
  "/fees/financing": [["GET /api/v1/fees/financing/settings"]],
  "/fees/sponsors": [["GET /api/v1/fees/sponsors"]],
  "/fees/siblings": [["GET /api/v1/fees/sibling-rule"]],
  "/fees/cheques": [["GET /api/v1/fees/cheques"]],
  "/fees/autopay": [["GET /api/v1/fees/autopay/settings", "GET /api/v1/fees/autopay/mandates"]],
  "/fees/reconcile/online": [["GET /api/v1/fees/reconciliation/online"]],
  "/fees/setup": [["GET /api/v1/fees/plans", "GET /api/v1/fees/heads"]],
  "/settings/school": [["GET /api/v1/tenant"]],
  "/settings/structure": [["GET /api/v1/academic-years", SECTIONS]],
  "/settings/structure/promotions": [["GET /api/v1/academic-years/{year_id}/promotions"]],
  "/settings/structure/subjects": [
    [
      "GET /api/v1/academic-years/{year_id}/subjects",
      "POST /api/v1/academic-years/{year_id}/subjects",
    ],
    [
      "GET /api/v1/academic-years/{year_id}/subjects",
      "GET /api/v1/academic-years/{year_id}/subject-mapping",
    ],
    ["GET /api/v1/academic-years/{year_id}/subjects", "GET /api/v1/subject-allocations/teachers"],
  ],
  "/settings/structure/subject-teachers": [["GET /api/v1/subject-allocations/teachers"]],
  "/settings/users": [["GET /api/v1/users"]],
  "/settings/billing": [["GET /api/v1/tenant/billing"]],
  "/settings/retention": [["GET /api/v1/admin/retention"]],
  "/settings/ai-data": [["GET /api/v1/knowledge/data-handling"]],
  // The privacy contact (PATCH /tenant) or the record classes (privacy.read).
  "/settings/privacy": [["PATCH /api/v1/tenant"], ["GET /api/v1/privacy/record-classes"]],
  "/settings/data-export": [["GET /api/v1/admin/tenant-export"]],
  "/settings/tally": [["GET /api/v1/tally/status"]],
  "/settings/tally/vouchers": [["GET /api/v1/tally/vouchers/settings"]],
  "/settings/fees": [["GET /api/v1/fees/settings"]],
  "/settings/fees/financing": [
    ["GET /api/v1/fees/financing/settings", "GET /api/v1/fees/financing/partners"],
  ],
  "/settings/upi": [["GET /api/v1/fees/upi-settings"]],
  "/settings/payments": [["GET /api/v1/payments/connection"]],
  "/compliance": [["GET /api/v1/compliance/certificates"]],
  "/compliance/checks": [["GET /api/v1/compliance/checks"]],
  "/compliance/policies": [["GET /api/v1/compliance/policies"]],
  "/compliance/committees": [["GET /api/v1/compliance/committees"]],
  "/compliance/wellbeing": [["GET /api/v1/compliance/wellbeing"]],
  "/compliance/wellbeing/referrals": [["GET /api/v1/wellbeing/referral-settings"]],
  "/compliance/acknowledge": [["GET /api/v1/compliance/my-policies"]],
  "/settings/disclosure": [["GET /api/v1/disclosure/draft"]],
  "/settings/whatsapp": [["GET /api/v1/messaging/account"]],
  "/break-glass": [["GET /api/v1/breakglass/requests"]],
  "/support": [["GET /api/v1/support/tickets"]],
  "/audit": [["GET /api/v1/audit/events"]],
};

/** Palette quick actions (SCHOOL_ACTIONS): action id -> what the action does on its page. */
const ACTION_LANDING: Record<string, Landing> = {
  "add-student": [["POST /api/v1/students"]],
  "collect-fee": SCHOOL_LANDING["/fees/collect"]!,
  "take-attendance": [
    [
      SECTIONS,
      "GET /api/v1/sections/{section_id}/attendance",
      "POST /api/v1/sections/{section_id}/attendance",
    ],
  ],
  "enter-marks": [
    [
      "GET /api/v1/exams",
      "GET /api/v1/sections/{section_id}/exams/{exam_id}/marks",
      "POST /api/v1/sections/{section_id}/exams/{exam_id}/marks",
    ],
  ],
  "new-change-request": [["POST /api/v1/change-requests"]],
  "upload-document": [["POST /api/v1/documents"]],
  "add-circular": [["POST /api/v1/documents"]],
  ask: SCHOOL_LANDING["/ask"]!,
  "student-list": [["POST /api/v1/exports/student-list"]],
  "invite-user": [["POST /api/v1/users"]],
};

/** Operator pages. */
const PLATFORM_LANDING: Record<string, Landing> = {
  "/platform": [["GET /api/v1/platform/dashboard"]],
  "/platform/schools": [["GET /api/v1/platform/tenants"]],
  "/platform/groups": [["GET /api/v1/platform/groups"]],
  "/platform/provision": [["GET /api/v1/platform/plans", "POST /api/v1/platform/tenants"]],
  // The catalogue screen is billing's (provisioners read plans only to pick one).
  "/platform/plans": [
    ["GET /api/v1/platform/plans", "perm:platform.subscriptions.read"],
    ["GET /api/v1/platform/plans", "POST /api/v1/platform/plans"],
  ],
  "/platform/subscriptions": [["GET /api/v1/platform/subscriptions"]],
  "/platform/invoices": [["GET /api/v1/platform/invoices"]],
  "/platform/usage": [["GET /api/v1/platform/usage"]],
  "/platform/flags": [["GET /api/v1/platform/flags"]],
  "/platform/fleet": [["GET /api/v1/platform/deployments"]],
  "/platform/whatsapp-relay": [["GET /api/v1/platform/whatsapp-relay"]],
  "/platform/announcements": [["GET /api/v1/platform/announcements"]],
  "/platform/support": [["GET /api/v1/platform/support/tickets"]],
  "/platform/break-glass": [["GET /api/v1/platform/break-glass-requests"]],
  "/platform/incidents": [["GET /api/v1/platform/incidents"]],
  "/platform/drills": [
    ["GET /api/v1/platform/restore-drills"],
    ["GET /api/v1/platform/settings/cert-in-contact"],
  ],
  "/platform/operators": [["GET /api/v1/platform/operators"]],
  "/platform/audit": [["GET /api/v1/platform/audit/events"]],
};

const ALL_FEATURES: Required<SchoolFeatures> = {
  tally: true,
  messaging: true,
  fees: true,
  disclosure: true,
  admissions: true,
  hpc: true,
  staff: true,
  senior: true,
};
const t = ((key: string) => key) as unknown as NavTranslate;

/**
 * May a holder of `grants` call `route`? (Scoped grants do not pass school-wide routes.)
 * `perm:<key>`: a permission the route's service checks itself (the guard admits more keys).
 */
function allowed(route: string, grants: Grants): boolean {
  if (route.startsWith("perm:")) return grants[route.slice(5)] !== undefined;
  const rule = ROUTES[route];
  if (!rule) throw new Error(`${route} is not an API route (route-permissions.json)`);
  return rule.any_of.some(
    (permission) =>
      grants[permission] !== undefined && (!rule.school_wide || grants[permission] === "school"),
  );
}

function canLand(landing: Landing | undefined, grants: Grants, page: string): boolean {
  if (!landing) throw new Error(`${page}: add its landing calls to the LANDING table`);
  return landing.some((routes) => routes.every((route) => allowed(route, grants)));
}

/** Every role's grants as a permission list (what GET /me returns as `permissions`). */
const schoolRoles = Object.entries(ROLES).map(([role, grants]) => ({
  role,
  grants,
  permissions: Object.keys(grants),
}));
/**
 * Custom roles too (FR-IAM-012): a school may build a role from any permission, so every single
 * permission the system roles grant, alone and school-wide, is checked like a role.
 */
const IMPLICIT = Object.keys(ROLES.teacher ?? {}).filter((p) =>
  Object.values(ROLES).every((grants) => p in grants),
);
const singlePermissionRoles = [...new Set(Object.values(ROLES).flatMap((g) => Object.keys(g)))]
  .filter((p) => !IMPLICIT.includes(p))
  .map((p) => {
    const grants = Object.fromEntries(
      [...IMPLICIT, p].map((k) => [k, "school"] as const),
    ) as Grants;
    return { role: `only ${p}`, grants, permissions: Object.keys(grants) };
  });
const operatorRoles = Object.entries(OPERATOR_ROLES).map(([role, permissions]) => ({
  role,
  grants: Object.fromEntries(permissions.map((p) => [p, "school"] as const)) as Grants,
  permissions,
}));

describe("FR-UX-NAV-001: navigation matches what the API lets each role use", () => {
  it("covers every system and operator role and every landing route", () => {
    expect(schoolRoles.map((r) => r.role)).toEqual(
      expect.arrayContaining(["owner", "principal", "exam_coordinator", "teacher"]),
    );
    expect(operatorRoles.map((r) => r.role)).toEqual(
      expect.arrayContaining(["platform_owner", "support_agent"]),
    );
    const all = [
      ...Object.values(SCHOOL_LANDING),
      ...Object.values(ACTION_LANDING),
      ...Object.values(PLATFORM_LANDING),
    ].flat(2);
    expect(all.filter((route) => !route.startsWith("perm:") && !(route in ROUTES))).toEqual([]);
  });

  it("school sidebar: an entry is shown exactly when its page is usable", () => {
    const groups = schoolNavGroups(t);
    const problems: string[] = [];
    for (const { role, grants, permissions } of [...schoolRoles, ...singlePermissionRoles]) {
      const visible = visibleSchoolNav(groups, permissions, ALL_FEATURES);
      groups.forEach((group, g) =>
        group.items.forEach((item) => {
          const shown = visible[g]!.items.find((v) => v.label === item.label);
          // Every page the entry could open for this role.
          const pages = [...(item.landing ?? []).map((l) => l.href), item.href];
          const usable = pages.some((page) => canLand(SCHOOL_LANDING[page], grants, page));
          if (shown && !canLand(SCHOOL_LANDING[shown.href], grants, shown.href)) {
            problems.push(`${role} sees ${item.href} but lands on ${shown.href} it cannot use`);
          } else if (!shown && usable) {
            problems.push(`${role} could use ${item.href} but the entry is hidden`);
          }
        }),
      );
    }
    expect(problems).toEqual([]);
  });

  it("palette quick actions: offered exactly when the action works", () => {
    const problems: string[] = [];
    // System roles only: an action such as "Enter marks" needs its write permission AND the
    // read one, which every system role holding the first also holds.
    for (const { role, grants, permissions } of schoolRoles) {
      for (const action of SCHOOL_ACTIONS) {
        const keys =
          typeof action.permission === "string" ? [action.permission] : action.permission;
        const shown = keys.some((key) => permissions.includes(key));
        const usable = canLand(ACTION_LANDING[action.id], grants, action.id);
        if (shown !== usable) {
          problems.push(
            `${role}: action ${action.id} ${shown ? "shown" : "hidden"} but usable=${usable}`,
          );
        }
      }
    }
    expect(problems).toEqual([]);
  });

  it("operator sidebar: an entry is shown exactly when its page is usable", () => {
    const groups = platformNavGroups(t);
    const problems: string[] = [];
    for (const { role, grants, permissions } of operatorRoles) {
      const visible = visiblePlatformNav(groups, permissions).flatMap((g) => g.items);
      for (const item of groups.flatMap((g) => g.items)) {
        const shown = visible.some((v) => v.href === item.href);
        const usable = canLand(PLATFORM_LANDING[item.href], grants, item.href);
        if (shown !== usable) {
          problems.push(`${role}: ${item.href} ${shown ? "shown" : "hidden"} but usable=${usable}`);
        }
      }
    }
    expect(problems).toEqual([]);
  });

  it("FR-UX-NAV-002: every entry and action names its landing calls, checked both ways", () => {
    // A new entry without landing calls makes canLand throw (the sidebar tests above fail).
    const entries = schoolNavGroups(t).flatMap((g) => g.items);
    const pages = entries.flatMap((i) => [i.href, ...(i.landing ?? []).map((l) => l.href)]);
    expect(pages.filter((page) => !(page in SCHOOL_LANDING))).toEqual([]);
    expect(SCHOOL_ACTIONS.filter((a) => !(a.id in ACTION_LANDING)).map((a) => a.id)).toEqual([]);
    const platform = platformNavGroups(t).flatMap((g) => g.items);
    expect(platform.filter((i) => !(i.href in PLATFORM_LANDING)).map((i) => i.href)).toEqual([]);
    expect(() => canLand(undefined, {}, "/new-page")).toThrow(/LANDING table/);
    // The single-permission roles of FR-IAM-012 are part of the check.
    expect(singlePermissionRoles.length).toBeGreaterThan(20);
  });

  it("FR-UX-NAV-004: the D99 fixes stay fixed", () => {
    const groups = schoolNavGroups(t);
    const hrefsFor = (...permissions: string[]) =>
      visibleSchoolNav(groups, [...IMPLICIT, ...permissions], ALL_FEATURES)
        .flatMap((g) => g.items)
        .map((i) => i.href);
    expect(hrefsFor("hpc.setup")).toContain("/hpc/setup");
    expect(hrefsFor("tenant.settings.manage")).toContain("/hpc/setup");
    expect(hrefsFor("hpc.setup")).not.toContain("/hpc");
    expect(hrefsFor("apaar.consent.read")).toContain("/apaar");
    for (const p of ["marks.read", "marks.subject.read", "exam.manage"]) {
      expect(hrefsFor(p)).toContain("/marks");
    }
    for (const p of ["report_card.read", "marks.read"]) {
      expect(hrefsFor(p)).toContain("/report-cards");
    }
    expect(hrefsFor("staff.read")).toContain("/staff-register");
    expect(hrefsFor("finance.read")).toContain("/fees/approvals");
    expect(hrefsFor("finance.read")).toContain("/fees/reconcile/online");
    for (const route of ["GET /api/v1/platform/plans", "GET /api/v1/platform/plans/{plan_id}"]) {
      expect(ROUTES[route]?.any_of).toContain("platform.tenants.provision");
    }
  });

  it("FR-SHW-001: a page is closed only to people the API refuses its reading calls", () => {
    const isRead = (route: string) => route.startsWith("GET ") || route.endsWith("/search");
    const readable = (landing: Landing, grants: Grants) =>
      landing.some((routes) => {
        const reads = routes.filter(isRead);
        return reads.length > 0 && reads.every((route) => allowed(route, grants));
      });
    // Reading is not enough for these: the marks grid needs its own read permission (GET .../marks),
    // and the fee counter and provisioning are forms.
    const NOT_BY_READING = ["/marks", "/fees/collect", "/platform/provision"];
    const problems: string[] = [];
    for (const { role, grants, permissions } of [...schoolRoles, ...singlePermissionRoles]) {
      const closed = closedSchoolPages(schoolNavGroups(t), permissions);
      for (const page of closed) {
        const landing = SCHOOL_LANDING[page];
        if (landing && !NOT_BY_READING.includes(page) && readable(landing, grants))
          problems.push(`${role}: ${page} is closed`);
      }
      for (const { href, reads } of SCHOOL_SUBPAGES) {
        const usable = reads.every((route) => allowed(route, grants));
        if (closed.includes(href) === usable) problems.push(`${role}: ${href} usable=${usable}`);
      }
    }
    for (const { role, grants, permissions } of operatorRoles) {
      for (const page of closedPlatformPages(platformNavGroups(t), permissions)) {
        if (!NOT_BY_READING.includes(page) && readable(PLATFORM_LANDING[page]!, grants))
          problems.push(`${role}: ${page} is closed`);
      }
    }
    expect(problems).toEqual([]);
    // Unknown permissions, or a paused school (no permissions at all), close nothing.
    expect(closedSchoolPages(schoolNavGroups(t), null)).toEqual([]);
    expect(closedSchoolPages(schoolNavGroups(t), [])).toEqual([]);
  });

  it("FR-UX-NAV-003: the owner opens the admissions reports, not the register (Q3 gap)", () => {
    const owner = ROLES.owner!;
    const visible = visibleSchoolNav(schoolNavGroups(t), Object.keys(owner), ALL_FEATURES);
    const admissions = visible.flatMap((g) => g.items).find((i) => i.label === "admissions.nav");
    expect(admissions?.href).toBe("/admissions/reports");
    // With admissions.read the same entry opens the enquiry register (tried first).
    const reader = visibleSchoolNav(schoolNavGroups(t), [...IMPLICIT, "admissions.read"], {
      ...ALL_FEATURES,
    })
      .flatMap((g) => g.items)
      .find((i) => i.label === "admissions.nav");
    expect(reader?.href).toBe("/admissions");
  });
});
