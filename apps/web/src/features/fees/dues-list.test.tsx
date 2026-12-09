import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { narrowDues, type DuesRow } from "./dues-list";
import { DuesScreen } from "./DuesScreen";

/**
 * "Whom do I call today" on the dues list (FR-UI-072): find, follow-up and order without a
 * second request, 50 rows at a time, and nothing typed in the address or a saved view.
 * Synthetic names only.
 */

let search = new URLSearchParams();
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees/dues",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => search,
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.fees.dues;
const id = (n: number) => `0192f3a4-0000-7000-8000-${String(n).padStart(12, "0")}`;

function row(n: number, over: Partial<DuesRow> = {}): DuesRow {
  return {
    account_id: id(n),
    student_id: id(10_000 + n),
    display_name: `Synthetica Student ${n}`,
    admission_no: `F-${String(n).padStart(4, "0")}`,
    class_section: `Class ${(n % 10) + 1}-A`,
    overdue: `${1000 + n}.00`,
    oldest_due_on: "2026-06-15",
    balance: `${1000 + n}.00`,
    last_payment_on: null,
    academic_year_id: id(1),
    academic_year_label: "2026-27",
    earlier_year: false,
    sponsored: "0.00",
    last_contact_on: "2026-11-08",
    paused_until: null,
    promise_status: null,
    promised_by: null,
    ...over,
  };
}

const ROWS = [
  row(1, { promise_status: "broken", promised_by: "2026-11-01" }),
  row(2, { overdue: "999999.00", last_contact_on: null }),
  row(3, { paused_until: "2026-12-01", class_section: "Class 10-A" }),
  ...Array.from({ length: 70 }, (_, i) => row(i + 4)),
];

let stub: BffStub;
beforeEach(() => {
  search = new URLSearchParams();
  window.history.replaceState(null, "", "/fees/dues");
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(["finance.read"], { roles: ["principal"] }));
  stub.routes["GET /bff/api/v1/classes"] = () => Response.json({ data: [], next_cursor: null });
  stub.routes["GET /bff/api/v1/fees/dues"] = () =>
    Response.json({
      as_of: "2026-11-09",
      students: ROWS.length,
      total_overdue: "1234567.00",
      arrears_students: 0,
      arrears_total: "0.00",
      followups: {
        no_contact: 1,
        no_contact_days: 14,
        paused: 1,
        promises_broken: 1,
        promises_due: 0,
        promises_due_soon: 0,
      },
      rows: ROWS,
    });
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

const students = () =>
  screen
    .getAllByRole("row")
    .slice(1)
    .map((tr) => within(tr).getAllByRole("link")[0]?.textContent);

describe("narrowing the list (FR-UI-072)", () => {
  const base = { asOf: "2026-11-09", noContactDays: 14 };

  it("counts no contact with the API's own days", () => {
    const rows = [
      row(1, { last_contact_on: "2026-10-26" }),
      row(2, { last_contact_on: "2026-10-25" }),
      row(3, { last_contact_on: null }),
    ];
    expect(narrowDues(rows, { ...base, followup: "none" }).map((r) => r.account_id)).toEqual([
      id(2),
      id(3),
    ]);
  });

  it("finds by any part of the name or the admission number and orders without changing the API's rows", () => {
    expect(narrowDues(ROWS, { ...base, text: "student f-0002" })).toEqual([ROWS[1]]);
    expect(narrowDues(ROWS, { ...base, order: "largest" })[0]).toBe(ROWS[1]);
    const classes = narrowDues(ROWS.slice(0, 3), { ...base, order: "class" });
    expect(classes.map((r) => r.class_section)).toEqual(["Class 2-A", "Class 3-A", "Class 10-A"]);
    expect(ROWS[0]?.account_id).toBe(id(1));
  });
});

describe("the dues list", () => {
  it("shows 50 rows at a time and keeps the typed name out of the address", async () => {
    const user = userEvent.setup();
    renderWithIntl(<DuesScreen />);
    await screen.findByText("Synthetica Student 1");
    expect(students()).toHaveLength(50);
    await user.click(screen.getByRole("button", { name: messages.en.ui.pagination.next }));
    expect(students()).toHaveLength(23);
    await user.type(screen.getByLabelText(en.find), "Student 2");
    // A new search starts on its first page.
    expect(students()[0]).toBe("Synthetica Student 2");
    expect(window.location.href).not.toContain("Student");
    expect(stub.callsTo("GET /bff/api/v1/fees/dues")).toHaveLength(1);
  });

  it("the follow-up filter is in the address and needs no second request", async () => {
    const user = userEvent.setup();
    renderWithIntl(<DuesScreen />);
    await screen.findByText("Synthetica Student 1");
    await user.selectOptions(screen.getByLabelText(en.columns.followup), "broken");
    await waitFor(() => expect(students()).toEqual(["Synthetica Student 1"]));
    expect(new URL(window.location.href).searchParams.get("followup")).toBe("broken");
    expect(stub.callsTo("GET /bff/api/v1/fees/dues")).toHaveLength(1);
  });

  it("FR-QA5-166: the CSV holds the follow-up filter's rows and says when the typed name is not applied", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["finance.read", "fee.report"], { roles: ["principal"] }));
    stub.routes["GET /bff/api/v1/fees/dues.csv"] = () =>
      new Response("student\n", { headers: { "content-type": "text/csv" } });
    Object.assign(URL, { createObjectURL: vi.fn(() => "blob:csv"), revokeObjectURL: vi.fn() });
    const user = userEvent.setup();
    renderWithIntl(<DuesScreen />);
    await screen.findByText("Synthetica Student 1");
    await user.selectOptions(screen.getByLabelText(en.columns.followup), "broken");
    await user.click(screen.getByRole("button", { name: messages.en.ui.more }));
    await user.click(await screen.findByRole("menuitem", { name: en.csv }));
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/fees/dues.csv")).toHaveLength(1));
    const [call] = stub.callsTo("GET /bff/api/v1/fees/dues.csv");
    expect(call?.url.searchParams.get("followup")).toBe("broken");
    // A typed name never goes to the address: the menu says the file is without it.
    await user.type(screen.getByLabelText(en.find), "Student 1");
    await user.click(screen.getByRole("button", { name: messages.en.ui.more }));
    expect(await screen.findByRole("menuitem", { name: en.csvWithoutName })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: en.csv })).not.toBeInTheDocument();
  });

  it("opens on the filters of the address; words it does not know are left out", async () => {
    search = new URLSearchParams("followup=none&order=sideways&class=everyone");
    renderWithIntl(<DuesScreen />);
    await waitFor(() => expect(students()).toEqual(["Synthetica Student 2"]));
    expect(screen.getByLabelText(en.order)).toHaveValue("oldest");
    const [call] = stub.callsTo("GET /bff/api/v1/fees/dues");
    expect(call?.url.searchParams.has("class_id")).toBe(false);
  });
});
