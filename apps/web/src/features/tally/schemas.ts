import * as z from "@/lib/zod";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

/** "Accounts PC": a label for the office PC, shown on the device list. */
export const codeSchema = z.object({
  device_name: z.string().trim().min(1, { error: "required" }).max(80, { error: "tooLong" }),
});
