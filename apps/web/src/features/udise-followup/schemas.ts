import * as z from "@/lib/zod";
import { FOLLOWUP_EVENTS } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

/** The record dialog's fields (the API checks them again: FR-UDI-027). */
export const stepFormSchema = z.object({
  event: z.enum(FOLLOWUP_EVENTS, { error: "chooseOption" }),
  channel: z.string().optional(),
  occurred_on: z.string().min(1, { error: "required" }),
  promised_on: z.string().optional(),
});

export type StepForm = z.output<typeof stepFormSchema>;
