import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { DrillsScreen } from "./drills/DrillsScreen";
import { RestoreDrillDetailScreen } from "./drills/RestoreDrillDetailScreen";
import { DeploymentDetailScreen } from "./fleet/DeploymentDetailScreen";
import { IncidentsScreen } from "./incidents/IncidentsScreen";
import { FlagsScreen } from "./OperationsViews";
import { SubscriptionDetailScreen } from "./subscriptions/SubscriptionDetailScreen";
import { PlatformSupportScreen } from "./SupportScreens";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/platform",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * FR-PLT-146: GET /platform/me failing used to leave the operator screens that wait for it
 * loading for ever (or silently without a section). Each says so and tries again. Also
 * FR-PLT-140 for the school flag override. Synthetic control-plane data only.
 */
const ID = "0192f3a4-0000-7000-8000-0000000005b1";
const T = "0192f3a4-0000-7000-8000-000000000a01";
const ME = "GET /bff/api/v1/platform/me";
const failed = messages.en.platform.access.failedTitle;
let stub: BffStub;

function me(permissions: readonly string[]) {
  return Response.json({
    operator_id: "0192f3a4-0000-7000-8000-0000000000f1",
    roles: ["platform_viewer"],
    permissions,
    step_up_fresh: true,
  });
}

beforeEach(() => {
  stub = installBffStub("operator");
  for (const path of ["tenants", "incidents", "support/tickets", "plans", "ai-bundles"]) {
    stub.routes[`GET /bff/api/v1/platform/${path}`] = () => page([]);
  }
});
afterEach(uninstallBffStub);

const SCREENS: readonly [string, ReactElement][] = [
  ["subscription", <SubscriptionDetailScreen key="s" subscriptionId={ID} />],
  ["restore drill", <RestoreDrillDetailScreen key="r" drillId={ID} />],
  ["deployment", <DeploymentDetailScreen key="d" deploymentId={ID} />],
  ["drills", <DrillsScreen key="l" />],
  ["incidents", <IncidentsScreen key="i" />],
  ["tickets assigned to me", <PlatformSupportScreen key="t" filters={{ mine: true }} />],
];

describe("FR-PLT-146: the operator's permissions could not be read", () => {
  it.each(SCREENS)("%s: says so and tries again", async (_name, element) => {
    let down = true;
    stub.routes[ME] = () => (down ? problem(503, "service_unavailable") : me([]));
    const user = userEvent.setup();
    renderWithIntl(element);
    expect(await screen.findByText(failed)).toBeInTheDocument();
    expect(screen.queryByText(messages.en.common.loading)).toBeNull();
    down = false;
    await user.click(screen.getAllByRole("button", { name: messages.en.common.retry })[0]!);
    await waitFor(() => expect(screen.queryByText(failed)).toBeNull());
  });
});

describe("FR-PLT-140: a school's flag override", () => {
  it("is removed with the version that was read", async () => {
    const url = `DELETE /bff/api/v1/platform/flags/demo.flag/tenants/${T}`;
    stub.routes[ME] = () => me(["platform.flags.read", "platform.flags.manage"]);
    stub.routes["GET /bff/api/v1/platform/flags"] = () =>
      page([
        {
          id: ID,
          key: "demo.flag",
          tenant_id: T,
          enabled: true,
          rollout_percent: null,
          description: null,
          version: 6,
          updated_at: "2026-11-01T00:00:00Z",
        },
      ]);
    stub.routes[url] = () => new Response(null, { status: 204 });
    const user = userEvent.setup();
    renderWithIntl(<FlagsScreen />);
    const fm = messages.en.platform.flags;
    await user.click(await screen.findByRole("button", { name: fm.clearOverride }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: fm.clearOverride }));
    await waitFor(() => expect(stub.callsTo(url)).toHaveLength(1));
    expect(stub.callsTo(url)[0]?.headers.get("if-match")).toBe('"6"');
  });
});
