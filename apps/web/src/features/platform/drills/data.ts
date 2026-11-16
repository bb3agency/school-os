"use client";

import { useLocale } from "next-intl";
import { useMemo } from "react";
import * as z from "@/lib/zod";
import { createBffFetch } from "@/lib/bff/fetch";
import { unwrap } from "@/lib/bff/query";
import { localDateTimeToUtc } from "@/lib/validation";

/**
 * Incident drills, the CERT-In point of contact and restore drills (F11-E; FR-PLT-090..105;
 * docs/10 §9.2, docs/runbooks/drills.md). Control-plane data only: step codes, times, a name and
 * a role, host labels and check codes; never school data.
 *
 * The routes are new in this wave and not in the generated client yet, so this module calls the
 * BFF with the same fetch wrapper the typed client uses and checks each answer with the local
 * zod schemas below. Lead follow-up: after `make openapi`, switch these calls to
 * `api.GET/POST/PUT` and the types to `components["schemas"][...]` (DrillStepIn,
 * IncidentDrillReportOut, CertInContactIn, CertInContactStateOut, RestoreDrillIn,
 * RestoreDrillOut), and read `is_drill` from `IncidentOut` directly.
 */

export const DRILLS_READ = "platform.drills.read";
export const DRILLS_MANAGE = "platform.drills.manage";
export const CERT_IN_CONTACT = "platform.incidents.contact";

export const DRILL_KEYS = {
  all: ["operator", "drills"] as const,
  restore: ["operator", "drills", "restore"] as const,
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

// --- answers ---------------------------------------------------------------------------------

const drillStep = z.object({
  step: z.string(),
  at: z.string(),
  source: z.enum(["auto", "operator"]),
  recorded_by: z.string().nullable(),
  minutes_from_t0: z.number(),
});

const drillTarget = z.object({
  step: z.string(),
  from_clock: z.enum(["t0", "confirmed"]),
  target_minutes: z.number(),
  due_at: z.string().nullable(),
  achieved_minutes: z.number().nullable(),
  met: z.boolean().nullable(),
});

export const drillReport = z.object({
  incident_id: z.string(),
  status: z.string(),
  severity: z.string(),
  opened_at: z.string(),
  confirmed_at: z.string().nullable(),
  cert_in_due_at: z.string(),
  cert_in_reported_at: z.string().nullable(),
  cert_in_contact_designated: z.boolean(),
  steps: z.array(drillStep),
  targets: z.array(drillTarget),
  targets_met: z.number(),
  targets_total: z.number(),
  passed: z.boolean(),
});
export type DrillReport = z.infer<typeof drillReport>;
export type DrillTarget = z.infer<typeof drillTarget>;

export const contactState = z.object({
  current: z
    .object({
      id: z.string(),
      name: z.string(),
      role_title: z.string(),
      designated_by: z.string(),
      designated_at: z.string(),
    })
    .nullable(),
});
export type ContactState = z.infer<typeof contactState>;

export const restoreDrill = z.object({
  id: z.string(),
  environment: z.enum(ENVIRONMENTS),
  host_label: z.string().nullable(),
  backup_point_at: z.string(),
  failure_at: z.string(),
  restore_started_at: z.string(),
  restore_finished_at: z.string(),
  checks: z.record(z.string(), z.enum(CHECK_RESULTS)),
  result: z.enum(RESULTS),
  rpo_minutes: z.number(),
  rto_minutes: z.number(),
  rpo_target_minutes: z.number(),
  rto_target_minutes: z.number(),
  rpo_met: z.boolean(),
  rto_met: z.boolean(),
  recorded_by: z.string(),
  created_at: z.string().nullable(),
});
export type RestoreDrill = z.infer<typeof restoreDrill>;

export const restoreDrillPage = z.object({
  data: z.array(restoreDrill),
  next_cursor: z.string().nullable().optional(),
});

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

// --- calls -----------------------------------------------------------------------------------

type Method = "GET" | "POST" | "PUT";

export type DrillsCall = <T>(
  method: Method,
  path: string,
  schema: z.ZodType<T>,
  options?: { body?: unknown; headers?: Record<string, string> },
) => Promise<T>;

function bffBase(): string {
  return typeof window === "undefined" ? "http://localhost/bff" : `${window.location.origin}/bff`;
}

/**
 * Call a drill route through the operator BFF (CSRF, step-up and sign-in redirects as the typed
 * client) and check the answer with `schema`; a problem answer throws the usual `ApiError`.
 */
export function useDrillsCall(): DrillsCall {
  const locale = useLocale();
  const send = useMemo(() => createBffFetch({ kind: "operator", locale }), [locale]);
  return useMemo<DrillsCall>(
    () =>
      async (method, path, schema, options = {}) =>
        unwrap(
          (async () => {
            const headers = new Headers({ Accept: "application/json", ...options.headers });
            if (options.body !== undefined) headers.set("Content-Type", "application/json");
            const response = await send(
              new Request(`${bffBase()}/api/v1/platform${path}`, {
                method,
                headers,
                ...(options.body !== undefined ? { body: JSON.stringify(options.body) } : {}),
              }),
            );
            const json: unknown = await response
              .clone()
              .json()
              .catch(() => undefined);
            if (!response.ok) return { error: json ?? {}, response };
            return { data: schema.parse(json), response };
          })(),
        ),
    [send],
  );
}
