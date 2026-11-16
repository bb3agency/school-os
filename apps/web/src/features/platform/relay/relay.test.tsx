import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { relayState, type RelayRoute } from "./data";
import { WhatsAppRelayScreen } from "./WhatsAppRelayScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/platform/whatsapp-relay",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * The WhatsApp relay of dedicated schools in the operator console (ADR-0070, ADR-0072;
 * FR-DED-023..FR-DED-027). Synthetic data only.
 */
const rm = messages.en.platform.whatsappRelay;
const OP = "0192f3a4-0000-7000-8000-0000000000f1";
const D1 = "0192f3a4-0000-7000-8000-00000000d001";
const D2 = "0192f3a4-0000-7000-8000-00000000d002";
const LONG = "Sri Venkateswara Vidya Niketan English Medium High School, Kakinada";
const CALLBACK =
  "https://admin.example.test/api/v1/webhooks/meta-relay/AbCdEfGhIjKlMnOpQrStUvWxYz012345";
let stub: BffStub;

function route(extra: Partial<RelayRoute> = {}): RelayRoute {
  return {
    deployment_id: D1,
    tenant_id: "0192f3a4-0000-7000-8000-000000000001",
    enabled: false,
    waba_id: null,
    callback_url: null,
    host_key_fingerprint: null,
    host_key_registered_at: null,
    last_pull_at: null,
    pending: 0,
    oldest_pending_at: null,
    server_enabled: true,
    stale: false,
    school_name: LONG,
    tenant_code: "svvn-kakinada",
    deployment_status: "active",
    ...extra,
  };
}

const LIVE = route({
  deployment_id: D2,
  school_name: "Synthetic Dedicated School",
  tenant_code: "synthetic-ded",
  enabled: true,
  waba_id: "102938475610293",
  callback_url: CALLBACK,
  host_key_fingerprint: "a1b2-c3d4-e5f6-0789",
  host_key_registered_at: "2026-11-15T04:00:00Z",
  last_pull_at: "2026-11-16T05:59:30Z",
  pending: 3,
});

function setPermissions(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/platform/me"] = () =>
    Response.json({
      operator_id: OP,
      roles: ["platform_engineer"],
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

describe("relay state", () => {
  it("says what the operator needs to know first", () => {
    expect(relayState(route())).toBe("off");
    expect(relayState(route({ enabled: true }))).toBe("waiting");
    expect(relayState(route({ enabled: true, last_pull_at: "2026-11-16T05:00:00Z" }))).toBe("on");
    expect(relayState(route({ enabled: true, stale: true }))).toBe("stale");
    expect(relayState(route({ enabled: false, stale: true }))).toBe("off");
  });
});

describe("relay list (FR-DED-023, FR-DED-024)", () => {
  it("lists each dedicated school with its account, host key and last pull", async () => {
    setPermissions(["platform.fleet.read"]);
    stub.routes["GET /bff/api/v1/platform/whatsapp-relay"] = () => page([route(), LIVE]);
    renderWithIntl(<WhatsAppRelayScreen />);
    expect(await screen.findByText(LONG)).toBeVisible();
    expect(screen.getByText("102938475610293")).toBeInTheDocument();
    expect(screen.getByText("a1b2-c3d4-e5f6-0789")).toBeInTheDocument();
    expect(screen.getByText(rm.keyNotRegistered)).toBeInTheDocument();
    expect(screen.getByText(rm.states.off)).toBeInTheDocument();
    expect(screen.getByText(rm.states.on)).toBeInTheDocument();
    // Read-only operators see no switches.
    expect(screen.queryByRole("button", { name: rm.activate })).toBeNull();
    expect(screen.queryByRole("button", { name: rm.deactivate })).toBeNull();
    expect(screen.queryByText(rm.serverOffTitle)).toBeNull();
  });

  it("warns about hosts that stopped pulling and a relay server that is off", async () => {
    setPermissions(["platform.fleet.read"]);
    stub.routes["GET /bff/api/v1/platform/whatsapp-relay"] = () =>
      page([route({ server_enabled: false }), { ...LIVE, server_enabled: false, stale: true }]);
    renderWithIntl(<WhatsAppRelayScreen />);
    expect(await screen.findByText("1 school server stopped collecting")).toBeVisible();
    expect(screen.getByText(rm.serverOffTitle)).toBeVisible();
    expect(screen.getByText(rm.states.stale)).toBeInTheDocument();
  });

  it("an operator without the fleet role is told so", async () => {
    setPermissions(["platform.invoices.read"]);
    renderWithIntl(<WhatsAppRelayScreen />);
    expect(await screen.findByText(rm.noPermissionTitle)).toBeInTheDocument();
  });

  it("an empty fleet says the relay is for dedicated schools", async () => {
    setPermissions(["platform.fleet.read"]);
    stub.routes["GET /bff/api/v1/platform/whatsapp-relay"] = () => page([]);
    renderWithIntl(<WhatsAppRelayScreen />);
    expect(await screen.findByText(rm.emptyTitle)).toBeVisible();
  });
});

describe("switching (FR-DED-025..FR-DED-027)", () => {
  it("switches the relay on with the account id and shows the callback URL once", async () => {
    setPermissions(["platform.fleet.read", "platform.fleet.manage"]);
    stub.routes["GET /bff/api/v1/platform/whatsapp-relay"] = () => page([route()]);
    stub.routes[`POST /bff/api/v1/platform/deployments/${D1}/whatsapp-relay:activate`] = () =>
      Response.json({ ...route(), enabled: true, waba_id: "556677889900", callback_url: CALLBACK });
    const user = userEvent.setup();
    renderWithIntl(<WhatsAppRelayScreen />);
    await user.click(await screen.findByRole("button", { name: rm.activate }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByLabelText(rm.wabaId), "12a");
    await user.click(within(dialog).getByRole("button", { name: rm.activate }));
    expect(
      await within(dialog).findByText(messages.en.validation.invalidWabaId),
    ).toBeInTheDocument();
    expect(
      stub.callsTo(`POST /bff/api/v1/platform/deployments/${D1}/whatsapp-relay:activate`),
    ).toHaveLength(0);

    const field = within(dialog).getByLabelText(rm.wabaId);
    await user.clear(field);
    await user.type(field, "556677889900");
    await user.click(within(dialog).getByRole("button", { name: rm.activate }));
    expect(await within(dialog).findByText(CALLBACK)).toBeVisible();
    const [call] = stub.callsTo(
      `POST /bff/api/v1/platform/deployments/${D1}/whatsapp-relay:activate`,
    );
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ waba_id: "556677889900" });
  });

  it("explains an account that is routed to another school", async () => {
    setPermissions(["platform.fleet.read", "platform.fleet.manage"]);
    stub.routes["GET /bff/api/v1/platform/whatsapp-relay"] = () => page([route()]);
    stub.routes[`POST /bff/api/v1/platform/deployments/${D1}/whatsapp-relay:activate`] = () =>
      problem(409, "waba_in_use");
    const user = userEvent.setup();
    renderWithIntl(<WhatsAppRelayScreen />);
    await user.click(await screen.findByRole("button", { name: rm.activate }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByLabelText(rm.wabaId), "556677889900");
    await user.click(within(dialog).getByRole("button", { name: rm.activate }));
    expect(await within(dialog).findByText(rm.errors.waba_in_use.title)).toBeInTheDocument();
  });

  it("switching off says how many waiting events are deleted unread", async () => {
    setPermissions(["platform.fleet.read", "platform.fleet.manage"]);
    stub.routes["GET /bff/api/v1/platform/whatsapp-relay"] = () => page([LIVE]);
    stub.routes[`POST /bff/api/v1/platform/deployments/${D2}/whatsapp-relay:deactivate`] = () =>
      Response.json({ ...LIVE, enabled: false, pending: 0 });
    const user = userEvent.setup();
    renderWithIntl(<WhatsAppRelayScreen />);
    await user.click(await screen.findByRole("button", { name: rm.deactivate }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("3 waiting events are deleted unread.")).toBeVisible();
    await user.click(within(dialog).getByRole("button", { name: rm.deactivate }));
    expect(
      stub.callsTo(`POST /bff/api/v1/platform/deployments/${D2}/whatsapp-relay:deactivate`),
    ).toHaveLength(1);
  });
});
