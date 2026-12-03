"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import { useStructureLists, useYearSections } from "@/features/academic-structure/data";
import { unwrap, useApiQuery, useBffClient, ApiError } from "@/lib/bff/query";
import { untilAnswered } from "@/lib/bff/until-answered";
import type { Loadable } from "@/lib/loadable";
import * as z from "@/lib/zod";

/**
 * Parent-teacher meetings (wave F7; FR-PTM-001..FR-PTM-030) through the BFF. `ptm.manage`
 * plans meetings and slots; `ptm.attendance` ticks who came; `ptm.read` sees meetings and makes
 * the section pack; `message.send` sends the WhatsApp invitation after its preview. These values
 * only decide what the screens offer; the API checks every call (404 outside the caller's
 * sections). Staff assign every slot: parents never book (ADR-0046).
 */

type S = components["schemas"];
export type PtmEvent = S["PtmEventOut"];
export type PtmEvents = S["PtmEventsOut"];
export type PtmSectionSummary = S["PtmSectionSummaryOut"];
export type PtmSection = S["PtmSectionOut"];
export type PtmStudent = S["PtmStudentOut"];
export type PtmPackFile = S["PtmPackFileOut"];
export type InvitePreview = S["PtmInvitePreviewOut"];
export type InviteResult = S["PtmInviteOut"];
export type InviteLog = S["PtmInviteLogOut"];
/** Wave F9 (FR-PTM-031..038): telling invited families that the meeting is cancelled. */
export type CancellationPreview = S["PtmCancellationPreviewOut"];
export type CancellationResult = S["PtmCancellationOut"];
export type PtmPeriod = "T1" | "T2" | "T3" | "T4" | "annual";

export const PTM_PERM = {
  read: "ptm.read",
  manage: "ptm.manage",
  attendance: "ptm.attendance",
  send: "message.send",
} as const;

export const PERIODS: readonly PtmPeriod[] = ["T1", "T2", "T3", "T4", "annual"];

export const PTM_KEYS = {
  all: ["staff", "ptm"] as const,
  events: ["staff", "ptm", "events"] as const,
  event: (id: string) => ["staff", "ptm", "event", id] as const,
  section: (id: string, sectionId: string) => ["staff", "ptm", "section", id, sectionId] as const,
  invites: (id: string) => ["staff", "ptm", "invites", id] as const,
  cancellation: (id: string) => ["staff", "ptm", "cancellation", id] as const,
  packFile: (exportId: string) => ["staff", "ptm", "pack-file", exportId] as const,
};

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

/** `"10:30:00"` → `"10:30 am"` (the times parents read in the invitation). */
export function formatSlot(value: string | null | undefined): string {
  if (!value) return "";
  const [h = "0", m = "0"] = value.split(":");
  const hour = Number(h);
  const minute = Number(m);
  if (!Number.isFinite(hour) || !Number.isFinite(minute)) return value;
  return `${hour % 12 || 12}:${String(minute).padStart(2, "0")} ${hour < 12 ? "am" : "pm"}`;
}

/** `"10:30:00"` → `"10:30"` (what a time field and the API's write body take). */
export function hhmm(value: string): string {
  return value.slice(0, 5);
}

/** Today's IST date as YYYY-MM-DD (the meeting day decides when attendance opens). */
export function todayIst(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

export function meetingOpen(event: Pick<PtmEvent, "held_on" | "status">, today = todayIst()) {
  return event.status === "planned" && event.held_on <= today;
}

/** Families per section summed over the sections the caller reaches. */
export function totals(sections: readonly PtmSectionSummary[]) {
  return sections.reduce(
    (sum, s) => ({
      students: sum.students + s.students,
      slots: sum.slots + s.slots,
      came: sum.came + s.came,
    }),
    { students: 0, slots: 0, came: 0 },
  );
}

/** Slots whose time differs from the stored one (the "Save times" body). */
export function changedSlots(
  students: readonly PtmStudent[],
  drafts: Readonly<Record<string, string>>,
): S["PtmSlotEntryIn"][] {
  const out: S["PtmSlotEntryIn"][] = [];
  for (const s of students) {
    const draft = drafts[s.student_id];
    if (draft === undefined || draft === "") continue;
    if (s.starts_at && hhmm(s.starts_at) === hhmm(draft)) continue;
    out.push({
      student_id: s.student_id,
      starts_at: hhmm(draft),
      expected_version: s.slot_version ?? null,
    });
  }
  return out;
}

export type Came = "yes" | "no" | "unset";

export function cameOf(attended: boolean | null | undefined): Came {
  if (attended === true) return "yes";
  if (attended === false) return "no";
  return "unset";
}

/** Ticks that differ from the stored attendance (the "Save attendance" body). */
export function changedAttendance(
  students: readonly PtmStudent[],
  drafts: Readonly<Record<string, Came>>,
): S["PtmAttendanceEntryIn"][] {
  const out: S["PtmAttendanceEntryIn"][] = [];
  for (const s of students) {
    const draft = drafts[s.student_id];
    if (draft === undefined || s.slot_id === null || draft === cameOf(s.attended)) continue;
    out.push({
      student_id: s.student_id,
      attended: draft === "unset" ? null : draft === "yes",
      expected_version: s.slot_version ?? null,
    });
  }
  return out;
}

const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

/** The plan dialog's fields (the API checks the same rules and the school year). */
export const planSchema = z
  .object({
    title: z.string().min(1, { error: "required" }).max(120, { error: "tooLong" }),
    period: z.enum(["T1", "T2", "T3", "T4", "annual"], { error: "chooseOption" }),
    held_on: z
      .string()
      .min(1, { error: "required" })
      .regex(/^\d{4}-\d{2}-\d{2}$/, { error: "invalid" }),
    starts_at: z.string().regex(TIME, { error: "invalid" }),
    ends_at: z.string().regex(TIME, { error: "invalid" }),
    slot_minutes: z.coerce
      .number({ error: "invalidNumber" })
      .int({ error: "invalidNumber" })
      .min(5, { error: "invalidNumber" })
      .max(60, { error: "invalidNumber" }),
    section_ids: z.array(z.string()).min(1, { error: "chooseSections" }),
  })
  .refine((v) => v.ends_at > v.starts_at, { path: ["ends_at"], error: "endAfterStart" });
export type PlanInput = z.output<typeof planSchema>;

export function planBody(input: PlanInput): S["PtmEventWrite"] {
  return {
    title: input.title.trim(),
    period: input.period,
    held_on: input.held_on,
    starts_at: input.starts_at,
    ends_at: input.ends_at,
    slot_minutes: input.slot_minutes,
    section_ids: [...input.section_ids],
  };
}

// --- reads ------------------------------------------------------------------------------------

/** Active sections of the current academic year, "Class IX A" style, in class order. */
export function useCurrentSections(): {
  sections: readonly { id: string; label: string }[];
  loading: boolean;
} {
  const { years, classes } = useStructureLists();
  const current =
    years.status === "ready" ? (years.data.find((y) => y.is_current)?.id ?? null) : null;
  const sections = useYearSections(current);
  if (classes.status !== "ready" || sections.status !== "ready") {
    return { sections: [], loading: years.status === "loading" || current !== null };
  }
  const byId = new Map(classes.data.map((c) => [c.id, c]));
  return {
    loading: false,
    sections: sections.data
      .filter((s) => !s.archived_at)
      .map((s) => ({
        id: s.id,
        label: `${byId.get(s.class_id)?.display_en ?? ""} ${s.name}`.trim(),
        order: byId.get(s.class_id)?.sort_order ?? 0,
      }))
      .sort((a, b) => a.order - b.order || a.label.localeCompare(b.label))
      .map(({ id, label }) => ({ id, label })),
  };
}

export function usePtmEvents(enabled: boolean): Loadable<PtmEvents> {
  const api = useBffClient("staff");
  return useApiQuery(PTM_KEYS.events, () => unwrap(api.GET("/api/v1/ptm-events")), { enabled });
}

export function usePtmEvent(id: string): Loadable<PtmEvent> {
  const api = useBffClient("staff");
  return useApiQuery(PTM_KEYS.event(id), () =>
    unwrap(api.GET("/api/v1/ptm-events/{ptm_id}", { params: { path: { ptm_id: id } } })),
  );
}

export function usePtmSection(id: string, sectionId: string): Loadable<PtmSection> {
  const api = useBffClient("staff");
  return useApiQuery(
    PTM_KEYS.section(id, sectionId),
    () =>
      unwrap(
        api.GET("/api/v1/ptm-events/{ptm_id}/sections/{section_id}", {
          params: { path: { ptm_id: id, section_id: sectionId } },
        }),
      ),
    { enabled: sectionId !== "" },
  );
}

export function useInviteLog(id: string, enabled: boolean): Loadable<InviteLog> {
  const api = useBffClient("staff");
  return useApiQuery(
    PTM_KEYS.invites(id),
    () =>
      unwrap(
        api.GET("/api/v1/ptm-events/{ptm_id}/invitations", { params: { path: { ptm_id: id } } }),
      ),
    { enabled },
  );
}

// --- writes -----------------------------------------------------------------------------------

export function createEvent(api: ApiClient, input: PlanInput, key: string): Promise<PtmEvent> {
  return unwrap(
    api.POST("/api/v1/ptm-events", {
      headers: { "Idempotency-Key": key },
      body: planBody(input),
    }),
  );
}

export function updateEvent(
  api: ApiClient,
  event: PtmEvent,
  changes: Partial<S["PtmEventUpdate"]>,
): Promise<PtmEvent> {
  const body: S["PtmEventUpdate"] = {
    title: event.title,
    period: event.period,
    held_on: event.held_on,
    starts_at: hhmm(event.starts_at),
    ends_at: hhmm(event.ends_at),
    slot_minutes: event.slot_minutes,
    section_ids: event.sections.map((s) => s.section_id),
    attendance_from: event.attendance_from,
    attendance_to: event.attendance_to,
    status: event.status,
    ...changes,
  };
  return unwrap(
    api.PUT("/api/v1/ptm-events/{ptm_id}", {
      params: { path: { ptm_id: event.id } },
      headers: { "If-Match": ifMatch(event.version) },
      body,
    }),
  );
}

export function makeSlots(
  api: ApiClient,
  id: string,
  sectionId: string,
  replace: boolean,
  key: string,
): Promise<PtmSection> {
  return unwrap(
    api.POST("/api/v1/ptm-events/{ptm_id}/sections/{section_id}/slots", {
      params: { path: { ptm_id: id, section_id: sectionId } },
      headers: { "Idempotency-Key": key },
      body: { replace },
    }),
  );
}

export function saveSlots(
  api: ApiClient,
  id: string,
  sectionId: string,
  entries: S["PtmSlotEntryIn"][],
): Promise<PtmSection> {
  return unwrap(
    api.PUT("/api/v1/ptm-events/{ptm_id}/sections/{section_id}/slots", {
      params: { path: { ptm_id: id, section_id: sectionId } },
      body: { entries },
    }),
  );
}

export function saveAttendance(
  api: ApiClient,
  id: string,
  sectionId: string,
  entries: S["PtmAttendanceEntryIn"][],
): Promise<PtmSection> {
  return unwrap(
    api.PUT("/api/v1/ptm-events/{ptm_id}/sections/{section_id}/attendance", {
      params: { path: { ptm_id: id, section_id: sectionId } },
      body: { entries },
    }),
  );
}

export function requestPack(
  api: ApiClient,
  id: string,
  sectionId: string,
  key: string,
): Promise<PtmPackFile> {
  return unwrap(
    api.POST("/api/v1/ptm-events/{ptm_id}/sections/{section_id}/pack", {
      params: { path: { ptm_id: id, section_id: sectionId } },
      headers: { "Idempotency-Key": key },
      body: { include_report_cards: true },
    }),
  );
}

export function previewInvites(
  api: ApiClient,
  id: string,
  sectionIds: readonly string[] | null,
): Promise<InvitePreview> {
  return unwrap(
    api.POST("/api/v1/ptm-events/{ptm_id}/invitations/preview", {
      params: { path: { ptm_id: id } },
      body: sectionIds ? { section_ids: [...sectionIds] } : {},
    }),
  );
}

export function sendInvites(
  api: ApiClient,
  id: string,
  preview: InvitePreview,
  sectionIds: readonly string[] | null,
  key: string,
): Promise<InviteResult> {
  return untilAnswered(() =>
    unwrap(
      api.POST("/api/v1/ptm-events/{ptm_id}/invitations", {
        params: { path: { ptm_id: id } },
        headers: { "Idempotency-Key": key },
        body: {
          preview_token: preview.preview_token,
          ...(sectionIds ? { section_ids: [...sectionIds] } : {}),
        },
      }),
    ),
  );
}

export function previewCancellation(api: ApiClient, id: string): Promise<CancellationPreview> {
  return unwrap(
    api.POST("/api/v1/ptm-events/{ptm_id}/cancellation-message/preview", {
      params: { path: { ptm_id: id } },
    }),
  );
}

export function sendCancellation(
  api: ApiClient,
  id: string,
  preview: CancellationPreview,
  key: string,
): Promise<CancellationResult> {
  return untilAnswered(() =>
    unwrap(
      api.POST("/api/v1/ptm-events/{ptm_id}/cancellation-message", {
        params: { path: { ptm_id: id } },
        headers: { "Idempotency-Key": key },
        body: { preview_token: preview.preview_token },
      }),
    ),
  );
}

/**
 * These calls have no form fields to mark, so a 422's first problem (e.g. `no_slot`) is shown by
 * its own text under `ptm.errors` instead of "check the highlighted fields".
 */
export function firstProblem(error: unknown): unknown {
  if (!(error instanceof ApiError) || error.status !== 422) return error;
  const code = error.problem.errors?.[0]?.code;
  return typeof code === "string" ? new ApiError(422, code, error.problem) : error;
}
