import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me, structureRoutes } from "@/test/school-fixtures";
import { ContactChangesScreen } from "./ContactChangesScreen";
import { contactSlipHref, type ContactChange, type NumberToCheck } from "./contacts-data";
import { READ, RECORD, type Settings } from "./data";

/**
 * FP-06 contact update requests (FR-MSG-081, FR-MSG-082, FR-MSG-084). Synthetic values only;
 * numbers appear as their last four digits.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/messages/numbers",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.messaging.contacts;
const CHANGE = "0192f3a4-0000-7000-8000-00000000d001";
const GUARDIAN = "0192f3a4-0000-7000-8000-00000000d101";
const STUDENT = "0192f3a4-0000-7000-8000-00000000d201";

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  Object.assign(stub.routes, structureRoutes());
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(permissions, { roles: ["office_admin"] }));
}

function settings(on: boolean): Settings {
  return {
    notices_enabled: true,
    absence_alerts_enabled: false,
    fee_reminders_enabled: false,
    fee_receipts_enabled: false,
    absence_replies_enabled: false,
    absence_replies_template_ready: false,
    late_alerts_enabled: false,
    contact_changes_enabled: on,
    absence_alert_time: "11:00:00",
    quiet_start: "21:00:00",
    quiet_end: "07:00:00",
    daily_cap: null,
    default_daily_cap: 225,
    office_phone: null,
    no_message_dates: [],
    utility_rate_inr: "0.115",
    gst_percent: "18",
    version: 3,
  };
}

function change(): ContactChange {
  return {
    id: CHANGE,
    guardian_id: GUARDIAN,
    guardian_name: "Synthetic Parent",
    relationship: "Mother",
    students: [{ student_id: STUDENT, name: "Synthetica Ravi", class_section: "IX-A" }],
    categories: ["notices"],
    status: "pending",
    old_last4: "1234",
    new_last4: "9876",
    number_on_record: false,
    issued_at: "2026-11-10T05:00:00Z",
    expires_at: "2026-11-24T05:00:00Z",
    requested_at: "2026-11-12T05:00:00Z",
    decide_by: "2026-12-12T05:00:00Z",
    decided_at: null,
    decided_by_name: null,
    reject_reason: null,
    version: 2,
  };
}

function check(): NumberToCheck {
  return {
    guardian_id: GUARDIAN,
    guardian_name: "Synthetic Parent",
    relationship: "Father",
    students: [{ student_id: STUDENT, name: "Synthetica Ravi", class_section: "IX-A" }],
    phone_last4: "5555",
    reason: "number_not_on_whatsapp",
    failed_count: 2,
    last_failed_at: "2026-11-14T05:00:00Z",
    open_change_status: null,
  };
}

function routes(on = true) {
  stub.routes["GET /bff/api/v1/messaging/settings"] = () => Response.json(settings(on));
  stub.routes["GET /bff/api/v1/messaging/contact-changes"] = () =>
    Response.json({ items: [change()], truncated: false });
  stub.routes["GET /bff/api/v1/messaging/numbers-to-check"] = () =>
    Response.json({ items: [check()], truncated: false });
}

describe("FP-06 number changes", () => {
  it("FR-MSG-081/082: lists a request with masked numbers and approves it with If-Match", async () => {
    signedIn([READ, RECORD, "student.update_nonidentity"]);
    routes();
    stub.routes[`POST /bff/api/v1/messaging/contact-changes/${CHANGE}:approve`] = () =>
      Response.json({ ...change(), status: "approved", version: 3 });
    renderWithIntl(<ContactChangesScreen />);
    expect(await screen.findByText("Ending 1234 → ending 9876")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\d{10}/);
    await userEvent.click(screen.getByRole("button", { name: en.approve }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: en.approve }));
    const call = (await vi.waitFor(() => {
      const calls = stub.callsTo(`POST /bff/api/v1/messaging/contact-changes/${CHANGE}:approve`);
      expect(calls).toHaveLength(1);
      return calls[0];
    }))!;
    expect(call.headers.get("If-Match")).toBe('W/"2"');
  });

  it("FR-MSG-082: without the guardian edit permission only Reject is offered", async () => {
    signedIn([READ, RECORD]);
    routes();
    renderWithIntl(<ContactChangesScreen />);
    expect(await screen.findByText("Ending 1234 → ending 9876")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en.approve })).toBeNull();
    expect(screen.getAllByRole("button", { name: en.reject }).length).toBeGreaterThan(0);
  });

  it("FR-MSG-084: numbers to check link to a change-of-number slip", async () => {
    signedIn([READ, RECORD]);
    routes();
    renderWithIntl(<ContactChangesScreen />);
    expect(await screen.findByText("Ending 5555")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: en.printSlip });
    expect(link).toHaveAttribute("href", contactSlipHref(GUARDIAN));
  });

  it("FR-MSG-076: says when the switch is off and offers no slip", async () => {
    signedIn([READ, RECORD]);
    routes(false);
    renderWithIntl(<ContactChangesScreen />);
    expect(await screen.findByText(en.off)).toBeInTheDocument();
    expect(await screen.findByText("Ending 5555")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: en.printSlip })).toBeNull();
  });
});
