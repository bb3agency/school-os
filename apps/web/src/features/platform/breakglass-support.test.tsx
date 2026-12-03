import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SupportSignIn } from "@/features/sign-in/SupportSignIn";
import { setSignInNavigateForTesting } from "@/features/sign-in/client";
import { registerStepUpHandler } from "@/lib/bff/step-up";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { BreakGlassScreen } from "./OperationsViews";
import { OpenSchoolScreen } from "./OpenSchool";

/**
 * Operator console → the school's host (ADR-0080 decision 11, docs/16 §5.15, FR-ACC-086, SEC-021).
 * Synthetic IDs only.
 */

const T = "0192f3a4-0000-7000-8000-000000000001";
const OP = "0192f3a4-0000-7000-8000-0000000000f1";
const REQUEST = "0192f3a4-0000-7000-8000-00000000f201";
const CHALLENGE = "c".repeat(43);
const HANDOVER = `POST /bff/api/v1/platform/break-glass-requests/${REQUEST}/handover`;
const pm = messages.en.platform.breakGlass;
let stub: BffStub;

const request = (id: string, status: string, open_url: string | null = null) => ({
  id,
  tenant_id: T,
  requested_by: OP,
  reason_code: "support_request",
  reason: "Import batch shows duplicate rows; need to read the batch",
  scope: {},
  duration_minutes: 60,
  emergency: false,
  emergency_confirmed_by_1: null,
  emergency_confirmed_by_2: null,
  status,
  created_at: "2026-09-27T04:30:00Z",
  open_url,
});

beforeEach(() => {
  stub = installBffStub("operator");
  stub.routes["GET /bff/api/v1/platform/me"] = () =>
    Response.json({
      operator_id: OP,
      roles: ["support_agent"],
      permissions: ["platform.tenants.read", "platform.breakglass.request"],
      step_up_fresh: true,
    });
  stub.routes["GET /bff/api/v1/platform/tenants"] = () => page([]);
});
afterEach(() => {
  uninstallBffStub();
  vi.restoreAllMocks();
});

describe("the list of requests", () => {
  it("links to the school's own host only where the API gives its address", async () => {
    const url = `https://office.other.example/bff/auth/support/start?request=${REQUEST}&tenant=${T}`;
    stub.routes["GET /bff/api/v1/platform/break-glass-requests"] = () =>
      page([
        request(REQUEST, "active", url),
        // Somebody else's active request, and one that waits.
        request("0192f3a4-0000-7000-8000-00000000f202", "active"),
        request("0192f3a4-0000-7000-8000-00000000f203", "requested"),
      ]);
    renderWithIntl(<BreakGlassScreen />);
    const links = await screen.findAllByRole("link", { name: pm.openSchool });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", url);
    expect(links[0]).toHaveAccessibleDescription(pm.openSchoolHint);
  });
});

describe("/platform/break-glass/open", () => {
  const signed = () =>
    Response.json({
      assertion: "a.b.c",
      redeem_url: "https://office.other.example/support-sign-in",
      expires_in_s: 60,
    });

  it("asks once and goes to the school's host with the hand-over in the fragment", async () => {
    const navigate = vi.fn();
    const asked = vi.fn(signed);
    stub.routes[HANDOVER] = asked;
    renderWithIntl(
      <OpenSchoolScreen requestId={REQUEST} challenge={CHALLENGE} navigate={navigate} />,
    );
    await waitFor(() => expect(navigate).toHaveBeenCalledTimes(1));
    expect(navigate).toHaveBeenCalledWith(
      "https://office.other.example/support-sign-in#assertion=a.b.c",
    );
    expect(asked).toHaveBeenCalledTimes(1);
  });

  it("does nothing for an address that is not complete", () => {
    renderWithIntl(<OpenSchoolScreen requestId="x" challenge="" />);
    expect(screen.getByRole("alert")).toHaveTextContent(pm.open.badLink);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("lets the operator try again after cancelling the confirmation, or a refusal", async () => {
    const navigate = vi.fn();
    const unregister = registerStepUpHandler("operator", async () => false);
    stub.routes[HANDOVER] = () =>
      Response.json({ code: "step_up_required", status: 428 }, { status: 428 });
    renderWithIntl(
      <OpenSchoolScreen requestId={REQUEST} challenge={CHALLENGE} navigate={navigate} />,
    );
    expect(await screen.findByText(pm.open.cancelled)).toBeVisible();
    unregister();

    stub.routes[HANDOVER] = () =>
      Response.json({ code: "breakglass_grant_inactive", status: 409 }, { status: 409 });
    await userEvent.click(screen.getByRole("button", { name: pm.open.again }));
    expect(
      await screen.findByText(messages.en.errors.api.breakglass_grant_inactive.title),
    ).toBeVisible();
    stub.routes[HANDOVER] = signed;
    await userEvent.click(screen.getByRole("button", { name: pm.open.again }));
    await waitFor(() => expect(navigate).toHaveBeenCalledTimes(1));
  });
});

describe("/support-sign-in on the school's host", () => {
  const navigate = vi.fn();
  beforeEach(() => {
    navigate.mockClear();
    setSignInNavigateForTesting(navigate);
    window.history.replaceState(null, "", "/support-sign-in#assertion=a.b.c");
  });
  afterEach(() => {
    setSignInNavigateForTesting(undefined);
    window.history.replaceState(null, "", "/");
  });

  it("posts the hand-over once and takes it out of the address", async () => {
    const bodies: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init: RequestInit) => {
        bodies.push(JSON.parse(String(init.body)));
        return Response.json({ next: "/students" });
      }),
    );
    renderWithIntl(<SupportSignIn />);
    expect(window.location.hash).toBe("");
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/students"));
    expect(bodies).toEqual([{ assertion: "a.b.c" }]);
  });

  it("goes to the page that says why it was refused, and keeps trying only when offline", async () => {
    const refused = "/signed-out?kind=support&error=support_handover_invalid";
    const answers: (() => Response)[] = [
      () => {
        throw new TypeError("offline");
      },
      () => Response.json({ code: "support_handover_invalid", next: refused }, { status: 403 }),
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => answers.shift()!()),
    );
    renderWithIntl(<SupportSignIn />);
    expect(await screen.findByRole("alert")).toHaveTextContent(messages.en.signIn.support.offline);
    await userEvent.click(screen.getByRole("button", { name: messages.en.common.retry }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(refused));
  });
});
