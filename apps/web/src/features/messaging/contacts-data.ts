"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";
import { ifMatch, type Category } from "./data";

/**
 * FP-06 contact update requests (FR-MSG-076..085; ADR-0043 amendment of 2026-11-15): pending
 * number changes to approve or reject, the "numbers to check" list and the change-of-number
 * slip. Numbers appear only as their last four digits; a number changes only when a person
 * approves it.
 */

type S = components["schemas"];
export type ContactChange = S["ContactChangeOut"];
export type ContactChangePage = S["ContactChangePage"];
export type NumberToCheck = S["NumberToCheckOut"];
export type NumbersToCheck = S["NumbersToCheckOut"];
export type RejectReason = S["ContactChangeRejectIn"]["reason"];
export const REJECT_REASONS: readonly RejectReason[] = [
  "not_the_parent",
  "number_not_confirmed",
  "duplicate",
  "other",
];

export const CONTACT_KEYS = {
  pending: ["staff", "messaging", "contact-changes", "pending"] as const,
  check: ["staff", "messaging", "numbers-to-check"] as const,
};

export function usePendingChanges(enabled = true): Loadable<ContactChangePage> {
  const api = useBffClient("staff");
  return useApiQuery(
    CONTACT_KEYS.pending,
    () =>
      unwrap(
        api.GET("/api/v1/messaging/contact-changes", {
          params: { query: { status: "pending", limit: 200 } },
        }),
      ),
    { enabled },
  );
}

export function useNumbersToCheck(enabled = true): Loadable<NumbersToCheck> {
  const api = useBffClient("staff");
  return useApiQuery(
    CONTACT_KEYS.check,
    () => unwrap(api.GET("/api/v1/messaging/numbers-to-check")),
    { enabled },
  );
}

export function approveChange(api: ApiClient, change: ContactChange): Promise<ContactChange> {
  return unwrap(
    api.POST("/api/v1/messaging/contact-changes/{change_id}:approve", {
      params: { path: { change_id: change.id } },
      headers: { "If-Match": ifMatch(change.version) },
    }),
  );
}

export function rejectChange(
  api: ApiClient,
  change: ContactChange,
  reason: RejectReason,
): Promise<ContactChange> {
  return unwrap(
    api.POST("/api/v1/messaging/contact-changes/{change_id}:reject", {
      params: { path: { change_id: change.id } },
      headers: { "If-Match": ifMatch(change.version) },
      body: { reason },
    }),
  );
}

/** Print view of a change-of-number slip for one guardian (ids and categories only). */
export function contactSlipHref(
  guardianId: string,
  categories: readonly Category[] = ["notices", "attendance", "fees"],
): string {
  const query = categories.map((c) => `categories=${encodeURIComponent(c)}`).join("&");
  return `/bff/api/v1/guardians/${encodeURIComponent(guardianId)}/contact-change-slip?${query}`;
}
