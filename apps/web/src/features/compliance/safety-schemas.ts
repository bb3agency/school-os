import * as z from "@/lib/zod";

/**
 * The forms of this module (zod). Apart from ./safety-data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

// --- forms ----------------------------------------------------------------------------------

const count = (max: number) =>
  z
    .string()
    .optional()
    .refine((v) => !v || (/^\d+$/.test(v) && Number(v) <= max), { error: "invalidNumber" });

/** The "log a check" dialog (FR-COMP-048); empty strings mean "not given". */
export const checkFormSchema = z.object({
  kind: z.string().min(1, { error: "chooseOption" }),
  label: z.string().max(120, { error: "tooLong" }).optional(),
  done_on: z.string().min(1, { error: "required" }),
  led_by_membership_id: z.string().optional(),
  participants_count: count(20000),
  duration_minutes: count(1440),
  result: z.enum(["ok", "action_needed"]).optional(),
  observations: z.string().max(500, { error: "tooLong" }).optional(),
  document_id: z.string().optional(),
});

export type CheckInput = z.output<typeof checkFormSchema>;

/** The add / correct policy dialog (FR-COMP-056, FR-COMP-057). */
export const policyFormSchema = z.object({
  title: z.string().min(3, { error: "tooShort" }).max(120, { error: "tooLong" }),
  document_id: z.string().min(1, { error: "chooseOption" }),
  review_due: z.string().optional(),
  ack_roles: z.array(z.string()),
});

export type PolicyInput = z.output<typeof policyFormSchema>;
