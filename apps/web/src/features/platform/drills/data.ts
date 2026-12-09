"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import * as z from "@/lib/zod";
import { unwrap } from "@/lib/bff/query";
import { localDateTimeToUtc, requiredInt } from "@/lib/validation";

/**
 * Incident drills, the CERT-In point of contact and restore drills (F11-E; FR-PLT-090..105;
 * docs/10 §9.2, docs/runbooks/drills.md). Control-plane data only: step codes, times, a name and
 * a role, host labels and check codes; never school data.
 *
 * The calls go through the generated operator client (`useBffClient("operator")`) with its
 * types; zod checks form input only (FR-PLT-100).
 */

export const DRILLS_READ = "platform.drills.read";
export const DRILLS_MANAGE = "platform.drills.manage";
export const CERT_IN_CONTACT = "platform.incidents.contact";

export const DRILL_KEYS = {
  all: ["operator", "drills"] as const,
  restore: ["operator", "drills", "restore"] as const,
  restoreList: ["operator", "drills", "restore", "list"] as const,
  restoreDetail: (id: string) => ["operator", "drills", "restore", "detail", id] as const,
  contact: ["operator", "drills", "cert-in-contact"] as const,
  report: (id: string) => ["operator", "incidents", "drill-report", id] as const,
};

/** The hand-kept drill steps of `app/platform/drills.yaml` (`manual_steps`). */
export const MANUAL_STEPS = [
  "poc_contacted",
  "cert_in_decision",
  "evidence_preserved",
  "schools_phoned",
  "postmortem_done",
] as const;

/** The restore-drill checklist of `app/platform/drills.yaml` (`restore_drill.checks`). */
export const RESTORE_CHECKS = [
  "alembic_revision",
  "row_counts",
  "rls_forced",
  "no_bypassrls",
  "audit_chains",
  "tenant_isolation",
  "app_health",
] as const;

export const ENVIRONMENTS = ["local", "staging", "dedicated"] as const;
export const CHECK_RESULTS = ["pass", "fail", "skipped"] as const;
export const RESULTS = ["passed", "failed"] as const;

// --- answers (generated types) -------------------------------------------------------------

type Schemas = components["schemas"];

export type DrillReport = Schemas["IncidentDrillReportOut"];
export type DrillTarget = Schemas["DrillTargetOut"];
export type ContactState = Schemas["CertInContactStateOut"];
export type RestoreDrill = Schemas["RestoreDrillOut"];
export type RestoreDrillPage = Schemas["Page_RestoreDrillOut_"];

// --- forms -----------------------------------------------------------------------------------

const PAST_SLACK_MS = 60_000;

const pastDateTime = z
  .string()
  .trim()
  .min(1, { error: "required" })
  .refine((value) => localDateTimeToUtc(value) !== null, { error: "invalidDate" })
  .transform((value) => localDateTimeToUtc(value) as string)
  .refine((iso) => new Date(iso).getTime() <= Date.now() + PAST_SLACK_MS, {
    error: "notInFuture",
  });

const optionalPastDateTime = z
  .string()
  .trim()
  .default("")
  .refine((value) => value === "" || localDateTimeToUtc(value) !== null, {
    error: "invalidDate",
  })
  .transform((value) => (value === "" ? null : (localDateTimeToUtc(value) as string)));

export const drillStepSchema = z.object({
  step: z.enum(MANUAL_STEPS, { error: "chooseOption" }),
  at: pastDateTime,
});

/** Name and role only: no digits (phone or other numbers) and no e-mail address. */
const nameOnly = (max: number) =>
  z
    .string()
    .trim()
    .min(1, { error: "required" })
    .min(2, { error: "tooShort" })
    .max(max, { error: "tooLong" })
    .refine((value) => !/\d|@/.test(value), { error: "nameAndRoleOnly" });

export const contactSchema = z.object({
  name: nameOnly(120),
  role_title: nameOnly(80),
});
/** The dialog also carries the state's version it was opened on (FR-QA5-167). */
export const contactDialogSchema = contactSchema.extend({ version: requiredInt(0, 2_147_483_647) });

const checkResult = z.enum(CHECK_RESULTS, { error: "chooseOption" });
const checksShape = {
  check_alembic_revision: checkResult,
  check_row_counts: checkResult,
  check_rls_forced: checkResult,
  check_no_bypassrls: checkResult,
  check_audit_chains: checkResult,
  check_tenant_isolation: checkResult,
  check_app_health: checkResult,
} satisfies Record<`check_${(typeof RESTORE_CHECKS)[number]}`, typeof checkResult>;

export const restoreDrillSchema = z
  .object({
    environment: z.enum(ENVIRONMENTS, { error: "chooseOption" }),
    host_label: z
      .string()
      .trim()
      .default("")
      .refine((value) => value === "" || /^[a-z0-9][a-z0-9-]{1,62}$/.test(value), {
        error: "hostLabel",
      }),
    backup_point_at: pastDateTime,
    failure_at: optionalPastDateTime,
    restore_started_at: pastDateTime,
    restore_finished_at: pastDateTime,
    result: z.enum(RESULTS, { error: "chooseOption" }),
    ...checksShape,
  })
  .refine((data) => data.environment !== "dedicated" || data.host_label !== "", {
    path: ["host_label"],
    error: "required",
  })
  .refine(
    (data) => {
      const failure = data.failure_at ?? data.restore_started_at;
      return (
        data.backup_point_at <= failure &&
        failure <= data.restore_started_at &&
        data.restore_started_at <= data.restore_finished_at
      );
    },
    { path: ["restore_finished_at"], error: "timesInOrder" },
  )
  .refine(
    (data) =>
      data.result !== "passed" || RESTORE_CHECKS.every((code) => data[`check_${code}`] !== "fail"),
    { path: ["result"], error: "failedCheck" },
  )
  .transform((data) => ({
    environment: data.environment,
    host_label: data.host_label === "" ? null : data.host_label,
    backup_point_at: data.backup_point_at,
    failure_at: data.failure_at,
    restore_started_at: data.restore_started_at,
    restore_finished_at: data.restore_finished_at,
    checks: Object.fromEntries(RESTORE_CHECKS.map((code) => [code, data[`check_${code}`]])),
    result: data.result,
  }));
export type RestoreDrillBody = z.output<typeof restoreDrillSchema>;

// --- calls (generated operator client) ------------------------------------------------------

/** One page of restore drills, newest first (`platform.drills.read`; FR-PLT-114). */
export function fetchRestoreDrills(
  api: ApiClient,
  cursor: string | null = null,
): Promise<RestoreDrillPage> {
  return unwrap(
    api.GET("/api/v1/platform/restore-drills", {
      params: { query: { limit: 50, ...(cursor ? { cursor } : {}) } },
    }),
  );
}

/** One restore drill with its RPO, RTO and checks (`platform.drills.read`; FR-PLT-113). */
export function fetchRestoreDrill(api: ApiClient, drillId: string): Promise<RestoreDrill> {
  return unwrap(
    api.GET("/api/v1/platform/restore-drills/{drill_id}", {
      params: { path: { drill_id: drillId } },
    }),
  );
}

/** Record one restore drill as run (`platform.drills.manage`, step-up, idempotent). */
export function recordRestoreDrill(
  api: ApiClient,
  body: RestoreDrillBody,
  idempotencyKey: string,
): Promise<RestoreDrill> {
  return unwrap(
    api.POST("/api/v1/platform/restore-drills", {
      params: { header: { "Idempotency-Key": idempotencyKey } },
      body,
    }),
  );
}

/** SchoolOS's CERT-In point of contact, or none (`platform.drills.read`). */
export function fetchCertInContact(api: ApiClient): Promise<ContactState> {
  return unwrap(api.GET("/api/v1/platform/settings/cert-in-contact"));
}

/**
 * Designate the CERT-In point of contact (`platform.incidents.contact`, step-up). `version` is
 * the state the dialog was opened on, sent as If-Match: when another owner designated someone
 * meanwhile the API answers 412 instead of quietly replacing them (FR-QA5-167).
 */
export function designateCertInContact(
  api: ApiClient,
  { version, ...body }: z.output<typeof contactDialogSchema>,
): Promise<ContactState> {
  return unwrap(
    api.PUT("/api/v1/platform/settings/cert-in-contact", {
      params: { header: { "If-Match": `"${version}"` } },
      body,
    }),
  );
}

/** A drill incident's report: steps, targets and whether it passed. */
export function fetchDrillReport(api: ApiClient, incidentId: string): Promise<DrillReport> {
  return unwrap(
    api.GET("/api/v1/platform/incidents/{incident_id}/drill-report", {
      params: { path: { incident_id: incidentId } },
    }),
  );
}

/** Record a hand-kept drill step; answers the updated report. */
export function recordDrillStep(
  api: ApiClient,
  incidentId: string,
  body: z.output<typeof drillStepSchema>,
): Promise<DrillReport> {
  return unwrap(
    api.POST("/api/v1/platform/incidents/{incident_id}/drill-steps", {
      params: { path: { incident_id: incidentId } },
      body,
    }),
  );
}
