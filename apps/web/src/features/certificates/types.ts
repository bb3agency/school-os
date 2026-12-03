/**
 * Certificate types from the generated API client (apps/api/openapi.json; docs/09 Certificates,
 * US-1101..US-1108). Runtime lists carry `satisfies` checks so they fail to compile if the API
 * adds a value. Plain module (no "use client"): server pages may import from it.
 */
import type { components } from "@schoolos/api-client";
import type { PillVariant } from "@/components/ui/Badge";

type Schemas = components["schemas"];

export type Certificate = Schemas["CertificateOut"];
export type CertificateType = Certificate["certificate_type"];
export type CertificateStatus = Certificate["status"];
export type PdfStatus = Certificate["pdf_status"];
export type CertificateContent = Schemas["CertificateContent"];
export type ContentLine = Schemas["ContentLine"];
export type CertificateTypeInfo = Schemas["CertificateTypeOut"];
export type CertificateInput = Schemas["InputOut"];
export type CertificatePreview = Schemas["CertificatePreview"];
export type PrintedField = Schemas["PrintedField"];
export type Blocker = Schemas["Blocker"];
export type StudyYear = Schemas["StudyYearOut"];
export type SerialNumber = Schemas["SerialNumberOut"];
export type CertificatePaper = Schemas["CertificatePaper"];
/** R2-1A (ADR-0045): verification codes and TC formats. */
export type Verification = Schemas["VerificationOut"];
export type CertificateFormat = Schemas["CertificateFormatOut"];

/** Reason bounds for adding or withdrawing a verification code (FR-CERT-023; 0056 CHECKs). */
export const VERIFICATION_REASON_MAX = 500;

type Exhaustive<T extends string, L extends readonly T[]> = [T] extends [L[number]] ? L : never;

const types = [
  "bonafide",
  "study",
  "conduct",
  "transfer",
] as const satisfies readonly CertificateType[];
export const CERTIFICATE_TYPES: Exhaustive<CertificateType, typeof types> = types;

const statuses = [
  "pending",
  "issued",
  "rejected",
  "withdrawn",
  "cancelled",
] as const satisfies readonly CertificateStatus[];
export const CERTIFICATE_STATUSES: Exhaustive<CertificateStatus, typeof statuses> = statuses;

/** Workflow pill: waiting = review (violet), issued = done (teal), rejected/cancelled = negative. */
export const certificatePill: Record<CertificateStatus, PillVariant> = {
  pending: "review",
  issued: "done",
  rejected: "negative",
  withdrawn: "tag",
  cancelled: "negative",
};

/** Permission keys (apps/api/app/authz/permissions.yaml). */
export const CERT_READ = "certificate.read";
export const CERT_ISSUE = "certificate.issue";
export const CERT_APPROVE = "certificate.approve";
export const REGISTER_READ = "register.read";

/** Reason bounds (apps/api/app/certificates/config.yaml; DB CHECKs in 0033_certificates). */
export const REASON_MIN = 10;
export const REASON_MAX = 1000;

/** `W/"3"` for If-Match from a resource's `version` (the API's ETag format). */
export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

export const CERT_KEYS = {
  all: ["staff", "certificates"] as const,
  types: ["staff", "certificates", "types"] as const,
  one: (id: string) => ["staff", "certificates", "one", id] as const,
  verification: (id: string) => ["staff", "certificates", "verification", id] as const,
  formats: ["staff", "certificates", "formats"] as const,
  serials: ["staff", "certificates", "serial-numbers"] as const,
  preview: (studentId: string, type: string) =>
    ["staff", "certificates", "preview", studentId, type] as const,
} as const;

/**
 * Issuing a TC (at issue, or at approval when the school approves TCs) ends the student's
 * enrolments and marks them left (FR-CERT-006): the student pages refresh with the certificates,
 * and so do the screens whose lists the student leaves (Q4-1, D103): the attendance register and
 * the board eligibility list drop the student, and the fees reports list them as left with dues.
 */
export function certificateWrites(endsEnrolment: boolean) {
  return endsEnrolment
    ? ([
        CERT_KEYS.all,
        ["staff", "students"],
        ["staff", "attendance"],
        ["staff", "attendance-eligibility"],
        ["staff", "fees"],
      ] as const)
    : ([CERT_KEYS.all] as const);
}

/** The most certificates one print page holds (apps/api/app/certificates/config.yaml). */
export const PRINT_MAX = 60;

/** How one print goes on the paper (FR-FIT-021); left out, the school's own setting is used. */
export interface PrintChoice {
  paper?: "a4" | "half" | "a5" | undefined;
  letterhead?: "plain" | "preprinted" | undefined;
  officeCopy?: boolean;
  photo?: boolean;
  countersign?: boolean;
}

/** The certificates in the order given, as many as one print page holds at a time. */
export function printParts(ids: readonly string[]): string[][] {
  return Array.from({ length: Math.ceil(ids.length / PRINT_MAX) }, (_, part) =>
    ids.slice(part * PRINT_MAX, (part + 1) * PRINT_MAX),
  );
}

/** The print page of one certificate or of several (ids and codes only; docs/09 §2). */
export function printHref(ids: readonly string[], choice: PrintChoice = {}): string {
  const params = new URLSearchParams();
  const [first] = ids;
  if (ids.length > 1) for (const id of ids) params.append("id", id);
  if (choice.paper) params.set("paper", choice.paper);
  if (choice.letterhead) params.set("letterhead", choice.letterhead);
  if (choice.officeCopy) params.set("office_copy", "true");
  if (choice.photo) params.set("photo", "true");
  if (choice.countersign) params.set("countersign", "true");
  const query = params.toString();
  const path = ids.length > 1 ? "print" : `${first ?? ""}/print`;
  return `/bff/api/v1/certificates/${path}${query ? `?${query}` : ""}`;
}

/** Papers a register is bound in (FR-FIT-030). */
export const REGISTER_PAPERS = ["a4", "legal", "a3"] as const;
export type RegisterPaper = (typeof REGISTER_PAPERS)[number];

/** The three register print views (FR-REG-001..003). */
export const REGISTERS = ["transfer", "certificates", "admission"] as const;
export type RegisterKind = (typeof REGISTERS)[number];

export const REGISTER_PATHS: Record<RegisterKind, string> = {
  transfer: "/api/v1/registers/transfer-certificates",
  certificates: "/api/v1/registers/certificates",
  admission: "/api/v1/registers/admission-withdrawal",
};
