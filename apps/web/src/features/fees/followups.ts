"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";

/**
 * Fee follow-up log (FM-09; ADR-0073; FR-FEE-246..265). What the office did about a fee
 * account's dues, as codes and a short note: a call, a visit, a promise to pay by a date and a
 * pause of fee reminders until a date. Append-only: a correction is a new entry naming the one
 * it replaces. Only for collecting the school's own fees: never a public list, never naming a
 * child in class, never withholding a TC, an exam or results (D16).
 */

type Schemas = components["schemas"];

export type FollowupLog = Schemas["FeeFollowupLogOut"];
export type FollowupEntry = Schemas["FeeFollowupEntryOut"];
export type FollowupInput = Schemas["FeeFollowupIn"];
export type FollowupAction = FollowupInput["action"];
export type FollowupOutcome = NonNullable<FollowupInput["outcome"]>;
export type PauseReason = NonNullable<FollowupInput["pause_reason"]>;
export type Promises = Schemas["FeePromisesOut"];
export type PromiseRow = Schemas["FeePromiseRow"];
export type PromiseFilter = "open" | "due" | "broken" | "kept";
export type FollowupCounts = Schemas["FeeFollowupCounts"];

export const FOLLOWUP_READ = "finance.read";
export const FOLLOWUP_RECORD = "fee.followup.record";

export const ACTIONS: readonly FollowupAction[] = [
  "call_made",
  "call_no_answer",
  "spoke_to_guardian",
  "visited_office",
  "record_only",
];
export const OUTCOMES: readonly FollowupOutcome[] = [
  "promised_to_pay",
  "hardship",
  "disputes_amount",
  "call_back_later",
  "wrong_number",
  "paid_elsewhere",
  "other",
];
export const PAUSE_REASONS: readonly PauseReason[] = [
  "promise_agreed",
  "hardship",
  "dispute_under_review",
  "management_instruction",
  "family_emergency",
];
export const PROMISE_FILTERS: readonly PromiseFilter[] = ["open", "due", "broken", "kept"];
export const NOTE_MAX = 200;
export const MAX_PAUSE_DAYS = 60;
export const MAX_PROMISE_DAYS = 120;
export const MAX_BACKDATE_DAYS = 14;

export const FOLLOWUP_KEYS = {
  all: ["staff", "fees", "followups"] as const,
  account: (accountId: string) => ["staff", "fees", "followups", "account", accountId] as const,
  promises: (status: PromiseFilter) => ["staff", "fees", "followups", "promises", status] as const,
} as const;

export function useFollowupLog(accountId: string, enabled = true): Loadable<FollowupLog> {
  const api = useBffClient("staff");
  return useApiQuery(
    FOLLOWUP_KEYS.account(accountId),
    () =>
      unwrap(
        api.GET("/api/v1/fees/accounts/{account_id}/followups", {
          params: { path: { account_id: accountId } },
        }),
      ),
    { enabled: enabled && accountId !== "" },
  );
}

export function usePromises(status: PromiseFilter, enabled = true): Loadable<Promises> {
  const api = useBffClient("staff");
  return useApiQuery(
    FOLLOWUP_KEYS.promises(status),
    () => unwrap(api.GET("/api/v1/fees/followups/promises", { params: { query: { status } } })),
    { enabled },
  );
}

export function recordFollowup(
  api: ApiClient,
  accountId: string,
  body: FollowupInput,
  key: string,
): Promise<FollowupEntry> {
  return unwrap(
    api.POST("/api/v1/fees/accounts/{account_id}/followups", {
      params: { path: { account_id: accountId } },
      body,
      headers: { "Idempotency-Key": key },
    }),
  );
}

/** Today in India (the API's day), as `YYYY-MM-DD`. */
export function istDay(offsetDays = 0, now: Date = new Date()): string {
  const shifted = new Date(now.getTime() + offsetDays * 86_400_000);
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(shifted);
}

/** The body of the entry form: empty fields left out, codes only. */
export function followupBody(values: {
  action: string;
  outcome?: string | undefined;
  entry_on?: string | undefined;
  promised_by?: string | undefined;
  promised_amount?: string | undefined;
  pause_until?: string | undefined;
  pause_reason?: string | undefined;
  lift_pause?: boolean | undefined;
  corrects_id?: string | undefined;
  note?: string | undefined;
}): FollowupInput {
  const body: FollowupInput = { action: values.action as FollowupAction, lift_pause: false };
  if (values.entry_on) body.entry_on = values.entry_on;
  if (values.outcome) body.outcome = values.outcome as FollowupOutcome;
  if (values.outcome === "promised_to_pay" && values.promised_by) {
    body.promised_by = values.promised_by;
    if (values.promised_amount) body.promised_amount = values.promised_amount;
  }
  if (values.lift_pause) body.lift_pause = true;
  else if (values.pause_until && values.pause_reason) {
    body.pause_until = values.pause_until;
    body.pause_reason = values.pause_reason as PauseReason;
  }
  if (values.corrects_id) body.corrects_id = values.corrects_id;
  const note = values.note?.trim();
  if (note) body.note = note;
  return body;
}
