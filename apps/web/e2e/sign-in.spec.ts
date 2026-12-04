import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations } from "./support/a11y-helpers";
import {
  E2E_CODE,
  E2E_ONE_TIME,
  E2E_PASSWORD,
  E2E_RECOVERY_CODE,
  LINKS,
  SIGN_IN,
} from "./support/auth-api";
import { measure, problems, settle } from "./support/responsive";
import { fillSignIn } from "./support/sign-in";

/**
 * Signing in as a school sees it (ADR-0080; FR-ACC-030..044, NFR-A11Y-001): the first sign-in with
 * a one-time password, two-step set-up, recovery codes, a forgotten password, a lock, a wrong
 * password, a link from an e-mail, "Confirm it's you" in the middle of a form, and "Your account",
 * at the office PC's 1366×768 and on a 375 px phone, with axe on every page. The canned API is
 * e2e/support/auth-api.ts (synthetic people only); the API's own rules are tested in
 * apps/api/tests/identity.
 */

const API = `http://localhost:${process.env.E2E_API_PORT ?? 8099}`;
const SIZES = [
  { name: "office PC", width: 1366, height: 768 },
  { name: "phone", width: 375, height: 812 },
] as const;

/** axe, no sideways scroll, nothing cut off, and no Content-Security-Policy complaint. */
async function check(page: Page, what: string) {
  await settle(page);
  await expectNoAxeViolations(page, what);
  expect(problems(await measure(page)), what).toEqual([]);
}

const heading = (page: Page, name: string) =>
  expect(page.getByRole("heading", { level: 1, name })).toBeVisible();

async function newPassword(page: Page, value: string) {
  await page.getByLabel("New password", { exact: true }).fill(value);
  await page.getByLabel("Type the new password again").fill(value);
}

test.describe("signing in (FR-ACC-044)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  let violations: string[] = [];
  test.beforeEach(async ({ page, request }) => {
    expect((await request.post(`${API}/__e2e/reset`)).status()).toBe(204);
    violations = [];
    page.on("console", (message) => {
      if (/Content Security Policy|Refused to/i.test(message.text()))
        violations.push(message.text());
    });
  });
  test.afterEach(() => {
    expect(violations).toEqual([]);
  });

  for (const size of SIZES) {
    test.describe(`${size.name} (${size.width} px)`, () => {
      test.use({ viewport: { width: size.width, height: size.height } });

      test("FR-ACC-035, FR-ACC-034: first sign-in with a one-time password, then two-step, then the page asked for", async ({
        page,
      }) => {
        await page.goto("/support");
        await expect(page).toHaveURL((url) => url.pathname === "/sign-in");
        await heading(page, "Sign in");
        await check(page, "sign in");
        await fillSignIn(page, SIGN_IN.newcomer, E2E_ONE_TIME);

        await heading(page, "Choose your own password");
        await check(page, "new password");
        await newPassword(page, "short");
        await page.getByRole("button", { name: "Save and continue" }).click();
        await expect(page.getByText(/This is too short. Use at least 12 characters/)).toBeVisible();
        await newPassword(page, "my own four words");
        await page.getByRole("button", { name: "Save and continue" }).click();

        await heading(page, "Set up two-step sign-in");
        await expect(page.getByRole("img", { name: /QR code/ })).toBeVisible();
        await page.getByText("Can't scan it? Type a key instead").click();
        await expect(page.getByText(/^JBSW Y3DP/)).toBeVisible();
        await check(page, "set up two-step");
        // The sixth digit sends the code by itself.
        await page.getByLabel("Type the six-digit code the app shows").fill("000000");
        await expect(page.getByText(/check that your phone sets its time/)).toBeVisible();
        await page.getByLabel("Type the six-digit code the app shows").fill(E2E_CODE);

        await heading(page, "Save your recovery codes");
        await expect(page.getByText(E2E_RECOVERY_CODE)).toBeVisible();
        await check(page, "recovery codes");
        const file = page.waitForEvent("download");
        await page.getByRole("button", { name: "Save as a file" }).click();
        expect((await file).suggestedFilename()).toBe("schoolos-recovery-codes.txt");
        const go = page.getByRole("button", { name: "Continue to SchoolOS" });
        await expect(go).toBeDisabled();
        await page.getByLabel("I have saved or printed these codes").check();
        await go.click();
        await expect(page).toHaveURL((url) => url.pathname === "/support");

        // No token, ticket or password anywhere a script can read it.
        const readable = await page.evaluate<string>(
          "JSON.stringify([document.cookie, { ...localStorage }, { ...sessionStorage }])",
        );
        expect(readable).not.toMatch(/eyJ|ticket|four words/);
      });

      test("FR-ACC-033: a code from the app, or a recovery code when the phone is lost", async ({
        page,
      }) => {
        await page.goto("/sign-in?next=%2Fsupport");
        await fillSignIn(page, SIGN_IN.twoStep);
        await heading(page, "Enter your code");
        await expect(page.getByLabel("Six-digit code from your app")).toBeFocused();
        await check(page, "two-step");
        await page.keyboard.type("111111");
        await expect(page.getByText(/That code is not right/)).toBeVisible();
        await page.getByRole("button", { name: "Use a recovery code instead" }).click();
        await page.getByLabel("Recovery code").fill(E2E_RECOVERY_CODE);
        await check(page, "recovery code");
        await page.keyboard.press("Enter");
        await expect(page).toHaveURL((url) => url.pathname === "/support");
      });

      test("FR-ACC-030, FR-ACC-031: a wrong password, and a lock that says how long", async ({
        page,
      }) => {
        await page.goto("/sign-in");
        await fillSignIn(page, SIGN_IN.plain, "not my password");
        const alert = page.getByRole("main").getByRole("alert");
        await expect(alert).toContainText("That sign-in name and password don't match.");
        await expect(page.getByLabel("Sign-in name or e-mail")).toHaveValue(SIGN_IN.plain);
        await check(page, "wrong password");
        // The password is ready to type over.
        await page.keyboard.type(E2E_PASSWORD);
        await page.keyboard.press("Enter");
        await expect(page).not.toHaveURL(/sign-in/);

        await page.context().clearCookies();
        await page.goto("/sign-in");
        await fillSignIn(page, SIGN_IN.locked);
        await expect(alert).toContainText("Try again in 9 minutes.");
        await check(page, "locked");
      });

      test("FR-ACC-037, FR-ACC-038: a forgotten password, by e-mail or at the office", async ({
        page,
      }) => {
        await page.goto("/sign-in");
        await page.getByRole("link", { name: "Forgot your password?" }).click();
        await heading(page, "Forgot your password?");
        await check(page, "forgot password");
        await page.getByLabel("Sign-in name or e-mail").fill("somebody.sshs");
        await page.getByRole("button", { name: "Send the link" }).click();
        await heading(page, "Check your e-mail");
        await expect(page.getByText(/Ask your school office for a new password/)).toBeVisible();
        await check(page, "link sent");

        await page.goto(`/set-password#token=${LINKS.reset}`);
        await heading(page, "Choose a new password");
        // The token is out of the address, and a reload still knows the link.
        expect(new URL(page.url()).hash).toBe("");
        await page.reload();
        await heading(page, "Choose a new password");
        await check(page, "reset");
        await newPassword(page, "a new four word phrase");
        await page.getByRole("button", { name: "Save password" }).click();
        await expect(page).not.toHaveURL(/set-password/);

        await page.goto(`/set-password#token=${LINKS.reset}`);
        await heading(page, "This link no longer works");
        await check(page, "dead link");
      });

      test("FR-ACC-038: an invitation shows the sign-in name; an e-mail is confirmed by a press", async ({
        page,
      }) => {
        await page.goto(`/set-password#token=${LINKS.setup}`);
        await heading(page, "Welcome to SchoolOS");
        await expect(page.getByText(SIGN_IN.long)).toBeVisible();
        await check(page, "set-up link");
        await page.goto("about:blank");
        await page.goto(`/set-password#token=${LINKS.email}`);
        await heading(page, "Confirm your e-mail");
        await check(page, "confirm e-mail");
        await page.getByRole("button", { name: "Yes, this is my e-mail" }).click();
        await heading(page, "Your e-mail is confirmed");
      });

      test("FR-ACC-036: 'Confirm it's you' in the middle of a form keeps what was typed", async ({
        page,
        request,
      }) => {
        await page.goto("/sign-in?next=%2Faccount");
        await fillSignIn(page, SIGN_IN.twoStep);
        await page.getByLabel("Six-digit code from your app").fill(E2E_CODE);
        await heading(page, "Your account");

        await page.getByRole("button", { name: "Confirm this e-mail" }).click();
        const form = page.getByRole("dialog", { name: "Confirm your e-mail" });
        await form.getByLabel("E-mail").fill("principal@home.example");
        expect((await request.post(`${API}/__e2e/auth/stale`)).status()).toBe(204);
        await form.getByRole("button", { name: "Send the link" }).click();

        const ask = page.getByRole("dialog", { name: "Confirm it's you" });
        await expect(ask).toBeVisible();
        await check(page, "confirm it's you");
        await page.keyboard.type("not my password");
        await page.keyboard.press("Enter");
        await expect(ask.getByText("That is not your password. Type it again.")).toBeVisible();
        await ask.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
        await page.keyboard.press("Enter");
        await expect(ask.getByLabel("Six-digit code from your app")).toBeFocused();
        // Escape gives up without losing the form behind it.
        await page.keyboard.press("Escape");
        await expect(ask).toBeHidden();
        await expect(form.getByLabel("E-mail")).toHaveValue("principal@home.example");
        await form.getByRole("button", { name: "Send the link" }).click();
        await ask.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
        await ask.getByLabel("Six-digit code from your app").fill(E2E_CODE);
        await expect(ask).toBeHidden();
        await expect(form).toBeHidden();
        await expect(page.getByText(/We have sent you a link/)).toBeVisible();
      });

      test("FR-ACC-039 to FR-ACC-042: 'Your account' from the sidebar", async ({ page }) => {
        await page.goto("/sign-in?next=%2Fsupport");
        await fillSignIn(page, SIGN_IN.plain);
        await expect(page).toHaveURL((url) => url.pathname === "/support");
        if (size.width < 1024) await page.getByRole("button", { name: "Menu" }).click();
        await page.getByRole("link", { name: /Your account/ }).click();
        await heading(page, "Your account");
        await expect(page.getByText("This one")).toBeVisible();
        await check(page, "your account");

        await page.getByRole("button", { name: "Change password" }).click();
        const dialog = page.getByRole("dialog", { name: "Change password" });
        await dialog.getByLabel("Your password now").fill("wrong");
        await newPassword(page, "another four word phrase");
        await check(page, "change password");
        await dialog.getByRole("button", { name: "Save password" }).click();
        await expect(dialog.getByText("That is not your password. Type it again.")).toBeVisible();
        await dialog.getByLabel("Your password now").fill(E2E_PASSWORD);
        await dialog.getByRole("button", { name: "Save password" }).click();
        await expect(page.getByText(/Your password is changed/)).toBeVisible();

        await page.getByRole("button", { name: "Turn on two-step sign-in" }).click();
        const setUp = page.getByRole("dialog", { name: "Turn on two-step sign-in" });
        await setUp.getByLabel("Six-digit code from the app").fill("246");
        await check(page, "turn on two-step");
        await setUp.getByLabel("Six-digit code from the app").fill(E2E_CODE);
        await setUp.getByLabel("I have saved or printed these codes").check();
        await setUp.getByRole("button", { name: "Done" }).click();
        await expect(page.getByText("10 codes left")).toBeVisible();

        await page.getByRole("button", { name: "Sign out everywhere" }).click();
        await page
          .getByRole("dialog", { name: "Sign out everywhere" })
          .getByRole("button", { name: "Sign out everywhere" })
          .click();
        await heading(page, "You are signed out");
        await page.getByRole("link", { name: "Sign in to the school office" }).click();
        await heading(page, "Sign in");
      });
    });
  }

  test("FR-ACC-030: signs in before the scripts arrive (plain HTML form)", async ({ browser }) => {
    const context = await browser.newContext({
      javaScriptEnabled: false,
      baseURL: test.info().project.use.baseURL ?? "",
    });
    const page = await context.newPage();
    await page.goto("/sign-in?next=%2Fsupport");
    await fillSignIn(page, SIGN_IN.twoStep, "not my password");
    await expect(page).toHaveURL(/\/sign-in\?error=invalid_credentials&next=%2Fsupport$/);
    await expect(page.getByText(/don't match/)).toBeVisible();
    await fillSignIn(page, SIGN_IN.twoStep);
    await heading(page, "Enter your code");
    await page.getByLabel("Six-digit code from your app").fill(E2E_CODE);
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page).toHaveURL((url) => url.pathname === "/support");
    await context.close();
  });

  test("FR-ACC-032: a step without its ticket, and a sign-in page when signed in", async ({
    page,
  }) => {
    for (const step of ["two-step", "set-up-two-step", "new-password"]) {
      await page.goto(`/sign-in/${step}`);
      await expect(page).toHaveURL(/\/sign-in\?error=signin_expired$/);
    }
    await page.goto("/sign-in/confirm?next=%2Fsupport");
    await expect(page).toHaveURL(/\/sign-in\?next=%2Fsupport$/);
    await fillSignIn(page, SIGN_IN.plain);
    await expect(page).toHaveURL((url) => url.pathname === "/support");
    await page.goto("/sign-in?next=%2Fsupport");
    await expect(page).toHaveURL((url) => url.pathname === "/support");
    // The whole-page "Confirm it's you" comes back too.
    await page.goto("/bff/auth/step-up?next=%2Fsupport");
    await heading(page, "Confirm it's you");
    await check(page, "confirm page");
    await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL((url) => url.pathname === "/support");
  });

  test("the operator page is its own place, and leads into the admin panel", async ({ page }) => {
    await page.goto("/platform");
    await expect(page).toHaveURL((url) => url.pathname === "/platform/sign-in");
    await heading(page, "Operator sign-in");
    await check(page, "operator sign-in");
    await fillSignIn(page, "operator-1");
    await expect(page).toHaveURL((url) => url.pathname === "/platform");
    await page.getByRole("link", { name: /Your account/ }).click();
    await heading(page, "Your account");
    await check(page, "operator account");
  });
});
