import * as z from "@/lib/zod";
import { checkEvidence } from "@/features/change-requests/upload";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

// --- forms ----------------------------------------------------------------------------------

/** What `DateField` gives; text that is no date is submitted as typed and refused here. */
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

export const settingsFormSchema = z
  .object({
    starts_on: z.string().min(1, { error: "required" }).regex(ISO_DAY, { error: "invalid" }),
    ends_on: z.string().min(1, { error: "required" }).regex(ISO_DAY, { error: "invalid" }),
    optional_classes: z.array(z.string().max(8)).max(4).optional(),
  })
  .refine((v) => v.ends_on >= v.starts_on, { path: ["ends_on"], error: "endAfterStart" });

export type SettingsInput = z.output<typeof settingsFormSchema>;

export const condonationFormSchema = z.object({
  student_id: z.string().min(1, { error: "chooseOption" }),
  reason: z.string().min(1, { error: "chooseOption" }),
  document_id: z.string().optional(),
  /** A photo or scan added in the dialog: uploaded as evidence before the request is recorded. */
  evidence: z
    .custom<File>((value) => value instanceof File)
    .superRefine((file, ctx) => {
      const problem = checkEvidence(file);
      if (problem) {
        ctx.addIssue({
          code: "custom",
          message: problem === "fileType" ? "scanType" : problem,
        });
      }
    })
    .optional(),
  note: z.string().max(300, { error: "tooLong" }).optional(),
  days_requested: z
    .string()
    .regex(/^\d{0,3}$/, { error: "invalidNumber" })
    .optional(),
});

export type CondonationInput = Omit<z.output<typeof condonationFormSchema>, "evidence">;

export const recommendFormSchema = z.object({
  recommendation: z.enum(["recommended", "not_recommended"], { error: "chooseOption" }),
});

export const statusFormSchema = z.object({
  status: z.enum(["sent", "accepted", "rejected", "withdrawn"], { error: "chooseOption" }),
  on: z
    .string()
    .regex(/^$|^\d{4}-\d{2}-\d{2}$/, { error: "invalid" })
    .optional(),
  board_reference: z.string().max(60, { error: "tooLong" }).optional(),
});

export type StatusInput = z.output<typeof statusFormSchema>;

export const issueFormSchema = z.object({
  kind: z.enum(["watch", "below_threshold", "final_notice"], { error: "chooseOption" }),
  delivery: z.enum(["handed", "posted", "whatsapp"], { error: "chooseOption" }),
});

export type IssueInput = z.output<typeof issueFormSchema>;
