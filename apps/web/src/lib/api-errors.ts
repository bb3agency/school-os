import { AuthRedirectError } from "@/lib/bff/fetch";
import { ApiError, NotAvailableError } from "@/lib/bff/query";
import { StepUpCancelledError } from "@/lib/bff/step-up";
import { UnsafeFileUrlError } from "@/lib/open-file-url";

/**
 * Turn an error from a BFF call into message keys the UI translates (en/te). Screens never
 * show raw API text: every known `code` has a plain-language message that says how to fix
 * it; anything else falls back to a generic message plus the request id for support.
 */

/** API/BFF problem codes with their own message under `errors.api.*`. */
export const KNOWN_API_CODES = [
  "same_operator",
  "invalid_state",
  "duplicate",
  "conflict",
  "precondition_failed",
  "validation_error",
  "forbidden",
  "not_found",
  "plan_published",
  "idempotency_in_progress",
  "exam_window",
  "grace_not_over",
  "last_owner",
  "own_account",
  "own_roles",
  "owner_exists",
  "empty_invoice",
  "invoice_issued",
  "overdue_invoices",
  "ticket_closed",
  "tier_change",
  "shared_tier",
  // Fleet edits (FR-PLT-141) and withdrawing a two-person request (FR-PLT-142).
  "deployment_decommissioned",
  "override_already_approved",
  "not_requester",
  "already_requested",
  "not_requested",
  // Two-person requests (audit 2026-10-05 A-13, A-14): expiry and re-checks.
  "request_expired",
  "requester_not_authorised",
  "approver_not_eligible",
  "billing_suspension",
  "mfa_required",
  "tenant_suspended",
  "csrf_failed",
  "payload_too_large",
  "rate_limited",
  "bad_gateway",
  "service_unavailable",
  "tenant_not_available",
  "step_up_cancelled",
  // School provisioning (FR-PLT-002, docs/16 §5.4): resume and go-live refusals.
  "provisioning_in_progress",
  "provisioning_incomplete",
  "provisioning_failed",
  "resume_needs_request",
  // Academic structure (US-202, FR-TEN-010): archived rows and rows still in use.
  "structure_archived",
  "structure_in_use",
  // Offboarding (FR-PLT-005, docs/16 §5.5.1): export gate, dedicated teardown, certificate.
  "export_already_confirmed",
  "not_dedicated",
  "not_offboarding",
  "certificate_pending",
  "value_out_of_range",
  "rotation_pending",
  "already_on_hold",
  // Audit 2026-10-05/06 hardening: replay after an access change; hidden direction characters.
  "idempotency_access_changed",
  "invalid_characters",
  // AI answer bundles need a monthly plan (ADR-0038; docs/16 §5.7).
  "ai_bundle_needs_monthly_plan",
  // A parent shared with a student outside the editor's classes (SEC-015; 403).
  "guardian_shared_out_of_scope",
  // Issuing an invoice whose number would pass 16 characters (CGST Rule 46; 409).
  "invoice_number_length",
  // A database CHECK refusal the input checks missed (D55; 422, docs/09 §3).
  "invalid_value",
  // The same Idempotency-Key with other values after a lost answer: the first may be saved
  // (docs/09 §2; WD-04). Not a field problem, so not the generic 422.
  "idempotency_key_reused",
] as const;
export type KnownApiCode = (typeof KNOWN_API_CODES)[number];

export type ApiErrorKind =
  | { kind: "redirecting" }
  | { kind: "unavailable" }
  | {
      kind: "api";
      key: KnownApiCode | "generic";
      status: number;
      requestId: string | null;
      /** Seconds to wait from a 429 (`retry_after` in the problem, RFC 9110 Retry-After). */
      retryAfter?: number;
    };

const STATUS_FALLBACK: Record<number, KnownApiCode> = {
  403: "forbidden",
  404: "not_found",
  409: "conflict",
  412: "precondition_failed",
  413: "payload_too_large",
  422: "validation_error",
  429: "rate_limited",
  502: "bad_gateway",
  503: "service_unavailable",
};

/**
 * Specific codes shown with a broader known message. `duplicate_document` (409, the same file
 * is already in SchoolOS, e.g. one birth certificate used as evidence for two corrections) fell
 * back to the generic 409 "This changed while you were working: reload the page", which sent
 * the clerk nowhere (found on the real stack, wave Q4).
 */
const CODE_ALIASES: Partial<Record<string, KnownApiCode>> = {
  duplicate_document: "duplicate",
};

function isKnown(code: string | undefined): code is KnownApiCode {
  return code !== undefined && (KNOWN_API_CODES as readonly string[]).includes(code);
}

const DOCUMENT_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * FR-DOC-012: the id of the file already in SchoolOS that a `duplicate_document` upload
 * matched. The API gives it only when the caller can open that document; null otherwise.
 */
export function existingDocumentId(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.code !== "duplicate_document") return null;
  const id = (error.problem as Record<string, unknown>).existing_document_id;
  return typeof id === "string" && DOCUMENT_ID.test(id) ? id : null;
}

export function describeApiError(error: unknown): ApiErrorKind {
  if (error instanceof AuthRedirectError) return { kind: "redirecting" };
  if (error instanceof NotAvailableError) return { kind: "unavailable" };
  // The user closed "confirm it's you": nothing was done (ADR-0018).
  if (error instanceof StepUpCancelledError) {
    return { kind: "api", key: "step_up_cancelled", status: 428, requestId: null };
  }
  if (error instanceof ApiError) {
    const alias = error.code === undefined ? undefined : CODE_ALIASES[error.code];
    const key = isKnown(error.code)
      ? error.code
      : (alias ?? STATUS_FALLBACK[error.status] ?? "generic");
    const retry = (error.problem as { retry_after?: unknown }).retry_after;
    return {
      kind: "api",
      key,
      status: error.status,
      requestId: typeof error.problem.request_id === "string" ? error.problem.request_id : null,
      ...(error.status === 429 && typeof retry === "number" && Number.isInteger(retry) && retry > 0
        ? { retryAfter: retry }
        : {}),
    };
  }
  // A link from the API that is not https (WS-03): refused, nothing was opened.
  if (error instanceof UnsafeFileUrlError) {
    return { kind: "api", key: "generic", status: 0, requestId: null };
  }
  // fetch() itself failed: offline or the server is down.
  return { kind: "api", key: "bad_gateway", status: 0, requestId: null };
}

/** Field errors from a 422 problem: `field` (dotted body path) → message key suffix. */
export function apiFieldErrors(error: unknown): Array<{ field: string; key: string }> {
  if (!(error instanceof ApiError)) return [];
  const errors = error.problem.errors;
  if (!Array.isArray(errors)) return [];
  return errors
    .filter((item) => typeof item?.field === "string")
    .map((item) => ({
      field: item.field,
      key:
        typeof item.message_key === "string"
          ? item.message_key.replace(/^errors\./, "")
          : "invalid",
    }));
}
