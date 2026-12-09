/**
 * Canned operator reads for the Drills and Incidents screens (T1, lead decision D100;
 * FR-PLT-090..105, FR-PLT-113..114): the stand-in's platform owner holds `platform.drills.read`
 * and `platform.incidents.read`, so the operator console sweeps (a11y-all, responsive) open
 * both screens with data. One restore drill (with its detail), no CERT-In contact yet, and the
 * incident reads of r3-api.ts; since F14 also the fleet list with one dedicated deployment, its
 * page and its WhatsApp relay (FR-PLT-115..117; `platform.fleet.read`); since F15 the
 * subscriptions list with one subscription and one platform job (FR-PLT-118..121). GET only,
 * stateless. Control-plane data only (labels, times, check codes); synthetic.
 */
import type { components } from "@schoolos/api-client";
import { incidentReadAnswer } from "./r3-api";

type Schemas = components["schemas"];

/** The stand-in operator (stand-in.ts /platform/me operator_id). */
const OP_ID = "0192f3a4-0000-7000-8000-0000000000f1";

export const OPS_IDS = {
  restoreDrill: "0192f3a4-0000-7000-8000-0000000d7001",
  // F14 (FR-PLT-115..117): one dedicated deployment with its WhatsApp relay.
  deployment: "0192f3a4-0000-7000-8000-0000000de701",
  // F15 (FR-PLT-118..121): one subscription and one platform job, each with its page.
  subscription: "0192f3a4-0000-7000-8000-0000000005f1",
  job: "0192f3a4-0000-7000-8000-0000000006f1",
} as const;

/** A degraded dedicated deployment mid key rotation, one version behind its target. */
export const DEPLOYMENT = {
  id: OPS_IDS.deployment,
  tenant_id: "0192f3a4-0000-7000-8000-000000000001",
  tenant_code: "synthetic-ded",
  school_name: "Synthetic Dedicated High School",
  mode: "dedicated",
  region: "ap-south-1",
  backup_region: "ap-south-2",
  host_ref: "i-0abc1234def567890",
  hostname: "synthetic-ded.schoolos.example",
  custom_domain: null,
  tenant_status: "active",
  status: "degraded",
  app_version: "2026.11.1",
  target_version: "2026.11.2",
  last_heartbeat_at: "2026-11-22T04:30:00Z",
  heartbeat_key_id: "hbk_synthetic_current",
  heartbeat_next_key_id: "hbk_synthetic_next",
  version: 3,
} satisfies Schemas["DeploymentOut"];

/** Its relay: on, the host pulling, three sealed deliveries waiting (counts only). */
export const DEPLOYMENT_RELAY = {
  deployment_id: OPS_IDS.deployment,
  tenant_id: DEPLOYMENT.tenant_id,
  enabled: true,
  waba_id: "104857600123",
  callback_url: "/api/v1/webhooks/whatsapp-relay/syntheticroutekey0000000",
  host_key_fingerprint: "SHA256:synthetic-host-key",
  host_key_registered_at: "2026-11-20T05:00:00Z",
  last_pull_at: "2026-11-22T04:29:00Z",
  pending: 3,
  oldest_pending_at: "2026-11-22T04:28:00Z",
  server_enabled: true,
  stale: false,
} satisfies Schemas["RelayRouteOut"];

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

/** The stand-in school's subscription: past due, in its grace period, with a negotiated price. */
export const SUBSCRIPTION = {
  id: OPS_IDS.subscription,
  tenant_id: "0192f3a4-0000-7000-8000-000000000001",
  billing_account_id: "0192f3a4-0000-7000-8000-0000000005f2",
  plan_id: "0192f3a4-0000-7000-8000-00000000a001",
  pending_plan_id: null,
  status: "past_due",
  trial_ends_at: null,
  current_period_start: "2026-11-01",
  current_period_end: "2026-11-30",
  price_override_inr: "3999.00",
  override_reason: "Pilot price agreed for the first year",
  past_due_since: "2026-11-10",
  grace_ends_on: "2026-11-25",
  cancel_at_period_end: false,
  cancelled_at: null,
  ai_bundle_id: null,
  ai_bundle_from: null,
  version: 4,
} satisfies Schemas["SubscriptionOut"];

/** A finished invoice run started by the stand-in operator (counts only). */
export const JOB = {
  id: OPS_IDS.job,
  task_name: "billing.generate_invoices",
  idempotency_key: "invoices.generate:2026-11",
  status: "succeeded",
  progress: { due: 12, generated: 12, failed: 0 },
  error: null,
  started_at: "2026-11-01T00:30:00Z",
  finished_at: "2026-11-01T00:31:10Z",
} satisfies Schemas["JobOut"];

const notFound: [number, unknown] = [
  404,
  { type: "about:blank", title: "Not found", status: 404, code: "not_found" },
];

export function opsAnswer(method: string, path: string): [number, unknown] | undefined {
  if (method !== "GET") return undefined;
  if (path === "/api/v1/platform/settings/cert-in-contact")
    return [200, { current: null, version: 0 } satisfies Schemas["CertInContactStateOut"]];
  if (path === "/api/v1/platform/restore-drills")
    return [200, { data: [RESTORE_DRILL], next_cursor: null }];
  if (path.startsWith("/api/v1/platform/restore-drills/"))
    return path.endsWith(`/${OPS_IDS.restoreDrill}`) ? [200, RESTORE_DRILL] : notFound;
  // F14 (FR-PLT-115..117): the fleet list, one deployment and its relay.
  if (path === "/api/v1/platform/deployments")
    return [200, { data: [DEPLOYMENT], next_cursor: null }];
  // A plain list in the API (FleetVersionOut[]), not a page.
  if (path === "/api/v1/platform/fleet/versions")
    return [200, [{ version: DEPLOYMENT.app_version, deployments: 1 }]];
  if (path === `/api/v1/platform/deployments/${OPS_IDS.deployment}`) return [200, DEPLOYMENT];
  if (path === `/api/v1/platform/deployments/${OPS_IDS.deployment}/whatsapp-relay`)
    return [200, DEPLOYMENT_RELAY];
  if (path.startsWith("/api/v1/platform/deployments/")) return notFound;
  // F15 (FR-PLT-118..121): the subscriptions list, one subscription and one job.
  if (path === "/api/v1/platform/subscriptions")
    return [200, { data: [SUBSCRIPTION], next_cursor: null }];
  if (path === `/api/v1/platform/subscriptions/${OPS_IDS.subscription}`) return [200, SUBSCRIPTION];
  if (path === `/api/v1/platform/jobs/${OPS_IDS.job}`) return [200, JOB];
  if (path.startsWith("/api/v1/platform/jobs/")) return notFound;
  return incidentReadAnswer(method, path);
}
