import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import type { FeeStatus } from "./data";
import { balanceByClass, type Ageing, type CollectionRegister, type Dcb } from "./period";
import type { DcbRow, Series } from "./period";
import { collectionBuckets, earlierPeriod } from "./collection-days";
import { FeeReportsScreen } from "./PeriodReports";

/**
 * FM-04 fee reports (FR-FEE-061..074): finance.read sees the reports; fee.report downloads them
 * through the API client (step-up like other fee downloads); cancelled receipts are listed
 * apart; the year-end tab shows the receipt number check. Synthetic names and amounts only.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees/reports/collections",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.fees.periodReports;
const STATUS: FeeStatus = {
  enabled: true,
  today: "2026-11-09",
  financial_year: "2026-27",
  day_closed: false,
  paper_size: "A5",
  online_payments: "test",
};
const COLLECTIONS: CollectionRegister = {
  date_from: "2026-11-01",
  date_to: "2026-11-09",
  by_day: [
    {
      date: "2026-11-02",
      receipts: 2,
      gross: "1500.00",
      cancelled: "300.00",
      refunded: "0.00",
      net: "1200.00",
    },
  ],
  by_head: [
    {
      head_id: "0192f3a4-0000-7000-8000-00000000f001",
      head_code: "TUI",
      head_name: "Tuition fee",
      collected: "1500.00",
      cancelled: "300.00",
      refunded: "0.00",
      net: "1200.00",
    },
  ],
  by_mode: [
    {
      mode: "cash",
      receipts: 2,
      gross: "1500.00",
      cancelled: "300.00",
      refunded: "0.00",
      net: "1200.00",
    },
  ],
  by_collector: [{ membership_id: null, name: "Synthetica Clerk", receipts: 2, gross: "1500.00" }],
  receipts: [],
  receipts_count: 2,
  truncated: false,
  cancellations: [
    {
      cancellation_id: "0192f3a4-0000-7000-8000-00000000f101",
      receipt_id: "0192f3a4-0000-7000-8000-00000000f201",
      receipt_number: "RCT/2026-27/000042",
      receipt_date: "2026-11-02",
      cancelled_on: "2026-11-02",
      amount: "300.00",
      mode: "cash",
      reason_code: "wrong_amount",
      requested_by_name: "Synthetica Clerk",
      approved_by_name: "Synthetica Principal",
    },
  ],
  refunds: [],
  receipts_total: "1500.00",
  cancelled_total: "300.00",
  refunded_total: "0.00",
  net_total: "1200.00",
};
const AGEING: Ageing = {
  as_of: "2026-11-09",
  bands: [
    { from_days: 0, to_days: 30 },
    { from_days: 31, to_days: 90 },
    { from_days: 91, to_days: null },
  ],
  rows: [
    {
      student_id: "0192f3a4-0000-7000-8000-00000000f301",
      display_name: "Synthetica Owing Student",
      admission_no: "F-0301",
      class_section: "IX-A",
      bands: ["4500.00", "0.00", "0.00"],
      earlier_years: "4800.00",
      overdue: "9300.00",
      oldest_due_on: "2025-07-15",
    },
  ],
  truncated: false,
  by_class: [
    {
      class_section: "IX-A",
      students: 1,
      bands: ["4500.00", "0.00", "0.00"],
      earlier_years: "4800.00",
      overdue: "9300.00",
    },
  ],
  totals: ["4500.00", "0.00", "0.00"],
  earlier_years_total: "4800.00",
  overdue_total: "9300.00",
  not_yet_due_total: "4500.00",
};
const SERIES: Series = {
  financial_year: "2026-27",
  gap_free: true,
  series: [
    {
      series: "receipt",
      financial_year: "2026-27",
      first_number: "RCT/2026-27/000001",
      last_number: "RCT/2026-27/000042",
      used: 42,
      cancelled: 1,
      counter: 42,
      missing_count: 0,
      missing: [],
    },
  ],
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/fees/status"] = () => Response.json(STATUS);
  stub.routes["GET /bff/api/v1/fees/reports/collections"] = () => Response.json(COLLECTIONS);
  stub.routes["GET /bff/api/v1/fees/reports/ageing"] = () => Response.json(AGEING);
  stub.routes["GET /bff/api/v1/fees/reports/receipt-series"] = () => Response.json(SERIES);
  stub.routes["GET /bff/api/v1/fees/reports/collections/download"] = () =>
    new Response("number,date\n", {
      headers: {
        "content-type": "text/csv",
        "content-disposition": 'attachment; filename="fee-collections.csv"',
      },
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

describe("Fee reports (FR-FEE-061..074)", () => {
  it("shows the period's collections with cancelled receipts apart", async () => {
    signedIn(["finance.read"]);
    renderWithIntl(<FeeReportsScreen tab="collections" />);
    expect(await screen.findByText("RCT/2026-27/000042")).toBeInTheDocument();
    expect(screen.getAllByText("₹1,500.00").length).toBeGreaterThan(0);
    expect(screen.getAllByText("₹1,200.00").length).toBeGreaterThan(0);
    expect(screen.getByText(en.cancelledReceiptsHint)).toBeInTheDocument();
    expect(screen.getByText("Tuition fee")).toBeInTheDocument();
    const call = stub.callsTo("GET /bff/api/v1/fees/reports/collections")[0];
    expect(call?.url.searchParams.get("from")).toBe("2026-11-01");
    expect(call?.url.searchParams.get("to")).toBe("2026-11-09");
    // No downloads without fee.report.
    expect(screen.queryByRole("button", { name: en.downloads })).toBeNull();
  });

  it("FR-UI-021, FR-UI-024: draws the days, shares by mode and the change since the same dates last month", async () => {
    signedIn(["finance.read"]);
    stub.routes["GET /bff/api/v1/fees/reports/collections"] = (_request, url) =>
      Response.json(
        url.searchParams.get("from") === "2026-10-01"
          ? { ...COLLECTIONS, net_total: "1000.00" }
          : COLLECTIONS,
      );
    renderWithIntl(<FeeReportsScreen tab="collections" />);
    const days = await screen.findByRole("figure", { name: en.byDay });
    expect(days).toHaveTextContent("Highest on 02/11/2026: ₹1,200.00. Nothing on 8 of 9 days.");
    // The table the accountant knows is open from the start: date, receipts, net.
    expect(within(days).getByRole("table", { name: en.byDay })).toHaveTextContent("02/11/2026");
    expect(
      within(days).getByRole("button", { name: `Hide the table: ${en.byDay}` }),
    ).toHaveAttribute("aria-expanded", "true");
    expect(
      within(screen.getByRole("table", { name: en.byMode })).getByRole("cell", { name: "100%" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("20% more than 01/10/2026 to 09/10/2026")).toBeInTheDocument();
  });

  it("FR-UI-021: a long period is drawn by month; a whole month compares with the month before", () => {
    const day = (date: string, net: string) => ({ ...COLLECTIONS.by_day[0]!, date, net });
    const long = collectionBuckets(
      [day("2026-06-02", "100.10"), day("2026-06-30", "0.20"), day("2026-08-01", "-50.00")],
      "2026-06-01",
      "2026-08-31",
    );
    expect(long.by).toBe("month");
    expect(long.buckets.map((one) => [one.id, one.amount])).toEqual([
      ["2026-06", "100.30"],
      ["2026-07", "0.00"],
      ["2026-08", "-50.00"],
    ]);
    expect(collectionBuckets([], "2026-11-01", "2026-11-03").buckets).toHaveLength(3);
    expect(collectionBuckets([], "2026-11-05", "2026-11-01").buckets).toEqual([]);
    expect(earlierPeriod("2026-11-01", "2026-11-09")).toEqual({
      from: "2026-10-01",
      to: "2026-10-09",
    });
    expect(earlierPeriod("2026-11-01", "2026-11-30")).toEqual({
      from: "2026-10-01",
      to: "2026-10-31",
    });
    expect(earlierPeriod("2026-03-01", "2026-03-30")).toEqual({
      from: "2026-02-01",
      to: "2026-02-28",
    });
    expect(earlierPeriod("2026-11-10", "2026-11-12")).toEqual({
      from: "2026-11-07",
      to: "2026-11-09",
    });
  });

  it("a cleared date asks for nothing and never spins for ever (FR-UX-OFF-032)", async () => {
    signedIn(["finance.read"]);
    stub.routes["GET /bff/api/v1/fees/reports/collections"] = () => Response.json(COLLECTIONS);
    renderWithIntl(<FeeReportsScreen tab="collections" />);
    await screen.findByText(en.byHead);
    fireEvent.change(screen.getByLabelText(en.from), { target: { value: "" } });
    expect(screen.queryByText(messages.en.common.loading)).toBeNull();
    expect(screen.getByText(en.periodHint)).toBeInTheDocument();
  });

  it("explains who can see them, without calling the API", async () => {
    signedIn(["fee.collect"]);
    renderWithIntl(<FeeReportsScreen tab="collections" />);
    expect(await screen.findByText(messages.en.fees.noAccessTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/fees/reports/collections")).toHaveLength(0);
  });

  it("says fees are off (404 module_hidden)", async () => {
    signedIn(["finance.read"]);
    stub.routes["GET /bff/api/v1/fees/status"] = () => problem(404, "module_hidden");
    renderWithIntl(<FeeReportsScreen tab="collections" />);
    expect(await screen.findByText(messages.en.fees.off.title)).toBeInTheDocument();
  });

  it("downloads the register through the API client with fee.report", async () => {
    signedIn(["finance.read", "fee.report"]);
    const createObjectURL = vi.fn(() => "blob:csv");
    Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() });
    const user = userEvent.setup();
    renderWithIntl(<FeeReportsScreen tab="collections" />);
    await screen.findByText("RCT/2026-27/000042");
    await user.click(screen.getByRole("button", { name: en.downloads }));
    await user.click(await screen.findByRole("menuitem", { name: en.files.receipts.csv }));
    await waitFor(() =>
      expect(stub.callsTo("GET /bff/api/v1/fees/reports/collections/download")).toHaveLength(1),
    );
    const call = stub.callsTo("GET /bff/api/v1/fees/reports/collections/download")[0];
    expect(call?.url.searchParams.get("part")).toBe("receipts");
    expect(call?.url.searchParams.get("format")).toBe("csv");
    await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(1));
  });

  it("shows the step-up prompt when a download needs a fresh sign-in (428)", async () => {
    signedIn(["finance.read", "fee.report"]);
    stub.routes["GET /bff/api/v1/fees/reports/collections/download"] = () =>
      problem(428, "step_up_required", { step_up_url: "/bff/auth/step-up" });
    const user = userEvent.setup();
    renderWithIntl(<FeeReportsScreen tab="collections" />);
    await screen.findByText("RCT/2026-27/000042");
    await user.click(screen.getByRole("button", { name: en.downloads }));
    await user.click(await screen.findByRole("menuitem", { name: en.files.receipts.csv }));
    await waitFor(() => expect(stub.navigate).toHaveBeenCalled());
  });

  it("FR-FYR-008: the DCB row adds up on screen and says what lies in credit", async () => {
    signedIn(["finance.read"]);
    const row: DcbRow = {
      class_id: "0192f3a4-0000-7000-8000-00000000f401",
      class_label: "Class IX",
      section_id: "0192f3a4-0000-7000-8000-00000000f402",
      section_label: "A",
      accounts: 20,
      demand: "100000.00",
      concessions: "2000.00",
      late_fees: "105.00",
      adjustments: "-1500.00",
      written_off: "50.00",
      net_demand: "96555.00",
      collected: "60000.00",
      refunded: "1500.00",
      balance: "38055.00",
    };
    stub.routes["GET /bff/api/v1/academic-years"] = () =>
      Response.json({ data: [], next_cursor: null });
    stub.routes["GET /bff/api/v1/fees/reports/dcb"] = () =>
      Response.json({
        academic_year_id: "0192f3a4-0000-7000-8000-00000000f403",
        academic_year_label: "2025-26",
        as_of: "2026-03-31",
        rows: [row],
        totals: { ...row, class_id: null, section_id: null, section_label: null },
        earlier_years: [],
        earlier_years_balance: "0.00",
        credit_accounts: 3,
        credit_total: "1500.00",
      } satisfies Dcb);
    renderWithIntl(<FeeReportsScreen tab="dcb" />);
    expect(await screen.findByText(en.creditTitle)).toBeInTheDocument();
    expect(screen.getByText(/3 fee accounts have ₹1,500.00 paid/)).toBeInTheDocument();
    for (const title of [en.columns.lateFeesInr, en.columns.adjustmentsInr, en.columns.refundedInr])
      expect(screen.getByRole("columnheader", { name: title })).toBeInTheDocument();
    expect(screen.getAllByText("-₹1,500.00").length).toBeGreaterThan(0);
  });

  it("FR-UI-073: what each class owes adds its sections up in whole paise, the largest first", () => {
    const row = (class_id: string | null, balance: string, net: string, collected: string) =>
      ({
        class_id,
        class_label: class_id ?? "Left",
        balance,
        net_demand: net,
        collected,
      }) as DcbRow;
    expect(
      balanceByClass([
        row("VI", "100.10", "1000.00", "899.90"),
        row("VII", "500.00", "1000.00", "500.00"),
        row("VI", "500.20", "1000.00", "499.80"),
        row(null, "0.00", "0.00", "0.00"),
      ]),
    ).toEqual([
      { id: "VI", label: "VI", balance: 60_030, collected: 70 },
      { id: "VII", label: "VII", balance: 50_000, collected: 50 },
      { id: "none", label: "Left", balance: 0, collected: null },
    ]);
  });

  it("FR-DDA-315: a class's collected share never says 100% while money is owed, nor counts money given back", () => {
    const row = (class_id: string, balance: string, net: string, collected: string) =>
      ({
        class_id,
        class_label: class_id,
        balance,
        net_demand: net,
        collected,
      }) as DcbRow;
    const shares = Object.fromEntries(
      balanceByClass([
        // 9,99,500 of 10,00,000 collected: 99.95%, and \u20b9500 is still owed.
        row("VI", "500.00", "1000000.00", "999500.00"),
        // 57.5% exactly: (575 / 1000) * 100 is 57.49999999999999.
        row("VII", "425.00", "1000.00", "575.00"),
        // All collected, then half of it refunded: the class owes 500 again.
        row("VIII", "500.00", "1000.00", "1000.00"),
        row("IX", "0.00", "1000.00", "1000.00"),
      ]).map((one) => [one.id, one.collected]),
    );
    expect(shares).toEqual({ VI: 99, VII: 58, VIII: 50, IX: 100 });
  });

  it("shows ageing bands with earlier years in their own column", async () => {
    signedIn(["finance.read"]);
    renderWithIntl(<FeeReportsScreen tab="ageing" />);
    expect(await screen.findByText("Synthetica Owing Student")).toBeInTheDocument();
    expect(screen.getAllByText("0 to 30 days").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Over 90 days").length).toBeGreaterThan(0);
    expect(screen.getAllByText("₹4,800.00").length).toBeGreaterThan(0);
  });

  it("shows the receipt number check and the year-end pack", async () => {
    signedIn(["finance.read", "fee.report"]);
    renderWithIntl(<FeeReportsScreen tab="year-end" />);
    expect(await screen.findByText(en.gapFreeTitle)).toBeInTheDocument();
    expect(screen.getByText("RCT/2026-27/000042")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: en.pack })).toBeInTheDocument();
    const call = stub.callsTo("GET /bff/api/v1/fees/reports/receipt-series")[0];
    expect(call?.url.searchParams.get("financial_year")).toBe("2026-27");
  });
});
