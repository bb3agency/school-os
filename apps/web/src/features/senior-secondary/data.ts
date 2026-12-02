import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";

/**
 * CBSE Classes XI and XII (ADR-0071, FR-SNR-011..035): the school's streams, each student's
 * stream and ordered subjects, and the XI registration / XII list-of-candidates pre-check.
 * Subject choices are the board candidate values (subject 1 and subjects 2 onwards), so the
 * board's pre-check sheets and the data-quality checks read the same thing.
 */

export const STREAM_MANAGE = "tenant.structure.manage";
export const SUBJECTS_EDIT = "student.update_nonidentity";
export const READ = "student.read_basic";

export const SENIOR_KEYS = {
  all: ["staff", "senior-secondary"] as const,
  catalogue: ["staff", "senior-secondary", "catalogue"] as const,
  streams: ["staff", "senior-secondary", "streams"] as const,
  section: (sectionId: string) => ["staff", "senior-secondary", "section", sectionId] as const,
  precheck: (classCode: string) => ["staff", "senior-secondary", "precheck", classCode] as const,
};

type S = components["schemas"];

export type SeniorCatalogue = S["SeniorCatalogueOut"];
export type SeniorSubject = S["SeniorSubjectOut"];
export type Stream = S["StreamOut"];
export type StreamList = S["StreamListOut"];
export type SeniorGrid = S["SeniorGridOut"];
export type SeniorRow = SeniorGrid["rows"][number];
export type SeniorSaved = S["SeniorSaveOut"];
export type Precheck = S["PrecheckOut"];
export type StreamIssue = S["StreamIssueOut"];
export type SeniorClass = "XI" | "XII";

export interface StreamSubjectInput {
  code: string;
  required: boolean;
}

export interface SeniorEntry {
  student_id: string;
  stream_id?: string;
  subjects?: string[];
  photo_signature_ready?: boolean;
}

export async function fetchCatalogue(api: ApiClient): Promise<SeniorCatalogue> {
  return unwrap(api.GET("/api/v1/senior-secondary/catalogue"));
}

export async function fetchStreams(api: ApiClient): Promise<StreamList> {
  return unwrap(api.GET("/api/v1/senior-secondary/streams"));
}

export async function createStream(
  api: ApiClient,
  body: { name: string; template_key?: string | null; subjects: StreamSubjectInput[] },
  key: string,
): Promise<Stream> {
  return unwrap(
    api.POST("/api/v1/senior-secondary/streams", {
      headers: { "Idempotency-Key": key },
      body: { sort_order: 0, ...body },
    }),
  );
}

export async function updateStream(
  api: ApiClient,
  streamId: string,
  body: {
    version: number;
    name: string;
    sort_order: number;
    subjects: StreamSubjectInput[];
    retired: boolean;
  },
): Promise<Stream> {
  const { version, ...rest } = body;
  return unwrap(
    api.PUT("/api/v1/senior-secondary/streams/{stream_id}", {
      params: { path: { stream_id: streamId } },
      headers: { "If-Match": `W/"${version}"` },
      body: rest,
    }),
  );
}

export async function fetchSectionGrid(api: ApiClient, sectionId: string): Promise<SeniorGrid> {
  return unwrap(
    api.GET("/api/v1/sections/{section_id}/senior-subjects", {
      params: { path: { section_id: sectionId } },
    }),
  );
}

export async function saveSectionGrid(
  api: ApiClient,
  sectionId: string,
  input: { source: "manual_entry" | "parent_form"; rows: SeniorEntry[] },
): Promise<SeniorSaved> {
  return unwrap(
    api.PUT("/api/v1/sections/{section_id}/senior-subjects", {
      params: { path: { section_id: sectionId } },
      body: input,
    }),
  );
}

export async function fetchPrecheck(api: ApiClient, classCode: SeniorClass): Promise<Precheck> {
  return unwrap(
    api.GET("/api/v1/senior-secondary/precheck", { params: { query: { class_code: classCode } } }),
  );
}

// --- ordered subject lists ------------------------------------------------------------------

/** "301, 042 043;041" -> ["301", "042", "043", "041"] (three-digit codes; order kept, no repeats). */
export function parseCodes(text: string): string[] {
  const parts = text
    .split(/[\s,;]+/)
    .map((part) => part.trim())
    .filter(Boolean);
  return [...new Set(parts)];
}

/** Codes of `codes` that are not in the CBSE list (typed by mistake). */
export function unknownCodes(codes: readonly string[], known: ReadonlySet<string>): string[] {
  return codes.filter((code) => !known.has(code));
}

/** The stream's required subjects not yet in `codes`, appended after them (nothing removed). */
export function withRequired(codes: readonly string[], stream: Stream | undefined): string[] {
  if (!stream) return [...codes];
  const missing = stream.subjects
    .filter((s) => s.required && !codes.includes(s.code))
    .map((s) => s.code);
  return [...codes, ...missing];
}

/** What the grid edits for one student. */
export interface Draft {
  stream: string;
  subjects: string;
  photo: boolean;
}

export function draftOf(row: SeniorRow): Draft {
  return {
    stream: row.stream_id ?? "",
    subjects: row.subjects.join(" "),
    photo: row.photo_signature_ready,
  };
}

/** The changes between the recorded draft and the edited one (null: none). An emptied list
 * clears the student's subjects (FR-STU-037). */
export function entryFor(studentId: string, before: Draft, after: Draft): SeniorEntry | null {
  const entry: SeniorEntry = { student_id: studentId };
  let changed = false;
  if (after.stream && after.stream !== before.stream) {
    entry.stream_id = after.stream;
    changed = true;
  }
  const was = parseCodes(before.subjects).join(",");
  const now = parseCodes(after.subjects);
  if (now.join(",") !== was) {
    entry.subjects = now;
    changed = true;
  }
  if (after.photo !== before.photo) {
    entry.photo_signature_ready = after.photo;
    changed = true;
  }
  return changed ? entry : null;
}
