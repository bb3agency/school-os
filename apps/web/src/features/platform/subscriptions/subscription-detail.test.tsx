import { screen } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { SubscriptionsScreen } from "../BillingViews";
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
