import * as z from "@/lib/zod";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

/** The plan dialog's fields (the API checks the same rules and the school year). */
export const planSchema = z
  .object({
    title: z.string().min(1, { error: "required" }).max(120, { error: "tooLong" }),
    period: z.enum(["T1", "T2", "T3", "T4", "annual"], { error: "chooseOption" }),
    held_on: z
      .string()
      .min(1, { error: "required" })
      .regex(/^\d{4}-\d{2}-\d{2}$/, { error: "invalid" }),
    starts_at: z.string().regex(TIME, { error: "invalid" }),
    ends_at: z.string().regex(TIME, { error: "invalid" }),
    slot_minutes: z.coerce
      .number({ error: "invalidNumber" })
      .int({ error: "invalidNumber" })
      .min(5, { error: "invalidNumber" })
      .max(60, { error: "invalidNumber" }),
    section_ids: z.array(z.string()).min(1, { error: "chooseSections" }),
  })
  .refine((v) => v.ends_at > v.starts_at, { path: ["ends_at"], error: "endAfterStart" });

export type PlanInput = z.output<typeof planSchema>;
