import { BANK_REFERENCE, CHEQUE_NUMBER, toPaise, UTR } from "@/features/fees/data";
import { checkbox, localDateTime, optionalText, text, uuid } from "@/lib/validation";
import * as z from "@/lib/zod";
import {
  SOURCES,
  MOVE_STAGES,
  APPOINTMENT_STAGES,
  CALL_OUTCOMES,
  RELATIONSHIPS,
  type Stage,
} from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

// --- forms ---------------------------------------------------------------------------------------

const phone = z
  .string()
  .trim()
  .refine((value) => value === "" || /^(\+?91[\s-]?|0)?[6-9][0-9]{4}[\s-]?[0-9]{5}$/.test(value), {
    error: "invalidPhone",
  })
  .transform((value) => (value === "" ? null : value));

// A form that has no such field leaves it out altogether (the register's fast entry has no
// sibling field): missing and empty both mean "none".
const optionalUuid = z
  .string()
  .trim()
  .optional()
  .transform((value) => (value === undefined || value === "" ? null : value));

const optionalDate = z
  .string()
  .trim()
  .refine((value) => value === "" || /^\d{4}-\d{2}-\d{2}$/.test(value), { error: "invalidDate" })
  .transform((value) => (value === "" ? null : value));

export const enquirySchema = z.object({
  academic_year_id: uuid,
  class_id: uuid,
  child_first_name: text(60),
  guardian_name: text(120),
  phone,
  source: z.enum(SOURCES, { error: "chooseOption" }),
  assigned_membership_id: optionalUuid,
  next_follow_up_on: optionalDate,
  notes: optionalText(500),
  whatsapp_agreed: checkbox,
  sibling_guardian_id: optionalUuid,
});

export type EnquiryInput = z.output<typeof enquirySchema>;

export const stageSchema = z
  .object({
    stage: z.enum(MOVE_STAGES as [Stage, ...Stage[]], { error: "chooseOption" }),
    lost_reason: z
      .string()
      .trim()
      .transform((value) => (value === "" ? null : value)),
    appointment_at: z
      .string()
      .trim()
      .transform((value) => (value === "" ? "" : value)),
    note: optionalText(300),
    next_follow_up_on: optionalDate,
  })
  .superRefine((data, ctx) => {
    if (data.stage === "closed_lost" && !data.lost_reason) {
      ctx.addIssue({ code: "custom", path: ["lost_reason"], message: "chooseOption" });
    }
    if (APPOINTMENT_STAGES.includes(data.stage) && !data.appointment_at) {
      ctx.addIssue({ code: "custom", path: ["appointment_at"], message: "required" });
    }
  })
  .transform((data) => ({
    ...data,
    appointment_at: data.appointment_at
      ? (localDateTime.safeParse(data.appointment_at).data ?? null)
      : null,
  }));

export type StageInput = z.output<typeof stageSchema>;

export const callSchema = z.object({
  outcome: z.enum(CALL_OUTCOMES, { error: "chooseOption" }),
  note: optionalText(300),
  next_follow_up_on: optionalDate,
});

export type CallInput = z.output<typeof callSchema>;

export const admitSchema = z
  .object({
    full_name: text(120),
    date_of_birth: optionalDate,
    gender: z
      .string()
      .trim()
      .transform((value) => (value === "" ? null : value)),
    admission_no: z
      .string()
      .trim()
      .min(1, { error: "required" })
      .regex(/^[A-Za-z0-9][A-Za-z0-9/._-]{0,31}$/, { error: "invalidAdmissionNo" }),
    admission_date: z.string().trim().min(1, { error: "required" }),
    section_id: optionalUuid,
    roll_no: optionalText(16),
    relationship: z.enum(RELATIONSHIPS, { error: "chooseOption" }),
    link_sibling_guardian: checkbox,
    // FR-ENQ-041: the parents' names as in the register (optional), so the TC is not blocked.
    father_name: optionalText(120),
    mother_name: optionalText(120),
    guardian_name: optionalText(120),
    take_fee: checkbox,
    plan_id: optionalUuid,
    // Commas as people write rupees (1,500); the API takes plain digits.
    amount: z
      .string()
      .trim()
      .transform((value) => value.replace(/,/g, ""))
      .refine((value) => value === "" || /^\d{1,12}(\.\d{1,2})?$/.test(value), {
        error: "invalidAmount",
      }),
    mode: z
      .string()
      .trim()
      .transform((value) => (value === "" ? "cash" : value)),
    // What the fee counter asks for with each way of paying (FR-FEE-010, FR-FEE-014).
    cheque_number: z.string().trim().default(""),
    bank_name: z.string().trim().default(""),
    cheque_date: z.string().trim().default(""),
    reference: z.string().trim().default(""),
    utr: z.string().trim().default(""),
  })
  .superRefine((data, ctx) => {
    // "Take the admission fee now" is a promise of a receipt: nothing is sent half filled, and an
    // empty amount never admits the child without one.
    if (!data.take_fee) return;
    const need = (path: string, ok: boolean, message: string) => {
      if (!ok) ctx.addIssue({ code: "custom", path: [path], message });
    };
    need("amount", (toPaise(data.amount) ?? 0) > 0, "invalidAmount");
    need("section_id", data.section_id !== null, "chooseOption");
    need("plan_id", data.plan_id !== null, "chooseOption");
    if (data.mode === "cheque") {
      need("cheque_number", CHEQUE_NUMBER.test(data.cheque_number), "invalid");
      need("bank_name", data.bank_name !== "", "required");
      need("cheque_date", data.cheque_date !== "", "required");
    }
    if (data.mode === "bank_transfer") {
      need("reference", BANK_REFERENCE.test(data.reference), "invalid");
    }
    if (data.mode === "upi_qr") need("utr", UTR.test(data.utr), "invalid");
  });

export type AdmitInput = z.output<typeof admitSchema>;
