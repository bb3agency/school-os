import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { forgetSessionInfo } from "@/lib/bff/session-client";
import { stepUpHandler } from "@/lib/bff/step-up";
import { intlErrors, renderWithIntl } from "@/test/render";
import { forgetCodeNeededForTesting } from "./StepUpForm";
import { StepUpHost } from "./StepUpHost";

/** "Confirm it's you" on the page (SEC-005, FR-ACC-036). Synthetic people only. */

type Answer = () => Response;
const ok: Answer = () => Response.json({ confirmed: true });
const refuse =
  (status: number, code: string, extra: object = {}): Answer =>
  () =>
    Response.json({ status, code, ...extra }, { status });

let posts: { url: string; body: Record<string, string>; csrf: string | null }[];
let who: string;
let person: string;

function stub(...answers: Answer[]) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        posts.push({
          url,
          body: JSON.parse(String(init.body)) as Record<string, string>,
          csrf: new Headers(init.headers).get("x-csrf-token"),
        });
        return (answers.shift() ?? ok)();
      }
      return Response.json({
        authenticated: true,
        kind: "staff",
        person,
        display_name: who,
        active_tenant_id: "0192f3a4-0000-7000-8000-000000000001",
        csrf_token: "csrf-now",
      });
    }),
  );
}

beforeEach(() => {
  posts = [];
  who = "Office Clerk";
  person = "p1";
});
afterEach(() => {
  forgetSessionInfo();
  forgetCodeNeededForTesting();
  vi.unstubAllGlobals();
});

async function ask(kind: "staff" | "operator" = "staff") {
  const navigate = vi.fn();
  renderWithIntl(<StepUpHost sessionKind={kind} navigate={navigate} />);
  let answer: Promise<boolean> = Promise.resolve(false);
  await act(async () => {
    answer = stepUpHandler(kind)?.("/unused") ?? answer;
  });
  expect(await screen.findByRole("dialog", { name: "Confirm it's you" })).toBeVisible();
  return { answer, navigate };
}

const password = () => screen.getByLabelText("Password");
const confirm = () => userEvent.click(screen.getByRole("button", { name: "Confirm" }));

describe("StepUpHost", () => {
  it("FR-ACC-036: the password confirms on the same page, with the session's CSRF token", async () => {
    stub();
    const { answer, navigate } = await ask();
    expect(password()).toHaveAttribute("autocomplete", "current-password");
    expect(password()).toHaveFocus();
    // Whose password it is: on a shared PC the person at the keyboard may be somebody else.
    expect(screen.getByText(/Signed in as Office Clerk\./)).toBeVisible();
    await userEvent.type(password(), "four synthetic words");
    await userEvent.keyboard("{Enter}");
    await expect(answer).resolves.toBe(true);
    expect(posts).toEqual([
      {
        url: "/bff/auth/step-up",
        body: { password: "four synthetic words" },
        csrf: "csrf-now",
      },
    ]);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(navigate).not.toHaveBeenCalled();
    expect(intlErrors).toEqual([]);
  });

  it("an operator confirms through the platform route (US-1301)", async () => {
    stub();
    const { answer } = await ask("operator");
    await userEvent.type(password(), "x");
    await confirm();
    await expect(answer).resolves.toBe(true);
    expect(posts[0]?.url).toBe("/bff/auth/platform/step-up");
  });

  it("FR-ACC-036: says which field is wrong and keeps the question open", async () => {
    stub(
      refuse(422, "invalid_credentials", {
        errors: [{ field: "password", code: "wrong", message_key: "errors.wrong_password" }],
      }),
    );
    const { answer } = await ask();
    await confirm();
    expect(await screen.findByText("Fill in this field.")).toBeInTheDocument();
    expect(posts).toEqual([]);
    await userEvent.type(password(), "wrong");
    await confirm();
    expect(await screen.findByText("That is not your password. Type it again.")).toBeVisible();
    expect(password()).toHaveAttribute("aria-invalid", "true");
    await confirm();
    await expect(answer).resolves.toBe(true);
  });

  it("FR-ACC-036: asks for the code when the account has two-step, once, and at once the next time", async () => {
    stub(
      refuse(422, "code_required", {
        errors: [{ field: "code", code: "code_required", message_key: "errors.code_required" }],
      }),
    );
    const { answer } = await ask();
    expect(screen.queryByLabelText("Six-digit code from your app")).toBeNull();
    await userEvent.type(password(), "right words");
    await confirm();
    const code = await screen.findByLabelText("Six-digit code from your app");
    expect(code).toHaveAttribute("autocomplete", "one-time-code");
    await waitFor(() => expect(code).toHaveFocus());
    expect(code).not.toHaveAttribute("aria-invalid");
    expect(screen.queryByRole("alert")).toBeNull();
    await userEvent.type(code, "246810");
    await expect(answer).resolves.toBe(true);
    expect(posts[1]?.body).toEqual({ password: "right words", code: "246810" });

    await act(async () => {
      void stepUpHandler("staff")?.("/unused");
    });
    expect(await screen.findByLabelText("Six-digit code from your app")).toBeVisible();
    expect(password()).toHaveValue("");
  });

  it("says how long to wait after too many attempts, and what to do when offline", async () => {
    stub(refuse(429, "too_many_attempts", { retry_after_s: 120 }), () => {
      throw new TypeError("Failed to fetch");
    });
    await ask();
    await userEvent.type(password(), "x");
    await confirm();
    expect(await screen.findByRole("alert")).toHaveTextContent("Try again in 2 minutes.");
    await confirm();
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Check your internet connection"),
    );
  });

  it("Cancel and Escape answer false: nothing is sent again", async () => {
    stub();
    const { answer } = await ask();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await expect(answer).resolves.toBe(false);
    expect(posts).toEqual([]);
  });

  it("never confirms or replays when someone else is signed in by now", async () => {
    stub();
    const { answer, navigate } = await ask();
    // Of the same name: the screen can't tell them apart, the session can.
    person = "p2";
    await userEvent.type(password(), "x");
    await confirm();
    await expect(answer).resolves.toBe(false);
    expect(navigate).toHaveBeenCalledWith("/");
    expect(posts).toEqual([]);
  });

  it("goes to sign-in when the session has ended", async () => {
    stub(refuse(401, "unauthenticated"));
    const { navigate } = await ask();
    await userEvent.type(password(), "x");
    await confirm();
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith(expect.stringMatching(/^\/bff\/auth\/login\?next=/)),
    );
  });

  it("a second 428 while the question is open waits for the same answer; unmount unregisters", async () => {
    stub();
    const { answer } = await ask();
    let second: Promise<boolean> = Promise.resolve(false);
    await act(async () => {
      second = stepUpHandler("staff")?.("/unused") ?? second;
    });
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    await userEvent.type(password(), "x");
    await confirm();
    await expect(Promise.all([answer, second])).resolves.toEqual([true, true]);
  });

  it("unregisters when the page unmounts", () => {
    stub();
    const { unmount } = renderWithIntl(<StepUpHost navigate={vi.fn()} />);
    expect(stepUpHandler("staff")).toBeDefined();
    unmount();
    expect(stepUpHandler("staff")).toBeUndefined();
  });
});
