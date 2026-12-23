import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { formatDisplayDate } from "@/lib/date-format";
import { todayInIndia } from "@/lib/days";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { BoardScreen } from "./BoardScreen";
import { EnquiryScreen } from "./EnquiryScreen";
import { RegisterScreen } from "./RegisterScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/admissions/enquiries/x",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const ENQUIRY = "01920000-0000-7000-8000-0000000000e1";
const STUDENT = "01920000-0000-7000-8000-0000000000e2";
const RECEIPT = "01920000-0000-7000-8000-0000000000e3";

const DETAIL = {
  id: ENQUIRY,
  academic_year_id: "01920000-0000-7000-8000-0000000000a1",
  year_label: "26-27",
  class_id: "01920000-0000-7000-8000-0000000000c1",
  class_label: "Class 9",
  child_first_name: "Synthetica",
  guardian_name: "Synthetic Parent",
  phone_last4: "0042",
  source: "walk_in",
  stage: "admitted",
  lost_reason: null,
  assigned: null,
  next_follow_up_on: null,
  follow_up_state: "none",
  appointment_at: null,
  appointment_kind: null,
  whatsapp_agreed: false,
  sibling_guardian_id: null,
  duplicate_of: null,
  student_id: STUDENT,
  fee_receipt_id: RECEIPT,
  admitted_at: "2026-06-10T05:00:00Z",
  contact_cleared: false,
  created_at: "2026-06-01T05:00:00Z",
  updated_at: "2026-06-10T05:00:00Z",
  version: 3,
  phone: null,
  notes: null,
  whatsapp_agreed_at: null,
  whatsapp_agreed_by_name: null,
  timeline: [],
  duplicates: [],
  siblings: [],
  can_send_confirmation: false,
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes[`GET /bff/api/v1/admissions/enquiries/${ENQUIRY}`] = () => Response.json(DETAIL);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

/** FR-ENQ-042 (listed in D102): the receipt link shows only for roles that can open it. */
describe("admitted enquiry receipt link", () => {
  it.each([["fee.collect"], ["finance.read"]])("shows the receipt link with %s", async (perm) => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["admissions.read", perm]));
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    const link = await screen.findByRole("link", { name: "Open the admission fee receipt" });
    expect(link.getAttribute("href")).toContain(`/fees/receipts/${RECEIPT}`);
  });

  it("hides it for a custom role with admissions but no fee permission", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["admissions.read", "student.read_basic"]));
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    expect(await screen.findByRole("link", { name: "Open the student record" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Open the admission fee receipt" })).toBeNull();
  });
});

/** FR-ENQ-043: the student record link shows only for roles that can read students. */
describe("admitted enquiry student record link", () => {
  it("shows the student link with student.read_basic", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["admissions.read", "student.read_basic"]));
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    const link = await screen.findByRole("link", { name: "Open the student record" });
    expect(link.getAttribute("href")).toContain(`/students/${STUDENT}`);
  });

  it("hides it for a custom role with admissions but no student read", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["admissions.read", "fee.collect"]));
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    expect(
      await screen.findByRole("link", { name: "Open the admission fee receipt" }),
    ).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Open the student record" })).toBeNull();
  });
});

/** FR-SHW-007: a screen reader reads each detail with its label, the notes too. */
it("FR-SHW-007: every label of the enquiry's details stands right under its list", async () => {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["admissions.read"]));
  stub.routes[`GET /bff/api/v1/admissions/enquiries/${ENQUIRY}`] = () =>
    Response.json({ ...DETAIL, notes: "Called twice" });
  const { container } = renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
  await screen.findByText("Called twice");
  const lost = [...container.querySelectorAll("dt, dd")].filter(
    (el) => !el.matches("dl > *, dl > div > *"),
  );
  expect(lost.map((el) => el.textContent)).toEqual([]);
});

const THIS_YEAR = "01920000-0000-7000-8000-0000000000a9";
const OTHER_CLASS = "01920000-0000-7000-8000-0000000000c9";
const SECTION = "01920000-0000-7000-8000-0000000000d1";
const PLAN = "01920000-0000-7000-8000-0000000000f1";
const OVERVIEW = {
  today: "2026-06-10",
  academic_year_id: THIS_YEAR,
  years: [{ id: THIS_YEAR, label: "27-28", is_current: true }],
  classes: [{ class_id: OTHER_CLASS, class_label: "Class 1", seats: null, remaining: null }],
  stage_counts: { new: 1 },
  due_today: 0,
  overdue: 0,
  staff: [],
  messaging_ready: false,
  fees_on: true,
};

describe("the office edits and admits an enquiry (wave A2-9)", () => {
  const open = { ...DETAIL, stage: "offered", student_id: null, fee_receipt_id: null };
  beforeEach(() => {
    stub.routes["GET /bff/api/v1/admissions/overview"] = () => Response.json(OVERVIEW);
    stub.routes[`GET /bff/api/v1/admissions/enquiries/${ENQUIRY}`] = () => Response.json(open);
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["admissions.read", "admissions.manage", "admissions.admit"]));
  });

  it("keeps the enquiry's own year and class when they are no longer offered (FR-UX-OFF-024)", async () => {
    stub.routes[`PUT /bff/api/v1/admissions/enquiries/${ENQUIRY}`] = () => Response.json(open);
    const user = userEvent.setup();
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    await user.click(
      await screen.findByRole("button", { name: messages.en.admissions.detail.edit }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByRole("textbox", { name: /Notes/ }), "Called twice");
    await user.click(
      within(dialog).getByRole("button", { name: messages.en.admissions.detail.saveChanges }),
    );
    await waitFor(() =>
      expect(stub.callsTo(`PUT /bff/api/v1/admissions/enquiries/${ENQUIRY}`)).toHaveLength(1),
    );
    const body = JSON.parse(
      stub.callsTo(`PUT /bff/api/v1/admissions/enquiries/${ENQUIRY}`)[0]?.body ?? "{}",
    );
    // The first class and year of the list were sent instead.
    expect(body).toMatchObject({
      academic_year_id: DETAIL.academic_year_id,
      class_id: DETAIL.class_id,
      notes: "Called twice",
    });
  });

  it("asks for the cheque's details and explains a closed day (FR-UX-OFF-023)", async () => {
    stub.routes[`GET /bff/api/v1/admissions/enquiries/${ENQUIRY}/admit-preview`] = () =>
      Response.json({
        proposed_admission_no: "ADM/42",
        seats_remaining: null,
        sections: [{ id: SECTION, name: "A" }],
        sibling: null,
        guardian_name: "Synthetic Parent",
        fees_on: true,
        can_collect_fee: true,
        plans: [{ id: PLAN, name: "Class 9 plan" }],
      });
    stub.routes[`POST /bff/api/v1/admissions/enquiries/${ENQUIRY}:admit`] = () =>
      problem(409, "day_closed");
    const t = messages.en.admissions.admit;
    const c = messages.en.fees.counter;
    const user = userEvent.setup();
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    await user.click(
      await screen.findByRole("button", { name: messages.en.admissions.detail.admit }),
    );
    const dialog = await screen.findByRole("dialog");
    // FR-FIT-016: today is filled in, and the enquiring parent's name goes into their own box.
    const date = await within(dialog).findByLabelText(new RegExp(t.admissionDate));
    expect(date).toHaveValue(formatDisplayDate(todayInIndia()));
    const who = within(dialog).getByLabelText(new RegExp(t.relationship));
    await user.selectOptions(who, "mother");
    expect(within(dialog).getByLabelText(t.motherName)).toHaveValue("Synthetic Parent");
    await user.selectOptions(who, "father");
    expect(within(dialog).getByLabelText(t.motherName)).toHaveValue("");
    expect(within(dialog).getByLabelText(t.fatherName)).toHaveValue("Synthetic Parent");
    await user.click(within(dialog).getByLabelText(t.takeFee));
    await user.type(within(dialog).getByRole("textbox", { name: t.amount }), "500");
    await user.selectOptions(within(dialog).getByLabelText(t.mode), "cheque");
    await user.click(within(dialog).getByRole("button", { name: t.confirm }));
    expect(stub.callsTo(`POST /bff/api/v1/admissions/enquiries/${ENQUIRY}:admit`)).toHaveLength(0);
    expect(within(dialog).getAllByText(c.errors.chequeNumber).length).toBeGreaterThan(0);
    await user.selectOptions(within(dialog).getByLabelText(t.section), SECTION);
    await user.type(within(dialog).getByLabelText(c.chequeNumber), "004521");
    await user.type(within(dialog).getByLabelText(c.bankName), "SBI");
    await user.type(within(dialog).getByLabelText(c.chequeDate), "2026-06-09");
    await user.click(within(dialog).getByRole("button", { name: t.confirm }));
    // The fee counter's own words, not "this changed while you were working".
    expect(
      await within(dialog).findByText(messages.en.fees.errors.day_closed.title),
    ).toBeInTheDocument();
  });

  it("a role with admissions.admit but not admissions.manage can admit (FR-UX-ERR-007)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["admissions.read", "admissions.admit"]));
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    const da = messages.en.admissions.detail;
    expect(await screen.findByRole("button", { name: da.admit })).toBeEnabled();
    for (const name of [da.logCall, da.moveStage, da.edit]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
  });

  it("a person who left stays named, and another can be chosen (FR-UX-ERR-008)", async () => {
    const LEFT = "01920000-0000-7000-8000-0000000000b1";
    const HERE = "01920000-0000-7000-8000-0000000000b2";
    stub.routes[`GET /bff/api/v1/admissions/enquiries/${ENQUIRY}`] = () =>
      Response.json({ ...open, assigned: { membership_id: LEFT, display_name: "Synthetic Ravi" } });
    stub.routes["GET /bff/api/v1/admissions/overview"] = () =>
      Response.json({
        ...OVERVIEW,
        staff: [{ membership_id: HERE, display_name: "Synthetic Latha" }],
      });
    stub.routes[`PUT /bff/api/v1/admissions/enquiries/${ENQUIRY}`] = () => Response.json(open);
    const en = messages.en.admissions;
    const user = userEvent.setup();
    renderWithIntl(<EnquiryScreen enquiryId={ENQUIRY} />);
    await user.click(await screen.findByRole("button", { name: en.detail.edit }));
    const dialog = within(await screen.findByRole("dialog"));
    const picker = dialog.getByRole("combobox", { name: en.entry.assigned });
    expect(picker).toHaveValue(LEFT);
    expect(
      within(picker).getByRole("option", { name: "Synthetic Ravi (no longer here)" }),
    ).toBeInTheDocument();
    expect(picker).toHaveAccessibleDescription(en.entry.assignedLeftHint);
    await user.selectOptions(picker, HERE);
    await user.click(dialog.getByRole("button", { name: en.detail.saveChanges }));
    await waitFor(() =>
      expect(stub.callsTo(`PUT /bff/api/v1/admissions/enquiries/${ENQUIRY}`)).toHaveLength(1),
    );
    const [sent] = stub.callsTo(`PUT /bff/api/v1/admissions/enquiries/${ENQUIRY}`);
    expect(JSON.parse(sent?.body ?? "{}")).toMatchObject({ assigned_membership_id: HERE });
  });

  it("the pipeline lists the year its counts are for (FR-UX-OFF-025)", async () => {
    stub.routes["POST /bff/api/v1/admissions/enquiries/search"] = () =>
      Response.json({ data: [], next_cursor: null, total: 0, limit: 200 });
    renderWithIntl(<BoardScreen />);
    await waitFor(() =>
      expect(stub.callsTo("POST /bff/api/v1/admissions/enquiries/search")).toHaveLength(1),
    );
    expect(
      JSON.parse(stub.callsTo("POST /bff/api/v1/admissions/enquiries/search")[0]?.body ?? "{}"),
    ).toMatchObject({ academic_year_id: THIS_YEAR, open_only: true });
  });

  it("a stage whose enquiries are past the board's 200 never says None (FR-QA5-151)", async () => {
    stub.routes["GET /bff/api/v1/admissions/overview"] = () =>
      Response.json({ ...OVERVIEW, stage_counts: { ...OVERVIEW.stage_counts, new: 30 } });
    stub.routes["POST /bff/api/v1/admissions/enquiries/search"] = () =>
      Response.json({ data: [], next_cursor: null, total: 30, limit: 200 });
    renderWithIntl(<BoardScreen />);
    const stage = (await screen.findByRole("heading", { name: /^New/ })).closest("li");
    expect(stage).not.toBeNull();
    await waitFor(() => expect(stage).toHaveTextContent("30 more in the register"));
    expect(within(stage as HTMLElement).queryByText(messages.en.admissions.board.empty)).toBeNull();
  });
});

describe("the desk's numbers and its list (FR-DDA-162)", () => {
  it("says which year its open enquiries are of, as the list holds every year's", async () => {
    stub.routes["GET /bff/api/v1/admissions/overview"] = () => Response.json(OVERVIEW);
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["admissions.read"]));
    stub.routes["POST /bff/api/v1/admissions/enquiries/search"] = () =>
      Response.json({ data: [], next_cursor: null, total: 0, limit: 50 });
    renderWithIntl(<RegisterScreen />);
    expect(await screen.findByText("Open enquiries for 27-28")).toBeInTheDocument();
  });
});

describe("seats of the year that has not started (FR-DDA-242)", () => {
  it("says that the children who will move up are not counted yet", async () => {
    stub.routes["GET /bff/api/v1/admissions/overview"] = () =>
      Response.json({
        ...OVERVIEW,
        years: [
          { id: THIS_YEAR, label: "27-28", is_current: false },
          { id: "01920000-0000-7000-8000-0000000000a0", label: "26-27", is_current: true },
        ],
        classes: [{ class_id: OTHER_CLASS, class_label: "Class 2", seats: 40, remaining: 39 }],
      });
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["admissions.read"]));
    stub.routes["POST /bff/api/v1/admissions/enquiries/search"] = () =>
      Response.json({ data: [], next_cursor: null, total: 0, limit: 50 });
    renderWithIntl(<RegisterScreen />);
    expect(await screen.findByText(/Seats left: Class 2 39/)).toBeInTheDocument();
    expect(screen.getByText(/move up are counted only after the promotion/)).toBeInTheDocument();
  });
});

/** Whether closing the tab now would ask first (the shared unsaved-changes warning). */
function asksBeforeLeaving(): boolean {
  const event = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(event);
  return event.defaultPrevented;
}

describe("leaving an enquiry half taken down (FR-DDA-513)", () => {
  it("asks once the child's name is typed, and not after it is saved", async () => {
    const en = messages.en.admissions;
    stub.routes["GET /bff/api/v1/admissions/overview"] = () => Response.json(OVERVIEW);
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["admissions.read", "admissions.manage"]));
    stub.routes["POST /bff/api/v1/admissions/enquiries/search"] = () =>
      Response.json({ data: [], next_cursor: null, total: 0, limit: 50 });
    stub.routes["POST /bff/api/v1/admissions/enquiries"] = () =>
      Response.json({ ...DETAIL, stage: "new" }, { status: 201 });
    renderWithIntl(<RegisterScreen />);
    const form = within(await screen.findByRole("form", { name: en.entry.title }));
    expect(asksBeforeLeaving()).toBe(false);
    await userEvent.type(
      form.getByRole("textbox", { name: en.entry.childFirstName }),
      "Synthetica",
    );
    expect(asksBeforeLeaving()).toBe(true);
    await userEvent.selectOptions(
      form.getByRole("combobox", { name: en.entry.class }),
      OVERVIEW.classes[0]!.class_id,
    );
    await userEvent.type(form.getByRole("textbox", { name: en.entry.guardianName }), "Parent");
    await userEvent.selectOptions(form.getByRole("combobox", { name: en.entry.source }), "walk_in");
    await userEvent.click(form.getByRole("button", { name: en.entry.save }));
    await waitFor(() =>
      expect(stub.callsTo("POST /bff/api/v1/admissions/enquiries")).toHaveLength(1),
    );
    await waitFor(() => expect(asksBeforeLeaving()).toBe(false));
  });
});
