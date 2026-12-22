import { checkEvidence } from "@/features/change-requests/upload";
import * as z from "@/lib/zod";
import { CATEGORIES, parseDayList } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

/** Meta's ids are digits only; the token is the text Meta shows once (never stored here). */
const metaId = z
  .string()
  .trim()
  .regex(/^[0-9]{1,32}$/, { error: "invalidNumber" });

export const manualSchema = z.object({
  token: z.string().trim().min(20, { error: "tooShort" }).max(1024),
  waba_id: metaId,
  phone_number_id: metaId,
});

/** A Toggle with a `name` submits "on"/"off". */
const onOff = z.enum(["on", "off"]).transform((value) => value === "on");

/** 10 digits (an 11-digit landline with its STD code is allowed too); empty = none. */
export const settingsSchema = z
  .object({
    notices_enabled: onOff,
    absence_alerts_enabled: onOff,
    fee_reminders_enabled: onOff,
    fee_receipts_enabled: onOff,
    // FP-06 (FR-MSG-076): omitted keeps the saved value.
    contact_changes_enabled: onOff.optional(),
    // FP-09 (FR-MSG-066, FR-MSG-074): both off by default; absent from older forms = off.
    absence_replies_enabled: onOff.optional(),
    late_alerts_enabled: onOff.optional(),
    absence_alert_time: z.string().regex(/^[0-2][0-9]:[0-5][0-9](:[0-5][0-9])?$/),
    quiet_start: z.string().regex(/^[0-2][0-9]:[0-5][0-9](:[0-5][0-9])?$/),
    quiet_end: z.string().regex(/^[0-2][0-9]:[0-5][0-9](:[0-5][0-9])?$/),
    // XF-03: the API takes 1 to 1,000,000 (empty = the default from Meta's limit, D25).
    daily_cap: z
      .string()
      .trim()
      .refine(
        (value) =>
          value === "" ||
          (/^[0-9]{1,7}$/.test(value) && Number(value) >= 1 && Number(value) <= 1_000_000),
        { error: "dailyCapRange" },
      ),
    office_phone: z
      .string()
      .trim()
      .regex(/^(\+?91[\s-]?)?[0-9\s-]{10,13}$|^$/, { error: "invalidPhone" }),
    no_message_dates: z
      .string()
      .trim()
      .refine((value) => parseDayList(value) !== null, { error: "invalidDate" }),
  })
  // D56: an empty quiet window (start = end) is refused; overnight (start after end) is fine.
  .refine((value) => value.quiet_start.slice(0, 5) !== value.quiet_end.slice(0, 5), {
    error: "quietHoursEmpty",
    path: ["quiet_end"],
  });

export const optinSchema = z
  .object({
    category: z.enum(CATEGORIES),
    choice: z.enum(["signed_form", "in_person", "staff_recorded_stop"]),
    decided_on: z.string().regex(/^\d{4}-\d{2}-\d{2}$/, { error: "invalidDate" }),
    /** The signed form, added in the dialog and uploaded as evidence before the decision. */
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
  })
  .refine((v) => v.choice !== "signed_form" || v.evidence !== undefined, {
    path: ["evidence"],
    error: "required",
  });
