import type { Plan } from "@schoolos/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { SubscriptionsScreen } from "../BillingViews";
import { draftPeriod } from "./CreateDraftInvoice";
import { SubscriptionDetailScreen } from "./SubscriptionDetailScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/platform/subscriptions",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * The subscription page of the operator console (wave F15; FR-PLT-120..121): plan, price, AI
 * bundle, past-due and grace dates and cancellation, with links shown only to operators who can
 * read their targets, and exactly the permission the API asks for
 * (`platform.subscriptions.read`). Synthetic control-plane data only.
 */
const sm = messages.en.platform.subscriptions;
const OP = "0192f3a4-0000-7000-8000-0000000000f1";
const SUB = "0192f3a4-0000-7000-8000-0000000005b1";
const TENANT = "0192f3a4-0000-7000-8000-000000000a01";
const PLAN = "0192f3a4-0000-7000-8000-00000000a001";
const BUNDLE = "0192f3a4-0000-7000-8000-00000000b001";
const PATH = `GET /bff/api/v1/platform/subscriptions/${SUB}`;
let stub: BffStub;

const PAST_DUE = {
  id: SUB,
  tenant_id: TENANT,
  billing_account_id: "0192f3a4-0000-7000-8000-0000000005c1",
  plan_id: PLAN,
  pending_plan_id: null,
  status: "past_due",
  trial_ends_at: null,
  current_period_start: "2026-11-01",
  current_period_end: "2026-11-30",
  price_override_inr: "3999.00",
  override_reason: "Pilot school price agreed with the trust",
  past_due_since: "2026-11-10",
  grace_ends_on: "2026-11-25",
  cancel_at_period_end: true,
  cancelled_at: null,
  ai_bundle_id: BUNDLE,
  ai_bundle_from: "2026-11-01",
  version: 4,
};

function setPermissions(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/platform/me"] = () =>
    Response.json({
      operator_id: OP,
      roles: ["platform_viewer"],
      permissions,
      step_up_fresh: true,
    });
}

beforeEach(() => {
  stub = installBffStub("operator");
  stub.routes["GET /bff/api/v1/platform/tenants"] = () =>
    page([
      {
        tenant_id: TENANT,
        code: "synth",
        school_name: "Synthetic Model School",
        tier: "shared",
        tenant_status: "active",
        subscription_status: "past_due",
        deployment_status: "healthy",
        app_version: null,
        last_heartbeat_at: null,
      },
    ]);
  stub.routes["GET /bff/api/v1/platform/plans"] = () =>
    page([{ id: PLAN, code: "shared-std", name: "Shared standard", one_time_fee_inr: "0" }]);
  stub.routes["GET /bff/api/v1/platform/ai-bundles"] = () =>
    page([{ id: BUNDLE, name: "Ask 500", included_answers: 500 }]);
});
afterEach(() => {
  uninstallBffStub();
});

describe("subscription page (FR-PLT-120..121)", () => {
  it("shows plan, price, bundle, past-due and grace dates and the links the operator may use", async () => {
    setPermissions([
      "platform.subscriptions.read",
      "platform.tenants.read",
      "platform.invoices.read",
      "platform.audit.read",
    ]);
    stub.routes[PATH] = () => Response.json(PAST_DUE);
    renderWithIntl(<SubscriptionDetailScreen subscriptionId={SUB} />);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Synthetic Model School (synth)" }),
    ).toBeVisible();
    expect(screen.getAllByText(messages.en.status.subscription.past_due).length).toBeGreaterThan(0);
    expect(screen.getByText(sm.pastDueTitle)).toBeInTheDocument();
    expect(screen.getByText(PAST_DUE.override_reason)).toBeInTheDocument();
    expect(await screen.findByText("Ask 500: 500 answers a month")).toBeInTheDocument();
    expect(screen.getByText(sm.cancelsAtPeriodEnd)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: sm.openSchool })).toHaveAttribute(
      "href",
      expect.stringMatching(new RegExp(`/platform/schools/${TENANT}\\?tab=subscription$`)),
    );
    expect(screen.getByRole("link", { name: sm.openInvoices })).toHaveAttribute(
      "href",
      expect.stringMatching(new RegExp(`/platform/invoices\\?school=${TENANT}$`)),
    );
    expect(screen.getByRole("link", { name: sm.openAudit })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: sm.title })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform[/]subscriptions$/),
    );
    // A viewer gets no subscription actions (platform.subscriptions.manage).
    expect(screen.queryByRole("button", { name: sm.suspend })).not.toBeInTheDocument();
  });

  it("hides the links to pages the operator cannot read", async () => {
    setPermissions(["platform.subscriptions.read"]);
    stub.routes[PATH] = () =>
      Response.json({
        ...PAST_DUE,
        status: "active",
        past_due_since: null,
        grace_ends_on: null,
        cancel_at_period_end: false,
      });
    renderWithIntl(<SubscriptionDetailScreen subscriptionId={SUB} />);
    expect(await screen.findByRole("heading", { level: 1 })).toBeVisible();
    expect(screen.queryByText(sm.pastDueTitle)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: sm.openSchool })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: sm.openInvoices })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: sm.openAudit })).not.toBeInTheDocument();
  });

  it("says so and asks nothing without platform.subscriptions.read", async () => {
    setPermissions(["platform.support.read"]);
    renderWithIntl(<SubscriptionDetailScreen subscriptionId={SUB} />);
    expect(await screen.findByText(sm.detailNoPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo(PATH)).toHaveLength(0);
  });

  it("shows not found with the way back for an unknown subscription", async () => {
    setPermissions(["platform.subscriptions.read"]);
    stub.routes[PATH] = () => problem(404, "not_found");
    renderWithIntl(<SubscriptionDetailScreen subscriptionId={SUB} />);
    expect(await screen.findByText(sm.detailNotFoundTitle)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: sm.backToSubscriptions })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform[/]subscriptions$/),
    );
  });

  it("says how to recover when the load fails", async () => {
    setPermissions(["platform.subscriptions.read"]);
    stub.routes[PATH] = () => problem(500, "internal");
    renderWithIntl(<SubscriptionDetailScreen subscriptionId={SUB} />);
    expect(await screen.findByText(messages.en.common.loadErrorTitle)).toBeInTheDocument();
  });
});

describe("subscriptions list links each row to its page (FR-PLT-120)", () => {
  it("opens the subscription from the plan name", async () => {
    setPermissions(["platform.subscriptions.read", "platform.tenants.read"]);
    stub.routes["GET /bff/api/v1/platform/subscriptions"] = () => page([PAST_DUE]);
    renderWithIntl(<SubscriptionsScreen />);
    const link = await screen.findByRole("link", {
      name: /^Shared standard .*: open subscription details of Synthetic Model School \(synth\)$/,
    });
    expect(link).toHaveAttribute(
      "href",
      expect.stringMatching(new RegExp(`/subscriptions/${SUB}$`)),
    );
  });
});

/** Billing one period by hand (FR-UX-ERR-005; wave P1-5). */
describe("create a draft invoice", () => {
  const im = sm.draftInvoice;
  const INVOICES = "GET /bff/api/v1/platform/invoices";
  const CREATE = "POST /bff/api/v1/platform/invoices";
  const RETURNED = {
    ...PAST_DUE,
    status: "active",
    current_period_start: "2026-11-01",
    current_period_end: "2026-12-01",
    past_due_since: null,
    grace_ends_on: null,
    cancel_at_period_end: false,
  };
  const MANAGE = [
    "platform.subscriptions.read",
    "platform.invoices.read",
    "platform.invoices.manage",
  ];
  const invoice = (extra: Record<string, unknown>) => ({
    id: "i1",
    subscription_id: SUB,
    status: "issued",
    invoice_number: "SOS/26-27/0007",
    period_start: "2026-11-01",
    period_end: "2026-12-01",
    total_inr: "4718.82",
    ...extra,
  });

  beforeEach(() => {
    stub.routes[PATH] = () => Response.json(RETURNED);
    stub.routes["GET /bff/api/v1/platform/plans"] = () =>
      page([
        {
          id: PLAN,
          code: "shared-std",
          name: "Shared standard",
          billing_period: "monthly",
          base_price_inr: "4999.00",
          one_time_fee_inr: "0",
        },
      ]);
    stub.routes[INVOICES] = () => page([]);
  });

  async function openDialog(user: ReturnType<typeof userEvent.setup>) {
    renderWithIntl(<SubscriptionDetailScreen subscriptionId={SUB} />);
    await user.click(await screen.findByRole("button", { name: im.title }));
    return within(await screen.findByRole("dialog", { name: im.title }));
  }

  it("shows the days, plan and price first, sends the version read, and opens the draft", async () => {
    setPermissions(MANAGE);
    stub.routes[CREATE] = () =>
      Response.json(invoice({ id: "d9", status: "draft", invoice_number: null, version: 1 }), {
        status: 201,
      });
    const user = userEvent.setup();
    const dialog = await openDialog(user);
    expect(await dialog.findByText("01/11/2026 – 01/12/2026")).toBeVisible();
    // The negotiated price, not the plan's.
    expect(dialog.getByText(/₹3,999/)).toBeVisible();
    expect(dialog.getByText(im.consequence)).toBeVisible();
    await user.click(dialog.getByRole("button", { name: im.confirm }));
    expect(await dialog.findByText(im.doneTitle)).toBeVisible();
    const [call] = stub.callsTo(CREATE);
    expect(call?.headers.get("if-match")).toBe('"4"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      subscription_id: SUB,
      period_start: "2026-11-01",
    });
    expect(dialog.getByRole("link", { name: im.openDraft })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform[/]invoices[/]d9$/),
    );
  });

  it("says which invoice covers the days already and does not send a second one", async () => {
    setPermissions(MANAGE);
    stub.routes[INVOICES] = () => page([invoice({ status: "void" }), invoice({ id: "i2" })]);
    const user = userEvent.setup();
    const dialog = await openDialog(user);
    expect(await dialog.findByText(im.coveredTitle)).toBeVisible();
    expect(dialog.getByText(/SOS\/26-27\/0007/)).toBeVisible();
    expect(dialog.getByRole("button", { name: im.confirm })).toBeDisabled();
    expect(stub.callsTo(CREATE)).toHaveLength(0);
  });

  it("a subscription changed meanwhile is said, and nothing is created", async () => {
    setPermissions(MANAGE);
    stub.routes[CREATE] = () => problem(412, "precondition_failed");
    const user = userEvent.setup();
    const dialog = await openDialog(user);
    await user.click(await dialog.findByRole("button", { name: im.confirm }));
    expect(await dialog.findByText(messages.en.errors.api.precondition_failed.title)).toBeVisible();
    await waitFor(() => expect(stub.callsTo(CREATE)).toHaveLength(1));
  });

  it.each([
    ["without platform.invoices.manage", ["platform.subscriptions.read"], "active"],
    ["for a trial", MANAGE, "trial"],
    ["for a cancelled subscription", MANAGE, "cancelled"],
  ])("is not offered %s", async (_name, permissions, status) => {
    setPermissions(permissions);
    stub.routes[PATH] = () => Response.json({ ...RETURNED, status });
    renderWithIntl(<SubscriptionDetailScreen subscriptionId={SUB} />);
    expect(await screen.findByRole("heading", { level: 1 })).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("button", { name: im.title })).toBeNull());
  });

  it.each([
    ["trial", true],
    ["active", false],
    ["past_due", false],
  ])("FR-WALK-010: %s shows a trial end: %s", async (status, shown) => {
    setPermissions(["platform.subscriptions.read"]);
    stub.routes[PATH] = () =>
      Response.json({ ...PAST_DUE, status, trial_ends_at: "2026-11-30T18:29:59Z" });
    renderWithIntl(<SubscriptionDetailScreen subscriptionId={SUB} />);
    expect(await screen.findByRole("heading", { level: 1 })).toBeVisible();
    expect(screen.queryByText(sm.colTrialEnds) !== null).toBe(shown);
  });

  it("works out the period as the API does (billing day, month ends, planned plan)", () => {
    const monthly = { id: "m", billing_period: "monthly" } as Plan;
    const annual = { id: "a", billing_period: "annual" } as Plan;
    const sub = {
      plan_id: "m",
      pending_plan_id: null,
      current_period_start: "2027-01-31",
      current_period_end: "2027-02-28",
    };
    const end = (start: string, over = {}) =>
      draftPeriod({ ...sub, ...over }, [monthly, annual], start)?.end;
    expect(end("2027-01-31")).toBe("2027-02-28");
    // The subscription's own next period goes back to the 31st.
    expect(end("2027-02-28")).toBe("2027-03-31");
    expect(end("2026-12-31")).toBe("2027-01-31");
    // Any other day covers plain months.
    expect(end("2026-11-10")).toBe("2026-12-10");
    expect(end("2027-02-28", { pending_plan_id: "a" })).toBe("2028-02-29");
    expect(end("2027-02-30")).toBeUndefined();
    expect(end("")).toBeUndefined();
    expect(end("2027-01-31", { plan_id: "unknown" })).toBeUndefined();
  });
});
