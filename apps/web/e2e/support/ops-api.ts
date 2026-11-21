/**
 * Canned operator reads for the Drills and Incidents screens (T1, lead decision D100;
 * FR-PLT-090..105, FR-PLT-113..114): the stand-in's platform owner holds `platform.drills.read`
 * and `platform.incidents.read`, so the operator console sweeps (a11y-all, responsive) open
 * both screens with data. One restore drill (with its detail), no CERT-In contact yet, and the
 * incident reads of r3-api.ts. GET only, stateless. Control-plane data only (labels, times,
 * check codes); synthetic.
 */
import type { components } from "@schoolos/api-client";
import { incidentReadAnswer } from "./r3-api";

type Schemas = components["schemas"];

/** The stand-in operator (stand-in.ts /platform/me operator_id). */
const OP_ID = "0192f3a4-0000-7000-8000-0000000000f1";

export const OPS_IDS = {
  restoreDrill: "0192f3a4-0000-7000-8000-0000000d7001",
} as const;

/** A failed staging restore drill: RPO met, RTO missed, app health skipped. */
export const RESTORE_DRILL = {
  id: OPS_IDS.restoreDrill,
  environment: "staging",
  host_label: null,
  backup_point_at: "2026-11-10T04:50:00Z",
  failure_at: "2026-11-10T04:55:00Z",
  restore_started_at: "2026-11-10T05:00:00Z",
  restore_finished_at: "2026-11-10T09:30:00Z",
  checks: {
    alembic_revision: "pass",
    row_counts: "pass",
    rls_forced: "pass",
    no_bypassrls: "pass",
    audit_chains: "pass",
    tenant_isolation: "pass",
    app_health: "skipped",
  },
  result: "failed",
  rpo_minutes: 5,
  rto_minutes: 275,
  rpo_target_minutes: 15,
  rto_target_minutes: 240,
  rpo_met: true,
  rto_met: false,
  recorded_by: OP_ID,
  created_at: "2026-11-10T10:00:00Z",
} satisfies Schemas["RestoreDrillOut"];

const notFound: [number, unknown] = [
  404,
  { type: "about:blank", title: "Not found", status: 404, code: "not_found" },
];

export function opsAnswer(method: string, path: string): [number, unknown] | undefined {
  if (method !== "GET") return undefined;
  if (path === "/api/v1/platform/settings/cert-in-contact")
    return [200, { current: null } satisfies Schemas["CertInContactStateOut"]];
  if (path === "/api/v1/platform/restore-drills")
    return [200, { data: [RESTORE_DRILL], next_cursor: null }];
  if (path.startsWith("/api/v1/platform/restore-drills/"))
    return path.endsWith(`/${OPS_IDS.restoreDrill}`) ? [200, RESTORE_DRILL] : notFound;
  return incidentReadAnswer(method, path);
}
