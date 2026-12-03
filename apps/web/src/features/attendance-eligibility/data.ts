import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";
import { untilAnswered } from "@/lib/bff/until-answered";
import * as z from "@/lib/zod";
import { checkEvidence } from "@/features/change-requests/upload";

/**
 * Board attendance eligibility (CBSE 75%) and the condonation register (FT-07;
 * FR-ATT-036..FR-ATT-060). Information only: nothing here blocks an admit card or an exam
 * (owner decision D16). The calls go through the BFF client (CSRF, session and step-up).
 */

type S = components["schemas"];
export type EligibilityOverview = S["EligibilityOverviewOut"];
export type EligibilitySection = S["EligibilitySectionOut"];
export type EligibilitySectionSummary = S["EligibilitySectionSummaryOut"];
export type EligibilityStudent = S["EligibilityStudentOut"];
export type EligibilitySettings = S["EligibilitySettingsOut"];
export type EligibilityCounts = S["EligibilityCountsOut"];
export type EligibilityStatus = EligibilityStudent["status"];
export type Condonation = S["CondonationOut"];
export type Condonations = S["CondonationsOut"];
export type CondonationStatus = Condonation["status"];
export type EligibilityReason = S["EligibilityReasonOut"];

export const ELIGIBILITY_MANAGE = "attendance_eligibility.manage";
export const ELIGIBILITY_RECOMMEND = "attendance_eligibility.recommend";

export const ELIGIBILITY_KEYS = {
  all: ["staff", "attendance-eligibility"] as const,
  overview: ["staff", "attendance-eligibility", "overview"] as const,
  section: (id: string, belowOnly: boolean) =>
    ["staff", "attendance-eligibility", "section", id, belowOnly] as const,
  settings: (year: string) => ["staff", "attendance-eligibility", "settings", year] as const,
  condonations: ["staff", "attendance-eligibility", "condonations"] as const,
};

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

/** Worst first, as on the sheet. */
export const STATUS_ORDER: readonly EligibilityStatus[] = [
  "short",
  "at_risk",
  "watch",
  "no_data",
  "eligible",
];

export const eligibilityApi = {
  overview: (api: ApiClient) => unwrap(api.GET("/api/v1/attendance-eligibility", {})),
  section: (api: ApiClient, sectionId: string, belowOnly: boolean) =>
    unwrap(
      api.GET("/api/v1/sections/{section_id}/attendance-eligibility", {
        params: { path: { section_id: sectionId }, query: { below_only: belowOnly } },
      }),
    ),
  settings: (api: ApiClient, yearId: string) =>
    unwrap(
      api.GET("/api/v1/academic-years/{year_id}/attendance-eligibility/settings", {
        params: { path: { year_id: yearId } },
      }),
    ),
  condonations: (api: ApiClient) => unwrap(api.GET("/api/v1/attendance-condonations", {})),
};

/** The A4 sheet of a section (an API page with its own strict CSP) through the BFF. */
export function sheetHref(sectionId: string, belowOnly: boolean): string {
  const query = belowOnly ? "?below_only=true" : "";
  return `/bff/api/v1/sections/${encodeURIComponent(sectionId)}/attendance-eligibility/print${query}`;
}

export const REGISTER_PRINT_HREF = "/bff/api/v1/attendance-condonations/print";

/** "82.5" for a percentage; null when there is none. */
export function percentText(value: number | null | undefined): string | null {
  if (value === null || value === undefined) return null;
  return new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(value);
}

function text(value: string | undefined | null): string | null {
  const out = value?.trim();
  return out ? out : null;
}

// --- forms ----------------------------------------------------------------------------------

/** What `DateField` gives; text that is no date is submitted as typed and refused here. */
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

export const settingsFormSchema = z
  .object({
    starts_on: z.string().min(1, { error: "required" }).regex(ISO_DAY, { error: "invalid" }),
    ends_on: z.string().min(1, { error: "required" }).regex(ISO_DAY, { error: "invalid" }),
    optional_classes: z.array(z.string().max(8)).max(4).optional(),
  })
  .refine((v) => v.ends_on >= v.starts_on, { path: ["ends_on"], error: "endAfterStart" });
export type SettingsInput = z.output<typeof settingsFormSchema>;

export function saveSettings(
  api: ApiClient,
  settings: EligibilitySettings,
  input: SettingsInput,
): Promise<EligibilitySettings> {
  const classes = [...settings.rule.classes, ...(input.optional_classes ?? [])];
  return unwrap(
    api.PUT("/api/v1/academic-years/{year_id}/attendance-eligibility/settings", {
      params: { path: { year_id: settings.academic_year_id } },
      body: { starts_on: input.starts_on, ends_on: input.ends_on, class_codes: classes },
      headers: { "If-Match": ifMatch(settings.version) },
    }),
  );
}

export const condonationFormSchema = z.object({
  student_id: z.string().min(1, { error: "chooseOption" }),
  reason: z.string().min(1, { error: "chooseOption" }),
  document_id: z.string().optional(),
  /** A photo or scan added in the dialog: uploaded as evidence before the request is recorded. */
  evidence: z
    .custom<File>((value) => value instanceof File)
    .superRefine((file, ctx) => {
      const problem = checkEvidence(file);
      if (problem) {
        ctx.addIssue({
          code: "custom",
          message: problem === "fileType" ? "scanType" : problem,
        });
      }
    })
    .optional(),
  note: z.string().max(300, { error: "tooLong" }).optional(),
  days_requested: z
    .string()
    .regex(/^\d{0,3}$/, { error: "invalidNumber" })
    .optional(),
});
export type CondonationInput = Omit<z.output<typeof condonationFormSchema>, "evidence">;

export function condonationBody(
  input: CondonationInput,
  reasons: readonly EligibilityReason[],
): S["CondonationIn"] {
  const sensitive = reasons.find((r) => r.code === input.reason)?.sensitive ?? true;
  const days = text(input.days_requested);
  return {
    student_id: input.student_id,
    reason: input.reason,
    document_id: text(input.document_id),
    // A sensitive (medical) reason never carries a typed note (docs/08 §25).
    note: sensitive ? null : text(input.note),
    days_requested: days ? Number(days) : null,
  };
}

export function recordCondonation(
  api: ApiClient,
  input: CondonationInput,
  reasons: readonly EligibilityReason[],
  idempotencyKey: string,
): Promise<Condonation> {
  return unwrap(
    api.POST("/api/v1/attendance-condonations", {
      body: condonationBody(input, reasons),
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

export const recommendFormSchema = z.object({
  recommendation: z.enum(["recommended", "not_recommended"], { error: "chooseOption" }),
});

export function recommendCondonation(
  api: ApiClient,
  item: Condonation,
  recommendation: "recommended" | "not_recommended",
): Promise<Condonation> {
  return unwrap(
    api.POST("/api/v1/attendance-condonations/{condonation_id}/recommendation", {
      params: { path: { condonation_id: item.id } },
      body: { recommendation },
      headers: { "If-Match": ifMatch(item.version) },
    }),
  );
}

export type NextStatus = "sent" | "accepted" | "rejected" | "withdrawn";

/** What staff may record next (FR-ATT-050); "sent" waits for the principal's recommendation. */
export function nextStatuses(item: Condonation): NextStatus[] {
  if (item.status === "draft") {
    return item.recommendation === "recommended" ? ["sent", "withdrawn"] : ["withdrawn"];
  }
  if (item.status === "sent") return ["accepted", "rejected", "withdrawn"];
  return [];
}

export const statusFormSchema = z.object({
  status: z.enum(["sent", "accepted", "rejected", "withdrawn"], { error: "chooseOption" }),
  on: z
    .string()
    .regex(/^$|^\d{4}-\d{2}-\d{2}$/, { error: "invalid" })
    .optional(),
  board_reference: z.string().max(60, { error: "tooLong" }).optional(),
});
export type StatusInput = z.output<typeof statusFormSchema>;

export function setCondonationStatus(
  api: ApiClient,
  item: Condonation,
  input: StatusInput,
): Promise<Condonation> {
  return unwrap(
    api.POST("/api/v1/attendance-condonations/{condonation_id}/status", {
      params: { path: { condonation_id: item.id } },
      body: {
        status: input.status,
        on: text(input.on),
        board_reference: input.status === "withdrawn" ? null : text(input.board_reference),
      },
      headers: { "If-Match": ifMatch(item.version) },
    }),
  );
}

// --- FT-07 attendance-shortage parent letters (FR-ATT-061..FR-ATT-080) ----------------------

export type AttendanceLetter = S["AttendanceLetterOut"];
export type AttendanceLetters = S["AttendanceLettersOut"];
export type AttendanceLetterBatch = S["AttendanceLetterBatchOut"];
export type LetterKind = AttendanceLetter["kind"];
export type LetterDelivery = AttendanceLetter["delivery"];
export type LetterMessagesPreview = S["AttendanceLetterMessagesPreviewOut"];
export type LetterMessagesResult = S["AttendanceLetterMessagesOut"];

/** Sending the optional WhatsApp message (R2-3G: principal and office admin). */
export const MESSAGE_SEND = "message.send";

export const LETTER_DELIVERIES: readonly LetterDelivery[] = ["handed", "posted", "whatsapp"];

export const LETTER_KEYS = {
  all: ["staff", "attendance-letters"] as const,
  list: (batch: string | null) => ["staff", "attendance-letters", "list", batch ?? ""] as const,
  messages: (batch: string) => ["staff", "attendance-letters", "messages", batch] as const,
};

/** The kinds a student of this status may get (FR-ATT-062); none for eligible or no days. */
export function kindsFor(status: EligibilityStatus): LetterKind[] {
  if (status === "watch") return ["watch"];
  if (status === "at_risk" || status === "short") return ["below_threshold", "final_notice"];
  return [];
}

export const lettersApi = {
  list: (api: ApiClient, batchId: string | null) =>
    unwrap(
      api.GET("/api/v1/attendance-letters", {
        params: { query: batchId ? { batch_id: batchId } : {} },
      }),
    ),
};

export const issueFormSchema = z.object({
  kind: z.enum(["watch", "below_threshold", "final_notice"], { error: "chooseOption" }),
  delivery: z.enum(["handed", "posted", "whatsapp"], { error: "chooseOption" }),
});
export type IssueInput = z.output<typeof issueFormSchema>;

export function issueLetters(
  api: ApiClient,
  sectionId: string,
  studentIds: readonly string[],
  input: IssueInput,
  idempotencyKey: string,
): Promise<AttendanceLetterBatch> {
  return unwrap(
    api.POST("/api/v1/sections/{section_id}/attendance-letters", {
      params: { path: { section_id: sectionId } },
      body: { student_ids: [...studentIds], kind: input.kind, delivery: input.delivery },
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

export function previewLetterMessages(
  api: ApiClient,
  batchId: string,
): Promise<LetterMessagesPreview> {
  return unwrap(
    api.POST("/api/v1/attendance-letter-batches/{letter_batch_id}/whatsapp/preview", {
      params: { path: { letter_batch_id: batchId } },
    }),
  );
}

export function sendLetterMessages(
  api: ApiClient,
  batchId: string,
  preview: LetterMessagesPreview,
  idempotencyKey: string,
): Promise<LetterMessagesResult> {
  return untilAnswered(() =>
    unwrap(
      api.POST("/api/v1/attendance-letter-batches/{letter_batch_id}/whatsapp", {
        params: { path: { letter_batch_id: batchId } },
        headers: { "Idempotency-Key": idempotencyKey },
        body: { preview_token: preview.preview_token },
      }),
    ),
  );
}

/** One letter's A4 page (an API page with its own strict CSP) through the BFF. */
export function letterPrintHref(letterId: string): string {
  return `/bff/api/v1/attendance-letters/${encodeURIComponent(letterId)}/print`;
}

/** Every letter of one issue, one A4 page each, through the BFF. */
export function batchPrintHref(batchId: string): string {
  return `/bff/api/v1/attendance-letter-batches/${encodeURIComponent(batchId)}/print`;
}
