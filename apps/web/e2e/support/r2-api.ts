/**
 * Canned API for the R2 journeys (e2e/fee-counter.spec.ts, e2e/parent-pages.spec.ts; roadmap
 * R2-3I): the fee counter (US-2102; FR-FEE-010, FR-FEE-022) for the stand-in sign-in name
 * `cashier`, and the public parent-link routes (`/api/v1/public/links/*`; ADR-0046, FR-PUB-010,
 * FR-PAY-005, FR-LANG-003) for three fixed synthetic link tokens.
 *
 * The staff routes are answered only for `cashier`, so the other journeys and their /me stay as
 * they were. The public routes are keyed by the `X-SOS-Public-Token` header the public BFF client
 * sends (never a user token). Stateful only where a journey needs it (a saved receipt, the
 * parent's message language); `resetR2()` (POST /__e2e/reset on the stand-in API) starts again.
 *
 * Synthetic data only: "Synthetica …" names, SYN-… admission numbers, a made-up school phone
 * and UPI id. Shapes follow apps/api/openapi.json through the generated types.
 */
import type { components } from "@schoolos/api-client";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;

/** Stand-in sign-in name of the fee counter: a cashier with `fee.collect`. */
export const CASHIER = "cashier";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const YEAR_ID = "0192f3a4-0000-7000-8000-0000000000a1";
const PLAN_ID = "0192f3a4-0000-7000-8000-00000000fa01";
const TUITION = "0192f3a4-0000-7000-8000-00000000fb01";
const ME_USER = "0192f3a4-0000-7000-8000-0000000000d7";
const ME_MEMBERSHIP = "0192f3a4-0000-7000-8000-0000000000e7";

export const R2_IDS = {
  /** The account the counter journey collects for. */
  account: "0192f3a4-0000-7000-8000-00000000fc01",
  student: "0192f3a4-0000-7000-8000-00000000fd01",
  /** A second match for the same search, so the arrow keys have somewhere to go. */
  otherAccount: "0192f3a4-0000-7000-8000-00000000fc02",
  otherStudent: "0192f3a4-0000-7000-8000-00000000fd02",
  receipt: "0192f3a4-0000-7000-8000-00000000fe01",
} as const;

export const R2_STUDENT = {
  name: "Synthetica Lakshmi Prasanna",
  admissionNo: "SYN-2026-201",
  classSection: "VII-A",
  other: "Synthetica Lakshman Rao",
} as const;

export const R2_RECEIPT_NUMBER = "SSHS/2026-27/000042";

/**
 * Parent link tokens: 43 base64url characters like a real one (ADR-0046 decision 3), made up
 * for the stand-in only. Not secrets: they open nothing outside this canned API.
 */
const fixedToken = (tag: string) => `e2e-${tag}-${"x".repeat(43)}`.slice(0, 43);
export const PARENT_TOKENS = {
  notice: fixedToken("parent-notice"),
  dues: fixedToken("parent-dues"),
  optin: fixedToken("parent-optin"),
  /** FP-02 follow-up (FR-PUB-013): the closure message's read-only page. */
  closure: fixedToken("parent-closure"),
  /** ADR-0046 amendment of 2026-11-15 (FR-PUB-018): an approved report card, read-only. */
  reportCard: fixedToken("parent-report-card"),
} as const;

export const PARENT_SCHOOL = "Sri Saraswati High School";
export const PARENT_NOTICE = {
  title: "Sports day on Saturday",
  firstParagraph: "Synthetic notice: children come in house colours at 8:30 am.",
} as const;
/** Razorpay's hosted page the stand-in hands out (https on rzp.io, as `isPayUrl` requires). */
export const PAY_REDIRECT = "https://rzp.io/i/e2eSyntheticLink";

const page = <T>(data: T[]) => ({ data, next_cursor: null });
const notFound: [number, unknown] = [
  404,
  { type: "about:blank", title: "Not found", status: 404, code: "not_found" },
];
const iso = (offsetMs = 0) => new Date(Date.now() + offsetMs).toISOString();
/** Today's date in IST (receipts are always dated today, FR-FEE-022). */
const todayIst = () =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());

/* ------------------------------------------------------------------ fee counter */

const PERMISSIONS = ["support.ticket.create", "student.read_basic", "finance.read", "fee.collect"];

function me(): Schemas["app__identity__schemas__MeOut"] {
  return {
    user_id: ME_USER,
    membership_id: ME_MEMBERSHIP,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: "Synthetica Cashier",
    preferred_language: "en",
    roles: ["cashier"],
    permissions: PERMISSIONS,
    scopes: [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en", "te"] },
  };
}

function line(
  instalment: number,
  label: string,
  head: { id: string; code: string; name: string } | null,
  amounts: { charged: string; lateFee?: string; paid?: string; due: string },
  dueOn: string,
  overdue: boolean,
): Schemas["DueLine"] {
  return {
    sponsored: "0.00",
    refunded: "0.00",
    instalment_no: instalment,
    label,
    due_on: dueOn,
    head_id: head?.id ?? null,
    head_code: head?.code ?? null,
    head_name: head?.name ?? null,
    collectable: true,
    charged: amounts.charged,
    concession: "0.00",
    late_fee: amounts.lateFee ?? "0.00",
    adjustment: "0.00",
    paid: amounts.paid ?? "0.00",
    due: amounts.due,
    overdue,
  };
}

const TUITION_HEAD = { id: TUITION, code: "tuition", name: "Tuition fee" };

/** Term 1 tuition part-paid and overdue with a late fee; term 2 not yet due. ₹19,600 due now. */
function freshAccount(): Schemas["AccountOut"] {
  return {
    id: R2_IDS.account,
    student_id: R2_IDS.student,
    display_name: R2_STUDENT.name,
    admission_no: R2_STUDENT.admissionNo,
    class_section: R2_STUDENT.classSection,
    academic_year_id: YEAR_ID,
    plan_id: PLAN_ID,
    plan_name: "Class VII day scholar",
    category_code: null,
    status: "open",
    lines: [
      line(
        1,
        "Term 1",
        TUITION_HEAD,
        { charged: "12000.00", paid: "4500.00", due: "7500.00" },
        "2026-06-15",
        true,
      ),
      line(
        1,
        "Term 1",
        null,
        { charged: "0.00", lateFee: "100.00", due: "100.00" },
        "2026-06-15",
        true,
      ),
      line(
        2,
        "Term 2",
        TUITION_HEAD,
        { charged: "12000.00", due: "12000.00" },
        "2026-11-15",
        false,
      ),
    ],
    totals: {
      sponsored: "0.00",
      charged: "24000.00",
      concessions: "0.00",
      late_fees: "100.00",
      adjustments: "0.00",
      paid: "4500.00",
      refunded: "0.00",
      balance: "19600.00",
      overdue: "7600.00",
      collectable: "19600.00",
    },
    pending_requests: 0,
    version: 4,
  };
}

const OTHER_ACCOUNT: Schemas["AccountSummary"] = {
  account_id: R2_IDS.otherAccount,
  student_id: R2_IDS.otherStudent,
  display_name: R2_STUDENT.other,
  admission_no: "SYN-2026-202",
  class_section: "VII-B",
  academic_year_id: YEAR_ID,
  balance: "3000.00",
  overdue: "0.00",
  earlier_years_due: "0.00",
  earlier_year: false,
  status: "open",
};

function summary(account: Schemas["AccountOut"]): Schemas["AccountSummary"] {
  return {
    account_id: account.id,
    student_id: account.student_id,
    display_name: account.display_name,
    admission_no: account.admission_no,
    class_section: account.class_section,
    academic_year_id: account.academic_year_id,
    balance: account.totals.balance,
    overdue: account.totals.overdue,
    earlier_years_due: "0.00",
    earlier_year: false,
    parent_name: "Synthetica Venkata Rao",
    status: account.status,
  };
}

/* ------------------------------------------------------------------ parent links */

function envelopeBase(kind: Schemas["LinkEnvelopeOut"]["kind"]): Schemas["LinkEnvelopeOut"] {
  return {
    kind,
    expires_at: iso(7 * 24 * 3600_000),
    language: "en",
    school_name: PARENT_SCHOOL,
    office_phone: "+91 90000 00000",
    notice: null,
    receipt: null,
    dues: null,
    optin: null,
    closure: null,
    report_card: null,
  };
}

/** The report card page: one approved card, no rank, the PDF link. */
export const PARENT_REPORT_CARD = {
  child: "Bhimavarapu Venkata Naga Sai Lakshmi Prasanna",
  remark: "Synthetic remark: reads every day and helps classmates.",
} as const;

const REPORT_CARD: Schemas["ParentReportCardOut"] = {
  title: "Progress report card",
  period_name: "Term 1",
  year_label: "2026-27",
  class_label: "Class IX A",
  student_name: PARENT_REPORT_CARD.child,
  roll_no: "12",
  columns: [
    { key: "FA1", label: "FA 1", max: "50" },
    { key: "FA2", label: "FA 2", max: "50" },
    { key: "SA1", label: "SA 1", max: "100" },
  ],
  subjects: [
    { name: "Mathematics", cells: ["41", "44", "88"], percent: "86.00", grade: "A2" },
    { name: "Second language (Telugu)", cells: ["38", "40", "79"], percent: "78.50", grade: "B1" },
    { name: "Physical science", cells: ["AB", "35", "70"], percent: "70.00", grade: "B2" },
  ],
  overall_percent: "78.17",
  overall_grade: "B1",
  attendance: { present: 48, working_days: 50 },
  remark: PARENT_REPORT_CARD.remark,
  grades: [
    { grade: "A1", min: 91, max: 100 },
    { grade: "A2", min: 81, max: 90 },
    { grade: "B1", min: 71, max: 80 },
    { grade: "B2", min: 61, max: 70 },
  ],
  approved_on: "2026-10-02",
  has_pdf: true,
};

/** The closure message's page: two days closed, the order text, the day it reopens. */
export const PARENT_CLOSURE = {
  reason: "Heavy rain",
  orderParagraph: "Synthetic order: all schools in the mandal stay closed for heavy rain.",
} as const;

const CLOSURE: Schemas["ParentClosureOut"] = {
  closed_from: "2026-10-22",
  closed_to: "2026-10-23",
  reason: PARENT_CLOSURE.reason,
  notice_text: `${PARENT_CLOSURE.orderParagraph}

Synthetic order: the school reopens on Saturday.`,
  reopens_on: "2026-10-24",
};

const NOTICE: Schemas["ParentNoticeOut"] = {
  title: PARENT_NOTICE.title,
  body: `${PARENT_NOTICE.firstParagraph}\n\nSynthetic notice: parents are welcome from 10 am. Lunch is served at school.`,
  date: "2026-10-20",
  has_pdf: true,
};

const DUES: Schemas["ParentDuesOut"] = {
  sponsored_total: "0.00",
  child_first_name: "Lakshmi",
  class_name: "Class VII",
  as_of: "2026-10-21",
  earlier_years: [],
  instalments: [
    {
      instalment_no: 1,
      label: "Term 1",
      due_on: "2026-06-15",
      due: "7600.00",
      late_fee: "100.00",
      overdue: true,
    },
    {
      instalment_no: 2,
      label: "Term 2",
      due_on: "2026-11-15",
      due: "12000.00",
      late_fee: "0.00",
      overdue: false,
    },
  ],
  total_due: "19600.00",
  late_fee_total: "100.00",
  pay_online: true,
  upi: null,
  office_phone: "+91 90000 00000",
};

function optin(): Schemas["ParentOptinOut"] {
  return {
    categories: [
      { category: "notices", status: "opted_in", stopped_by_parent: false },
      { category: "attendance", status: "not_asked", stopped_by_parent: false },
      { category: "fees", status: "opted_in", stopped_by_parent: false },
    ],
    language_choice: state.language,
    school_language: "en",
  };
}

const KIND_OF: Record<string, Schemas["LinkEnvelopeOut"]["kind"]> = {
  [PARENT_TOKENS.notice]: "parent_notice",
  [PARENT_TOKENS.dues]: "parent_dues",
  [PARENT_TOKENS.optin]: "parent_optin",
  [PARENT_TOKENS.closure]: "parent_closure",
  [PARENT_TOKENS.reportCard]: "parent_report_card",
};

function envelope(token: string): Schemas["LinkEnvelopeOut"] | null {
  const kind = KIND_OF[token];
  if (kind === "parent_notice") return { ...envelopeBase(kind), notice: NOTICE };
  if (kind === "parent_dues") return { ...envelopeBase(kind), dues: DUES };
  if (kind === "parent_optin") return { ...envelopeBase(kind), optin: optin() };
  if (kind === "parent_closure") return { ...envelopeBase(kind), closure: CLOSURE };
  if (kind === "parent_report_card") {
    return { ...envelopeBase(kind), report_card: REPORT_CARD };
  }
  return null;
}

/* ------------------------------------------------------------------ state */

interface R2State {
  account: Schemas["AccountOut"];
  /** The last receipt request body the API got (Chromium may not expose a fetch body). */
  lastReceiptRequest: Body | null;
  receipts: Map<string, Schemas["ReceiptOut"]>;
  language: "en" | "te" | "school";
}

const state: R2State = {
  account: freshAccount(),
  lastReceiptRequest: null,
  receipts: new Map(),
  language: "school",
};

/** What the browser sent for the last receipt, as the API received it through the BFF. */
export function lastReceiptRequest(): Body | null {
  return state.lastReceiptRequest;
}

export function resetR2(): void {
  state.account = freshAccount();
  state.receipts.clear();
  state.lastReceiptRequest = null;
  state.language = "school";
}

const MONEY = /^\d{1,12}\.\d{2}$/;

function paise(value: string): number {
  const [whole = "0", frac = "00"] = value.split(".");
  return Number(whole) * 100 + Number(frac.padEnd(2, "0").slice(0, 2));
}

function rupees(value: number): string {
  return `${Math.floor(value / 100)}.${String(value % 100).padStart(2, "0")}`;
}

/** Oldest due first, like the API's default allocation (FR-FEE-010). */
function saveReceipt(body: Body): [number, unknown] {
  state.lastReceiptRequest = body;
  const amount = typeof body.amount === "string" && MONEY.test(body.amount) ? body.amount : null;
  const mode = body.mode;
  if (body.account_id !== state.account.id || amount === null || mode !== "cash") {
    return [
      422,
      { type: "about:blank", title: "Unprocessable", status: 422, code: "validation_failed" },
    ];
  }
  let left = paise(amount);
  const lines: Schemas["ReceiptLineOut"][] = [];
  const nextLines = state.account.lines.map((due) => {
    const take = Math.min(paise(due.due), left);
    if (take <= 0) return due;
    left -= take;
    lines.push({
      instalment_no: due.instalment_no,
      label: due.label,
      head_code: due.head_code,
      head_name: due.head_name ?? "Late fee",
      amount: rupees(take),
    });
    return {
      ...due,
      paid: rupees(paise(due.paid) + take),
      due: rupees(paise(due.due) - take),
      overdue: due.overdue && paise(due.due) - take > 0,
    };
  });
  const collectable = paise(state.account.totals.collectable) - paise(amount);
  state.account = {
    ...state.account,
    lines: nextLines,
    totals: {
      ...state.account.totals,
      paid: rupees(paise(state.account.totals.paid) + paise(amount)),
      balance: rupees(collectable),
      collectable: rupees(collectable),
      overdue: rupees(Math.max(paise(state.account.totals.overdue) - paise(amount), 0)),
    },
    version: state.account.version + 1,
  };
  const receipt: Schemas["ReceiptOut"] = {
    id: R2_IDS.receipt,
    receipt_number: R2_RECEIPT_NUMBER,
    financial_year: "2026-27",
    receipt_date: todayIst(),
    amount,
    amount_in_words: "Rupees seven thousand six hundred only",
    mode: "cash",
    mode_details: {},
    utr: null,
    status: "issued",
    account_id: state.account.id,
    student_id: state.account.student_id,
    student_name: R2_STUDENT.name,
    class_section: R2_STUDENT.classSection,
    admission_no: R2_STUDENT.admissionNo,
    collected_by: ME_USER,
    collected_by_name: "Synthetica Cashier",
    issued_at: iso(),
    lines,
    content_sha256: "0".repeat(64),
    pdf_status: "queued",
    cancelled_on: null,
    cancellation: null,
    refunded: "0.00",
    refunds: [],
    version: 1,
  };
  state.receipts.set(receipt.id, receipt);
  return [201, receipt];
}

/** FA-11 school side (FR-ONB-001..020): a school part of the way through its go-live steps. */
export function goLiveChecklist(): unknown {
  const step = (
    key: string,
    status: string,
    counts: Record<string, number>,
    href: string,
    threshold: number | null = null,
  ) => ({ key, status, counts, threshold, href });
  const steps = [
    step(
      "structure",
      "done",
      { current_year: 1, classes: 12, sections: 24 },
      "/settings/structure",
    ),
    step("students", "done", { students: 642 }, "/imports", 1),
    step("register", "todo", { checked: 1, blockers: 3, warnings: 41 }, "/findings"),
    step("staff", "done", { active: 18, invited: 0, without_role: 0 }, "/settings/users", 2),
    step("class_teachers", "todo", { sections: 24, with_class_teacher: 19 }, "/settings/structure"),
    step(
      "whatsapp",
      "todo",
      { connected: 1, guardians_with_phone: 610, opted_in: 212, share_percent: 34 },
      "/settings/whatsapp",
      50,
    ),
    step("fees", "not_applicable", {}, "/fees/setup"),
    step(
      "certificates",
      "done",
      { letterhead_filled: 3, letterhead_fields: 3, current_year: 1, issued_this_year: 27 },
      "/settings/school",
    ),
    step("dpdp", "todo", { done: 4, applicable: 9 }, "/privacy/readiness"),
    step("calendar", "done", { upcoming: 2, confirmed: 2 }, "/findings/calendar", 60),
    step("documents", "todo", { indexed: 1 }, "/documents/new", 3),
  ];
  return {
    version: 1,
    steps,
    done: 5,
    todo: 5,
    not_applicable: 1,
    restricted: 0,
    complete: false,
  };
}

/**
 * The R2 answer to a request, or undefined when this module does not own the path (the stand-in
 * then answers as before). `publicToken` is the `X-SOS-Public-Token` header, if any.
 */
export function r2Answer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
  publicToken: string | undefined,
): [number, unknown] | undefined {
  const path = url.pathname;
  const get = method === "GET";
  const post = method === "POST";

  // FA-11 school side: the go-live checklist (counts only; the same for every school subject).
  if (path === "/api/v1/go-live" && get) return [200, goLiveChecklist()];

  // Public parent links (no user; the BFF's service token and the link token only).
  if (path === "/api/v1/public/links/exchange" && post) {
    const token = typeof body.token === "string" ? body.token : "";
    const found = envelope(token);
    if (!found) return notFound;
    return [
      200,
      { kind: found.kind, expires_at: found.expires_at } satisfies Schemas["LinkExchangeOut"],
    ];
  }
  if (path.startsWith("/api/v1/public/links/current")) {
    const found = publicToken ? envelope(publicToken) : null;
    if (!found) return notFound;
    if (path === "/api/v1/public/links/current" && get) return [200, found];
    if (path === "/api/v1/public/links/current/pay" && post && found.kind === "parent_dues") {
      const chosen = Array.isArray(body.instalments)
        ? body.instalments.filter((n): n is number => typeof n === "number")
        : [];
      if (chosen.length === 0) return [422, { status: 422, code: "validation_failed" }];
      const amount = DUES.instalments
        .filter((due) => chosen.includes(due.instalment_no))
        .reduce((sum, due) => sum + paise(due.due), 0);
      return [
        200,
        {
          redirect_url: PAY_REDIRECT,
          amount: rupees(amount),
          reused: false,
        } satisfies Schemas["ParentPayOut"],
      ];
    }
    if (path === "/api/v1/public/links/current/optin" && post && found.kind === "parent_optin") {
      const language = body.language;
      if (language !== "en" && language !== "te" && language !== "school") {
        return [422, { status: 422, code: "validation_failed" }];
      }
      state.language = language;
      return [200, optin()];
    }
    return notFound;
  }

  // Wave F10 (ADR-0074; FR-EXM-009, FR-EXM-036): the exam schedule pages load the rooms and
  // the caller's own invigilation duties; none yet in the stand-in school.
  if (path === "/api/v1/exam-rooms" && get) {
    const empty: Schemas["RoomsOut"] = { items: [] };
    return [200, empty];
  }
  if (path === "/api/v1/invigilation-duties/mine" && get) {
    const empty: Schemas["MyDutiesOut"] = { items: [] };
    return [200, empty];
  }

  if (subject !== CASHIER) return undefined;

  if (path === "/api/v1/me" && get) return [200, me()];
  // FR-PAY-001: the school has not connected its own Razorpay account in the stand-in.
  if (path === "/api/v1/payments/connection" && get) {
    return [
      200,
      {
        connected: false,
        manual_keys_allowed: false,
        oauth_available: true,
        provider: "razorpay",
        failed_events: 0,
        open_links: 0,
        pending_events: 0,
      } satisfies Schemas["PaymentConnectionOut"],
    ];
  }
  // The delivery log is a page of `items` (not `data`): no WhatsApp messages yet.
  if (path === "/api/v1/messages/search" && post) {
    return [200, { items: [], next_cursor: null } satisfies Schemas["MessagingMessagePage"]];
  }
  if (path === "/api/v1/fees/status" && get) {
    return [
      200,
      {
        enabled: true,
        today: todayIst(),
        financial_year: "2026-27",
        day_closed: false,
        paper_size: "A5",
        online_payments: "off",
      } satisfies Schemas["FeeStatusOut"],
    ];
  }
  if (path === "/api/v1/fees/accounts/search" && post) {
    const query = typeof body.query === "string" ? body.query.trim().toLowerCase() : "";
    const rows = [summary(state.account), OTHER_ACCOUNT].filter(
      (row) =>
        query.length >= 2 &&
        [row.display_name, row.admission_no].some((v) => v?.toLowerCase().includes(query)),
    );
    return [200, rows];
  }
  // FM-01 (FR-FEE-036): one open account this year, so the counter shows no "Earlier years" panel.
  if (path === `/api/v1/fees/students/${state.account.student_id}/years` && get) {
    const years: Schemas["StudentYearsOut"] = {
      student_id: state.account.student_id,
      as_of: "2026-10-21",
      earlier_years_due: "0.00",
      total_collectable: state.account.totals.balance,
      split: null,
      years: [
        {
          account_id: state.account.id,
          academic_year_id: state.account.academic_year_id,
          academic_year_label: "2026-27",
          balance: state.account.totals.balance,
          collectable: state.account.totals.balance,
          overdue: state.account.totals.overdue,
          oldest_due_on: null,
          earlier_year: false,
        },
      ],
    };
    return [200, years];
  }
  // FM-07 (FR-FEE-101): no sibling, so the counter shows no "Family" panel.
  if (path === `/api/v1/fees/students/${state.account.student_id}/family` && get) {
    const family: Schemas["FamilyCounterOut"] = {
      student_id: state.account.student_id,
      as_of: "2026-10-21",
      members: [
        {
          student_id: state.account.student_id,
          display_name: null,
          admission_no: null,
          class_section: null,
          status: "active",
          selected: true,
          linked_by: [],
          accounts: [],
          collectable: "0.00",
        },
      ],
      total_collectable: "0.00",
      max_accounts: 8,
      modes: ["cash", "cheque", "bank_transfer"],
    };
    return [200, family];
  }
  if (path === `/api/v1/fees/accounts/${state.account.id}` && get) return [200, state.account];
  // The account page's panels (FR-FEE-030..): no history beyond the charges, nothing pending.
  const part = path.startsWith(`/api/v1/fees/accounts/${state.account.id}/`)
    ? path.slice(`/api/v1/fees/accounts/${state.account.id}/`.length)
    : null;
  if (part !== null && get) {
    if (part === "statement") {
      return [
        200,
        {
          account_id: state.account.id,
          balance: state.account.totals.balance,
          entries: [],
        } satisfies Schemas["StatementOut"],
      ];
    }
    if (part === "autopay") {
      return [200, { available: false, mandate: null } satisfies Schemas["AutopayAccountOut"]];
    }
    const lists = [
      "adjustments",
      "concessions",
      "payment-intents",
      "financed-payments",
      "sponsorships",
    ];
    if (lists.includes(part)) return [200, []];
  }
  if (path.startsWith("/api/v1/fees/accounts/") && get && !path.endsWith("/followups")) {
    return notFound;
  }
  if (path === "/api/v1/fees/receipts" && post) return saveReceipt(body);
  // R2-3J "Send on WhatsApp" on the saved panel (FR-MSG-026): WhatsApp is not connected in the
  // stand-in, so the panel shows nothing for it.
  if (/^\/api\/v1\/fees\/receipts\/[^/]+\/whatsapp$/.test(path) && get) {
    return [
      200,
      {
        receipt_id: path.split("/")[5] ?? "",
        can_send: false,
        blocked_reason: "messaging_not_connected",
        opted_in_guardians: 0,
        messages: [],
      } satisfies Schemas["ReceiptWhatsAppOut"],
    ];
  }
  if (path.startsWith("/api/v1/fees/receipts/") && get) {
    const receipt = state.receipts.get(path.split("/")[5] ?? "");
    return receipt ? [200, receipt] : notFound;
  }
  // FM-11 (FR-FEE-200..216): no sponsors yet in the stand-in school (lists are plain arrays).
  if ((path === "/api/v1/fees/sponsors" || path === "/api/v1/fees/sponsorships") && get) {
    return [200, []];
  }
  if (path === "/api/v1/fees/reports/sponsors" && get) {
    return [
      200,
      {
        academic_year_id: null,
        academic_year_label: "2026-27",
        as_of: "2026-11-15",
        rows: [],
        expected: "0.00",
        received: "0.00",
        outstanding: "0.00",
      } satisfies Schemas["UtilisationOut"],
    ];
  }
  // FR-FEE-226..238: no sibling rule in the stand-in school (the default), so nothing qualifies.
  if (path === "/api/v1/fees/sibling-rule" && get) {
    return [
      200,
      {
        configured: false,
        enabled: false,
        order_by: null,
        head_ids: [],
        tiers: [],
        cap: null,
        version: null,
        updated_at: null,
        updated_by_name: null,
        examples: [],
      } satisfies Schemas["SiblingRuleOut"],
    ];
  }
  if (path === "/api/v1/fees/sibling-concessions" && get) {
    return [
      200,
      {
        academic_year_id: null,
        as_of: "2026-11-16",
        rule_enabled: false,
        rule_version: null,
        families: 0,
        suggested: 0,
        suggestions: [],
        ends: [],
      } satisfies Schemas["SiblingSuggestionsOut"],
    ];
  }
  if (path === "/api/v1/fees/reports/sibling-concessions" && get) {
    return [
      200,
      {
        academic_year_id: null,
        academic_year_label: "2026-27",
        rows: [],
        total_approved: "0.00",
        total_reversed: "0.00",
        total_net_cost: "0.00",
        by_hand_approved: 0,
        by_hand_amount: "0.00",
      } satisfies Schemas["SiblingReportOut"],
    ];
  }
  // FM-09 (FR-FEE-250, FR-FEE-255): nothing logged yet in the stand-in school.
  const followups = /^\/api\/v1\/fees\/accounts\/([^/]+)\/followups$/.exec(path);
  if (followups && get) {
    return [
      200,
      {
        account_id: followups[1] ?? "",
        student_id: "00000000-0000-7000-8000-000000000001",
        state: { as_of: "2026-11-16", paused: null, promise: null, last_contact_on: null },
        entries: [],
        total: 0,
        can_record: true,
      } satisfies Schemas["FeeFollowupLogOut"],
    ];
  }
  if (path === "/api/v1/fees/followups/promises" && get) {
    return [
      200,
      {
        as_of: "2026-11-16",
        status: "open",
        rows: [],
        due: 0,
        due_soon: 0,
        due_soon_days: 7,
        broken: 0,
        kept: 0,
      } satisfies Schemas["FeePromisesOut"],
    ];
  }
  // No sponsor has this id (the sweep opens a missing one): the screen's not-found state.
  if (/^\/api\/v1\/fees\/sponsors\/[^/]+(\/statement|\/payments)?$/.test(path) && get) {
    return notFound;
  }
  // Lists the API answers as plain arrays (not pages): nothing yet in the stand-in school.
  const arrays = [
    "/api/v1/fees/approvals",
    "/api/v1/fees/financing/partners",
    "/api/v1/fees/financing/settlements",
    "/api/v1/fees/financed-payments",
    "/api/v1/fees/bank-statement-presets",
    "/api/v1/fees/bank-statements",
  ];
  if (arrays.includes(path) && get) return [200, []];
  const single = feeScreenAnswer(path, url);
  if (single !== undefined && get) return [200, single];
  if (path.startsWith("/api/v1/fees/")) return [200, page([])];
  return undefined;
}

/* ------------------------------------------------------------- fees screens (single objects) */

const AS_OF = "2026-11-16";
const ZERO = "0.00";
/** The overdue bands of the ageing and before-exams reports (0-30, 31-60, 61-90, 90+ days). */
const BANDS: Schemas["AgeingBucket"][] = [
  { from_days: 0, to_days: 30 },
  { from_days: 31, to_days: 60 },
  { from_days: 61, to_days: 90 },
  { from_days: 91, to_days: null },
];
const EXAM: Schemas["ExamChoiceOut"] = {
  key: "exam:0192f3a4-0000-7000-8000-00000000ee01",
  kind: "exam",
  label: "Half-yearly examination",
  classes: [],
  confirmed: true,
  past: false,
  starts_on: "2026-12-07",
  ends_on: "2026-12-16",
};
const DAY_FROM = "2026-11-01";

/**
 * The fees screens that read one object, not a page (a11y sweep, KNOWN_STAND_IN_GAPS closed in
 * wave Q2): an empty school year in every report, settings at their defaults, nothing waiting.
 * Without these the paged fallback below answered `{data, next_cursor}` and the screens opened
 * on the error screen. Undefined when the path is not one of them.
 */
function feeScreenAnswer(path: string, url: URL): unknown {
  const from = url.searchParams.get("date_from") ?? DAY_FROM;
  const to = url.searchParams.get("date_to") ?? AS_OF;
  switch (path) {
    case "/api/v1/fees/settings":
      return {
        gst_note: "",
        min_reminder_amount: "100.00",
        paper_size: "A5",
        reminder_offsets: [7, 0],
        version: 1,
      } satisfies Schemas["FeeSettingsOut"];
    case "/api/v1/fees/upi-settings":
      return {
        configured: false,
        confirm_within_days: 3,
        payee_name: null,
        upi_uri: null,
        vpa: null,
        version: 1,
      } satisfies Schemas["UpiSettingsOut"];
    case "/api/v1/fees/upi-exceptions":
      return {
        as_of: AS_OF,
        confirm_within_days: 3,
        lines: [],
        lines_count: 0,
        proposed_count: 0,
        unconfirmed_count: 0,
        unconfirmed_receipts: [],
      } satisfies Schemas["UpiExceptionsOut"];
    case "/api/v1/fees/addons":
      return {
        amounts_shown: true,
        gst_note: "",
        items: [
          {
            // FR-FIT-056: what a parent asks for at the counter.
            id: "0192f3a4-0000-7000-8000-0000000fa601",
            academic_year_id: state.account.academic_year_id,
            head_id: "0192f3a4-0000-7000-8000-0000000fa602",
            head_code: "IDC",
            head_name: "ID card",
            head_kind: "other",
            label: "ID card and tag",
            active: true,
            assigned: 12,
            amounts: { "2": "150.00" },
            total: "150.00",
            version: 1,
          },
        ],
      } satisfies Schemas["AddonsOut"];
    case "/api/v1/fees/autopay/settings":
      return {
        enabled: false,
        limit: "15000.00",
        max_attempts: 3,
        min_notice_hours: 24,
        notify_days_before_due: 3,
        payments_connected: false,
        plans: [],
        version: 1,
      } satisfies Schemas["AutopaySettingsOut"];
    case "/api/v1/fees/autopay/mandates":
      return { items: [], next_cursor: null } satisfies Schemas["AutopayMandatePage"];
    case "/api/v1/fees/before-exams/exams":
      return { as_of: AS_OF, items: [EXAM] } satisfies Schemas["ExamChoicesOut"];
    case "/api/v1/fees/before-exams":
      return {
        as_of: AS_OF,
        exam: EXAM,
        bands: BANDS,
        band_students: [0, 0, 0, 0],
        bands_total: [ZERO, ZERO, ZERO, ZERO],
        due_before_exam_students: 0,
        due_before_exam_total: ZERO,
        earlier_years_students: 0,
        earlier_years_total: ZERO,
        families_with_dues: 0,
        min_reminder_amount: "100.00",
        overdue_total: ZERO,
        sections: [],
        students: 0,
        students_with_dues: 0,
      } satisfies Schemas["ExamDuesOut"];
    case "/api/v1/fees/dues":
      return {
        as_of: AS_OF,
        arrears_students: 0,
        arrears_total: ZERO,
        rows: [],
        students: 0,
        total_overdue: ZERO,
      } satisfies Schemas["DuesOut"];
    case "/api/v1/fees/financing/settings":
      return {
        catalogue: [],
        configured: false,
        enabled: false,
        settlement_file_verified: false,
        updated_at: null,
        version: 1,
      } satisfies Schemas["FinancingSettingsOut"];
    case "/api/v1/fees/financing/review":
      return { lines: [], total: 0 } satisfies Schemas["SettlementReviewOut"];
    case "/api/v1/fees/reconciliation/online":
      return {
        items: [],
        next_cursor: null,
        open_count: 0,
      } satisfies Schemas["ReconciliationPage"];
    case "/api/v1/fees/reconciliation/online/summary":
      return {
        connected: false,
        failed_events: 0,
        open_count: 0,
        pending_events: 0,
        runs: [],
      } satisfies Schemas["ReconciliationSummaryOut"];
    case "/api/v1/fees/reports/daily":
      return {
        date: url.searchParams.get("date") ?? todayIst(),
        by_collector: [],
        by_mode: [],
        cancellations: [],
        cancelled_total: ZERO,
        cash_to_hand_over: ZERO,
        cheque_to_hand_over: ZERO,
        closed: null,
        net_total: ZERO,
        receipts: [],
        receipts_total: ZERO,
        refunded_total: ZERO,
        refunds: [],
        sponsor_count: 0,
        sponsor_total: ZERO,
      } satisfies Schemas["DailyReportOut"];
    case "/api/v1/fees/reports/left-with-dues":
      return {
        as_of: AS_OF,
        rows: [],
        students: 0,
        total_balance: ZERO,
        written_off_total: ZERO,
      } satisfies Schemas["LeftWithDuesOut"];
    case "/api/v1/fees/reports/ageing":
      return {
        as_of: AS_OF,
        bands: BANDS,
        by_class: [],
        earlier_years_total: ZERO,
        not_yet_due_total: ZERO,
        overdue_total: ZERO,
        rows: [],
        totals: [ZERO, ZERO, ZERO, ZERO],
        truncated: false,
      } satisfies Schemas["AgeingOut"];
    case "/api/v1/fees/reports/collections":
      return {
        date_from: from,
        date_to: to,
        by_collector: [],
        by_day: [],
        by_head: [],
        by_mode: [],
        cancellations: [],
        cancelled_total: ZERO,
        net_total: ZERO,
        receipts: [],
        receipts_count: 0,
        receipts_total: ZERO,
        refunded_total: ZERO,
        refunds: [],
        truncated: false,
      } satisfies Schemas["CollectionRegisterOut"];
    case "/api/v1/fees/reports/dcb": {
      const totals: Schemas["DcbRow"] = {
        accounts: 0,
        adjustments: ZERO,
        balance: ZERO,
        class_id: null,
        class_label: "All classes",
        collected: ZERO,
        concessions: ZERO,
        demand: ZERO,
        late_fees: ZERO,
        net_demand: ZERO,
        refunded: ZERO,
        section_id: null,
        section_label: null,
        written_off: ZERO,
      };
      return {
        academic_year_id: YEAR_ID,
        academic_year_label: "2026-27",
        as_of: AS_OF,
        earlier_years: [],
        earlier_years_balance: ZERO,
        credit_accounts: 0,
        credit_total: ZERO,
        rows: [],
        totals,
      } satisfies Schemas["DcbOut"];
    }
    case "/api/v1/fees/reports/registers":
      return {
        date_from: from,
        date_to: to,
        adjustments: [],
        adjustments_by_reason: [],
        cancellations: [],
        cancelled_total: ZERO,
        concessions: [],
        concessions_by_type: [],
        concessions_total: ZERO,
        refunded_total: ZERO,
        refunds: [],
        truncated: false,
        written_off_total: ZERO,
      } satisfies Schemas["RegistersOut"];
    case "/api/v1/fees/reports/receipt-series":
      return {
        financial_year: "2026-27",
        gap_free: true,
        series: [],
      } satisfies Schemas["SeriesOut"];
    case "/api/v1/fees/reports/upi":
      return {
        date_from: from,
        date_to: to,
        confirmed_count: 0,
        confirmed_total: ZERO,
        overdue_count: 0,
        rows: [],
        unconfirmed_count: 0,
        unconfirmed_total: ZERO,
      } satisfies Schemas["UpiReportOut"];
    case "/api/v1/fees/reports/financing":
      return {
        date_from: from,
        date_to: to,
        awaiting_count: 0,
        awaiting_total: ZERO,
        clawed_back: ZERO,
        financed: ZERO,
        months: [],
        partners: [],
        received: ZERO,
        subvention: ZERO,
        unmatched_count: 0,
        unmatched_total: ZERO,
      } satisfies Schemas["FinancingReportOut"];
    default:
      return undefined;
  }
}
