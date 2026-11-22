"use client";

import type { ApiClient, components, Deployment } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";
import { PK } from "../data";

/**
 * One deployment in the operator console (wave F14; FR-PLT-115..117; docs/16 §5.12): health,
 * versions, heartbeat key ids and, for a dedicated host, its WhatsApp relay. Control-plane data
 * only (ids, host names, versions, times, counts and a key fingerprint); never school data.
 */

/** Both reads need the fleet viewer permission (the API's `require_platform`). */
export const FLEET_READ = "platform.fleet.read";

export type RelayRouteDetail = components["schemas"]["RelayRouteOut"];

/** Under `PK.deployments`, so the fleet actions' invalidation refreshes the page too. */
export const DEPLOYMENT_KEYS = {
  detail: (id: string) => [...PK.deployments, "detail", id] as const,
  relay: (id: string) => ["operator", "whatsapp-relay", "deployment", id] as const,
};

/** `GET /platform/deployments/{id}` (`platform.fleet.read`; FR-PLT-115). */
export function fetchDeployment(api: ApiClient, deploymentId: string): Promise<Deployment> {
  return unwrap(
    api.GET("/api/v1/platform/deployments/{deployment_id}", {
      params: { path: { deployment_id: deploymentId } },
    }),
  );
}

/** `GET /platform/deployments/{id}/whatsapp-relay` (`platform.fleet.read`; FR-PLT-116). */
export function fetchDeploymentRelay(
  api: ApiClient,
  deploymentId: string,
): Promise<RelayRouteDetail> {
  return unwrap(
    api.GET("/api/v1/platform/deployments/{deployment_id}/whatsapp-relay", {
      params: { path: { deployment_id: deploymentId } },
    }),
  );
}
