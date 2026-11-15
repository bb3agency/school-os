import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";
import * as z from "@/lib/zod";

/**
 * Committees register (FC-05; FR-CMT-001..FR-CMT-030; ADR-0068): statutory and board-required
 * committees with members, terms, meetings, minutes and composition hints. The calls go through
 * the BFF client (CSRF, session and step-up handling).
 */

export const COMMITTEES_READ = "committees.read";
export const COMMITTEES_MANAGE = "committees.manage";
export const COMMITTEE_KEYS = {
  list: ["staff", "compliance", "committees"] as const,
  committee: (id: string) => ["staff", "compliance", "committees", id] as const,
  meeting: (id: string) => ["staff", "compliance", "committee-meetings", id] as const,
};

type Schemas = components["schemas"];

export type CommitteesOverview = Schemas["CommitteesOverviewOut"];
export type CommitteeSummary = Schemas["CommitteeSummaryOut"];
export type CommitteeDetail = Schemas["CommitteeDetailOut"];
export type CommitteeKind = Schemas["CommitteeKindOut"];
export type CommitteeMember = Schemas["CommitteeMemberOut"];
export type CommitteeMeeting = Schemas["CommitteeMeetingOut"];
export type CommitteeMeetingDetail = Schemas["CommitteeMeetingDetailOut"];
export type CommitteeIssue = Schemas["CommitteeIssueOut"];
export type CommitteeRole = Schemas["CommitteeRoleOut"];
export type CommitteeAction = Schemas["CommitteeActionOut"];
export type TermState = CommitteeSummary["term_state"];
export type MeetingState = CommitteeSummary["meeting_state"];
export type CompositionState = CommitteeSummary["composition_state"];
export type MemberCategory = CommitteeMember["category"];

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

function text(value: string | undefined | null): string | null {
  const out = value?.trim();
  return out ? out : null;
}

/** A chip needs attention: the committee is incomplete, a meeting is due or the term ends. */
export function needsAttention(c: CommitteeSummary): boolean {
  return (
    c.composition_state === "incomplete" ||
    c.meeting_state === "overdue" ||
    c.meeting_state === "due_soon" ||
    c.term_state === "ending" ||
    c.term_state === "ended"
  );
}

/** The kinds a school can still set up (one active committee per kind; "other" any time). */
export function kindsToSetUp(overview: CommitteesOverview): CommitteeKind[] {
  const taken = new Set(overview.items.map((c) => c.kind));
  return overview.kinds.filter((k) => k.kind === "other" || (k.applies && !taken.has(k.kind)));
}

/** Active members first, then past members (newest leaving date first). */
export function sortMembers(members: readonly CommitteeMember[]): CommitteeMember[] {
  return [...members].sort((a, b) => {
    if (a.status !== b.status) return a.status === "active" ? -1 : 1;
    return (b.left_on ?? "").localeCompare(a.left_on ?? "") || a.from_on.localeCompare(b.from_on);
  });
}

// --- forms ----------------------------------------------------------------------------------

/** The "set up a committee" dialog (FR-CMT-007); dates are yyyy-mm-dd strings. */
export const committeeFormSchema = z
  .object({
    kind: z.string().min(1, { error: "chooseOption" }),
    name: z.string().max(120, { error: "tooLong" }).optional(),
    term_start: z.string().min(1, { error: "required" }),
    term_end: z.string().optional(),
    list_document_id: z.string().optional(),
  })
  .refine((v) => v.kind !== "other" || (v.name?.trim().length ?? 0) >= 3, {
    path: ["name"],
    error: "tooShort",
  })
  .refine((v) => !v.term_end || v.term_end >= v.term_start, {
    path: ["term_end"],
    error: "endAfterStart",
  });
export type CommitteeInput = z.output<typeof committeeFormSchema>;

export function committeeBody(input: CommitteeInput): Schemas["CommitteeCreate"] {
  return {
    kind: input.kind,
    name: text(input.name),
    term_start: input.term_start,
    term_end: text(input.term_end),
    list_document_id: text(input.list_document_id),
  };
}

/** The "add a member" dialog (FR-CMT-010); adults only. */
export const memberFormSchema = z
  .object({
    category: z.enum(["staff", "parent", "external"], { error: "chooseOption" }),
    membership_id: z.string().optional(),
    name: z.string().max(120, { error: "tooLong" }).optional(),
    role: z.string().min(1, { error: "chooseRole" }),
    is_woman: z.enum(["", "yes", "no"]).optional(),
    phone: z.string().max(20, { error: "tooLong" }).optional(),
    from_on: z.string().optional(),
  })
  .refine((v) => v.category !== "staff" || !!v.membership_id, {
    path: ["membership_id"],
    error: "chooseOption",
  })
  .refine((v) => v.category === "staff" || (v.name?.trim().length ?? 0) >= 2, {
    path: ["name"],
    error: "tooShort",
  })
  .refine(
    (v) => !v.phone?.trim() || /^(?:\+?91|0)?[6-9]\d{9}$/.test(v.phone.replace(/[\s().-]/g, "")),
    {
      path: ["phone"],
      error: "invalidPhone",
    },
  );
export type MemberInput = z.output<typeof memberFormSchema>;

function woman(value: MemberInput["is_woman"], asks: boolean): boolean | null {
  if (!asks || !value) return null;
  return value === "yes";
}

export function memberBody(
  input: MemberInput,
  asksGender: boolean,
): Schemas["CommitteeMemberCreate"] {
  const staff = input.category === "staff";
  return {
    category: input.category,
    membership_id: staff ? text(input.membership_id) : null,
    name: staff ? null : text(input.name),
    role: input.role,
    is_woman: woman(input.is_woman, asksGender),
    phone: staff ? null : text(input.phone),
    from_on: text(input.from_on),
  };
}

/** The meeting dialog (FR-CMT-019): attendees and action points come from `extra`. */
export const meetingFormSchema = z.object({
  held_on: z.string().min(1, { error: "required" }),
  minutes_text: z.string().max(10000, { error: "tooLong" }).optional(),
  minutes_document_id: z.string().optional(),
  attendee_ids: z.array(z.string()).max(100, { error: "invalid" }),
  action_points: z
    .array(
      z.object({
        text: z.string().max(300, { error: "tooLong" }),
        owner_member_id: z.string().optional(),
        due_on: z.string().optional(),
        done: z.boolean(),
      }),
    )
    .max(30, { error: "invalid" }),
});
export type MeetingInput = z.output<typeof meetingFormSchema>;

export function meetingBody(
  input: MeetingInput,
  confidential: boolean,
): Schemas["CommitteeMeetingIn"] {
  return {
    held_on: input.held_on,
    attendee_ids: input.attendee_ids,
    minutes_text: confidential ? null : text(input.minutes_text),
    minutes_document_id: text(input.minutes_document_id),
    action_points: confidential
      ? []
      : input.action_points
          .filter((a) => a.text.trim().length > 0)
          .map((a) => ({
            text: a.text.trim(),
            owner_member_id: text(a.owner_member_id),
            due_on: text(a.due_on),
            done: a.done,
          })),
  };
}

/** The body that re-saves a meeting unchanged except its action points (tick one done). */
export function meetingWithActions(
  meeting: CommitteeMeetingDetail,
  actions: readonly CommitteeAction[],
): Schemas["CommitteeMeetingIn"] {
  return {
    held_on: meeting.held_on,
    attendee_ids: meeting.attendee_ids,
    minutes_text: meeting.minutes_text ?? null,
    minutes_document_id: meeting.minutes_document?.id ?? null,
    action_points: actions.map((a) => ({
      text: a.text,
      owner_member_id: a.owner_member_id ?? null,
      due_on: a.due_on ?? null,
      done: a.done,
    })),
  };
}

// --- calls ----------------------------------------------------------------------------------

export async function fetchCommittees(api: ApiClient): Promise<CommitteesOverview> {
  return unwrap(api.GET("/api/v1/compliance/committees"));
}

export async function fetchCommittee(api: ApiClient, id: string): Promise<CommitteeDetail> {
  return unwrap(
    api.GET("/api/v1/compliance/committees/{committee_id}", {
      params: { path: { committee_id: id } },
    }),
  );
}

export async function createCommittee(
  api: ApiClient,
  input: CommitteeInput,
  idempotencyKey: string,
): Promise<CommitteeDetail> {
  return unwrap(
    api.POST("/api/v1/compliance/committees", {
      body: committeeBody(input),
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

export async function updateCommittee(
  api: ApiClient,
  committee: CommitteeDetail,
  input: CommitteeInput,
): Promise<CommitteeDetail> {
  const body = committeeBody({ ...input, kind: committee.kind });
  return unwrap(
    api.PUT("/api/v1/compliance/committees/{committee_id}", {
      params: { path: { committee_id: committee.id } },
      body: {
        name: body.name ?? null,
        term_start: body.term_start,
        term_end: body.term_end ?? null,
        list_document_id: body.list_document_id ?? null,
      },
      headers: { "If-Match": ifMatch(committee.version) },
    }),
  );
}

export async function dissolveCommittee(
  api: ApiClient,
  committee: CommitteeDetail,
): Promise<CommitteeDetail> {
  return unwrap(
    api.POST("/api/v1/compliance/committees/{committee_id}:dissolve", {
      params: { path: { committee_id: committee.id } },
      headers: { "If-Match": ifMatch(committee.version) },
    }),
  );
}

export async function addMember(
  api: ApiClient,
  committeeId: string,
  input: MemberInput,
  asksGender: boolean,
  idempotencyKey: string,
): Promise<CommitteeDetail> {
  return unwrap(
    api.POST("/api/v1/compliance/committees/{committee_id}/members", {
      params: { path: { committee_id: committeeId } },
      body: memberBody(input, asksGender),
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

export async function removeMember(
  api: ApiClient,
  member: CommitteeMember,
  leftOn: string | null,
): Promise<CommitteeDetail> {
  return unwrap(
    api.POST("/api/v1/compliance/committee-members/{member_id}:remove", {
      params: { path: { member_id: member.id } },
      body: { left_on: leftOn },
      headers: { "If-Match": ifMatch(member.version) },
    }),
  );
}

export async function recordMeeting(
  api: ApiClient,
  committeeId: string,
  input: MeetingInput,
  confidential: boolean,
  idempotencyKey: string,
): Promise<CommitteeMeetingDetail> {
  return unwrap(
    api.POST("/api/v1/compliance/committees/{committee_id}/meetings", {
      params: { path: { committee_id: committeeId } },
      body: meetingBody(input, confidential),
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  );
}

export async function fetchMeeting(api: ApiClient, id: string): Promise<CommitteeMeetingDetail> {
  return unwrap(
    api.GET("/api/v1/compliance/committee-meetings/{meeting_id}", {
      params: { path: { meeting_id: id } },
    }),
  );
}

export async function saveMeetingActions(
  api: ApiClient,
  meeting: CommitteeMeetingDetail,
  actions: readonly CommitteeAction[],
): Promise<CommitteeMeetingDetail> {
  return unwrap(
    api.PUT("/api/v1/compliance/committee-meetings/{meeting_id}", {
      params: { path: { meeting_id: meeting.id } },
      body: meetingWithActions(meeting, actions),
      headers: { "If-Match": ifMatch(meeting.version) },
    }),
  );
}

export async function removeMeeting(
  api: ApiClient,
  meeting: CommitteeMeetingDetail,
): Promise<CommitteeMeetingDetail> {
  return unwrap(
    api.POST("/api/v1/compliance/committee-meetings/{meeting_id}:remove", {
      params: { path: { meeting_id: meeting.id } },
      headers: { "If-Match": ifMatch(meeting.version) },
    }),
  );
}
