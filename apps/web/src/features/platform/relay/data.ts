import type { WhatsAppRelayRoute } from "@schoolos/api-client";
import * as z from "@/lib/zod";

/**
 * The WhatsApp relay for dedicated schools in the operator console (ADR-0070, ADR-0072;
 * FR-DED-023..FR-DED-027). Control-plane data only: deployment and school ids, the school's
 * WhatsApp Business Account id, a key fingerprint, times and counts. The relay stores Meta's
 * deliveries sealed to the school's host; nothing here can open them.
 */
export type RelayRoute = WhatsAppRelayRoute;

export const RELAY_READ = "platform.fleet.read";
export const RELAY_MANAGE = "platform.fleet.manage";

export const RELAY_KEYS = {
  all: ["operator", "whatsapp-relay"] as const,
  list: ["operator", "whatsapp-relay", "list"] as const,
};

/** Meta's WhatsApp Business Account id: digits only (the API checks 5 to 32). */
export const WABA_PATTERN = /^[0-9]{5,32}$/;

export const activateSchema = z.object({
  waba_id: z
    .string()
    .trim()
    .refine((value) => WABA_PATTERN.test(value), { error: "invalidWabaId" }),
});

export type RelayState = "off" | "waiting" | "stale" | "on";

/**
 * What the operator needs to know first about one row: switched off; on but the host has not
 * registered its key (never pulled); on and the host stopped pulling; on and pulling.
 */
export function relayState(
  row: Pick<RelayRoute, "enabled" | "stale" | "last_pull_at">,
): RelayState {
  if (!row.enabled) return "off";
  if (row.stale) return "stale";
  if (!row.last_pull_at) return "waiting";
  return "on";
}
