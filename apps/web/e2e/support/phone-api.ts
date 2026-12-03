/**
 * Canned API for the teacher's phone (e2e/journey-phone.spec.ts, wave Y1-3): one class of 50
 * children, its attendance, marks, report card remarks and parent-teacher meeting, and one
 * change request for the principal to decide.
 *
 * Saves are checked the way the API checks them (a stale `expected_version` is 412; an
 * `Idempotency-Key` seen before answers the first result), so a save whose answer was lost and
 * is sent again shows what a teacher would really see. Answered only for the subjects below;
 * `resetPhone()` (POST /__e2e/reset) starts again and GET /__e2e/phone/saves counts the saves
 * that were stored. Synthetic data only; never used outside tests.
 */
import type { components } from "@schoolos/api-client";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;
type Answer = [number, unknown];

/** A class teacher with one section (role grants of apps/api/app/authz/roles.yaml). */
export const PHONE_TEACHER = "y1-phone-teacher";
/** The principal, between meetings. */
export const PHONE_PRINCIPAL = "y1-phone-principal";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const YEAR_ID = "0192f3a4-0000-7000-8000-0000000000a1";
const STAMP = {
  version: 1,
  created_at: "2026-06-01T04:30:00Z",
  updated_at: "2026-06-01T04:30:00Z",
};
const id = (n: number) => `0192f3a4-0000-7000-8000-0000000b1${n.toString(16).padStart(3, "0")}`;

export const PHONE_IDS = {
  class9: id(0x010),
  section9A: id(0x020),
  exam: id(0x030),
  exam2: id(0x031),
  maths: id(0x040),
  english: id(0x041),
  meeting: id(0x050),
  change: id(0x060),
  evidence: id(0x061),
  membership: id(0x501),
  principal: id(0x502),
} as const;

export const CLASS_SIZE = 50;
/** The child with this roll number (1 to 50). */
export const childId = (roll: number) => id(0x100 + roll);
export const childName = (roll: number) =>
  `Synthetica ${["Ravi Teja", "Anusha Rani", "Venkata Satyanarayana", "Lakshmi", "Kiran"][roll % 5]} ${roll}`;

const ROSTER: Schemas["RosterStudentOut"][] = Array.from({ length: CLASS_SIZE }, (_, i) => ({
  student_id: childId(i + 1),
  full_name: childName(i + 1),
  admission_no: `SYN-${4000 + i + 1}`,
  roll_no: String(i + 1),
}));

const page = <T>(data: T[]) => ({ data, next_cursor: null });
const problem = (status: number, code: string): Answer => [
  status,
  { type: "about:blank", title: code, status, code },
];

const TEACHER_PERMISSIONS = [
  "task.read",
  "student.read_basic",
  "student.read_sensitive",
  "dq.findings.read",
  "dq.readiness.read",
  "document.upload",
  "document.read",
  "kb.ask",
  "insights.read",
  "insights.note",
  "insights.act",
  "attendance.record",
  "attendance.read",
  "attendance_eligibility.read",
  "marks.record",
  "marks.read",
  "report_card.read",
  "report_card.remark",
  "report_card.share",
  "hpc.read",
  "hpc.record",
  "ptm.read",
  "ptm.attendance",
  "exam.schedule.read",
  "support.ticket.create",
  "apaar.consent.read",
  "messaging.optin.record",
  "message.read",
  "consent.read",
];
const PRINCIPAL_PERMISSIONS = [
  "student.read_basic",
  "student.read_sensitive",
  "student.identity_change.approve",
  "student.identity_change.request",
  "document.read",
  "kb.ask",
  "attendance.read",
  "marks.read",
  "report_card.read",
  "report_card.approve",
  "message.read",
  "message.send",
];

/** What the principal's Messages page shows: a notice still going out, two days of runs, a log
    with every part that may be missing (no phone, no guardian, nothing delivered). */
const AUTOMATIC: Schemas["AutomaticOut"] = {
  absence_alerts_enabled: true,
  absence_alert_time: "11:00:00",
  absence_replies_enabled: false,
  late_alerts_enabled: false,
  fee_reminders_enabled: false,
  fee_reminder_time: "10:00:00",
  fee_receipts_enabled: true,
  no_message_dates: [],
  queued_now: 3,
  runs: [
    {
      job: "absence_alerts",
      run_on: "2026-12-02",
      started_at: "2026-12-02T05:30:00Z",
      finished_at: null,
      considered: 4,
      queued: 4,
      counts: {},
    },
  ],
};
const BROADCASTS: Schemas["BroadcastPage"] = {
  items: [
    {
      id: id(0x801),
      notice_id: id(0x802),
      notice_title: null,
      status: "sending",
      section_ids: [PHONE_IDS.section9A],
      resend: false,
      recipients: 50,
      skipped: {},
      languages: { en: 50 },
      language_fallbacks: 0,
      estimated_cost_inr: "6.50",
      queued: 50,
      counts: { queued: 20, sent: 10, delivered: 15, read: 5 },
      requested_by: PHONE_IDS.principal,
      confirmed_at: null,
      completed_at: null,
      created_at: "2026-12-03T04:30:00Z",
    },
  ],
  next_cursor: null,
};
const MESSAGES: Schemas["MessagingMessagePage"] = {
  items: (["delivered", "skipped"] as const).map((status, i) => ({
    id: id(0x810 + i),
    purpose: "absence_alert" as const,
    kind: "template" as const,
    has_link: false,
    template_key: null,
    template_version: null,
    language: "en" as const,
    language_fallback: false,
    guardian_id: null,
    student_id: childId(2),
    source_type: "attendance",
    source_id: id(0x820 + i),
    phone_last4: status === "skipped" ? null : "1234",
    status,
    skip_reason: status === "skipped" ? "no_optin" : null,
    error_code: null,
    error_reason: null,
    attempts: 1,
    queued_at: "2026-12-02T05:30:00Z",
    sent_at: null,
    delivered_at: null,
    read_at: null,
    failed_at: null,
  })),
  next_cursor: null,
};

export function isPhoneSubject(subject: string): boolean {
  return subject === PHONE_TEACHER || subject === PHONE_PRINCIPAL;
}

function me(subject: string): Schemas["app__identity__schemas__MeOut"] {
  const teacher = subject === PHONE_TEACHER;
  return {
    user_id: id(teacher ? 0x511 : 0x512),
    membership_id: teacher ? PHONE_IDS.membership : PHONE_IDS.principal,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: teacher ? "Synthetica Class Teacher" : "Synthetica Principal",
    preferred_language: "en",
    roles: [teacher ? "class_teacher" : "principal"],
    permissions: teacher ? TEACHER_PERMISSIONS : PRINCIPAL_PERMISSIONS,
    scopes: teacher
      ? [{ type: "section", ref: PHONE_IDS.section9A }]
      : [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en"] },
  };
}

const CLASSES: Schemas["ClassOut"][] = [
  {
    id: PHONE_IDS.class9,
    code: "9",
    display_en: "Class 9",
    display_te: "",
    sort_order: 9,
    ...STAMP,
  },
];
const SECTIONS: Schemas["SectionOut"][] = [
  {
    id: PHONE_IDS.section9A,
    academic_year_id: YEAR_ID,
    class_id: PHONE_IDS.class9,
    name: "A",
    class_teacher_membership_id: PHONE_IDS.membership,
    ...STAMP,
  },
];
const SECTION_OUT: Schemas["RecordSectionOut"] = {
  id: PHONE_IDS.section9A,
  class_id: PHONE_IDS.class9,
  academic_year_id: YEAR_ID,
  label: "9A",
};
const EXAM: Schemas["ExamOut"] = {
  id: PHONE_IDS.exam,
  academic_year_id: YEAR_ID,
  name: "Synthetica Formative 1",
  held_on: "2026-07-01",
  locked: false,
  ...STAMP,
};
/** A second exam: with one only, the page chooses it by itself (FR-UI-092). */
const EXAM2: Schemas["ExamOut"] = {
  ...EXAM,
  id: PHONE_IDS.exam2,
  name: "Synthetica Formative 2",
  held_on: "2026-09-01",
};
const SUBJECTS = [
  { id: PHONE_IDS.maths, name: "Mathematics", code: "MAT" },
  { id: PHONE_IDS.english, name: "English", code: "ENG" },
];

interface Mark {
  marks: string | null;
  max_marks: string;
  absent: boolean;
  version: number;
}
type Status = Schemas["AttendanceDayStudent"]["status"];

interface PhoneState {
  attendance: Map<string, { status: NonNullable<Status>; version: number }>;
  marks: Map<string, Mark>;
  remarks: Map<string, { text: string | null; version: number }>;
  came: Map<string, { attended: boolean | null; version: number }>;
  change: "pending" | "approved" | "rejected";
  answers: Map<string, Answer>;
  saves: Record<string, number>;
}

function fresh(): PhoneState {
  return {
    attendance: new Map(),
    marks: new Map(),
    remarks: new Map(),
    came: new Map(),
    change: "pending",
    answers: new Map(),
    saves: {},
  };
}

let state = fresh();

export function resetPhone(): void {
  state = fresh();
}

/** GET /__e2e/phone/saves: how many saves were stored, per kind, and the remarks stored. */
export function phoneSaves() {
  return {
    saves: state.saves,
    remarks: Object.fromEntries([...state.remarks].map(([key, value]) => [key, value.text])),
    marks: Object.fromEntries(state.marks),
    attendance: Object.fromEntries(state.attendance),
    came: Object.fromEntries(state.came),
  };
}

/** POST /__e2e/phone/remark: what another person saves meanwhile. */
export function someoneElsesRemark(student: string, text: string): void {
  state.remarks.set(student, { text, version: (state.remarks.get(student)?.version ?? 0) + 1 });
}

const stored = (kind: string) => {
  state.saves[kind] = (state.saves[kind] ?? 0) + 1;
};
const text = (value: unknown): string | null => (typeof value === "string" ? value : null);
const rows = (body: Body): Body[] => (Array.isArray(body.entries) ? (body.entries as Body[]) : []);

function once(key: string | null, run: () => Answer): Answer {
  const before = key ? state.answers.get(key) : undefined;
  if (before) return before;
  const answer = run();
  if (key && answer[0] < 300) state.answers.set(key, answer);
  return answer;
}

function attendanceDay(date: string): Schemas["AttendanceDayOut"] {
  return {
    section: SECTION_OUT,
    on_date: date,
    marked: ROSTER.some((s) => state.attendance.has(`${s.student_id}:${date}`)),
    draft_keep_hours: 24,
    counts: {},
    students: ROSTER.map((student) => {
      const mark = state.attendance.get(`${student.student_id}:${date}`);
      return { student, status: mark?.status ?? null, version: mark?.version ?? 0 };
    }),
  };
}

/** FR-FIT-083: a month as a real register looks: a few away each day, some for half of it. */
const MONTH_CODES: Record<number, NonNullable<Status>> = {
  0: "absent",
  1: "late",
  2: "half_day",
  3: "leave",
};
function attendanceMonth(month: string): Schemas["AttendanceMonthOut"] {
  const [year = 2026, number = 11] = month.split("-").map(Number);
  const last = new Date(Date.UTC(year, number, 0)).getUTCDate();
  const days = Array.from(
    { length: last },
    (_, i) => `${month}-${String(i + 1).padStart(2, "0")}`,
  ).filter((day) => new Date(`${day}T00:00:00Z`).getUTCDay() !== 0);
  return {
    section: SECTION_OUT,
    school_name: "Synthetica Model High School, Kakinada",
    month,
    school_days: days,
    working_days: days,
    calendar_set: true,
    students: ROSTER.map((student, i) => {
      const marks = Object.fromEntries(
        days.map((day, d) => [day, MONTH_CODES[(i * 7 + d * 11) % 41] ?? "present"] as const),
      );
      const count = (status: string) => Object.values(marks).filter((m) => m === status).length;
      const counts = {
        present: count("present"),
        absent: count("absent"),
        late: count("late"),
        half_day: count("half_day"),
        leave: count("leave"),
        not_marked: 0,
      };
      return {
        student,
        days: marks,
        counts,
        left_on: null,
        to_date: {
          working_days: 100 + days.length,
          days_present: 90 + (i % 10) + counts.present + counts.late + counts.half_day / 2,
        },
      };
    }),
  };
}

/** FR-FIT-084: the day across classes, from what was saved on the phone and two more classes. */
function dayAcross(date: string): Schemas["DayAttendanceOut"] {
  const mine = ROSTER.map((student) => ({
    student,
    status: state.attendance.get(`${student.student_id}:${date}`)?.status ?? null,
  }));
  const count = (status: Status) => mine.filter((row) => row.status === status).length;
  const other = (n: number, label: string, marked: boolean) => ({
    section_id: id(0x900 + n),
    label,
    students: 42,
    present: marked ? 39 : 0,
    late: 0,
    half_day: 0,
    absent: marked ? 3 : 0,
    leave: 0,
    not_marked: marked ? 0 : 42,
    working: true,
  });
  return {
    on_date: date,
    school_name: "Synthetica Model High School, Kakinada",
    sections: [
      {
        section_id: PHONE_IDS.section9A,
        label: "9-A",
        students: CLASS_SIZE,
        present: count("present"),
        late: count("late"),
        half_day: count("half_day"),
        absent: count("absent"),
        leave: count("leave"),
        not_marked: count(null),
        working: true,
      },
      other(1, "9-B", true),
      other(2, "10-A", false),
    ],
    away: [
      ...mine.flatMap(({ student, status }) =>
        status && status !== "present"
          ? [
              {
                student,
                section_id: PHONE_IDS.section9A,
                section_label: "9-A",
                status,
                days_in_a_row: status === "absent" ? 1 : 0,
              },
            ]
          : [],
      ),
      ...["Anitha", "Venkata Satya Naga Durga Prasad", "Lakshmi"].map((name, i) => ({
        student: {
          student_id: id(0x910 + i),
          full_name: `Synthetica ${name}`,
          admission_no: `SYN-${5001 + i}`,
          roll_no: String(4 + i * 9),
        },
        section_id: id(0x901),
        section_label: "9-B",
        status: "absent" as const,
        days_in_a_row: i === 1 ? 4 : 1,
      })),
    ],
  };
}

function saveAttendance(body: Body): Answer {
  const entries = rows(body);
  const keyOf = (entry: Body) => `${text(entry.student_id)}:${text(entry.on_date)}`;
  if (
    entries.some(
      (entry) => (state.attendance.get(keyOf(entry))?.version ?? 0) !== entry.expected_version,
    )
  )
    return problem(412, "attendance_changed");
  for (const entry of entries) {
    const version = (state.attendance.get(keyOf(entry))?.version ?? 0) + 1;
    state.attendance.set(keyOf(entry), { status: entry.status as NonNullable<Status>, version });
  }
  stored("attendance");
  return [
    200,
    {
      written: entries.length,
      unchanged: 0,
      dates: [],
    } satisfies Schemas["WriteResultOut"],
  ];
}

function grid(): Schemas["MarksGridOut"] {
  return {
    section: SECTION_OUT,
    exam: EXAM,
    subjects: SUBJECTS.map((s) => s.name),
    columns: SUBJECTS.map((s) => ({
      subject: s.name,
      subject_id: s.id,
      code: s.code,
      max_marks: "50",
      optional: false,
    })),
    subject_scope: "all",
    students: ROSTER.map((student) => ({
      student,
      marks: SUBJECTS.flatMap((s) => {
        const mark = state.marks.get(`${student.student_id}:${s.name}`);
        return mark
          ? [{ subject: s.name, subject_id: s.id, ...mark, changed_after_lock: false }]
          : [];
      }),
      percent: null,
    })),
  };
}

function saveMarks(body: Body): Answer {
  const entries = rows(body);
  const keyOf = (entry: Body) => `${text(entry.student_id)}:${text(entry.subject)}`;
  if (
    entries.some(
      (entry) => (state.marks.get(keyOf(entry))?.version ?? 0) !== entry.expected_version,
    )
  )
    return problem(412, "marks_changed");
  for (const entry of entries) {
    state.marks.set(keyOf(entry), {
      marks: text(entry.marks),
      max_marks: text(entry.max_marks) ?? "50",
      absent: entry.absent === true,
      version: (state.marks.get(keyOf(entry))?.version ?? 0) + 1,
    });
  }
  stored("marks");
  return [200, { written: entries.length, unchanged: 0, dates: [] }];
}

function remarks(): Schemas["RemarksOut"] {
  return {
    section: SECTION_OUT,
    period: "T1",
    max_chars: 300,
    drafting: "off",
    students: ROSTER.map((student) => {
      const row = state.remarks.get(student.student_id);
      return { student, remark: row?.text ?? null, version: row?.version ?? 0 };
    }),
  };
}

function saveRemarks(body: Body): Answer {
  const entries = rows(body);
  const keyOf = (entry: Body) => text(entry.student_id) ?? "";
  if (
    entries.some(
      (entry) => (state.remarks.get(keyOf(entry))?.version ?? 0) !== entry.expected_version,
    )
  )
    return problem(412, "remarks_changed");
  for (const entry of entries) someoneElsesRemark(keyOf(entry), text(entry.remark) ?? "");
  stored("remarks");
  return [200, { saved: entries.length, removed: 0, unchanged: 0 }];
}

function results(): Schemas["SectionResultsOut"] {
  return {
    section: SECTION_OUT,
    scheme_key: "bseap-cce",
    scheme_name: "AP State Board CCE (FA and SA)",
    period: "T1",
    periods: [{ key: "T1", name: "Term 1" }],
    subjects: SUBJECTS,
    exams: [],
    students: ROSTER.map((student) => ({
      student,
      results: [],
      overall_percent: null,
      overall_grade: null,
    })),
    unlinked_papers: 0,
  };
}

/** Today in India (a meeting is ticked from its own day). */
const today = () => new Date(Date.now() + 5.5 * 3_600_000).toISOString().slice(0, 10);
const slot = (i: number) => {
  const minutes = 9 * 60 + i * 5;
  return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}:00`;
};

function meeting(): Schemas["PtmEventOut"] {
  const ticks = [...state.came.values()];
  return {
    id: PHONE_IDS.meeting,
    academic_year_id: YEAR_ID,
    title: "Synthetica Term 1 meeting",
    period: "T1",
    held_on: today(),
    starts_at: "09:00:00",
    ends_at: "13:30:00",
    slot_minutes: 5,
    attendance_from: "2026-06-01",
    attendance_to: "2026-09-30",
    status: "planned",
    sections: [
      {
        section_id: PHONE_IDS.section9A,
        label: "9A",
        students: CLASS_SIZE,
        slots: CLASS_SIZE,
        came: ticks.filter((t) => t.attended === true).length,
        did_not_come: ticks.filter((t) => t.attended === false).length,
        not_marked: CLASS_SIZE - ticks.filter((t) => t.attended !== null).length,
      },
    ],
    ...STAMP,
  };
}

function meetingSection(): Schemas["PtmSectionOut"] {
  return {
    ptm_id: PHONE_IDS.meeting,
    section_id: PHONE_IDS.section9A,
    title: "Synthetica Term 1 meeting",
    label: "9A",
    period: "T1",
    held_on: today(),
    starts_at: "09:00:00",
    ends_at: "13:30:00",
    slot_minutes: 5,
    slot_times: ROSTER.map((_, i) => slot(i)),
    status: "planned",
    can_manage: false,
    can_mark: true,
    students: ROSTER.map((student, i) => ({
      student_id: student.student_id,
      full_name: student.full_name ?? null,
      admission_no: student.admission_no ?? null,
      roll_no: student.roll_no ?? null,
      guardians: [{ name: `Synthetica Parent ${i + 1}`, relationship: "father" }],
      slot_id: id(0x200 + i),
      slot_version: state.came.get(student.student_id)?.version ?? 1,
      starts_at: slot(i),
      attended: state.came.get(student.student_id)?.attended ?? null,
    })),
  };
}

function saveCame(body: Body): Answer {
  const entries = rows(body);
  const keyOf = (entry: Body) => text(entry.student_id) ?? "";
  if (
    entries.some((entry) => (state.came.get(keyOf(entry))?.version ?? 1) !== entry.expected_version)
  )
    return problem(412, "slots_changed");
  for (const entry of entries) {
    state.came.set(keyOf(entry), {
      attended: typeof entry.attended === "boolean" ? entry.attended : null,
      version: (state.came.get(keyOf(entry))?.version ?? 1) + 1,
    });
  }
  stored("came");
  return [200, meetingSection()];
}

function change(): Schemas["ChangeRequestOut"] {
  return {
    id: PHONE_IDS.change,
    student_id: childId(1),
    attribute_key: "full_name",
    attribute_label_en: "Student name",
    attribute_label_te: "",
    target_source: "admission_register",
    old_value: "Synthetica Ravi",
    new_value: childName(1),
    masked: false,
    reason: "The admission register has the full name.",
    evidence_document_id: PHONE_IDS.evidence,
    status: state.change,
    requested_by: PHONE_IDS.membership,
    requested_at: "2026-11-30T04:30:00Z",
    expires_at: "2026-12-30T04:30:00Z",
    decided_by: state.change === "pending" ? null : PHONE_IDS.principal,
    decided_at: state.change === "pending" ? null : "2026-12-02T04:30:00Z",
    decision_note: null,
    can_decide: state.change === "pending",
    can_cancel: false,
    version: state.change === "pending" ? 1 : 2,
    old_value_id: null,
    applied_value_id: null,
  };
}

/** The phone answer to a request, or undefined when this module does not own the path. */
export function phoneAnswer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
  idempotencyKey: string | null,
): Answer | undefined {
  if (!isPhoneSubject(subject)) return undefined;
  const path = url.pathname;
  const section = `/api/v1/sections/${PHONE_IDS.section9A}`;
  const marks = `${section}/exams/${PHONE_IDS.exam}/marks`;
  const ptm = `/api/v1/ptm-events/${PHONE_IDS.meeting}`;
  const requests = "/api/v1/change-requests";
  if (method === "GET") {
    const date = url.searchParams.get("date") ?? today();
    const answers: Record<string, () => unknown> = {
      "/api/v1/me": () => me(subject),
      "/api/v1/classes": () => page(CLASSES),
      "/api/v1/sections": () => page(SECTIONS),
      "/api/v1/exams": () => [EXAM, EXAM2],
      [`${section}/attendance`]: () => attendanceDay(date),
      [`${section}/attendance/month`]: () =>
        attendanceMonth(url.searchParams.get("month") ?? today().slice(0, 7)),
      "/api/v1/attendance/day": () => dayAcross(date),
      [marks]: grid,
      [`${marks}/history`]: () => ({ section: SECTION_OUT, exam: EXAM, changes: [] }),
      [`${section}/results`]: results,
      [`${section}/report-card-remarks`]: remarks,
      [`${section}/report-cards/readiness`]: () => ({
        section: SECTION_OUT,
        period: "T1",
        scheme_key: "bseap-cce",
        students: CLASS_SIZE,
        remarks_written: state.remarks.size,
        exams: [],
        missing_exam_types: [],
        unlocked_exam_ids: [],
        ready: false,
        batch_id: null,
      }),
      "/api/v1/ptm-events": () => ({ items: [meeting()] }) satisfies Schemas["PtmEventsOut"],
      [ptm]: meeting,
      [`${ptm}/sections/${PHONE_IDS.section9A}`]: meetingSection,
      [`${ptm}/invitations`]: () => ({ total: 0, statuses: {}, items: [], next_cursor: null }),
      "/api/v1/messaging/settings": () => ({ connected: true }),
      // The paged fallback of the stand-in has no `items` or `runs`: the principal's Messages
      // page fell on its error screen over data the API never sends.
      "/api/v1/messaging/automatic": () => AUTOMATIC,
      "/api/v1/messaging/broadcasts": () => BROADCASTS,
      [requests]: () => page([change()]),
      [`${requests}/${PHONE_IDS.change}`]: change,
    };
    const answer = answers[path];
    return answer ? [200, answer()] : undefined;
  }
  if (path === `${section}/attendance` && method === "POST")
    return once(idempotencyKey, () => saveAttendance(body));
  if (path === marks && method === "POST") return once(idempotencyKey, () => saveMarks(body));
  if (path === `${section}/report-card-remarks` && method === "PUT") return saveRemarks(body);
  if (path === `${ptm}/sections/${PHONE_IDS.section9A}/attendance` && method === "PUT")
    return saveCame(body);
  if (path === "/api/v1/messages/search" && method === "POST" && subject === PHONE_PRINCIPAL) {
    return [200, MESSAGES];
  }
  if (path === "/api/v1/messages/search" && method === "POST" && subject === PHONE_TEACHER) {
    return [
      422,
      {
        type: "about:blank",
        title: "Invalid",
        status: 422,
        code: "validation_error",
        errors: [{ field: "student_id", code: "filter_required" }],
      },
    ];
  }
  if (path === `${requests}/${PHONE_IDS.change}/approve` && method === "POST") {
    if (state.change !== "pending") return problem(409, "request_not_pending");
    state.change = "approved";
    stored("change");
    return [200, change()];
  }
  return undefined;
}
