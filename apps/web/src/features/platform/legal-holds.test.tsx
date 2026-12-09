import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { CSRF, installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { overrideRequestLive } from "./LegalHolds";
import { SchoolDetailScreen } from "./SchoolDetailView";

/**
 * Legal holds before deletion (FR-PLT-031..034; ADR-0059 follow-up; D88): the warning with a
 * count only, and the two-person override. Synthetic data only.
 */

const T = "0192f3a4-0000-7000-8000-000000000001";
const OP = "0192f3a4-0000-7000-8000-0000000000f1";
const OTHER = "0192f3a4-0000-7000-8000-0000000000f2";
const lm = messages.en.platform.schoolDetail.legalHolds;
const sm = messages.en.platform.schoolDetail;

const ME = {
  operator_id: OP,
  roles: ["platform_owner"],
  permissions: ["platform.tenants.read", "platform.tenants.offboard"],
  step_up_fresh: true,
};

const RUN = {
  tenant_id: T,
  tier: "shared",
  state: "scheduled",
  approved_at: "2026-11-01T04:30:00Z",
  deadline_at: "2026-12-01T04:30:00Z",
  overdue: false,
  due_soon: false,
  export_basis: "school_confirmed",
  export_reference: "Letter 2026/11/02",
  export_confirmed_at: "2026-11-02T04:30:00Z",
  kms_deletion_reference: null,
  host_teardown_reference: null,
  teardown_confirmed_at: null,
  inventory: null,
  objects_before: null,
  remaining: null,
  objects_deleted: null,
  profiles_cleared: null,
  keys_destroyed: null,
  deletion_started_at: null,
  data_deleted_at: null,
  keys_destroyed_at: null,
  completed_at: null,
  audit_delete_after: null,
  audit_deleted_at: null,
  failed_step: "inventory",
  last_error: "legal_hold_active",
  attempts: 3,
  in_progress: false,
  certificate: null,
  hold_override_requested_by: null,
  hold_override_requested_at: null,
  hold_override_request_expires_at: null,
  hold_override_reason: null,
  hold_override_holds: null,
  hold_override_approved_by: null,
  hold_override_approved_at: null,
};

const DETAIL = {
  tenant_id: T,
  school_name: "Synthetic Public School",
  code: "sps",
  tier: "shared",
  boards: ["SSC"],
  tenant_status: "offboarding",
  tenant_status_reason: "offboarding",
  subscription_status: "active",
  subscription: null,
  plan_code: "standard",
  deployment_status: "healthy",
  app_version: null,
  last_heartbeat_at: null,
  created_at: "2026-06-01T04:30:00Z",
  counts: null,
  open_tickets: 0,
  flag_overrides: {},
  invoices: [],
  offboard_requested_at: "2026-10-31T04:30:00Z",
  offboard_approved_at: "2026-11-01T04:30:00Z",
  offboarding: RUN,
};

const HOLDS = {
  tenant_id: T,
  available: true,
  active: 2,
  blocks_deletion: true,
  checked_at: "2026-11-15T04:30:00Z",
};

const HOLDS_URL = `GET /bff/api/v1/platform/tenants/${T}/offboarding/legal-holds`;
const REQUEST = `POST /bff/api/v1/platform/tenants/${T}/offboarding:hold-override`;
const APPROVE = `POST /bff/api/v1/platform/tenants/${T}/offboarding:hold-override:approve`;

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("operator");
  stub.routes["GET /bff/api/v1/platform/me"] = () => Response.json(ME);
  stub.routes[`GET /bff/api/v1/platform/tenants/${T}`] = () => Response.json(DETAIL);
  stub.routes[HOLDS_URL] = () => Response.json(HOLDS);
});
afterEach(uninstallBffStub);

describe("legal holds before deletion (FR-PLT-031..034)", () => {
  it("warns with a count and asks for an override with a reason", async () => {
    stub.routes[REQUEST] = () => Response.json(RUN);
    const user = userEvent.setup();
    renderWithIntl(<SchoolDetailScreen schoolId={T} tab="overview" />);
    expect(
      await screen.findByText("2 legal holds are in force at this school"),
    ).toBeInTheDocument();
    expect(screen.getByText(lm.blocks)).toBeInTheDocument();
    // The waiting run is explained by the warning, not as a failed step.
    expect(screen.queryByText(sm.offboarding.retryHint)).toBeNull();
    await user.click(screen.getByRole("button", { name: lm.requestOverride }));
    const dialog = screen.getByRole("dialog", { name: lm.requestOverrideTitle });
    await user.type(
      within(dialog).getByLabelText(lm.reason),
      "Court order ended, counsel letter 2026/11/14",
    );
    await user.click(within(dialog).getByRole("button", { name: lm.requestOverride }));
    await waitFor(() => expect(stub.callsTo(REQUEST)).toHaveLength(1));
    const [call] = stub.callsTo(REQUEST);
    expect(call?.headers.get("x-csrf-token")).toBe(CSRF);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      reason: "Court order ended, counsel letter 2026/11/14",
    });
  });

  it("a second operator approves a live request; the requester cannot", async () => {
    const pending = {
      ...RUN,
      hold_override_requested_by: OTHER,
      hold_override_requested_at: "2026-11-15T04:00:00Z",
      hold_override_request_expires_at: "2099-11-18T04:00:00Z",
      hold_override_reason: "Court order ended",
      hold_override_holds: 2,
    };
    stub.routes[`GET /bff/api/v1/platform/tenants/${T}`] = () =>
      Response.json({ ...DETAIL, offboarding: pending });
    stub.routes[APPROVE] = () => Response.json(pending);
    const user = userEvent.setup();
    const view = renderWithIntl(<SchoolDetailScreen schoolId={T} tab="overview" />);
    await user.click(await screen.findByRole("button", { name: lm.approveOverride }));
    const dialog = screen.getByRole("dialog", { name: lm.approveOverrideTitle });
    expect(within(dialog).getByText(/Reason given: Court order ended/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: lm.approveOverride }));
    await waitFor(() => expect(stub.callsTo(APPROVE)).toHaveLength(1));
    // FR-QA5-168: the approval names the request on screen.
    expect(JSON.parse(stub.callsTo(APPROVE)[0]?.body ?? "{}")).toEqual({
      requested_at: "2026-11-15T04:00:00Z",
    });
    view.unmount();

    stub.routes[`GET /bff/api/v1/platform/tenants/${T}`] = () =>
      Response.json({ ...DETAIL, offboarding: { ...pending, hold_override_requested_by: OP } });
    renderWithIntl(<SchoolDetailScreen schoolId={T} tab="overview" />);
    expect(await screen.findByText(/waiting for a second operator/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: lm.approveOverride })).toBeNull();
    expect(screen.queryByRole("button", { name: lm.requestOverride })).toBeNull();
  });

  it("FR-PLT-142: whoever asked can withdraw a live request; the other operator cannot", async () => {
    const withdraw = `${REQUEST}:withdraw`;
    const pending = (by: string) => ({
      ...RUN,
      hold_override_requested_by: by,
      hold_override_requested_at: "2026-11-15T04:00:00Z",
      hold_override_request_expires_at: "2099-11-18T04:00:00Z",
      hold_override_reason: "Court order ended",
      hold_override_holds: 2,
    });
    stub.routes[`GET /bff/api/v1/platform/tenants/${T}`] = () =>
      Response.json({ ...DETAIL, offboarding: pending(OP) });
    stub.routes[withdraw] = () => Response.json(RUN);
    const user = userEvent.setup();
    const view = renderWithIntl(<SchoolDetailScreen schoolId={T} tab="overview" />);
    await user.click(await screen.findByRole("button", { name: lm.withdrawOverride }));
    const dialog = screen.getByRole("dialog", { name: lm.withdrawOverrideTitle });
    await user.click(within(dialog).getByRole("button", { name: lm.withdrawOverride }));
    await waitFor(() => expect(stub.callsTo(withdraw)).toHaveLength(1));
    view.unmount();
    stub.routes[`GET /bff/api/v1/platform/tenants/${T}`] = () =>
      Response.json({ ...DETAIL, offboarding: pending(OTHER) });
    renderWithIntl(<SchoolDetailScreen schoolId={T} tab="overview" />);
    expect(await screen.findByRole("button", { name: lm.approveOverride })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: lm.withdrawOverride })).toBeNull();
  });

  it("the offboarding request dialog shows the warning before asking", async () => {
    stub.routes[`GET /bff/api/v1/platform/tenants/${T}`] = () =>
      Response.json({
        ...DETAIL,
        tenant_status: "active",
        tenant_status_reason: null,
        offboard_requested_at: null,
        offboard_approved_at: null,
        offboard_requested_by: null,
        offboard_request_expires_at: null,
        offboarding: null,
      });
    stub.routes[HOLDS_URL] = () => Response.json({ ...HOLDS, active: 1 });
    const user = userEvent.setup();
    renderWithIntl(<SchoolDetailScreen schoolId={T} tab="overview" />);
    await user.click(await screen.findByRole("button", { name: sm.offboard }));
    const dialog = screen.getByRole("dialog", { name: sm.offboardTitle });
    expect(
      await within(dialog).findByText("1 legal hold is in force at this school"),
    ).toBeInTheDocument();
  });

  it("an override request is live only until it expires", () => {
    const at = Date.parse("2026-11-16T00:00:00Z");
    const base = { hold_override_requested_at: "2026-11-15T00:00:00Z" };
    expect(
      overrideRequestLive(
        { ...base, hold_override_request_expires_at: "2026-11-18T00:00:00Z" },
        at,
      ),
    ).toBe(true);
    expect(
      overrideRequestLive(
        { ...base, hold_override_request_expires_at: "2026-11-15T12:00:00Z" },
        at,
      ),
    ).toBe(false);
    expect(
      overrideRequestLive(
        { hold_override_requested_at: null, hold_override_request_expires_at: null },
        at,
      ),
    ).toBe(false);
  });
});
