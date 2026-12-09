import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { OperatorsScreen } from "./OperatorsView";
import { OwnerAccessTab } from "./Recoveries";

/** Locked out: two operators help (docs/16 §5.20; FR-ACC-081..084, FR-ACC-092). Synthetic only. */

const SCHOOL = "0192f3a4-0000-7000-8000-000000000001";
const ME = "0192f3a4-0000-7000-8000-0000000000f1";
const OTHER = "0192f3a4-0000-7000-8000-0000000000f2";
const OWNER = "0192f3a4-0000-7000-8000-0000000000a1";
const RECOVERY = "0192f3a4-0000-7000-8000-0000000000b1";
const t = messages.en.platform.recoveries;
const to = messages.en.platform.operators;
let stub: BffStub;

const recovery = (changes: object = {}) => ({
  id: RECOVERY,
  kind: "owner_password",
  status: "requested",
  operator_id: null,
  operator_name: null,
  tenant_id: SCHOOL,
  membership_id: OWNER,
  owner_name: "Synthetic Owner Lakshmi",
  requested_by: OTHER,
  requested_by_name: "Synthetic Colleague",
  confirmed_by: null,
  confirmed_by_name: null,
  confirmed_at: null,
  created_at: "2026-12-03T04:30:00Z",
  confirm_by: "2026-12-06T04:30:00Z",
  ...changes,
});

const operator = (id: string, changes: object = {}) => ({
  id,
  email: "colleague@ops.example.test",
  display_name: "Synthetic Colleague",
  status: "active",
  mfa_enrolled: true,
  roles: ["support_agent"],
  version: 1,
  last_login_at: null,
  created_at: null,
  ...changes,
});

beforeEach(() => {
  stub = installBffStub("operator");
  stub.routes["GET /bff/api/v1/platform/me"] = () =>
    Response.json({
      operator_id: ME,
      roles: ["platform_owner"],
      permissions: ["platform.operators.manage", "platform.identity.recover"],
      step_up_fresh: true,
    });
  stub.routes["GET /bff/api/v1/platform/recoveries"] = () => page([]);
  stub.routes[`GET /bff/api/v1/platform/tenants/${SCHOOL}/owners`] = () =>
    page([
      {
        membership_id: OWNER,
        display_name: "Synthetic Owner Lakshmi",
        two_step: true,
        has_password: true,
        email_confirmed: false,
        works_elsewhere: true,
        last_sign_in_at: null,
      },
    ]);
});
afterEach(uninstallBffStub);

describe("a school's owner", () => {
  it("is helped only after both checks are ticked; nothing is typed", async () => {
    let sent: unknown = null;
    stub.routes[`POST /bff/api/v1/platform/tenants/${SCHOOL}/owner-recoveries`] = async (r) => {
      sent = await r.json();
      return Response.json(recovery(), { status: 201 });
    };
    renderWithIntl(<OwnerAccessTab schoolId={SCHOOL} dedicated={false} />);
    // FR-ACC-028: the operator hears that this password opens another school too.
    expect(await screen.findByText(t.worksElsewhere)).toBeVisible();
    await userEvent.click(await screen.findByRole("button", { name: t.ask }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByRole("textbox")).toBeNull();
    await userEvent.click(within(dialog).getByLabelText(t.what.password));
    await userEvent.click(within(dialog).getByLabelText(t.writtenRequest));
    await userEvent.click(within(dialog).getByRole("button", { name: t.askSend }));
    expect(await within(dialog).findByText(messages.en.validation.tickToGoOn)).toBeVisible();
    expect(sent).toBeNull();
    await userEvent.click(within(dialog).getByLabelText(t.calledBack));
    await userEvent.click(within(dialog).getByRole("button", { name: t.askSend }));
    await waitFor(() =>
      expect(sent).toEqual({
        membership_id: OWNER,
        what: "password",
        written_request: true,
        called_back: true,
      }),
    );
  });

  it("the second operator sees the one-time password once", async () => {
    // Read again right after the confirmation, the row is done and its button gone: the password
    // must stay all the same.
    let status = "requested";
    stub.routes["GET /bff/api/v1/platform/recoveries"] = () => page([recovery({ status })]);
    stub.routes[`POST /bff/api/v1/platform/recoveries/${RECOVERY}/confirm`] = () => {
      status = "done";
      return Response.json({
        recovery: recovery({ status: "done", confirmed_by: ME }),
        credential: {
          sign_in_name: "lakshmi.synth",
          one_time_password: "abcd-efgh-jkmn-pqrs",
          expires_at: "2026-12-10T04:30:00Z",
        },
      });
    };
    renderWithIntl(<OwnerAccessTab schoolId={SCHOOL} dedicated={false} />);
    await userEvent.click(await screen.findByRole("button", { name: t.confirm }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Synthetic Colleague checked the person");
    await userEvent.click(within(dialog).getByRole("button", { name: t.confirm }));
    const shown = await screen.findByRole("region", { name: t.oneTimePassword });
    expect(within(shown).getByLabelText(t.oneTimePassword)).toHaveValue("abcd-efgh-jkmn-pqrs");
    expect(shown).toHaveTextContent("lakshmi.synth");
    await waitFor(() => expect(screen.queryByRole("button", { name: t.confirm })).toBeNull());
    expect(within(shown).getByLabelText(t.oneTimePassword)).toBeVisible();
    await userEvent.click(within(shown).getByRole("checkbox"));
    await userEvent.click(within(shown).getByRole("button", { name: messages.en.common.done }));
    expect(document.body.innerHTML).not.toContain("abcd-efgh");
  });

  it("who asked can only withdraw, and a school with its own server is helped there", async () => {
    stub.routes["GET /bff/api/v1/platform/recoveries"] = () =>
      page([recovery({ requested_by: ME })]);
    const view = renderWithIntl(<OwnerAccessTab schoolId={SCHOOL} dedicated={false} />);
    expect(await screen.findByRole("button", { name: t.withdraw })).toBeVisible();
    expect(screen.queryByRole("button", { name: t.confirm })).toBeNull();
    view.unmount();
    renderWithIntl(<OwnerAccessTab schoolId={SCHOOL} dedicated />);
    expect(screen.getByText(t.dedicated)).toBeVisible();
  });
});

describe("operators", () => {
  it("are invited with a name, an address and roles: no id", async () => {
    let sent: unknown = null;
    stub.routes["GET /bff/api/v1/platform/operators"] = () => page([]);
    stub.routes["POST /bff/api/v1/platform/operators"] = async (r) => {
      sent = await r.json();
      return Response.json(operator(OTHER, { status: "invited" }), { status: 201 });
    };
    renderWithIntl(<OperatorsScreen />);
    await userEvent.click(await screen.findByRole("button", { name: to.invite }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getAllByRole("textbox")).toHaveLength(2);
    await userEvent.type(within(dialog).getByLabelText(to.inviteName), "Synthetic New");
    await userEvent.type(within(dialog).getByLabelText(to.inviteEmail), "new@ops.example.test");
    await userEvent.click(within(dialog).getByLabelText(to.roles.support_agent));
    await userEvent.click(within(dialog).getByRole("button", { name: to.inviteSend }));
    await waitFor(() =>
      expect(sent).toEqual({
        display_name: "Synthetic New",
        email: "new@ops.example.test",
        roles: ["support_agent"],
      }),
    );
  });

  it("get the set-up link again while invited; an active one a new password or lost phone", async () => {
    const calls: string[] = [];
    stub.routes["GET /bff/api/v1/platform/operators"] = () =>
      page([
        operator(OTHER),
        operator("0192f3a4-0000-7000-8000-0000000000f3", {
          status: "invited",
          display_name: "Synthetic Newcomer",
        }),
      ]);
    stub.routes[`POST /bff/api/v1/platform/operators/${OTHER}/two-step-reset`] = () => {
      calls.push("lost");
      return Response.json(
        recovery({ kind: "operator_two_step", operator_id: OTHER, tenant_id: null }),
        { status: 201 },
      );
    };
    renderWithIntl(<OperatorsScreen />);
    expect(await screen.findAllByRole("button", { name: to.sendSetUp })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: to.sendReset })).toHaveLength(1);
    const lost = screen.getAllByRole("button", { name: to.lostPhone });
    expect(lost).toHaveLength(1);
    await userEvent.click(lost[0]!);
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(to.lostPhoneNote);
    await userEvent.click(within(dialog).getByRole("button", { name: to.lostPhoneAsk }));
    await waitFor(() => expect(calls).toEqual(["lost"]));
  });
});
