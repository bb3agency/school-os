import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { CommitteeDetailScreen } from "./CommitteeDetailScreen";
import { CommitteeChips, CommitteesScreen } from "./CommitteesScreen";
import {
  kindsToSetUp,
  meetingBody,
  memberBody,
  needsAttention,
  sortMembers,
  type CommitteeDetail,
  type CommitteeMember,
  type CommitteeSummary,
  type CommitteesOverview,
} from "./committees-data";

/** Committees register (FC-05; FR-CMT-005..FR-CMT-030; ADR-0068). Synthetic data only. */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/compliance/committees",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const cm = messages.en.committees;
const CID = "0192f3a4-0000-7000-8000-0000000fc051";
const MID = "0192f3a4-0000-7000-8000-0000000fc052";

const COMPOSITION = {
  min_members: 4,
  women_min: null,
  women_share_min: 0.5,
  category_share_min: {},
  roles: [],
  asks_gender: true,
};

const KIND = {
  kind: "posh_internal_committee",
  label: "Internal Committee (sexual harassment of women at the workplace)",
  boards: [],
  confidential: true,
  term_months: 36,
  meetings_per_year: 1,
  composition: COMPOSITION,
  note: "A senior woman employee presides.",
  applies_note: "Every workplace with 10 or more workers.",
  source: "POSH Act 2013 s.4",
  verified: false,
  applies: true,
  disclosure_items: [],
};

const SUMMARY: CommitteeSummary = {
  id: CID,
  kind: "posh_internal_committee",
  kind_label: KIND.label,
  name: null,
  display_name: KIND.label,
  confidential: true,
  status: "active",
  term_start: "2026-06-01",
  term_end: "2029-05-31",
  term_state: "ok",
  active_members: 1,
  composition_state: "incomplete",
  issues_count: 2,
  last_meeting_on: null,
  next_meeting_due: "2027-06-01",
  meeting_state: "ok",
  version: 1,
};

const MEMBER: CommitteeMember = {
  id: MID,
  category: "external",
  membership_id: null,
  display_name: "Asha Rao",
  role: "external_member",
  role_label: "External member",
  is_woman: true,
  has_phone: true,
  phone: "+91 98480 22334",
  from_on: "2026-06-01",
  left_on: null,
  status: "active",
  staff_active: null,
  version: 1,
};

const OVERVIEW: CommitteesOverview = {
  items: [SUMMARY],
  dissolved: [],
  counts: {
    committees: 1,
    composition_incomplete: 1,
    meetings_due: 0,
    terms_ending: 0,
    missing_kinds: 1,
  },
  missing_kinds: ["parent_teacher_association"],
  kinds: [
    KIND,
    {
      ...KIND,
      kind: "parent_teacher_association",
      label: "Parent Teacher Association (PTA)",
      confidential: false,
    },
    { ...KIND, kind: "other", label: "Other committee (named by the school)", applies: false },
  ],
  roles: [
    { key: "external_member", label: "External member" },
    { key: "presiding_officer", label: "Presiding officer" },
  ],
  staff: [
    { membership_id: "0192f3a4-0000-7000-8000-00000000aa01", display_name: "Synthetic Principal" },
  ],
  term_due_soon_days: 30,
  meeting_due_soon_days: 7,
  verified: false,
  today: "2026-11-15",
};

const DETAIL: CommitteeDetail = {
  ...SUMMARY,
  list_document: null,
  members: [MEMBER],
  meetings: [],
  issues: [
    {
      code: "role_missing",
      role: "presiding_officer",
      role_label: "Presiding officer",
      needed: 1,
      have: 0,
    },
    { code: "too_few_members", needed: 4, have: 1 },
  ],
  kind_info: KIND,
  suggested_term_end: "2029-05-31",
  dissolved_at: null,
  created_at: "2026-11-15T05:00:00Z",
};

describe("committees data (FC-05)", () => {
  it("flags committees that need attention", () => {
    expect(needsAttention(SUMMARY)).toBe(true);
    expect(needsAttention({ ...SUMMARY, composition_state: "ok" })).toBe(false);
    expect(needsAttention({ ...SUMMARY, composition_state: "ok", term_state: "ended" })).toBe(true);
  });

  it("offers kinds not set up yet, and 'other' always", () => {
    expect(kindsToSetUp(OVERVIEW).map((k) => k.kind)).toEqual([
      "parent_teacher_association",
      "other",
    ]);
  });

  it("sends a staff member without a name or phone, and drops gender where not asked", () => {
    expect(
      memberBody(
        {
          category: "staff",
          membership_id: "m1",
          name: "Typed",
          role: "member",
          phone: "98480",
          is_woman: "yes",
        },
        false,
      ),
    ).toEqual({
      category: "staff",
      membership_id: "m1",
      name: null,
      role: "member",
      is_woman: null,
      phone: null,
      from_on: null,
    });
    expect(
      memberBody(
        { category: "external", name: " Asha Rao ", role: "external_member", is_woman: "yes" },
        true,
      ),
    ).toMatchObject({ name: "Asha Rao", is_woman: true, membership_id: null });
  });

  it("never sends typed minutes or action points for a confidential committee", () => {
    const input = {
      held_on: "2026-11-15",
      minutes_text: "Heard a complaint",
      attendee_ids: [MID],
      action_points: [{ text: "Write to the parties", done: false }],
    };
    expect(meetingBody(input, true)).toMatchObject({ minutes_text: null, action_points: [] });
    expect(meetingBody(input, false).action_points).toHaveLength(1);
    expect(
      meetingBody({ ...input, action_points: [{ text: "  ", done: false }] }, false).action_points,
    ).toEqual([]);
  });

  it("lists active members before past ones", () => {
    const left: CommitteeMember = { ...MEMBER, id: "x", status: "left", left_on: "2026-10-01" };
    expect(sortMembers([left, MEMBER]).map((m) => m.id)).toEqual([MID, "x"]);
  });
});

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/compliance/committees"] = () => Response.json(OVERVIEW);
  stub.routes[`GET /bff/api/v1/compliance/committees/${CID}`] = () => Response.json(DETAIL);
  stub.routes["GET /bff/api/v1/documents"] = () => page([]);
});
afterEach(uninstallBffStub);

describe("committees screens (FC-05)", () => {
  it("lists committees with chips and the kinds not set up (reader)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["committees.read"]));
    renderWithIntl(<CommitteesScreen />);
    expect(await screen.findByText(cm.unverifiedTitle)).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: cm.title });
    expect(within(table).getByRole("link", { name: KIND.label })).toHaveAttribute(
      "href",
      expect.stringContaining(`/compliance/committees/${CID}`),
    );
    expect(within(table).getByText("2 gaps in composition")).toBeInTheDocument();
    expect(screen.getByText("Parent Teacher Association (PTA)")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: cm.setUpButton })).not.toBeInTheDocument();
  });

  it("explains a missing permission without calling the API", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.create"]));
    renderWithIntl(<CommitteesScreen />);
    expect(await screen.findByText(cm.noPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/compliance/committees")).toHaveLength(0);
  });

  it("shows composition gaps and the phone only to a manager", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["committees.read", "committees.manage"]));
    renderWithIntl(<CommitteeDetailScreen committeeId={CID} />);
    expect(await screen.findByText(cm.issuesTitle)).toBeInTheDocument();
    expect(screen.getByText("Needs 1 Presiding officer (has 0).")).toBeInTheDocument();
    expect(screen.getByText("+91 98480 22334")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: cm.printComposition })).toBeInTheDocument();
  });

  it("records a confidential meeting without typed minutes", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["committees.read", "committees.manage"]));
    stub.routes[`POST /bff/api/v1/compliance/committees/${CID}/meetings`] = () =>
      Response.json({ error: "stop" }, { status: 500 });
    const user = userEvent.setup();
    renderWithIntl(<CommitteeDetailScreen committeeId={CID} />);
    await user.click(await screen.findByRole("button", { name: cm.recordMeeting }));
    expect(await screen.findByText(cm.meetingForm.confidentialNote)).toBeInTheDocument();
    expect(screen.queryByLabelText(cm.meetingForm.minutes)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: cm.meetingForm.record }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/compliance/committees/${CID}/meetings`)).toHaveLength(
        1,
      ),
    );
    const [call] = stub.callsTo(`POST /bff/api/v1/compliance/committees/${CID}/meetings`);
    expect(call?.headers.get("Idempotency-Key")).toBeTruthy();
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({
      attendee_ids: [MID],
      minutes_text: null,
      action_points: [],
    });
  });
});

describe("worst case: committee chips wrap on a phone (T2-1, NFR-A11Y-001)", () => {
  // break-ui: an overdue meeting with a long date and many composition gaps, in English and in
  // Telugu (switch on). jsdom does not lay out, so the check is each chip's wrapping classes.
  it("every status chip may wrap and none forces one line", () => {
    const worst: CommitteeSummary = {
      ...SUMMARY,
      meeting_state: "overdue",
      next_meeting_due: "2026-09-30",
      composition_state: "incomplete",
      issues_count: 12345,
      term_state: "ending",
    };
    for (const locale of ["en", "te"] as const) {
      const { container, unmount } = renderWithIntl(
        <div className="w-80">
          <CommitteeChips committee={worst} />
        </div>,
        locale,
      );
      const chips = [...container.querySelectorAll("span.rounded-full")];
      expect(chips).toHaveLength(3);
      for (const chip of chips) {
        expect(chip.className, `${locale}: ${chip.textContent}`).toContain("break-anywhere");
        expect(chip.className, `${locale}: ${chip.textContent}`).not.toContain("whitespace-nowrap");
      }
      unmount();
    }
  });
});

describe("editing a committee keeps its attached document (web audit A2, FR-UX-AUD-016)", () => {
  it("a linked document that is not on the first page of documents is sent back", async () => {
    const DOC = "0192f3a4-0000-7000-8000-0000000fc0d1";
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["committees.read", "committees.manage", "document.read"]));
    stub.routes["GET /bff/api/v1/documents"] = () => page([]);
    stub.routes["GET /bff/api/v1/compliance/committees"] = () => Response.json(OVERVIEW);
    stub.routes[`GET /bff/api/v1/compliance/committees/${CID}`] = () =>
      Response.json({
        ...DETAIL,
        list_document: { id: DOC, title: "Members order", status: "active" },
      });
    const PUT = `PUT /bff/api/v1/compliance/committees/${CID}`;
    stub.routes[PUT] = () => Response.json({ ...DETAIL, version: 2 });
    const user = userEvent.setup();
    renderWithIntl(<CommitteeDetailScreen committeeId={CID} />);
    await user.click(await screen.findByRole("button", { name: cm.editTerm }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("option", { name: "Members order" })).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: cm.form.save }));
    await waitFor(() => expect(stub.callsTo(PUT)).toHaveLength(1));
    expect(JSON.parse(stub.callsTo(PUT)[0]?.body ?? "{}").list_document_id).toBe(DOC);
  });
});
