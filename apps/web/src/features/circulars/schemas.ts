import * as z from "@/lib/zod";
import { typedDateToIso } from "@/lib/date-format";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

/**
 * A due date typed in the school's format (or the other order, `useDateInput`); it must be a
 * real date and is sent as the API's `YYYY-MM-DD`.
 */
export const typedDueOn = z
  .string()
  .trim()
  .refine((value) => typedDateToIso(value) !== null, { error: "invalidDate" })
  .transform((value) => typedDateToIso(value) ?? "");

/** Confirm a suggested deadline: an owner is required; title and due date may be changed. */
export const confirmSchema = z.object({
  owner_membership_id: z.string().uuid({ error: "required" }),
  title: z.string().trim().min(1, { error: "required" }).max(200, { error: "tooLong" }),
  due_on: typedDueOn,
});

/** Add a task by hand (task.manage). */
export const taskSchema = confirmSchema.extend({
  details: z.string().trim().max(2000, { error: "tooLong" }),
});

/** A notice's English texts: all a notice has while Telugu is switched off (ADR-0036). */
export const noticeEnglishSchema = z.object({
  title_en: z.string().trim().max(120, { error: "tooLong" }),
  body_en: z.string().trim().max(1500, { error: "tooLong" }),
});

/** A notice's four texts (both languages must be filled before approval, FR-NOTICE-004). */
export const noticeSchema = noticeEnglishSchema.extend({
  title_te: z.string().trim().max(120, { error: "tooLong" }),
  body_te: z.string().trim().max(1500, { error: "tooLong" }),
});
