import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  CSRF,
  installBffStub,
  page,
  problem,
  uninstallBffStub,
  type BffStub,
} from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { InvoiceDetailScreen } from "./InvoiceDetailView";

/**
 * Payment reminders on the operator invoice page (FR-PLT-067, FR-PLT-068; docs/16 §5.8b):
 * GET /platform/invoices/{id}/reminders lists every step with its day and status, whether
 * e-mail is set up and the pause; operators with `platform.invoices.manage` pause (reason
 * 10-500 characters) and resume. Synthetic data only.
 */

const T = "0192f3a4-0000-7000-8000-000000000001";
const OP = "0192f3a4-0000-7000-8000-0000000000f1";
const INV = "0192f3a4-0000-7000-8000-00000000c001";
const rm = messages.en.platform.invoices.reminders;
const vm = messages.en.validation;

const INVOICE = (status = "issued") => ({
  id: INV,
  tenant_id: T,
  subscription_id: "0192f3a4-0000-7000-8000-00000000b001",
  invoice_number: "SOS/26-27/000123",
  financial_year: "2026-27",
  status,
  period_start: "2026-09-01",
  period_end: "2026-09-30",
  issue_date: "2026-09-01",
  due_date: "2026-09-15",
  supplier_legal_name: "SchoolOS",
  supplier_gstin: "37AAAAA0000A1Z5",
  supplier_state_code: "37",
  recipient_legal_name: "Sample Education Society",
  recipient_gstin: null,
  place_of_supply_state_code: "37",
  tax_type: "cgst_sgst",
  taxable_value_inr: "5000.00",
  cgst_inr: "450.00",
  sgst_inr: "450.00",
  igst_inr: "0.00",
  total_inr: "5900.00",
  amount_paid_inr: "0.00",
  tds_inr: "0.00",
  balance_due_inr: "5900.00",
  notes: null,
  void_reason: null,
  version: 2,
});

const STEPS = [
  {
    key: "issued",
    offset_days: 0,
    relative_to: "issue",
    send_on: "2026-09-01",
    sent_at: "2026-09-01T03:30:00Z",
    status: "sent",
    with_payment_link: true,
  },
  {
    key: "due_soon",
    offset_days: -3,
    relative_to: "due",
    send_on: "2026-09-12",
    sent_at: null,
    status: "outcome_unknown",
    with_payment_link: false,
  },
  {
    key: "due_today",
    offset_days: 0,
    relative_to: "due",
    send_on: "2026-09-15",
    sent_at: null,
    status: "rejected",
    with_payment_link: false,
  },
  {
    key: "overdue_7",
    offset_days: 7,
    relative_to: "due",
    send_on: "2026-09-22",
    sent_at: null,
    status: "not_sent",
    with_payment_link: false,
  },
  {
    key: "overdue_14",
    offset_days: 14,
    relative_to: "due",
    send_on: "2026-09-29",
    sent_at: null,
    status: "scheduled",
    with_payment_link: false,
  },
];

const OPEN = { enabled: true, paused: false, steps: STEPS };
const PAUSED = {
  ...OPEN,
  paused: true,
  paused_at: "2026-09-16T05:00:00Z",
  paused_by: OP,
  paused_by_name: "Synthetic Billing Admin",
  pause_reason: "School agreed to pay after the term fee collection",
};

const GET = `GET /bff/api/v1/platform/invoices/${INV}/reminders`;
const PAUSE = `POST /bff/api/v1/platform/invoices/${INV}/reminders/pause`;
const RESUME = `POST /bff/api/v1/platform/invoices/${INV}/reminders/resume`;

let stub: BffStub;
let reminders: Record<string, unknown>;
let invoice: ReturnType<typeof INVOICE>;
let permissions: string[];
beforeEach(() => {
  reminders = OPEN;
  invoice = INVOICE();
  permissions = ["platform.tenants.read", "platform.invoices.read", "platform.invoices.manage"];
  stub = installBffStub("operator");
  stub.routes["GET /bff/api/v1/platform/me"] = () =>
    Response.json({ operator_id: OP, roles: ["billing_admin"], permissions, step_up_fresh: true });
  stub.routes["GET /bff/api/v1/platform/tenants"] = () => page([]);
  stub.routes[`GET /bff/api/v1/platform/invoices/${INV}`] = () => Response.json(invoice);
  stub.routes[`GET /bff/api/v1/platform/invoices/${INV}/payments`] = () => Response.json([]);
  stub.routes[`GET /bff/api/v1/platform/invoices/${INV}/payment-links`] = () =>
    Response.json({ enabled: false, data: [] });
  stub.routes[GET] = () => Response.json(reminders);
});
afterEach(uninstallBffStub);

async function remindersTable() {
  renderWithIntl(<InvoiceDetailScreen invoiceId={INV} />);
  const table = await screen.findByRole("table", { name: rm.title });
  await within(table).findByText(rm.step.issued);
  await waitFor(() =>
    expect(stub.callsTo("GET /bff/api/v1/platform/me").length).toBeGreaterThan(0),
  );
  return table;
}

function rowOf(table: HTMLElement, label: string): HTMLElement {
  const row = within(table).getByText(label).closest("tr");
  if (!row) throw new Error(`no row for ${label}`);
  return row;
}

describe("invoice payment reminders (FR-PLT-067, FR-PLT-068, docs/16 §5.8b)", () => {
  it("lists every step with its status and whether the payment link was included", async () => {
    const table = await remindersTable();
    expect(within(rowOf(table, rm.step.issued)).getByText(rm.status.sent)).toBeInTheDocument();
    expect(within(rowOf(table, rm.step.issued)).getByText(rm.linkYes)).toBeInTheDocument();
    const unknown = rowOf(table, rm.step.due_soon);
    expect(within(unknown).getByText(rm.status.outcome_unknown)).toBeInTheDocument();
    expect(within(unknown).getByText(rm.statusNote.outcome_unknown)).toBeInTheDocument();
    expect(within(unknown).getByText(rm.linkNo)).toBeInTheDocument();
    expect(
      within(rowOf(table, rm.step.due_today)).getByText(rm.status.rejected),
    ).toBeInTheDocument();
    expect(
      within(rowOf(table, rm.step.overdue_7)).getByText(rm.status.not_sent),
    ).toBeInTheDocument();
    expect(
      within(rowOf(table, rm.step.overdue_14)).getByText(rm.status.scheduled),
    ).toBeInTheDocument();
    expect(screen.queryByText(rm.emailOffTitle)).toBeNull();
    expect(screen.getByRole("button", { name: rm.pause })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: rm.resume })).toBeNull();
  });

  it("says when e-mail is not set up, and a read-only operator gets no pause or resume", async () => {
    permissions = ["platform.tenants.read", "platform.invoices.read"];
    reminders = { ...PAUSED, enabled: false };
    await remindersTable();
    expect(screen.getByText(rm.emailOffTitle)).toBeInTheDocument();
    expect(screen.getByText(rm.pausedTitle)).toBeInTheDocument();
    expect(screen.getByText(/Synthetic Billing Admin/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: rm.pause })).toBeNull();
    expect(screen.queryByRole("button", { name: rm.resume })).toBeNull();
  });

  it("offers no pause for a paid invoice", async () => {
    invoice = { ...INVOICE("paid"), balance_due_inr: "0.00", amount_paid_inr: "5900.00" };
    await remindersTable();
    expect(screen.queryByRole("button", { name: rm.pause })).toBeNull();
  });

  it("pauses with a reason of 10-500 characters and shows who paused and why", async () => {
    const user = userEvent.setup();
    stub.routes[PAUSE] = () => {
      reminders = PAUSED;
      return Response.json(PAUSED);
    };
    await remindersTable();
    await user.click(screen.getByRole("button", { name: rm.pause }));
    const dialog = screen.getByRole("dialog", { name: rm.pauseTitle });
    await user.type(within(dialog).getByLabelText(rm.reason), "Too short");
    await user.click(within(dialog).getByRole("button", { name: rm.pause }));
    expect(await within(dialog).findByText(vm.reasonTooShort)).toBeInTheDocument();
    expect(stub.callsTo(PAUSE)).toHaveLength(0);
    await user.clear(within(dialog).getByLabelText(rm.reason));
    await user.type(within(dialog).getByLabelText(rm.reason), PAUSED.pause_reason);
    await user.click(within(dialog).getByRole("button", { name: rm.pause }));
    await waitFor(() => expect(stub.callsTo(PAUSE)).toHaveLength(1));
    const call = stub.callsTo(PAUSE)[0];
    expect(call?.headers.get("x-csrf-token")).toBe(CSRF);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ reason: PAUSED.pause_reason });
    expect(await screen.findByText(rm.pausedTitle)).toBeInTheDocument();
    expect(screen.getByText(`Reason: ${PAUSED.pause_reason}`)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: rm.resume })).toBeInTheDocument();
  });

  it("resumes, and explains 409 not_paused in plain words, then shows the current state", async () => {
    const user = userEvent.setup();
    reminders = PAUSED;
    stub.routes[RESUME] = () => {
      reminders = OPEN;
      return problem(409, "not_paused");
    };
    await remindersTable();
    await user.click(screen.getByRole("button", { name: rm.resume }));
    const dialog = screen.getByRole("dialog", { name: rm.resumeTitle });
    await user.click(within(dialog).getByRole("button", { name: rm.resume }));
    expect(await within(dialog).findByText(rm.errors.not_paused.title)).toBeInTheDocument();
    await waitFor(() => expect(stub.callsTo(GET).length).toBeGreaterThan(1));
    expect(stub.callsTo(RESUME)[0]?.body ?? "").toBe("");
  });

  it("explains 409 already_paused and invalid_state", async () => {
    const user = userEvent.setup();
    let attempts = 0;
    stub.routes[PAUSE] = () => {
      attempts += 1;
      return problem(409, attempts === 1 ? "already_paused" : "invalid_state");
    };
    await remindersTable();
    await user.click(screen.getByRole("button", { name: rm.pause }));
    const dialog = screen.getByRole("dialog", { name: rm.pauseTitle });
    await user.type(within(dialog).getByLabelText(rm.reason), PAUSED.pause_reason);
    const confirm = within(dialog).getByRole("button", { name: rm.pause });
    await user.click(confirm);
    expect(await within(dialog).findByText(rm.errors.already_paused.title)).toBeInTheDocument();
    await user.click(confirm);
    expect(await within(dialog).findByText(rm.errors.invalid_state.title)).toBeInTheDocument();
  });
});
