/**
 * Canned API for the wave F13 links journey (e2e/f13-links.spec.ts; lead decision D99): the
 * student record's fee accounts tab (FR-FEE-281), join slips for selected students
 * (FR-MSG-111) and the go-live staff register step (FR-ONB-031).
 *
 * Answered only for the stand-in sign-in name below; the student record itself (the journey
 * student), the attributes and the school structure come from the shared stand-ins, so the
 * other journeys stay as they were. Stateless. Synthetic data only.
 */
import type { components } from "@schoolos/api-client";

type Schemas = components["schemas"];

/** An office admin with fee, slip and set-up permissions. */
export const F13_OFFICE = "f13-office";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const YEAR_ID = "0192f3a4-0000-7000-8000-0000000000a1";
/** The journey student (journey-api.ts IDS.student) and the stand-in's section A. */
export const F13_IDS = {
  student: "0192f3a4-0000-7000-8000-00000000e501",
  student2: "0192f3a4-0000-7000-8000-00000000e502",
  section: "0192f3a4-0000-7000-8000-000000000500",
  account: "0192f3a4-0000-7000-8000-0000000f1301",
} as const;

export const F13_TEXT = {
  first: "Synthetica Slip First",
  second: "Synthetica Slip Second",
} as const;

export function isF13Subject(subject: string): boolean {
  return subject === F13_OFFICE;
}

const page = <T>(data: T[]) => ({ data, next_cursor: null });

function me(): Schemas["app__identity__schemas__MeOut"] {
  return {
    user_id: "0192f3a4-0000-7000-8000-0000000f1311",
    membership_id: "0192f3a4-0000-7000-8000-0000000f1312",
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: "Synthetica Office Admin",
    preferred_language: "en",
    roles: ["office_admin"],
    permissions: [
      "student.read_basic",
      "fee.collect",
      "finance.read",
      "messaging.optin.record",
      "message.read",
      "tenant.structure.manage",
      "staff.read",
    ],
    scopes: [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en"] },
  };
}

function summary(id: string, name: string, admission: string): Schemas["StudentSummary"] {
  return {
    id,
    display_name: name,
    admission_no: admission,
    status: "active",
    class_section: "Class 6 · A",
    section_id: F13_IDS.section,
    match: { field: null, score: null },
  };
}

function goLive(): Schemas["GoLiveOut"] {
  return {
    version: 1,
    steps: [
      {
        key: "staff",
        status: "done",
        counts: { active: 3, invited: 0, without_role: 0 },
        threshold: 2,
        href: "/settings/users",
        opened: true,
      },
      {
        key: "staff_register",
        status: "todo",
        counts: { working: 0, teaching: 0 },
        threshold: 1,
        href: "/staff-register",
        opened: true,
      },
    ],
    done: 1,
    todo: 1,
    not_applicable: 0,
    restricted: 0,
    complete: false,
  };
}

export function f13Answer(
  method: string,
  url: URL,
  subject: string,
): [number, unknown] | undefined {
  if (!isF13Subject(subject) || method !== "GET") return undefined;
  const path = url.pathname;
  if (path === "/api/v1/me") return [200, me()];
  if (path === "/api/v1/fees/status") {
    return [
      200,
      {
        day_closed: false,
        enabled: true,
        financial_year: "2026-27",
        paper_size: "A5",
        online_payments: "off",
        today: "2026-11-20",
      } satisfies Schemas["FeeStatusOut"],
    ];
  }
  if (path === `/api/v1/students/${F13_IDS.student}/fee-accounts`) {
    return [
      200,
      [
        {
          account_id: F13_IDS.account,
          student_id: F13_IDS.student,
          display_name: "Synthetica Journey Student",
          admission_no: "J/0501",
          class_section: "Class 6 · A",
          academic_year_id: YEAR_ID,
          balance: "12500.00",
          overdue: "2500.00",
          earlier_years_due: "0.00",
          earlier_year: false,
          status: "open",
        },
      ] satisfies Schemas["AccountSummary"][],
    ];
  }
  if (path === "/api/v1/students" && url.searchParams.get("section_id") === F13_IDS.section) {
    return [
      200,
      page([
        summary(F13_IDS.student, F13_TEXT.first, "J/0501"),
        summary(F13_IDS.student2, F13_TEXT.second, "J/0502"),
      ]),
    ];
  }
  if (path === "/api/v1/go-live") return [200, goLive()];
  // WhatsApp is offered here: the layout and the join slips page ask (FR-MSG-024, FR-MSG-112).
  if (path === "/api/v1/messaging/settings") return [200, { connected: true }];
  return undefined;
}
