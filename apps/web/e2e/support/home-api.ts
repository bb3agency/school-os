/**
 * Canned API for the home page, the menu, the search and the circulars of one school day
 * (e2e/home-day.spec.ts, wave N1-7): the owner on a phone in the evening, the principal between
 * two meetings and the clerk whose phone rings. Each holds exactly the grants of their system role
 * (route-permissions.json, generated from apps/api/app/authz/roles.yaml). Answered only for the
 * subjects below; what it does not know falls through to the shared stand-in. Synthetic data only.
 */
import type { components } from "@schoolos/api-client";
import routeMap from "../../src/components/shell/route-permissions.json" with { type: "json" };

type Schemas = components["schemas"];
type Body = Record<string, unknown>;
type Answer = [number, unknown];

export const HOME_OWNER = "n1-home-owner";
export const HOME_PRINCIPAL = "n1-home-principal";
export const HOME_CLERK = "n1-home-clerk";
/** The office admin: gives out the circulars. */
export const HOME_OFFICE = "n1-home-office";

const ROLE_OF: Readonly<Record<string, string>> = {
  [HOME_OWNER]: "owner",
  [HOME_PRINCIPAL]: "principal",
  [HOME_CLERK]: "office_staff",
  [HOME_OFFICE]: "office_admin",
};
const NAME_OF: Readonly<Record<string, string>> = {
  [HOME_OWNER]: "Synthetica Owner Rao",
  [HOME_PRINCIPAL]: "Synthetica Principal Devi",
  [HOME_CLERK]: "Synthetica Clerk Lakshmi",
  [HOME_OFFICE]: "Synthetica Office Suresh",
};

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const id = (n: number) => `0192f3a4-0000-7000-8000-0000000c1${n.toString(16).padStart(3, "0")}`;
export const HOME_IDS = {
  clerk: id(0x501),
  student: id(0x100),
  receipt: id(0x200),
  circular: id(0x300),
  photo: id(0x301),
  task: id(0x400),
} as const;

const day = (offset = 0) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(
    new Date(Date.now() + offset * 86_400_000),
  );
const iso = (offset = 0) => new Date(Date.now() + offset * 86_400_000).toISOString();
const page = <T>(data: T[]) => ({ data, next_cursor: null });

/** What the person at the screen changed (`/__e2e/reset` starts again). */
const start = () => ({ given: false, uploaded: false });
let state = start();
export function resetHome(): void {
  state = start();
}
/** What was stored, for the spec. */
export const homeState = () => state;

export const isHomeSubject = (subject: string) => subject in ROLE_OF;

const CLERK: Schemas["CircularTaskOut"]["owner"] = {
  membership_id: HOME_IDS.clerk,
  display_name: "Synthetica Clerk Lakshmi",
};

const TODAY: Schemas["TodayOut"] = {
  date: day(),
  small_cell_min: 5,
  attendance: {
    students: 1240,
    marked: 1180,
    present: 1102,
    sections: 32,
    sections_not_marked: 2,
    not_marked: ["VI-B", "IX-A"],
  },
  fees: {
    receipts: 41,
    net_total: "184500.00",
    by_mode: [
      { mode: "cash", total: "102000.00" },
      { mode: "upi_qr", total: "80000.00" },
      { mode: "cheque", total: "2500.00" },
    ],
    day_closed: false,
    open_days: 1,
    overdue: "1240000.00",
    students_owing: 312,
    taken_back: "0.00",
    earlier_years_overdue: "0.00",
  },
  waiting: { corrections: 2, certificates: 1, fee_requests: null },
  tasks: { overdue: 2, due_today: 1, whole_school: true },
  next_deadline: {
    event_key: "udise",
    portal: "UDISE+",
    label: "UDISE+ student data",
    closes_on: day(6),
    days_left: 6,
    confirmed: true,
  },
};

function task(n: number, title: string, due: number): Schemas["TaskOut"] {
  return {
    id: id(0x400 + n),
    title,
    details: null,
    owner: CLERK,
    due_on: day(due),
    status: "open",
    overdue: due < 0,
    source: "manual",
    portal_event_key: null,
    document_id: n === 0 ? HOME_IDS.photo : null,
    citation: null,
    created_by: null,
    created_at: iso(-3),
    completed_at: null,
    cancelled_at: null,
    version: 1,
  };
}

function circulars(): Schemas["CircularOut"][] {
  const base = {
    current_version_no: 1,
    reading_status: "not_read" as const,
    reading_error: null,
    reviewed: false,
    open_suggestions: 0,
    created_at: iso(-1),
  };
  return [
    {
      ...base,
      document_id: HOME_IDS.photo,
      title: "SSC nominal rolls: correction of names",
      issuer: "DEO Sample District",
      issued_on: day(-1),
      tasks: state.given ? 1 : 0,
      given_to: state.given ? { owner: CLERK, due_on: day(4), overdue: false } : null,
    },
    {
      ...base,
      document_id: HOME_IDS.circular,
      title: "APAAR consent forms to be collected",
      issuer: "MEO Sample Mandal",
      issued_on: day(-12),
      tasks: 1,
      given_to: { owner: CLERK, due_on: day(-2), overdue: true },
    },
  ];
}

function me(subject: string): Schemas["app__identity__schemas__MeOut"] {
  const role = ROLE_OF[subject] ?? "office_staff";
  const grants = (routeMap.roles as Record<string, Record<string, string>>)[role] ?? {};
  return {
    user_id: id(0x510),
    membership_id: HOME_IDS.clerk,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: NAME_OF[subject] ?? "",
    preferred_language: "en",
    roles: [role],
    permissions: Object.keys(grants),
    scopes: [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: {
      idle_timeout_minutes: 15,
      date_format: "DD/MM/YYYY",
      languages: ["en"],
    },
  };
}

export function homeAnswer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
): Answer | undefined {
  if (!isHomeSubject(subject)) return undefined;
  const path = url.pathname;
  if (method === "GET") {
    const answers: Record<string, () => unknown> = {
      "/api/v1/me": () => me(subject),
      "/api/v1/brief/today": () => TODAY,
      "/api/v1/fees/status": () => ({
        enabled: true,
        today: day(),
        day_closed: false,
        financial_year: "2026-27",
        paper_size: "A5",
      }),
      "/api/v1/dq/summary": () => ({
        blockers: 14,
        warnings: 31,
        students_with_blockers: 12,
        by_rule: [],
        by_severity: {},
        last_run: null,
        profile_key: null,
      }),
      "/api/v1/dq/profiles": () => [],
      "/api/v1/compliance/summary": () => ({
        expired: 0,
        expiring: 1,
        missing: 2,
        valid: 6,
        wellbeing_open: 0,
      }),
      "/api/v1/privacy/readiness": () => ({ done: 12, applicable: 14, items: [] }),
      "/api/v1/go-live": (): Schemas["GoLiveOut"] => ({
        complete: true,
        done: 0,
        not_applicable: 0,
        restricted: 0,
        steps: [],
        todo: 0,
        version: 1,
      }),
      "/api/v1/fees/reports/daily": () => ({
        date: day(),
        by_collector: [],
        by_mode: TODAY.fees?.by_mode ?? [],
        cancellations: [],
        cancelled_total: "0.00",
        cash_to_hand_over: "102000.00",
        cheque_to_hand_over: "2500.00",
        closed: null,
        net_total: "184500.00",
        open_days: [],
        receipts: Array.from({ length: 41 }, () => ({})),
        receipts_total: "184500.00",
        refunded_total: "0.00",
        refunds: [],
        sponsor_count: 0,
        sponsor_total: "0.00",
      }),
      "/api/v1/fees/approvals": () => [],
      "/api/v1/circulars": () => page(circulars()),
      [`/api/v1/circulars/${HOME_IDS.photo}`]: (): Schemas["CircularDetail"] => ({
        ...(circulars()[0] as Schemas["CircularOut"]),
        sensitivity: "C1",
        whole_school: true,
        reading: null,
      }),
      "/api/v1/task-assignees": () => [{ ...CLERK, roles: ["office_staff"] }],
      "/api/v1/tasks": () =>
        page(
          url.searchParams.get("document_id")
            ? state.given && url.searchParams.get("status") !== "done"
              ? [task(0, "SSC nominal rolls: correction of names", 4)]
              : []
            : [
                task(1, "Collect APAAR consent forms of Class IX", -2),
                task(2, "Send the strength particulars to the MEO", 0),
                task(3, "Print hall tickets for the half-yearly exams", 5),
              ].slice(0, Number(url.searchParams.get("limit") ?? 100)),
        ),
      "/api/v1/fees/receipts": () =>
        page(
          ["412", "RCT/2026-27/000412"].includes(url.searchParams.get("number") ?? "")
            ? [
                {
                  id: HOME_IDS.receipt,
                  receipt_number: "RCT/2026-27/000412",
                  receipt_date: day(-2),
                  amount: "2350.00",
                  mode: "cheque",
                  status: "issued",
                  student_name: "Synthetica Sai Teja",
                  class_section: "IX-A",
                },
              ]
            : [],
        ),
      "/api/v1/certificates": () => page([]),
      "/api/v1/notifications/unread-count": () => ({ count: 4 }),
      "/api/v1/notifications": () =>
        page(
          ["Collect bus forms", "Send the strength particulars", "Call the fire NOC office"]
            .map((about, n) => ({
              id: id(0x600 + n),
              template_key: "task.assigned",
              language: "en",
              title: "New task for you",
              body: "A task was given to you. Open it to see what is needed and by when.",
              params: {},
              resource_type: "task",
              resource_id: id(0x400 + n),
              about,
              created_at: iso(),
              read_at: null as string | null,
            }))
            .concat({
              id: id(0x610),
              template_key: "certificate.approved",
              language: "en",
              title: "Certificate approved",
              body: "The certificate you prepared was approved and has its serial number.",
              params: {},
              resource_type: "certificate",
              resource_id: id(0x611),
              about: null as unknown as string,
              created_at: iso(),
              read_at: null,
            }),
        ),
    };
    const answer = answers[path];
    return answer ? [200, answer()] : undefined;
  }
  if (path === "/api/v1/students/search" && method === "POST") {
    const query = String(body.query ?? "").toLowerCase();
    const found = ["sai", "teja", "9848012345", "2019/0457"].some((word) => query.includes(word));
    return [
      200,
      page(
        found
          ? [
              {
                id: HOME_IDS.student,
                display_name: "Synthetica Sai Teja",
                admission_no: "2019/0457",
                status: "active",
                class_section: "IX-A",
                section_id: null,
                match: { field: "full_name", score: 0.9 },
              },
            ]
          : [],
      ),
    ];
  }
  if (path === "/api/v1/documents/search" && method === "POST") {
    const words = String(body.query ?? "")
      .toLowerCase()
      .split(" ");
    const rows = circulars().filter((row) =>
      words.every((word) => `${row.title} ${row.issuer}`.toLowerCase().includes(word)),
    );
    return [200, page(rows.map((row) => ({ ...row, id: row.document_id, doc_type: "circular" })))];
  }
  if (path === "/api/v1/tasks" && method === "POST") {
    state.given = true;
    return [201, task(0, String(body.title ?? ""), 4)];
  }
  return undefined;
}
