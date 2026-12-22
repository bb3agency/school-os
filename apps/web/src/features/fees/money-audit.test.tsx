import { QueryClient } from "@tanstack/react-query";
import * as z from "@/lib/zod";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { Dues } from "./AccountScreen";
import { ChequesScreen } from "./ChequesScreen";
import { CounterScreen } from "./CounterScreen";
import { FamilyPanel } from "./FamilyCounter";
import { ReceiptDetailScreen, refundSchema } from "./ReceiptDetailScreen";
import type { DueLine } from "./data";

/** The money screens audited again (wave Q5-4; FR-QA5-041..050). Synthetic values only. */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const fees = messages.en.fees;
const re = (text: string) => new RegExp(text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
const ACCOUNT = "0192f3a4-0000-7000-8000-00000000a501";
const STUDENT = "0192f3a4-0000-7000-8000-00000000a502";
const RECEIPT = "0192f3a4-0000-7000-8000-00000000a503";
const OTHER = "0192f3a4-0000-7000-8000-00000000a504";

function line(no: number, due: string, over: Partial<DueLine> = {}): DueLine {
  return {
    instalment_no: no,
    label: `Term ${no}`,
    due_on: "2026-06-15",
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
    overdue: no === 1,
    sponsored: "0.00",
    refunded: "0.00",
    ...over,
  };
}

function account(lines: DueLine[], collectable: string, overdue: string) {
  const zero = "0.00";
  return {
    id: ACCOUNT,
    student_id: STUDENT,
    display_name: "Synthetica Audit",
    admission_no: "F-0501",
    class_section: "Class IX A",
    academic_year_id: OTHER,
    plan_id: OTHER,
    plan_name: "Synthetic plan",
    category_code: null,
    status: "open",
    lines,
    totals: {
      charged: collectable,
      concessions: zero,
      late_fees: zero,
      adjustments: zero,
      paid: zero,
      refunded: zero,
      balance: collectable,
      overdue,
      collectable,
      sponsored: zero,
    },
    pending_requests: 0,
    version: 1,
  };
}

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/fees/status"] = () =>
    Response.json({
      enabled: true,
      today: "2026-11-09",
      financial_year: "2026-27",
      day_closed: false,
      paper_size: "A5",
    });
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(permissions, { roles: ["accountant"] }));
}

describe("the dues of an account add up (FR-QA5-041, FR-QA5-043)", () => {
  it("money given back and a sponsor's part have a column only when there is any", () => {
    const plain = renderWithIntl(<Dues account={{ lines: [line(1, "900.00")] }} />);
    expect(screen.queryByRole("columnheader", { name: fees.counter.columns.refunded })).toBeNull();
    plain.unmount();
    renderWithIntl(
      <Dues
        account={{
          lines: [
            line(1, "300.00", {
              charged: "1000.00",
              paid: "1000.00",
              refunded: "500.00",
              sponsored: "200.00",
            }),
            line(1, "295.00", {
              head_id: null,
              head_code: null,
              head_name: "Cheque return charge",
              charged: "0.00",
              adjustment: "295.00",
            }),
          ],
        }}
      />,
    );
    const returned = screen.getByRole("columnheader", { name: fees.counter.columns.refunded });
    expect(returned).toBeVisible();
    expect(
      screen.getByRole("columnheader", { name: fees.counter.columns.sponsored }),
    ).toBeVisible();
    expect(screen.getAllByText("Cheque return charge").length).toBeGreaterThan(0);
    expect(screen.queryByText(fees.counter.lateFee, { selector: "td" })).toBeNull();
  });
});

describe("the amount at the counter (FR-QA5-047)", () => {
  it("follows the dues until something is typed", async () => {
    signedIn(["fee.collect"]);
    let paidElsewhere = false;
    stub.routes[`GET /bff/api/v1/fees/accounts/${ACCOUNT}`] = () =>
      Response.json(
        paidElsewhere
          ? account([line(2, "800.00")], "800.00", "0.00")
          : account([line(1, "700.00"), line(2, "800.00")], "1500.00", "700.00"),
      );
    stub.routes[`GET /bff/api/v1/fees/accounts/${OTHER}`] = () =>
      Response.json({ ...account([line(1, "50.00")], "50.00", "50.00"), id: OTHER });
    const found = (accountId: string, name: string) => ({
      account_id: accountId,
      student_id: STUDENT,
      display_name: name,
      admission_no: "F-0501",
      class_section: "Class IX A",
      academic_year_id: OTHER,
      balance: "800.00",
      overdue: "0.00",
      status: "open",
      earlier_years_due: "0.00",
      parent_name: null,
      earlier_year: false,
      academic_year_label: null,
    });
    stub.routes["POST /bff/api/v1/fees/accounts/search"] = () =>
      Response.json([found(ACCOUNT, "Synthetica Audit"), found(OTHER, "Synthetica Next")]);
    const user = userEvent.setup();
    const amount = () => screen.findByLabelText(re(fees.counter.amount));
    async function open(name: RegExp) {
      const search = screen.getByRole("combobox", { name: re(fees.counter.searchLabel) });
      await user.clear(search);
      await user.type(search, "Synthetica");
      await user.click(await screen.findByRole("option", { name }));
    }
    // As in the app: what was read stays for a while.
    const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000 } } });
    renderWithIntl(<CounterScreen initialAccountId={ACCOUNT} />, { queryClient });
    expect(await amount()).toHaveValue("700.00");
    await open(/Synthetica Next/);
    await waitFor(async () => expect(await amount()).toHaveValue("50.00"));
    // The first child again: another counter took the first term in between.
    paidElsewhere = true;
    await open(/Synthetica Audit/);
    await waitFor(async () => expect(await amount()).toHaveValue("800.00"));
    // What the clerk typed stays.
    await user.clear(await amount());
    await user.type(await amount(), "300");
    expect(await amount()).toHaveValue("300");
  });
});

const CHEQUE = {
  receipt_id: RECEIPT,
  receipt_number: "RCT/2026-27/000501",
  receipt_date: "2026-11-08",
  receipt_status: "issued",
  amount: "300.00",
  cheque_number: "123456",
  bank_name: "Synthetic Bank",
  cheque_date: "2026-11-08",
  student_name: "Synthetica One",
  class_section: "Class IX A",
  cheque_status: "received",
  deposited_on: null,
  cleared_on: null,
  cleared_from_statement: false,
  returned_on: null,
  cancellation_id: null,
  deposit_overdue: false,
  post_dated: false,
  good_until: "2027-02-08",
  shared_with: [OTHER],
};
const SIBLING = {
  ...CHEQUE,
  receipt_id: OTHER,
  receipt_number: "RCT/2026-27/000502",
  amount: "301.00",
  student_name: "Synthetica Two",
  shared_with: [RECEIPT],
};

describe("one cheque for two children (FR-QA5-046, FR-QA5-050)", () => {
  function listed(over: object = {}) {
    stub.routes["GET /bff/api/v1/fees/cheques"] = () =>
      Response.json({
        as_of: "2026-11-09",
        date_from: "2026-10-10",
        date_to: "2026-11-09",
        deposit_due_days: 2,
        items: [
          { ...CHEQUE, ...over },
          { ...SIBLING, ...over },
        ],
        counts: { received: 2, deposited: 0, cleared: 0, returned: 0 },
        truncated: false,
      });
  }

  it("is ticked, counted and deposited as one", async () => {
    signedIn(["fee.collect"]);
    listed();
    stub.routes["POST /bff/api/v1/fees/cheques/deposited"] = () =>
      Response.json({ deposited: 1, already_deposited: 0, skipped: [] });
    const user = userEvent.setup();
    renderWithIntl(<ChequesScreen />);
    const table = await screen.findByRole("region", { name: fees.cheques.tableLabel });
    expect(within(table).getAllByText("One cheque for 2 receipts")).toHaveLength(2);
    const [tick] = within(table).getAllByRole("checkbox", { name: "Cheque 123456" });
    await user.click(tick as HTMLElement);
    expect(screen.getByText(/1 cheque chosen, ₹601\.00/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Mark 1 cheque deposited" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Mark 1 cheque deposited" }));
    const post = "POST /bff/api/v1/fees/cheques/deposited";
    await waitFor(() => expect(stub.callsTo(post)).toHaveLength(1));
    expect(JSON.parse(stub.callsTo(post)[0]?.body ?? "{}")).toMatchObject({
      receipt_ids: [RECEIPT, OTHER],
    });
  });

  it("says before it is returned that every receipt is cancelled, and wants a whole reason", async () => {
    signedIn(["fee.collect", "fee.reconcile"]);
    listed({ cheque_status: "deposited", deposited_on: "2026-11-09" });
    const user = userEvent.setup();
    renderWithIntl(<ChequesScreen />);
    const table = await screen.findByRole("region", { name: fees.cheques.tableLabel });
    const [back] = within(table).getAllByRole("button", { name: /Returned by bank/ });
    await user.click(back as HTMLElement);
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("This one cheque paid 2 receipts");
    const reason = within(dialog).getByLabelText(re(fees.cheques.returnReason));
    await user.clear(reason);
    await user.type(reason, "NSF");
    await user.click(within(dialog).getByRole("button", { name: fees.cheques.returnConfirm }));
    expect(within(dialog).getByText(messages.en.validation.reasonTooShort)).toBeVisible();
  });

  it("a person who may not ask for a cancellation is not offered it", async () => {
    signedIn(["fee.reconcile"]);
    listed({ cheque_status: "deposited", deposited_on: "2026-11-09" });
    renderWithIntl(<ChequesScreen />);
    await screen.findByRole("region", { name: fees.cheques.tableLabel });
    expect(screen.queryByRole("button", { name: /Returned by bank/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Mark deposited/ })).toBeDisabled();
  });
});

describe("a refund by the school's cheque (FR-QA5-048)", () => {
  const body = { amount: "100", reason: "Synthetic reason long enough" };

  it("needs the cheque's number; a transfer's reference may come later", () => {
    const schema = refundSchema(z, 50_000);
    expect(schema.safeParse({ ...body, mode: "cheque" }).success).toBe(false);
    expect(schema.safeParse({ ...body, mode: "cheque", cheque_number: "004512" }).success).toBe(
      true,
    );
    expect(schema.safeParse({ ...body, mode: "bank_transfer" }).success).toBe(true);
    expect(schema.safeParse({ ...body, mode: "bank_transfer", reference: "x" }).success).toBe(
      false,
    );
    expect(schema.safeParse({ ...body, mode: "cash" }).success).toBe(true);
  });

  it("sends the number typed", async () => {
    signedIn(["fee.collect", "fee.refund.request"]);
    stub.routes[`GET /bff/api/v1/fees/receipts/${RECEIPT}`] = () =>
      Response.json({
        id: RECEIPT,
        receipt_number: "RCT/2026-27/000501",
        financial_year: "2026-27",
        receipt_date: "2026-11-08",
        amount: "500.00",
        amount_in_words: "Synthetic amount in words",
        mode: "cash",
        mode_details: {},
        utr: null,
        status: "issued",
        account_id: ACCOUNT,
        student_id: STUDENT,
        student_name: "Synthetica One",
        class_section: "Class IX A",
        admission_no: "F-0501",
        collected_by: null,
        collected_by_name: "Synthetic Clerk",
        issued_at: "2026-11-08T05:00:00Z",
        lines: [],
        content_sha256: "0".repeat(64),
        pdf_status: "ready",
        cancelled_on: null,
        cancellation: null,
        refunded: "0.00",
        refunds: [],
        version: 1,
      });
    const post = `POST /bff/api/v1/fees/receipts/${RECEIPT}/refunds`;
    stub.routes[post] = () => Response.json({ id: OTHER }, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<ReceiptDetailScreen receiptId={RECEIPT} />);
    await user.click(await screen.findByRole("button", { name: /More/ }));
    await user.click(await screen.findByRole("menuitem", { name: fees.receipt.requestRefund }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(re(fees.receipt.refundAmount)), "100");
    await user.selectOptions(within(dialog).getByLabelText(re(fees.receipt.refundMode)), "cheque");
    await user.type(within(dialog).getByLabelText(fees.receipt.refundCheque), "004512");
    await user.type(within(dialog).getByLabelText(re(fees.receipt.reason)), body.reason);
    await user.click(within(dialog).getByRole("button", { name: fees.receipt.requestRefund }));
    await waitFor(() => expect(stub.callsTo(post)).toHaveLength(1));
    expect(JSON.parse(stub.callsTo(post)[0]?.body ?? "{}")).toEqual({
      amount: "100",
      mode: "cheque",
      mode_details: { cheque_number: "004512" },
      reason: body.reason,
    });
  });
});

describe("a family payment pressed again (FR-QA5-049)", () => {
  it("keeps its key while the first try still runs, and one moment sends one request", async () => {
    const part = (accountId: string, amount: string) => ({
      account_id: accountId,
      academic_year_id: OTHER,
      academic_year_label: "2026-27",
      earlier_year: false,
      balance: amount,
      overdue: amount,
      collectable: amount,
      oldest_due_on: "2026-07-15",
    });
    const child = (studentId: string, name: string, accountId: string, amount: string) => ({
      student_id: studentId,
      display_name: name,
      admission_no: "F-1",
      class_section: "Class IX A",
      status: "active",
      selected: studentId === STUDENT,
      linked_by: [],
      accounts: [part(accountId, amount)],
      collectable: amount,
    });
    stub.routes[`GET /bff/api/v1/fees/students/${STUDENT}/family`] = () =>
      Response.json({
        student_id: STUDENT,
        as_of: "2026-11-12",
        members: [
          child(STUDENT, "Synthetica Anu", ACCOUNT, "3500.00"),
          child(OTHER, "Synthetica Ravi", RECEIPT, "2000.00"),
        ],
        total_collectable: "5500.00",
        max_accounts: 8,
        modes: ["cash", "cheque", "bank_transfer", "card"],
      });
    const post = "POST /bff/api/v1/fees/family-payments";
    const answers = [
      () => problem(502, "bad_gateway"),
      () => problem(409, "idempotency_in_progress"),
      () => Response.json({ receipts: [], amount: "5500.00", mode: "cash" }, { status: 201 }),
    ];
    stub.routes[post] = () => (answers.shift() ?? (() => problem(500, "internal")))();
    const user = userEvent.setup();
    renderWithIntl(<FamilyPanel studentId={STUDENT} />);
    await user.click(await screen.findByRole("button", { name: fees.counter.family.open }));
    const form = screen.getByRole("form", { name: fees.counter.family.formLabel });
    for (let press = 1; press <= 3; press += 1) {
      act(() => {
        fireEvent.submit(form);
        fireEvent.submit(form);
      });
      await waitFor(() => expect(stub.callsTo(post)).toHaveLength(press));
      if (press < 3) {
        await waitFor(() =>
          expect(within(form).getByRole("button", { name: /receipts/ })).toBeEnabled(),
        );
      }
    }
    await screen.findByText(fees.counter.family.savedTitle);
    const keys = stub.callsTo(post).map((call) => call.headers.get("idempotency-key"));
    expect(new Set(keys).size).toBe(1);
  });
});
