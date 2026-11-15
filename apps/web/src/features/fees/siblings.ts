"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";

/**
 * Sibling concessions (FR-FEE-226..245). The school's rule SUGGESTS a concession for the second
 * and later child of a family (children who share a guardian, FM-07). Every suggestion becomes
 * an ordinary pending concession request that another person approves with step-up in Fee
 * approvals; ending one is an ordinary reversal request. Nothing is applied by itself.
 */

type Schemas = components["schemas"];

export type SiblingRule = Schemas["SiblingRuleOut"];
export type SiblingRuleIn = Schemas["SiblingRuleIn"];
export type SiblingTier = Schemas["SiblingTierIn"];
export type SiblingSuggestions = Schemas["SiblingSuggestionsOut"];
export type SiblingSuggestion = Schemas["SiblingSuggestion"];
export type SiblingEnd = Schemas["SiblingEndSuggestion"];
export type SiblingReport = Schemas["SiblingReportOut"];
export type SiblingRequestsOut = Schemas["SiblingRequestsOut"];
export type SiblingEndsOut = Schemas["SiblingEndsOut"];

export const RULE_READERS = [
  "fee.manage",
  "fee.concession.request",
  "fee.concession.approve",
  "finance.read",
];
export const SUGGESTION_READERS = [
  "fee.concession.request",
  "fee.concession.approve",
  "fee.manage",
];
export const REPORT_READERS = ["finance.read", "fee.manage"];
export const MAX_TIERS = 6;
export const POSITIONS = [2, 3, 4, 5, 6, 7, 8, 9, 10] as const;

export const SIBLING_KEYS = {
  all: ["staff", "fees", "siblings"] as const,
  rule: ["staff", "fees", "siblings", "rule"] as const,
  suggestions: ["staff", "fees", "siblings", "suggestions"] as const,
  report: ["staff", "fees", "siblings", "report"] as const,
} as const;

export function useSiblingRule(enabled = true): Loadable<SiblingRule> {
  const api = useBffClient("staff");
  return useApiQuery(SIBLING_KEYS.rule, () => unwrap(api.GET("/api/v1/fees/sibling-rule")), {
    enabled,
  });
}

export function useSiblingSuggestions(enabled = true): Loadable<SiblingSuggestions> {
  const api = useBffClient("staff");
  return useApiQuery(
    SIBLING_KEYS.suggestions,
    () => unwrap(api.GET("/api/v1/fees/sibling-concessions")),
    { enabled },
  );
}

export function useSiblingReport(enabled = true): Loadable<SiblingReport> {
  const api = useBffClient("staff");
  return useApiQuery(
    SIBLING_KEYS.report,
    () => unwrap(api.GET("/api/v1/fees/reports/sibling-concessions")),
    { enabled },
  );
}

export function saveSiblingRule(
  api: ApiClient,
  body: SiblingRuleIn,
  version: number | null,
): Promise<SiblingRule> {
  return unwrap(
    api.PUT("/api/v1/fees/sibling-rule", {
      body,
      ...(version !== null ? { headers: { "If-Match": `W/"${version}"` } } : {}),
    }),
  );
}

export function requestSiblingConcessions(
  api: ApiClient,
  academicYearId: string,
  accountIds: readonly string[],
  reason: string | null,
  key: string,
): Promise<SiblingRequestsOut> {
  return unwrap(
    api.POST("/api/v1/fees/sibling-concessions/requests", {
      body: { academic_year_id: academicYearId, account_ids: [...accountIds], reason },
      headers: { "Idempotency-Key": key },
    }),
  );
}

export function requestSiblingEnds(
  api: ApiClient,
  academicYearId: string,
  concessionIds: readonly string[],
  reason: string | null,
  key: string,
): Promise<SiblingEndsOut> {
  return unwrap(
    api.POST("/api/v1/fees/sibling-concessions/end-requests", {
      body: { academic_year_id: academicYearId, concession_ids: [...concessionIds], reason },
      headers: { "Idempotency-Key": key },
    }),
  );
}

/** The rule form's state (strings while typing; money stays exact strings). */
export interface RuleDraft {
  enabled: boolean;
  orderBy: "date_of_birth" | "admission_date";
  headIds: string[];
  tiers: { fromPosition: number; basis: "percent" | "amount"; value: string }[];
  cap: string;
}

export function draftOf(rule: SiblingRule | Schemas["SiblingRuleExample"] | null): RuleDraft {
  if (!rule) {
    return {
      enabled: false,
      orderBy: "date_of_birth",
      headIds: [],
      tiers: [{ fromPosition: 2, basis: "percent", value: "" }],
      cap: "",
    };
  }
  return {
    enabled: "enabled" in rule ? rule.enabled : true,
    orderBy: rule.order_by ?? "date_of_birth",
    headIds: [...rule.head_ids],
    tiers:
      rule.tiers.length > 0
        ? rule.tiers.map((t) => ({
            fromPosition: t.from_position,
            basis: t.basis,
            value: t.value,
          }))
        : [{ fromPosition: 2, basis: "percent", value: "" }],
    cap: rule.cap ?? "",
  };
}

const MONEY = /^\d{1,12}(?:\.\d{1,2})?$/;

/**
 * Check the rule form; returns the field errors (message keys) and the body when valid. The
 * server checks again (heads, positions, percent ≤ 100).
 */
export function checkDraft(draft: RuleDraft): {
  errors: Record<string, string>;
  body: SiblingRuleIn | null;
} {
  const errors: Record<string, string> = {};
  if (draft.headIds.length === 0) errors.heads = "headsMissing";
  const seen = new Set<number>();
  draft.tiers.forEach((tier, i) => {
    const value = tier.value.trim();
    if (!MONEY.test(value) || Number(value) <= 0) errors[`tier${i}`] = "valueInvalid";
    else if (tier.basis === "percent" && Number(value) > 100) errors[`tier${i}`] = "percentAbove";
    if (seen.has(tier.fromPosition)) errors[`tier${i}`] = "positionRepeated";
    seen.add(tier.fromPosition);
  });
  const cap = draft.cap.trim();
  if (cap && (!MONEY.test(cap) || Number(cap) <= 0)) errors.cap = "valueInvalid";
  if (Object.keys(errors).length > 0) return { errors, body: null };
  return {
    errors,
    body: {
      enabled: draft.enabled,
      order_by: draft.orderBy,
      head_ids: draft.headIds,
      tiers: draft.tiers.map((t) => ({
        from_position: t.fromPosition,
        basis: t.basis,
        value: t.value.trim(),
      })),
      cap: cap || null,
    },
  };
}

/** Rows a person may still turn into requests (the server recomputes each one). */
export function requestable(rows: readonly SiblingSuggestion[]): string[] {
  return rows.filter((r) => r.status === "suggested").map((r) => r.account_id);
}

export function endable(rows: readonly SiblingEnd[]): string[] {
  return rows.filter((r) => r.status === "suggested").map((r) => r.concession_id);
}
