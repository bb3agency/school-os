import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { forgetSessionInfo } from "@/lib/bff/session-client";
import { intlErrors, renderWithIntl } from "@/test/render";
import { AccountScreen } from "./AccountScreen";
import type { AccountSecurity } from "./data";

/** "Your account" (FR-ACC-039..043). Synthetic people only. */

const ACCOUNT: AccountSecurity = {
  realm: "staff",
  sign_in_name: "venkata-naga-sai-lakshmi.sunrise",
  email: "lakshmi@school.example",
  email_verified: false,
  mfa_enabled: false,
  mfa_required: false,
  recovery_codes_left: 0,
  password_changed_at: "2026-09-20T04:30:00Z",
};
const CODES = Array.from({ length: 10 }, (_, i) => `code-${i}`);

let account: AccountSecurity;
let calls: { method: string; path: string; body: unknown; csrf: string | null }[];
let answers: Record<string, () => Response>;

beforeEach(() => {
  account = ACCOUNT;
  calls = [];
  answers = {};
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.open = true;
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: Request | string, init?: RequestInit) => {
      const request =
        input instanceof Request ? input : new Request(new URL(input, "http://localhost"), init);
      const url = new URL(request.url);
      const path = url.pathname.replace("/bff/auth/", "");
      if (path === "session") {
        return Response.json({ authenticated: true, kind: "staff", csrf_token: "csrf" });
      }
      const text = await request.text();
      calls.push({
        method: request.method,
        path: `${path}${url.search}`,
        body: text ? (JSON.parse(text) as unknown) : null,
        csrf: request.headers.get("x-csrf-token"),
      });
      const scripted = answers[`${request.method} ${path}`];
      if (scripted) return scripted();
      if (path === "account") return Response.json(account);
      if (path === "sessions" && request.method === "GET") {
        return Response.json({
          data: [
            place("here", "Chrome on Windows", true),
            place("phone", "Samsung Internet on Android", false),
            place("odd", null, false),
          ],
        });
      }
      return Response.json({});
    }),
  );
});

afterEach(() => {
  forgetSessionInfo();
  vi.unstubAllGlobals();
});

function place(id: string, device: string | null, current: boolean) {
  const at = "2026-12-03T04:30:00Z";
  return { id, kind: "staff", device, current, created_at: at, last_seen_at: at };
}

const called = (method: string, path: string) =>
  calls.find((call) => call.method === method && call.path.startsWith(path));

async function open(kind: "staff" | "operator" = "staff") {
  renderWithIntl(<AccountScreen kind={kind} />);
  await screen.findByRole("heading", { name: "Signing in" });
}

const click = (name: string | RegExp) =>
  userEvent.click(screen.getByRole("button", { name, hidden: false }));

describe("AccountScreen", () => {
  it("FR-ACC-039: shows how the person signs in and where, for staff and operators", async () => {
    await open("operator");
    expect(screen.getByText("venkata-naga-sai-lakshmi.sunrise")).toBeVisible();
    expect(screen.getByText("Last changed on 20/09/2026")).toBeVisible();
    expect(screen.getByText("Not confirmed")).toBeVisible();
    expect(screen.getByText("You sign in with your password only.")).toBeVisible();
    expect(await screen.findByText("Another browser")).toBeVisible();
    expect(calls.every((call) => call.path.includes("kind=operator"))).toBe(true);
    expect(intlErrors).toEqual([]);
  });

  it("FR-ACC-040: changes the password: both typed the same, and errors at their field", async () => {
    await open();
    await click("Change password");
    const now = screen.getByLabelText("Your password now");
    const fresh = screen.getByLabelText("New password");
    const repeat = screen.getByLabelText("Type the new password again");
    expect(now).toHaveAttribute("autocomplete", "current-password");
    expect(fresh).toHaveAttribute("autocomplete", "new-password");
    expect(repeat).toHaveAttribute("autocomplete", "new-password");
    await userEvent.type(now, "old words");
    await userEvent.type(fresh, "new words for me");
    await userEvent.type(repeat, "new words for you");
    await click("Save password");
    expect(await screen.findByText(/The two passwords are different/)).toBeVisible();
    expect(called("POST", "account/password")).toBeUndefined();

    answers["POST account/password"] = () =>
      Response.json(
        {
          status: 422,
          code: "invalid_credentials",
          errors: [{ field: "current_password", code: "x", message_key: "errors.wrong_password" }],
        },
        { status: 422 },
      );
    await userEvent.clear(repeat);
    await userEvent.type(repeat, "new words for me");
    await click("Save password");
    expect(await screen.findByText("That is not your password. Type it again.")).toBeVisible();

    answers = {};
    await click("Save password");
    expect(await screen.findByText(/Your password is changed/)).toBeVisible();
    const sent = calls.filter((call) => call.path.startsWith("account/password")).at(-1);
    expect(sent).toMatchObject({
      csrf: "csrf",
      body: { current_password: "old words", new_password: "new words for me" },
    });
  });

  it("FR-ACC-041: turns two-step on: the key only when asked, a code, then the codes to keep", async () => {
    answers["POST account/mfa/setup"] = () =>
      Response.json({
        secret: "JBSWY3DPEHPK3PXP",
        qr_svg: "<svg onload='x()'/>",
        otpauth_uri: "javascript:alert(1)",
      });
    answers["POST account/mfa/setup/confirm"] = () => {
      account = { ...account, mfa_enabled: true, recovery_codes_left: 10 };
      return Response.json({ recovery_codes: CODES });
    };
    await open();
    expect(called("POST", "account/mfa/setup")).toBeUndefined();
    await click("Turn on two-step sign-in");
    const picture = await screen.findByRole("img", { name: /QR code/ });
    // An image, so nothing inside the SVG can run.
    expect(picture.getAttribute("src")).toMatch(/^data:image\/svg\+xml/);
    expect(screen.getByText("JBSW Y3DP EHPK 3PXP")).toBeInTheDocument();
    // Only an authenticator address becomes a link.
    expect(screen.queryByRole("link", { name: "Open it in the app" })).toBeNull();
    await userEvent.type(screen.getByLabelText("Six-digit code from the app"), "246810");
    const codes = await screen.findByRole("list", { name: "Recovery codes" });
    expect(within(codes).getAllByRole("listitem")).toHaveLength(10);
    const done = screen.getByRole("button", { name: "Done" });
    expect(done).toBeDisabled();
    await userEvent.click(screen.getByLabelText("I have saved or printed these codes"));
    await userEvent.click(done);
    expect(await screen.findByText("10 codes left")).toBeVisible();
  });

  it("FR-ACC-041: turning off is offered only when the role allows it", async () => {
    account = { ...ACCOUNT, mfa_enabled: true, mfa_required: true, recovery_codes_left: 2 };
    await open();
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();
    expect(screen.getByText("2 codes left")).toBeVisible();
    expect(screen.getByText("Make new ones before they run out.")).toBeVisible();
  });

  it("FR-ACC-041: turns it off after saying what that means", async () => {
    account = { ...ACCOUNT, mfa_enabled: true, recovery_codes_left: 9 };
    await open();
    await click("Turn off");
    const dialog = screen.getByRole("dialog", { name: "Turn off two-step sign-in?" });
    expect(dialog).toHaveTextContent("Anyone who learns your password can then sign in as you.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(called("DELETE", "account/mfa")).toBeDefined());
  });

  it("FR-ACC-043, FR-QA5-017: sends a link to confirm an e-mail, and says when e-mail is off", async () => {
    await open();
    // FR-QA5-017: the office may have typed this address; no link was ever sent to it.
    expect(screen.queryByText(/the link we sent you/)).toBeNull();
    await click("Confirm this e-mail");
    const dialog = screen.getByRole("dialog", { name: "Confirm your e-mail" });
    const field = within(dialog).getByLabelText("E-mail");
    expect(field).toHaveValue("lakshmi@school.example");
    await userEvent.clear(field);
    await userEvent.type(field, "not an address");
    await userEvent.click(within(dialog).getByRole("button", { name: "Send the link" }));
    expect(await screen.findByText(/Enter an email address/)).toBeVisible();
    answers["POST account/email/verify"] = () =>
      Response.json({ status: 409, code: "email_disabled" }, { status: 409 });
    await userEvent.clear(field);
    await userEvent.type(field, "lakshmi@home.example");
    await userEvent.click(within(dialog).getByRole("button", { name: "Send the link" }));
    expect(await screen.findByText("E-mail is not set up here yet")).toBeVisible();
    answers = {};
    await userEvent.click(within(dialog).getByRole("button", { name: "Send the link" }));
    expect(await screen.findByText(/We have sent you a link/)).toBeVisible();
  });

  it("FR-ACC-042: signs one other place out, never this one by accident", async () => {
    await open();
    const buttons = await screen.findAllByRole("button", { name: /^Sign out (Samsung|Another)/ });
    expect(buttons).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Sign out Chrome on Windows" })).toBeNull();
    await act(async () => buttons[0]?.click());
    await waitFor(() => expect(called("DELETE", "sessions?id=phone")).toBeDefined());
  });

  it("FR-ACC-042: signs out everywhere after asking", async () => {
    await open();
    await screen.findByText("Chrome on Windows");
    await click("Sign out everywhere");
    expect(called("DELETE", "sessions")).toBeUndefined();
    const dialog = screen.getByRole("dialog", { name: "Sign out everywhere" });
    expect(dialog).toHaveTextContent("including this one");
    answers["DELETE sessions"] = () => Response.json({ redirect_to: "#signed-out" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Sign out everywhere" }));
    await waitFor(() => expect(called("DELETE", "sessions?kind=staff&all=1")).toBeDefined());
  });

  it("says what to do when it cannot be loaded", async () => {
    answers["GET account"] = () => Response.json({ status: 403 }, { status: 403 });
    renderWithIntl(<AccountScreen kind="staff" />);
    expect(await screen.findByText(/We couldn't load this/)).toBeVisible();
  });
});
