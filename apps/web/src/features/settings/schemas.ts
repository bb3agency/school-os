import * as z from "@/lib/zod";
import { checkbox, requiredInt } from "@/lib/validation";
import { LANGUAGES, DATE_FORMATS, IDLE_MIN, IDLE_MAX, BUDGET_MAX } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

export const settingsSchema = z.object({
  languages: z
    .array(z.enum(LANGUAGES, { error: "chooseOption" }))
    .min(1, { error: "chooseOption" })
    .max(2, { error: "chooseOption" }),
  date_format: z.enum(DATE_FORMATS, { error: "chooseOption" }),
  idle_timeout_minutes: requiredInt(IDLE_MIN, IDLE_MAX),
  ai_features_enabled: checkbox,
  /** Ask may remember each person's own preferences and work context (ADR-0034). */
  ai_memory_enabled: checkbox,
  ai_monthly_budget_inr: requiredInt(0, BUDGET_MAX),
});

export type SettingsForm = z.output<typeof settingsSchema>;
