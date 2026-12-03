"use client";

import type { components } from "@schoolos/api-client";
import { useQuery } from "@tanstack/react-query";
import * as z from "@/lib/zod";
import { AuthRedirectError } from "@/lib/bff/fetch";
import type { ApiClient } from "@schoolos/api-client";
import { ApiError, NotAvailableError, toLoadable, unwrap, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";
import { AADHAAR_GROUP_SEPARATOR } from "@/lib/aadhaar";

/** Any 12 digits, ungrouped or 4-4-4 with the separators `lib/aadhaar` accepts (D52). */
const TWELVE_DIGITS = new RegExp(
  String.raw`(?<!\d)\d{4}(?:${AADHAAR_GROUP_SEPARATOR})?\d{4}(?:${AADHAAR_GROUP_SEPARATOR})?\d{4}(?!\d)`,
  "u",
);

/**
 * Student timeline and early warning (M5; US-1701..US-1709). Attendance and marks are school
 * records; notes, flags and timelines are restricted and purpose-limited (08 §4): the API shows
 * them only to the student's class teacher and the principal and audits every read. Flags come
 * from fixed rules, never AI, and every flag needs a person to act. These permission values only
 * decide what the screens offer; the API checks every call.
 */

export const PERM = {
  attendanceRead: "attendance.read",
  attendanceRecord: "attendance.record",
  examManage: "exam.manage",
  examUnlock: "exam.unlock",
  marksRead: "marks.read",
  marksRecord: "marks.record",
  // FT-02 (ADR-0060): marks of the allocated (section, subject) pairs only.
  marksSubjectRead: "marks.subject.read",
  marksSubjectRecord: "marks.subject.record",
  insightsRead: "insights.read",
  insightsNote: "insights.note",
  insightsAct: "insights.act",
  insightsManage: "insights.manage",
} as const;

type S = components["schemas"];
export type Flag = S["InsightFlagOut"];
export type FlagDetail = S["InsightFlagDetail"];
export type FlagAction = S["ActionOut"];
export type FlagStatus = Flag["status"];
export type FlagRule = Flag["rule"];
export type Indicator = Flag["indicator"];
export type Note = S["NoteOut"];
export type NoteCategory = Note["category"];
export type Summary = S["InsightSummaryOut"];
export type Settings = S["SettingsOut"];
export type RuleSetting = S["RuleSettingOut"];
export type Owner = S["OwnerOut"];
export type Timeline = S["TimelineOut"];
export type TimelineEntry = S["TimelineItem"];
export type AttendanceDay = S["AttendanceDayOut"];
export type AttendanceMonth = S["AttendanceMonthOut"];
export type AttendanceStatus = S["AttendanceEntryIn"]["status"];
export type AttendanceEntry = S["AttendanceEntryIn"];
export type AttendanceSheet = S["AttendanceSheetOut"];
export type DayAcross = S["DayAttendanceOut"];

/** FT-11 (FR-ATT-026): hours an unsent day may stay on the device when the API does not say. */
export const DEFAULT_DRAFT_KEEP_HOURS = 24;

/**
 * `draft_keep_hours` of the day (app/academics/config.yaml), kept within 1..72 hours.
 */
export function draftKeepHours(day: AttendanceDay): number {
  const value = day.draft_keep_hours;
  return typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= 72
    ? value
    : DEFAULT_DRAFT_KEEP_HOURS;
}
export type Exam = S["ExamOut"];
export type MarksGrid = S["MarksGridOut"];
export type MarkIn = S["MarkIn-Input"];
export type MarksSheet = S["MarksSheetOut"];
export type SheetIssue = S["SheetIssueOut"];
export type MarksColumn = S["MarksColumnOut"];
export type MyAllocations = S["MyAllocationsOut"];
export type ActionKind = S["ActionIn"]["kind"];
export type CloseReason = S["CloseIn"]["reason"];
export type EraseReason = S["EraseIn"]["reason"];

export const ATTENDANCE_STATUSES: readonly AttendanceStatus[] = [
  "present",
  "absent",
  "late",
  "half_day",
  "leave",
];
export const NOTE_CATEGORIES: readonly NoteCategory[] = ["positive", "observation", "concern"];
export const ACTION_KINDS: readonly ActionKind[] = [
  "talked_with_student",
  "called_parent",
  "met_parent",
  "home_visit",
  "remedial_support",
  "referred_counsellor",
  "referred_principal",
  "other",
];
export const CLOSE_REASONS: readonly CloseReason[] = [
  "improved",
  "support_in_place",
  "parent_informed",
  "no_concern",
  "student_left",
  "raised_in_error",
];
export const ERASE_REASONS: readonly EraseReason[] = ["parent_request", "entered_in_error"];
export const INDICATORS: readonly Indicator[] = ["attendance", "behaviour", "course"];

export interface Paged<T> {
  data: T[];
  next_cursor: string | null;
}

export interface FlagFilters {
  view: "mine" | "all";
  status: FlagStatus | "active";
  indicator: Indicator | "any";
  /** FR-EW-030: "review_due" lists the flags whose planned review has come. */
  due: "overdue" | "review_due" | "any";
}

export const KEYS = {
  all: ["staff", "insights"] as const,
  flags: ["staff", "insights", "flags"] as const,
  flagList: (filters: FlagFilters) => ["staff", "insights", "flags", "list", filters] as const,
  flag: (id: string) => ["staff", "insights", "flags", "detail", id] as const,
  owners: (id: string) => ["staff", "insights", "flags", "owners", id] as const,
  summary: ["staff", "insights", "summary"] as const,
  settings: ["staff", "insights", "settings"] as const,
  timeline: (studentId: string) => ["staff", "insights", "timeline", studentId] as const,
  attendance: ["staff", "attendance"] as const,
  day: (section: string, date: string) => ["staff", "attendance", "day", section, date] as const,
  dayAcross: (date: string) => ["staff", "attendance", "across", date] as const,
  month: (section: string, month: string) =>
    ["staff", "attendance", "month", section, month] as const,
  exams: ["staff", "exams"] as const,
  /** Prefix of every marks grid and marks history query (all sections and exams). */
  marksAll: ["staff", "marks"] as const,
  marks: (section: string, exam: string) => ["staff", "marks", section, exam] as const,
  marksHistory: (section: string, exam: string) =>
    ["staff", "marks", section, exam, "history"] as const,
  myAllocations: ["staff", "subject-allocations", "mine"] as const,
} as const;

/** `W/"3"` for If-Match (the API's ETag format). */
export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

/** Today in India (IST) as `YYYY-MM-DD`: attendance dates are IST calendar dates (FR-ATT-001). */
export function todayIst(now: Date = new Date()): string {
  return new Date(now.getTime() + 330 * 60_000).toISOString().slice(0, 10);
}

/** 1-based column number as a spreadsheet letter (1 → A, 27 → AA) for sheet problems. */
export function columnLetter(column: number): string {
  let n = column;
  let out = "";
  while (n > 0) {
    const rest = (n - 1) % 26;
    out = String.fromCharCode(65 + rest) + out;
    n = Math.floor((n - 1) / 26);
  }
  return out;
}

/** Letter shown in the month register (the paper register's codes). */
export const REGISTER_CODE: Record<AttendanceStatus, string> = {
  present: "P",
  absent: "A",
  late: "L",
  half_day: "HD",
  leave: "LV",
};

/** Days as the paper register writes them: 12½. */
export function registerDays(days: number): string {
  const whole = Math.floor(days);
  if (days === whole) return String(whole);
  return whole === 0 ? "½" : `${whole}½`;
}

/**
 * The evidence a rule saw, as ICU values for the "why" sentence. Numbers, codes and dates only
 * (the API never puts names or note text in evidence).
 */
export function evidenceValues(flag: Pick<Flag, "evidence">): Record<string, string | number> {
  const out: Record<string, string | number> = {};
  for (const [key, value] of Object.entries(flag.evidence ?? {})) {
    if (typeof value === "number" || typeof value === "string") out[key] = value;
  }
  return out;
}

function retry(count: number, error: unknown): boolean {
  return (
    count < 1 &&
    !(error instanceof NotAvailableError) &&
    !(error instanceof AuthRedirectError) &&
    !(error instanceof ApiError && error.status < 500)
  );
}

/** Flags per page of the list (cursor paging, docs/09 §2). */
export const FLAG_PAGE_SIZE = 100;

/** GET /insights/flags (soonest due first). */
export function useFlags(
  filters: FlagFilters,
  enabled: boolean,
  cursor?: string,
): Loadable<Paged<Flag>> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: [...KEYS.flagList(filters), cursor ?? null],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/insights/flags", {
          params: {
            query: {
              view: filters.view,
              limit: FLAG_PAGE_SIZE,
              ...(cursor ? { cursor } : {}),
              ...(filters.status !== "active" ? { status: filters.status } : {}),
              ...(filters.indicator !== "any" ? { indicator: filters.indicator } : {}),
              ...(filters.due !== "any" ? { due: filters.due } : {}),
            },
          },
        }),
      ),
    enabled,
    retry,
  });
  return toLoadable(query);
}

export function useFlag(id: string, enabled: boolean): Loadable<FlagDetail> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.flag(id),
    queryFn: () =>
      unwrap(api.GET("/api/v1/insights/flags/{flag_id}", { params: { path: { flag_id: id } } })),
    enabled,
    retry,
  });
  return toLoadable(query);
}

export function useOwners(id: string, enabled: boolean): Loadable<Owner[]> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.owners(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/insights/flags/{flag_id}/owners", {
          params: { path: { flag_id: id } },
        }),
      ),
    enabled,
    retry,
  });
  return toLoadable(query);
}

export function useSummary(enabled: boolean): Loadable<Summary> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.summary,
    queryFn: () => unwrap(api.GET("/api/v1/insights/summary")),
    enabled,
    retry,
  });
  return toLoadable(query);
}

export function useSettings(enabled: boolean): Loadable<Settings> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.settings,
    queryFn: () => unwrap(api.GET("/api/v1/insights/settings")),
    enabled,
    retry,
    staleTime: 60_000,
  });
  return toLoadable(query);
}

export function useTimeline(studentId: string, enabled: boolean): Loadable<Timeline> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.timeline(studentId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/students/{student_id}/timeline", {
          params: { path: { student_id: studentId } },
        }),
      ),
    enabled,
    retry,
  });
  return toLoadable(query);
}

export function useAttendanceDay(
  section: string,
  date: string,
  enabled: boolean,
): Loadable<AttendanceDay> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.day(section, date),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/attendance", {
          params: { path: { section_id: section }, query: { date } },
        }),
      ),
    enabled: enabled && section !== "" && date !== "",
    retry,
  });
  return toLoadable(query);
}

export function useAttendanceMonth(
  section: string,
  month: string,
  enabled: boolean,
): Loadable<AttendanceMonth> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.month(section, month),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/attendance/month", {
          params: { path: { section_id: section }, query: { month } },
        }),
      ),
    enabled: enabled && section !== "" && /^\d{4}-\d{2}$/.test(month),
    retry,
  });
  return toLoadable(query);
}

/** FR-FIT-084: the day across classes: each class's strength and who is away. */
export function useDayAcross(date: string, enabled: boolean): Loadable<DayAcross> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.dayAcross(date),
    queryFn: () => unwrap(api.GET("/api/v1/attendance/day", { params: { query: { date } } })),
    enabled: enabled && /^\d{4}-\d{2}-\d{2}$/.test(date),
    retry,
  });
  return toLoadable(query);
}

/** Exams of the current year, or of `yearId` (a year that is over; FR-YEAR-010). */
export function useExams(enabled: boolean, yearId = ""): Loadable<Exam[]> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: yearId ? [...KEYS.exams, yearId] : KEYS.exams,
    queryFn: () =>
      unwrap(
        yearId
          ? api.GET("/api/v1/exams", { params: { query: { academic_year_id: yearId } } })
          : api.GET("/api/v1/exams"),
      ),
    enabled,
    retry,
  });
  return toLoadable(query);
}

export function useMarks(section: string, exam: string, enabled: boolean): Loadable<MarksGrid> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.marks(section, exam),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/exams/{exam_id}/marks", {
          params: { path: { section_id: section, exam_id: exam } },
        }),
      ),
    enabled: enabled && section !== "" && exam !== "",
    retry,
  });
  return toLoadable(query);
}

/** FT-02 (FR-MRK-034): the subject teacher's own (section, subject) pairs this year. */
export function useMyAllocations(enabled: boolean): Loadable<MyAllocations> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.myAllocations,
    queryFn: () => unwrap(api.GET("/api/v1/subject-allocations/mine")),
    enabled,
    retry,
  });
  return toLoadable(query);
}

/**
 * The grid's subject columns (FR-MRK-033): the API's `columns` (catalogue subjects first), or
 * the stored subjects of an older answer.
 */
export function marksColumns(grid: MarksGrid): MarksColumn[] {
  if (grid.columns && grid.columns.length > 0) return grid.columns;
  return grid.subjects.map((subject) => ({
    subject,
    subject_id: null,
    code: null,
    max_marks: null,
    optional: false,
  }));
}

/** A student's mark for a column: by catalogue subject, else by name whatever its case. */
export function markFor(
  row: MarksGrid["students"][number],
  column: Pick<MarksColumn, "subject" | "subject_id">,
): MarksGrid["students"][number]["marks"][number] | undefined {
  const name = column.subject.toLowerCase();
  return row.marks.find(
    (mark) =>
      (column.subject_id != null && mark.subject_id === column.subject_id) ||
      mark.subject.toLowerCase() === name,
  );
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** A 12-digit number never goes into a note (the API refuses full Aadhaar numbers too). */
export function looksLikeAadhaar(text: string): boolean {
  return TWELVE_DIGITS.test(text);
}

const freeText = (max: number) =>
  z
    .string()
    .trim()
    .max(max, { error: "tooLong" })
    .refine((value) => !looksLikeAadhaar(value), { error: "noAadhaar" });

/** A behaviour note (FR-EW-010): category, date, 1..500 characters, never an Aadhaar number. */
export const noteSchema = z.object({
  category: z.enum(["positive", "observation", "concern"], { error: "chooseOption" }),
  noted_on: z.string().regex(ISO_DATE, { error: "invalidDate" }),
  text: freeText(500).refine((value) => value.length > 0, { error: "required" }),
});

/** An action on a flag (FR-EW-007): what was done, when, an optional note. */
export const actionSchema = z.object({
  kind: z.enum(ACTION_KINDS as [ActionKind, ...ActionKind[]], { error: "chooseOption" }),
  acted_on: z.string().regex(ISO_DATE, { error: "invalidDate" }),
  note: freeText(1000),
  // FT-13 (FR-EW-019): the next planned review; empty = none (an earlier one counts as held).
  review_on: z
    .union([z.literal(""), z.string().regex(ISO_DATE, { error: "invalidDate" })])
    .optional(),
});

/** FT-13 (FR-EW-019): the furthest a review may be planned (rules.yaml review_max_days). */
export const REVIEW_MAX_DAYS = 60;

/** An ISO date some calendar days after another (no time zone involved). */
export function addDays(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const out = new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, (d ?? 1) + days));
  return out.toISOString().slice(0, 10);
}

/** Closing a flag: a reason and an optional note. */
export const closeSchema = z.object({
  reason: z.enum(CLOSE_REASONS as [CloseReason, ...CloseReason[]], { error: "chooseOption" }),
  note: freeText(1000),
});

/** Raising a flag by hand (FR-EW-008): the indicator and an optional note. */
export const raiseSchema = z.object({
  indicator: z.enum(["attendance", "behaviour", "course"], { error: "chooseOption" }),
  note: freeText(1000),
});

/** Giving a flag to another eligible staff member (FR-EW-014). */
export const assignSchema = z.object({
  owner_membership_id: z.string().uuid({ error: "chooseOption" }),
});

/** Erasing a flag or note (FR-EW-014): why, from a fixed list. */
export const eraseSchema = z.object({
  reason: z.enum(ERASE_REASONS as [EraseReason, ...EraseReason[]], { error: "chooseOption" }),
});

/** A new exam of the current year (FR-MRK-001). */
export const examSchema = z.object({
  name: z.string().trim().min(1, { error: "required" }).max(80, { error: "tooLong" }),
  held_on: z.string().regex(ISO_DATE, { error: "invalidDate" }),
});

// --- FT-01 exam lock and marks history (FR-MRK-008..FR-MRK-015) ---------------------------------
/** The lock state of an exam (the lock fields of ExamOut, absent ones as null). */
export type ExamLock = {
  locked: boolean;
  locked_at: string | null;
  unlocked_at: string | null;
  unlock_reason: string | null;
};

/** Lock fields of an exam from the list or grid; a missing exam reads as unlocked. */
export function examLock(exam: Exam | undefined): ExamLock {
  return {
    locked: exam?.locked ?? false,
    locked_at: exam?.locked_at ?? null,
    unlocked_at: exam?.unlocked_at ?? null,
    unlock_reason: exam?.unlock_reason ?? null,
  };
}

/** Whether a mark of the grid was changed after the exam was first locked (FR-MRK-014). */
export function changedAfterLock(mark: S["MarkOut"]): boolean {
  return mark.changed_after_lock === true;
}

export type MarkChange = S["MarkChangeOut"];
export type MarksHistory = S["MarksHistoryOut"];

/** POST /exams/{id}/lock (exam.manage; FR-MRK-008). */
export async function lockExam(api: ApiClient, examId: string): Promise<Exam> {
  return unwrap(
    api.POST("/api/v1/exams/{exam_id}/lock", { params: { path: { exam_id: examId } } }),
  );
}

/** The reason the principal gives to unlock an exam (FR-MRK-010): 1..500 characters. */
export const unlockSchema = z.object({
  reason: freeText(500).refine((value) => value.length > 0, { error: "required" }),
});

/** POST /exams/{id}/unlock (exam.unlock: principal, step-up; FR-MRK-010). */
export async function unlockExam(api: ApiClient, examId: string, reason: string): Promise<Exam> {
  return unwrap(
    api.POST("/api/v1/exams/{exam_id}/unlock", {
      params: { path: { exam_id: examId } },
      body: { reason },
    }),
  );
}

/** GET /sections/{id}/exams/{id}/marks/history (marks.read; FR-MRK-013). */
export function useMarksHistory(
  section: string,
  exam: string,
  enabled: boolean,
): Loadable<MarksHistory> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: KEYS.marksHistory(section, exam),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/exams/{exam_id}/marks/history", {
          params: { path: { section_id: section, exam_id: exam } },
        }),
      ),
    enabled: enabled && section !== "" && exam !== "",
    retry,
  });
  return toLoadable(query);
}

// --- FP-09 parents' answers to absence messages (FR-MSG-071, FR-MSG-072) ------------------------
export type AbsenceReply = S["AbsenceReplyOut"];
export type AbsenceReplyCode = AbsenceReply["reply_code"];

export const REPLY_KEYS = {
  day: (section: string, date: string) =>
    ["staff", "absence-replies", "day", section, date] as const,
  student: (student: string, from: string, to: string) =>
    ["staff", "absence-replies", "student", student, from, to] as const,
} as const;

/**
 * GET /sections/{id}/absence-replies (attendance.read, scope): the tapped answers to a day's
 * absence messages, keyed by student. Empty where WhatsApp is not offered (404
 * module_unavailable) or the school has not turned replies on: the chips are extra, never a
 * reason to block the register.
 */
export function useDayReplies(
  section: string,
  date: string,
  enabled: boolean,
): Record<string, AbsenceReply> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: REPLY_KEYS.day(section, date),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/absence-replies", {
          params: { path: { section_id: section }, query: { on_date: date } },
        }),
      ),
    enabled: enabled && section !== "" && date !== "",
    retry,
  });
  const out: Record<string, AbsenceReply> = {};
  for (const item of query.data?.items ?? []) {
    // Two guardians may answer: a request for a call wins over "on leave".
    if (out[item.student_id]?.reply_code !== "call_me") out[item.student_id] = item;
  }
  return out;
}

/** GET /students/{id}/absence-replies (attendance.read, scope): answers between two dates. */
export function useStudentReplies(
  student: string,
  from: string,
  to: string,
  enabled: boolean,
): readonly AbsenceReply[] {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: REPLY_KEYS.student(student, from, to),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/students/{student_id}/absence-replies", {
          params: { path: { student_id: student }, query: { date_from: from, date_to: to } },
        }),
      ),
    enabled: enabled && student !== "" && from !== "" && to !== "" && from <= to,
    retry,
  });
  return query.data?.items ?? [];
}
