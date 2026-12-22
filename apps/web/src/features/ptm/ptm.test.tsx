import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import {
  changedAttendance,
  changedSlots,
  formatSlot,
  meetingOpen,
  totals,
  type InvitePreview,
  type PtmEvent,
  type PtmSection,
} from "./data";
import { PtmMeetingScreen } from "./PtmMeetingScreen";
import { PtmScreen } from "./PtmScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/ptm",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

// Synthetic fixtures only (invented names).
const id = (suffix: string) => `0192f3a4-0000-7000-8000-${suffix.padStart(12, "0")}`;
const PTM = id("p1");
const SECTION = id("s9");

const EVENT: PtmEvent = {
  id: PTM,
  academic_year_id: id("y1"),
  title: "Term 1 parent-teacher meeting",
  period: "T1",
  held_on: "2026-11-21",
  starts_at: "10:00:00",
  ends_at: "12:00:00",
  slot_minutes: 10,
  attendance_from: "2026-06-01",
  attendance_to: "2026-11-20",
  status: "planned",
  sections: [
    {
      section_id: SECTION,
      label: "Class IX A",
      students: 2,
      slots: 1,
      came: 0,
      did_not_come: 0,
      not_marked: 1,
    },
  ],
  created_at: "2026-11-01T04:30:00Z",
  updated_at: "2026-11-01T04:30:00Z",
  version: 3,
};

const ASHA = {
  student_id: id("1"),
  full_name: "Asha Synthetic",
  admission_no: "SYN-1",
  roll_no: "1",
  guardians: [{ name: "Synthetic Parent Lakshmi", relationship: "mother" }],
  slot_id: id("t1"),
  starts_at: "10:00:00",
  attended: null,
  slot_version: 2,
};
const BALA = {
  student_id: id("2"),
  full_name: "Bala Synthetic",
  admission_no: "SYN-2",
  roll_no: "2",
  guardians: [],
  slot_id: null,
  starts_at: null,
  attended: null,
  slot_version: null,
};

const SECTION_VIEW: PtmSection = {
  ptm_id: PTM,
  section_id: SECTION,
  label: "Class IX A",
  title: EVENT.title,
  period: "T1",
  held_on: EVENT.held_on,
  starts_at: EVENT.starts_at,
  ends_at: EVENT.ends_at,
  slot_minutes: 10,
  status: "planned",
  slot_times: ["10:00:00", "10:10:00", "10:20:00"],
  students: [ASHA, BALA],
  can_manage: true,
  can_mark: true,
};

const PREVIEW: InvitePreview = {
  preview_token: "pi_" + "a".repeat(40),
  students: 1,
  guardians: 1,
  recipients: 1,
  skipped_students: { no_slot: 1 },
  skipped_guardians: {},
  estimated_cost_inr: "0.13",
  utility_rate_inr: "0.11",
  gst_percent: "18",
  blocked_reason: null,
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function school(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([]);
  stub.routes["GET /bff/api/v1/classes"] = () => page([]);
  stub.routes["GET /bff/api/v1/sections"] = () => page([]);
  stub.routes["GET /bff/api/v1/ptm-events"] = () => Response.json({ items: [EVENT] });
  stub.routes[`GET /bff/api/v1/ptm-events/${PTM}`] = () => Response.json(EVENT);
  stub.routes[`GET /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}`] = () =>
    Response.json(SECTION_VIEW);
  stub.routes[`GET /bff/api/v1/ptm-events/${PTM}/invitations`] = () =>
    Response.json({ total: 0, statuses: {}, sections: [], last_queued_at: null });
}

describe("PTM helpers (FR-PTM-008..FR-PTM-011)", () => {
  it("formats slot times as parents read them", () => {
    expect(formatSlot("10:00:00")).toBe("10:00 am");
    expect(formatSlot("13:05:00")).toBe("1:05 pm");
    expect(formatSlot("00:30:00")).toBe("12:30 am");
  });

  it("sends only changed slot times and ticks, with their versions", () => {
    expect(
      changedSlots([ASHA, BALA], { [ASHA.student_id]: "10:00", [BALA.student_id]: "10:20" }),
    ).toEqual([{ student_id: BALA.student_id, starts_at: "10:20", expected_version: null }]);
    expect(
      changedAttendance([ASHA, BALA], { [ASHA.student_id]: "yes", [BALA.student_id]: "no" }),
    ).toEqual([{ student_id: ASHA.student_id, attended: true, expected_version: 2 }]);
  });

  it("opens attendance from the meeting day and sums families", () => {
    expect(meetingOpen(EVENT, "2026-11-20")).toBe(false);
    expect(meetingOpen(EVENT, "2026-11-21")).toBe(true);
    expect(meetingOpen({ ...EVENT, status: "cancelled" }, "2026-11-22")).toBe(false);
    expect(totals(EVENT.sections)).toEqual({ students: 2, slots: 1, came: 0 });
  });
});

describe("PTM screens (FR-PTM-030)", () => {
  it("without ptm.read it explains and loads nothing", async () => {
    school([]);
    renderWithIntl(<PtmScreen />);
    expect(await screen.findByText("You cannot see parent-teacher meetings")).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/ptm-events")).toHaveLength(0);
  });

  it("lists meetings; only managers may plan one", async () => {
    school(["ptm.read"]);
    renderWithIntl(<PtmScreen />);
    expect(await screen.findByRole("link", { name: EVENT.title })).toHaveAttribute(
      "href",
      `/ptm/${PTM}`,
    );
    expect(screen.getByText("1 of 2 with a slot, 0 came")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Plan a meeting" })).toBeNull();
  });

  it("the office makes slots for the students without one and moves a family", async () => {
    school(["ptm.read", "ptm.manage", "ptm.attendance"]);
    stub.routes[`POST /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}/slots`] = () =>
      Response.json(SECTION_VIEW, { status: 201 });
    stub.routes[`PUT /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}/slots`] = () =>
      Response.json(SECTION_VIEW);
    renderWithIntl(<PtmMeetingScreen ptmId={PTM} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Give 1 student a slot" }));
    const [made] = stub.callsTo(`POST /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}/slots`);
    expect(made?.headers.get("idempotency-key")).toBeTruthy();
    expect(JSON.parse(String(made?.body))).toEqual({ replace: false });
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Slot for Asha Synthetic" }),
      "10:20",
    );
    await user.click(screen.getByRole("button", { name: "Save times" }));
    await waitFor(() =>
      expect(
        stub.callsTo(`PUT /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}/slots`),
      ).toHaveLength(1),
    );
    const [saved] = stub.callsTo(`PUT /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}/slots`);
    expect(JSON.parse(String(saved?.body))).toEqual({
      entries: [{ student_id: ASHA.student_id, starts_at: "10:20", expected_version: 2 }],
    });
  });

  it("FR-UX-SEL-001: with two sections the meeting waits for a choice, never the first", async () => {
    school(["ptm.read", "ptm.manage", "ptm.attendance"]);
    const OTHER = "0192f3a4-0000-7000-8000-00000000e0b2";
    stub.routes[`GET /bff/api/v1/ptm-events/${PTM}`] = () =>
      Response.json({
        ...EVENT,
        sections: [...EVENT.sections, { ...EVENT.sections[0], section_id: OTHER, label: "IX B" }],
      });
    renderWithIntl(<PtmMeetingScreen ptmId={PTM} />);
    const picker = await screen.findByRole("combobox", { name: "Section" });
    expect(picker).toHaveValue("");
    expect(stub.callsTo(`GET /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}`)).toHaveLength(0);
    await userEvent.setup().selectOptions(picker, SECTION);
    await waitFor(() =>
      expect(stub.callsTo(`GET /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}`)).toHaveLength(1),
    );
  });

  it("a class teacher sees the times but cannot change them or send invitations", async () => {
    school(["ptm.read", "ptm.attendance"]);
    stub.routes[`GET /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}`] = () =>
      Response.json({ ...SECTION_VIEW, can_manage: false });
    renderWithIntl(<PtmMeetingScreen ptmId={PTM} />);
    expect(await screen.findByText("10:00 am")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Slot for Asha Synthetic" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Invite families" })).toBeNull();
    expect(screen.getByRole("button", { name: "Make section pack (PDF)" })).toBeInTheDocument();
  });

  it("the office previews the invitation and sends it with the preview token", async () => {
    school(["ptm.read", "ptm.manage", "message.send"]);
    stub.routes[`POST /bff/api/v1/ptm-events/${PTM}/invitations/preview`] = () =>
      Response.json(PREVIEW);
    stub.routes[`POST /bff/api/v1/ptm-events/${PTM}/invitations`] = () =>
      Response.json(
        { students: 1, recipients: 1, queued: 1, skipped_students: {}, skipped_guardians: {} },
        { status: 202 },
      );
    renderWithIntl(<PtmMeetingScreen ptmId={PTM} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Invite families" }));
    expect(
      await screen.findByText("1 students have no slot yet: make slots first"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send 1 invitation" }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/ptm-events/${PTM}/invitations`)).toHaveLength(1),
    );
    const [sent] = stub.callsTo(`POST /bff/api/v1/ptm-events/${PTM}/invitations`);
    expect(JSON.parse(String(sent?.body))).toEqual({ preview_token: PREVIEW.preview_token });
    expect(sent?.headers.get("idempotency-key")).toBeTruthy();
  });

  it("on a cancelled meeting the office tells invited families once (FR-PTM-031..036)", async () => {
    school(["ptm.read", "ptm.manage", "message.send"]);
    stub.routes[`GET /bff/api/v1/ptm-events/${PTM}`] = () =>
      Response.json({ ...EVENT, status: "cancelled" });
    stub.routes[`POST /bff/api/v1/ptm-events/${PTM}/cancellation-message/preview`] = () =>
      Response.json({
        preview_token: "pc_" + "b".repeat(40),
        invited_families: 2,
        recipients: 1,
        skipped_guardians: { opted_out: 1 },
        already_told: 0,
        estimated_cost_inr: "0.13",
        utility_rate_inr: "0.11",
        gst_percent: "18",
        blocked_reason: null,
        last_queued_at: null,
      });
    stub.routes[`POST /bff/api/v1/ptm-events/${PTM}/cancellation-message`] = () =>
      Response.json({ recipients: 1, queued: 1, skipped_guardians: {} }, { status: 202 });
    renderWithIntl(<PtmMeetingScreen ptmId={PTM} />);
    const user = userEvent.setup();
    expect(screen.queryByRole("button", { name: "Invite families" })).toBeNull();
    await user.click(await screen.findByRole("button", { name: "Tell invited families" }));
    expect(await screen.findByText("1 parents stopped WhatsApp messages")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send 1 message" }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/ptm-events/${PTM}/cancellation-message`)).toHaveLength(
        1,
      ),
    );
    const [sent] = stub.callsTo(`POST /bff/api/v1/ptm-events/${PTM}/cancellation-message`);
    expect(JSON.parse(String(sent?.body))).toEqual({ preview_token: "pc_" + "b".repeat(40) });
    expect(sent?.headers.get("idempotency-key")).toBeTruthy();
  });
});

describe("PTM refusals are said in words (web audit A2, FR-UX-AUD-015)", () => {
  it("FR-DDA-267: a family re-ticked while the attendance is still sending stays re-ticked", async () => {
    school(["ptm.read", "ptm.attendance"]);
    let answer: () => void = () => undefined;
    const PUT = `PUT /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}/attendance`;
    stub.routes[PUT] = () =>
      new Promise<Response>((resolve) => {
        answer = () =>
          resolve(
            Response.json({
              ...SECTION_VIEW,
              students: [{ ...ASHA, attended: true, slot_version: 3 }, BALA],
            }),
          );
      }) as unknown as Response;
    const user = userEvent.setup();
    renderWithIntl(<PtmMeetingScreen ptmId={PTM} />);
    const family = await screen.findByRole("group", {
      name: "Did the family of Asha Synthetic come",
    });
    await user.click(within(family).getByRole("radio", { name: "Came" }));
    await user.click(screen.getByRole("button", { name: "Save attendance" }));
    await waitFor(() => expect(stub.callsTo(PUT)).toHaveLength(1));
    await user.click(within(family).getByRole("radio", { name: "Did not come" }));
    await act(async () => answer());
    await screen.findByText("Saved.");
    expect(within(family).getByRole("radio", { name: "Did not come" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Save attendance" })).toBeEnabled();
  });

  it("slots changed by someone else: says so, reads them again and keeps the choice", async () => {
    school(["ptm.read", "ptm.manage"]);
    stub.routes[`PUT /bff/api/v1/ptm-events/${PTM}/sections/${SECTION}/slots`] = () =>
      problem(412, "slots_changed");
    const user = userEvent.setup();
    renderWithIntl(<PtmMeetingScreen ptmId={PTM} />);
    const slot = await screen.findByRole("combobox", { name: "Slot for Asha Synthetic" });
    await user.selectOptions(slot, "10:10");
    const reads = stub.calls.filter((call) => call.method === "GET").length;
    await user.click(screen.getByRole("button", { name: messages.en.ptm.section.saveTimes }));
    expect(await screen.findByText(messages.en.ptm.errors.slots_changed.title)).toBeInTheDocument();
    await waitFor(() =>
      expect(stub.calls.filter((call) => call.method === "GET").length).toBeGreaterThan(reads),
    );
    expect(screen.getByRole("combobox", { name: "Slot for Asha Synthetic" })).toHaveValue("10:10");
  });
});
