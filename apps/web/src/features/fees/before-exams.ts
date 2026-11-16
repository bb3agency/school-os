"use client";

import type { components } from "@schoolos/api-client";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";

/**
 * "Before exams" (FR-FEE-143..159; lead decision D89): the fees due before a chosen exam per
 * section, and the polite WhatsApp reminder wave. Information only: dues never stop a child from
 * sitting an exam or getting a hall ticket, report card or TC (D16). `finance.read` sees the
 * picture; sending the wave also needs `message.send`. The exam travels as a key
 * (`exam:<uuid>` or `calendar:<event key>`), never a name.
 */

type S = components["schemas"];
export type ExamChoice = S["ExamChoiceOut"];
export type ExamChoices = S["ExamChoicesOut"];
export type ExamDues = S["ExamDuesOut"];
export type ExamDuesSection = S["ExamDuesSectionRow"];
export type ExamWavePreview = S["ExamWavePreviewOut"];
export type ExamWaveSent = S["ExamWaveOut"];

export const BEFORE_EXAMS_PATH = "/api/v1/fees/before-exams";
export const BEFORE_EXAMS_LIST_PRINT = "/api/v1/fees/before-exams/print";
export const BEFORE_EXAMS_SUMMARY_PRINT = "/api/v1/fees/before-exams/summary/print";

export const BEFORE_EXAMS_KEYS = {
  all: ["staff", "fees", "before-exams"] as const,
  choices: ["staff", "fees", "before-exams", "choices"] as const,
  dues: (exam: string) => ["staff", "fees", "before-exams", "dues", exam] as const,
} as const;

/** The reason codes a wave preview can list, in the order they are shown. */
export const WAVE_STUDENT_REASONS = [
  "family_already_reminded",
  "below_minimum",
  "reminders_paused", // FM-09 (FR-FEE-252): the follow-up log paused the student's reminders
  "left_school",
  "no_guardian",
] as const;
export const WAVE_GUARDIAN_REASONS = [
  "no_optin",
  "opted_out",
  "optin_for_other_number",
  "no_mobile_number",
] as const;

export function useExamChoices(enabled: boolean): Loadable<ExamChoices> {
  const api = useBffClient("staff");
  return useApiQuery(
    BEFORE_EXAMS_KEYS.choices,
    () => unwrap(api.GET("/api/v1/fees/before-exams/exams")),
    { enabled },
  );
}

export function useExamDues(exam: string, enabled: boolean): Loadable<ExamDues> {
  const api = useBffClient("staff");
  return useApiQuery(
    BEFORE_EXAMS_KEYS.dues(exam),
    () => unwrap(api.GET("/api/v1/fees/before-exams", { params: { query: { exam } } })),
    { enabled: enabled && exam !== "" },
  );
}

/** A print page path with the exam key (encoded: own calendar keys carry a colon). */
export function printPath(path: string, exam: string): string {
  return `${path}?exam=${encodeURIComponent(exam)}`;
}
