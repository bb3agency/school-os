import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { financeableLines, type FinancedPayment, type SettlementLine } from "./financing";
import { FinancingScreen, istToday } from "./FinancingScreen";
import { FinancingSettingsScreen } from "./FinancingSettingsScreen";

/**
 * Fee financing partner settlements (ADR-0063; FR-FEE-160..179). Synthetic partners, students
 * and references only. SchoolOS records what the partner paid; nothing is forced.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees/financing",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.fees.financing;
const PARTNER = "0192f3a4-0000-7000-8000-00000000f001";
const FINANCED = "0192f3a4-0000-7000-8000-00000000f101";
const LINE = "0192f3a4-0000-7000-8000-00000000f201";

const SETTINGS = {
  enabled: true,
  configured: true,
  catalogue: [
    { key: "jodo", name: "Jodo", verified: false },
    { key: "other", name: "Other", verified: false },
  ],
  settlement_file_verified: false,
  version: 2,
  updated_at: "2026-11-15T05:00:00Z",
};

function financed(overrides: Partial<FinancedPayment> = {}): FinancedPayment {
  return {
    id: FINANCED,
    account_id: "0192f3a4-0000-7000-8000-00000000a001",
    student_id: "0192f3a4-0000-7000-8000-00000000b001",
    student_name: "Synthetica Finance Student",
    admission_no: "F/SYN001",
    class_section: "IX A",
    partner_id: PARTNER,
    partner_name: "Jodo",
    partner_ref: "LN-001",
    amount: "3500.00",
    allocations: [
      {
        instalment_no: 1,
        head_id: null,
        label: "Term 1",
        head_name: "Tuition fee",
        amount: "3500.00",
      },
    ],
    status: "awaiting",
    receipt_id: null,
    receipt_number: null,
    settled_on: null,
    received: null,
    deduction: null,
    requested_by_name: "Synthetic Clerk",
    requested_at: "2026-11-14T05:00:00Z",
    version: 1,
    ...overrides,
  };
}

const REVIEW_LINE: SettlementLine = {
  id: LINE,
  import_id: "0192f3a4-0000-7000-8000-00000000f301",
  partner_id: PARTNER,
  partner_name: "Jodo",
  line_no: 2,
  settlement_date: "2026-11-14",
  reference: "STL-0001",
  admission_no: "F/NOBODY",
  partner_student_ref: null,
  amount: "3400.00",
  deduction: "100.00",
  gross_amount: "3500.00",
  status: "needs_review",
  review_reason: "no_student",
  financed_payment_id: null,
  receipt_id: null,
  receipt_number: null,
  ignore_reason: null,
  candidates: [
    {
      financed_payment_id: FINANCED,
      student_name: "Synthetica Finance Student",
      admission_no: "F/SYN001",
      class_section: "IX A",
      partner_ref: "LN-001",
      amount: "3500.00",
    },
  ],
  version: 1,
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/fees/financing/settings"] = () => Response.json(SETTINGS);
  stub.routes["GET /bff/api/v1/fees/financing/partners"] = () =>
    Response.json([
      {
        id: PARTNER,
        partner_key: "jodo",
        display_name: "Jodo",
        settlement_account_ref: "Current account ending 0000",
        active: true,
        verified: false,
        version: 1,
      },
    ]);
  stub.routes["GET /bff/api/v1/fees/financing/review"] = () =>
    Response.json({ lines: [REVIEW_LINE], total: 1 });
  stub.routes["GET /bff/api/v1/fees/financed-payments"] = () => Response.json([financed()]);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(permissions, { roles: ["accountant"] }));
}

describe("helpers (FR-FEE-163, FR-FEE-168)", () => {
  it("offers only collectable lines that are due", () => {
    const lines = [
      { due: "100.00", collectable: true },
      { due: "0.00", collectable: true },
      { due: "50.00", collectable: false },
    ];
    expect(financeableLines(lines)).toEqual([{ due: "100.00", collectable: true }]);
  });

  it("dates settlements in India", () => {
    expect(istToday(new Date("2026-11-14T19:00:00Z"))).toBe("2026-11-15");
  });
});

describe("FinancingScreen (FR-FEE-167..172)", () => {
  it("is for fee readers only (no API call otherwise)", async () => {
    signedIn(["student.read_basic"]);
    renderWithIntl(<FinancingScreen />);
    expect(await screen.findByText(messages.en.fees.noAccessTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/fees/financing/settings")).toHaveLength(0);
  });

  it(
    "matches a review line to the financed payment the reviewer chose",
    { timeout: 20_000 },
    async () => {
      signedIn(["fee.collect", "fee.reconcile", "finance.read"]);
      stub.routes[`POST /bff/api/v1/fees/financing/settlement-lines/${LINE}/match`] = () =>
        Response.json({ ...REVIEW_LINE, status: "posted", candidates: [] });
      const user = userEvent.setup();
      renderWithIntl(<FinancingScreen />);
      const table = await screen.findByRole("region", { name: en.linesLabel });
      expect(await within(table).findByText(en.reviewReasons.no_student)).toBeInTheDocument();
      await user.click(within(table).getByRole("button", { name: new RegExp(`^${en.match}`) }));
      const dialog = await screen.findByRole("dialog");
      await user.click(within(dialog).getByRole("button", { name: en.matchConfirm }));
      const key = `POST /bff/api/v1/fees/financing/settlement-lines/${LINE}/match`;
      await waitFor(() => expect(stub.callsTo(key)).toHaveLength(1));
      expect(JSON.parse(stub.callsTo(key)[0]?.body ?? "null")).toEqual({
        financed_payment_id: FINANCED,
      });
    },
  );

  it("records a settlement typed from the partner's advice", { timeout: 20_000 }, async () => {
    signedIn(["fee.collect", "fee.reconcile"]);
    const key = `POST /bff/api/v1/fees/financed-payments/${FINANCED}/settlement`;
    stub.routes[key] = () => Response.json(financed({ status: "settled" }), { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<FinancingScreen />);
    await user.click(await screen.findByRole("tab", { name: en.tabFinanced }));
    const table = await screen.findByRole("region", { name: en.financedLabel });
    await user.click(within(table).getByRole("button", { name: new RegExp(`^${en.settle}`) }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(new RegExp(`^${en.reference}`)), "STL-0009");
    const deduction = within(dialog).getByLabelText(new RegExp(`^${en.deduction}`));
    await user.clear(deduction);
    await user.type(deduction, "100.00");
    const paid = within(dialog).getByLabelText(new RegExp(`^${en.received}`));
    await user.clear(paid);
    await user.type(paid, "3400.00");
    await user.click(within(dialog).getByRole("button", { name: en.settleConfirm }));
    await waitFor(() => expect(stub.callsTo(key)).toHaveLength(1));
    expect(JSON.parse(stub.callsTo(key)[0]?.body ?? "null")).toMatchObject({
      reference: "STL-0009",
      amount: "3400.00",
      deduction: "100.00",
    });
  });
});

describe("FinancingSettingsScreen (FR-FEE-160..162)", () => {
  it("shows the partners as not yet confirmed and the privacy promise", async () => {
    signedIn(["fee.manage", "finance.read"]);
    renderWithIntl(<FinancingSettingsScreen />);
    expect(await screen.findByText(en.settings.privacy)).toBeInTheDocument();
    expect(screen.getByText(en.settings.unverified)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: en.settings.turnOff })).toBeInTheDocument();
  });
});
