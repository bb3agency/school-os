/**
 * Canned GETs the accessibility sweep needs that no other stand-in answers (e2e/a11y-all.spec.ts;
 * NFR-A11Y-008): the public certificate verification of one synthetic code (ADR-0045,
 * FR-CERT-021), an empty broadcasts page, and 404 for unknown records and single objects
 * (a11yFallback). Synthetic data only; never used outside tests.
 */
import type { components } from "@schoolos/api-client";

/** A verification code in the canonical alphabet (ADR-0045). */
export const VERIFY_CODE = "A11YSWEEP0000001";

const CERTIFICATE: components["schemas"]["PublicCertificateOut"] = {
  status: "valid",
  certificate_type: "bonafide",
  title_en: "Bonafide certificate",
  serial: "BC/2026/0001",
  issued_on: "2026-09-20",
  cancelled_on: null,
  school_name: "Sri Saraswati High School",
  school_place: "Synthetic Nagar",
  content: null,
  duplicate: null,
};

export function a11yAnswer(method: string, path: string): [number, unknown] | undefined {
  if (method !== "GET") return undefined;
  if (path === `/api/v1/public/certificates/${VERIFY_CODE}`) return [200, CERTIFICATE];
  // The broadcasts card pages with `items` (not `data`): no broadcasts yet.
  if (path === "/api/v1/messaging/broadcasts") return [200, { items: [], next_cursor: null }];
  return undefined;
}

const NOT_FOUND = { type: "about:blank", title: "Not found", status: 404, code: "not_found" };
const ENDS_IN_ID = /\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
/**
 * Single-object GETs (settings, summaries, checklists, plain lists) that no stand-in answers.
 * The generic paged empty list is the wrong shape for them: answer 404 instead, and the page
 * shows its own "not available" or error state, which the sweep then checks.
 */
const SINGLE_OBJECTS = [
  /^\/api\/v1\/dq\/udise-todo$/,
  /^\/api\/v1\/messaging\/(automatic|settings)$/,
  /^\/api\/v1\/knowledge\/data-handling$/,
  /^\/api\/v1\/academic-years\/[^/]+\/(calendar|calendar\/month|subject-mapping|subjects|assessment-schemes)$/,
  /^\/api\/v1\/assessment-schemes$/,
  /^\/api\/v1\/board-candidates\/schemes$/,
  /^\/api\/v1\/tally\/dues$/,
  /^\/api\/v1\/fees\/(addons|settings)$/,
  /^\/api\/v1\/privacy\/(readiness|admission-notices\/pending)$/,
  /^\/api\/v1\/privacy\/notices\/[^/]+\/delivery$/,
  /^\/api\/v1\/exams\/[^/]+\/schedule$/,
];

/**
 * The generic stand-in's last word for a GET nothing else answered: 404 for an unknown record
 * (a path ending in an id) and for the single-object GETs above; undefined keeps the paged
 * empty list for collections.
 */
export function a11yFallback(method: string, path: string): [number, unknown] | undefined {
  if (method !== "GET") return undefined;
  if (ENDS_IN_ID.test(path) || SINGLE_OBJECTS.some((re) => re.test(path))) {
    return [404, NOT_FOUND];
  }
  return undefined;
}
