"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";

/**
 * Sponsor and scheme payers (FM-11; FR-FEE-200..225). A sponsor (management scholarship,
 * trust, CSR, alumni) pays part or all of a student's fees. A sponsorship only says who pays a
 * line: its approved share leaves the family's dues; a sponsor payment is written as one
 * receipt per student account in the sponsor's name. The school is always the merchant.
 */

type Schemas = components["schemas"];

export type Sponsor = Schemas["SponsorOut"];
export type Sponsorship = Schemas["SponsorshipOut"];
export type SponsorPayment = Schemas["SponsorPaymentOut"];
export type SponsorStatement = Schemas["SponsorStatementOut"];
export type Utilisation = Schemas["UtilisationOut"];
export type SponsorType = Schemas["SponsorIn"]["sponsor_type"];
export type SponsorshipStatus = Sponsorship["status"];

export const SPONSOR_TYPES: readonly SponsorType[] = [
  "management_scholarship",
  "trust",
  "csr",
  "alumni",
  "other",
];
export const SPONSORSHIP_STATUSES: readonly SponsorshipStatus[] = [
  "pending",
  "approved",
  "ended",
  "rejected",
  "withdrawn",
];
export const SPONSOR_READERS = [
  "finance.read",
  "fee.manage",
  "fee.collect",
  "fee.concession.request",
  "fee.concession.approve",
];
export const STATEMENT_READERS = ["finance.read", "fee.manage"];
export const PAN_PATTERN = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
export const GSTIN_PATTERN = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

export const SPONSOR_KEYS = {
  all: ["staff", "fees", "sponsors"] as const,
  list: ["staff", "fees", "sponsors", "list"] as const,
  one: (id: string) => ["staff", "fees", "sponsors", "one", id] as const,
  sponsorships: (status: string, sponsorId: string) =>
    ["staff", "fees", "sponsors", "sponsorships", status, sponsorId] as const,
  account: (accountId: string) => ["staff", "fees", "sponsors", "account", accountId] as const,
  payments: (id: string) => ["staff", "fees", "sponsors", "payments", id] as const,
  statement: (id: string) => ["staff", "fees", "sponsors", "statement", id] as const,
  report: ["staff", "fees", "sponsors", "report"] as const,
} as const;

export function useSponsors(enabled = true): Loadable<Sponsor[]> {
  const api = useBffClient("staff");
  return useApiQuery(SPONSOR_KEYS.list, () => unwrap(api.GET("/api/v1/fees/sponsors")), {
    enabled,
  });
}

export function useSponsor(id: string, enabled = true): Loadable<Sponsor> {
  const api = useBffClient("staff");
  return useApiQuery(
    SPONSOR_KEYS.one(id),
    () =>
      unwrap(
        api.GET("/api/v1/fees/sponsors/{sponsor_id}", { params: { path: { sponsor_id: id } } }),
      ),
    { enabled },
  );
}

export function useSponsorships(
  status: SponsorshipStatus | "",
  sponsorId = "",
  enabled = true,
): Loadable<Sponsorship[]> {
  const api = useBffClient("staff");
  return useApiQuery(
    SPONSOR_KEYS.sponsorships(status, sponsorId),
    () =>
      unwrap(
        api.GET("/api/v1/fees/sponsorships", {
          params: {
            query: {
              ...(status ? { status } : {}),
              ...(sponsorId ? { sponsor_id: sponsorId } : {}),
            },
          },
        }),
      ),
    { enabled },
  );
}

export function useAccountSponsorships(accountId: string, enabled = true): Loadable<Sponsorship[]> {
  const api = useBffClient("staff");
  return useApiQuery(
    SPONSOR_KEYS.account(accountId),
    () =>
      unwrap(
        api.GET("/api/v1/fees/accounts/{account_id}/sponsorships", {
          params: { path: { account_id: accountId } },
        }),
      ),
    { enabled },
  );
}

export function useSponsorPayments(id: string, enabled = true): Loadable<SponsorPayment[]> {
  const api = useBffClient("staff");
  return useApiQuery(
    SPONSOR_KEYS.payments(id),
    () =>
      unwrap(
        api.GET("/api/v1/fees/sponsors/{sponsor_id}/payments", {
          params: { path: { sponsor_id: id } },
        }),
      ),
    { enabled },
  );
}

export function useSponsorStatement(id: string, enabled = true): Loadable<SponsorStatement> {
  const api = useBffClient("staff");
  return useApiQuery(
    SPONSOR_KEYS.statement(id),
    () =>
      unwrap(
        api.GET("/api/v1/fees/sponsors/{sponsor_id}/statement", {
          params: { path: { sponsor_id: id } },
        }),
      ),
    { enabled },
  );
}

export function useUtilisation(enabled = true): Loadable<Utilisation> {
  const api = useBffClient("staff");
  return useApiQuery(SPONSOR_KEYS.report, () => unwrap(api.GET("/api/v1/fees/reports/sponsors")), {
    enabled,
  });
}

export function createSponsor(
  api: ApiClient,
  body: Schemas["SponsorIn"],
  key: string,
): Promise<Sponsor> {
  return unwrap(api.POST("/api/v1/fees/sponsors", { body, headers: { "Idempotency-Key": key } }));
}

export function updateSponsor(
  api: ApiClient,
  sponsor: Sponsor,
  body: Schemas["SponsorPatch"],
): Promise<Sponsor> {
  return unwrap(
    api.PATCH("/api/v1/fees/sponsors/{sponsor_id}", {
      params: { path: { sponsor_id: sponsor.id } },
      body,
      headers: { "If-Match": `W/"${sponsor.version}"` },
    }),
  );
}

export function requestSponsorship(
  api: ApiClient,
  accountId: string,
  body: Schemas["SponsorshipCreate"],
  key: string,
): Promise<Sponsorship> {
  return unwrap(
    api.POST("/api/v1/fees/accounts/{account_id}/sponsorships", {
      params: { path: { account_id: accountId } },
      body,
      headers: { "Idempotency-Key": key },
    }),
  );
}

export function endSponsorship(
  api: ApiClient,
  row: Sponsorship,
  reason: string,
): Promise<Sponsorship> {
  return unwrap(
    api.POST("/api/v1/fees/sponsorships/{sponsorship_id}/end", {
      params: { path: { sponsorship_id: row.id } },
      body: { reason },
      headers: { "If-Match": `W/"${row.version}"` },
    }),
  );
}

export function recordSponsorPayment(
  api: ApiClient,
  body: Schemas["SponsorPaymentIn"],
  key: string,
): Promise<SponsorPayment> {
  return unwrap(
    api.POST("/api/v1/fees/sponsor-payments", { body, headers: { "Idempotency-Key": key } }),
  );
}

/** Exact paise arithmetic for the payment form (never floats on money). */
export function toPaise(value: string): number | null {
  const m = /^(\d{1,11})(?:\.(\d{1,2}))?$/.exec(value.trim());
  if (!m) return null;
  return Number(m[1]) * 100 + Number((m[2] ?? "").padEnd(2, "0"));
}

export function fromPaise(paise: number): string {
  const rupees = Math.floor(paise / 100);
  const rest = paise % 100;
  return `${rupees}.${String(rest).padStart(2, "0")}`;
}

/**
 * The amounts per sponsorship typed in the payment form: the non-empty ones, their total and
 * whether every one is a valid amount within what the sponsor still owes there.
 */
export function allocationSummary(
  rows: readonly { id: string; outstanding: string }[],
  typed: Readonly<Record<string, string>>,
): {
  allocations: { sponsorship_id: string; amount: string }[];
  total: string;
  valid: boolean;
} {
  let total = 0;
  let valid = true;
  const allocations: { sponsorship_id: string; amount: string }[] = [];
  for (const row of rows) {
    const text = (typed[row.id] ?? "").trim();
    if (!text) continue;
    const paise = toPaise(text);
    const room = toPaise(row.outstanding) ?? 0;
    if (paise === null || paise <= 0 || paise > room) {
      valid = false;
      continue;
    }
    total += paise;
    allocations.push({ sponsorship_id: row.id, amount: fromPaise(paise) });
  }
  return { allocations, total: fromPaise(total), valid: valid && allocations.length > 0 };
}
