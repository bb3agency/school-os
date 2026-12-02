"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import { useRef } from "react";
import { runPollDelay } from "@/lib/poll-delay";
import { pollHeaders } from "@/lib/bff/poll";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";

/**
 * FT-03 assessment schemes and FT-04 report cards (D89; FR-MRK-041..FR-MRK-050,
 * FR-RC-001..FR-RC-025) through the BFF. Schemes and exam types need `exam.manage`; results
 * `marks.read` or `report_card.read`; remarks `report_card.remark`; generating
 * `report_card.generate`; approving and the settings `report_card.approve`. These values only
 * decide what the screens offer; the API checks every call (404 outside the caller's sections).
 */

type S = components["schemas"];
export type AssessmentScheme = S["AssessmentSchemeOut"];
export type ClassSchemes = S["ClassSchemesOut"];
export type ClassScheme = S["ClassSchemeOut"];
export type SectionResults = S["SectionResultsOut"];
export type StudentResults = S["StudentResultsOut"];
export type Remarks = S["RemarksOut"];
export type RemarkEntry = S["RemarkIn"];
export type RemarksWriteOut = S["RemarksWriteOut"];
export type RemarkDrafts = S["RemarkDraftsOut"];
export type RemarkDraft = S["RemarkDraftOut"];
export type DraftSource = NonNullable<RemarkEntry["from_draft"]>;
export type Readiness = S["ReportCardReadinessOut"];
export type Batch = S["ReportCardBatchDetailOut"];
export type BatchSummary = S["ReportCardBatchOut"];
export type Batches = S["ReportCardBatchesOut"];
export type Card = S["ReportCardOut"];
export type CardSettings = S["ReportCardSettingsOut"];
export type Exam = S["ExamOut"];

export const RC_PERM = {
  read: "report_card.read",
  remark: "report_card.remark",
  generate: "report_card.generate",
  approve: "report_card.approve",
  marksRead: "marks.read",
  examManage: "exam.manage",
  structure: "tenant.structure.manage",
} as const;

export const RC_KEYS = {
  all: ["staff", "report-cards"] as const,
  schemes: ["staff", "report-cards", "schemes"] as const,
  classSchemes: (yearId: string) => ["staff", "report-cards", "class-schemes", yearId] as const,
  results: (sectionId: string, period: string) =>
    ["staff", "report-cards", "results", sectionId, period] as const,
  remarks: (sectionId: string, period: string) =>
    ["staff", "report-cards", "remarks", sectionId, period] as const,
  readiness: (sectionId: string, period: string) =>
    ["staff", "report-cards", "readiness", sectionId, period] as const,
  batch: (batchId: string) => ["staff", "report-cards", "batch", batchId] as const,
  batches: ["staff", "report-cards", "batches"] as const,
  settings: ["staff", "report-cards", "settings"] as const,
  exams: (yearId: string) => ["staff", "report-cards", "exams", yearId] as const,
};

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

export function useSchemes(enabled: boolean): Loadable<S["AssessmentSchemesOut"]> {
  const api = useBffClient("staff");
  return useApiQuery(RC_KEYS.schemes, () => unwrap(api.GET("/api/v1/assessment-schemes")), {
    enabled,
  });
}

export function useClassSchemes(yearId: string | null): Loadable<ClassSchemes> {
  const api = useBffClient("staff");
  return useApiQuery(
    RC_KEYS.classSchemes(yearId ?? ""),
    () =>
      unwrap(
        api.GET("/api/v1/academic-years/{year_id}/assessment-schemes", {
          params: { path: { year_id: yearId ?? "" } },
        }),
      ),
    { enabled: yearId !== null },
  );
}

export function useYearExams(yearId: string | null, enabled: boolean): Loadable<readonly Exam[]> {
  const api = useBffClient("staff");
  return useApiQuery(
    RC_KEYS.exams(yearId ?? ""),
    () =>
      unwrap(api.GET("/api/v1/exams", { params: { query: { academic_year_id: yearId ?? "" } } })),
    { enabled: enabled && yearId !== null },
  );
}

export function useResults(sectionId: string, period: string): Loadable<SectionResults> {
  const api = useBffClient("staff");
  return useApiQuery(
    RC_KEYS.results(sectionId, period),
    () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/results", {
          params: { path: { section_id: sectionId }, query: period ? { period } : {} },
        }),
      ),
    { enabled: sectionId !== "" },
  );
}

export function useRemarks(sectionId: string, period: string, enabled: boolean): Loadable<Remarks> {
  const api = useBffClient("staff");
  return useApiQuery(
    RC_KEYS.remarks(sectionId, period),
    () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/report-card-remarks", {
          params: { path: { section_id: sectionId }, query: { period } },
        }),
      ),
    { enabled: enabled && sectionId !== "" && period !== "" },
  );
}

export function useReadiness(
  sectionId: string,
  period: string,
  enabled: boolean,
): Loadable<Readiness> {
  const api = useBffClient("staff");
  return useApiQuery(
    RC_KEYS.readiness(sectionId, period),
    () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/report-cards/readiness", {
          params: { path: { section_id: sectionId }, query: { period } },
        }),
      ),
    { enabled: enabled && sectionId !== "" && period !== "" },
  );
}

/**
 * Pause before reading an approved batch again while the print workers make its card PDFs
 * (2 s, 3 s, 4.5 s … at most 15 s; XO-03; FR-RC-018). Tests shorten it.
 */
let batchPollDelay: (attempt: number) => number = runPollDelay;
export function setBatchPollDelayForTesting(delay: ((attempt: number) => number) | null) {
  batchPollDelay = delay ?? runPollDelay;
}

/** True while an approved batch still has a card whose PDF is being made. */
export function pdfsPending(batch: Batch | undefined): boolean {
  return batch?.status === "approved" && batch.items.some((card) => card.pdf_status === "queued");
}

export function useBatch(batchId: string | null): Loadable<Batch> {
  const api = useBffClient("staff");
  const polls = useRef(0);
  return useApiQuery(
    RC_KEYS.batch(batchId ?? ""),
    (context) =>
      unwrap(
        api.GET("/api/v1/report-card-batches/{batch_id}", {
          // The PDF polls after approval are passive (XB-07).
          headers: pollHeaders(context),
          params: { path: { batch_id: batchId ?? "" } },
        }),
      ),
    {
      enabled: batchId !== null,
      // Approving queues one PDF per card on the print workers: read the batch again until
      // every card shows ready or failed, so Download appears without a reload.
      refetchInterval: (current) => {
        if (!pdfsPending(current)) {
          polls.current = 0;
          return false;
        }
        polls.current += 1;
        return batchPollDelay(polls.current - 1);
      },
    },
  );
}

export function useCardSettings(enabled: boolean): Loadable<CardSettings> {
  const api = useBffClient("staff");
  return useApiQuery(RC_KEYS.settings, () => unwrap(api.GET("/api/v1/report-cards/settings")), {
    enabled,
  });
}

export function setClassScheme(
  api: ApiClient,
  yearId: string,
  classId: string,
  body: S["ClassSchemeWrite"],
  version: number,
): Promise<ClassScheme> {
  return unwrap(
    api.PUT("/api/v1/academic-years/{year_id}/classes/{class_id}/assessment-scheme", {
      params: { path: { year_id: yearId, class_id: classId } },
      headers: { "If-Match": ifMatch(version) },
      body,
    }),
  );
}

export function setExamAssessment(
  api: ApiClient,
  exam: Exam,
  schemeKey: string | null,
  examType: string | null,
): Promise<Exam> {
  return unwrap(
    api.PUT("/api/v1/exams/{exam_id}/assessment", {
      params: { path: { exam_id: exam.id } },
      headers: { "If-Match": ifMatch(exam.version) },
      body: { scheme_key: schemeKey, exam_type: examType },
    }),
  );
}

export function saveRemarks(
  api: ApiClient,
  sectionId: string,
  period: string,
  entries: readonly RemarkEntry[],
): Promise<RemarksWriteOut> {
  return unwrap(
    api.PUT("/api/v1/sections/{section_id}/report-card-remarks", {
      params: { path: { section_id: sectionId } },
      body: { period, entries: [...entries] },
    }),
  );
}

/**
 * ADR-0065 (FR-RC-031..FR-RC-050): suggestions for the remarks grid from the school's phrase bank
 * and, when the school uses AI, its rewrite. Nothing is saved: the teacher accepts or edits each
 * one and saves the remarks as usual.
 */
export function draftRemarks(
  api: ApiClient,
  sectionId: string,
  period: string,
  useAi: boolean,
): Promise<RemarkDrafts> {
  return unwrap(
    api.POST("/api/v1/sections/{section_id}/report-card-remarks/drafts", {
      params: { path: { section_id: sectionId } },
      body: { period, use_ai: useAi },
    }),
  );
}

export function lockExam(api: ApiClient, examId: string): Promise<Exam> {
  return unwrap(
    api.POST("/api/v1/exams/{exam_id}/lock", { params: { path: { exam_id: examId } } }),
  );
}

export function generateCards(
  api: ApiClient,
  sectionId: string,
  period: string,
  idempotencyKey: string,
): Promise<Batch> {
  return unwrap(
    api.POST("/api/v1/sections/{section_id}/report-cards", {
      params: { path: { section_id: sectionId } },
      headers: { "Idempotency-Key": idempotencyKey },
      body: { period },
    }),
  );
}

export function approveBatch(api: ApiClient, batch: Batch): Promise<Batch> {
  return unwrap(
    api.POST("/api/v1/report-card-batches/{batch_id}/approve", {
      params: { path: { batch_id: batch.id } },
      headers: { "If-Match": ifMatch(batch.version) },
    }),
  );
}

export function retryPdf(api: ApiClient, cardId: string): Promise<Card> {
  return unwrap(
    api.POST("/api/v1/report-cards/{card_id}/render", { params: { path: { card_id: cardId } } }),
  );
}

export function downloadUrl(api: ApiClient, cardId: string): Promise<S["ReportCardDownloadOut"]> {
  return unwrap(
    api.GET("/api/v1/report-cards/{card_id}/download-url", {
      params: { path: { card_id: cardId } },
    }),
  );
}

export function saveCardSettings(
  api: ApiClient,
  body: S["ReportCardSettingsIn"],
  version: number,
): Promise<CardSettings> {
  return unwrap(
    api.PUT("/api/v1/report-cards/settings", {
      headers: { "If-Match": ifMatch(version) },
      body,
    }),
  );
}

export function batchPrintHref(batchId: string): string {
  return `/bff/api/v1/report-card-batches/${batchId}/print`;
}

export function cardPrintHref(cardId: string): string {
  return `/bff/api/v1/report-cards/${cardId}/print`;
}

/** The weights a class keeps when nothing is typed: its stored ones, else the defaults. */
export function weightsFor(
  scheme: AssessmentScheme,
  current: Readonly<Record<string, number>>,
): Record<string, number> {
  const out: Record<string, number> = {};
  for (const c of scheme.components) out[c.key] = current[c.key] ?? c.weight;
  return out;
}

export type WeightProblem = "bounds" | "total";

/** The same checks as the API (FR-MRK-043): each weight within bounds, together 100. */
export function weightProblem(
  scheme: AssessmentScheme,
  weights: Readonly<Record<string, number>>,
): WeightProblem | null {
  for (const c of scheme.components) {
    const w = weights[c.key];
    if (w === undefined || !Number.isInteger(w) || w < c.min_weight || w > c.max_weight) {
      return "bounds";
    }
  }
  const total = scheme.components.reduce((sum, c) => sum + (weights[c.key] ?? 0), 0);
  return total === 100 ? null : "total";
}

/**
 * Remarks whose text differs from the stored one (empty clears). `origins`: the remarks that
 * started from a draft (ADR-0065, FR-RC-040), recorded in the save's audit event.
 */
export function changedRemarks(
  data: Remarks,
  drafts: Readonly<Record<string, string>>,
  origins: Readonly<Record<string, DraftSource>> = {},
): RemarkEntry[] {
  const out: RemarkEntry[] = [];
  for (const row of data.students) {
    const id = row.student.student_id;
    const draft = drafts[id];
    if (draft === undefined) continue;
    const text = draft.trim();
    if (text === (row.remark ?? "")) continue;
    const entry: RemarkEntry = {
      student_id: id,
      remark: text === "" ? null : text,
      expected_version: row.version,
    };
    const origin = origins[id];
    if (origin !== undefined && text !== "") entry.from_draft = origin;
    out.push(entry);
  }
  return out;
}

/**
 * "72.4%" for the API's decimal "72.35": one decimal, rounded half up on the decimal digits
 * like the card PDF (FR-RC-006, FR-MRK-005). Never `Number(v).toFixed(1)`, which rounds the
 * binary float and prints 72.35 as 72.3.
 */
export function resultPercent(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const match = /^(\d+)(?:\.(\d*))?$/.exec(String(value).trim());
  if (!match) return "—";
  const frac = match[2] ?? "";
  // Tenths as a whole number, then half up on the hundredths digit.
  let tenths = Number(match[1]) * 10 + Number(frac.charAt(0) || "0");
  if (Number(frac.charAt(1) || "0") >= 5) tenths += 1;
  return `${Math.floor(tenths / 10)}.${tenths % 10}%`;
}
