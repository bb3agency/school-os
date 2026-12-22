import * as z from "@/lib/zod";
import { TC_REQUEST_CHANNELS, LEAVING_REASONS } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

/** The log dialog's fields; empty strings mean "not given". */
export const logRequestSchema = z.object({
  student_id: z.string().min(1, { error: "required" }),
  received_on: z.iso.date({ error: "invalidDate" }),
  channel: z.enum(TC_REQUEST_CHANNELS, { error: "chooseOption" }),
  leaving_date: z.union([z.literal(""), z.iso.date({ error: "invalidDate" })]).optional(),
  leaving_reason: z.union([z.literal(""), z.enum(LEAVING_REASONS)]).optional(),
});

export type LogRequestInput = z.output<typeof logRequestSchema>;
