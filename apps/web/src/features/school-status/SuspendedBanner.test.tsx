import { act, screen } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TENANT_SUSPENDED_EVENT } from "@/lib/bff/fetch";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { renderWithIntl } from "@/test/render";
import { SuspendedBanner } from "./SuspendedBanner";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
  };
});

const TENANT = "0192f3a4-0000-7000-8000-000000000001";

function me(
  roles: string[],
  status: "active" | "suspended" | "offboarding",
  permissions: string[] = [],
) {
  return {
    user_id: "0192f3a4-0000-7000-8000-0000000000a1",
    tenant_id: TENANT,
    membership_id: "0192f3a4-0000-7000-8000-0000000000b1",
    display_name: "Test Owner",
    preferred_language: "en",
    roles,
    permissions,
    scopes: [],
    mfa: true,
    tenant_ids: [TENANT],
    tenant_status: status,
  };
}

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => uninstallBffStub());

describe("suspended-school banner (FR-PLT-004, BR-08)", () => {
  it("shows nothing for an active school", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["office_admin"], "active"));
    renderWithIntl(<SuspendedBanner />);
    await vi.waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
    expect(screen.queryByText(/paused/)).not.toBeInTheDocument();
  });

  it("tells the owner what still works, with a link to Plan and billing", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["owner"], "suspended", ["tenant.billing.read"]));
    renderWithIntl(<SuspendedBanner />);
    expect(await screen.findByText("This school's SchoolOS access is paused")).toBeInTheDocument();
    expect(
      screen.getByText(/Only the owner and the principal can still sign in/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Plan and billing" })).toHaveAttribute(
      "href",
      "/settings/billing",
    );
  });

  it("tells other staff to ask the owner when /me answers tenant_suspended", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => problem(403, "tenant_suspended");
    renderWithIntl(<SuspendedBanner />);
    expect(await screen.findByText(/You can't use SchoolOS for this school/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("appears when any screen gets 403 tenant_suspended (client event)", async () => {
    let suspended = false;
    stub.routes["GET /bff/api/v1/me"] = () =>
      suspended ? problem(403, "tenant_suspended") : Response.json(me(["teacher"], "active"));
    renderWithIntl(<SuspendedBanner />);
    await vi.waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
    suspended = true;
    act(() => {
      window.dispatchEvent(new CustomEvent(TENANT_SUSPENDED_EVENT));
    });
    expect(await screen.findByText("This school's SchoolOS access is paused")).toBeInTheDocument();
  });

  it("stays when the fresh /me is refused although an older /me said active (BR-08)", async () => {
    let suspended = false;
    stub.routes["GET /bff/api/v1/me"] = () =>
      stub.callsTo("GET /bff/api/v1/me").length > 10
        ? new Promise<Response>(() => {})
        : suspended
          ? problem(403, "tenant_suspended")
          : Response.json(me(["teacher"], "active"));
    renderWithIntl(<SuspendedBanner />);
    await vi.waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
    // The first answer ("active") has arrived and is the query's data.
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
    suspended = true;
    act(() => {
      window.dispatchEvent(new CustomEvent(TENANT_SUSPENDED_EVENT));
    });
    await vi.waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(2));
    // The refused refetch settles; TanStack Query keeps the old "active" answer as data.
    await act(() => new Promise((resolve) => setTimeout(resolve, 50)));
    expect(screen.getByText("This school's SchoolOS access is paused")).toBeInTheDocument();
    expect(screen.getByText(/You can't use SchoolOS for this school/)).toBeInTheDocument();
    // One fresh /me for the event; its own refusal fires the event again but asks nothing more.
    expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(2);
  });

  it("does not ask /me again and again when /me itself answers tenant_suspended", async () => {
    // Each refused /me fires the client's event; the banner must not refetch /me for it.
    stub.routes["GET /bff/api/v1/me"] = () =>
      stub.callsTo("GET /bff/api/v1/me").length > 10
        ? new Promise<Response>(() => {})
        : problem(403, "tenant_suspended");
    renderWithIntl(<SuspendedBanner />);
    expect(await screen.findByText(/You can't use SchoolOS for this school/)).toBeInTheDocument();
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)));
    expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1);
  });

  it("says the school is leaving while it is offboarding", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["principal"], "offboarding"));
    renderWithIntl(<SuspendedBanner />);
    expect(await screen.findByText("This school is leaving SchoolOS")).toBeInTheDocument();
  });

  it("uses the server's status before /me has loaded", () => {
    stub.routes["GET /bff/api/v1/me"] = () => new Promise<Response>(() => {});
    renderWithIntl(<SuspendedBanner initialStatus="suspended" />);
    expect(screen.getByText("This school's SchoolOS access is paused")).toBeInTheDocument();
  });
});
