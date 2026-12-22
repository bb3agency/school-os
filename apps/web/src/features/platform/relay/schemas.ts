import * as z from "@/lib/zod";
import { WABA_PATTERN } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

export const activateSchema = z.object({
  waba_id: z
    .string()
    .trim()
    .refine((value) => WABA_PATTERN.test(value), { error: "invalidWabaId" }),
});
