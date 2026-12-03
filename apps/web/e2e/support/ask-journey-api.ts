/**
 * Canned API for the wave Q4 journey "documents, Ask and notices" (e2e/journey-ask.spec.ts;
 * lead decision D103): one circular read with AI whose suggested deadline becomes a task, the
 * notice it drafts, and the WhatsApp reach of one section with the families not reached.
 *
 * Answered only for the stand-in sign-in names below; everything else they ask for is answered
 * by the shared stand-in (the Ask stream, paged empty lists, the school, the year).
 * `resetAskJourney()` (POST /__e2e/reset) starts again. Synthetic data only; never used outside
 * tests. Shapes follow apps/api/openapi.json through the generated types.
 */
import type { components } from "@schoolos/api-client";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;

/** The office admin who uploads circulars, confirms deadlines and drafts notices. */
export const Q4_OFFICE = "q4-ask-office";
/** The class teacher of IX-A, who follows up the families WhatsApp does not reach. */
export const Q4_TEACHER = "q4-ask-teacher";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const id = (n: number) => `0192f3a4-0000-7000-8000-0000000a4${n.toString(16).padStart(3, "0")}`;

export const Q4_IDS = {
  circular: id(0x010),
  reading: id(0x011),
  suggestion: id(0x012),
  task: id(0x020),
  notice: id(0x030),
  section9A: id(0x040),
  student: id(0x050),
  guardian: id(0x051),
  office: id(0x501),
  teacher: id(0x502),
} as const;

export const Q4_TEXT = {
  circular: "Synthetic library audit circular",
  suggestion: "Submit the library stock register",
  task: "Submit the library stock register",
  notice: "Library audit",
  child: "Synthetica Kiran",
} as const;

export function isAskJourneySubject(subject: string): boolean {
  return subject === Q4_OFFICE || subject === Q4_TEACHER;
}

const page = <T>(data: T[]) => ({ data, next_cursor: null });
const iso = (days = 0) => new Date(Date.now() + days * 86_400_000).toISOString();
const day = (days = 0) => iso(days).slice(0, 10);

const OFFICE_PERMISSIONS = [
  "student.read_basic",
  "document.read",
  "document.upload",
  "document.manage_acl",
  "kb.ask",
  "kb.verified_answer.manage",
  "circular.review",
  "task.read",
  "task.read_all",
  "task.manage",
  "notice.draft",
  "message.read",
  "messaging.optin.record",
];
const TEACHER_PERMISSIONS = ["student.read_basic", "document.read", "kb.ask", "message.read"];

function me(subject: string): Schemas["app__identity__schemas__MeOut"] {
  const office = subject === Q4_OFFICE;
  return {
    user_id: office ? id(0x511) : id(0x512),
    membership_id: office ? Q4_IDS.office : Q4_IDS.teacher,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: office ? "Synthetica Office Admin" : "Synthetica Class Teacher",
    preferred_language: "en",
    roles: [office ? "office_admin" : "class_teacher"],
    permissions: office ? OFFICE_PERMISSIONS : TEACHER_PERMISSIONS,
    scopes: office ? [{ type: "school", ref: null }] : [{ type: "section", ref: Q4_IDS.section9A }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en"] },
  };
}

const OFFICE_MEMBER: Schemas["app__circulars__schemas__MemberOut"] = {
  membership_id: Q4_IDS.office,
  display_name: "Synthetica Office Admin",
};

interface State {
  confirmed: boolean;
  noticeDrafted: boolean;
}
let state: State = { confirmed: false, noticeDrafted: false };

export function resetAskJourney(): void {
  state = { confirmed: false, noticeDrafted: false };
}

const CITATION: Schemas["CitationOut"] = {
  source: `sos://doc/${Q4_IDS.circular}/v1#p1`,
  passage: 1,
  page: 1,
  quote:
    "All Headmasters are requested to submit the library stock register on or before the date.",
};

function suggestion(): Schemas["SuggestionOut"] {
  return {
    id: Q4_IDS.suggestion,
    position: 1,
    title: Q4_TEXT.suggestion,
    details: null,
    due_on: day(3),
    citation: CITATION,
    status: state.confirmed ? "confirmed" : "suggested",
    task_id: state.confirmed ? Q4_IDS.task : null,
    decided_at: state.confirmed ? iso() : null,
    version: state.confirmed ? 2 : 1,
  };
}

function circular(): Schemas["CircularOut"] {
  return {
    document_id: Q4_IDS.circular,
    title: Q4_TEXT.circular,
    issuer: "District Educational Officer",
    issued_on: day(),
    current_version_no: 1,
    reading_status: "ready",
    reading_error: null,
    reviewed: false,
    open_suggestions: state.confirmed ? 0 : 1,
    tasks: state.confirmed ? 1 : 0,
    given_to: null,
    created_at: iso(-1),
  };
}

function circularDetail(): Schemas["CircularDetail"] {
  return {
    ...circular(),
    whole_school: true,
    sensitivity: "C1",
    reading: {
      id: Q4_IDS.reading,
      version_no: 1,
      status: "ready",
      error_code: null,
      issuer: "Office of the District Educational Officer, Guntur",
      reference_no: "Rc.No.789/Q4/2026",
      issued_on: day(),
      subject: "Synthetic library audit for 2026-27",
      summary_en: "Schools must submit the library stock register this week.",
      summary_te: null,
      summary_sources: [CITATION],
      suggestions: [suggestion()],
      suggestions_dropped: 0,
      passages_sent: 1,
      passages_total: 1,
      attempts: 1,
      can_retry: false,
      ai_generated: true,
      reviewed_at: null,
      reviewed_by: null,
      completed_at: iso(-1),
      version: 1,
    },
  };
}

function task(): Schemas["TaskOut"] {
  return {
    id: Q4_IDS.task,
    title: Q4_TEXT.task,
    details: null,
    owner: OFFICE_MEMBER,
    due_on: day(3),
    status: "open",
    overdue: false,
    source: "circular",
    document_id: Q4_IDS.circular,
    citation: CITATION,
    created_by: OFFICE_MEMBER,
    created_at: iso(),
    completed_at: null,
    cancelled_at: null,
    version: 1,
  };
}

function notice(): Schemas["NoticeOut"] {
  return {
    id: Q4_IDS.notice,
    source: "circular",
    document_id: Q4_IDS.circular,
    status: "draft",
    ai_drafted: true,
    draft_error: null,
    title_en: Q4_TEXT.notice,
    body_en: "Please return all library books by the end of this week.",
    title_te: "",
    body_te: "",
    created_by: OFFICE_MEMBER,
    approved_by: null,
    approved_at: null,
    render_status: null,
    render_error: null,
    files_available: false,
    created_at: iso(),
    updated_at: iso(),
    version: 2,
  };
}

const SETTINGS: Schemas["MessagingSettingsOut"] = {
  notices_enabled: true,
  absence_alerts_enabled: true,
  fee_reminders_enabled: false,
  fee_receipts_enabled: false,
  absence_alert_time: "11:00:00",
  quiet_start: "21:00:00",
  quiet_end: "07:00:00",
  daily_cap: null,
  default_daily_cap: null,
  office_phone: null,
  no_message_dates: [],
  contact_changes_enabled: false,
  absence_replies_enabled: false,
  absence_replies_template_ready: false,
  late_alerts_enabled: false,
  utility_rate_inr: "0.12",
  gst_percent: "18",
  version: 1,
};

const COVERAGE: Schemas["CoverageOut"] = {
  category: "notices",
  students: 40,
  students_reached: 38,
  guardians: 70,
  guardians_opted_in: 60,
  min_count: 5,
  window_days: 30,
  sections: [
    {
      section_id: Q4_IDS.section9A,
      label: "IX-A",
      students: 40,
      students_reached: 38,
      guardians: 70,
      guardians_opted_in: 60,
      guardians_without_mobile: 1,
    },
  ],
};

const AUTOMATIC: Schemas["AutomaticOut"] = {
  absence_alerts_enabled: true,
  absence_alert_time: "11:00:00",
  absence_replies_enabled: false,
  late_alerts_enabled: false,
  fee_reminders_enabled: false,
  fee_reminder_time: "10:00:00",
  fee_receipts_enabled: false,
  no_message_dates: [],
  queued_now: 0,
  runs: [],
};

const NOT_REACHED: Schemas["NotReachedOut"] = {
  section_id: Q4_IDS.section9A,
  label: "IX-A",
  category: "notices",
  students: 2,
  truncated: false,
  items: [
    {
      student_id: Q4_IDS.student,
      name: Q4_TEXT.child,
      class_section: "IX-A",
      guardians: [
        {
          guardian_id: Q4_IDS.guardian,
          relationship: "mother",
          is_primary: true,
          reason: "stopped",
        },
      ],
    },
  ],
};

const SECTIONS: Schemas["SectionOut"][] = [
  {
    id: Q4_IDS.section9A,
    academic_year_id: "0192f3a4-0000-7000-8000-0000000000a1",
    class_id: "0192f3a4-0000-7000-8000-0000000000c6",
    name: "A",
    class_teacher_membership_id: Q4_IDS.teacher,
    version: 1,
    created_at: "2026-06-01T04:30:00Z",
    updated_at: "2026-06-01T04:30:00Z",
  },
];

/** This journey's answer, or undefined to fall through to the shared stand-in. */
export function askJourneyAnswer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
): [number, unknown] | undefined {
  if (!isAskJourneySubject(subject)) return undefined;
  const path = url.pathname;
  const get = method === "GET";
  const post = method === "POST";
  if (path === "/api/v1/me" && get) return [200, me(subject)];
  if (path === "/api/v1/messaging/settings" && get) return [200, SETTINGS];
  if (path === "/api/v1/messaging/coverage" && get) return [200, COVERAGE];
  if (path === "/api/v1/messaging/automatic" && get) return [200, AUTOMATIC];
  // The closures list needs message.read school-wide (FR-MSG-054): 403 for a class teacher.
  if (path === "/api/v1/messaging/closures" && get)
    return subject === Q4_TEACHER
      ? [403, { type: "about:blank", title: "Forbidden", status: 403, code: "forbidden" }]
      : [200, { items: [], reasons: ["weather"], uses: 0, uses_window_days: 120,
                window_start: "06:00:00", window_end: "21:30:00" }]; // prettier-ignore
  // The delivery log pages with `items` (MessagingMessagePage), not `data`.
  if (path === "/api/v1/messages/search" && post) return [200, { items: [], next_cursor: null }];
  if (path === `/api/v1/sections/${Q4_IDS.section9A}/optins/not-reached` && get)
    return [200, NOT_REACHED];
  if (path === "/api/v1/sections" && get) return [200, page(SECTIONS)];
  if (path === "/api/v1/circulars" && get) return [200, page([circular()])];
  if (path === `/api/v1/circulars/${Q4_IDS.circular}` && get) return [200, circularDetail()];
  if (path === `/api/v1/circular-suggestions/${Q4_IDS.suggestion}/confirm` && post) {
    state.confirmed = true;
    const title = typeof body.title === "string" ? body.title : Q4_TEXT.task;
    return [201, { ...task(), title }];
  }
  if (path === "/api/v1/task-assignees" && get)
    return [
      200,
      [
        {
          membership_id: Q4_IDS.office,
          display_name: "Synthetica Office Admin",
          roles: ["office_admin"],
        },
      ],
    ];
  if (path === "/api/v1/tasks" && get) {
    const due = url.searchParams.get("due");
    const open = state.confirmed && (due === null || due === "week");
    return [200, page(open ? [task()] : [])];
  }
  if (path === `/api/v1/tasks/${Q4_IDS.task}` && get) return [200, task()];
  if (path === "/api/v1/notices" && post) {
    state.noticeDrafted = true;
    return [202, { ...notice(), status: "drafting", ai_drafted: false }];
  }
  if (path === "/api/v1/notices" && get) return [200, page(state.noticeDrafted ? [notice()] : [])];
  if (path === `/api/v1/notices/${Q4_IDS.notice}` && get) return [200, notice()];
  return undefined;
}
