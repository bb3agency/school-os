import { QueryClient } from "@tanstack/react-query";
import * as z from "@/lib/zod";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { adjustmentSchema, concessionSchema } from "./AccountScreen";
import { AddonsScreen } from "./AddonsScreen";
import { CounterScreen } from "./CounterScreen";
import { EarlierYearsPanel } from "./CounterYears";
import type { Account, DueLine } from "./data";
import { FamilyPanel } from "./FamilyCounter";
import type { FamilyCounter } from "./family";
import { FeeSettingsScreen } from "./FeeSettingsScreen";
import { refundSchema } from "./ReceiptDetailScreen";
import { ReconcileScreen } from "./ReconcileScreen";
import { DuesScreen } from "./DuesScreen";

/**
 * Wave A2-9: the money screens as an office clerk uses them on a patchy line (FR-UX-OFF-013..
 * FR-UX-OFF-022). Synthetic names and amounts only.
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

const en = messages.en.fees;
const re = (text: string) => new RegExp(text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
const ANU = "0192f3a4-0000-7000-8000-00000000a701";
const RAVI = "0192f3a4-0000-7000-8000-00000000a702";
const OTHER = "0192f3a4-0000-7000-8000-00000000a703";
const ACC_ANU = "0192f3a4-0000-7000-8000-00000000a711";
const ACC_RAVI = "0192f3a4-0000-7000-8000-00000000a712";
const YEAR = "0192f3a4-0000-7000-8000-00000000a721";
const HEAD = "0192f3a4-0000-7000-8000-00000000f101";
const STATUS = {
  enabled: true,
  today: "2026-10-17",
  financial_year: "2026-27",
  day_closed: false,
  paper_size: "A5",
};

const LINE: DueLine = {
  sponsored: "0.00",
  refunded: "0.00",
  instalment_no: 1,
  label: "Term 1",
  due_on: "2026-09-17",
  head_id: HEAD,
  head_code: "TUI",
  head_name: "Tuition fee",
  collectable: true,
  charged: "3500.00",
  concession: "0.00",
  late_fee: "0.00",
  adjustment: "0.00",
  paid: "0.00",
  due: "3500.00",
  overdue: true,
};

function account(version = 1, due = "3500.00"): Account {
  return {
    id: ACC_ANU,
    student_id: ANU,
    display_name: "Synthetica Anu",
    admission_no: "F-0701",
    class_section: "Class IX A",
    academic_year_id: YEAR,
    plan_id: "0192f3a4-0000-7000-8000-00000000f302",
    plan_name: "Class IX 2026-27",
    category_code: null,
    status: "open",
    lines: [{ ...LINE, due }],
    totals: {
      sponsored: "0.00",
      charged: "3500.00",
      concessions: "0.00",
      late_fees: "0.00",
      adjustments: "0.00",
      paid: "0.00",
      refunded: "0.00",
      balance: due,
      overdue: due,
      collectable: due,
    },
    pending_requests: 0,
    version,
  };
}

function due(accountId: string, amount: string) {
  return {
    account_id: accountId,
    academic_year_id: YEAR,
    academic_year_label: "2026-27",
    earlier_year: false,
    balance: amount,
    overdue: amount,
    collectable: amount,
    oldest_due_on: "2026-07-15",
  };
}

function family(): FamilyCounter {
  const member = (id: string, name: string, accountId: string, amount: string, sel: boolean) => ({
    student_id: id,
    display_name: name,
    admission_no: "F-0701",
    class_section: "Class IX A",
    status: "active",
    selected: sel,
    linked_by: sel ? [] : ["father"],
    accounts: [due(accountId, amount)],
    collectable: amount,
  });
  return {
    student_id: ANU,
    as_of: "2026-11-12",
    members: [
      member(ANU, "Synthetica Anu", ACC_ANU, "3500.00", true),
      member(RAVI, "Synthetica Ravi", ACC_RAVI, "2000.00", false),
    ],
    total_collectable: "5500.00",
    max_accounts: 8,
    modes: ["cash", "cheque", "bank_transfer"],
  };
}

const RECEIPT = {
  id: "0192f3a4-0000-7000-8000-00000000f201",
  receipt_number: "RCT/2026-27/000123",
  receipt_date: "2026-10-17",
  amount: "3500.00",
  account_id: ACC_ANU,
  student_id: ANU,
  student_name: "Synthetica Anu",
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/fees/status"] = () => Response.json(STATUS);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(permissions, { roles: ["accountant"] }));
}

const RECEIPTS = "POST /bff/api/v1/fees/receipts";

describe("the fee counter on a patchy line", () => {
  it("FR-UX-OFF-013: shows the saved receipt at once, never a new payment form while the lists reload", async () => {
    signedIn(["fee.collect"]);
    let loads = 0;
    let finishStatus: () => void = () => undefined;
    stub.routes[`GET /bff/api/v1/fees/accounts/${ACC_ANU}`] = () =>
      Response.json((loads += 1) === 1 ? account() : account(2, "500.00"));
    stub.routes[RECEIPTS] = () => {
      // The next read of the day's status hangs, as on a slow office line.
      stub.routes["GET /bff/api/v1/fees/status"] = () =>
        new Promise<Response>((resolve) => {
          finishStatus = () => resolve(Response.json(STATUS));
        });
      return Response.json(RECEIPT, { status: 201 });
    };
    const user = userEvent.setup();
    renderWithIntl(<CounterScreen initialAccountId={ACC_ANU} />);
    const amount = await screen.findByLabelText(re(en.counter.amount));
    await user.clear(amount);
    await user.type(amount, "3000{Enter}");
    expect(await screen.findByText("RCT/2026-27/000123")).toBeInTheDocument();
    // No second form with the rest of the dues, where one more Enter made a second receipt.
    expect(screen.queryByRole("form", { name: en.counter.paymentTitle })).toBeNull();
    await act(async () => finishStatus());
  });

  it("FR-UX-OFF-014: Ctrl+Enter in the family form saves the family payment, not the one student's", async () => {
    signedIn(["fee.collect"]);
    stub.routes[`GET /bff/api/v1/fees/accounts/${ACC_ANU}`] = () => Response.json(account());
    stub.routes[`GET /bff/api/v1/fees/students/${ANU}/family`] = () => Response.json(family());
    stub.routes[RECEIPTS] = () => Response.json(RECEIPT, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<CounterScreen initialAccountId={ACC_ANU} />);
    await user.click(await screen.findByRole("button", { name: en.counter.family.open }));
    await user.click(screen.getByRole("button", { name: en.counter.family.clear }));
    const ravi = await screen.findByLabelText("Amount paid for Synthetica Ravi, 2026-27");
    await screen.findByRole("form", { name: en.counter.paymentTitle });
    await user.type(ravi, "1000");
    await user.keyboard("{Control>}{Enter}{/Control}");
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(stub.callsTo(RECEIPTS)).toHaveLength(0);
  });
});

describe("the family and earlier years panels of the next student", () => {
  /** Keeps unobserved answers, as the app does for 5 minutes. */
  const keeping = () =>
    new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });

  function Next({ panel }: { panel: (studentId: string) => React.ReactNode }) {
    const [student, setStudent] = useState(OTHER);
    return (
      <>
        <button type="button" onClick={() => setStudent(ANU)}>
          first student
        </button>
        <button type="button" onClick={() => setStudent(OTHER)}>
          next student
        </button>
        {panel(student)}
      </>
    );
  }

  it("FR-UX-OFF-015: do not carry over a saved payment or typed amounts; another payment starts empty", async () => {
    const other = family();
    const others = {
      ...other,
      student_id: OTHER,
      members: other.members.map((member, i) =>
        i === 0 ? { ...member, student_id: OTHER, display_name: "Synthetica Other" } : member,
      ),
    };
    stub.routes[`GET /bff/api/v1/fees/students/${ANU}/family`] = () => Response.json(family());
    stub.routes[`GET /bff/api/v1/fees/students/${OTHER}/family`] = () => Response.json(others);
    stub.routes["POST /bff/api/v1/fees/family-payments"] = () =>
      Response.json({ receipts: [], amount: "2000.00", mode: "cash" }, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<Next panel={(id) => <FamilyPanel studentId={id} />} />, "en", keeping());
    const open = { name: en.counter.family.open };
    await user.click(await screen.findByRole("button", open));
    await screen.findByLabelText("Amount paid for Synthetica Other, 2026-27");
    await user.click(screen.getByRole("button", { name: "first student" }));
    const anu = () => screen.getByLabelText("Amount paid for Synthetica Anu, 2026-27");
    await user.click(await screen.findByRole("button", open));
    await user.click(screen.getByRole("button", { name: en.counter.family.clear }));
    await user.type(anu(), "1000");
    await user.type(screen.getByLabelText("Amount paid for Synthetica Ravi, 2026-27"), "1000");
    await user.click(screen.getByRole("button", { name: "Save 2 receipts" }));
    await user.click(await screen.findByRole("button", { name: en.counter.family.another }));
    expect(anu()).toHaveValue("");
    await user.type(anu(), "1000");
    await user.type(screen.getByLabelText("Amount paid for Synthetica Ravi, 2026-27"), "1000");
    await user.click(screen.getByRole("button", { name: "Save 2 receipts" }));
    await screen.findByText(en.counter.family.savedTitle);
    await user.click(screen.getByRole("button", { name: "next student" }));
    expect(screen.queryByText(en.counter.family.savedTitle)).toBeNull();
    expect(screen.getByRole("button", open)).toBeInTheDocument();
  });

  it("FR-UX-OFF-015: the split starts from what this student owes", async () => {
    const years = (id: string, total: string) => ({
      student_id: id,
      years: [
        { ...due(ACC_ANU, "100.00") },
        { ...due(ACC_RAVI, total), academic_year_label: "2025-26", earlier_year: true },
      ],
      earlier_years_due: total,
      total_collectable: total,
      split: null,
    });
    for (const [id, total] of [
      [ANU, "4800.00"],
      [OTHER, "700.00"],
    ] as const) {
      stub.routes[`GET /bff/api/v1/fees/students/${id}/years`] = () =>
        Response.json(years(id, total));
    }
    const client = keeping();
    const user = userEvent.setup();
    renderWithIntl(
      <Next
        panel={(id) => (
          <EarlierYearsPanel
            studentId={id}
            currentAccountId={ACC_ANU}
            plan={null}
            onCollect={() => undefined}
            onSplit={() => undefined}
            onTakePart={() => undefined}
          />
        )}
      />,
      "en",
      client,
    );
    const split = () => screen.getByLabelText(re(en.counter.years.splitAmount));
    await screen.findByLabelText(re(en.counter.years.splitAmount));
    expect(split()).toHaveValue("700.00");
    await user.click(screen.getByRole("button", { name: "first student" }));
    await waitFor(() => expect(split()).toHaveValue("4,800.00"));
    await user.click(screen.getByRole("button", { name: "next student" }));
    await waitFor(() => expect(split()).toHaveValue("700.00"));
  });
});

describe("amounts typed with commas (₹1,250)", () => {
  it("FR-UX-OFF-016: reach the API as exact decimals in the concession, adjustment and refund forms", () => {
    const reason = "Agreed with the management";
    const target = `1:${HEAD}`;
    expect(
      concessionSchema(z).parse({
        concession_type: "merit",
        basis: "amount",
        value: "1,250",
        target,
        reason,
      }).value,
    ).toBe("1250");
    expect(
      adjustmentSchema(z, [LINE]).parse({
        target,
        amount: "-1,250.5",
        reason_code: "correction",
        reason,
      }).amount,
    ).toBe("-1250.5");
    expect(refundSchema(z, 200_000).parse({ amount: "1,250", mode: "cash", reason }).amount).toBe(
      "1250",
    );
  });
});

describe("settings that say they were saved", () => {
  it("FR-UX-OFF-017: fee settings: still says so once the saved version has loaded", async () => {
    signedIn(["fee.manage", "finance.read"]);
    let current = {
      paper_size: "A5",
      gst_note: "Exempt under entry 66",
      reminder_offsets: [0],
      min_reminder_amount: "100.00",
      version: 4,
    };
    stub.routes["GET /bff/api/v1/fees/settings"] = () => Response.json(current);
    stub.routes["PUT /bff/api/v1/fees/settings"] = async (request) => {
      current = { ...current, ...(await request.json()), version: 5 };
      return Response.json(current);
    };
    renderWithIntl(<FeeSettingsScreen />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText(en.settings.paperSize), "A4");
    await user.click(screen.getByRole("button", { name: en.settings.save }));
    await waitFor(() =>
      expect(stub.callsTo("GET /bff/api/v1/fees/settings").length).toBeGreaterThan(1),
    );
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.getByText(en.settings.saved)).toBeInTheDocument();
    // Typing again takes the message away.
    await user.selectOptions(screen.getByLabelText(en.settings.paperSize), "A5");
    expect(screen.queryByText(en.settings.saved)).toBeNull();
  });
});

describe("add-on fees", () => {
  const BASE = "/bff/api/v1/fees/addons";
  const addon = (n: number) => ({
    id: `0192f3a4-0000-7000-8000-00000000a00${n}`,
    academic_year_id: YEAR,
    head_id: HEAD,
    head_code: "VAN",
    head_name: "Transport fee",
    head_kind: "transport",
    label: `Band ${n}`,
    active: true,
    assigned: 0,
    amounts: { "1": "1500.00" },
    total: "1500.00",
    version: 1,
  });

  beforeEach(() => {
    signedIn(["fee.manage", "finance.read"]);
    stub.routes[`GET ${BASE}`] = () =>
      Response.json({ items: [addon(1), addon(2)], amounts_shown: true, gst_note: "Note." });
    for (const n of [1, 2]) {
      stub.routes[`GET ${BASE}/${addon(n).id}/students`] = () =>
        Response.json({
          addon_id: addon(n).id,
          label: `Band ${n}`,
          head_name: "Transport fee",
          amounts_shown: true,
          items: [],
        });
    }
    stub.routes["GET /bff/api/v1/fees/heads"] = () =>
      Response.json([
        {
          id: HEAD,
          code: "VAN",
          name: "Transport fee",
          kind: "transport",
          gst_exempt: true,
          active: true,
          sort_order: 1,
          tax_tuition: false,
          version: 1,
        },
      ]);
    stub.routes["GET /bff/api/v1/academic-years"] = () =>
      page([
        {
          id: YEAR,
          label: "2026-27",
          starts_on: "2026-06-01",
          ends_on: "2027-03-31",
          is_current: true,
        },
      ]);
    stub.routes["GET /bff/api/v1/classes"] = () =>
      page([
        { id: "c9", display_en: "Class IX", display_te: "IX", sort_order: 9 },
        { id: "c10", display_en: "Class X", display_te: "X", sort_order: 10 },
      ]);
    stub.routes["GET /bff/api/v1/sections"] = () =>
      page([
        { id: "s9a", class_id: "c9", academic_year_id: YEAR, name: "A" },
        { id: "s10a", class_id: "c10", academic_year_id: YEAR, name: "A" },
      ]);
  });

  async function fill(user: ReturnType<typeof userEvent.setup>, label: string) {
    const form = await screen.findByRole("region", { name: en.addons.create.title });
    const head = await within(form).findByRole("combobox", {
      name: re(en.addons.create.head),
    });
    await within(form).findByRole("option", { name: /Transport fee/ });
    await user.selectOptions(head, HEAD);
    await user.type(
      within(form).getByRole("textbox", { name: new RegExp(`^${en.addons.create.label}`) }),
      label,
    );
    await user.type(within(form).getByRole("textbox", { name: "Instalment 1" }), "9000");
    await user.click(within(form).getByRole("button", { name: en.addons.create.submit }));
  }

  it("FR-UX-OFF-018: a second add-on is a new request with its own key, and a lost answer reuses the key", async () => {
    let posts = 0;
    stub.routes[`POST ${BASE}`] = () =>
      (posts += 1) === 1
        ? problem(502, "bad_gateway")
        : Response.json({ ...addon(3), id: `n${posts}` }, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<AddonsScreen />);
    await fill(user, "Band 3");
    await screen.findByRole("alert");
    await user.click(screen.getByRole("button", { name: en.addons.create.submit }));
    await waitFor(() => expect(stub.callsTo(`POST ${BASE}`)).toHaveLength(2));
    await waitFor(() =>
      expect(
        screen.getByRole("textbox", { name: new RegExp(`^${en.addons.create.label}`) }),
      ).toHaveValue(""),
    );
    await fill(user, "Band 4");
    await waitFor(() => expect(stub.callsTo(`POST ${BASE}`)).toHaveLength(3));
    const keys = stub.callsTo(`POST ${BASE}`).map((call) => call.headers.get("Idempotency-Key"));
    expect(keys[1]).toBe(keys[0]);
    // The old key with another add-on was refused every time (422 idempotency_key_reused).
    expect(keys[2]).not.toBe(keys[0]);
  });

  it("FR-UX-OFF-018: says what is missing instead of doing nothing", async () => {
    const user = userEvent.setup();
    renderWithIntl(<AddonsScreen />);
    const form = await screen.findByRole("region", { name: en.addons.create.title });
    await user.type(within(form).getByRole("textbox", { name: "Instalment 1" }), "9000");
    await waitFor(() =>
      expect(within(form).getByRole("button", { name: en.addons.create.submit })).toBeEnabled(),
    );
    await user.click(within(form).getByRole("button", { name: en.addons.create.submit }));
    expect(await within(form).findByText(messages.en.validation.chooseOption)).toBeInTheDocument();
    expect(within(form).getByText(messages.en.validation.required)).toBeInTheDocument();
    expect(stub.callsTo(`POST ${BASE}`)).toHaveLength(0);
  });

  it("FR-UX-OFF-019: a checked result goes away when another section or add-on is chosen", async () => {
    stub.routes[`POST ${BASE}/${addon(1).id}/assign`] = () =>
      Response.json({
        dry_run: true,
        students: 30,
        assigned: 30,
        charges_posted: 30,
        replaced: 0,
        credits_proposed: 0,
        skipped: [],
      });
    const user = userEvent.setup();
    renderWithIntl(<AddonsScreen />);
    await user.click(await screen.findByRole("button", { name: "Students on Band 1" }));
    const section = () => screen.getByRole("combobox", { name: en.addons.assign.modes.section });
    await screen.findByRole("option", { name: /Class IX/ });
    await user.selectOptions(section(), "s9a");
    const check = () => screen.getByRole("button", { name: en.addons.assign.check });
    await user.click(check());
    expect(await screen.findByText(en.addons.result.checked)).toBeInTheDocument();
    await user.selectOptions(section(), "s10a");
    expect(screen.queryByText(en.addons.result.checked)).toBeNull();
    await user.click(check());
    expect(await screen.findByText(en.addons.result.checked)).toBeInTheDocument();
    // Changed while the check was on its way: its answer is not about this section.
    let answer: () => void = () => undefined;
    const route = `POST ${BASE}/${addon(1).id}/assign`;
    const ready = stub.routes[route];
    stub.routes[route] = (request, url) =>
      new Promise<Response>((resolve) => {
        answer = () => void Promise.resolve(ready?.(request, url)).then((out) => resolve(out!));
      });
    await user.selectOptions(section(), "s9a");
    await user.click(check());
    await user.selectOptions(section(), "s10a");
    answer();
    await waitFor(() => expect(check()).toBeEnabled());
    expect(screen.queryByText(en.addons.result.checked)).toBeNull();
    await user.selectOptions(section(), "s9a");
    expect(await screen.findByText(en.addons.result.checked)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Students on Band 2" }));
    expect(screen.queryByText(en.addons.result.checked)).toBeNull();
    expect(section()).toHaveValue("");
  });
});

describe("matching a bank credit with a receipt", () => {
  const STATEMENT = "0192f3a4-0000-7000-8000-00000000e001";
  const OLD = "0192f3a4-0000-7000-8000-00000000e109";
  const credit = (n: number, amount: string) => ({
    id: `0192f3a4-0000-7000-8000-00000000e20${n}`,
    import_id: STATEMENT,
    line_no: n,
    value_date: "2026-10-17",
    amount,
    ref_kind: "utr",
    utr_or_ref: "629187654321",
    narration: "UPI",
    narration_erased: false,
    match_status: "unmatched",
    match_kind: null,
    receipt: null,
    exception: null,
    conflict_receipt: null,
    ignore_reason: null,
    decided_by_name: null,
    decided_at: null,
    version: 1,
  });

  it("FR-UX-OFF-020: asks for the receipts of this amount, and only when the dialog opens", async () => {
    signedIn(["fee.reconcile"]);
    const statement = {
      id: STATEMENT,
      preset: "sbi",
      preset_version: 1,
      file_kind: "xlsx",
      period_from: "2026-10-15",
      period_to: "2026-10-17",
      line_count: 2,
      credit_count: 2,
      duplicate_count: 0,
      proposed_count: 0,
      imported_at: "2026-10-18T04:30:00Z",
      imported_by_name: "Synthetic Accountant",
    };
    stub.routes["GET /bff/api/v1/fees/bank-statements"] = () => Response.json([statement]);
    stub.routes["GET /bff/api/v1/fees/bank-statement-presets"] = () => Response.json([]);
    stub.routes[`GET /bff/api/v1/fees/bank-statements/${STATEMENT}`] = () =>
      Response.json({ statement, lines: [credit(1, "1500.00"), credit(2, "900.00")] });
    const row = (id: string, number: string, amount: string) => ({
      id,
      receipt_number: number,
      receipt_date: "2026-06-17",
      amount,
      mode: "upi_qr",
      status: "issued",
      student_name: "Synthetica Anu",
      class_section: "Class IX A",
    });
    stub.routes["GET /bff/api/v1/fees/receipts"] = (_request, url) =>
      Response.json(
        url.searchParams.get("cursor") === "p2"
          ? { data: [row(OLD, "RCT/2026-27/000007", "1500.00")], next_cursor: null }
          : {
              data: [row(RECEIPT.id, "RCT/2026-27/000300", "100.00")],
              next_cursor: "p2",
            },
      );
    const user = userEvent.setup();
    renderWithIntl(<ReconcileScreen />);
    await user.click(await screen.findByRole("button", { name: en.reconcile.review }));
    const buttons = await screen.findAllByRole("button", { name: en.reconcile.match });
    expect(buttons).toHaveLength(2);
    // Two credits, two dialogs: nothing is read until one opens.
    expect(stub.callsTo("GET /bff/api/v1/fees/receipts")).toHaveLength(0);
    await user.click(buttons[0] as HTMLElement);
    expect(await screen.findByRole("option", { name: /RCT\/2026-27\/000007/ })).toBeInTheDocument();
    // The amount is the API's filter: a school's 5,000 receipts are never read page by page.
    const asked = stub.callsTo("GET /bff/api/v1/fees/receipts");
    expect(asked.map((call) => call.url.searchParams.get("amount"))).toEqual([
      "1500.00",
      "1500.00",
    ]);
  });
});

describe("the dues list filtered to earlier years", () => {
  it("FR-UX-OFF-021: 'everyone in this list' reminds the rows shown, not the whole class", async () => {
    signedIn(["finance.read", "message.send"]);
    stub.routes["GET /bff/api/v1/messaging/settings"] = () =>
      Response.json({ connected: true, fee_reminders_enabled: true });
    stub.routes["GET /bff/api/v1/classes"] = () => page([]);
    const row = (accountId: string, earlier: boolean) => ({
      account_id: accountId,
      student_id: ANU,
      display_name: "Synthetica Anu",
      admission_no: "F-0701",
      class_section: "Class IX A",
      overdue: "4800.00",
      oldest_due_on: "2025-07-15",
      balance: "4800.00",
      last_payment_on: null,
      academic_year_id: YEAR,
      academic_year_label: earlier ? "2025-26" : "2026-27",
      earlier_year: earlier,
    });
    stub.routes["GET /bff/api/v1/fees/dues"] = (_request, url) => {
      const arrears = url.searchParams.get("arrears_only") === "true";
      return Response.json({
        as_of: "2026-11-09",
        students: 1,
        total_overdue: "4800.00",
        arrears_students: 1,
        arrears_total: "4800.00",
        rows: [row(ACC_RAVI, true), ...(arrears ? [] : [row(ACC_ANU, false)])],
      });
    };
    stub.routes["POST /bff/api/v1/fees/reminders/preview"] = () =>
      problem(422, "validation_error", {
        errors: [{ field: "account_ids", code: "earlier_year", message_key: "errors.x" }],
      });
    const user = userEvent.setup();
    renderWithIntl(<DuesScreen />);
    const years = await screen.findByLabelText(en.dues.years);
    await screen.findByText("2026-27");
    fireEvent.change(years, { target: { value: "arrears" } });
    await waitFor(() => expect(screen.queryByText("2026-27")).toBeNull());
    await user.click(await screen.findByRole("button", { name: messages.en.ui.more }));
    // Payment links never carry earlier years, so there is nobody in this list to send one to.
    expect(screen.queryByRole("menuitem", { name: en.dues.paymentLinkAll })).toBeNull();
    await user.click(screen.getByRole("menuitem", { name: en.dues.remindAll }));
    await waitFor(() =>
      expect(stub.callsTo("POST /bff/api/v1/fees/reminders/preview")).toHaveLength(1),
    );
    expect(
      JSON.parse(stub.callsTo("POST /bff/api/v1/fees/reminders/preview")[0]?.body ?? "{}"),
    ).toMatchObject({ account_ids: [ACC_RAVI], all_matching: false });
  });
});
