import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import {
  currentMonth,
  linesBySchool,
  type GroupInvoicePreview,
  type SchoolGroupDetail,
} from "./data";
import { newGroupSchema } from "./schemas";
import { GroupDetailScreen } from "./GroupDetailScreen";
import { GroupsScreen } from "./GroupsScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/platform/groups",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * School groups and their consolidated invoice in the operator console (FA-09; ADR-0069;
 * FR-PLT-035..051). The clock is pinned. Synthetic data only.
 */
const gm = messages.en.platform.groups;
const NOW = new Date("2026-11-15T06:00:00Z");
const GROUP = "0192f3a4-0000-7000-8000-00000000a001";
const OP = "0192f3a4-0000-7000-8000-0000000000f1";
const T1 = "0192f3a4-0000-7000-8000-000000000001";
const T2 = "0192f3a4-0000-7000-8000-000000000002";
const T3 = "0192f3a4-0000-7000-8000-000000000003";
const LONG = "Sri Venkateswara Vidya Niketan English Medium High School, Kakinada";
let stub: BffStub;

function detail(extra: Partial<SchoolGroupDetail> = {}): SchoolGroupDetail {
  return {
    id: GROUP,
    name: "Synthetic Educational Trust",
    legal_name: "Synthetic Educational Trust (Regd.)",
    kind: "trust",
    gstin: null,
    pan: null,
    notes: null,
    status: "active",
    school_count: 2,
    has_billing_account: true,
    created_at: "2026-11-01T04:00:00Z",
    version: 3,
    schools: [
      {
        tenant_id: T1,
        tenant_code: "svvn-kakinada",
        school_name: LONG,
        mode: "shared",
        tenant_status: "active",
        subscription_status: "active",
        attached_at: "2026-11-02T04:00:00Z",
      },
      {
        tenant_id: T2,
        tenant_code: "svvn-rajahmundry",
        school_name: "Synthetic School Rajahmundry",
        mode: "shared",
        tenant_status: "active",
        subscription_status: "past_due",
        attached_at: "2026-11-03T04:00:00Z",
      },
    ],
    ...extra,
  };
}

function preview(): GroupInvoicePreview {
  const line = (no: number, tenant: string, description: string, amount: string, kind: string) => ({
    line_no: no,
    kind,
    description,
    sac_code: "998314",
    quantity: "1",
    unit_price_inr: amount.replace("-", ""),
    amount_inr: amount,
    gst_rate: "18",
    usage_month: null,
    tenant_id: tenant,
    source_invoice_id: null,
  });
  return {
    group_id: GROUP,
    month: "2026-11",
    recipient_legal_name: "Synthetic Educational Trust (Regd.)",
    recipient_gstin: null,
    place_of_supply_state_code: "37",
    tax_type: "cgst_sgst",
    period_start: "2026-11-15",
    period_end: "2026-12-15",
    schools: [
      {
        tenant_id: T1,
        tenant_code: "svvn-kakinada",
        school_name: LONG,
        position: 1,
        source_invoice_ids: [],
        discount_percent: "0.00",
        taxable_value_inr: "5000.00",
        skipped: null,
      },
      {
        tenant_id: T2,
        tenant_code: "svvn-rajahmundry",
        school_name: "Synthetic School Rajahmundry",
        position: 2,
        source_invoice_ids: [],
        discount_percent: "5.00",
        taxable_value_inr: "4750.00",
        skipped: null,
      },
      {
        tenant_id: T3,
        tenant_code: "trial-school",
        school_name: "Synthetic Trial School",
        position: null,
        source_invoice_ids: [],
        discount_percent: "0.00",
        taxable_value_inr: "0.00",
        skipped: "no_draft",
      },
    ],
    lines: [
      line(1, T1, `${LONG.slice(0, 59)}…: SchoolOS Standard`, "5000.00", "subscription"),
      line(2, T2, "Synthetic School Rajahmundry: SchoolOS Standard", "5000.00", "subscription"),
      line(3, T2, "Group discount 5% for Synthetic School Rajahmundry", "-250.00", "discount"),
    ],
    taxable_value_inr: "9750.00",
    cgst_inr: "877.50",
    sgst_inr: "877.50",
    igst_inr: "0.00",
    total_inr: "11505.00",
    discount_verified: false,
  };
}

function setPermissions(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/platform/me"] = () =>
    Response.json({ operator_id: OP, roles: ["billing_admin"], permissions, step_up_fresh: true });
}

const ALL = [
  "platform.groups.read",
  "platform.groups.manage",
  "platform.invoices.read",
  "platform.invoices.manage",
  "platform.tenants.read",
];

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  stub = installBffStub("operator");
  stub.routes["GET /bff/api/v1/platform/tenants"] = () =>
    page([
      { tenant_id: T3, code: "trial-school", school_name: "Synthetic Trial School" },
      { tenant_id: T1, code: "svvn-kakinada", school_name: LONG },
    ]);
  stub.routes["GET /bff/api/v1/platform/invoices"] = () => page([]);
});
afterEach(() => {
  uninstallBffStub();
  vi.useRealTimers();
});

describe("helpers", () => {
  it("the current month is the Indian month", () => {
    expect(currentMonth(new Date("2026-11-30T19:00:00Z"))).toBe("2026-12");
    expect(currentMonth(new Date("2026-11-30T18:00:00Z"))).toBe("2026-11");
  });

  it("groups preview lines per billed school and leaves skipped schools out", () => {
    const blocks = linesBySchool(preview());
    expect(blocks.map((block) => [block.school.tenant_id, block.lines.length])).toEqual([
      [T1, 1],
      [T2, 2],
    ]);
  });

  it("GSTIN must contain the PAN", () => {
    const base = { name: "Trust", legal_name: "Trust", kind: "trust", notes: "" };
    expect(
      newGroupSchema.safeParse({ ...base, gstin: "37AAAAA1111A1Z5", pan: "BBBBB2222B" }).success,
    ).toBe(false);
    expect(
      newGroupSchema.safeParse({ ...base, gstin: "37AAAAA1111A1Z5", pan: "AAAAA1111A" }).success,
    ).toBe(true);
  });
});

describe("group list (FR-PLT-035, FR-PLT-036)", () => {
  it("lists groups with how they are invoiced", async () => {
    setPermissions(["platform.groups.read"]);
    stub.routes["GET /bff/api/v1/platform/groups"] = () => page([detail()]);
    renderWithIntl(<GroupsScreen />);
    expect(await screen.findByRole("link", { name: "Synthetic Educational Trust" })).toBeVisible();
    expect(screen.getByText(gm.billingTogether)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: gm.create })).toBeNull();
  });

  it("an operator without the group role is told so", async () => {
    setPermissions(["platform.tenants.read"]);
    renderWithIntl(<GroupsScreen />);
    expect(await screen.findByText(gm.noPermissionTitle)).toBeInTheDocument();
  });

  it("a taken name is explained", async () => {
    setPermissions(ALL);
    stub.routes["GET /bff/api/v1/platform/groups"] = () => page([]);
    stub.routes["POST /bff/api/v1/platform/groups"] = () => problem(409, "duplicate");
    const user = userEvent.setup();
    renderWithIntl(<GroupsScreen />);
    await user.click(await screen.findByRole("button", { name: gm.create }));
    const dialog = screen.getByRole("dialog", { name: gm.createTitle });
    await user.type(within(dialog).getByLabelText(gm.name), "Synthetic Trust");
    await user.type(within(dialog).getByLabelText(gm.legalName), "Synthetic Trust");
    await user.click(within(dialog).getByRole("button", { name: gm.create }));
    expect(await within(dialog).findByText(gm.errors.duplicate.title)).toBeInTheDocument();
    const [call] = stub.callsTo("POST /bff/api/v1/platform/groups");
    expect(call?.headers.get("Idempotency-Key")).toBeTruthy();
  });
});

describe("group detail (FR-PLT-037..046)", () => {
  it("shows the schools in attach order and the consolidated preview per school", async () => {
    setPermissions(ALL);
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}`] = () => Response.json(detail());
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}/billing-account`] = () =>
      problem(404, "not_found");
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}/invoice-preview`] = () =>
      Response.json(preview());
    renderWithIntl(<GroupDetailScreen groupId={GROUP} />);
    const schools = await screen.findByRole("region", { name: gm.schoolsTitle });
    const links = within(schools).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual([LONG, "Synthetic School Rajahmundry"]);
    expect(await screen.findByText(gm.discountUnverifiedTitle)).toBeInTheDocument();
    const block = screen.getByRole("region", { name: "Synthetic School Rajahmundry" });
    expect(within(block).getByText("Group discount 5%")).toBeInTheDocument();
    expect(screen.getByText(/Synthetic Trial School: no draft invoice this month/)).toBeVisible();
    expect(screen.getByText(gm.billingNone)).toBeInTheDocument();
    const call = stub.callsTo(`GET /bff/api/v1/platform/groups/${GROUP}/invoice-preview`)[0];
    expect(call?.url.searchParams.get("month")).toBe("2026-11");
    expect(screen.getByRole("button", { name: gm.createInvoice })).toBeInTheDocument();
  });

  it("FR-SHW-068: a group that does not exist is said so under the page's title, not as a lost connection", async () => {
    setPermissions(ALL);
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}`] = () => problem(404, "not_found");
    renderWithIntl(<GroupDetailScreen groupId={GROUP} />);
    expect(await screen.findByText(gm.detailNotFoundTitle)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: gm.detailTitle })).toBeInTheDocument();
    expect(screen.queryByText(messages.en.common.loadErrorBody)).toBeNull();
    expect(screen.getByRole("link", { name: gm.backToGroups })).toHaveAttribute(
      "href",
      "/platform/groups",
    );
  });

  it("without a group billing account the invoice card says what to do first", async () => {
    setPermissions(ALL);
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}`] = () =>
      Response.json(detail({ has_billing_account: false }));
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}/billing-account`] = () =>
      problem(404, "not_found");
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}/invoice-preview`] = () =>
      problem(409, "no_group_billing_account");
    renderWithIntl(<GroupDetailScreen groupId={GROUP} />);
    expect(await screen.findByText(gm.needsBillingTitle)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: gm.createInvoice })).toBeNull();
  });

  it("FR-UI-076: attaches a school not yet in the group, and explains a school in another group", async () => {
    setPermissions(ALL);
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}`] = () => Response.json(detail());
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}/billing-account`] = () =>
      problem(404, "not_found");
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}/invoice-preview`] = () =>
      Response.json(preview());
    stub.routes[`POST /bff/api/v1/platform/groups/${GROUP}/schools`] = () =>
      problem(409, "already_in_group");
    const user = userEvent.setup();
    renderWithIntl(<GroupDetailScreen groupId={GROUP} />);
    await user.click(await screen.findByRole("button", { name: gm.attach }));
    const dialog = screen.getByRole("dialog", { name: gm.attachTitle });
    const school = within(dialog).getByRole("combobox", { name: gm.school });
    await user.click(school);
    // T1 is already attached, so only the trial school is offered.
    const offered = within(dialog).getAllByRole("option");
    expect(offered).toHaveLength(1);
    expect(offered[0]).not.toHaveTextContent("svvn-kakinada");
    await user.keyboard("{ArrowDown}{Enter}");
    await user.click(within(dialog).getByRole("button", { name: gm.attach }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/platform/groups/${GROUP}/schools`)).toHaveLength(1),
    );
    const body = stub.callsTo(`POST /bff/api/v1/platform/groups/${GROUP}/schools`)[0]?.body;
    expect(JSON.parse(String(body))).toEqual({ tenant_id: T3 });
    expect(await within(dialog).findByText(gm.errors.already_in_group.title)).toBeInTheDocument();
  });

  it("a viewer sees the group but no change buttons", async () => {
    setPermissions(["platform.groups.read", "platform.invoices.read"]);
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}`] = () => Response.json(detail());
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}/billing-account`] = () =>
      problem(404, "not_found");
    stub.routes[`GET /bff/api/v1/platform/groups/${GROUP}/invoice-preview`] = () =>
      Response.json(preview());
    renderWithIntl(<GroupDetailScreen groupId={GROUP} />);
    expect(await screen.findByText(gm.discountUnverifiedTitle)).toBeInTheDocument();
    for (const name of [gm.attach, gm.detach, gm.createInvoice, gm.archive]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
  });
});

describe("the next group invoice after one is discarded (web audit A2, FR-UX-AUD-032)", () => {
  it("discarding the group's draft reads the preview again", async () => {
    setPermissions(ALL);
    const path = `/bff/api/v1/platform/groups/${GROUP}`;
    const DRAFT = "0192f3a4-0000-7000-8000-00000000d001";
    stub.routes[`GET ${path}`] = () => Response.json(detail());
    stub.routes[`GET ${path}/billing-account`] = () => problem(404, "not_found");
    stub.routes[`GET ${path}/invoice-preview`] = () => Response.json(preview());
    stub.routes["GET /bff/api/v1/platform/invoices"] = () =>
      page([
        {
          id: DRAFT,
          tenant_id: null,
          group_id: GROUP,
          subscription_id: null,
          invoice_number: null,
          status: "draft",
          period_start: "2026-11-15",
          period_end: "2026-12-15",
          total_inr: "11505.00",
          amount_paid_inr: "0.00",
          tds_inr: "0.00",
          balance_inr: "11505.00",
          lines: [],
          version: 2,
        },
      ]);
    stub.routes[`DELETE /bff/api/v1/platform/invoices/${DRAFT}`] = () =>
      new Response(null, { status: 204 });
    const user = userEvent.setup();
    renderWithIntl(<GroupDetailScreen groupId={GROUP} />);
    const im = messages.en.platform.invoices;
    await user.click(await screen.findByRole("button", { name: im.discard }));
    const before = stub.callsTo(`GET ${path}/invoice-preview`).length;
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: im.discard }));
    await waitFor(() =>
      expect(stub.callsTo(`GET ${path}/invoice-preview`).length).toBeGreaterThan(before),
    );
  });
});
