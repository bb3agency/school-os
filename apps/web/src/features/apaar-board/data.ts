import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";

/**
 * APAAR on board forms (FR-APC-008..FR-APC-020): which Class IX-XII students the board form
 * would reject today and why, with the fix flow for each reason. Reads only; every fix opens
 * the flow that already exists (consent form, fix-owner letter, UDISE+ correction, change
 * request, the student record).
 */

type S = components["schemas"];
export type ApaarBoardSummary = S["ApaarBoardSummaryOut"];
export type ApaarBoardSection = S["ApaarBoardSectionOut"];
export type ApaarBoardSectionStudents = S["ApaarBoardSectionStudentsOut"];
export type ApaarBoardStudent = S["ApaarBoardStudentOut"];
export type ApaarBoardReason = S["ApaarBoardReasonOut"];
export type ApaarBoardStatus = ApaarBoardStudent["status"];
export type ApaarBoardAction = ApaarBoardReason["actions"][number];
export type ApaarBoardOwner = ApaarBoardReason["owner"];

export const APAAR_BOARD_READ = "dq.readiness.read";
export const APAAR_BOARD_KEYS = {
  all: ["staff", "dq", "apaar-board"] as const,
  summary: ["staff", "dq", "apaar-board", "summary"] as const,
  section: (section: string) => ["staff", "dq", "apaar-board", "section", section] as const,
};

export const apaarBoardApi = {
  summary: (api: ApiClient) => unwrap(api.GET("/api/v1/dq/apaar-board", {})),
  section: (api: ApiClient, sectionId: string) =>
    unwrap(
      api.GET("/api/v1/sections/{section_id}/apaar-board", {
        params: { path: { section_id: sectionId } },
      }),
    ),
};

/** The A4 list (an API page with its own strict CSP) through the BFF. */
export function printHref(sectionId: string | null): string {
  const query = sectionId ? `?section_id=${encodeURIComponent(sectionId)}` : "";
  return `/bff/api/v1/dq/apaar-board/print${query}`;
}

/** Share of students with a verified APAAR ID, rounded down (never 100% while one is missing). */
export function coverageShare(counts: { students: number; with_apaar_id: number }): number {
  if (counts.students <= 0) return 0;
  // Whole numbers first: (29 / 100) * 100 is 28.999… in floating point and floored to 28.
  return Math.floor((counts.with_apaar_id * 100) / counts.students) / 100;
}

/** Permissions each fix flow needs (the link is shown only to people who can use it). */
export const ACTION_PERMISSIONS: Record<ApaarBoardAction, readonly string[]> = {
  board_refusal_code: [],
  print_consent_form: ["apaar.consent.read", "apaar.consent.record"],
  record_consent: ["apaar.consent.record"],
  record_apaar_id: ["student.read_basic"],
  verify_apaar_id: ["student.read_basic"],
  correct_apaar_id: ["student.read_basic"],
  record_details: ["student.read_basic"],
  parent_letter: ["dq.readiness.manage"],
  udise_correction: ["dq.readiness.manage"],
  change_request: ["student.identity_change.request"],
  decide_record: ["dq.readiness.read"],
};

export interface ActionLink {
  href: string;
  /** An API print page (opened in a new tab), not an app route. */
  external: boolean;
}

/** Where each fix flow lives; `null` for an action that is an instruction only. */
export function actionLink(
  action: ApaarBoardAction,
  studentId: string,
  reason: ApaarBoardReason,
): ActionLink | null {
  const id = encodeURIComponent(studentId);
  switch (action) {
    case "board_refusal_code":
      return null;
    case "print_consent_form":
      return { href: `/bff/api/v1/students/${id}/apaar-consent/form`, external: true };
    case "record_consent":
      return { href: `/apaar/students/${id}`, external: false };
    case "record_apaar_id":
    case "verify_apaar_id":
    case "correct_apaar_id":
    case "record_details":
      return { href: `/students/${id}`, external: false };
    case "parent_letter":
      return {
        href: `/bff/api/v1/dq/readiness/apaar/parent-letters?student_id=${id}`,
        external: true,
      };
    case "udise_correction":
      return { href: "/findings/udise-corrections", external: false };
    case "change_request": {
      const attribute = reason.attributes[0];
      const query = attribute ? `&attribute_key=${encodeURIComponent(attribute)}` : "";
      return { href: `/change-requests/new?student_id=${id}${query}`, external: false };
    }
    case "decide_record":
      return { href: `/findings/readiness/${id}?profile=apaar`, external: false };
  }
}

/** Worst first: would block, check first, refused, ready. */
export const STATUS_ORDER: readonly ApaarBoardStatus[] = ["blocked", "check", "refused", "ready"];
