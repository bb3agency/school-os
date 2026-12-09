/**
 * Canned API for the wave Q4 "exams to parents" journey (e2e/journey-exams.spec.ts; lead
 * decision D103). It extends the Q3 academics school (academics-api.ts: class 9, section 9A, one
 * exam, two students) with what Q3-3 did not walk: the subject catalogue and its subject
 * teacher, a locked exam whose report cards are generated and wait for the principal, the
 * approval that queues one PDF per card on the print workers (made 1.5 s later, as a worker
 * would), the parent link switch that stays off (owner decision pending), and a subject
 * teacher's invigilation duty on "My duties".
 *
 * Answered only for the two stand-in sign-in names below; any other path goes on to the Q3
 * academics answers (as its principal) and then to the shared stand-in. `resetExams()`
 * (POST /__e2e/reset) starts again. Synthetic data only; never used outside tests.
 */
import type { components } from "@schoolos/api-client";
import {
  ACADEMICS_IDS,
  ACADEMICS_PRINCIPAL,
  ACADEMICS_TEXT,
  academicsAnswer,
} from "./academics-api";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;

/** A principal who runs exams through to parents. */
export const EXAMS_PRINCIPAL = "q4-exams";
/** A subject teacher with an invigilation duty (no class of their own). */
export const EXAMS_TEACHER = "q4-exams-teacher";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const YEAR_ID = "0192f3a4-0000-7000-8000-0000000000a1";
const id = (n: number) => `0192f3a4-0000-7000-8000-0000000a4${n.toString(16).padStart(3, "0")}`;

export const EXAMS_IDS = {
  maths: id(0x010),
  english: id(0x011),
  batch: id(0x020),
  cardRavi: id(0x021),
  cardAnusha: id(0x022),
  plan: id(0x030),
  room: id(0x031),
  principalMembership: id(0x501),
  teacherMembership: id(0x502),
} as const;

export const EXAMS_TEXT = {
  teacher: "Synthetica Teacher Prakash",
  room: "Synthetic Room 12",
  pdfDelayMs: 1500,
} as const;

export function isExamsSubject(subject: string): boolean {
  return subject === EXAMS_PRINCIPAL || subject === EXAMS_TEACHER;
}

const PRINCIPAL_PERMISSIONS = [
  "student.read_basic",
  "attendance.read",
  "completeness.read",
  "exam.schedule.read",
  "exam.schedule.manage",
  "exam.manage",
  "marks.read",
  "marks.record",
  "report_card.read",
  "report_card.generate",
  "report_card.approve",
  "report_card.remark",
  "report_card.share",
  "hpc.read",
  "ptm.read",
  "ptm.manage",
  "year_result.read",
  "year_result.confirm",
  "tenant.structure.manage",
  "subject.allocate",
];
const TEACHER_PERMISSIONS = ["exam.schedule.read", "marks.subject.read", "marks.subject.record"];

function me(subject: string): Schemas["app__identity__schemas__MeOut"] {
  const teacher = subject === EXAMS_TEACHER;
  return {
    user_id: teacher ? id(0x512) : id(0x511),
    membership_id: teacher ? EXAMS_IDS.teacherMembership : EXAMS_IDS.principalMembership,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: teacher ? EXAMS_TEXT.teacher : "Synthetica Principal",
    preferred_language: "en",
    roles: [teacher ? "teacher" : "principal"],
    permissions: teacher ? TEACHER_PERMISSIONS : PRINCIPAL_PERMISSIONS,
    scopes: teacher ? [] : [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en"] },
  };
}

const SECTION_OUT: Schemas["RecordSectionOut"] = {
  id: ACADEMICS_IDS.section9A,
  class_id: ACADEMICS_IDS.class9,
  academic_year_id: YEAR_ID,
  label: "9A",
};

function subject(subjectId: string, code: string, name: string, position: number) {
  return {
    id: subjectId,
    academic_year_id: YEAR_ID,
    class_id: ACADEMICS_IDS.class9,
    code,
    name,
    max_marks: "100",
    optional: false,
    language_group: null,
    board_codes: [],
    position,
    source: "default" as const,
    retired: false,
    in_use: true,
    version: 1,
  } satisfies Schemas["SubjectOut"];
}
const SUBJECTS = [
  subject(EXAMS_IDS.maths, "MAT", "Mathematics", 1),
  subject(EXAMS_IDS.english, "ENG", "English", 2),
];

interface ExamsState {
  /** When the principal approved the batch (ms), or null while it waits. */
  approvedAt: number | null;
}

let state: ExamsState = { approvedAt: null };

export function resetExams(): void {
  state = { approvedAt: null };
}

function batch(): Schemas["ReportCardBatchDetailOut"] {
  const approved = state.approvedAt !== null;
  const made = approved && Date.now() - (state.approvedAt ?? 0) >= EXAMS_TEXT.pdfDelayMs;
  const pdf = made ? "ready" : approved ? "queued" : "none";
  const card = (cardId: string, index: number) => ({
    id: cardId,
    student: {
      student_id: index === 0 ? ACADEMICS_IDS.ravi : ACADEMICS_IDS.anusha,
      full_name: index === 0 ? ACADEMICS_TEXT.ravi : ACADEMICS_TEXT.anusha,
      admission_no: `SYN-330${index + 1}`,
      roll_no: String(index + 1),
    },
    generation: 1,
    pdf_status: pdf as Schemas["ReportCardOut"]["pdf_status"],
    pdf_generation: made ? 1 : null,
    has_pdf: made,
    version: 1,
  });
  return {
    id: EXAMS_IDS.batch,
    academic_year_id: YEAR_ID,
    section: SECTION_OUT,
    period: "T1",
    period_name: "Term 1",
    scheme_key: "bseap-cce",
    scheme_version: 1,
    status: approved ? "approved" : "pending_approval",
    generation: 1,
    print_rank: false,
    generated_at: "2026-07-12T05:00:00Z",
    approved_at: approved ? "2026-07-13T05:00:00Z" : null,
    cards: 2,
    pdfs_ready: made ? 2 : 0,
    outdated: false,
    version: approved ? 2 : 1,
    items: [card(EXAMS_IDS.cardRavi, 0), card(EXAMS_IDS.cardAnusha, 1)],
  };
}

function readiness(): Schemas["ReportCardReadinessOut"] {
  return {
    section: SECTION_OUT,
    period: "T1",
    scheme_key: "bseap-cce",
    students: 2,
    remarks_written: 2,
    exams: [
      {
        exam_id: ACADEMICS_IDS.exam,
        name: ACADEMICS_TEXT.exam,
        exam_type: "FA1",
        locked: true,
        papers: 2,
      },
    ],
    missing_exam_types: [],
    unlocked_exam_ids: [],
    ready: true,
    batch_id: EXAMS_IDS.batch,
  };
}

const LINKS_OFF = { enabled: false, link_days: 30, version: 0 };

function teacherAnswer(path: string, get: boolean): [number, unknown] | undefined {
  if (path === "/api/v1/invigilation-duties/mine" && get) {
    return [
      200,
      {
        items: [
          {
            exam_id: ACADEMICS_IDS.exam,
            exam_name: ACADEMICS_TEXT.exam,
            plan_id: EXAMS_IDS.plan,
            sits_on: "2026-07-01",
            session: "FN",
            room_id: EXAMS_IDS.room,
            room_name: EXAMS_TEXT.room,
          },
        ],
      } satisfies Schemas["MyDutiesOut"],
    ];
  }
  if (path === "/api/v1/subject-allocations/mine" && get) {
    return [
      200,
      {
        academic_year_id: YEAR_ID,
        allocations: [{ section: SECTION_OUT, subject: SUBJECTS[0]! }],
      } satisfies Schemas["MyAllocationsOut"],
    ];
  }
  return undefined;
}

/** The journey's answer to a request, or undefined when this module does not own the path. */
export function examsAnswer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
): [number, unknown] | undefined {
  if (!isExamsSubject(subject)) return undefined;
  const path = url.pathname;
  const get = method === "GET";
  if (path === "/api/v1/me" && get) return [200, me(subject)];
  if (subject === EXAMS_TEACHER) {
    return teacherAnswer(path, get) ?? academicsAnswer(method, url, ACADEMICS_PRINCIPAL, body);
  }
  const section = `/api/v1/sections/${ACADEMICS_IDS.section9A}`;
  const batchPath = `/api/v1/report-card-batches/${EXAMS_IDS.batch}`;
  if (path === `/api/v1/academic-years/${YEAR_ID}/subjects` && get) {
    return [
      200,
      {
        academic_year_id: YEAR_ID,
        defaults_verified: false,
        classes: [
          { class_id: ACADEMICS_IDS.class9, label: "Class 9", board: "BSEAP", subjects: SUBJECTS },
        ],
      } satisfies Schemas["SubjectCatalogueOut"],
    ];
  }
  if (path === "/api/v1/subject-allocations/teachers" && get) {
    return [
      200,
      {
        teachers: [
          { membership_id: EXAMS_IDS.teacherMembership, display_name: EXAMS_TEXT.teacher },
        ],
      } satisfies Schemas["TeachersOut"],
    ];
  }
  if (path === `${section}/subject-allocations` && get) {
    return [
      200,
      {
        section: SECTION_OUT,
        subjects: SUBJECTS,
        allocations: [
          {
            subject_id: EXAMS_IDS.maths,
            membership_id: EXAMS_IDS.teacherMembership,
            display_name: EXAMS_TEXT.teacher,
          },
        ],
      } satisfies Schemas["SectionAllocationsOut"],
    ];
  }
  if (path === `${section}/report-cards/readiness` && get) return [200, readiness()];
  if (path === batchPath && get) return [200, batch()];
  if (path === `${batchPath}/approve` && method === "POST") {
    if (state.approvedAt !== null) {
      return [
        409,
        { type: "about:blank", title: "Approved", status: 409, code: "already_approved" },
      ];
    }
    state.approvedAt = Date.now();
    return [200, batch()];
  }
  if (path === "/api/v1/report-card-batches" && get) {
    const summary: Partial<Schemas["ReportCardBatchDetailOut"]> = batch();
    delete summary.items;
    return [200, { academic_year_id: YEAR_ID, batches: [summary] }];
  }
  // The parent link waits on an owner decision: off, nothing shareable.
  if (path === "/api/v1/report-cards/settings/parent-links" && get) return [200, LINKS_OFF];
  if (path === `${batchPath}/parent-links` && get) {
    const current = batch();
    return [
      200,
      {
        batch_id: EXAMS_IDS.batch,
        status: current.status,
        enabled: false,
        shareable: false,
        blocked_reason: "links_off",
        cards: 2,
        cards_with_link: 0,
        cards_viewed: 0,
        link_days: 30,
      } satisfies Schemas["ReportCardBatchShareOut"],
    ];
  }
  return academicsAnswer(method, url, ACADEMICS_PRINCIPAL, body);
}
