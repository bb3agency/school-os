/**
 * Canned API for the wave Q4 journey "admissions to leaving" (e2e/journey-admissions.spec.ts;
 * lead decisions D103): one office admin who works the admissions desk, the attendance register,
 * board attendance and its letters, the TC request log and the fees "left with dues" view.
 *
 * Answered only for the stand-in sign-in name `Q4_OFFICE`. It answers its own few paths (who I
 * am, the bell, the section's attendance day, which shows the admitted child once the academics
 * stand-in has admitted them) and hands every other path to the stand-ins that already hold
 * those screens, as their own subject: the admissions desk and the section from the academics
 * journey (academics-api.ts), the TC requests and board attendance from F3 (f3-api.ts) and the
 * fees reports from the R2 counter (r2-api.ts). Stateless apart from what those keep;
 * POST /__e2e/reset starts them again. Synthetic data only ("Synthetica …" names).
 */
import type { components } from "@schoolos/api-client";
import {
  ACADEMICS_IDS,
  ACADEMICS_PRINCIPAL,
  ACADEMICS_TEXT,
  lastAcademicsAdmit,
} from "./academics-api";
import { F3_OFFICE } from "./f3-api";
import { CASHIER } from "./r2-api";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;
type Answer = [number, unknown] | undefined;

/** The office admin who walks the journey (office admin role, plus the principal's approve). */
export const Q4_OFFICE = "q4-admissions-office";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const YEAR_ID = "0192f3a4-0000-7000-8000-0000000000a1";
const id = (n: number) => `0192f3a4-0000-7000-8000-0000000a4${n.toString(16).padStart(3, "0")}`;

export const Q4_IDS = {
  user: id(0x001),
  membership: id(0x002),
  notice: id(0x101),
} as const;

export const Q4_TEXT = {
  overdueTitle: "TC requests overdue: 1",
  admittedChild: `${ACADEMICS_TEXT.child} Synthetic`,
} as const;

const PERMISSIONS = [
  "student.read_basic",
  "student.create",
  "student.update_nonidentity",
  "admissions.read",
  "admissions.manage",
  "admissions.admit",
  "attendance.read",
  "attendance.record",
  "attendance_eligibility.read",
  "attendance_eligibility.manage",
  "certificate.read",
  "certificate.issue",
  "certificate.approve",
  "register.read",
  "messaging.optin.record",
  "message.read",
  "finance.read",
  "fee.collect",
  "fee.report",
  "task.read",
  "document.read",
  "support.ticket.create",
];

export function isQ4Subject(subject: string): boolean {
  return subject === Q4_OFFICE;
}

function me(): Schemas["app__identity__schemas__MeOut"] {
  return {
    user_id: Q4_IDS.user,
    membership_id: Q4_IDS.membership,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: "Synthetica Office Admin",
    preferred_language: "en",
    roles: ["office_admin"],
    permissions: PERMISSIONS,
    scopes: [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en"] },
  };
}

const iso = () => new Date().toISOString();
const todayIst = () =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());

/** The daily overdue TC request count (FR-CERT-045): a list notice, linked to the TC log. */
function notices(): Schemas["NotificationOut"][] {
  return [
    {
      id: Q4_IDS.notice,
      template_key: "tc_request.overdue",
      language: "en",
      title: Q4_TEXT.overdueTitle,
      body: "1 transfer certificate request has waited more than 7 days. Open Certificates > TC requests to prepare the TC or hand it over.",
      params: { count: 1, days: 7 },
      resource_type: "tc_request_list",
      resource_id: T1,
      created_at: iso(),
      read_at: null,
    },
  ];
}

/** The section's day: the two academics students, and the admitted child once admitted. */
function attendanceDay(date: string): Schemas["AttendanceDayOut"] {
  const roster: Schemas["RosterStudentOut"][] = [
    {
      student_id: ACADEMICS_IDS.ravi,
      full_name: ACADEMICS_TEXT.ravi,
      admission_no: "SYN-3301",
      roll_no: "1",
    },
    {
      student_id: ACADEMICS_IDS.anusha,
      full_name: ACADEMICS_TEXT.anusha,
      admission_no: "SYN-3302",
      roll_no: "2",
    },
  ];
  if (lastAcademicsAdmit() !== null) {
    roster.push({
      student_id: ACADEMICS_IDS.student,
      full_name: Q4_TEXT.admittedChild,
      admission_no: "SYN-3303",
      roll_no: "3",
    });
  }
  return {
    section: {
      id: ACADEMICS_IDS.section9A,
      class_id: ACADEMICS_IDS.class9,
      academic_year_id: YEAR_ID,
      label: "9A",
    },
    on_date: date,
    marked: false,
    draft_keep_hours: 24,
    students: roster.map((student) => ({ student, status: null, version: 0 })),
    counts: {},
  };
}

/**
 * The Q4 answer, or undefined for another subject. `as(subject)` runs the rest of the stand-in
 * for the path as that subject (the owning journey's).
 */
export function q4Answer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
  as: (subject: string) => [number, unknown],
): Answer {
  if (!isQ4Subject(subject)) return undefined;
  void body;
  const path = url.pathname;
  const get = method === "GET";
  if (path === "/api/v1/me" && get) return [200, me()];
  if (path === "/api/v1/notifications" && get) {
    return [200, { data: notices(), next_cursor: null }];
  }
  if (path === "/api/v1/notifications/unread-count" && get) return [200, { count: 1 }];
  if (path === `/api/v1/sections/${ACADEMICS_IDS.section9A}/attendance` && get) {
    return [200, attendanceDay(url.searchParams.get("date") ?? todayIst())];
  }
  // The TC request log is F3's; board attendance stays with the academics school (its section).
  if (path.startsWith("/api/v1/tc-requests")) return as(F3_OFFICE);
  // The admission fee receipt is the academics journey's; every other fees path the counter's.
  if (path.startsWith("/api/v1/fees/") && !path.includes(ACADEMICS_IDS.receipt)) {
    return as(CASHIER);
  }
  return as(ACADEMICS_PRINCIPAL);
}
