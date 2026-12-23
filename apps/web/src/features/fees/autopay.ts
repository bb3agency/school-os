"use client";

import type { components } from "@schoolos/api-client";
import { usePagedList } from "@/features/students/paging";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";

/**
 * UPI Autopay (ADR-0064; FR-FEE-180..199): recurring e-mandates for monthly fee instalments on
 * the school's own payment provider account. SchoolOS never holds money and stores no UPI ID:
 * these screens show statuses, amounts and dates only. The parent starts or stops the mandate
 * on the Autopay parent page (`/p/view`, kind `parent_autopay`).
 */

type S = components["schemas"];
export type AutopaySettings = S["AutopaySettingsOut"];
export type AutopayPlan = S["AutopayPlanOut"];
export type AutopayMandate = S["AutopayMandateOut"];
export type AutopayMandateDetail = S["AutopayMandateDetailOut"];
export type AutopayAccount = S["AutopayAccountOut"];
export type AutopayInvite = S["AutopayInviteOut"];
export type MandateStatus = AutopayMandate["status"];
export type CancelReason = S["AutopayCancelIn"]["reason"];

export const AUTOPAY_READERS = ["fee.collect", "fee.manage", "finance.read"] as const;
export const CANCEL_REASONS: readonly CancelReason[] = [
  "parent_request",
  "left_school",
  "fee_change",
  "other",
];

export const AUTOPAY_KEYS = {
  all: ["staff", "fees", "autopay"] as const,
  settings: ["staff", "fees", "autopay", "settings"] as const,
  mandates: (status: string) => ["staff", "fees", "autopay", "mandates", status] as const,
  account: (id: string) => ["staff", "fees", "autopay", "account", id] as const,
} as const;

export function useAutopaySettings(enabled = true): Loadable<AutopaySettings> {
  const api = useBffClient("staff");
  return useApiQuery(
    AUTOPAY_KEYS.settings,
    () => unwrap(api.GET("/api/v1/fees/autopay/settings")),
    { enabled },
  );
}

/** The API's largest page of mandates (fees/autopay.yaml); the rest are behind "Next page". */
export const MANDATE_PAGE_SIZE = 200;

export function useAutopayMandates(status: MandateStatus | "all", enabled = true) {
  const api = useBffClient("staff");
  return usePagedList<AutopayMandate>(
    AUTOPAY_KEYS.mandates(status),
    async (cursor) => {
      const page = await unwrap(
        api.GET("/api/v1/fees/autopay/mandates", {
          params: {
            query: {
              limit: MANDATE_PAGE_SIZE,
              ...(status === "all" ? {} : { status: [status] }),
              ...(cursor ? { cursor } : {}),
            },
          },
        }),
      );
      return { data: page.items, next_cursor: page.next_cursor };
    },
    { enabled },
  );
}

export function useAccountAutopay(accountId: string, enabled = true): Loadable<AutopayAccount> {
  const api = useBffClient("staff");
  return useApiQuery(
    AUTOPAY_KEYS.account(accountId),
    () =>
      unwrap(
        api.GET("/api/v1/fees/accounts/{account_id}/autopay", {
          params: { path: { account_id: accountId } },
        }),
      ),
    { enabled },
  );
}

/** Status pills: the state always has text; colour only repeats it. */
export const STATUS_PILL: Record<
  MandateStatus,
  "progress" | "done" | "review" | "tag" | "negative"
> = {
  created: "progress",
  active: "done",
  paused: "review",
  cancelled: "tag",
  rejected: "negative",
  expired: "tag",
};

/** Which office actions a mandate offers (pause/resume only for the school's own pause). */
export function officeActions(m: AutopayMandate): {
  pause: boolean;
  resume: boolean;
  cancel: boolean;
} {
  const live = m.status === "created" || m.status === "active" || m.status === "paused";
  return {
    pause: m.status === "active",
    resume: m.status === "paused" && m.pause_source === "school",
    cancel: live,
  };
}
