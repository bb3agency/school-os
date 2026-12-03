import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";
import * as z from "@/lib/zod";

/**
 * School compliance certificate register (FC-01; FR-COMP-001..FR-COMP-022): the school's own
 * certificates (fire NOC, building safety, recognition, affiliation, water and sanitation).
 * `compliance.read` (owner, principal, office admin, auditor) sees the register;
 * `compliance.manage` (owner, principal, office admin) records, renews, corrects and removes.
 */

export const COMPLIANCE_READ = "compliance.read";
export const COMPLIANCE_MANAGE = "compliance.manage";
export const COMPLIANCE_KEYS = {
  all: ["staff", "compliance"] as const,
  register: ["staff", "compliance", "register"] as const,
  summary: ["staff", "compliance", "summary"] as const,
  dates: ["staff", "compliance", "dates"] as const,
  one: (id: string) => ["staff", "compliance", "certificate", id] as const,
};

type S = components["schemas"];
export type Certificate = S["ComplianceCertificateOut"];
export type CertificateOwner = S["ComplianceOwnerOut"];
export type CertificateState = Certificate["state"];
export type Register = S["RegisterOut"];
export type RegisterRow = Register["rows"][number];
export type CertificateKind = Register["kinds"][number];
export type ComplianceSummary = S["RegisterSummaryOut"];
export type CertificateDetail = S["CertificateDetailOut"];
export type ComplianceDates = S["ComplianceDatesOut"];
export type ComplianceDate = S["ComplianceDateOut"];

/** The record / correct dialog's fields; empty strings mean "not given". */
export const certificateFormSchema = z.object({
  kind: z.string().min(1, { error: "chooseOption" }),
  label: z.string().max(120, { error: "tooLong" }).optional(),
  covers: z.string().max(200, { error: "tooLong" }).optional(),
  reference_no: z.string().max(80, { error: "tooLong" }).optional(),
  issued_by: z.string().max(200, { error: "tooLong" }).optional(),
  valid_from: z.string().optional(),
  valid_until: z.string().optional(),
  document_id: z.string().optional(),
  owner_membership_id: z.string().optional(),
  notes: z.string().max(500, { error: "tooLong" }).optional(),
});
export type CertificateInput = z.output<typeof certificateFormSchema>;

export type CertificateBody = Required<S["CertificateUpdate"]>;

function text(value: string | undefined): string | null {
  const out = value?.trim();
  return out ? out : null;
}

/** The fields the API takes for both recording and correcting (FR-COMP-004, FR-COMP-008). */
export function certificateBody(input: CertificateInput): CertificateBody {
  return {
    label: input.kind === "other" ? text(input.label) : null,
    covers: text(input.covers),
    reference_no: text(input.reference_no),
    issued_by: text(input.issued_by),
    valid_from: text(input.valid_from),
    valid_until: text(input.valid_until),
    document_id: text(input.document_id),
    owner_membership_id: text(input.owner_membership_id),
    notes: text(input.notes),
  };
}

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

export async function fetchRegister(api: ApiClient): Promise<Register> {
  return unwrap(api.GET("/api/v1/compliance/certificates"));
}

export async function fetchSummary(api: ApiClient): Promise<ComplianceSummary> {
  return unwrap(api.GET("/api/v1/compliance/summary"));
}

/** The earlier certificates of one (FR-COMP-005). */
export async function fetchCertificate(api: ApiClient, id: string): Promise<CertificateDetail> {
  return unwrap(
    api.GET("/api/v1/compliance/certificates/{certificate_id}", {
      params: { path: { certificate_id: id } },
    }),
  );
}

/** Everything due in the next year over the compliance registers (FR-FIT-105). */
export async function fetchDates(api: ApiClient): Promise<ComplianceDates> {
  return unwrap(api.GET("/api/v1/compliance/dates"));
}

/** A4 print pages, opened through the BFF in a new tab (each with its own CSP, proxy.ts). */
export const DATES_PRINT = "/bff/api/v1/compliance/dates/print";
export const CHECKS_PRINT = "/bff/api/v1/compliance/checks/print";

/** The screen that holds a date. */
export function dateHref(item: ComplianceDate): string | null {
  switch (item.source) {
    case "check":
      return "/compliance/checks";
    case "policy":
      return item.record_id ? `/compliance/policies/${item.record_id}` : "/compliance/policies";
    case "committee_term":
    case "committee_meeting":
      return item.record_id ? `/compliance/committees/${item.record_id}` : "/compliance/committees";
    case "portal":
      return "/findings/calendar";
    default:
      return null;
  }
}

/**
 * Record a certificate (FR-COMP-004). `renews`: the one it replaces. Without it, a kind the school
 * already holds gets a further paper beside the current one (a second building or lift;
 * FR-FIT-100).
 */
export async function recordCertificate(
  api: ApiClient,
  input: CertificateInput,
  renews: Certificate | null,
  idempotencyKey: string,
  another = false,
): Promise<Certificate> {
  const body = {
    kind: input.kind,
    ...certificateBody(input),
    another: another && !renews && input.kind !== "other",
    ...(renews ? { renews_id: renews.id } : {}),
  };
  return unwrap(
    api.POST("/api/v1/compliance/certificates", {
      body,
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

export async function updateCertificate(
  api: ApiClient,
  certificate: Certificate,
  input: CertificateInput,
): Promise<Certificate> {
  return unwrap(
    api.PUT("/api/v1/compliance/certificates/{certificate_id}", {
      params: { path: { certificate_id: certificate.id } },
      body: certificateBody({ ...input, kind: certificate.kind }),
      headers: { "If-Match": ifMatch(certificate.version) },
    }),
  );
}

export async function removeCertificate(
  api: ApiClient,
  certificate: Certificate,
): Promise<Certificate> {
  return unwrap(
    api.POST("/api/v1/compliance/certificates/{certificate_id}:remove", {
      params: { path: { certificate_id: certificate.id } },
      headers: { "If-Match": ifMatch(certificate.version) },
    }),
  );
}
