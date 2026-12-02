import type { ApiClient, components } from "@schoolos/api-client";
import { listAll, unwrap } from "@/lib/bff/query";

/**
 * Board internal-assessment pre-check and the CBSE Class X second exam list (FT-10,
 * FR-EXP-031..050). The exam coordinator chooses which exam feeds each component, runs the
 * DQ-033 / DQ-034 checks, reads the findings and downloads the check sheet (DRAFT until every
 * chosen exam is locked). SchoolOS never changes a mark and never submits anything to a board.
 */

export const DQ_READ = "dq.findings.read";
export const EXAM_MANAGE = "exam.manage";
export const MARKS_READ = "marks.read";
export const EXPORT_BOARD = "export.board";
export const STUDENT_READ = "student.read_basic";
export const STUDENT_EDIT = "student.update_nonidentity";

export const BOARD_MARKS_KEYS = {
  all: ["staff", "board-marks"] as const,
  overview: ["staff", "board-marks", "overview"] as const,
  section: (profile: string, sectionId: string) =>
    ["staff", "board-marks", "section", profile, sectionId] as const,
  findings: (profile: string, sectionId: string) =>
    ["staff", "board-marks", "findings", profile, sectionId] as const,
  second: (sectionId: string) => ["staff", "board-marks", "second", sectionId] as const,
  best: (profile: string, sectionId: string) =>
    ["staff", "board-marks", "best", profile, sectionId] as const,
};

type S = components["schemas"];
export type Overview = S["BoardMarksOverviewOut"];
export type MarksProfile = S["BoardMarksProfileOut"];
export type SectionMarks = S["BoardMarksSectionOut"];
export type Candidate = SectionMarks["candidates"][number];
export type MarkState = S["ComponentMarkOut"]["state"];
export type SecondGrid = S["SecondExamGridOut"];
export type SecondRow = SecondGrid["rows"][number];
export type SecondEntry = S["SecondExamEntryIn"];
export type BestOfTwo = S["BestOfTwoOut"];
export type Finding = S["FindingOut"];

export async function fetchOverview(api: ApiClient): Promise<Overview> {
  return unwrap(api.GET("/api/v1/board-marks"));
}

export async function saveSources(
  api: ApiClient,
  profileKey: string,
  sources: { component_key: string; exam_id: string | null }[],
): Promise<MarksProfile> {
  return unwrap(
    api.PUT("/api/v1/board-marks/{profile_key}/sources", {
      params: { path: { profile_key: profileKey } },
      body: { sources },
    }),
  );
}

export async function fetchSectionMarks(
  api: ApiClient,
  profileKey: string,
  sectionId: string,
): Promise<SectionMarks> {
  return unwrap(
    api.GET("/api/v1/board-marks/{profile_key}/sections/{section_id}", {
      params: { path: { profile_key: profileKey, section_id: sectionId } },
    }),
  );
}

export async function fetchFindings(
  api: ApiClient,
  profileKey: string,
  sectionId: string,
): Promise<Finding[]> {
  // Every page: one finding per candidate, subject and component passes 200 in one section.
  return listAll((cursor) =>
    unwrap(
      api.GET("/api/v1/dq/findings", {
        params: {
          query: {
            profile_key: profileKey,
            section_id: sectionId,
            rule_id: ["DQ-033", "DQ-034"],
            limit: 200,
            ...(cursor ? { cursor } : {}),
          },
        },
      }),
    ),
  );
}

export async function runChecks(
  api: ApiClient,
  profileKey: string,
  sectionId: string,
  key: string,
): Promise<S["RunOut"]> {
  return unwrap(
    api.POST("/api/v1/dq/runs", {
      headers: { "Idempotency-Key": key },
      body: { scope: { section_ids: [sectionId] }, profile_key: profileKey },
    }),
  );
}

export async function fetchSecondExam(api: ApiClient, sectionId: string): Promise<SecondGrid> {
  return unwrap(
    api.GET("/api/v1/sections/{section_id}/second-exam", {
      params: { path: { section_id: sectionId } },
    }),
  );
}

export async function saveSecondExam(
  api: ApiClient,
  sectionId: string,
  input: { source: "manual_entry" | "parent_form"; rows: SecondEntry[] },
): Promise<S["SecondExamSaveOut"]> {
  return unwrap(
    api.PUT("/api/v1/sections/{section_id}/second-exam", {
      params: { path: { section_id: sectionId } },
      body: input,
    }),
  );
}

export async function fetchBestOfTwo(
  api: ApiClient,
  profileKey: string,
  sectionId: string,
): Promise<BestOfTwo> {
  return unwrap(
    api.GET("/api/v1/board-marks/{profile_key}/sections/{section_id}/best-of-two", {
      params: { path: { profile_key: profileKey, section_id: sectionId } },
    }),
  );
}

/** API path of a check sheet (fetched through the BFF by `downloadSheet`). */
export function sheetPath(
  kind: "board-marks" | "second-exam",
  profileKey: string,
  sectionId: string,
  format: "xlsx" | "csv",
): string {
  const query = new URLSearchParams({ section_id: sectionId, format });
  return `/api/v1/exports/${kind}/${encodeURIComponent(profileKey)}/sheet?${query.toString()}`;
}

/** A mark as shown: "18 / 20", or "" when nothing is stored. */
export function markText(marks: string | null | undefined, max: string): string {
  if (marks === null || marks === undefined) return "";
  return `${trimZeros(marks)} / ${trimZeros(max)}`;
}

export function trimZeros(value: string): string {
  return value.includes(".") ? value.replace(/\.?0+$/, "") : value;
}

/** Second exam draft of one row: registered (null: no answer) and the chosen codes. */
export interface SecondDraft {
  registered: boolean | null;
  subjects: string[];
}

export function secondDraftOf(row: SecondRow): SecondDraft {
  return { registered: row.registered ?? null, subjects: [...row.subjects] };
}

/** The changes of one row as an entry (null: nothing changed). Unticking the last subject
 * clears the choice (FR-STU-037). */
export function secondEntryFor(
  studentId: string,
  before: SecondDraft,
  after: SecondDraft,
): SecondEntry | null {
  const entry: SecondEntry = { student_id: studentId };
  let changed = false;
  if (after.registered !== null && after.registered !== before.registered) {
    entry.registered = after.registered;
    changed = true;
  }
  const was = before.subjects.join(",");
  const now = after.subjects.join(",");
  if (now !== was) {
    entry.subjects = after.subjects;
    changed = true;
  }
  return changed ? entry : null;
}
