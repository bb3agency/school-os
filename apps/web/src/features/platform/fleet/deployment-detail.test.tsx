import { screen } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { FleetScreen } from "../OperationsViews";
import { DeploymentDetailScreen } from "./DeploymentDetailScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/platform/fleet",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * The deployment page in the operator console (wave F14; FR-PLT-115..117): health, versions,
 * heartbeat key ids and the WhatsApp relay of a dedicated host, with exactly the permission the
 * API asks for (`platform.fleet.read`). Synthetic control-plane data only.
 */
const fm = messages.en.platform.fleet;
const rm = messages.en.platform.whatsappRelay;
const OP = "0192f3a4-0000-7000-8000-0000000000f1";
const DEP = "0192f3a4-0000-7000-8000-0000000de001";
const TENANT = "0192f3a4-0000-7000-8000-000000000a01";
const DETAIL = `GET /bff/api/v1/platform/deployments/${DEP}`;
const RELAY = `GET /bff/api/v1/platform/deployments/${DEP}/whatsapp-relay`;
let stub: BffStub;

const DEDICATED = {
  id: DEP,
  tenant_id: TENANT,
  tenant_code: "sgvhs",
  school_name: "Sri Gayatri Vidya High School",
  mode: "dedicated",
  region: "ap-south-1",
  backup_region: "ap-south-2",
  host_ref: "i-0abc1234def567890",
  hostname: "sgvhs.dedicated.example",
  custom_domain: "records.sgvhs.example",
  tenant_status: "active",
  status: "degraded",
  app_version: "2026.10.2",
  target_version: "2026.11.1",
  last_heartbeat_at: "2026-11-22T04:30:00Z",
  heartbeat_key_id: "hbk_current_01",
  heartbeat_next_key_id: "hbk_next_02",
  version: 3,
};

const RELAY_ON = {
  deployment_id: DEP,
  tenant_id: TENANT,
  enabled: true,
  waba_id: "104857600123",
  callback_url: "https://cp.example/api/v1/webhooks/whatsapp-relay/abcdefghijklmnopqrstuv",
  host_key_fingerprint: "SHA256:synthetic-fp",
  host_key_registered_at: "2026-11-20T05:00:00Z",
  last_pull_at: "2026-11-22T04:00:00Z",
  pending: 1234,
  oldest_pending_at: "2026-11-22T03:00:00Z",
  server_enabled: true,
  stale: true,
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
});
afterEach(() => {
  uninstallBffStub();
});

describe("deployment page (FR-PLT-115..117)", () => {
  it("shows health, versions, where it runs, key ids and the relay of a dedicated host", async () => {
    setPermissions(["platform.fleet.read"]);
    stub.routes[DETAIL] = () => Response.json(DEDICATED);
    stub.routes[RELAY] = () => Response.json(RELAY_ON);
    renderWithIntl(<DeploymentDetailScreen deploymentId={DEP} />);
    expect(
      await screen.findByRole("heading", { level: 1, name: DEDICATED.school_name }),
    ).toBeVisible();
    expect(screen.getAllByText(messages.en.status.deployment.degraded).length).toBeGreaterThan(0);
    expect(screen.getByText("2026.10.2")).toBeInTheDocument();
    expect(screen.getByText("2026.11.1")).toBeInTheDocument();
    expect(screen.getByText(fm.upgradePending)).toBeInTheDocument();
    expect(screen.getByText("i-0abc1234def567890")).toBeInTheDocument();
    expect(screen.getByText("records.sgvhs.example")).toBeInTheDocument();
    expect(screen.getByText("hbk_next_02")).toBeInTheDocument();
    expect(screen.getByText(fm.keyRotationPending)).toBeInTheDocument();
    // The relay: state, WABA, callback, host key, waiting count in en-IN grouping, stale alert.
    expect(await screen.findByText("104857600123")).toBeInTheDocument();
    expect(screen.getByText(rm.states.stale)).toBeInTheDocument();
    expect(screen.getByText(fm.relayStaleTitle)).toBeInTheDocument();
    expect(screen.getByText(RELAY_ON.callback_url)).toBeInTheDocument();
    expect(screen.getByText("SHA256:synthetic-fp")).toBeInTheDocument();
    expect(screen.getByText("1,234")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: fm.relayOpenList })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform[/]whatsapp-relay$/),
    );
    expect(screen.getByRole("link", { name: fm.title })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform[/]fleet$/),
    );
    // A viewer gets no fleet actions.
    expect(screen.queryByRole("button", { name: /^Edit/ })).not.toBeInTheDocument();
  });

  it("says when the relay server is off and when a host has not registered its key", async () => {
    setPermissions(["platform.fleet.read"]);
    stub.routes[DETAIL] = () => Response.json(DEDICATED);
    stub.routes[RELAY] = () =>
      Response.json({
        ...RELAY_ON,
        server_enabled: false,
        stale: false,
        host_key_fingerprint: null,
        host_key_registered_at: null,
        last_pull_at: null,
        pending: 0,
        oldest_pending_at: null,
      });
    renderWithIntl(<DeploymentDetailScreen deploymentId={DEP} />);
    expect(await screen.findByText(rm.serverOffTitle)).toBeInTheDocument();
    expect(screen.getByText(rm.states.waiting)).toBeInTheDocument();
    expect(screen.getByText(rm.keyNotRegistered)).toBeInTheDocument();
    expect(screen.getByText(rm.never)).toBeInTheDocument();
  });

  it("asks nothing about the relay for a shared deployment", async () => {
    setPermissions(["platform.fleet.read"]);
    stub.routes[DETAIL] = () =>
      Response.json({
        ...DEDICATED,
        mode: "shared",
        hostname: null,
        host_ref: null,
        custom_domain: null,
        heartbeat_key_id: null,
        heartbeat_next_key_id: null,
        target_version: null,
      });
    renderWithIntl(<DeploymentDetailScreen deploymentId={DEP} />);
    expect(await screen.findByText(fm.relaySharedBody)).toBeInTheDocument();
    expect(screen.queryByText(fm.upgradePending)).not.toBeInTheDocument();
    expect(stub.callsTo(RELAY)).toHaveLength(0);
  });

  it("FR-PLT-132: shows how many fields the last heartbeat had ignored, and what to do", async () => {
    setPermissions(["platform.fleet.read"]);
    stub.routes[DETAIL] = () => Response.json({ ...DEDICATED, ignored_field_count: 5 });
    stub.routes[RELAY] = () => Response.json(RELAY_ON);
    const { unmount } = renderWithIntl(<DeploymentDetailScreen deploymentId={DEP} />);
    const label = await screen.findByText(fm.ignoredFields);
    expect(label.nextElementSibling).toHaveTextContent("5");
    expect(screen.getByText(fm.ignoredFieldsNewerHost)).toBeInTheDocument();
    unmount();

    stub.routes[DETAIL] = () => Response.json({ ...DEDICATED, ignored_field_count: 0 });
    const second = renderWithIntl(<DeploymentDetailScreen deploymentId={DEP} />);
    expect((await screen.findByText(fm.ignoredFields)).nextElementSibling).toHaveTextContent(
      fm.ignoredFieldsNone,
    );
    expect(screen.queryByText(fm.ignoredFieldsNewerHost)).not.toBeInTheDocument();
    second.unmount();

    // Before the first heartbeat that kept the count (or from an older API: no field at all).
    stub.routes[DETAIL] = () => Response.json(DEDICATED);
    renderWithIntl(<DeploymentDetailScreen deploymentId={DEP} />);
    expect((await screen.findByText(fm.ignoredFields)).nextElementSibling).toHaveTextContent(
      fm.ignoredFieldsUnknown,
    );
    expect(screen.queryByText(fm.ignoredFieldsNewerHost)).not.toBeInTheDocument();
  });

  it("says so and asks nothing without platform.fleet.read", async () => {
    setPermissions(["platform.tenants.read"]);
    renderWithIntl(<DeploymentDetailScreen deploymentId={DEP} />);
    expect(await screen.findByText(fm.detailNoPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo(DETAIL)).toHaveLength(0);
    expect(stub.callsTo(RELAY)).toHaveLength(0);
  });

  it("shows not found with the way back for an unknown deployment", async () => {
    setPermissions(["platform.fleet.read"]);
    stub.routes[DETAIL] = () => problem(404, "not_found");
    renderWithIntl(<DeploymentDetailScreen deploymentId={DEP} />);
    expect(await screen.findByText(fm.detailNotFoundTitle)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: fm.backToFleet })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform[/]fleet$/),
    );
    expect(stub.callsTo(RELAY)).toHaveLength(0);
  });

  it("says how to recover when the load fails", async () => {
    setPermissions(["platform.fleet.read"]);
    stub.routes[DETAIL] = () => problem(500, "internal");
    renderWithIntl(<DeploymentDetailScreen deploymentId={DEP} />);
    expect(await screen.findByText(messages.en.common.loadErrorTitle)).toBeInTheDocument();
    expect(screen.getByText(messages.en.common.loadErrorBody)).toBeInTheDocument();
  });

  it("links each fleet row to its deployment page", async () => {
    setPermissions(["platform.fleet.read"]);
    stub.routes["GET /bff/api/v1/platform/deployments"] = () => page([DEDICATED]);
    stub.routes["GET /bff/api/v1/platform/fleet/versions"] = () => Response.json([]);
    renderWithIntl(<FleetScreen />);
    const link = await screen.findByRole("link", {
      name: `Open deployment details of ${DEDICATED.school_name}`,
    });
    expect(link).toHaveAttribute(
      "href",
      expect.stringMatching(new RegExp(`/platform/fleet/${DEP}$`)),
    );
  });
});
