/**
 * Canned API for the wave Q3 academics journey (e2e/journey-academics.spec.ts; lead decision
 * D98): one section and one exam whose lock is shared by the marks grid and report card
 * readiness (FR-RC-011), and one admissions enquiry that is admitted with the admission fee
 * (FR-ENQ-024, FR-ENQ-029), leading to the student record and the fee receipt.
 *
 * Answered only for the stand-in sign-in name below; everything else this subject asks for is
 * answered by the shared stand-in (paged empty lists, the school, the year). `resetAcademics()`
 * (POST /__e2e/reset) starts again. Synthetic data only; never used outside tests.
 */
import type { components } from "@schoolos/api-client";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;

/** A principal who runs the academic year end to end. */
export const ACADEMICS_PRINCIPAL = "q3-academics";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const YEAR_ID = "0192f3a4-0000-7000-8000-0000000000a1";
const STAMP = {
  version: 1,
  created_at: "2026-06-01T04:30:00Z",
  updated_at: "2026-06-01T04:30:00Z",
};
const id = (n: number) => `0192f3a4-0000-7000-8000-0000000a3${n.toString(16).padStart(3, "0")}`;

export const ACADEMICS_IDS = {
  class9: id(0x010),
  section9A: id(0x020),
  exam: id(0x030),
  enquiry: id(0x040),
  plan: id(0x050),
  student: id(0x060),
  guardian: id(0x061),
  receipt: id(0x070),
  account: id(0x071),
  ravi: id(0x101),
  anusha: id(0x102),
  membership: id(0x501),
} as const;

export const ACADEMICS_TEXT = {
  exam: "Synthetica Formative 1",
  ravi: "Synthetica Ravi Teja",
  anusha: "Synthetica Anusha Rani",
  child: "Synthetica Vihaan",
  guardian: "Synthetica Parent",
  receiptNumber: "AF/2026/0001",
} as const;

export function isAcademicsSubject(subject: string): boolean {
  return subject === ACADEMICS_PRINCIPAL;
}

const page = <T>(data: T[]) => ({ data, next_cursor: null });

const PERMISSIONS = [
  "student.read_basic",
  "student.create",
  "student.update_nonidentity",
  "attendance.read",
  "attendance.record",
  "attendance_eligibility.read",
  "completeness.read",
  "exam.schedule.read",
  "exam.manage",
  "marks.read",
  "marks.record",
  "report_card.read",
  "report_card.generate",
  "report_card.approve",
  "hpc.read",
  "insights.read",
  "ptm.read",
  "year_result.read",
  "year_result.confirm",
  "tenant.structure.manage",
  "apaar.consent.read",
  "apaar.consent.record",
  "admissions.read",
  "admissions.manage",
  "admissions.admit",
  "admissions.reports",
  "fee.collect",
  "fee.read",
];

function me(): Schemas["app__identity__schemas__MeOut"] {
  return {
    user_id: id(0x511),
    membership_id: ACADEMICS_IDS.membership,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: "Synthetica Principal",
    preferred_language: "en",
    roles: ["principal"],
    permissions: PERMISSIONS,
    scopes: [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en"] },
  };
}

const CLASSES: Schemas["ClassOut"][] = [
  {
    id: ACADEMICS_IDS.class9,
    code: "9",
    display_en: "Class 9",
    display_te: "",
    sort_order: 9,
    ...STAMP,
  },
];
const SECTIONS: Schemas["SectionOut"][] = [
  {
    id: ACADEMICS_IDS.section9A,
    academic_year_id: YEAR_ID,
    class_id: ACADEMICS_IDS.class9,
    name: "A",
    class_teacher_membership_id: ACADEMICS_IDS.membership,
    ...STAMP,
  },
];
const SECTION_OUT: Schemas["RecordSectionOut"] = {
  id: ACADEMICS_IDS.section9A,
  class_id: ACADEMICS_IDS.class9,
  academic_year_id: YEAR_ID,
  label: "9A",
};
const ROSTER: Schemas["RosterStudentOut"][] = [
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

interface AcademicsState {
  locked: boolean;
  admitted: boolean;
  lastAdmit: Body | null;
}

let state: AcademicsState = { locked: false, admitted: false, lastAdmit: null };

export function resetAcademics(): void {
  state = { locked: false, admitted: false, lastAdmit: null };
}

/** GET /__e2e/academics/last-admit: the admit body as received. */
export function lastAcademicsAdmit(): Body | null {
  return state.lastAdmit;
}

function exam(): Schemas["ExamOut"] {
  return {
    id: ACADEMICS_IDS.exam,
    academic_year_id: YEAR_ID,
    name: ACADEMICS_TEXT.exam,
    held_on: "2026-07-01",
    exam_type: "FA1",
    term: "T1",
    component: "formative",
    scheme_key: "bseap-cce",
    locked: state.locked,
    locked_at: state.locked ? "2026-07-10T05:00:00Z" : null,
    unlocked_at: null,
    unlock_reason: null,
    ...STAMP,
    version: state.locked ? 2 : 1,
  };
}

function grid(): Schemas["MarksGridOut"] {
  return {
    section: SECTION_OUT,
    exam: exam(),
    subjects: ["Mathematics"],
    subject_scope: "all",
    students: ROSTER.map((student, index) => ({
      student,
      marks: [
        {
          subject: "Mathematics",
          marks: index === 0 ? "18" : "15",
          max_marks: "20",
          absent: false,
          version: 1,
          changed_after_lock: false,
        },
      ],
      percent: null,
    })),
  };
}

function results(): Schemas["SectionResultsOut"] {
  return {
    section: SECTION_OUT,
    scheme_key: "bseap-cce",
    scheme_name: "AP State Board CCE (FA and SA)",
    period: "T1",
    periods: [{ key: "T1", name: "Term 1" }],
    subjects: [{ id: id(0x090), code: "MAT", name: "Mathematics" }],
    exams: [
      {
        exam_id: ACADEMICS_IDS.exam,
        name: ACADEMICS_TEXT.exam,
        exam_type: "FA1",
        term: "T1",
        component: "formative",
        held_on: "2026-07-01",
        locked: state.locked,
      },
    ],
    students: ROSTER.map((student) => ({
      student,
      results: [],
      overall_percent: null,
      overall_grade: null,
    })),
    unlinked_papers: 0,
  };
}

function readiness(): Schemas["ReportCardReadinessOut"] {
  return {
    section: SECTION_OUT,
    period: "T1",
    scheme_key: "bseap-cce",
    students: ROSTER.length,
    remarks_written: 0,
    exams: [
      {
        exam_id: ACADEMICS_IDS.exam,
        name: ACADEMICS_TEXT.exam,
        exam_type: "FA1",
        locked: state.locked,
        papers: 2,
      },
    ],
    missing_exam_types: [],
    unlocked_exam_ids: state.locked ? [] : [ACADEMICS_IDS.exam],
    ready: state.locked,
    batch_id: null,
  };
}

function enquiry(): Schemas["EnquiryDetailOut"] {
  return {
    id: ACADEMICS_IDS.enquiry,
    academic_year_id: YEAR_ID,
    year_label: "2026-27",
    class_id: ACADEMICS_IDS.class9,
    class_label: "Class 9",
    child_first_name: ACADEMICS_TEXT.child,
    guardian_name: ACADEMICS_TEXT.guardian,
    phone_last4: "0101",
    source: "walk_in",
    stage: state.admitted ? "admitted" : "offered",
    lost_reason: null,
    assigned: null,
    next_follow_up_on: null,
    follow_up_state: "none",
    appointment_at: null,
    appointment_kind: null,
    whatsapp_agreed: false,
    sibling_guardian_id: null,
    duplicate_of: null,
    student_id: state.admitted ? ACADEMICS_IDS.student : null,
    fee_receipt_id: state.admitted ? ACADEMICS_IDS.receipt : null,
    admitted_at: state.admitted ? "2026-06-10T05:00:00Z" : null,
    contact_cleared: false,
    ...STAMP,
    version: state.admitted ? 2 : 1,
    phone: "+919000000101",
    notes: null,
    whatsapp_agreed_at: null,
    whatsapp_agreed_by_name: null,
    timeline: [],
    duplicates: [],
    siblings: [],
    can_send_confirmation: false,
  };
}

function admitPreview(): Schemas["AdmitPreviewOut"] {
  return {
    enquiry_id: ACADEMICS_IDS.enquiry,
    child_first_name: ACADEMICS_TEXT.child,
    guardian_name: ACADEMICS_TEXT.guardian,
    proposed_admission_no: "SYN-3303",
    sections: [{ id: ACADEMICS_IDS.section9A, name: "9A" }],
    sibling: null,
    seats_remaining: 12,
    fees_on: true,
    can_collect_fee: true,
    plans: [{ id: ACADEMICS_IDS.plan, name: "Class 9 day scholar", category_code: null }],
  };
}

function receipt(): Schemas["ReceiptOut"] {
  return {
    id: ACADEMICS_IDS.receipt,
    receipt_number: ACADEMICS_TEXT.receiptNumber,
    financial_year: "2026-27",
    receipt_date: "2026-06-10",
    amount: "1000.00",
    amount_in_words: "Rupees one thousand only",
    mode: "cash",
    mode_details: {},
    utr: null,
    status: "issued",
    account_id: ACADEMICS_IDS.account,
    student_id: ACADEMICS_IDS.student,
    student_name: `${ACADEMICS_TEXT.child} Synthetic`,
    class_section: "9A",
    admission_no: "SYN-3303",
    collected_by: ACADEMICS_IDS.membership,
    collected_by_name: "Synthetica Principal",
    issued_at: "2026-06-10T05:00:00Z",
    lines: [
      {
        instalment_no: 1,
        label: "Admission fee",
        head_code: "ADM",
        head_name: "Admission fee",
        amount: "1000.00",
      },
    ],
    content_sha256: "0".repeat(64),
    pdf_status: "ready",
    cancelled_on: null,
    cancellation: null,
    refunded: "0.00",
    refunds: [],
    version: 1,
  };
}

function admit(body: Body): [number, unknown] {
  state.lastAdmit = body;
  if (state.admitted) {
    return [409, { type: "about:blank", title: "Admitted", status: 409, code: "enquiry_admitted" }];
  }
  state.admitted = true;
  const out: Schemas["AdmitOut"] = {
    id: ACADEMICS_IDS.enquiry,
    student_id: ACADEMICS_IDS.student,
    guardian_id: ACADEMICS_IDS.guardian,
    receipt_id: ACADEMICS_IDS.receipt,
    receipt_number: ACADEMICS_TEXT.receiptNumber,
    receipt_amount: "1000.00",
    version: 2,
  };
  return [201, out];
}

/** The academics answer to a request, or undefined when this module does not own the path. */
export function academicsAnswer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
): [number, unknown] | undefined {
  if (!isAcademicsSubject(subject)) return undefined;
  const path = url.pathname;
  const get = method === "GET";
  const section = `/api/v1/sections/${ACADEMICS_IDS.section9A}`;
  const enquiryPath = `/api/v1/admissions/enquiries/${ACADEMICS_IDS.enquiry}`;
  if (path === "/api/v1/me" && get) return [200, me()];
  if (path === "/api/v1/classes" && get) return [200, page(CLASSES)];
  if (path === "/api/v1/sections" && get) return [200, page(SECTIONS)];
  if (path === "/api/v1/exams" && get) return [200, [exam()]];
  if (path === `/api/v1/exams/${ACADEMICS_IDS.exam}/lock` && method === "POST") {
    state.locked = true;
    return [200, exam()];
  }
  // The only section is chosen by itself on attendance, HPC and year-end results (FR-UX-SEL-001).
  if (path === "/api/v1/hpc/formats" && get) return [200, { formats: [] }];
  if (path === `${section}/hpc/progress` && get) {
    return [
      200,
      {
        section: SECTION_OUT,
        term: url.searchParams.get("term") ?? "T1",
        format_key: null,
        students: 0,
        domains: [],
        batch_id: null,
        batch_status: null,
      } satisfies Schemas["HpcProgressOut"],
    ];
  }
  if (path === `${section}/attendance` && get) {
    return [
      200,
      {
        section: SECTION_OUT,
        on_date: url.searchParams.get("date") ?? "2026-06-10",
        marked: false,
        draft_keep_hours: 24,
        students: [],
        counts: {},
      } satisfies Schemas["AttendanceDayOut"],
    ];
  }
  if (path === `${section}/year-results` && get) {
    return [
      200,
      {
        section: SECTION_OUT,
        academic_year_label: "2026-27",
        no_detention_class: false,
        rules: {
          rule_version: 1,
          pass_percent: 35,
          pass_percent_verified: false,
          no_detention_class_codes: [],
          no_detention_verified: false,
        },
        counts: {
          students: 0,
          confirmed: 0,
          unconfirmed: 0,
          passed: 0,
          promoted: 0,
          detained: 0,
          not_appeared: 0,
        },
        students: [],
      } satisfies Schemas["YearResultsOut"],
    ];
  }
  const marks = `${section}/exams/${ACADEMICS_IDS.exam}/marks`;
  if (path === marks && get) return [200, grid()];
  if (path === `${marks}/history` && get) {
    return [
      200,
      { section: SECTION_OUT, exam: exam(), changes: [] } satisfies Schemas["MarksHistoryOut"],
    ];
  }
  if (path === `${section}/results` && get) return [200, results()];
  if (path === `${section}/report-cards/readiness` && get) return [200, readiness()];
  if (path === `${section}/report-card-remarks` && get) {
    return [
      200,
      {
        section: SECTION_OUT,
        period: "T1",
        max_chars: 300,
        students: ROSTER.map((student) => ({ student, remark: null, version: 0 })),
        drafting: "off",
      } satisfies Schemas["RemarksOut"],
    ];
  }
  if (path === "/api/v1/apaar/consents/summary" && get) {
    const none = { total: 0, given: 0, refused: 0, pending: 0, withdrawn: 0 };
    return [200, { totals: none, sections: [] } satisfies Schemas["ConsentSummaryOut"]];
  }
  if (path === "/api/v1/apaar/settings" && get) return [200, { form_language: "en", version: 1 }];
  if (path === "/api/v1/completeness/attendance" && get) {
    return [
      200,
      {
        on_date: url.searchParams.get("date") ?? "2026-07-01",
        academic_year_id: YEAR_ID,
        sections: 1,
        complete: 1,
        partial: 0,
        not_taken: 0,
        day_off: 0,
        no_students: 0,
        reminders_enabled: false,
        rows: [],
      } satisfies Schemas["AttendanceCompletenessOut"],
    ];
  }
  if (path === `/api/v1/fees/receipts/${ACADEMICS_IDS.receipt}/whatsapp` && get) {
    return [
      200,
      {
        receipt_id: ACADEMICS_IDS.receipt,
        can_send: false,
        blocked_reason: "messaging_off",
        opted_in_guardians: 0,
        messages: [],
      } satisfies Schemas["ReceiptWhatsAppOut"],
    ];
  }
  if (path === "/api/v1/admissions/overview" && get) {
    return [
      200,
      {
        today: "2026-06-10",
        academic_year_id: YEAR_ID,
        years: [],
        classes: [],
        stage_counts: { offered: state.admitted ? 0 : 1, admitted: state.admitted ? 1 : 0 },
        due_today: 0,
        overdue: 0,
        staff: [],
        messaging_ready: false,
        fees_on: true,
      } satisfies Schemas["OverviewOut"],
    ];
  }
  if (path === "/api/v1/admissions/enquiries/search" && method === "POST") {
    return [200, { data: [enquiry()], next_cursor: null, total: 1, limit: 50 }];
  }
  if (path === enquiryPath && get) return [200, enquiry()];
  if (path === `${enquiryPath}/admit-preview` && get) return [200, admitPreview()];
  if (path === `${enquiryPath}:admit` && method === "POST") return admit(body);
  if (path === `/api/v1/fees/receipts/${ACADEMICS_IDS.receipt}` && get) {
    return state.admitted ? [200, receipt()] : undefined;
  }
  return undefined;
}
