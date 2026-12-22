import * as z from "@/lib/zod";

/**
 * The forms of this module (zod). Apart from ./wellbeing-data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

export const profileFormSchema = z.object({
  residential: z.string().optional(),
  policy_id: z.string().optional(),
  grievance_membership_id: z.string().optional(),
});

export type ProfileInput = z.output<typeof profileFormSchema>;

const PHONE = /^\+?[0-9][0-9 -]{1,18}[0-9]$/;

export const serviceFormSchema = z.object({
  kind: z.string().min(1, { error: "chooseOption" }),
  name: z.string().min(3, { error: "tooShort" }).max(120, { error: "tooLong" }),
  phone: z
    .string()
    .optional()
    .refine((v) => !v?.trim() || PHONE.test(v.trim()), { error: "invalidPhone" }),
  membership_id: z.string().optional(),
  verified_on: z.string().optional(),
  display: z.string().optional(),
});

export type ServiceInput = z.output<typeof serviceFormSchema>;

export const sessionFormSchema = z.object({
  audience: z.enum(["staff", "parents"]),
  held_on: z.string().min(1, { error: "required" }),
  topic: z.string().min(1, { error: "chooseOption" }),
  label: z.string().max(120, { error: "tooLong" }).optional(),
  trainer: z.string().min(3, { error: "tooShort" }).max(120, { error: "tooLong" }),
  mode: z.enum(["in_person", "online"]).optional(),
  attendee_membership_ids: z.array(z.string()).max(500).optional(),
  parents_count: z
    .string()
    .optional()
    .refine((v) => !v || (/^\d+$/.test(v) && Number(v) <= 20000), { error: "invalidNumber" }),
});

export type SessionInput = z.output<typeof sessionFormSchema>;

export const confirmFormSchema = z.object({
  confirmed_on: z.string().min(1, { error: "required" }),
  note: z.string().max(300, { error: "tooLong" }).optional(),
});

export type ConfirmInput = z.output<typeof confirmFormSchema>;

export const settingsFormSchema = z.object({
  enabled: z.string().optional(),
  counsellor_membership_id: z.string().optional(),
});

export type SettingsInput = z.output<typeof settingsFormSchema>;

export const referralFormSchema = z.object({
  student_id: z.string().min(1, { error: "chooseOption" }),
  service_id: z.string().min(1, { error: "chooseOption" }),
  referred_on: z.string().min(1, { error: "required" }),
  follow_up_on: z.string().optional(),
  note: z.string().max(200, { error: "tooLong" }).optional(),
});

export type ReferralInput = z.output<typeof referralFormSchema>;

export const followUpFormSchema = z.object({
  status: z.enum(["open", "followed_up", "closed"]),
  follow_up_on: z.string().optional(),
  note: z.string().max(200, { error: "tooLong" }).optional(),
});

export type FollowUpInput = z.output<typeof followUpFormSchema>;
