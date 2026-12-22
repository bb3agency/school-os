import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StudentDetailScreen } from "@/features/students/StudentDetail";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import {
  ALL_RECORD_PERMISSIONS,
  ATTRIBUTES,
  CLASS,
  ID,
  SECTION,
  YEAR,
  me,
  student,
} from "@/test/records-fixtures";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import type { AccountSummary, FeeStatus } from "./data";

/**
 * The student record's fee accounts (FR-FEE-281; F13): a "Fees" tab on the student page for
 * holders of fee.collect or finance.read while fees are on, with each year's balance due and
 * a link to the account; hidden without the permission, while fees are off, and for a
 * section-scoped holder the API refuses (403). Synthetic data only.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => `/students/${ID.student}`,
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const sm = messages.en.students.detail;
const en = messages.en.fees.studentAccounts;
const ACCOUNT = "0192f3a4-0000-7000-8000-00000000f281";
const ACCOUNTS_ROUTE = `GET /bff/api/v1/students/${ID.student}/fee-accounts`;
const STATUS: FeeStatus = {
  day_closed: false,
  enabled: true,
  financial_year: "2026-27",
  paper_size: "A5",
  online_payments: "test",
  today: "2026-11-20",
};
const ROW: AccountSummary = {
  account_id: ACCOUNT,
  student_id: ID.student,
  display_name: "Synthetica Fee Student",
  admission_no: "F-0281",
  class_section: "Class 9 · A",
  academic_year_id: ID.year,
  balance: "12500.00",
  overdue: "2500.00",
  earlier_years_due: "0.00",
  earlier_year: false,
  status: "open",
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([YEAR]);
  stub.routes["GET /bff/api/v1/classes"] = () => page([CLASS]);
  stub.routes["GET /bff/api/v1/sections"] = () => page([SECTION]);
  stub.routes["GET /bff/api/v1/attributes"] = () => Response.json(ATTRIBUTES);
  stub.routes[`GET /bff/api/v1/students/${ID.student}`] = () => Response.json(student());
  stub.routes[`GET /bff/api/v1/students/${ID.student}/guardians`] = () => Response.json([]);
  stub.routes[`GET /bff/api/v1/students/${ID.student}/enrollments`] = () => Response.json([]);
  stub.routes[`GET /bff/api/v1/students/${ID.student}/values`] = () => Response.json({});
  stub.routes["GET /bff/api/v1/fees/status"] = () => Response.json(STATUS);
  stub.routes[ACCOUNTS_ROUTE] = () => Response.json([ROW]);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

async function openPage() {
  renderWithIntl(<StudentDetailScreen studentId={ID.student} />);
  await screen.findByRole("heading", { level: 1 });
}

describe("FR-FEE-281: the student's fee accounts on the student record", () => {
  it("shows each year's balance due and links to the account", async () => {
    signedIn([...ALL_RECORD_PERMISSIONS, "finance.read"]);
    const user = userEvent.setup();
    await openPage();
    await user.click(await screen.findByRole("tab", { name: sm.tabFees }));
    const panel = await screen.findByRole("tabpanel");
    expect(await within(panel).findByText("₹12,500.00")).toBeInTheDocument();
    expect(within(panel).getByText("₹2,500.00")).toBeInTheDocument();
    expect(within(panel).getByText(YEAR.label)).toBeInTheDocument();
    expect(within(panel).getByText(en.status.open)).toBeInTheDocument();
    const link = within(panel).getByRole("link", {
      name: `${en.open}: ${YEAR.label}`,
    });
    expect(link).toHaveAttribute("href", `/fees/accounts/${ACCOUNT}`);
  });

  it("says when the student has no fee account yet", async () => {
    signedIn([...ALL_RECORD_PERMISSIONS, "fee.collect"]);
    stub.routes[ACCOUNTS_ROUTE] = () => Response.json([]);
    const user = userEvent.setup();
    await openPage();
    await user.click(await screen.findByRole("tab", { name: sm.tabFees }));
    expect(await screen.findByText(en.emptyTitle)).toBeInTheDocument();
  });

  it("has no fees tab and asks nothing without a fee permission", async () => {
    signedIn(ALL_RECORD_PERMISSIONS);
    await openPage();
    expect(await screen.findByRole("tab", { name: sm.tabHistory })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: sm.tabFees })).toBeNull();
    expect(stub.callsTo("GET /bff/api/v1/fees/status")).toHaveLength(0);
    expect(stub.callsTo(ACCOUNTS_ROUTE)).toHaveLength(0);
  });

  it("has no fees tab while fees are off for the school", async () => {
    signedIn([...ALL_RECORD_PERMISSIONS, "finance.read"]);
    stub.routes["GET /bff/api/v1/fees/status"] = () => problem(404, "module_hidden");
    await openPage();
    expect(await screen.findByRole("tab", { name: sm.tabHistory })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: sm.tabFees })).toBeNull();
    expect(stub.callsTo(ACCOUNTS_ROUTE)).toHaveLength(0);
  });

  it("has no fees tab when the API refuses a section-scoped holder (403)", async () => {
    signedIn([...ALL_RECORD_PERMISSIONS, "fee.collect"]);
    stub.routes[ACCOUNTS_ROUTE] = () => problem(403, "forbidden");
    await openPage();
    await vi.waitFor(() => expect(stub.callsTo(ACCOUNTS_ROUTE).length).toBeGreaterThan(0));
    await vi.waitFor(() => expect(screen.queryByRole("tab", { name: sm.tabFees })).toBeNull());
  });
});
