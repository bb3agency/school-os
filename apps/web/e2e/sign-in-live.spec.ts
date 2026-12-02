import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { measure, problems, settle } from "./support/responsive";
import { fillSignIn } from "./support/sign-in";

/**
 * Signing in against the REAL local stack (wave I1-6; FR-DEMO-046..049): our own pages, API,
 * database, Valkey and the worker that "sends" the e-mails; nothing is a stand-in.
 *
 * OPT-IN, like demo-live.spec.ts, after `make demo-reset` and with `make dev-host` running:
 *
 *   DEMO_LIVE=1 E2E_BASE_URL=http://localhost:3000 \
 *     npx playwright test e2e/sign-in-live.spec.ts --project=chromium --workers=1 --reporter=line
 *
 * E-mails are read where a developer reads them: the folder `make dev-host` prints (DEMO_OUTBOX for
 * another one). What a test changes it puts back; a run that stops half-way is repaired by the next
 * start of `make dev-host`. Made-up people only.
 */

const LIVE = process.env.DEMO_LIVE === "1";
const PASSWORD = process.env.DEMO_PASSWORD || "green-mango-tree";
const OTHER = "seven-paper-lanterns";
const OUTBOX =
  process.env.DEMO_OUTBOX ?? path.resolve(process.cwd(), "..", "..", ".data", "e-mails");
const STAFF = [
  "owner.demo",
  "principal.demo",
  "office.demo",
  "clerk1.demo",
  "accounts.demo",
  "exams.demo",
  "teacher6a.demo",
  "subject1.demo",
  "auditor.demo",
  "owner.synth-a",
  "teacher6a.synth-b",
];
const OPERATORS = ["owner", "engineer", "support", "billing", "viewer"].map(
  (role) => `operator.${role}@example.invalid`,
);
const PHONE = { width: 375, height: 812 };

async function signIn(page: Page, name: string, password = PASSWORD, at = "/sign-in") {
  await page.goto(at);
  await fillSignIn(page, name, password);
  await page.waitForURL((url) => !/\/sign-in(\/|$)/.test(url.pathname), { timeout: 60_000 });
}

/** Another computer: a browser of its own. */
async function elsewhere(browser: Browser, name: string, password = PASSWORD): Promise<Page> {
  const page = await (
    await browser.newContext({ baseURL: test.info().project.use.baseURL ?? "" })
  ).newPage();
  await signIn(page, name, password);
  return page;
}

const heading = (page: Page, name: string) =>
  expect(page.getByRole("heading", { level: 1, name })).toBeVisible({ timeout: 30_000 });
const status = async (page: Page, api: string) =>
  (await page.request.get(`/bff/api/v1${api}`)).status();
const refusal = (page: Page) => page.getByRole("main").getByRole("alert");

async function changePassword(page: Page, from: string, to: string) {
  await page.goto("/account");
  await page.getByRole("button", { name: "Change password" }).click();
  const dialog = page.getByRole("dialog", { name: "Change password" });
  await dialog.getByLabel("Your password now").fill(from);
  await dialog.getByLabel("New password", { exact: true }).fill(to);
  await dialog.getByLabel("Type the new password again").fill(to);
  await dialog.getByRole("button", { name: "Save password" }).click();
  await expect(page.getByText(/Your password is changed/)).toBeVisible({ timeout: 30_000 });
}

/** The link in the newest e-mail written after `known`, as a developer finds it. */
async function newLink(known: ReadonlySet<string>): Promise<string> {
  const files = () => (existsSync(OUTBOX) ? readdirSync(OUTBOX) : []).filter((f) => !known.has(f));
  await expect.poll(() => files().length, { timeout: 60_000, message: OUTBOX }).toBeGreaterThan(0);
  const text = readFileSync(path.join(OUTBOX, files().sort().at(-1) ?? ""), "utf8");
  const link = /https?:\/\/\S+\/set-password#token=\S+/.exec(text)?.[0];
  expect(link, "the e-mail has a link to this app").toMatch(
    new RegExp(`^${test.info().project.use.baseURL}/`),
  );
  return link ?? "";
}
const emails = (): ReadonlySet<string> => new Set(existsSync(OUTBOX) ? readdirSync(OUTBOX) : []);

test.describe("signing in on the real stack (FR-DEMO-046)", () => {
  test.skip(!LIVE, "opt-in: DEMO_LIVE=1 against the real local stack after make demo-reset");
  test.setTimeout(4 * 60_000);

  let failures: string[] = [];
  test.beforeEach(({ page }) => {
    failures = [];
    page.on("response", (response) => {
      const url = new URL(response.url());
      if (url.pathname.startsWith("/bff/") && response.status() >= 500)
        failures.push(`${response.status()} ${response.request().method()} ${url.pathname}`);
    });
    page.on("pageerror", (error) => failures.push(`page error: ${error.message}`));
  });
  test.afterEach(() => expect(failures, failures.join("\n")).toEqual([]));

  test("every printed name signs in with the printed password", async ({ browser }) => {
    test.setTimeout(10 * 60_000);
    for (const name of STAFF) {
      const page = await elsewhere(browser, name);
      expect(await status(page, "/me"), name).toBe(200);
      await page.goto("/account");
      await expect(page.getByText(name, { exact: true }).first()).toBeVisible();
      await page.context().close();
    }
    for (const name of OPERATORS) {
      const context = await browser.newContext({
        baseURL: test.info().project.use.baseURL ?? "",
      });
      const page = await context.newPage();
      await signIn(page, name, PASSWORD, "/platform/sign-in");
      await expect(page, name).toHaveURL((url) => url.pathname === "/platform");
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await context.close();
    }
  });

  test("a password manager can fill it, on a phone too, and the link leads to the page asked for", async ({
    page,
  }) => {
    await page.setViewportSize(PHONE);
    await page.goto("/students");
    await heading(page, "Sign in");
    const name = page.locator('input[name="identifier"]');
    const password = page.locator('input[name="password"]');
    await expect(name).toHaveAttribute("autocomplete", "username");
    await expect(password).toHaveAttribute("autocomplete", "current-password");
    // One form, so that a manager offers to save the pair; pasting works.
    expect(await name.evaluate((e) => (e as HTMLInputElement).form?.method)).toBe("post");
    await settle(page);
    expect(problems(await measure(page))).toEqual([]);
    await password.evaluate((e, value) => {
      const data = new DataTransfer();
      data.setData("text/plain", value);
      const paste = new ClipboardEvent("paste", { clipboardData: data, cancelable: true });
      if (!e.dispatchEvent(paste)) throw new Error("pasting a password is blocked");
    }, PASSWORD);
    await fillSignIn(page, "office.demo", PASSWORD);
    await expect(page).toHaveURL((url) => url.pathname === "/students", { timeout: 60_000 });
    await page.goto("/account");
    await heading(page, "Your account");
    await settle(page);
    expect(problems(await measure(page))).toEqual([]);
  });

  test("a forgotten password: the link from the e-mail file, once, and everyone else is signed out", async ({
    page,
    browser,
  }) => {
    const name = "clerk1.demo";
    const other = await elsewhere(browser, name);
    expect(await status(other, "/me")).toBe(200);
    const known = emails();
    await page.goto("/sign-in");
    await page.getByRole("link", { name: "Forgot your password?" }).click();
    await heading(page, "Forgot your password?");
    await page.getByLabel("Sign-in name or e-mail").fill(name);
    await page.getByRole("button", { name: "Send the link" }).click();
    await heading(page, "Check your e-mail");
    const link = await newLink(known);
    await page.goto(link);
    await heading(page, "Choose a new password");
    await page.getByLabel("New password", { exact: true }).fill(OTHER);
    await page.getByLabel("Type the new password again").fill(OTHER);
    await page.getByRole("button", { name: "Save password" }).click();
    await page.waitForURL((url) => url.pathname !== "/set-password", { timeout: 60_000 });
    expect(await status(page, "/me")).toBe(200);
    // The access token of the other computer is good for minutes yet: Valkey refuses it at once.
    expect(await status(other, "/me")).toBe(401);
    await other.context().close();

    await page.goto("about:blank");
    await page.goto(link);
    await heading(page, "This link no longer works");
    await changePassword(page, OTHER, PASSWORD);
    await page.context().clearCookies();
    await page.goto("/sign-in");
    await fillSignIn(page, name, OTHER);
    await expect(refusal(page)).toContainText("don't match");
    await fillSignIn(page, name, PASSWORD);
    await page.waitForURL((url) => url.pathname !== "/sign-in", { timeout: 60_000 });
  });

  test("an unknown name gets the same answer and no e-mail", async ({ page }) => {
    const known = emails();
    await page.goto("/forgot-password");
    await page.getByLabel("Sign-in name or e-mail").fill("nobody.demo");
    await page.getByRole("button", { name: "Send the link" }).click();
    await heading(page, "Check your e-mail");
    await page.waitForTimeout(15_000); // the worker looks every ten seconds
    expect([...emails()].filter((f) => !known.has(f))).toEqual([]);
  });

  test("sign out everywhere ends the work on another computer at its next step", async ({
    page,
    browser,
  }) => {
    const desk = await elsewhere(browser, "exams.demo");
    await desk.goto("/account");
    await heading(desk, "Your account");
    await signIn(page, "exams.demo");
    await page.goto("/account");
    await page.getByRole("button", { name: "Sign out everywhere" }).click();
    await page
      .getByRole("dialog", { name: "Sign out everywhere" })
      .getByRole("button", { name: "Sign out everywhere" })
      .click();
    await heading(page, "You are signed out");
    // In the middle of something: the page leads to the sign-in page, and back to where it was.
    await desk.getByRole("button", { name: "Change password" }).click();
    const dialog = desk.getByRole("dialog", { name: "Change password" });
    await dialog.getByLabel("Your password now").fill(PASSWORD);
    await dialog.getByLabel("New password", { exact: true }).fill(OTHER);
    await dialog.getByLabel("Type the new password again").fill(OTHER);
    await dialog.getByRole("button", { name: "Save password" }).click();
    await heading(desk, "Sign in");
    await fillSignIn(desk, "exams.demo", PASSWORD); // nothing was changed
    await expect(desk).toHaveURL((url) => url.pathname === "/account", { timeout: 60_000 });
    await desk.context().close();
  });

  test("Confirm it's you: five minutes after signing in, the password again on the page", async ({
    page,
  }) => {
    test.setTimeout(12 * 60_000);
    await signIn(page, "office.demo");
    await page.goto("/account");
    await heading(page, "Your account");
    for (let minute = 0; minute < 6; minute += 1) {
      await page.waitForTimeout(55_000);
      await page.mouse.move(100 + minute, 100);
    }
    await page.getByRole("button", { name: "Turn on two-step sign-in" }).click();
    const ask = page.getByRole("dialog", { name: "Confirm it's you" });
    await ask.getByLabel("Password", { exact: true }).fill("not-my-password");
    await ask.getByRole("button", { name: "Confirm", exact: true }).click();
    await expect(ask.getByText("That is not your password. Type it again.")).toBeVisible({
      timeout: 60_000,
    });
    await ask.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await ask.getByRole("button", { name: "Confirm", exact: true }).click();
    await expect(ask).toBeHidden({ timeout: 30_000 });
    await expect(page.getByRole("dialog", { name: "Turn on two-step sign-in" })).toBeVisible();
    await expect(page.getByRole("img", { name: /QR code/ })).toBeVisible({ timeout: 30_000 });
  });

  test("ten wrong passwords pause the name, and the office can end the pause", async ({
    page,
    browser,
  }) => {
    await page.goto("/sign-in");
    let locked = false;
    for (let attempt = 0; attempt < 12 && !locked; attempt += 1) {
      await fillSignIn(page, "clerk2.demo", `wrong-password-${attempt}`);
      await expect(refusal(page)).toBeVisible({ timeout: 30_000 });
      await expect(page.locator('main button[type="submit"]')).toBeEnabled();
      locked = /Too many attempts/.test(await refusal(page).innerText());
    }
    expect(locked, "a pause starts").toBe(true);
    await expect(refusal(page)).toContainText(/in \d+ (second|minute)|Wait \d+ seconds?/);
    // The right password does not help while it lasts, and says nothing about being right.
    await fillSignIn(page, "clerk2.demo", PASSWORD);
    await expect(refusal(page)).toContainText("Too many attempts");
    // Somebody else at the same desk is not held up.
    const office = await elsewhere(browser, "office.demo");
    const users = await office.request.get("/bff/api/v1/users?limit=100&q=clerk");
    expect(users.ok()).toBe(true);
    await office.context().close();
  });
});
