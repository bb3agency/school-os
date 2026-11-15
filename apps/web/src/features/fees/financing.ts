"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";

/**
 * Fee financing partners (ADR-0063; FR-FEE-160..179). A partner (Jodo, GrayQuest, LEO1, ...)
 * pays the school upfront and the parent repays the partner in EMIs. SchoolOS only records the
 * partner's settlement as a receipt; the partner's fee or subvention is the school's financing
 * cost, never a concession. SchoolOS never lends, never holds money and sends the partner nothing.
 */

type Schemas = components["schemas"];

export type FinancingSettings = Schemas["FinancingSettingsOut"];
export type Partner = Schemas["PartnerOut"];
export type FinancedPayment = Schemas["FinancedPaymentOut"];
export type SettlementImport = Schemas["SettlementImportOut"];
export type SettlementDetail = Schemas["SettlementImportDetailOut"];
export type SettlementLine = Schemas["SettlementLineOut"];
export type SettlementReview = Schemas["SettlementReviewOut"];
export type FinancingReport = Schemas["FinancingReportOut"];

export const FINANCING_READERS = ["fee.collect", "fee.manage", "fee.reconcile", "finance.read"];
export const FINANCING_REPORT_READERS = ["finance.read", "fee.reconcile", "fee.manage"];
export const SETTLEMENT_MAX_BYTES = 2 * 1024 * 1024;
export const IGNORE_REASONS = ["not_a_fee", "paid_otherwise", "partner_error", "other"] as const;
export const WITHDRAW_REASONS = [
  "loan_not_approved",
  "parent_paid_otherwise",
  "entered_by_mistake",
] as const;

export const FINANCING_KEYS = {
  all: ["staff", "fees", "financing"] as const,
  settings: ["staff", "fees", "financing", "settings"] as const,
  partners: ["staff", "fees", "financing", "partners"] as const,
  account: (accountId: string) => ["staff", "fees", "financing", "account", accountId] as const,
  financed: (status: string) => ["staff", "fees", "financing", "financed", status] as const,
  review: ["staff", "fees", "financing", "review"] as const,
  imports: ["staff", "fees", "financing", "imports"] as const,
  report: ["staff", "fees", "financing", "report"] as const,
} as const;

export function useFinancingSettings(enabled = true): Loadable<FinancingSettings> {
  const api = useBffClient("staff");
  return useApiQuery(
    FINANCING_KEYS.settings,
    () => unwrap(api.GET("/api/v1/fees/financing/settings")),
    { enabled },
  );
}

export function usePartners(enabled = true): Loadable<Partner[]> {
  const api = useBffClient("staff");
  return useApiQuery(
    FINANCING_KEYS.partners,
    () => unwrap(api.GET("/api/v1/fees/financing/partners")),
    { enabled },
  );
}

export function useAccountFinanced(accountId: string, enabled = true): Loadable<FinancedPayment[]> {
  const api = useBffClient("staff");
  return useApiQuery(
    FINANCING_KEYS.account(accountId),
    () =>
      unwrap(
        api.GET("/api/v1/fees/accounts/{account_id}/financed-payments", {
          params: { path: { account_id: accountId } },
        }),
      ),
    { enabled },
  );
}

export function useFinanced(
  status: "awaiting" | "settled" | "withdrawn" | "",
  enabled = true,
): Loadable<FinancedPayment[]> {
  const api = useBffClient("staff");
  return useApiQuery(
    FINANCING_KEYS.financed(status),
    () =>
      unwrap(
        api.GET("/api/v1/fees/financed-payments", {
          params: { query: status ? { status, limit: 200 } : { limit: 200 } },
        }),
      ),
    { enabled },
  );
}

export function useReview(enabled = true): Loadable<SettlementReview> {
  const api = useBffClient("staff");
  return useApiQuery(
    FINANCING_KEYS.review,
    () => unwrap(api.GET("/api/v1/fees/financing/review")),
    { enabled },
  );
}

export function useImports(enabled = true): Loadable<SettlementImport[]> {
  const api = useBffClient("staff");
  return useApiQuery(
    FINANCING_KEYS.imports,
    () =>
      unwrap(api.GET("/api/v1/fees/financing/settlements", { params: { query: { limit: 25 } } })),
    { enabled },
  );
}

export function useFinancingReport(enabled = true): Loadable<FinancingReport> {
  const api = useBffClient("staff");
  return useApiQuery(
    FINANCING_KEYS.report,
    () => unwrap(api.GET("/api/v1/fees/reports/financing")),
    { enabled },
  );
}

export function putSettings(
  api: ApiClient,
  enabled: boolean,
  version: number,
): Promise<FinancingSettings> {
  return unwrap(
    api.PUT("/api/v1/fees/financing/settings", {
      body: { enabled },
      headers: version > 0 ? { "If-Match": `W/"${version}"` } : {},
    }),
  );
}

export function addPartner(
  api: ApiClient,
  body: {
    partner_key: string;
    display_name?: string | null;
    settlement_account_ref?: string | null;
  },
): Promise<Partner> {
  return unwrap(api.POST("/api/v1/fees/financing/partners", { body }));
}

export function updatePartner(
  api: ApiClient,
  partner: Partner,
  body: Schemas["PartnerPatch"],
): Promise<Partner> {
  return unwrap(
    api.PATCH("/api/v1/fees/financing/partners/{partner_id}", {
      params: { path: { partner_id: partner.id } },
      body,
      headers: { "If-Match": `W/"${partner.version}"` },
    }),
  );
}

export function recordFinanced(
  api: ApiClient,
  accountId: string,
  body: Schemas["FinancedPaymentIn"],
): Promise<FinancedPayment> {
  return unwrap(
    api.POST("/api/v1/fees/accounts/{account_id}/financed-payments", {
      params: { path: { account_id: accountId } },
      body,
    }),
  );
}

export function withdrawFinanced(
  api: ApiClient,
  id: string,
  reasonCode: (typeof WITHDRAW_REASONS)[number],
): Promise<FinancedPayment> {
  return unwrap(
    api.POST("/api/v1/fees/financed-payments/{financed_payment_id}/withdraw", {
      params: { path: { financed_payment_id: id } },
      body: { reason_code: reasonCode },
    }),
  );
}

export function settleFinanced(
  api: ApiClient,
  id: string,
  body: Schemas["ManualSettlementIn"],
): Promise<FinancedPayment> {
  return unwrap(
    api.POST("/api/v1/fees/financed-payments/{financed_payment_id}/settlement", {
      params: { path: { financed_payment_id: id } },
      body,
    }),
  );
}

export function clawback(
  api: ApiClient,
  id: string,
  reason: string,
): Promise<Schemas["CancellationOut"]> {
  return unwrap(
    api.POST("/api/v1/fees/financed-payments/{financed_payment_id}/clawback", {
      params: { path: { financed_payment_id: id } },
      body: { reason },
    }),
  );
}

export function importSettlements(
  api: ApiClient,
  partnerId: string,
  documentId: string,
): Promise<SettlementDetail> {
  return unwrap(
    api.POST("/api/v1/fees/financing/settlements", {
      body: { partner_id: partnerId, document_id: documentId },
    }),
  );
}

export function matchLine(
  api: ApiClient,
  lineId: string,
  financedPaymentId: string,
): Promise<SettlementLine> {
  return unwrap(
    api.POST("/api/v1/fees/financing/settlement-lines/{settlement_line_id}/match", {
      params: { path: { settlement_line_id: lineId } },
      body: { financed_payment_id: financedPaymentId },
    }),
  );
}

export function ignoreLine(
  api: ApiClient,
  lineId: string,
  reason: (typeof IGNORE_REASONS)[number],
): Promise<SettlementLine> {
  return unwrap(
    api.POST("/api/v1/fees/financing/settlement-lines/{settlement_line_id}/ignore", {
      params: { path: { settlement_line_id: lineId } },
      body: { reason },
    }),
  );
}

/** The financed lines a clerk may tick on an account: due now and collectable. */
export function financeableLines<T extends { due: string; collectable: boolean }>(
  lines: readonly T[],
): T[] {
  return lines.filter((l) => l.collectable && Number(l.due) > 0);
}
