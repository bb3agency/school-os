import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";
import * as z from "@/lib/zod";

/**
 * Student wellbeing guidelines (Sukdeb Saha v. State of AP, 2025 INSC 893; FR-WEL-001..030)
 * and the student referral register behind its per-school switch (ADR-0062; FR-WEL-031..040).
 * The calls go through the BFF client (CSRF, session and step-up handling).
 */

export const COMPLIANCE_READ = "compliance.read";
export const COMPLIANCE_MANAGE = "compliance.manage";
export const REFERRAL_MANAGE = "wellbeing.referral.manage";
export const WELLBEING_KEYS = {
  overview: ["staff", "compliance", "wellbeing"] as const,
  settings: ["staff", "wellbeing", "referral-settings"] as const,
  referrals: (openOnly: boolean) => ["staff", "wellbeing", "referrals", openOnly] as const,
  referralsAll: ["staff", "wellbeing", "referrals"] as const,
};

/** The A4 print pages (opened in a new tab; each has its own CSP, proxy.ts OWN_CSP_PATHS). */
export const PRINT_HREFS = {
  checklist: "/bff/api/v1/compliance/wellbeing/print",
  helplines: "/bff/api/v1/compliance/wellbeing/helplines/print",
  template: "/bff/api/v1/compliance/wellbeing/policy-template",
} as const;

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

function text(value: string | undefined | null): string | null {
  const out = value?.trim();
  return out ? out : null;
}

type Schemas = components["schemas"];
export type WellbeingOverview = Schemas["WellbeingOverviewOut"];
export type Duty = Schemas["DutyStatusOut"];
export type DutyState = Duty["state"];
export type WellbeingService = Schemas["WellbeingServiceOut"];
export type WellbeingSession = Schemas["WellbeingSessionOut"];
export type ServiceKind = Schemas["ServiceCreate"]["kind"];
export type ReferralSettings = Schemas["ReferralSettingsOut"];
export type Referral = Schemas["ReferralOut"];
export type Referrals = Schemas["ReferralsOut"];
export type ReferralStatus = Referral["status"];

// --- school-level records ---------------------------------------------------------------------

export async function fetchWellbeing(api: ApiClient): Promise<WellbeingOverview> {
  return unwrap(api.GET("/api/v1/compliance/wellbeing"));
}

export const profileFormSchema = z.object({
  residential: z.string().optional(),
  policy_id: z.string().optional(),
  grievance_membership_id: z.string().optional(),
});
export type ProfileInput = z.output<typeof profileFormSchema>;

export async function saveProfile(
  api: ApiClient,
  version: number,
  input: ProfileInput,
): Promise<Schemas["WellbeingProfileOut"]> {
  return unwrap(
    api.PUT("/api/v1/compliance/wellbeing/profile", {
      body: {
        residential: input.residential === "yes",
        policy_id: text(input.policy_id),
        grievance_membership_id: text(input.grievance_membership_id),
      },
      headers: { "If-Match": ifMatch(version) },
    }),
  );
}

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

/** The body of POST /compliance/wellbeing/services: a staff member only for an in-house counsellor. */
export function serviceBody(input: ServiceInput): Schemas["ServiceCreate"] {
  const kind = input.kind as ServiceKind;
  return {
    kind,
    name: input.name.trim(),
    phone: text(input.phone),
    membership_id: kind === "in_house_counsellor" ? text(input.membership_id) : null,
    verified_on: text(input.verified_on),
    display: input.display === "on" || input.display === "true",
  };
}

export async function addService(
  api: ApiClient,
  input: ServiceInput,
  idempotencyKey: string,
): Promise<WellbeingService> {
  return unwrap(
    api.POST("/api/v1/compliance/wellbeing/services", {
      body: serviceBody(input),
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

/** Add a suggested helpline (Tele-MANAS and others) to the notice in one click. */
export async function addHelpline(
  api: ApiClient,
  helpline: { name: string; phone: string },
  today: string,
  idempotencyKey: string,
): Promise<WellbeingService> {
  return unwrap(
    api.POST("/api/v1/compliance/wellbeing/services", {
      body: {
        kind: "helpline",
        name: helpline.name,
        phone: helpline.phone,
        verified_on: today,
        display: true,
      },
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

export async function markChecked(
  api: ApiClient,
  service: WellbeingService,
  today: string,
): Promise<WellbeingService> {
  return unwrap(
    api.PUT("/api/v1/compliance/wellbeing/services/{service_id}", {
      params: { path: { service_id: service.id } },
      body: {
        name: service.name,
        phone: service.phone,
        membership_id: service.counsellor?.membership_id ?? null,
        verified_on: today,
        display: service.display,
      },
      headers: { "If-Match": ifMatch(service.version) },
    }),
  );
}

export async function removeService(
  api: ApiClient,
  service: WellbeingService,
): Promise<WellbeingService> {
  return unwrap(
    api.POST("/api/v1/compliance/wellbeing/services/{service_id}:remove", {
      params: { path: { service_id: service.id } },
      headers: { "If-Match": ifMatch(service.version) },
    }),
  );
}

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

/** The body of POST /compliance/wellbeing/sessions: staff attendees or a parents' head count. */
export function sessionBody(input: SessionInput): Schemas["SessionCreate"] {
  const staff = input.audience === "staff";
  const count = text(input.parents_count);
  return {
    audience: input.audience,
    held_on: input.held_on,
    topic: input.topic,
    label: input.topic === "other" ? text(input.label) : null,
    trainer: input.trainer.trim(),
    mode: input.mode ?? "in_person",
    attendee_membership_ids: staff ? [...new Set(input.attendee_membership_ids ?? [])] : [],
    parents_count: staff || count === null ? null : Number(count),
  };
}

export async function recordSession(
  api: ApiClient,
  input: SessionInput,
  idempotencyKey: string,
): Promise<WellbeingSession> {
  return unwrap(
    api.POST("/api/v1/compliance/wellbeing/sessions", {
      body: sessionBody(input),
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

export async function removeSession(
  api: ApiClient,
  session: WellbeingSession,
): Promise<WellbeingSession> {
  return unwrap(
    api.POST("/api/v1/compliance/wellbeing/sessions/{session_id}:remove", {
      params: { path: { session_id: session.id } },
      headers: { "If-Match": ifMatch(session.version) },
    }),
  );
}

export const confirmFormSchema = z.object({
  confirmed_on: z.string().min(1, { error: "required" }),
  note: z.string().max(300, { error: "tooLong" }).optional(),
});
export type ConfirmInput = z.output<typeof confirmFormSchema>;

export async function confirmDuty(
  api: ApiClient,
  duty: string,
  input: ConfirmInput,
  idempotencyKey: string,
): Promise<Duty> {
  return unwrap(
    api.POST("/api/v1/compliance/wellbeing/confirmations", {
      body: { duty, confirmed_on: input.confirmed_on, note: text(input.note) },
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

// --- referral register (ADR-0062) -------------------------------------------------------------

export async function fetchReferralSettings(api: ApiClient): Promise<ReferralSettings> {
  return unwrap(api.GET("/api/v1/wellbeing/referral-settings"));
}

export const settingsFormSchema = z.object({
  enabled: z.string().optional(),
  counsellor_membership_id: z.string().optional(),
});
export type SettingsInput = z.output<typeof settingsFormSchema>;

export async function saveReferralSettings(
  api: ApiClient,
  version: number,
  input: SettingsInput,
): Promise<ReferralSettings> {
  return unwrap(
    api.PUT("/api/v1/wellbeing/referral-settings", {
      body: {
        enabled: input.enabled === "on",
        counsellor_membership_id: text(input.counsellor_membership_id),
      },
      headers: { "If-Match": ifMatch(version) },
    }),
  );
}

export async function fetchReferrals(api: ApiClient, openOnly: boolean): Promise<Referrals> {
  return unwrap(
    api.GET("/api/v1/wellbeing/referrals", { params: { query: { open_only: openOnly } } }),
  );
}

export const referralFormSchema = z.object({
  student_id: z.string().min(1, { error: "chooseOption" }),
  service_id: z.string().min(1, { error: "chooseOption" }),
  referred_on: z.string().min(1, { error: "required" }),
  follow_up_on: z.string().optional(),
  note: z.string().max(200, { error: "tooLong" }).optional(),
});
export type ReferralInput = z.output<typeof referralFormSchema>;

export async function createReferral(
  api: ApiClient,
  input: ReferralInput,
  idempotencyKey: string,
): Promise<Referral> {
  return unwrap(
    api.POST("/api/v1/wellbeing/referrals", {
      body: {
        student_id: input.student_id,
        service_id: input.service_id,
        referred_on: input.referred_on,
        follow_up_on: text(input.follow_up_on),
        note: text(input.note),
      },
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

export const followUpFormSchema = z.object({
  status: z.enum(["open", "followed_up", "closed"]),
  follow_up_on: z.string().optional(),
  note: z.string().max(200, { error: "tooLong" }).optional(),
});
export type FollowUpInput = z.output<typeof followUpFormSchema>;

export async function updateReferral(
  api: ApiClient,
  referral: Referral,
  input: FollowUpInput,
): Promise<Referral> {
  return unwrap(
    api.PUT("/api/v1/wellbeing/referrals/{referral_id}", {
      params: { path: { referral_id: referral.id } },
      body: {
        service_id: referral.service?.id ?? "",
        status: input.status,
        follow_up_on: text(input.follow_up_on),
        note: text(input.note),
      },
      headers: { "If-Match": ifMatch(referral.version) },
    }),
  );
}
