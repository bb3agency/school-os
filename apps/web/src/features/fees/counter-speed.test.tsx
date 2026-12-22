import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { CounterScreen } from "./CounterScreen";
import { cashChange, quickAmounts, stepAmount } from "./counter-amounts";
import type { Account, DueLine, FeeStatus, Receipt } from "./data";

/**
 * Fewer keys at the fee counter (FR-UI-070): the mode from inside the amount, one instalment
 * more or less, the change to give back, the last receipt again. Synthetic values only.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees/collect",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.fees.counter;
const re = (text: string) => new RegExp(text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
const ACCOUNT = "0192f3a4-0000-7000-8000-00000000fa01";
const STUDENT = "0192f3a4-0000-7000-8000-00000000fa02";
const RECEIPTS = "POST /bff/api/v1/fees/receipts";

function line(no: number, label: string, due: string, over: Partial<DueLine> = {}): DueLine {
  return {
    sponsored: "0.00",
    refunded: "0.00",
    instalment_no: no,
    label,
    due_on: `2026-0${5 + no}-15`,
    head_id: `0192f3a4-0000-7000-8000-00000000fb0${no}`,
    head_code: "TUI",
    head_name: "Tuition fee",
    collectable: true,
    charged: due,
    concession: "0.00",
    late_fee: "0.00",
    adjustment: "0.00",
    paid: "0.00",
    due,
    overdue: false,
    ...over,
  };
}

const LINES = [
  line(1, "Term 1", "7500.00", { overdue: true }),
  line(1, "Term 1", "100.00", { overdue: true, head_id: null, head_name: null }),
  line(2, "Term 2", "12000.00"),
  line(3, "Term 3", "12000.00"),
];
const STATUS: FeeStatus = {
  enabled: true,
  today: "2026-11-09",
  financial_year: "2026-27",
  day_closed: false,
  paper_size: "A5",
  online_payments: "test",
};
const ACCOUNT_OUT: Account = {
  id: ACCOUNT,
  student_id: STUDENT,
  display_name: "Synthetica Quick",
  admission_no: "F-0301",
  class_section: "Class IX A",
  academic_year_id: "0192f3a4-0000-7000-8000-00000000fa03",
  plan_id: "0192f3a4-0000-7000-8000-00000000fa04",
  plan_name: "Synthetic plan",
  category_code: null,
  status: "open",
  lines: LINES,
  totals: {
    sponsored: "0.00",
    charged: "31500.00",
    concessions: "0.00",
    late_fees: "100.00",
    adjustments: "0.00",
    paid: "0.00",
    refunded: "0.00",
    balance: "31600.00",
    overdue: "7600.00",
    collectable: "31600.00",
  },
  pending_requests: 0,
  version: 1,
};
const RECEIPT: Receipt = {
  id: "0192f3a4-0000-7000-8000-00000000fa05",
  receipt_number: "RCT/2026-27/000301",
  financial_year: "2026-27",
  receipt_date: "2026-11-09",
  amount: "7600.00",
  amount_in_words: "Synthetic amount in words",
  mode: "cheque",
  mode_details: {},
  utr: null,
  status: "issued",
  account_id: ACCOUNT,
  student_id: STUDENT,
  student_name: "Synthetica Quick",
  class_section: "Class IX A",
  admission_no: "F-0301",
  collected_by: null,
  collected_by_name: "Synthetic Clerk",
  issued_at: "2026-11-09T05:00:00Z",
  lines: [],
  content_sha256: "0".repeat(64),
  pdf_status: "queued",
  cancelled_on: null,
  cancellation: null,
  refunded: "0.00",
  refunds: [],
  version: 1,
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(["fee.collect"], { roles: ["office_staff"] }));
  stub.routes["GET /bff/api/v1/fees/status"] = () => Response.json(STATUS);
  stub.routes[`GET /bff/api/v1/fees/accounts/${ACCOUNT}`] = () => Response.json(ACCOUNT_OUT);
  stub.routes[RECEIPTS] = () => Response.json(RECEIPT, { status: 201 });
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

describe("amounts worked out from the lines (FR-UI-070)", () => {
  it("offers the overdue part, the next instalment when it differs, and everything", () => {
    expect(quickAmounts(LINES, 3_160_000)).toEqual([
      { id: "overdue", paise: 760_000 },
      { id: "all", paise: 3_160_000 },
    ]);
    const early = LINES.map((one) => ({ ...one, overdue: false }));
    expect(quickAmounts(early, 3_160_000)).toEqual([
      { id: "instalment", paise: 760_000, label: "Term 1" },
      { id: "all", paise: 3_160_000 },
    ]);
    // Nothing to choose between.
    expect(quickAmounts([line(1, "Term 1", "500.00")], 50_000)).toEqual([]);
  });

  it("steps by one instalment and stops at what is due", () => {
    const step = (from: number, way: "up" | "down") => stepAmount(LINES, 3_160_000, from, way);
    expect(step(3_160_000, "down")).toBe(1_960_000);
    expect(step(1_960_000, "down")).toBe(760_000);
    expect(step(760_000, "down")).toBe(760_000);
    expect(step(500_000, "up")).toBe(760_000);
    expect(step(3_160_000, "up")).toBe(3_160_000);
  });

  it("works out the change in whole paise", () => {
    expect(cashChange("8000", "7600.50")).toEqual({ kind: "return", paise: 39_950 });
    expect(cashChange("7000", "7600")).toEqual({ kind: "short", paise: 60_000 });
    expect(cashChange("7600", "7600.00")).toEqual({ kind: "exact", paise: 0 });
    expect(cashChange("", "7600")).toBeNull();
    expect(cashChange("abc", "7600")).toBeNull();
  });
});

describe("the counter from inside the amount (FR-UI-070)", () => {
  it("a cheque for the overdue part: Q, the number, the bank, Enter", async () => {
    const user = userEvent.setup();
    renderWithIntl(<CounterScreen initialAccountId={ACCOUNT} />);
    const amount = await screen.findByLabelText(re(en.amount));
    await waitFor(() => expect(amount).toHaveFocus());
    expect(amount).toHaveValue("7600.00");
    expect(amount).toHaveFocus();
    // The letter is a key, never text in the amount, and goes on to the cheque's number.
    await user.keyboard("q");
    expect(screen.getByRole("radio", { name: /^Cheque/ })).toBeChecked();
    expect(screen.getByLabelText(en.chequeNumber)).toHaveFocus();
    await user.keyboard("123456{Tab}State Bank of India{Enter}");
    expect(await screen.findByText(RECEIPT.receipt_number)).toBeInTheDocument();
    expect(JSON.parse(stub.callsTo(RECEIPTS)[0]?.body ?? "{}")).toMatchObject({
      amount: "7600.00",
      mode: "cheque",
      mode_details: {
        cheque_number: "123456",
        bank_name: "State Bank of India",
        // Today until the clerk changes it.
        cheque_date: "2026-11-09",
      },
    });
  });

  it("U and B go to their reference, C back to cash and stays in the amount", async () => {
    const user = userEvent.setup();
    renderWithIntl(<CounterScreen initialAccountId={ACCOUNT} />);
    const amount = await screen.findByLabelText(re(en.amount));
    await waitFor(() => expect(amount).toHaveFocus());
    await user.keyboard("u");
    expect(screen.getByLabelText(re(en.utr))).toHaveFocus();
    await user.click(amount);
    await user.keyboard("b");
    expect(screen.getByLabelText(re(en.reference))).toHaveFocus();
    await user.click(amount);
    await user.keyboard("c");
    expect(screen.getByRole("radio", { name: /^Cash/ })).toBeChecked();
    expect(amount).toHaveFocus();
    expect(stub.callsTo(RECEIPTS)).toHaveLength(0);
  });

  it("one press takes the overdue part; the cash given says what to give back and is not sent", async () => {
    const user = userEvent.setup();
    renderWithIntl(<CounterScreen initialAccountId={ACCOUNT} />);
    const amount = await screen.findByLabelText(re(en.amount));
    const quick = screen.getByRole("group", { name: en.quick.label });
    // FR-FIT-053: the overdue part is on the form already, not the whole year.
    expect(within(quick).getByRole("button", { name: /Overdue/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.click(within(quick).getByRole("button", { name: /Everything/ }));
    expect(amount).toHaveValue("31600.00");
    await user.click(within(quick).getByRole("button", { name: /Overdue/ }));
    expect(amount).toHaveValue("7600.00");
    expect(amount).toHaveFocus();
    await user.type(screen.getByLabelText(en.cash.given), "8000");
    expect(screen.getByText(en.cash.return).closest("p")).toHaveTextContent("₹400.00");
    await user.keyboard("{Enter}");
    await screen.findByText(RECEIPT.receipt_number);
    const body = JSON.parse(stub.callsTo(RECEIPTS)[0]?.body ?? "{}") as Record<string, unknown>;
    expect(body).toEqual({
      account_id: ACCOUNT,
      amount: "7600.00",
      mode: "cash",
      mode_details: {},
      utr: null,
      allocations: null,
    });
  });

  it("the next student starts with the last receipt ready to print again, without its name", async () => {
    const user = userEvent.setup();
    renderWithIntl(<CounterScreen initialAccountId={ACCOUNT} />);
    await waitFor(async () => expect(await screen.findByLabelText(re(en.amount))).toHaveFocus());
    await user.keyboard("{Enter}");
    await screen.findByText(en.savedTitle);
    await user.keyboard("n");
    const again = await screen.findByRole("link", { name: re(en.printAgain) });
    expect(again).toHaveAttribute("href", `/bff/api/v1/fees/receipts/${RECEIPT.id}/print`);
    expect(screen.getByText(RECEIPT.receipt_number)).toBeInTheDocument();
    expect(screen.queryByText(RECEIPT.student_name)).toBeNull();
  });
});
