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
  // Not from the API: a part of the page that loads when it is needed did not come (FR-SHW-063).
  "part_not_loaded",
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
  // Confirmed with a password only, and the action needs two-step sign-in (FR-ACC-036).
  "two_step_needed",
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
  "support_by_phone",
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
 * Codes said with the text of another one, because the person does the same thing about both
 * (FR-UX-ERR-001; `scripts/check_error_texts.py` reads this). `duplicate_document` (409, the
 * same file is already in SchoolOS, e.g. one birth certificate used as evidence for two
 * corrections) fell back to the generic 409 "This changed while you were working: reload the
 * page", which sent the clerk nowhere (found on the real stack, wave Q4).
 */
const CODE_ALIASES: Readonly<Record<string, string>> = {
  duplicate_document: "duplicate",
  account_exists: "duplicate",
  adjustment_exists: "duplicate",
  already_linked: "duplicate",
  autopay_debit_open: "duplicate",
  autopay_plan_enabled: "duplicate",
  addon_label_taken: "duplicate",
  cost_recorded: "duplicate",
  duplicate_head: "duplicate",
  duplicate_instalment: "duplicate",
  name_taken: "duplicate",
  receipt_already_linked: "duplicate",
  receipt_number_conflict: "conflict",
  autopay_settings_exist: "precondition_failed",
  financing_settings_exist: "precondition_failed",
  remarks_changed: "precondition_failed",
  // An offboarding request withdrawn and asked again while the approver read it (FR-QA5-121).
  request_changed: "precondition_failed",
  // The school's legal holds changed since an override was asked for (FR-QA5-122).
  holds_changed: "precondition_failed",
  sibling_rule_exists: "precondition_failed",
  stale: "precondition_failed",
  upi_settings_exist: "precondition_failed",
  version_mismatch: "precondition_failed",
  already_approved: "invalid_state",
  cheque_status_recorded: "invalid_state",
  contact_change_not_pending: "invalid_state",
  exam_already_locked: "invalid_state",
  exam_not_locked: "invalid_state",
  notice_approved: "invalid_state",
  notice_drafting: "invalid_state",
  notice_not_approved: "invalid_state",
  notice_withdrawn: "invalid_state",
  request_not_pending: "invalid_state",
  value_immutable: "invalid_state",
  evidence_required: "invalid_value",
  not_identity_attribute: "invalid_value",
  year_result_invalid: "invalid_value",
  guardian_update_not_allowed: "forbidden",
  not_operator: "forbidden",
  ai_rate_limited: "rate_limited",
  hold_check_unavailable: "service_unavailable",
  storage_unavailable: "service_unavailable",
  handle_key_in_use: "generic",
  key_missing: "generic",
  invalid_active_tenant: "tenant_not_available",
  no_membership: "tenant_not_available",
  tenant_unavailable: "tenant_not_available",
  breakglass_only: "breakglass_grant_inactive",
  ai_gateway_misuse: "ai_unavailable",
  ai_invalid_output: "ai_unavailable",
  ai_request_rejected: "ai_unavailable",
  cell_too_long: "file_too_large",
  too_many_columns: "file_too_large",
  too_many_rows: "file_too_large",
  file_too_complex: "file_unreadable",
  integrity_mismatch: "file_unreadable",
  no_worksheet: "file_unreadable",
  not_utf8: "file_unreadable",
  polyglot_suspected: "file_unreadable",
  type_mismatch: "file_unreadable",
  empty_sheet: "empty_file",
  no_data_rows: "empty_file",
  not_encrypted: "upload_missing",
  upload_already_used: "upload_missing",
  upload_changed: "upload_missing",
  upload_expired: "upload_missing",
  pdf_not_ready: "export_not_ready",
  preview_expired: "preview_stale",
  preview_invalid: "preview_stale",
  import_file_retained: "document_in_use",
  import_in_progress: "document_in_use",
};

/** The same for the codes of a 422's `errors` (`message_key` without `errors.`). */
const FIELD_ALIASES: Readonly<Record<string, string>> = {
  aadhaar_in_file: "aadhaar_full_number_rejected",
  not_after_closure_start: "after_start",
  idempotency_key_reused: "already_saved",
  "admin.not_configurable": "changed",
  "admin.unknown_category": "changed",
  class_changed: "changed",
  entry_not_found: "changed",
  invalid_cursor: "changed",
  level_item: "changed",
  not_editable: "changed",
  revision_conflict: "changed",
  student_not_seated: "changed",
  text_item: "changed",
  unknown_input: "changed",
  unknown_item: "changed",
  attendance_until_out_of_year: "date_out_of_range",
  due_outside_year: "date_out_of_range",
  "exports.as_of_out_of_year": "date_out_of_range",
  date_from_datetime_parsing: "date_parsing",
  invalid_date: "date_parsing",
  datetime_from_date_parsing: "datetime_parsing",
  timezone_aware: "datetime_parsing",
  bad_amount: "decimal_parsing",
  decimal_max_places: "decimal_parsing",
  head_kind_not_allowed: "doc_type_not_allowed_for_purpose",
  scheme_not_for_class: "doc_type_not_allowed_for_purpose",
  source_not_allowed: "doc_type_not_allowed_for_purpose",
  evidence_not_found: "document_not_found",
  logo_not_found: "document_not_found",
  evidence_not_usable: "document_not_ready",
  logo_not_ready: "document_not_ready",
  "exports.unknown_profile": "dq.unknown_profile",
  duplicate_document: "duplicate",
  duplicate_paper: "duplicate",
  duplicate_room: "duplicate",
  duplicate_value: "duplicate",
  repeated: "duplicate",
  empty_sheet: "empty_file",
  no_data_rows: "empty_file",
  no_lines: "empty_file",
  too_many_students: "exports.too_many_students",
  cell_too_long: "file_too_large",
  too_many_columns: "file_too_large",
  too_many_lines: "file_too_large",
  too_many_rows: "file_too_large",
  file_too_complex: "file_unreadable",
  no_worksheet: "file_unreadable",
  not_utf8: "file_unreadable",
  rows_unreadable: "file_unreadable",
  greater_than: "greater_than_equal",
  too_small: "greater_than_equal",
  "fees.guardian_not_linked": "guardian_required",
  not_linked: "guardian_required",
  no_header: "header_not_found",
  int_from_float: "int_parsing",
  "exports.invalid": "invalid",
  invalid_link: "invalid",
  invalid_value: "invalid",
  before_closed_from: "invalid_range",
  before_date_from: "invalid_range",
  after_date_to: "invalid_range",
  dates_reversed: "invalid_range",
  invalid_period: "invalid_range",
  less_than: "less_than_equal",
  "exports.no_current_academic_year": "no_current_year",
  "dq.udise_line_not_open": "no_open_fix",
  "dq.udise_nothing_to_request": "no_open_fix",
  class_not_found: "not_found",
  not_in_exam: "not_found",
  page_out_of_range: "not_found",
  room_not_found: "not_found",
  udise_pick_gone: "not_found",
  use_withdrawal_note: "not_allowed",
  not_a_correction: "not_for_this_request",
  not_a_nomination: "not_for_this_request",
  not_an_access_request: "not_for_this_request",
  not_an_erasure_request: "not_for_this_request",
  only_when_withdrawing: "not_for_this_request",
  "admin.out_of_bounds": "not_in_range",
  out_of_range: "not_in_range",
  "apaar.form_target": "one_target",
  "consent.form_target": "one_target",
  "dq.slip_target": "one_target",
  "exports.section_only": "one_target",
  one_of: "one_target",
  "audit.too_many_events": "range_too_long",
  entry_too_long: "range_too_long",
  period_too_long: "range_too_long",
  too_many_vouchers: "range_too_long",
  question_length: "string_too_long",
  remark_too_long: "string_too_long",
  text_too_long: "string_too_long",
  too_short: "string_too_short",
  board_code_taken: "subject_code_taken",
  too_far_ahead: "too_far",
  too_long_after_closure: "too_far",
  decimal_max_digits: "too_large",
  decimal_whole_digits: "too_large",
  value_out_of_range: "too_large",
  "dq.udise_too_many": "too_many_chosen",
  "exports.too_many_sections": "too_many_chosen",
  too_many_documents: "too_many_chosen",
  too_many_partners: "too_many_chosen",
  exam_required: "unknown_code",
  "exports.unknown_scheme": "unknown_code",
  invalid_choice: "unknown_code",
  level_out_of_scale: "unknown_code",
  unknown_attribute: "unknown_code",
  unknown_domain: "unknown_code",
  unknown_exam_type: "unknown_code",
  unknown_format: "unknown_code",
  unknown_head: "unknown_code",
  unknown_part: "unknown_code",
  unknown_partner: "unknown_code",
  unknown_period: "unknown_code",
  unknown_preset: "unknown_code",
  unknown_scheme: "unknown_code",
  unknown_sponsor: "unknown_code",
  unknown_stream: "unknown_code",
  unknown_template: "unknown_code",
  unknown_term: "unknown_code",
  file_missing: "upload_failed",
  bad_date: "date_parsing",
  bad_type: "invalid",
  duplicate_reference: "duplicate",
  invalid_amount: "decimal_parsing",
  unknown_component: "changed",
  weight_missing: "required",
  weight_out_of_bounds: "not_in_range",
};

/** The code whose text under `errors.api` says this one. */
export function textCode(code: string): string {
  return Object.hasOwn(CODE_ALIASES, code) ? (CODE_ALIASES[code] as string) : code;
}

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
    const code = error.code === undefined ? undefined : textCode(error.code);
    const key = isKnown(code) ? code : (STATUS_FALLBACK[error.status] ?? "generic");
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
  // The bundler's own error when a script does not arrive: the connection dropped, or a new
  // release took the old file away (FR-SHW-063).
  if (error instanceof Error && error.name === "ChunkLoadError") {
    return { kind: "api", key: "part_not_loaded", status: 0, requestId: null };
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
    .map((item) => {
      const key =
        typeof item.message_key === "string"
          ? item.message_key.replace(/^errors\./, "")
          : "invalid";
      return {
        field: item.field,
        key: Object.hasOwn(FIELD_ALIASES, key) ? (FIELD_ALIASES[key] as string) : key,
      };
    });
}

/**
 * Field messages that mean nothing away from their field ("Fill in this field."). An alert
 * leaves them out; every other one says the problem by itself.
 */
const NEEDS_ITS_FIELD: ReadonlySet<string> = new Set([
  "date_parsing",
  "datetime_parsing",
  "decimal_parsing",
  "duplicate",
  "enum",
  "greater_than_equal",
  "int_parsing",
  "invalid",
  "invalid_number",
  "less_than_equal",
  "literal_error",
  "missing",
  "not_allowed",
  "not_found",
  "required",
  "string_pattern_mismatch",
  "string_too_long",
  "string_too_short",
  "too_large",
  "too_long",
  "unknown_code",
  "uuid_parsing",
  "value_error",
]);

export interface SaidProblem {
  /** Key under `errors.field`. */
  key: string;
  /** The API's own code (a feature may have its text under `<feature>.errors`). */
  code: string;
  /** The row of an uploaded file it is about, if any. */
  row?: number;
}

/**
 * What a 422 refused, for the alert of a screen with no field to show it at (FR-UX-ERR-002): a
 * button, a file that was read, a choice in a dialog. Without it "Check the highlighted fields"
 * was all anyone saw, with nothing highlighted. Each problem once, at most five.
 */
export function problemsToSay(error: unknown): SaidProblem[] {
  if (!(error instanceof ApiError) || error.status !== 422) return [];
  // As apiFieldErrors, which keeps the order: one field can have two problems.
  const items = (Array.isArray(error.problem.errors) ? error.problem.errors : []).filter(
    (item) => typeof item?.field === "string",
  );
  const out = new Map<string, SaidProblem>();
  for (const [index, { field, key }] of apiFieldErrors(error).entries()) {
    const row = /^row (\d+)\b/.exec(field)?.[1];
    // Away from a form, a row number makes a general message useful again.
    if (NEEDS_ITS_FIELD.has(key) && row === undefined) continue;
    const code = items[index]?.code ?? key;
    const id = `${row ?? ""}:${key}`;
    if (!out.has(id)) out.set(id, { key, code, ...(row ? { row: Number(row) } : {}) });
  }
  return [...out.values()].slice(0, 5);
}
