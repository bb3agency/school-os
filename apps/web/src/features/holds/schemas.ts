import * as z from "@/lib/zod";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

/** The place dialog's fields (the API checks them again: FR-DPDP-039..041). */
export const placeSchema = z
  .object({
    scope: z.enum(["student", "record_class"], { error: "chooseOption" }),
    student_id: z.string().optional(),
    record_class: z.string().optional(),
    reason_code: z.string().min(1, { error: "chooseOption" }),
    reference: z.string().max(200, { error: "tooLong" }).optional(),
    review_on: z.string().min(1, { error: "required" }),
  })
  .superRefine((data, ctx) => {
    if (data.scope === "student" && !data.student_id) {
      ctx.addIssue({ code: "custom", path: ["student_id"], message: "chooseStudent" });
    }
    if (data.scope === "record_class" && !data.record_class) {
      ctx.addIssue({ code: "custom", path: ["record_class"], message: "chooseOption" });
    }
  });

export type PlaceInput = z.output<typeof placeSchema>;
