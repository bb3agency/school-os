import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { itemHref } from "./packs-data";
import { ReferralsScreen } from "./ReferralsScreen";
import { PRINT_HREFS, serviceBody, sessionBody, type WellbeingOverview } from "./wellbeing-data";
import { WellbeingScreen } from "./WellbeingScreen";

/** Student wellbeing guidelines (FR-WEL-001..030) and referrals (ADR-0062). Synthetic data. */

const wm = messages.en.wellbeing;
const rm = messages.en.wellbeingReferrals;
const MEMBER = "0192f3a4-0000-7000-8000-0000000we001";

const OVERVIEW: WellbeingOverview = {
  duties: [
    {
      duty: "helplines_displayed",
      guideline: 5,
      label: "Helpline numbers displayed (Tele-MANAS and others)",
      note: null,
      fix_by: "Office admin",
      evidence: "helplines",
      state: "not_met",
      detail: "1 helpline(s) on the notice; Not confirmed yet",
      valid_until: null,
      needs_confirmation: true,
      confirmation: null,
    },
    {
      duty: "staff_training",
      guideline: 6,
      label: "Staff trained at least twice a year",
      note: null,
      fix_by: "Principal",
      evidence: "training",
      state: "met",
      detail: "2 session(s) in 12 months; last 01 Nov 2026",
      valid_until: "2027-05-01",
      needs_confirmation: false,
      confirmation: null,
    },
  ],
  counts: { met: 1, due_soon: 0, not_met: 1, applicable: 2 },
  profile: { residential: false, policy: null, grievance_contact: null, version: 0 },
  services: [],
  sessions: [],
  training: {
    last_held_on: "2026-11-01",
    next_due: "2027-05-01",
    sessions_last_year: 2,
    per_year: 2,
    every_months: 6,
  },
  student_count: 412,
  student_threshold: 100,
  topics: [
    { value: "warning_signs", label: "Recognising warning signs" },
    { value: "other", label: "Other topic" },
  ],
  service_kinds: [{ value: "helpline", label: "Helpline" }],
  helplines: [
    {
      code: "tele_manas",
      name: "Tele-MANAS",
      phone: "14416",
      verified: true,
      source: "MoHFW",
      added: false,
    },
  ],
  policies: [],
  staff: [{ membership_id: MEMBER, display_name: "Synthetica Teacher", active: true }],
  verified: false,
  source: "secondary summaries",
  today: "2026-11-15",
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/compliance/wellbeing"] = () => Response.json(OVERVIEW);
});
afterEach(uninstallBffStub);

describe("student wellbeing guidelines (FR-WEL)", () => {
  it("builds bodies: a staff member only for an in-house counsellor, names only for staff", () => {
    expect(
      serviceBody({
        kind: "helpline",
        name: " Tele-MANAS ",
        phone: "14416",
        membership_id: MEMBER,
      }),
    ).toEqual({
      kind: "helpline",
      name: "Tele-MANAS",
      phone: "14416",
      membership_id: null,
      verified_on: null,
      display: false,
    });
    expect(
      sessionBody({
        audience: "parents",
        held_on: "2026-11-15",
        topic: "parent_sensitisation",
        trainer: "School counsellor",
        attendee_membership_ids: [MEMBER],
        parents_count: "60",
      }),
    ).toMatchObject({ attendee_membership_ids: [], parents_count: 60 });
    expect(
      itemHref({ key: "x", label: "x", source: "wellbeing", state: "incomplete", fix_by: "P" }),
    ).toBe("/compliance/wellbeing");
  });

  it("shows each duty with its state and the print links (reader)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["compliance.read"]));
    renderWithIntl(<WellbeingScreen />);
    const table = await screen.findByRole("table", { name: wm.dutiesTitle });
    expect(within(table).getByText(wm.state.not_met)).toBeInTheDocument();
    expect(within(table).getByText(wm.state.met)).toBeInTheDocument();
    expect(screen.getByText(wm.unverifiedTitle)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: new RegExp(wm.printChecklist) })).toHaveAttribute(
      "href",
      PRINT_HREFS.checklist,
    );
    expect(screen.queryByRole("button", { name: wm.addService })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: wm.referralsLink })).not.toBeInTheDocument();
  });

  it("adds a suggested helpline with an Idempotency-Key (manager)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["compliance.read", "compliance.manage"]));
    stub.routes["POST /bff/api/v1/compliance/wellbeing/services"] = () =>
      Response.json({}, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<WellbeingScreen />);
    await user.click(await screen.findByRole("button", { name: "Add to notice: Tele-MANAS" }));
    await waitFor(() =>
      expect(stub.callsTo("POST /bff/api/v1/compliance/wellbeing/services")).toHaveLength(1),
    );
    const [call] = stub.callsTo("POST /bff/api/v1/compliance/wellbeing/services");
    expect(call?.headers.get("Idempotency-Key")).toBeTruthy();
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({
      kind: "helpline",
      phone: "14416",
      display: true,
    });
  });

  it("FR-DDA-189: a suggested helpline added again after a lost answer keeps its Idempotency-Key", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["compliance.read", "compliance.manage"]));
    const route = "POST /bff/api/v1/compliance/wellbeing/services";
    const answers = [502, 201];
    stub.routes[route] = () => Response.json({}, { status: answers.shift() ?? 500 });
    const user = userEvent.setup();
    renderWithIntl(<WellbeingScreen />);
    const add = await screen.findByRole("button", { name: "Add to notice: Tele-MANAS" });
    await user.click(add);
    await waitFor(() => expect(stub.callsTo(route)).toHaveLength(1));
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);
    await waitFor(() => expect(stub.callsTo(route)).toHaveLength(2));
    const [first, second] = stub.callsTo(route).map((call) => call.headers.get("Idempotency-Key"));
    expect(second).toBe(first);
  });

  it("explains a missing permission without calling the API", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.create"]));
    renderWithIntl(<WellbeingScreen />);
    expect(await screen.findByText(wm.noPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/compliance/wellbeing")).toHaveLength(0);
  });
});

describe("referral register (ADR-0062)", () => {
  it("is off by default: no list is fetched, the principal sees how to switch it on", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["wellbeing.referral.manage"]));
    stub.routes["GET /bff/api/v1/wellbeing/referral-settings"] = () =>
      Response.json({
        enabled: false,
        counsellor: null,
        can_change: true,
        can_use: false,
        staff: [],
        version: 0,
      });
    renderWithIntl(<ReferralsScreen />);
    expect(await screen.findByText(rm.offTitle)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: rm.settingsButton })).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/wellbeing/referrals")).toHaveLength(0);
  });

  it("lists referrals with the restricted notice when on and designated", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["wellbeing.referral.manage"]));
    stub.routes["GET /bff/api/v1/wellbeing/referral-settings"] = () =>
      Response.json({
        enabled: true,
        counsellor: null,
        can_change: true,
        can_use: true,
        staff: [],
        version: 1,
      });
    stub.routes["GET /bff/api/v1/wellbeing/referrals"] = () =>
      Response.json({
        items: [
          {
            id: "r1",
            student: {
              id: "s1",
              display_name: "Synthetica Referral Kumar",
              admission_no: "A-101",
              class_section: "9 A",
            },
            service: {
              id: "v1",
              kind: "mental_health_service",
              kind_label: "Mental health service or clinic",
              name: "District mental health programme",
              active: true,
            },
            referred_on: "2026-11-10",
            referred_by: { membership_id: MEMBER, display_name: "Principal", active: true },
            follow_up_on: "2026-11-14",
            follow_up_due: true,
            status: "open",
            note: null,
            closed_on: null,
            created_at: "2026-11-10T05:00:00Z",
            updated_at: "2026-11-10T05:00:00Z",
            version: 1,
          },
        ],
        counts: { open: 1, followed_up: 0, follow_up_due: 1 },
        services: [],
        retention_days_after_leaving: 365,
        note_max_chars: 200,
        today: "2026-11-15",
      });
    renderWithIntl(<ReferralsScreen />);
    expect(await screen.findByText("Synthetica Referral Kumar")).toBeInTheDocument();
    expect(screen.getByText(rm.restrictedTitle)).toBeInTheDocument();
    expect(screen.getByText(rm.due)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: rm.newButton })).toBeInTheDocument();
  });

  it("explains the restriction to everyone else", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["compliance.read"]));
    renderWithIntl(<ReferralsScreen />);
    expect(await screen.findByText(rm.noPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/wellbeing/referral-settings")).toHaveLength(0);
  });
});
