/**
 * Canned API for the wave F4 screens (e2e/f4.spec.ts): board candidates per section and the
 * student profile card (FO-10), SchoolOS invoice payment links on the operator invoice detail
 * and "Pay online" on the school billing page (FA-13), offline attendance drafts (FT-11) and the
 * flags list's "Review due" filter (FT-13 follow-up).
 *
 * Answered only for the stand-in sign-in names below, so the other journeys and their /me stay
 * as they were. Everything else these subjects ask for is answered by the R1 office stand-in
 * (students) and the shared stand-in (structure, insights summary, tenant billing), see
 * `isF4Subject` in stand-in.ts.
 *
 * Stateful where a journey writes; `resetF4()` (POST /__e2e/reset) starts again. The last
 * attendance save (body and Idempotency-Key) is read back through GET /__e2e/f4/last-write.
 * Synthetic data only ("Synthetica …" names, SYN-… admission numbers).
 */
import type { components } from "@schoolos/api-client";
import { R1_IDS } from "./r1-api";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;

/** An office admin: saves board candidates, marks attendance, reads flags and the bill. */
export const F4_OFFICE = "f4-office";
/** The exam coordinator: reads board candidates but cannot save them (D87 lead default 1). */
export const F4_COORDINATOR = "f4-coordinator";
/** A SchoolOS operator (platform client) for the invoice payment links. */
export const F4_OPERATOR = "f4-operator";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const YEAR_ID = "0192f3a4-0000-7000-8000-0000000000a1";
const SUB = "0192f3a4-0000-7000-8000-00000000b001";
const STAMP = {
  version: 1,
  created_at: "2026-06-01T04:30:00Z",
  updated_at: "2026-06-01T04:30:00Z",
};

const id = (n: number) => `0192f3a4-0000-7000-8000-0000000f5${n.toString(16).padStart(3, "0")}`;

export const F4_IDS = {
  class10: id(0x010),
  class6: id(0x011),
  section10A: id(0x020),
  section6A: id(0x021),
  ravi: id(0x101),
  anusha: id(0x102),
  kiran: id(0x103),
  /** The R1 office student whose profile shows the board candidate card. */
  profileStudent: R1_IDS.student,
  invoiceOpen: id(0x201),
  invoiceOff: id(0x202),
  link: id(0x301),
  overdueFlag: id(0x401),
  reviewFlag: id(0x402),
  officeMembership: id(0x501),
  coordinatorMembership: id(0x502),
} as const;

export const F4_TEXT = {
  ravi: "Synthetica Ravi Teja",
  anusha: "Synthetica Anusha Rani",
  kiran: "Synthetica Kiran Kumar",
  invoiceOpen: "SOS/2026-27/000451",
  invoiceOff: "SOS/2026-27/000452",
  invoicePaid: "SOS/2026-27/000440",
  shortUrl: "https://rzp.io/i/SYNe2eF4",
  payUrl: "https://rzp.io/i/SYNe2eSchool",
  overdueStudent: "Synthetica Overdue Rao",
  reviewStudent: "Synthetica Review Devi",
} as const;

const OFFICE_PERMISSIONS = [
  "support.ticket.create",
  "student.read_basic",
  "student.update_nonidentity",
  "attendance.read",
  "attendance.record",
  "insights.read",
  "insights.act",
  "tenant.billing.read",
];
const COORDINATOR_PERMISSIONS = ["support.ticket.create", "student.read_basic"];

const page = <T>(data: T[]) => ({ data, next_cursor: null });
const problem = (status: number, code: string): [number, unknown] => [
  status,
  { type: "about:blank", title: code, status, code },
];
const DAY = 24 * 3_600_000;
const isoDate = (ms: number) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(ms));
const daysAgo = (n: number) => isoDate(Date.now() - n * DAY);
const daysAhead = (n: number) => isoDate(Date.now() + n * DAY);

export function isF4Subject(subject: string): boolean {
  return subject === F4_OFFICE || subject === F4_COORDINATOR;
}

export function isF4Operator(subject: string): boolean {
  return subject === F4_OPERATOR;
}

function me(subject: string): Schemas["app__identity__schemas__MeOut"] {
  const office = subject === F4_OFFICE;
  return {
    user_id: office ? id(0x511) : id(0x512),
    membership_id: office ? F4_IDS.officeMembership : F4_IDS.coordinatorMembership,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: office ? "Synthetica Office Admin" : "Synthetica Exam Coordinator",
    preferred_language: "en",
    roles: [office ? "office_admin" : "exam_coordinator"],
    permissions: office ? OFFICE_PERMISSIONS : COORDINATOR_PERMISSIONS,
    scopes: [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en"] },
  };
}

/* ------------------------------------------------------------------ structure */

const CLASSES: Schemas["ClassOut"][] = [
  { id: F4_IDS.class6, code: "6", display_en: "Class 6", display_te: "", sort_order: 6, ...STAMP },
  {
    id: F4_IDS.class10,
    code: "10",
    display_en: "Class 10",
    display_te: "",
    sort_order: 10,
    ...STAMP,
  },
];
const SECTIONS: Schemas["SectionOut"][] = [
  {
    id: F4_IDS.section10A,
    academic_year_id: YEAR_ID,
    class_id: F4_IDS.class10,
    name: "A",
    class_teacher_membership_id: null,
    ...STAMP,
  },
  {
    id: F4_IDS.section6A,
    academic_year_id: YEAR_ID,
    class_id: F4_IDS.class6,
    name: "A",
    class_teacher_membership_id: null,
    ...STAMP,
  },
];

/* ------------------------------------------------------------------ board candidates (FO-10) */

const BSEAP: Schemas["BoardSchemeOut"] = {
  key: "bseap-ssc",
  entry: "groups",
  exclusive: [],
  board: "bseap",
  label_en: "AP SSC (BSEAP), Class X",
  classes: ["10"],
  keys: [
    "exam_medium",
    "first_language",
    "second_language",
    "third_language",
    "board_subjects",
    "photo_signature_ready",
  ],
  languages: [
    {
      slot: "first_language",
      required: true,
      options: [
        { code: "TEL", label: "Telugu" },
        { code: "URD", label: "Urdu" },
      ],
    },
    {
      slot: "second_language",
      required: true,
      options: [
        { code: "HIN", label: "Hindi" },
        { code: "TEL2", label: "Telugu (second language)" },
      ],
    },
    { slot: "third_language", required: true, options: [{ code: "ENG", label: "English" }] },
  ],
  subjects: [
    {
      key: "maths",
      label_en: "Mathematics paper",
      required: true,
      min: 1,
      max: 1,
      options: [
        { code: "MAT-STD", label: "Mathematics (standard)" },
        { code: "MAT-BAS", label: "Mathematics (basic)" },
      ],
    },
  ],
  max_subjects: 7,
  medium_options: ["english", "telugu"],
  medium_required: true,
  photo_required: true,
  source: ["https://bse.ap.gov.in (synthetic e2e copy)"],
  source_note: "Synthetic e2e lists.",
  verified: false,
  version: 1,
};

const CBSE: Schemas["BoardSchemeOut"] = {
  ...BSEAP,
  key: "cbse-secondary",
  board: "cbse",
  label_en: "CBSE secondary, Class X",
  keys: ["exam_medium", "board_subjects", "photo_signature_ready"],
  languages: [],
  subjects: [
    {
      key: "language",
      label_en: "Language subject",
      required: true,
      min: 1,
      max: 1,
      options: [
        { code: "184", label: "English Language and Literature" },
        { code: "085", label: "Hindi Course B" },
      ],
    },
  ],
  medium_options: ["english", "hindi"],
};

type Values = Record<string, string | null>;
interface Candidate {
  student_id: string;
  display_name: string;
  admission_no: string;
  roll_no: string;
}

const CANDIDATES: Candidate[] = [
  {
    student_id: F4_IDS.ravi,
    display_name: F4_TEXT.ravi,
    admission_no: "SYN-2026-401",
    roll_no: "1",
  },
  {
    student_id: F4_IDS.anusha,
    display_name: F4_TEXT.anusha,
    admission_no: "SYN-2026-402",
    roll_no: "2",
  },
];

function seededValues(): Record<string, Values> {
  return {
    [F4_IDS.ravi]: {},
    [F4_IDS.anusha]: {
      exam_medium: "english",
      first_language: "TEL",
      second_language: "HIN",
      third_language: "ENG",
      board_subjects: "MAT-STD",
      photo_signature_ready: "yes",
    },
  };
}

/** The same rules as DQ-032 for what the stand-in grid uses: missing, group, photo. */
function issuesOf(scheme: Schemas["BoardSchemeOut"], values: Values) {
  const issues: Schemas["BoardCandidateIssueOut"][] = [];
  if (!values.exam_medium) issues.push({ field: "exam_medium", reason: "missing" });
  for (const slot of scheme.languages) {
    if (slot.required && !values[slot.slot]) issues.push({ field: slot.slot, reason: "missing" });
  }
  const codes = (values.board_subjects ?? "").split(",").filter(Boolean);
  for (const group of scheme.subjects) {
    if (group.required && !codes.some((c) => group.options.some((o) => o.code === c)))
      issues.push({ field: "board_subjects", reason: "group_missing", group: group.key });
  }
  if (values.photo_signature_ready !== "yes")
    issues.push({ field: "photo_signature_ready", reason: "photo" });
  return issues;
}

function schemeOf(key: string | null): Schemas["BoardSchemeOut"] {
  return key === CBSE.key ? CBSE : BSEAP;
}

function grid(state: F4State, sectionId: string, schemeKey: string | null) {
  if (sectionId !== F4_IDS.section10A) {
    return {
      section_id: sectionId,
      class_code: "6",
      class_section: "Class 6 · A",
      available_schemes: [],
      scheme: null,
      ready_count: 0,
      rows: [],
    } satisfies Schemas["BoardCandidateGridOut"];
  }
  const scheme = schemeOf(schemeKey);
  const rows: Schemas["BoardCandidateRowOut"][] = CANDIDATES.map((c) => {
    const values = state.candidates[scheme.key]?.[c.student_id] ?? {};
    const issues = issuesOf(scheme, values);
    return { ...c, values, issues, ready: issues.length === 0 };
  });
  return {
    section_id: sectionId,
    class_code: "10",
    class_section: "Class 10 · A",
    available_schemes: [BSEAP.key, CBSE.key],
    scheme,
    ready_count: rows.filter((r) => r.ready).length,
    rows,
  } satisfies Schemas["BoardCandidateGridOut"];
}

function saveGrid(state: F4State, sectionId: string, body: Body): [number, unknown] {
  const scheme = schemeOf(typeof body.scheme === "string" ? body.scheme : null);
  const rows = Array.isArray(body.rows) ? (body.rows as Body[]) : [];
  const store = (state.candidates[scheme.key] ??= {});
  let recorded = 0;
  for (const row of rows) {
    const studentId = typeof row.student_id === "string" ? row.student_id : "";
    if (!CANDIDATES.some((c) => c.student_id === studentId)) return problem(422, "unknown_student");
    const values = (store[studentId] ??= {});
    for (const key of ["exam_medium", "first_language", "second_language", "third_language"]) {
      if (typeof row[key] === "string") {
        values[key] = row[key];
        recorded += 1;
      }
    }
    if (Array.isArray(row.board_subjects)) {
      values.board_subjects = (row.board_subjects as string[]).join(",");
      recorded += 1;
    }
    if (typeof row.photo_signature_ready === "boolean") {
      values.photo_signature_ready = row.photo_signature_ready ? "yes" : "no";
      recorded += 1;
    }
  }
  state.lastCandidateSave = body;
  return [
    200,
    {
      grid: grid(state, sectionId, scheme.key),
      recorded,
      unchanged: 0,
    } satisfies Schemas["BoardCandidateSaveOut"],
  ];
}

function profileCandidate(): Schemas["BoardStudentCandidateOut"] {
  // The profile student is a Class X candidate with two things still missing.
  const values: Values = {
    exam_medium: "telugu",
    first_language: "TEL",
    second_language: "HIN",
    third_language: "ENG",
    board_subjects: null,
    photo_signature_ready: "no",
  };
  const issues = issuesOf(BSEAP, values);
  return {
    student_id: F4_IDS.profileStudent,
    section_id: F4_IDS.section10A,
    class_section: "Class 10 · A",
    scheme: BSEAP,
    values,
    issues,
    ready: issues.length === 0,
  };
}

/* ------------------------------------------------------------------ attendance (FT-11) */

const ATTENDANCE_STUDENTS = [
  { student_id: F4_IDS.ravi, full_name: F4_TEXT.ravi, roll_no: "1", admission_no: "SYN-2026-401" },
  {
    student_id: F4_IDS.anusha,
    full_name: F4_TEXT.anusha,
    roll_no: "2",
    admission_no: "SYN-2026-402",
  },
  {
    student_id: F4_IDS.kiran,
    full_name: F4_TEXT.kiran,
    roll_no: "3",
    admission_no: "SYN-2026-403",
  },
] satisfies Schemas["RosterStudentOut"][];

type Mark = { status: Schemas["AttendanceEntryIn"]["status"]; version: number };

function attendanceDay(state: F4State, sectionId: string, date: string) {
  const marks = state.marks.get(`${sectionId}:${date}`) ?? new Map<string, Mark>();
  const students: Schemas["AttendanceDayStudent"][] = ATTENDANCE_STUDENTS.map((student) => {
    const mark = marks.get(student.student_id);
    return { student, status: mark?.status ?? null, version: mark?.version ?? 0 };
  });
  const counts: Record<string, number> = {};
  for (const row of students) if (row.status) counts[row.status] = (counts[row.status] ?? 0) + 1;
  const section = SECTIONS.find((s) => s.id === sectionId) ?? SECTIONS[0];
  return {
    on_date: date,
    section: {
      id: sectionId,
      academic_year_id: YEAR_ID,
      class_id: section?.class_id ?? F4_IDS.class10,
      label: section?.class_id === F4_IDS.class6 ? "6A" : "10A",
    },
    marked: marks.size > 0,
    counts,
    draft_keep_hours: 24,
    calendar: null,
    students,
  } satisfies Schemas["AttendanceDayOut"];
}

export interface F4AttendanceWrite {
  idempotency_key: string | null;
  entries: unknown[];
  /** How many saves reached the stand-in with this key (a repeat answers the first result). */
  seen: number;
}

function recordAttendance(
  state: F4State,
  sectionId: string,
  body: Body,
  key: string | null,
): [number, unknown] {
  const entries = Array.isArray(body.entries) ? (body.entries as Body[]) : [];
  if (key && state.idempotent.has(key)) {
    const first = state.idempotent.get(key) as Schemas["WriteResultOut"];
    state.lastAttendance = {
      idempotency_key: key,
      entries,
      seen: (state.lastAttendance?.seen ?? 1) + 1,
    };
    return [200, first];
  }
  const dates = new Set<string>();
  for (const entry of entries) {
    const date = typeof entry.on_date === "string" ? entry.on_date : "";
    const studentId = typeof entry.student_id === "string" ? entry.student_id : "";
    const status = entry.status as Mark["status"];
    const dayKey = `${sectionId}:${date}`;
    const marks = state.marks.get(dayKey) ?? new Map<string, Mark>();
    const before = marks.get(studentId);
    marks.set(studentId, { status, version: (before?.version ?? 0) + 1 });
    state.marks.set(dayKey, marks);
    dates.add(date);
  }
  const out: Schemas["WriteResultOut"] = {
    written: entries.length,
    unchanged: 0,
    dates: [...dates],
  };
  if (key) state.idempotent.set(key, out);
  state.lastAttendance = { idempotency_key: key, entries, seen: 1 };
  return [200, out];
}

/* ------------------------------------------------------------------ flags (FT-13 follow-up) */

function flag(
  flagId: string,
  name: string,
  due: { overdue: boolean; review_on: string | null; review_due: boolean },
): Schemas["InsightFlagOut"] {
  return {
    id: flagId,
    student: {
      id: flagId === F4_IDS.overdueFlag ? id(0x411) : id(0x412),
      full_name: name,
      admission_no: flagId === F4_IDS.overdueFlag ? "SYN-2026-411" : "SYN-2026-412",
      section_label: "10A",
    },
    indicator: "attendance",
    rule: "attendance_streak",
    evidence: { days: 3, from: daysAgo(12), to: daysAgo(10), threshold: 3 },
    status: "in_progress",
    owner: null,
    raised_on: daysAgo(10),
    due_on: due.overdue ? daysAgo(3) : daysAhead(4),
    overdue: due.overdue,
    review_on: due.review_on,
    review_due: due.review_due,
    actioned: !due.overdue,
    first_action_at: due.overdue ? null : new Date(Date.now() - 9 * DAY).toISOString(),
    closed_at: null,
    close_reason: null,
    raised_by: null,
    version: 2,
  };
}

function flags(url: URL) {
  const overdue = flag(F4_IDS.overdueFlag, F4_TEXT.overdueStudent, {
    overdue: true,
    review_on: null,
    review_due: false,
  });
  const review = flag(F4_IDS.reviewFlag, F4_TEXT.reviewStudent, {
    overdue: false,
    review_on: daysAgo(1),
    review_due: true,
  });
  const due = url.searchParams.get("due");
  const rows = due === "overdue" ? [overdue] : due === "review_due" ? [review] : [overdue, review];
  return page(rows);
}

/* ------------------------------------------------------------------ billing (FA-13) */

function schoolInvoices(): Schemas["TenantInvoice"][] {
  return [
    {
      invoice_id: id(0x211),
      invoice_number: F4_TEXT.invoiceOpen,
      status: "issued",
      issue_date: daysAgo(5),
      due_date: daysAhead(10),
      period_start: "2026-11-01",
      period_end: "2026-11-30",
      total_inr: "5898.82",
      amount_due_inr: "5898.82",
      payment_url: F4_TEXT.payUrl,
    },
    {
      // A link on a host that is not Razorpay's: the page must not offer it (FR-PAY-027).
      invoice_id: id(0x212),
      invoice_number: F4_TEXT.invoiceOff,
      status: "issued",
      issue_date: daysAgo(5),
      due_date: daysAhead(10),
      period_start: "2026-11-01",
      period_end: "2026-11-30",
      total_inr: "1180.00",
      amount_due_inr: "1180.00",
      payment_url: "https://pay.example.com/not-razorpay",
    },
    {
      invoice_id: id(0x213),
      invoice_number: F4_TEXT.invoicePaid,
      status: "paid",
      issue_date: "2026-10-01",
      due_date: "2026-10-15",
      period_start: "2026-10-01",
      period_end: "2026-10-31",
      total_inr: "5898.82",
      amount_due_inr: "0.00",
      payment_url: null,
    },
  ];
}

function operatorInvoice(invoiceId: string): Schemas["InvoiceOut"] {
  const open = invoiceId === F4_IDS.invoiceOpen;
  return {
    id: invoiceId,
    tenant_id: T1,
    subscription_id: SUB,
    invoice_number: open ? F4_TEXT.invoiceOpen : F4_TEXT.invoiceOff,
    financial_year: "2026-27",
    status: "issued",
    period_start: "2026-11-01",
    period_end: "2026-11-30",
    issue_date: daysAgo(5),
    due_date: daysAhead(10),
    supplier_legal_name: "SchoolOS",
    supplier_gstin: "37AAAAA0000A1Z5",
    supplier_state_code: "37",
    recipient_legal_name: "Sample Education Society",
    recipient_gstin: null,
    place_of_supply_state_code: "37",
    tax_type: "cgst_sgst",
    taxable_value_inr: "4999.00",
    cgst_inr: "449.91",
    sgst_inr: "449.91",
    igst_inr: "0.00",
    total_inr: "5898.82",
    amount_paid_inr: "0.00",
    tds_inr: "0.00",
    balance_due_inr: "5898.82",
    notes: null,
    void_reason: null,
    version: 1,
  };
}

function paymentLink(
  state: F4State,
  status: Schemas["InvoicePaymentLinkOut"]["status"],
): Schemas["InvoicePaymentLinkOut"] {
  return {
    id: F4_IDS.link,
    tenant_id: T1,
    invoice_id: F4_IDS.invoiceOpen,
    provider: "razorpay",
    provider_link_id: "plink_SYNe2eF4",
    short_url: F4_TEXT.shortUrl,
    amount_inr: "5898.82",
    status,
    expire_by: new Date(Date.now() + 30 * DAY).toISOString(),
    created_at: state.linkCreatedAt,
    created_by: id(0x601),
    review_reason: status === "needs_review" ? "amount_exceeds_balance" : null,
    provider_payment_id: status === "needs_review" ? "pay_SYNe2eF4" : null,
    payment_id: null,
    settled_at: null,
    cancelled_at: null,
    cancelled_by: null,
    version: status === "active" ? 1 : 2,
  };
}

/* ------------------------------------------------------------------ state */

interface F4State {
  candidates: Record<string, Record<string, Values>>;
  lastCandidateSave: Body | null;
  marks: Map<string, Map<string, Mark>>;
  idempotent: Map<string, Schemas["WriteResultOut"]>;
  lastAttendance: F4AttendanceWrite | null;
  link: Schemas["InvoicePaymentLinkOut"]["status"] | null;
  linkCreatedAt: string | null;
  linkKey: string | null;
}

function fresh(): F4State {
  return {
    candidates: { [BSEAP.key]: seededValues(), [CBSE.key]: {} },
    lastCandidateSave: null,
    marks: new Map(),
    idempotent: new Map(),
    lastAttendance: null,
    link: null,
    linkCreatedAt: null,
    linkKey: null,
  };
}

let state = fresh();

export function resetF4(): void {
  state = fresh();
}

/** GET /__e2e/f4/last-write: the last attendance save and board candidate save, as received. */
export function lastF4Write() {
  return {
    attendance: state.lastAttendance,
    candidates: state.lastCandidateSave,
    linkKey: state.linkKey,
  };
}

/* ------------------------------------------------------------------ answers */

/**
 * The F4 answer to a request, or undefined when this module does not own the path (the
 * stand-in then asks the other answers). `idempotencyKey` is the request's Idempotency-Key.
 */
export function f4Answer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
  idempotencyKey: string | null,
): [number, unknown] | undefined {
  const path = url.pathname;
  const get = method === "GET";
  const post = method === "POST";

  if (isF4Operator(subject)) {
    // FA-13: the operator invoice detail and its payment links (platform.invoices.manage).
    const invoice =
      /^\/api\/v1\/platform\/invoices\/([0-9a-f-]{36})(\/payments|\/payment-links|\/reminders)?$/.exec(
        path,
      );
    const known = invoice?.[1] === F4_IDS.invoiceOpen || invoice?.[1] === F4_IDS.invoiceOff;
    if (invoice && known && get) {
      const invoiceId = invoice[1] ?? "";
      if (!invoice[2]) return [200, operatorInvoice(invoiceId)];
      if (invoice[2] === "/payments") return [200, [] satisfies Schemas["PaymentOut"][]];
      if (invoice[2] === "/reminders") {
        // FR-PLT-067: the reminders card (e-mail off, no steps in this stand-in).
        return [
          200,
          { enabled: false, paused: false, steps: [] } satisfies Schemas["InvoiceRemindersOut"],
        ];
      }
      const enabled = invoiceId === F4_IDS.invoiceOpen;
      return [
        200,
        {
          enabled,
          data: enabled && state.link ? [paymentLink(state, state.link)] : [],
        } satisfies Schemas["InvoicePaymentLinksOut"],
      ];
    }
    if (invoice && known && post && invoice[2] === "/payment-links") {
      if (invoice[1] !== F4_IDS.invoiceOpen) return problem(409, "online_payments_off");
      if (!idempotencyKey) return problem(422, "idempotency_key_required");
      if (state.link === "active") return problem(409, "link_exists");
      state.link = "active";
      state.linkCreatedAt = new Date().toISOString();
      state.linkKey = idempotencyKey;
      return [201, paymentLink(state, "active")];
    }
    if (path === `/api/v1/platform/payment-links/${F4_IDS.link}/check` && post) {
      // The manual check finds a payment Razorpay took that cannot be applied as it is.
      state.link = "needs_review";
      return [200, paymentLink(state, "needs_review")];
    }
    if (path === `/api/v1/platform/payment-links/${F4_IDS.link}/cancel` && post) {
      state.link = "cancelled";
      return [200, paymentLink(state, "cancelled")];
    }
    return undefined;
  }

  if (!isF4Subject(subject)) return undefined;

  if (path === "/api/v1/me" && get) return [200, me(subject)];
  if (path === "/api/v1/classes" && get) return [200, page(CLASSES)];
  if (path === "/api/v1/sections" && get) return [200, page(SECTIONS)];

  // FO-10: the section grid and the profile card.
  const section = /^\/api\/v1\/sections\/([0-9a-f-]{36})\/board-candidates$/.exec(path);
  if (section && get) return [200, grid(state, section[1] ?? "", url.searchParams.get("scheme"))];
  if (section && method === "PUT") {
    if (subject !== F4_OFFICE) return problem(403, "forbidden");
    return saveGrid(state, section[1] ?? "", body);
  }
  if (path === `/api/v1/students/${F4_IDS.profileStudent}/board-candidate` && get)
    return [200, profileCandidate()];

  // FT-11: one section's day and the repeat-safe save.
  const attendance = /^\/api\/v1\/sections\/([0-9a-f-]{36})\/attendance$/.exec(path);
  if (attendance && get) {
    const date = url.searchParams.get("date") ?? isoDate(Date.now());
    return [200, attendanceDay(state, attendance[1] ?? "", date)];
  }
  if (attendance && post) {
    if (subject !== F4_OFFICE) return problem(403, "forbidden");
    return recordAttendance(state, attendance[1] ?? "", body, idempotencyKey);
  }

  // FT-13 follow-up: "Review due" lists the flags whose planned review has come.
  if (path === "/api/v1/insights/flags" && get) return [200, flags(url)];

  // FA-13: the school's invoices with SchoolOS's Razorpay page where a link was made.
  if (path === "/api/v1/tenant/billing/invoices" && get) return [200, page(schoolInvoices())];

  return undefined;
}
