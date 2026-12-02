/**
 * The page routes of the app router for the accessibility sweep (e2e/a11y-all.spec.ts;
 * NFR-A11Y-002, NFR-A11Y-003). The list is read from the filesystem (src/app/**\/page.tsx), so
 * a new page is checked as soon as it exists: a new dynamic page needs a fixture URL in
 * `FIXTURE_URLS` (or an entry in `SKIPPED` with its reason), or the sweep's own guard test
 * fails. Synthetic data only (the stand-in API, e2e/support/stand-in.ts).
 */
import { readdirSync, statSync } from "node:fs";
import { dirname, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { VERIFY_CODE } from "./a11y-api";
import { F3_IDS, F3_OFFICE } from "./f3-api";
import { F4_COORDINATOR } from "./f4-api";
import { F12_TEACHER } from "./f12-api";
import { IDS as JOURNEY_IDS } from "./journey-api";
import { FIXTURE_IDS } from "./layout-fixtures";
import { OPS_IDS } from "./ops-api";
import { OFFICE, R1_IDS } from "./r1-api";
import { CASHIER, R2_IDS } from "./r2-api";
import { DPO_PRINCIPAL, R3_IDS } from "./r3-api";
import { SHEET_IDS } from "./sheet-api";

const APP_DIR = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "src", "app");

/** Where a route is served and who opens it. */
export type Area = "school" | "platform" | "marketing" | "account" | "public";

export interface RouteEntry {
  /** The app-router pattern without the locale and route groups, e.g. `/fees/accounts/[accountId]`. */
  pattern: string;
  area: Area;
}

function walk(dir: string, out: string[]): void {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (name === "page.tsx") out.push(full);
  }
}

/** Every page.tsx under src/app, as its URL pattern and area. */
export function appRoutes(): RouteEntry[] {
  const files: string[] = [];
  walk(APP_DIR, files);
  return files
    .map((file) => {
      const segments = relative(APP_DIR, file).split(sep).slice(0, -1);
      const isPublic = segments.includes("(public)");
      const isSchool = segments.includes("(school)");
      const isSignIn = segments.includes("(sign-in)");
      const kept = segments.filter((s) => s !== "[locale]" && !/^\(.*\)$/.test(s));
      const pattern = `/${kept.join("/")}`;
      let area: Area;
      if (isPublic) area = "public";
      else if (isSignIn) area = "marketing";
      else if (isSchool) area = "school";
      else if (pattern === "/platform" || pattern.startsWith("/platform/")) area = "platform";
      else if (["/choose-school", "/no-access", "/step-up-complete"].includes(pattern))
        area = "account";
      else area = "marketing";
      return { pattern, area };
    })
    .sort((a, b) => a.pattern.localeCompare(b.pattern));
}

/**
 * Pages left out of the sweep, each with its reason. Everything else is checked.
 */
export const SKIPPED: Record<string, string> = {
  "/dev/ui": "local component gallery (404 outside next dev); not a product screen",
  ...Object.fromEntries(
    ["/sign-in", "/platform/sign-in"].flatMap((base) =>
      ["two-step", "set-up-two-step", "new-password", "confirm"].map((step) => [
        `${base}/${step}`,
        "a step of an unfinished sign-in (redirects without its ticket); checked in sign-in.spec.ts",
      ]),
    ),
  ),
  "/[...rest]": "renders notFound(); the not-found page is checked through MARKETING_EXTRA",
  "/register-photos/[batchId]/next":
    "redirect-only: opens the next row to review (its target, the item page, is checked)",
  "/settings/payments/callback":
    "OAuth return address: exchanges the code and redirects at once; no screen of its own",
  "/p/view":
    "needs the parent cookie from a link exchange; checked per link kind in parent-pages.spec.ts",
  "/privacy/breaches/[breachId]/drafts/[draft]/print":
    "A4 print page opened from the breach detail (no app chrome); covered by d57-d62.spec.ts",
};

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const DOC_ID = "0192f3a4-0000-7000-8000-00000000d001";
const FLAG_ID = "0192f3a4-0000-7000-8000-00000000f501";
/** A synthetic id no stand-in knows: the page's "not found" or error state is what is checked. */
const NO_RECORD = "0192f3a4-0000-7000-8000-0000000a11ff";
export const DISCLOSURE_KEY = "e2eDisclosureKey000001";

/** Concrete URLs for the dynamic patterns (stand-in fixture ids). */
export const FIXTURE_URLS: Record<string, string> = {
  "/admissions/enquiries/[enquiryId]": `/admissions/enquiries/${NO_RECORD}`,
  "/apaar/students/[studentId]": `/apaar/students/${R1_IDS.student}`,
  "/ask/c/[conversationId]": "/ask/c/0192f3a4-0000-7000-8000-00000000e9a1",
  "/break-glass/[grantId]": `/break-glass/${FIXTURE_IDS.breakGlass}`,
  "/certificates/[certificateId]": `/certificates/${FIXTURE_IDS.certificate}`,
  "/change-requests/[changeRequestId]": `/change-requests/${FIXTURE_IDS.changeRequest}`,
  "/circulars/[documentId]": `/circulars/${DOC_ID}`,
  "/compliance/committees/[committeeId]": `/compliance/committees/${NO_RECORD}`,
  "/compliance/committees/[committeeId]/meetings/[meetingId]": `/compliance/committees/${NO_RECORD}/meetings/${NO_RECORD}`,
  "/compliance/policies/[policyId]": `/compliance/policies/${F3_IDS.policy}`,
  "/documents/[documentId]": `/documents/${DOC_ID}`,
  "/documents/[documentId]/sheet": `/documents/${SHEET_IDS.document}/sheet`,
  "/exam-schedule/[examId]": "/exam-schedule/0192f3a4-0000-7000-8000-00000000ea01",
  "/exam-schedule/plans/[planId]": `/exam-schedule/plans/${NO_RECORD}`,
  "/exports/[exportId]": `/exports/${FIXTURE_IDS.export}`,
  "/fees/accounts/[accountId]": `/fees/accounts/${R2_IDS.account}`,
  "/fees/receipts/[receiptId]": `/fees/receipts/${R2_IDS.receipt}`,
  "/fees/reports/[report]": "/fees/reports/collections",
  "/fees/sponsors/[sponsorId]": `/fees/sponsors/${NO_RECORD}`,
  "/findings/[findingId]": `/findings/${JOURNEY_IDS.findingDob}`,
  "/findings/readiness/[studentId]": `/findings/readiness/${R1_IDS.student}?profile=bseap-ssc-2027`,
  "/findings/runs/[runId]": `/findings/runs/${JOURNEY_IDS.run}`,
  "/findings/udise-corrections/[requestId]": `/findings/udise-corrections/${NO_RECORD}`,
  "/flags/[flagId]": `/flags/${FLAG_ID}`,
  "/imports/[importId]": `/imports/${JOURNEY_IDS.importNew}`,
  "/imports/[importId]/sheet": `/imports/${SHEET_IDS.import}/sheet`,
  "/messages/broadcasts/[broadcastId]": `/messages/broadcasts/${NO_RECORD}`,
  "/notices/[noticeId]": `/notices/${NO_RECORD}`,
  "/privacy/breaches/[breachId]": `/privacy/breaches/${R3_IDS.breach}`,
  "/privacy/notices/[noticeId]/delivery": `/privacy/notices/${NO_RECORD}/delivery`,
  "/privacy/requests/[requestId]": `/privacy/requests/${R3_IDS.erasureRequest}`,
  "/ptm/[ptmId]": `/ptm/${NO_RECORD}`,
  "/register-photos/[batchId]": `/register-photos/${FIXTURE_IDS.batch}`,
  "/register-photos/items/[itemId]": `/register-photos/items/${FIXTURE_IDS.item}`,
  "/settings/structure/years/[yearId]/promotions":
    "/settings/structure/years/0192f3a4-0000-7000-8000-0000000000a1/promotions",
  "/settings/users/[userId]": "/settings/users/0192f3a4-0000-7000-8000-0000000000d1",
  "/staff-register/[staffId]": `/staff-register/${NO_RECORD}`,
  "/staff-register/trainings/[trainingId]": `/staff-register/trainings/${NO_RECORD}`,
  "/students/[studentId]": `/students/${FIXTURE_IDS.student}`,
  "/students/[studentId]/certificates/new": `/students/${FIXTURE_IDS.student}/certificates/new`,
  "/support/[ticketId]": `/support/${FIXTURE_IDS.supportTicket}`,
  "/platform/drills/restore/[drillId]": `/platform/drills/restore/${OPS_IDS.restoreDrill}`,
  "/platform/fleet/[deploymentId]": `/platform/fleet/${OPS_IDS.deployment}`,
  "/platform/groups/[groupId]": `/platform/groups/${NO_RECORD}`,
  "/platform/incidents/[incidentId]": `/platform/incidents/${R3_IDS.incident}`,
  "/platform/invoices/[invoiceId]": "/platform/invoices/0192f3a4-0000-7000-8000-0000000c2002",
  "/platform/jobs/[jobId]": `/platform/jobs/${OPS_IDS.job}`,
  "/platform/schools/[schoolId]": `/platform/schools/${T1}`,
  "/platform/subscriptions/[subscriptionId]": `/platform/subscriptions/${OPS_IDS.subscription}`,
  "/platform/support/[ticketId]": `/platform/support/${FIXTURE_IDS.platformTicket}`,
  "/d/[key]": `/d/${DISCLOSURE_KEY}`,
  "/v/[code]": `/v/${VERIFY_CODE}`,
};

/**
 * Pages allowed to open on the error screen (app/[locale]/error.tsx) because the canned API
 * has no answer of the right shape for them yet; the error screen is still swept (axe, one h1,
 * focus, keyboard), the screen itself is not. Empty since wave Q2: the 17 fees screens listed
 * here before now have single-object answers in r2-api.ts (feeScreenAnswer), so a crash on any
 * page fails the sweep. Add an entry only with a follow-up to remove it.
 */
export const KNOWN_STAND_IN_GAPS = new Set<string>([]);

/** Pages checked that the filesystem does not list (the not-found page). */
export const MARKETING_EXTRA = ["/no-such-page-a11y-sweep"];

/**
 * The stand-in subject that opens a school page: the role whose canned data covers it (main
 * roles: principal "clerk", office admin, cashier, DPO, exam coordinator, teacher). First
 * matching prefix wins; the principal is the default.
 */
const SCHOOL_SUBJECTS: Array<[RegExp, string]> = [
  [/^\/fees(\/|$)|^\/settings\/(fees|upi|payments)(\/|$)/, F3_OFFICE],
  [/^\/findings\/readiness(\/|$)|^\/apaar(\/|$)|^\/ptm(\/|$)|^\/staff-register(\/|$)/, OFFICE],
  [
    /^\/privacy(\/|$)|^\/consents$|^\/settings\/(consent-purposes|disclosure|privacy)$|^\/findings\/calendar$/,
    DPO_PRINCIPAL,
  ],
  [
    /^\/compliance(\/|$)|^\/attendance-eligibility(\/|$)|^\/completeness$|^\/certificates\/tc-requests$|^\/exports\/(enrolment-statistics|scheme-packs)$|^\/messages\/closures$|^\/ask\/gaps$|^\/go-live$|^\/follow-up-counts$/,
    F3_OFFICE,
  ],
  [/^\/exam-schedule(\/|$)|^\/students\/board-candidates$/, F4_COORDINATOR],
  [/^\/marks(\/|$)/, F12_TEACHER],
];

export const PRINCIPAL = "clerk";

export function schoolSubjectFor(pattern: string): string {
  return SCHOOL_SUBJECTS.find(([re]) => re.test(pattern))?.[1] ?? PRINCIPAL;
}

/** The home page of each main role (the dashboard differs by permissions). */
export const MAIN_ROLES: Array<[string, string]> = [
  ["principal", PRINCIPAL],
  ["office admin", OFFICE],
  ["office admin (F3)", F3_OFFICE],
  ["cashier", CASHIER],
  ["DPO", DPO_PRINCIPAL],
  ["exam coordinator", F4_COORDINATOR],
  ["teacher", F12_TEACHER],
];

/** The URL checked for a pattern (null: dynamic without a fixture, which the guard reports). */
export function urlFor(pattern: string): string | null {
  if (!pattern.includes("[")) return pattern;
  return FIXTURE_URLS[pattern] ?? null;
}
