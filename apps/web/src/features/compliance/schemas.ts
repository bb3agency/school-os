import * as z from "@/lib/zod";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

/** The record / correct dialog's fields; empty strings mean "not given". */
export const certificateFormSchema = z.object({
  kind: z.string().min(1, { error: "chooseOption" }),
  label: z.string().max(120, { error: "tooLong" }).optional(),
  covers: z.string().max(200, { error: "tooLong" }).optional(),
  reference_no: z.string().max(80, { error: "tooLong" }).optional(),
  issued_by: z.string().max(200, { error: "tooLong" }).optional(),
  valid_from: z.string().optional(),
  valid_until: z.string().optional(),
  document_id: z.string().optional(),
  owner_membership_id: z.string().optional(),
  notes: z.string().max(500, { error: "tooLong" }).optional(),
});

export type CertificateInput = z.output<typeof certificateFormSchema>;
