import { QueryClientProvider } from "@tanstack/react-query";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { intlErrors, renderWithIntl, messages, testQueryClient } from "@/test/render";
import { setSignInNavigateForTesting, signInProblemFromQuery } from "./client";
import { FirstPasswordForm, ForgotPasswordForm, SignInForm, TwoStepForm } from "./forms";
import { SetPassword } from "./SetPassword";
import { SignInShell } from "./SignInShell";
import { SetUpTwoStep } from "./two-step";

/** The sign-in pages (FR-ACC-030..038). Synthetic people only. */

type Answer = () => Response;
let posts: { path: string; body: Record<string, unknown> }[];
let answers: Answer[];
let navigate: ReturnType<typeof vi.fn<(url: string) => void>>;

const problem =
  (status: number, code: string, extra: object = {}): Answer =>
  () =>
    Response.json({ status, code, ...extra }, { status });
const json =
  (body: object): Answer =>
  () =>
    Response.json(body);

beforeEach(() => {
  posts = [];
  answers = [];
  navigate = vi.fn<(url: string) => void>();
  setSignInNavigateForTesting(navigate);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      posts.push({
        path: url.replace("/bff/auth/", ""),
        body: JSON.parse(String(init.body)) as Record<string, unknown>,
      });
      return (answers.shift() ?? json({ next: "/" }))();
    }),
  );
});

afterEach(() => {
  setSignInNavigateForTesting(undefined);
  vi.unstubAllGlobals();
  window.location.hash = "";
});

const name = () => screen.getByLabelText("Sign-in name or e-mail");
const password = () => screen.getByLabelText("Password");
const press = (label: string) => userEvent.click(screen.getByRole("button", { name: label }));

describe("the sign-in page (FR-ACC-030)", () => {
  it("FR-ACC-030: name and password, for password managers, and on to the next page", async () => {
    answers = [json({ next: "/sign-in/two-step" })];
    const { container } = renderWithIntl(
      <SignInShell realm="staff">
        <SignInForm realm="staff" next="/students" initial={null} />
      </SignInShell>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Sign in" })).toBeVisible();
    expect(name()).toHaveAttribute("autocomplete", "username");
    expect(password()).toHaveAttribute("autocomplete", "current-password");
    // Before the scripts arrive it is a plain post: the password is never in an address.
    const form = container.querySelector("form");
    expect(form).toHaveAttribute("method", "post");
    expect(form).toHaveAttribute("action", "/bff/auth/sign-in");
    await userEvent.type(name(), " lakshmi.sunrise ");
    await userEvent.type(password(), " spaces kept ");
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign-in/two-step"));
    expect(posts).toEqual([
      {
        path: "sign-in",
        body: {
          realm: "staff",
          next: "/students",
          identifier: "lakshmi.sunrise",
          password: " spaces kept ",
        },
      },
    ]);
    // Busy until the next page is there: no second press.
    expect(screen.getByRole("button", { name: "Working…" })).toBeDisabled();
    expect(intlErrors).toEqual([]);
  });

  it("FR-ACC-030: one message for a wrong pair; the name stays and the password is ready to retype", async () => {
    answers = [problem(401, "invalid_credentials")];
    renderWithIntl(<SignInForm realm="staff" next="/" initial={null} />);
    await userEvent.type(name(), "lakshmi.sunrise");
    await userEvent.type(password(), "wrong");
    await press("Sign in");
    expect(await screen.findByRole("alert")).toHaveTextContent("don't match");
    expect(name()).toHaveValue("lakshmi.sunrise");
    await waitFor(() => expect(password()).toHaveFocus());
    expect(navigate).not.toHaveBeenCalled();
  });

  it.each([
    [problem(429, "too_many_attempts", { retry_after_s: 540 }), "Try again in 9 minutes."],
    [problem(429, "too_many_attempts", { retry_after_s: 8 }), "Wait 8 seconds"],
    [problem(503, "busy"), "Wait a few seconds"],
    [problem(500, "anything"), "Your password is fine."],
    [
      () => {
        throw new TypeError("Failed to fetch");
      },
      "Check your internet connection",
    ],
  ] as [Answer, string][])("FR-ACC-031: says what to do %#", async (answer, text) => {
    answers = [answer];
    renderWithIntl(<SignInForm realm="staff" next="/" initial={null} />);
    await userEvent.type(name(), "lakshmi.sunrise");
    await userEvent.type(password(), "x");
    await press("Sign in");
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
  });

  it("an empty form asks for both, without a request", async () => {
    renderWithIntl(<SignInForm realm="staff" next="/" initial={null} />);
    await press("Sign in");
    expect(await screen.findAllByText("Fill in this field.")).toHaveLength(2);
    expect(posts).toEqual([]);
  });

  it("FR-ACC-031: shows only known codes and whole minutes from the address", () => {
    expect(signInProblemFromQuery("<b>hi</b>", "9")).toBeNull();
    expect(signInProblemFromQuery("too_many_attempts", "9")).toEqual({
      code: "too_many_attempts",
      retryAfterS: 540,
    });
    expect(signInProblemFromQuery("too_many_attempts", "9e9")?.retryAfterS).toBe(0);
  });

  it("the operator page looks and reads differently, and points school staff to theirs", () => {
    renderWithIntl(
      <SignInShell realm="operator">
        <SignInForm realm="operator" next="/platform" initial={null} />
      </SignInShell>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Operator sign-in" })).toBeVisible();
    expect(screen.getByText("Platform admin")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the school sign-in" })).toHaveAttribute(
      "href",
      "/sign-in",
    );
    expect(screen.getByRole("link", { name: "Forgot your password?" })).toHaveAttribute(
      "href",
      "/forgot-password?kind=operator",
    );
    expect(screen.queryByText(/Your school office makes one/)).toBeNull();
  });

  it("shows and hides the password", async () => {
    renderWithIntl(<SignInForm realm="staff" next="/" initial={null} />);
    await press("Show password");
    expect(password()).toHaveAttribute("type", "text");
    await press("Hide password");
    expect(password()).toHaveAttribute("type", "password");
  });
});

describe("the steps", () => {
  it("FR-ACC-033: a code from the app, or a recovery code", async () => {
    answers = [
      problem(401, "invalid_code", {
        errors: [{ field: "code", code: "invalid_code", message_key: "errors.invalid_code" }],
      }),
    ];
    renderWithIntl(<TwoStepForm realm="staff" initial={null} />);
    const code = screen.getByLabelText("Six-digit code from your app");
    expect(code).toHaveAttribute("autocomplete", "one-time-code");
    expect(code).toHaveAttribute("inputmode", "numeric");
    expect(code).toHaveFocus();
    // The last digit sends it: nobody has to find the button with a code that is running out.
    await userEvent.type(code, "123456");
    expect(await screen.findByText(/check that your phone sets its time/)).toBeVisible();
    expect(code).toHaveValue("");
    expect(code).toHaveFocus();
    await press("Use a recovery code instead");
    const recovery = screen.getByLabelText("Recovery code");
    expect(recovery).not.toHaveAttribute("inputmode");
    await userEvent.type(recovery, "7fk2-m9qd-x4hp{Enter}");
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/"));
    expect(posts.at(-1)).toEqual({ path: "mfa", body: { realm: "staff", code: "7fk2-m9qd-x4hp" } });
  });

  it("FR-ACC-034: one key per page, a code, then the recovery codes before going on", async () => {
    const codes = Array.from({ length: 10 }, (_, i) => `code-${i}`);
    answers = [
      json({ secret: "JBSWY3DPEHPK3PXP", qr_svg: "<svg/>", otpauth_uri: "otpauth://totp/x" }),
      json({ recovery_codes: codes, next: "/audit" }),
    ];
    renderWithIntl(<SetUpTwoStep realm="staff" />);
    expect(await screen.findByRole("img", { name: /QR code/ })).toBeVisible();
    // On the phone itself the picture cannot be scanned: the same key as a link.
    expect(screen.getByRole("link", { name: "Open it in the app" })).toHaveAttribute(
      "href",
      "otpauth://totp/x",
    );
    await userEvent.type(screen.getByLabelText("Type the six-digit code the app shows"), "246810");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Save your recovery codes" }),
    ).toBeVisible();
    expect(
      within(screen.getByRole("list", { name: "Recovery codes" })).getAllByRole("listitem"),
    ).toHaveLength(10);
    expect(navigate).not.toHaveBeenCalled();
    const go = screen.getByRole("button", { name: "Continue to SchoolOS" });
    expect(go).toBeDisabled();
    await userEvent.click(screen.getByLabelText("I have saved or printed these codes"));
    await userEvent.click(go);
    expect(navigate).toHaveBeenCalledWith("/audit");
    expect(posts.map((post) => post.path)).toEqual(["mfa/setup", "mfa/setup/confirm"]);
  });

  it("FR-ACC-035: the first password: typed twice, and the API's reason at the field", async () => {
    answers = [
      problem(422, "password_not_allowed", {
        errors: [
          { field: "new_password", code: "x", message_key: "errors.password_common_password" },
        ],
      }),
    ];
    renderWithIntl(<FirstPasswordForm realm="staff" />);
    await userEvent.type(screen.getByLabelText("New password"), "password12345");
    await userEvent.type(screen.getByLabelText("Type the new password again"), "password12345");
    await press("Save and continue");
    expect(await screen.findByText(/Many people use this password/)).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(posts[0]?.body).not.toHaveProperty("repeat");
  });
});

describe("before the scripts arrive", () => {
  it.each([
    ["a first password", <FirstPasswordForm key="first" realm="staff" />],
    ["a forgotten password", <ForgotPasswordForm key="forgot" realm="staff" />],
  ])("%s can't be sent: the page would only empty itself", (_what, form) => {
    const html = renderToString(
      <QueryClientProvider client={testQueryClient()}>
        <NextIntlClientProvider locale="en" messages={messages.englishOnly} timeZone="Asia/Kolkata">
          {form}
        </NextIntlClientProvider>
      </QueryClientProvider>,
    );
    const page = new DOMParser().parseFromString(html, "text/html");
    expect(page.querySelector('button[type="submit"]')?.hasAttribute("disabled")).toBe(true);
    renderWithIntl(form);
    expect(
      screen.getByRole("button", { name: /^(Save and continue|Send the link)$/ }),
    ).toBeEnabled();
  });
});

describe("forgotten passwords and links", () => {
  it("FR-QA5-018: the texts at a refused code name the phone's clock, used codes and whom an owner asks", () => {
    const said = messages.en.errors.field.invalid_code;
    expect(said).toContain("your phone sets its time by itself");
    expect(said).toContain("A recovery code works only once");
    for (const text of [messages.en.signIn.twoStep.lost, messages.en.signIn.forgot.noEmailBody]) {
      expect(text).toContain("An owner asks another owner, or SchoolOS support.");
    }
  });

  it("FR-ACC-037: the same answer for every name, and what to do without an e-mail", async () => {
    answers = [() => Response.json({ sent: true }, { status: 202 })];
    renderWithIntl(<ForgotPasswordForm realm="staff" />);
    expect(screen.getByText(/Ask your school office for a new password/)).toBeVisible();
    await userEvent.type(name(), "nobody.sunrise{Enter}");
    const done = await screen.findByRole("heading", { name: "Check your e-mail" });
    expect(done).toHaveFocus();
    expect(screen.getByText(/If this sign-in name has a confirmed e-mail/)).toBeVisible();
    expect(screen.getByText(/Ask your school office for a new password/)).toBeVisible();
  });

  it("FR-QA5-015: where no e-mail is ever sent, the page does not promise one", async () => {
    answers = [() => Response.json({ sent: true, email: false }, { status: 202 })];
    renderWithIntl(<ForgotPasswordForm realm="staff" />);
    await userEvent.type(name(), "lakshmi.sunrise{Enter}");
    const done = await screen.findByRole("heading", { name: "No e-mail is sent here" });
    expect(done).toHaveFocus();
    expect(screen.queryByText(/we have sent a link/)).toBeNull();
    expect(screen.queryByText(/spam folder/)).toBeNull();
    // Nobody in the office may give an owner a new password (FR-IAM-032).
    expect(screen.getByText(/Ask your school office for a new password/)).toHaveTextContent(
      "An owner asks another owner, or SchoolOS support.",
    );
  });

  it("FR-ACC-038: takes the token from the fragment, cleans the address, and sets the password", async () => {
    window.location.hash = "#token=abc.def";
    answers = [json({ purpose: "setup", realm: "staff", sign_in_name: "lakshmi.sunrise" })];
    renderWithIntl(<SetPassword />);
    expect(await screen.findByRole("heading", { name: "Welcome to SchoolOS" })).toBeVisible();
    expect(posts[0]).toEqual({ path: "links/inspect", body: { token: "abc.def" } });
    expect(window.location.hash).toBe("");
    expect(screen.getByText("lakshmi.sunrise")).toBeVisible();
    await userEvent.type(screen.getByLabelText("New password"), "four words for me");
    await userEvent.type(screen.getByLabelText("Type the new password again"), "four words for me");
    await press("Save password");
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/"));
    expect(posts[1]).toEqual({
      path: "links/redeem",
      body: { new_password: "four words for me" },
    });
  });

  it("FR-ACC-038: a used or old link says who to ask", async () => {
    window.location.hash = "#token=old";
    answers = [problem(404, "link_invalid")];
    renderWithIntl(<SetPassword />);
    expect(await screen.findByRole("heading", { name: "This link no longer works" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Ask for a new link" })).toHaveAttribute(
      "href",
      "/forgot-password",
    );
  });

  it("FR-ACC-038: a link whose end was cut off says to open all of it", async () => {
    answers = [problem(404, "link_invalid")];
    renderWithIntl(<SetPassword />);
    expect(
      await screen.findByRole("heading", { name: "This link is missing its end" }),
    ).toBeVisible();
    expect(screen.queryByRole("link", { name: "Ask for a new link" })).toBeNull();
  });

  it("FR-ACC-038: an e-mail is confirmed by a press, not by opening the page", async () => {
    window.location.hash = "#token=abc";
    answers = [
      json({ purpose: "verify_email", realm: "staff", sign_in_name: null }),
      json({ email_verified: true, next: "/sign-in" }),
    ];
    renderWithIntl(<SetPassword />);
    await screen.findByRole("heading", { name: "Confirm your e-mail" });
    expect(posts).toHaveLength(1);
    await press("Yes, this is my e-mail");
    expect(await screen.findByRole("status")).toHaveTextContent("Next time you can sign in");
    expect(navigate).not.toHaveBeenCalled();
  });
});
