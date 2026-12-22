import { checkbox, optionalText, text } from "@/lib/validation";
import * as z from "@/lib/zod";
import { CATEGORIES, KINDS, RESULTS } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

// --- forms ------------------------------------------------------------------------------------

const phone = z
  .string()
  .trim()
  .refine((value) => value === "" || /^(\+?91[\s-]?|0)?[6-9][0-9]{4}[\s-]?[0-9]{5}$/.test(value), {
    error: "invalidPhone",
  })
  .transform((value) => (value === "" ? null : value));

const optionalDate = z
  .string()
  .trim()
  .refine((value) => value === "" || /^\d{4}-\d{2}-\d{2}$/.test(value), { error: "invalidDate" })
  .transform((value) => (value === "" ? null : value));

const optionalCode = z
  .string()
  .trim()
  .transform((value) => (value === "" ? null : value));

export const personSchema = z.object({
  full_name: text(120, 2),
  designation: text(80, 2),
  category: z.enum(CATEGORIES, { error: "chooseOption" }),
  appointment_type: optionalCode,
  gender: optionalCode,
  date_of_birth: optionalDate,
  joined_on: optionalDate,
  left_on: optionalDate,
  works_with_children: checkbox,
  academic_qualification: optionalCode,
  professional_qualification: optionalCode,
  teaching_levels: z.array(z.string()).max(6, { error: "tooLong" }),
  subjects: optionalText(400),
  phone,
  remove_phone: checkbox,
  membership_id: optionalCode,
});

export type PersonInput = z.output<typeof personSchema>;

export const verificationSchema = z.object({
  kind: z.enum(KINDS, { error: "chooseOption" }),
  result: z.enum(RESULTS, { error: "chooseOption" }),
  requested_on: optionalDate,
  received_on: optionalDate,
  issuer: optionalText(120),
  valid_until: optionalDate,
});

export type VerificationInput = z.output<typeof verificationSchema>;

export const trainingSchema = z.object({
  held_on: z.string().trim().min(1, { error: "required" }),
  topic: z.string().trim().min(1, { error: "chooseOption" }),
  label: optionalText(120),
  provider: text(120, 2),
  policy_id: optionalCode,
});

export type TrainingInput = z.output<typeof trainingSchema>;
