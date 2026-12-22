import * as z from "@/lib/zod";
import { NOTE_MIN, NOTE_MAX, KEY_ID } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

export const manualSchema = z.object({
  key_id: z.string().trim().regex(KEY_ID, { error: "invalidKeyId" }),
  key_secret: z.string().min(8, { error: "required" }).max(100),
});

export const explainSchema = z.object({
  note: z.string().trim().min(NOTE_MIN, { error: "tooShort" }).max(NOTE_MAX, { error: "tooLong" }),
});
