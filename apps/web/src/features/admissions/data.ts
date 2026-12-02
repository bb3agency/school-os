import type { ApiClient, components } from "@schoolos/api-client";
import { BANK_REFERENCE, CHEQUE_NUMBER, toPaise, UTR } from "@/features/fees/data";
import { unwrap } from "@/lib/bff/query";
import { checkbox, localDateTime, optionalText, text, uuid } from "@/lib/validation";
import * as z from "@/lib/zod";

/**
 * Admissions desk (ADR-0061; FR-ENQ-001..FR-ENQ-040): the staff-entered enquiry register.
 * `admissions.read` / `admissions.manage` (principal, office admin, office staff) work the
 * register; `admissions.admit` (principal, office admin) admits; `admissions.reports` (owner,
 * principal) sees the counts. Names and phone numbers travel in request bodies only (SEC-008).
 */

export const ADMISSIONS_READ = "admissions.read";
export const ADMISSIONS_MANAGE = "admissions.manage";
export const ADMISSIONS_ADMIT = "admissions.admit";
export const ADMISSIONS_REPORTS = "admissions.reports";
export const SETTINGS_MANAGE = "tenant.settings.manage";
/**
 * Who can open a fee receipt (`GET /fees/receipts/{id}`: `fee.collect` or `finance.read`,
 * school-wide). A custom role with admissions but neither of these sees no receipt link
 * (FR-ENQ-042; listed in D102).
 */
export const RECEIPT_READERS = ["fee.collect", "finance.read"] as const;
/**
 * Who can open the student record (`GET /students/{id}`: `student.read_basic`). A custom role
 * with admissions but no student read sees no student link (FR-ENQ-043; listed in D104).
 */
export const STUDENT_READ = "student.read_basic";

export const ADMISSIONS_KEYS = {
  all: ["staff", "admissions"] as const,
  overview: (year: string | null) =>
    ["staff", "admissions", "overview", year ?? "current"] as const,
  search: (filters: SearchFilters) => ["staff", "admissions", "search", filters] as const,
  enquiry: (id: string) => ["staff", "admissions", "enquiry", id] as const,
  preview: (id: string) => ["staff", "admissions", "admit-preview", id] as const,
  report: (year: string | null) => ["staff", "admissions", "report", year ?? "current"] as const,
};

/**
 * What an admission changes (FR-ENQ-029): the register, the new student (the student lists
 * and sections, as CreateStudent invalidates), with a fee taken the fees screens, and, placed in
 * a section, that section's attendance register and board eligibility list (Q4-1, D103).
 */
export const ADMIT_INVALIDATES = [
  ADMISSIONS_KEYS.all,
  ["staff", "students"],
  ["staff", "fees"],
  ["staff", "attendance"],
  ["staff", "attendance-eligibility"],
] as const;

type S = components["schemas"];
export type Enquiry = S["EnquiryOut"];
export type EnquiryDetail = S["EnquiryDetailOut"];
export type EnquiryPage = S["EnquiryPage"];
export type Overview = S["OverviewOut"];
export type Report = S["ReportOut"];
export type AdmitPreview = S["AdmitPreviewOut"];
export type AdmitResult = S["AdmitOut"];
export type DuplicateCheck = S["DuplicateCheckOut"];
export type Stage = Enquiry["stage"];
export type Source = Enquiry["source"];
export type FollowUpState = Enquiry["follow_up_state"];
export type TimelineEvent = EnquiryDetail["timeline"][number];
export type SearchBody = S["EnquirySearchIn"];

export const SOURCES = [
  "walk_in",
  "phone",
  "whatsapp",
  "referral_parent",
  "referral_staff",
  "signboard_pamphlet",
  "social_media",
  "other",
] as const satisfies readonly Source[];

export const STAGES = [
  "new",
  "contacted",
  "visit_scheduled",
  "visited",
  "application",
  "interaction_scheduled",
  "offered",
  "fee_paid",
  "admitted",
  "closed_lost",
] as const satisfies readonly Stage[];

/** Stages staff choose with "Move stage" (admitted only through Admit). */
export const MOVE_STAGES = STAGES.filter((s) => s !== "admitted");
export const OPEN_STAGES = STAGES.filter((s) => s !== "admitted" && s !== "closed_lost");
export const APPOINTMENT_STAGES: readonly Stage[] = ["visit_scheduled", "interaction_scheduled"];

export const LOST_REASONS = [
  "chose_other_school",
  "fees",
  "distance_transport",
  "no_seat",
  "not_eligible",
  "no_response",
  "moved_away",
  "duplicate",
  "other",
] as const;

export const CALL_OUTCOMES = [
  "reached",
  "no_answer",
  "busy",
  "wrong_number",
  "call_back_later",
  "not_interested",
] as const;

export const RELATIONSHIPS = ["mother", "father", "guardian"] as const;
export const GENDERS = ["female", "male", "transgender"] as const;
export const COUNTER_MODES = ["cash", "cheque", "bank_transfer", "upi_qr"] as const;

/** The register's filters (kept in the query key; names and phones go in the body). */
export interface SearchFilters {
  academic_year_id: string | null;
  class_id: string | null;
  stage: Stage | null;
  source: Source | null;
  due: "today" | "overdue" | "due" | null;
  mine: boolean;
  open_only: boolean;
  query: string;
}

export const EMPTY_FILTERS: SearchFilters = {
  academic_year_id: null,
  class_id: null,
  stage: null,
  source: null,
  due: null,
  mine: false,
  open_only: true,
  query: "",
};

export function searchBody(filters: SearchFilters, cursor: string | null, limit = 50): SearchBody {
  const body: SearchBody = {
    open_only: filters.open_only,
    mine: filters.mine,
    unassigned: false,
    limit,
  };
  if (filters.academic_year_id) body.academic_year_id = filters.academic_year_id;
  if (filters.class_id) body.class_id = filters.class_id;
  if (filters.stage) body.stages = [filters.stage];
  if (filters.source) body.source = filters.source;
  if (filters.due) body.due = filters.due;
  const query = filters.query.trim();
  // Digits are a phone number (in the body, never the URL); letters a part of the first name.
  if (/^[0-9+\s-]{6,20}$/.test(query)) body.phone = query;
  else if (query) body.query = query.slice(0, 60);
  if (cursor) body.cursor = cursor;
  return body;
}

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

// --- forms ---------------------------------------------------------------------------------------

const phone = z
  .string()
  .trim()
  .refine((value) => value === "" || /^(\+?91[\s-]?|0)?[6-9][0-9]{4}[\s-]?[0-9]{5}$/.test(value), {
    error: "invalidPhone",
  })
  .transform((value) => (value === "" ? null : value));

// A form that has no such field leaves it out altogether (the register's fast entry has no
// sibling field): missing and empty both mean "none".
const optionalUuid = z
  .string()
  .trim()
  .optional()
  .transform((value) => (value === undefined || value === "" ? null : value));

const optionalDate = z
  .string()
  .trim()
  .refine((value) => value === "" || /^\d{4}-\d{2}-\d{2}$/.test(value), { error: "invalidDate" })
  .transform((value) => (value === "" ? null : value));

export const enquirySchema = z.object({
  academic_year_id: uuid,
  class_id: uuid,
  child_first_name: text(60),
  guardian_name: text(120),
  phone,
  source: z.enum(SOURCES, { error: "chooseOption" }),
  assigned_membership_id: optionalUuid,
  next_follow_up_on: optionalDate,
  notes: optionalText(500),
  whatsapp_agreed: checkbox,
  sibling_guardian_id: optionalUuid,
});
export type EnquiryInput = z.output<typeof enquirySchema>;

export const stageSchema = z
  .object({
    stage: z.enum(MOVE_STAGES as [Stage, ...Stage[]], { error: "chooseOption" }),
    lost_reason: z
      .string()
      .trim()
      .transform((value) => (value === "" ? null : value)),
    appointment_at: z
      .string()
      .trim()
      .transform((value) => (value === "" ? "" : value)),
    note: optionalText(300),
    next_follow_up_on: optionalDate,
  })
  .superRefine((data, ctx) => {
    if (data.stage === "closed_lost" && !data.lost_reason) {
      ctx.addIssue({ code: "custom", path: ["lost_reason"], message: "chooseOption" });
    }
    if (APPOINTMENT_STAGES.includes(data.stage) && !data.appointment_at) {
      ctx.addIssue({ code: "custom", path: ["appointment_at"], message: "required" });
    }
  })
  .transform((data) => ({
    ...data,
    appointment_at: data.appointment_at
      ? (localDateTime.safeParse(data.appointment_at).data ?? null)
      : null,
  }));
export type StageInput = z.output<typeof stageSchema>;

export const callSchema = z.object({
  outcome: z.enum(CALL_OUTCOMES, { error: "chooseOption" }),
  note: optionalText(300),
  next_follow_up_on: optionalDate,
});
export type CallInput = z.output<typeof callSchema>;

export const admitSchema = z
  .object({
    full_name: text(120),
    date_of_birth: optionalDate,
    gender: z
      .string()
      .trim()
      .transform((value) => (value === "" ? null : value)),
    admission_no: z
      .string()
      .trim()
      .min(1, { error: "required" })
      .regex(/^[A-Za-z0-9][A-Za-z0-9/._-]{0,31}$/, { error: "invalidAdmissionNo" }),
    admission_date: z.string().trim().min(1, { error: "required" }),
    section_id: optionalUuid,
    roll_no: optionalText(16),
    relationship: z.enum(RELATIONSHIPS, { error: "chooseOption" }),
    link_sibling_guardian: checkbox,
    // FR-ENQ-041: the parents' names as in the register (optional), so the TC is not blocked.
    father_name: optionalText(120),
    mother_name: optionalText(120),
    guardian_name: optionalText(120),
    take_fee: checkbox,
    plan_id: optionalUuid,
    // Commas as people write rupees (1,500); the API takes plain digits.
    amount: z
      .string()
      .trim()
      .transform((value) => value.replace(/,/g, ""))
      .refine((value) => value === "" || /^\d{1,12}(\.\d{1,2})?$/.test(value), {
        error: "invalidAmount",
      }),
    mode: z
      .string()
      .trim()
      .transform((value) => (value === "" ? "cash" : value)),
    // What the fee counter asks for with each way of paying (FR-FEE-010, FR-FEE-014).
    cheque_number: z.string().trim().default(""),
    bank_name: z.string().trim().default(""),
    cheque_date: z.string().trim().default(""),
    reference: z.string().trim().default(""),
    utr: z.string().trim().default(""),
  })
  .superRefine((data, ctx) => {
    // "Take the admission fee now" is a promise of a receipt: nothing is sent half filled, and an
    // empty amount never admits the child without one.
    if (!data.take_fee) return;
    const need = (path: string, ok: boolean, message: string) => {
      if (!ok) ctx.addIssue({ code: "custom", path: [path], message });
    };
    need("amount", (toPaise(data.amount) ?? 0) > 0, "invalidAmount");
    need("section_id", data.section_id !== null, "chooseOption");
    need("plan_id", data.plan_id !== null, "chooseOption");
    if (data.mode === "cheque") {
      need("cheque_number", CHEQUE_NUMBER.test(data.cheque_number), "invalid");
      need("bank_name", data.bank_name !== "", "required");
      need("cheque_date", data.cheque_date !== "", "required");
    }
    if (data.mode === "bank_transfer") {
      need("reference", BANK_REFERENCE.test(data.reference), "invalid");
    }
    if (data.mode === "upi_qr") need("utr", UTR.test(data.utr), "invalid");
  });
export type AdmitInput = z.output<typeof admitSchema>;

export function admitBody(input: AdmitInput): S["AdmitIn"] {
  const body: S["AdmitIn"] = {
    full_name: input.full_name,
    admission_no: input.admission_no,
    admission_date: input.admission_date,
    admission_kind: "new",
    relationship: input.relationship,
    link_sibling_guardian: input.link_sibling_guardian,
    date_of_birth: input.date_of_birth,
    gender: (input.gender as S["AdmitIn"]["gender"]) ?? null,
    section_id: input.section_id,
    roll_no: input.roll_no,
    father_name: input.father_name,
    mother_name: input.mother_name,
    guardian_name: input.guardian_name,
  };
  if (input.take_fee && input.plan_id && input.amount) {
    body.fee = {
      plan_id: input.plan_id,
      amount: input.amount,
      mode: input.mode as (typeof COUNTER_MODES)[number],
      include_past_instalments: false,
      ...(input.mode === "cheque"
        ? {
            mode_details: {
              cheque_number: input.cheque_number,
              bank_name: input.bank_name,
              cheque_date: input.cheque_date,
            },
          }
        : input.mode === "bank_transfer"
          ? { mode_details: { reference: input.reference } }
          : {}),
      ...(input.mode === "upi_qr" ? { utr: input.utr } : {}),
    };
  }
  return body;
}

// --- calls ---------------------------------------------------------------------------------------

export async function fetchOverview(api: ApiClient, year: string | null): Promise<Overview> {
  return unwrap(
    api.GET("/api/v1/admissions/overview", {
      params: { query: year ? { academic_year_id: year } : {} },
    }),
  );
}

export async function searchEnquiries(
  api: ApiClient,
  filters: SearchFilters,
  cursor: string | null,
  limit = 50,
): Promise<EnquiryPage> {
  return unwrap(
    api.POST("/api/v1/admissions/enquiries/search", {
      body: searchBody(filters, cursor, limit),
    }),
  );
}

export async function fetchEnquiry(api: ApiClient, id: string): Promise<EnquiryDetail> {
  return unwrap(
    api.GET("/api/v1/admissions/enquiries/{enquiry_id}", {
      params: { path: { enquiry_id: id } },
    }),
  );
}

export async function createEnquiry(
  api: ApiClient,
  input: EnquiryInput,
  idempotencyKey: string,
): Promise<EnquiryDetail> {
  return unwrap(
    api.POST("/api/v1/admissions/enquiries", {
      body: input,
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

export async function updateEnquiry(
  api: ApiClient,
  enquiry: EnquiryDetail,
  input: EnquiryInput,
): Promise<EnquiryDetail> {
  return unwrap(
    api.PUT("/api/v1/admissions/enquiries/{enquiry_id}", {
      params: { path: { enquiry_id: enquiry.id } },
      body: input,
      headers: { "If-Match": ifMatch(enquiry.version) },
    }),
  );
}

export async function moveStage(
  api: ApiClient,
  enquiry: EnquiryDetail,
  input: StageInput,
): Promise<EnquiryDetail> {
  return unwrap(
    api.POST("/api/v1/admissions/enquiries/{enquiry_id}:stage", {
      params: { path: { enquiry_id: enquiry.id } },
      body: {
        stage: input.stage as S["StageIn"]["stage"],
        lost_reason: input.stage === "closed_lost" ? (input.lost_reason as never) : null,
        appointment_at: APPOINTMENT_STAGES.includes(input.stage) ? input.appointment_at : null,
        note: input.note,
        next_follow_up_on: input.next_follow_up_on,
      },
      headers: { "If-Match": ifMatch(enquiry.version) },
    }),
  );
}

export async function logCall(
  api: ApiClient,
  enquiry: EnquiryDetail,
  input: CallInput,
): Promise<EnquiryDetail> {
  return unwrap(
    api.POST("/api/v1/admissions/enquiries/{enquiry_id}:log-call", {
      params: { path: { enquiry_id: enquiry.id } },
      body: input,
      headers: { "If-Match": ifMatch(enquiry.version) },
    }),
  );
}

export async function markDuplicate(
  api: ApiClient,
  enquiry: EnquiryDetail,
  duplicateOf: string,
): Promise<EnquiryDetail> {
  return unwrap(
    api.POST("/api/v1/admissions/enquiries/{enquiry_id}:mark-duplicate", {
      params: { path: { enquiry_id: enquiry.id } },
      body: { duplicate_of: duplicateOf },
      headers: { "If-Match": ifMatch(enquiry.version) },
    }),
  );
}

export async function sendConfirmation(
  api: ApiClient,
  enquiry: EnquiryDetail,
): Promise<EnquiryDetail> {
  return unwrap(
    api.POST("/api/v1/admissions/enquiries/{enquiry_id}:send-confirmation", {
      params: { path: { enquiry_id: enquiry.id } },
      headers: { "If-Match": ifMatch(enquiry.version) },
    }),
  );
}

export async function fetchAdmitPreview(api: ApiClient, id: string): Promise<AdmitPreview> {
  return unwrap(
    api.GET("/api/v1/admissions/enquiries/{enquiry_id}/admit-preview", {
      params: { path: { enquiry_id: id } },
    }),
  );
}

export async function admit(
  api: ApiClient,
  enquiry: EnquiryDetail,
  input: AdmitInput,
  idempotencyKey: string,
): Promise<AdmitResult> {
  return unwrap(
    api.POST("/api/v1/admissions/enquiries/{enquiry_id}:admit", {
      params: { path: { enquiry_id: enquiry.id } },
      body: admitBody(input),
      headers: { "If-Match": ifMatch(enquiry.version), "Idempotency-Key": idempotencyKey },
    }),
  );
}

export async function fetchReport(api: ApiClient, year: string | null): Promise<Report> {
  return unwrap(
    api.GET("/api/v1/admissions/reports", {
      params: { query: year ? { academic_year_id: year } : {} },
    }),
  );
}

// --- school settings: the switch and seats (PATCH /tenant, tenant.settings.manage) --------------

export type TenantSettingsPatch = S["TenantSettingsPatch"];

/** `{ "IX": "40", "X": "" }` from the seats form → `{ "IX": 40 }` (empty means no limit). */
export function seatsFromForm(values: Record<string, string>): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [code, raw] of Object.entries(values)) {
    const value = raw.trim();
    if (!value) continue;
    const seats = Number(value);
    if (Number.isInteger(seats) && seats >= 1 && seats <= 2000) out[code] = seats;
  }
  return out;
}

export function validSeats(raw: string): boolean {
  const value = raw.trim();
  if (!value) return true;
  return /^\d{1,4}$/.test(value) && Number(value) >= 1 && Number(value) <= 2000;
}
