import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { SponsorDetailScreen } from "./SponsorDetailScreen";
import { sponsorableHeads } from "./SponsorshipPanel";
import { allocationSummary, fromPaise, toPaise, type Sponsor, type Sponsorship } from "./sponsors";
import { SponsorsScreen } from "./SponsorsScreen";

/**
 * Sponsor and scheme payers (FM-11; FR-FEE-200..225). Synthetic trusts and students only. A
 * sponsor payment is one receipt per student in the sponsor's name; amounts are exact paise.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees/sponsors",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.fees.sponsors;
const SPONSOR_ID = "0192f3a4-0000-7000-8000-00000000c001";
const SHIP_A = "0192f3a4-0000-7000-8000-00000000c101";
const SHIP_B = "0192f3a4-0000-7000-8000-00000000c102";

const SPONSOR: Sponsor = {
  id: SPONSOR_ID,
  name: "Synthetic Seva Trust",
  sponsor_type: "trust",
  contact: null,
  has_contact: false,
  pan: "ABCDE1234F",
  gstin: null,
  active: true,
  students_covered: 2,
  version: 1,
};

function sponsorship(id: string, name: string, outstanding: string): Sponsorship {
  return {
    id,
    sponsor_id: SPONSOR_ID,
    sponsor_name: SPONSOR.name,
    account_id: "0192f3a4-0000-7000-8000-00000000a001",
    student_id: "0192f3a4-0000-7000-8000-00000000b001",
    student_name: name,
    admission_no: "F/SYN001",
    class_section: "IX A",
    academic_year_id: "0192f3a4-0000-7000-8000-00000000d001",
    head_ids: null,
    starts_on: null,
    ends_on: null,
    basis: "percent",
    value: "100.00",
    cap: null,
    reason: "Synthetic trust scholarship",
    evidence_document_id: null,
    status: "approved",
    expected: "7000.00",
    received: "0.00",
    outstanding,
    lines: [],
    requested_by: "0192f3a4-0000-7000-8000-00000000e001",
    requested_by_name: "Synthetic Clerk",
    requested_at: "2026-11-14T05:00:00Z",
    decided_by: null,
    decided_by_name: null,
    decided_at: null,
    decision_note: null,
    ended_at: null,
    end_reason: null,
    version: 2,
  };
}

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/fees/sponsors"] = () => Response.json([SPONSOR]);
  stub.routes[`GET /bff/api/v1/fees/sponsors/${SPONSOR_ID}`] = () => Response.json(SPONSOR);
  stub.routes["GET /bff/api/v1/fees/sponsorships"] = () =>
    Response.json([
      sponsorship(SHIP_A, "Synthetica Asha", "7000.00"),
      sponsorship(SHIP_B, "Synthetica Ravi", "3500.00"),
    ]);
  stub.routes[`GET /bff/api/v1/fees/sponsors/${SPONSOR_ID}/payments`] = () => Response.json([]);
  stub.routes[`GET /bff/api/v1/fees/sponsors/${SPONSOR_ID}/statement`] = () =>
    Response.json({
      sponsor_id: SPONSOR_ID,
      sponsor_name: SPONSOR.name,
      sponsor_type: "trust",
      pan: SPONSOR.pan,
      gstin: null,
      academic_year_id: null,
      academic_year_label: "2026-27",
      as_of: "2026-11-15",
      students: [],
      payments: [],
      expected: "10500.00",
      received: "0.00",
      outstanding: "10500.00",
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

describe("money helpers (FR-FEE-211)", () => {
  it("converts rupees to paise exactly and back", () => {
    expect(toPaise("1234.5")).toBe(123450);
    expect(toPaise("0.07")).toBe(7);
    expect(toPaise("1.234")).toBeNull();
    expect(fromPaise(123450)).toBe("1234.50");
  });

  it("adds the per-student amounts and refuses more than a student's share", () => {
    const rows = [
      { id: "a", outstanding: "100.00" },
      { id: "b", outstanding: "50.00" },
    ];
    expect(allocationSummary(rows, { a: "60", b: "40.5" })).toEqual({
      allocations: [
        { sponsorship_id: "a", amount: "60.00" },
        { sponsorship_id: "b", amount: "40.50" },
      ],
      total: "100.50",
      valid: true,
    });
    expect(allocationSummary(rows, { b: "50.01" }).valid).toBe(false);
    expect(allocationSummary(rows, {}).valid).toBe(false);
  });

  it("offers each collectable head once and never the late fee", () => {
    expect(
      sponsorableHeads([
        { head_id: "t", head_name: "Tuition fee", collectable: true },
        { head_id: "t", head_name: "Tuition fee", collectable: true },
        { head_id: "b", head_name: "Transport fee", collectable: false },
        { head_id: null, head_name: null, collectable: true },
      ]),
    ).toEqual([{ id: "t", name: "Tuition fee" }]);
  });
});

describe("SponsorsScreen (FR-FEE-200..209)", () => {
  it("is for fee staff only (no API call otherwise)", async () => {
    signedIn(["student.read_basic"]);
    renderWithIntl(<SponsorsScreen />);
    expect(await screen.findByText(messages.en.fees.noAccessTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/fees/sponsors")).toHaveLength(0);
  });

  it("lists sponsors and lets the accountant add one", { timeout: 20_000 }, async () => {
    signedIn(["fee.manage", "finance.read"]);
    stub.routes["POST /bff/api/v1/fees/sponsors"] = () => Response.json(SPONSOR, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<SponsorsScreen />);
    expect(await screen.findByRole("link", { name: SPONSOR.name })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: en.add }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(new RegExp(`^${en.name}`)), "Synthetic CSR Fund");
    await user.type(
      within(dialog).getByLabelText(new RegExp(`^${en.pan.replace(/[()]/g, ".")}`)),
      "abcde1234f",
    );
    await user.click(within(dialog).getByRole("button", { name: en.add }));
    const key = "POST /bff/api/v1/fees/sponsors";
    await waitFor(() => expect(stub.callsTo(key)).toHaveLength(1));
    expect(JSON.parse(stub.callsTo(key)[0]?.body ?? "null")).toMatchObject({
      name: "Synthetic CSR Fund",
      sponsor_type: "management_scholarship",
      pan: "ABCDE1234F",
    });
    expect(stub.callsTo(key)[0]?.headers.get("Idempotency-Key")).toBeTruthy();
  });
});

describe("Sponsor utilisation as CSV (FR-SHW-044)", () => {
  const REPORT = "GET /bff/api/v1/fees/reports/sponsors";
  const CSV = "GET /bff/api/v1/fees/reports/sponsors.csv";
  const openReport = async (permissions: string[]) => {
    signedIn(permissions);
    stub.routes[REPORT] = () =>
      Response.json({
        academic_year_id: null,
        academic_year_label: "2026-27",
        as_of: "2026-12-22",
        rows: [
          {
            sponsor_id: SPONSOR_ID,
            sponsor_name: SPONSOR.name,
            sponsor_type: "trust",
            students: 2,
            expected: "10500.00",
            received: "2500.00",
            outstanding: "8000.00",
            utilisation_percent: "23.81",
          },
        ],
        expected: "10500.00",
        received: "2500.00",
        outstanding: "8000.00",
      });
    stub.routes[CSV] = () => new Response("sponsor\n", { headers: { "content-type": "text/csv" } });
    const user = userEvent.setup();
    renderWithIntl(<SponsorsScreen />);
    await user.click(await screen.findByRole("tab", { name: en.tabReport }));
    await screen.findByText("23.81%");
    return user;
  };

  it("downloads the report for a person who may take fee reports out", async () => {
    Object.assign(URL, { createObjectURL: vi.fn(() => "blob:csv"), revokeObjectURL: vi.fn() });
    const user = await openReport(["finance.read", "fee.report"]);
    await user.click(screen.getByRole("button", { name: en.download }));
    await waitFor(() => expect(stub.callsTo(CSV)).toHaveLength(1));
  });

  it("offers no download without that right", async () => {
    await openReport(["finance.read"]);
    expect(screen.queryByRole("button", { name: en.download })).not.toBeInTheDocument();
  });
});

describe("SponsorDetailScreen (FR-FEE-210..215)", () => {
  it("records one payment split across students", { timeout: 20_000 }, async () => {
    signedIn(["fee.collect", "finance.read"]);
    const key = "POST /bff/api/v1/fees/sponsor-payments";
    stub.routes[key] = () =>
      Response.json(
        {
          id: "0192f3a4-0000-7000-8000-00000000f901",
          sponsor_id: SPONSOR_ID,
          sponsor_name: SPONSOR.name,
          payment_date: "2026-11-15",
          amount: "8000.00",
          mode: "bank_transfer",
          mode_details: {},
          receipts: [],
          recorded_by_name: null,
          created_at: "2026-11-15T05:00:00Z",
        },
        { status: 201 },
      );
    const user = userEvent.setup();
    renderWithIntl(<SponsorDetailScreen sponsorId={SPONSOR_ID} />);
    expect(await screen.findByText(en.printStatement)).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: en.recordPayment }));
    const dialog = await screen.findByRole("dialog");
    await user.type(
      within(dialog).getByLabelText(new RegExp(`^${en.amount.replace(/[()₹]/g, ".")}`)),
      "8000",
    );
    await user.type(within(dialog).getByLabelText(new RegExp(`^${en.reference}`)), "NEFT00012345");
    await user.type(within(dialog).getByLabelText(/^Synthetica Asha/), "5000");
    await user.type(within(dialog).getByLabelText(/^Synthetica Ravi/), "3000");
    await user.click(within(dialog).getByRole("button", { name: en.recordPayment }));
    await waitFor(() => expect(stub.callsTo(key)).toHaveLength(1));
    expect(JSON.parse(stub.callsTo(key)[0]?.body ?? "null")).toMatchObject({
      sponsor_id: SPONSOR_ID,
      amount: "8000",
      mode: "bank_transfer",
      mode_details: { reference: "NEFT00012345" },
      allocations: [
        { sponsorship_id: SHIP_A, amount: "5000.00" },
        { sponsorship_id: SHIP_B, amount: "3000.00" },
      ],
    });
  });
});
