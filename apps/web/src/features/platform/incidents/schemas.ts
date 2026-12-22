import * as z from "@/lib/zod";
import { localDateTimeToUtc } from "@/lib/validation";
import { BREACH_CATEGORIES } from "@/features/breaches/types";
import { SEVERITIES, REOPEN_TOLD_CHANNELS } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

/** A run of 6 or more digits (phone, Aadhaar, account numbers) or an e-mail address. */
const PERSONAL = /\d{6,}|@/;

/** Categories and counts only: 10 to `max` characters, no long numbers or e-mail addresses. */
function categoriesAndCounts(max: number) {
  return z
    .string()
    .trim()
    .min(1, { error: "required" })
    .min(10, { error: "descriptionTooShort" })
    .max(max, { error: "tooLong" })
    .refine((value) => !PERSONAL.test(value.split(/\s+/).join(" ")), {
      error: "summaryPersonalData",
    });
}

/**
 * The summary holds categories and counts only (FR-DPDP-030): no names, phone or Aadhaar
 * numbers, or e-mail addresses. The API refuses a run of 6+ digits and "@" (422); the form says
 * so before sending. 10 to 500 characters.
 */
export const incidentSummary = categoriesAndCounts(500);

const pastDateTime = z
  .string()
  .trim()
  .min(1, { error: "required" })
  .refine((value) => localDateTimeToUtc(value) !== null, { error: "invalidDate" })
  .transform((value) => localDateTimeToUtc(value) as string)
  .refine((iso) => new Date(iso).getTime() <= Date.now() + 60_000, { error: "notInFuture" });

const optionalDateTime = z
  .string()
  .trim()
  .default("")
  .refine((value) => value === "" || localDateTimeToUtc(value) !== null, {
    error: "invalidDate",
  })
  .transform((value) => (value === "" ? null : (localDateTimeToUtc(value) as string)));

export const newIncidentSchema = z.object({
  opened_at: pastDateTime,
  severity: z.enum(SEVERITIES, { error: "chooseOption" }),
  summary: incidentSummary,
  cert_in_required: z
    .string()
    .optional()
    .transform((value) => value === "on"),
  // F11-E: a rehearsal; no school ever sees it. Fixed once the record is opened.
  is_drill: z
    .string()
    .optional()
    .transform((value) => value === "on"),
});

export const addSchoolSchema = z
  .object({
    tenant_id: z.string().trim().min(1, { error: "chooseOption" }),
    categories: z
      .array(z.string())
      .default([])
      .transform((values) =>
        values.filter((value): value is (typeof BREACH_CATEGORIES)[number] =>
          (BREACH_CATEGORIES as readonly string[]).includes(value),
        ),
      )
      .refine((values) => values.length >= 1, { error: "chooseCategories" }),
    approx_people: z
      .string()
      .trim()
      .min(1, { error: "required" })
      .refine((value) => /^\d{1,7}$/.test(value), { error: "invalidNumber" })
      .transform(Number),
    window_from: optionalDateTime,
    window_to: optionalDateTime,
  })
  .refine((data) => !data.window_from || !data.window_to || data.window_from <= data.window_to, {
    path: ["window_to"],
    error: "endAfterStart",
  });

export const reportedSchema = z.object({ cert_in_reported_at: pastDateTime });

/** Why a closed incident should be reopened (D48): the summary's rule, categories and counts. */
export const reopenSchema = z.object({ reason: incidentSummary });

export const reopenToldSchema = z.object({
  channel: z.enum(REOPEN_TOLD_CHANNELS, { error: "chooseOption" }),
});
