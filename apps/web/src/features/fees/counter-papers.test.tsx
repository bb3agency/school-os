import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { printPage } from "@/lib/print-page";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { concessionTargets, wideTargets } from "./AccountScreen";
import { cashCountOf, CashCountFields, countedPaise } from "./CashCount";
import { startInstalment } from "./CounterAddFee";
import { startAmount } from "./counter-amounts";
import { CounterScreen } from "./CounterScreen";
import { depositable } from "./cheques";
import type { Account, DueLine, FeeStatus, Receipt } from "./data";
import { slipsHref } from "./DueSlips";
import { receiptsHref } from "./family";

/** The counter as schools work it (wave N1-3): FR-FIT-040..057 in the browser. */

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof Navigation>()),
  usePathname: () => "/fees/collect",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({ locale: "en" }),
}));

const en = messages.en.fees;
const ACCOUNT = "0192f3a4-0000-7000-8000-00000000fb01";
const STUDENT = "0192f3a4-0000-7000-8000-00000000fb02";
const YEAR = "0192f3a4-0000-7000-8000-00000000fb03";
const ADDON = "0192f3a4-0000-7000-8000-00000000fb04";
const RECEIPTS = "POST /bff/api/v1/fees/receipts";

function line(no: number, due: string, extra: Partial<DueLine> = {}): DueLine {
  return {
    instalment_no: no,
    label: `Term ${no}`,
    due_on: no === 1 ? "2026-06-15" : "2027-01-15",
    head_id: "0192f3a4-0000-7000-8000-00000000fb10",
    head_code: "TUI",
    head_name: "Tuition fee",
    collectable: true,
    charged: "12000.00",
    concession: "0.00",
    late_fee: "0.00",
    adjustment: "0.00",
    paid: "0.00",
    due,
    overdue: no === 1,
    sponsored: "0.00",
    refunded: "0.00",
    ...extra,
  };
}

const ACCOUNT_OUT = {
  id: ACCOUNT,
  student_id: STUDENT,
  display_name: "Synthetica Paper",
  admission_no: "F-0401",
  class_section: "Class IX A",
  academic_year_id: YEAR,
  plan_id: YEAR,
  plan_name: "Synthetic plan",
  category_code: null,
  status: "open",
  lines: [line(1, "7500.00"), line(2, "12000.00")],
  totals: {
    sponsored: "0.00",
    charged: "24000.00",
    concessions: "0.00",
    late_fees: "0.00",
    adjustments: "0.00",
    paid: "4500.00",
    refunded: "0.00",
    balance: "19500.00",
    overdue: "7500.00",
    collectable: "19500.00",
  },
  pending_requests: 0,
  version: 1,
} as Account;

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(["fee.collect", "fee.manage"], { roles: ["accountant"] }));
  stub.routes["GET /bff/api/v1/fees/status"] = () =>
    Response.json({
      enabled: true,
      today: "2026-11-09",
      financial_year: "2026-27",
      day_closed: false,
      paper_size: "A5",
      online_payments: "test",
    } satisfies FeeStatus);
  stub.routes[`GET /bff/api/v1/fees/accounts/${ACCOUNT}`] = () => Response.json(ACCOUNT_OUT);
  stub.routes["GET /bff/api/v1/fees/addons"] = () =>
    Response.json({
      amounts_shown: true,
      gst_note: "",
      items: [
        {
          id: ADDON,
          academic_year_id: YEAR,
          head_id: YEAR,
          head_code: "IDC",
          head_name: "ID card",
          head_kind: "other",
          label: "ID card and tag",
          active: true,
          assigned: 3,
          amounts: { "1": "150.00" },
          total: "150.00",
          version: 1,
        },
      ],
    });
  stub.routes[RECEIPTS] = () =>
    Response.json(
      { id: ACCOUNT, receipt_number: "RCT/2026-27/000401", account_id: ACCOUNT } as Receipt,
      { status: 201 },
    );
});
afterEach(() => {
  uninstallBffStub();
  vi.restoreAllMocks();
  expect(intlErrors).toEqual([]);
});

async function open() {
  const user = userEvent.setup();
  renderWithIntl(<CounterScreen initialAccountId={ACCOUNT} />);
  const amount = await screen.findByLabelText(/^Amount \(₹\)/);
  await waitFor(() => expect(amount).toHaveFocus());
  return { user, amount };
}
const sent = () => JSON.parse(stub.callsTo(RECEIPTS)[0]?.body ?? "{}") as Record<string, unknown>;

describe("the amount starts with what most parents pay (FR-FIT-053)", () => {
  it("overdue, else the next instalment, never more than is due", () => {
    expect(startAmount(ACCOUNT_OUT.lines, 1_950_000)).toBe(750_000);
    expect(startAmount([line(1, "7500.00", { overdue: false }), line(2, "1.00")], 750_100)).toBe(
      750_000,
    );
    expect(startAmount([], 500)).toBe(500);
  });
});

describe("ways to pay (FR-FIT-040, FR-FIT-042, FR-FIT-043)", () => {
  it("D is the card machine: the approval code, never a card number", async () => {
    const { user } = await open();
    await user.keyboard("d");
    const code = screen.getByLabelText(new RegExp(`^${en.counter.approvalCode}`));
    expect(code).toHaveFocus();
    await user.keyboard("12{Enter}");
    expect(screen.getAllByText(en.counter.errors.approvalCode).length).toBeGreaterThan(0);
    expect(stub.callsTo(RECEIPTS)).toHaveLength(0);
    await user.type(code, "3456{Enter}");
    await screen.findByText("RCT/2026-27/000401");
    expect(sent()).toMatchObject({ mode: "card", mode_details: { approval_code: "123456" } });
  });

  it("cash paid in at the bank takes the slip's own number and day", async () => {
    const { user } = await open();
    await user.keyboard("b4512");
    await user.click(screen.getByRole("checkbox", { name: en.counter.paidIn }));
    await user.click(screen.getByLabelText(new RegExp(`^${en.counter.slipNumber}`)));
    await user.keyboard("{Enter}");
    await screen.findByText("RCT/2026-27/000401");
    expect(sent()).toMatchObject({
      mode: "bank_transfer",
      mode_details: { reference: "4512", paid_in_on: "2026-11-09" },
    });
  });

  it("who brought the money and a note go on the receipt", async () => {
    const { user } = await open();
    await user.click(screen.getByText(en.counter.moreFields));
    await user.type(screen.getByLabelText(en.counter.paidByName), "Synthetica Uncle");
    await user.type(screen.getByLabelText(en.counter.note), "Rest by the 25th{Enter}");
    await screen.findByText("RCT/2026-27/000401");
    expect(sent()).toMatchObject({ paid_by_name: "Synthetica Uncle", note: "Rest by the 25th" });
  });
});

describe("a fee added at the counter (FR-FIT-056)", () => {
  it("charges the chosen add-on to this student", async () => {
    stub.routes[`POST /bff/api/v1/fees/addons/${ADDON}/assign`] = () =>
      Response.json({ dry_run: false, students: 1, assigned: 1, charges_posted: 1, skipped: [] });
    const { user } = await open();
    await user.click(await screen.findByRole("button", { name: en.counter.addFee.open }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: en.counter.addFee.confirm }));
    await waitFor(() =>
      expect(
        JSON.parse(stub.callsTo(`POST /bff/api/v1/fees/addons/${ADDON}/assign`)[0]?.body ?? "{}"),
      ).toEqual({ student_ids: [STUDENT], start_instalment: 1 }),
    );
  });

  it("says so when the student has it already", async () => {
    stub.routes[`POST /bff/api/v1/fees/addons/${ADDON}/assign`] = () =>
      Response.json({ skipped: [{ student_id: STUDENT, reason: "already_assigned" }] });
    const { user } = await open();
    await user.click(await screen.findByRole("button", { name: en.counter.addFee.open }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: en.counter.addFee.confirm }));
    expect(
      await within(dialog).findByText(en.errors.addon_already_assigned.title),
    ).toBeInTheDocument();
  });

  it("starts the bus from the next instalment, an ID card at its only one", () => {
    const lines = ACCOUNT_OUT.lines;
    expect(startInstalment({ amounts: { "1": "5.00", "2": "5.00" } }, lines, "2026-11-09")).toBe(2);
    expect(startInstalment({ amounts: { "1": "5.00" } }, lines, "2026-11-09")).toBe(1);
  });
});

describe("one concession for the year (FR-FIT-055)", () => {
  const BUS = "0192f3a4-0000-7000-8000-00000000fb11";
  const lines = [
    line(1, "0.00"),
    line(2, "12000.00"),
    line(3, "12000.00"),
    line(3, "800.00", { head_id: BUS, head_name: "Bus" }),
    line(1, "100.00", { head_id: null, head_name: null, charged: "0.00" }),
  ];
  const TUI = lines[0]?.head_id ?? "";

  it("offers each head with several open instalments, and all of them", () => {
    expect(wideTargets(lines).map((w) => w.head_id)).toEqual([null, TUI]);
    expect(wideTargets([line(1, "5.00")])).toEqual([]);
  });

  it("asks for the lines still to pay, never a paid one or a late fee", () => {
    expect(concessionTargets(`all:${TUI}`, lines)).toEqual([
      { instalment_no: 2, head_id: TUI },
      { instalment_no: 3, head_id: TUI },
    ]);
    expect(concessionTargets("all", lines)).toHaveLength(3);
    expect(concessionTargets(`1:${TUI}`, lines)).toEqual([{ instalment_no: 1, head_id: TUI }]);
  });
});

describe("the counted drawer (FR-FIT-046)", () => {
  it("adds notes and coins in paise; nothing typed is nothing counted", () => {
    expect(countedPaise({ "500": "2", "20": "1" }, "7.50")).toBe(102_750);
    expect(countedPaise({ "500": "" }, "")).toBeNull();
    const form = new FormData();
    form.set("note:500", "15");
    form.set("note:50", "");
    form.set("coins", "");
    expect(cashCountOf(form)).toEqual({ notes: { "500": 15 }, coins: "0.00" });
    expect(cashCountOf(new FormData())).toBeNull();
  });

  it("says at once whether it agrees with the receipts", async () => {
    const user = userEvent.setup();
    renderWithIntl(
      <CashCountFields
        report={{ denominations: [500, 100], cash_to_hand_over: "1100.00" }}
        errors={{}}
      />,
    );
    await user.type(screen.getByLabelText("Number of ₹500 notes"), "2");
    expect(screen.getByRole("status")).toHaveTextContent("₹100.00 short");
    expect(screen.getByText(en.daily.drawer.noteNeeded)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Number of ₹100 notes"), "1");
    expect(screen.getByRole("status")).toHaveTextContent(en.daily.drawer.agrees);
  });
});

describe("cheques and papers (FR-FIT-044, FR-FIT-050, FR-FIT-057)", () => {
  it("a cheque dated ahead is not taken to the bank today", () => {
    const base = { cheque_status: "received", receipt_status: "issued" } as const;
    expect(
      depositable([
        { ...base, post_dated: true },
        { ...base, post_dated: false },
      ] as unknown as Parameters<typeof depositable>[0]),
    ).toHaveLength(1);
  });

  it("opens the print pages through the BFF with ids and dates only", () => {
    expect(slipsHref({ class_id: "", due_by: "2026-11-09" })).toBe(
      "/bff/api/v1/fees/dues/slips/print?due_by=2026-11-09",
    );
    expect(receiptsHref(["a", "b"])).toBe(
      "/bff/api/v1/fees/family-payments/receipts?receipt_ids=a&receipt_ids=b",
    );
  });
});

describe("one press prints (FR-FIT-054)", () => {
  function fakeWindow(body: string) {
    const doc = document.implementation.createHTMLDocument("print");
    doc.head.innerHTML = body;
    const view = Object.assign(new EventTarget(), {
      document: doc,
      closed: false,
      focus: vi.fn(),
      print: vi.fn(),
      close: vi.fn(),
    });
    vi.spyOn(window, "open").mockReturnValue(view as unknown as Window);
    return view;
  }

  it("asks for the dialog once the page is there and closes the tab after it", () => {
    const view = fakeWindow("<style>p{margin:0}</style>");
    printPage("/bff/api/v1/fees/receipts/x/print", { close: true });
    expect(view.print).not.toHaveBeenCalled();
    view.dispatchEvent(new Event("load"));
    expect(view.print).toHaveBeenCalledOnce();
    view.dispatchEvent(new Event("afterprint"));
    expect(view.close).toHaveBeenCalledOnce();
  });

  it("shows an error page without printing it, and never opens another address", () => {
    const view = fakeWindow("");
    printPage("/bff/api/v1/fees/receipts/x/print");
    view.dispatchEvent(new Event("load"));
    expect(view.print).not.toHaveBeenCalled();
    printPage("https://example.org/");
    expect(window.open).toHaveBeenCalledOnce();
  });
});
