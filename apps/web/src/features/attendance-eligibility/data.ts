import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";
import * as z from "@/lib/zod";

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

export const ELIGIBILITY_READ = "attendance_eligibility.read";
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

export const settingsFormSchema = z
  .object({
    starts_on: z.string().min(1, { error: "required" }),
    ends_on: z.string().min(1, { error: "required" }),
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
  note: z.string().max(300, { error: "tooLong" }).optional(),
  days_requested: z
    .string()
    .regex(/^\d{0,3}$/, { error: "invalidNumber" })
    .optional(),
});
export type CondonationInput = z.output<typeof condonationFormSchema>;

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
  on: z.string().optional(),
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
