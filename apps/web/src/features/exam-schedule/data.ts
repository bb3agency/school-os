import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";
import * as z from "@/lib/zod";

/**
 * Internal exam schedule, rooms, seating plans, hall tickets and invigilation (wave F10;
 * ADR-0074; FR-EXM-001..FR-EXM-046). The school's own exams only, never a class timetable.
 * Hall tickets never check fees (owner decision D16). The calls go through the BFF client.
 */

type S = components["schemas"];
export type Exam = S["ExamOut"];
export type ExamSchedule = S["ExamScheduleOut"];
export type ScheduleEntry = S["ScheduleEntryOut"];
export type ScheduleEntryIn = S["ScheduleEntryIn"];
export type ExamSession = S["SessionOut"];
export type SessionKey = ExamSession["session"];
export type ClassSubjects = S["ExamClassOut"];
export type Room = S["RoomOut"];
export type SeatingPlan = S["SeatingPlanOut"];
export type PlanRoom = S["PlanRoomOut"];
export type Seat = S["SeatOut"];
export type Invigilator = S["InvigilatorOut"];
export type MyDuty = S["MyDutyOut"];
export type HallTicketFile = S["HallTicketFileOut"];

export const SCHEDULE_READ = "exam.schedule.read";
export const SCHEDULE_MANAGE = "exam.schedule.manage";

export const EXAM_KEYS = {
  all: ["staff", "exam-schedule"] as const,
  exams: ["staff", "exam-schedule", "exams"] as const,
  schedule: (examId: string) => ["staff", "exam-schedule", "schedule", examId] as const,
  rooms: ["staff", "exam-schedule", "rooms"] as const,
  plan: (planId: string) => ["staff", "exam-schedule", "plan", planId] as const,
  invigilators: ["staff", "exam-schedule", "invigilators"] as const,
  mine: ["staff", "exam-schedule", "mine"] as const,
};

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

export const examApi = {
  exams: (api: ApiClient) => unwrap(api.GET("/api/v1/exams", {})),
  schedule: (api: ApiClient, examId: string) =>
    unwrap(api.GET("/api/v1/exams/{exam_id}/schedule", { params: { path: { exam_id: examId } } })),
  rooms: (api: ApiClient) => unwrap(api.GET("/api/v1/exam-rooms", {})),
  plan: (api: ApiClient, planId: string) =>
    unwrap(
      api.GET("/api/v1/seating-plans/{seating_plan_id}", {
        params: { path: { seating_plan_id: planId } },
      }),
    ),
  invigilators: (api: ApiClient) => unwrap(api.GET("/api/v1/exam-invigilators", {})),
  mine: (api: ApiClient) => unwrap(api.GET("/api/v1/invigilation-duties/mine", {})),
};

// --- schedule grid ------------------------------------------------------------------------

/** One cell of the grid (class x subject) as the form holds it; empty date = no paper. */
export interface Cell {
  id: string | null;
  version: number | null;
  class_id: string;
  subject_id: string;
  sits_on: string;
  session: SessionKey;
  starts_at: string;
  ends_at: string;
}

export function cellKey(classId: string, subjectId: string): string {
  return `${classId}:${subjectId}`;
}

/** "09:30:00" -> "09:30" for a time input. */
export function hhmm(value: string | null | undefined): string {
  return value ? value.slice(0, 5) : "";
}

/** The grid's cells from the saved schedule (one per class and subject; a retired subject is
 * listed while it has a paper). */
export function gridCells(schedule: ExamSchedule): Map<string, Cell> {
  const saved = new Map(schedule.entries.map((e) => [cellKey(e.class_id, e.subject_id), e]));
  const out = new Map<string, Cell>();
  for (const klass of schedule.classes) {
    for (const subject of klass.subjects) {
      const key = cellKey(klass.class_id, subject.id);
      const e = saved.get(key);
      out.set(key, {
        id: e?.id ?? null,
        version: e?.version ?? null,
        class_id: klass.class_id,
        subject_id: subject.id,
        sits_on: e?.sits_on ?? "",
        session: e?.session ?? "FN",
        starts_at: hhmm(e?.starts_at),
        ends_at: hhmm(e?.ends_at),
      });
    }
  }
  return out;
}

/**
 * One class's dates put on the same subjects (same code) of the other classes, where no date is
 * set yet (FR-UI-095): most schools write Mathematics for the whole school on one morning. A date
 * already there is never replaced, and nothing is saved until the date sheet is.
 */
export function copyDates(
  cells: ReadonlyMap<string, Cell>,
  schedule: Pick<ExamSchedule, "classes">,
  fromClass: string,
): { cells: Map<string, Cell>; copied: number } {
  const from = new Map<string, Cell>();
  for (const subject of schedule.classes.find((c) => c.class_id === fromClass)?.subjects ?? []) {
    const cell = cells.get(cellKey(fromClass, subject.id));
    if (cell?.sits_on) from.set(subject.code.toUpperCase(), cell);
  }
  const out = new Map(cells);
  let copied = 0;
  for (const klass of schedule.classes) {
    if (klass.class_id === fromClass) continue;
    for (const subject of klass.subjects) {
      const source = from.get(subject.code.toUpperCase());
      const key = cellKey(klass.class_id, subject.id);
      const cell = cells.get(key);
      if (!source || !cell || cell.sits_on || subject.retired) continue;
      const { sits_on, session, starts_at, ends_at } = source;
      out.set(key, { ...cell, sits_on, session, starts_at, ends_at });
      copied += 1;
    }
  }
  return { cells: out, copied };
}

/**
 * The body of PUT /exams/{id}/schedule from the grid: a cell with a date is a paper; papers of
 * classes the caller cannot see are not in the grid and so are never sent (school-wide only).
 */
export function scheduleBody(cells: Iterable<Cell>): ScheduleEntryIn[] {
  const out: ScheduleEntryIn[] = [];
  for (const c of cells) {
    if (!c.sits_on) continue;
    out.push({
      ...(c.id ? { id: c.id, expected_version: c.version } : {}),
      class_id: c.class_id,
      subject_id: c.subject_id,
      sits_on: c.sits_on,
      session: c.session,
      ...(c.starts_at ? { starts_at: c.starts_at } : {}),
      ...(c.ends_at ? { ends_at: c.ends_at } : {}),
    });
  }
  return out;
}

/** The save replaces the whole date sheet; `version` (as read) makes the API refuse it when
 * someone else added, changed or removed a paper since (412 `schedule_changed`). */
export function saveSchedule(
  api: ApiClient,
  examId: string,
  version: string,
  cells: Iterable<Cell>,
) {
  return unwrap(
    api.PUT("/api/v1/exams/{exam_id}/schedule", {
      params: { path: { exam_id: examId } },
      body: { expected_schedule_version: version, entries: scheduleBody(cells) },
    }),
  );
}

// --- rooms ----------------------------------------------------------------------------------

const count = (max: number) =>
  z.coerce
    .number({ error: "invalidNumber" })
    .int({ error: "invalidNumber" })
    .min(1, { error: "invalidNumber" })
    .max(max, { error: "invalidNumber" });

export const roomFormSchema = z.object({
  name: z.string().trim().min(1, { error: "required" }).max(60, { error: "tooLong" }),
  bench_rows: count(40),
  bench_columns: count(12),
  seats_per_bench: count(3),
});
export type RoomInput = z.output<typeof roomFormSchema>;

export function capacityOf(input: {
  bench_rows: number;
  bench_columns: number;
  seats_per_bench: number;
}): number {
  return input.bench_rows * input.bench_columns * input.seats_per_bench;
}

export function createRoom(api: ApiClient, input: RoomInput, key: string): Promise<Room> {
  return unwrap(
    api.POST("/api/v1/exam-rooms", { body: input, headers: { "Idempotency-Key": key } }),
  );
}

export function updateRoom(api: ApiClient, room: Room, input: RoomInput & { active: boolean }) {
  return unwrap(
    api.PUT("/api/v1/exam-rooms/{room_id}", {
      params: { path: { room_id: room.id } },
      body: input,
      headers: { "If-Match": ifMatch(room.version) },
    }),
  );
}

// --- seating plans ------------------------------------------------------------------------

export function makePlan(
  api: ApiClient,
  examId: string,
  session: { sits_on: string; session: SessionKey },
  roomIds: string[],
) {
  return unwrap(
    api.POST("/api/v1/exams/{exam_id}/seating-plans", {
      params: { path: { exam_id: examId } },
      body: { sits_on: session.sits_on, session: session.session, room_ids: roomIds },
    }),
  );
}

export interface SeatTarget {
  room_id: string;
  bench_row: number;
  bench_column: number;
  bench_seat: number;
}

export function moveSeat(api: ApiClient, plan: SeatingPlan, studentId: string, to: SeatTarget) {
  return unwrap(
    api.POST("/api/v1/seating-plans/{seating_plan_id}/seat-moves", {
      params: { path: { seating_plan_id: plan.id } },
      body: { student_id: studentId, ...to },
      headers: { "If-Match": ifMatch(plan.version) },
    }),
  );
}

export function lockPlan(api: ApiClient, plan: SeatingPlan) {
  return unwrap(
    api.POST("/api/v1/seating-plans/{seating_plan_id}/lock", {
      params: { path: { seating_plan_id: plan.id } },
      headers: { "If-Match": ifMatch(plan.version) },
    }),
  );
}

export const UNLOCK_MIN = 10;
export const unlockFormSchema = z.object({
  reason: z.string().trim().min(UNLOCK_MIN, { error: "tooShort" }).max(500, { error: "tooLong" }),
});

export function unlockPlan(api: ApiClient, plan: SeatingPlan, reason: string) {
  return unwrap(
    api.POST("/api/v1/seating-plans/{seating_plan_id}/unlock", {
      params: { path: { seating_plan_id: plan.id } },
      body: { reason },
      headers: { "If-Match": ifMatch(plan.version) },
    }),
  );
}

export function setInvigilators(
  api: ApiClient,
  plan: SeatingPlan,
  rooms: { room_id: string; membership_ids: string[] }[],
) {
  return unwrap(
    api.PUT("/api/v1/seating-plans/{seating_plan_id}/invigilators", {
      params: { path: { seating_plan_id: plan.id } },
      body: { rooms },
      headers: { "If-Match": ifMatch(plan.version) },
    }),
  );
}

/**
 * The seat grid of a plan room, front row first: one row per bench row, one cell per seat
 * column (bench by bench, seats A, B, C), each with the student sitting there, if any.
 */
export interface GridCell {
  target: SeatTarget;
  label: string;
  seat: Seat | null;
  benchStart: boolean;
}

const SEAT_LETTERS = "ABC";

export function seatLabel(t: SeatTarget, perBench: number): string {
  const base = `R${t.bench_row}-B${t.bench_column}`;
  return perBench === 1 ? base : `${base}-${SEAT_LETTERS[t.bench_seat - 1] ?? ""}`;
}

export function roomGrid(room: PlanRoom): GridCell[][] {
  const at = new Map(
    room.seats.map((s) => [`${s.bench_row}:${s.bench_column}:${s.bench_seat}`, s]),
  );
  const rows: GridCell[][] = [];
  for (let r = 1; r <= room.bench_rows; r += 1) {
    const row: GridCell[] = [];
    for (let c = 1; c <= room.bench_columns; c += 1) {
      for (let k = 1; k <= room.seats_per_bench; k += 1) {
        const target = { room_id: room.room_id, bench_row: r, bench_column: c, bench_seat: k };
        row.push({
          target,
          label: seatLabel(target, room.seats_per_bench),
          seat: at.get(`${r}:${c}:${k}`) ?? null,
          benchStart: k === 1 && c > 1,
        });
      }
    }
    rows.push(row);
  }
  return rows;
}

// --- prints ---------------------------------------------------------------------------------

export function hallTicketsHref(examId: string, sectionId: string): string {
  return `/bff/api/v1/exams/${encodeURIComponent(examId)}/sections/${encodeURIComponent(sectionId)}/hall-tickets/print`;
}

export function doorListsHref(planId: string): string {
  return `/bff/api/v1/seating-plans/${encodeURIComponent(planId)}/door-lists/print`;
}

export function dutyChartHref(examId: string): string {
  return `/bff/api/v1/exams/${encodeURIComponent(examId)}/duty-chart/print`;
}

export function requestHallTicketsPdf(
  api: ApiClient,
  examId: string,
  sectionId: string,
  key: string,
): Promise<HallTicketFile> {
  return unwrap(
    api.POST("/api/v1/exams/{exam_id}/sections/{section_id}/hall-tickets/pdf", {
      params: { path: { exam_id: examId, section_id: sectionId } },
      headers: { "Idempotency-Key": key },
    }),
  );
}

export function hallTicketsFile(
  api: ApiClient,
  exportId: string,
  headers: Record<string, string> = {},
) {
  return unwrap(
    api.GET("/api/v1/hall-ticket-files/{export_id}", {
      headers,
      params: { path: { export_id: exportId } },
    }),
  );
}

export function hallTicketsDownload(api: ApiClient, exportId: string) {
  return unwrap(
    api.GET("/api/v1/hall-ticket-files/{export_id}/download-url", {
      params: { path: { export_id: exportId } },
    }),
  );
}
