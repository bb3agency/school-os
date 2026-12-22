import * as z from "@/lib/zod";
import { localDateTimeToUtc, requiredInt } from "@/lib/validation";
import { MANUAL_STEPS, RESTORE_CHECKS, ENVIRONMENTS, CHECK_RESULTS, RESULTS } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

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
