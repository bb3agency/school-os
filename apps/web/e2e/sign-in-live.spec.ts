import { createHmac } from "node:crypto";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Browser, type Page } from "@playwright/test";
import {
  confirmItsYou,
  confirmQuestion,
  firstSignIn,
  ownPassword,
  PASSWORD,
  readSlip,
  signIn,
  type Slip,
} from "./support/live";
import { measure, problems, settle } from "./support/responsive";
import { fillSignIn } from "./support/sign-in";

/**
 * Signing in against the REAL local stack (wave I1-6; FR-DEMO-051): our own pages, API,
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
/** A control that is not there fails its step, not the whole test after many minutes. */
test.use({ actionTimeout: 90_000 });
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

async function personId(page: Page, name: string): Promise<string> {
  let cursor = "";
  for (let pages = 0; pages < 10; pages += 1) {
    const response = await page.request.get(`/bff/api/v1/users?limit=100${cursor}`);
    expect(response.ok(), `GET /users -> ${response.status()}`).toBe(true);
    const body = (await response.json()) as {
      data: { id: string; sign_in_name: string | null }[];
      next_cursor: string | null;
    };
    const found = body.data.find((person) => person.sign_in_name === name);
    if (found) return found.id;
    if (!body.next_cursor) break;
    cursor = `&cursor=${encodeURIComponent(body.next_cursor)}`;
  }
  throw new Error(`nobody signs in as ${name}`);
}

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

test.describe("signing in on the real stack (FR-DEMO-051)", () => {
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
    // Somebody else at the same desk is not held up, and the office ends the pause.
    const office = await elsewhere(browser, "office.demo");
    const clerk = await personId(office, "clerk2.demo");
    await office.goto(`/settings/users/${clerk}`);
    await office.getByRole("button", { name: "End the wait" }).click();
    const dialog = office.getByRole("dialog", { name: /^End the wait for / });
    await dialog.getByRole("button", { name: "End the wait" }).click();
    // The first pauses are seconds long: it may be over before the office gets here.
    const ended = office.getByText(/^(The wait has ended|There was no wait)$/);
    await confirmIfAsked(office, ended);
    await expect(ended).toBeVisible({ timeout: 30_000 });
    await office.context().close();
    await fillSignIn(page, "clerk2.demo", PASSWORD);
    await page.waitForURL((url) => url.pathname !== "/sign-in", { timeout: 60_000 });
  });
});

/* ------------------------------------------------------------------------------------------
 * A person the school adds (FR-ACC-060..069), from the slip to the lost phone. Every run adds its
 * own people to the demo school, named with the run's letters; `make demo-reset` removes them.
 * ---------------------------------------------------------------------------------------- */

const RUN = String(Date.now() % 1_000_000).replace(/\d/g, (d) =>
  String.fromCharCode(65 + Number(d)),
);

/** "Confirm it's you" when it is asked (the sign-in is older than five minutes). */
async function confirmIfAsked(page: Page, done: ReturnType<Page["locator"]>) {
  const ask = confirmQuestion(page);
  await expect(done.or(ask).first()).toBeVisible({ timeout: 60_000 });
  if (await ask.isVisible()) await confirmItsYou(page);
}

async function addPerson(page: Page, fullName: string, role: string): Promise<Slip> {
  await page.goto("/settings/users/new");
  await page.getByLabel("Full name").fill(fullName);
  await page.getByRole("checkbox", { name: new RegExp(`^${role}`) }).check();
  await expect(page.getByText("Type the name first")).toBeHidden({ timeout: 30_000 });
  await page.getByRole("button", { name: "Add this person" }).click();
  await confirmIfAsked(page, page.getByText(`${fullName} has been added`));
  return await readSlip(page);
}

/** What an authenticator app shows (RFC 6238): HMAC-SHA-1, 30 seconds, six digits. */
function totp(secret: string, step: number): string {
  const bits = [...secret.replace(/\s/g, "")]
    .map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0"))
    .join("");
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const mac = createHmac("sha1", key).update(counter).digest();
  const at = (mac.at(-1) ?? 0) & 15;
  return String((mac.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

/** The phone: each code works once, so the next one waits for the app to show it. */
class Phone {
  private last = 0;
  constructor(private readonly secret: string) {}
  async code(page: Page): Promise<string> {
    const now = () => Math.floor(Date.now() / 30_000);
    while (now() <= this.last) await page.waitForTimeout(1_000);
    this.last = now();
    return totp(this.secret, this.last);
  }
}

async function readKey(page: Page): Promise<string> {
  await page.getByText("Can't scan it? Type a key instead").click();
  const key = page.getByText(/^([A-Z2-7]{4}\s?)+$/);
  await expect(key).toBeVisible();
  return await key.innerText();
}

test.describe("people the school adds (FR-DEMO-051)", () => {
  test.skip(!LIVE, "opt-in: DEMO_LIVE=1 against the real local stack after make demo-reset");
  test.setTimeout(6 * 60_000);

  test("a slip, a password of their own, and the office helps when it is forgotten", async ({
    page,
    browser,
  }) => {
    const fullName = `Qsign ${RUN} Synthetic`;
    const office = await elsewhere(browser, "office.demo");
    const slip = await addPerson(office, fullName, "Office staff");
    await firstSignIn(page, slip, "short");
    await expect(page.getByText(/This is too short/)).toBeVisible();
    await ownPassword(page, OTHER);
    await page.waitForURL((url) => !url.pathname.startsWith("/sign-in"), { timeout: 60_000 });
    expect(await status(page, "/me")).toBe(200);

    // The slip is used up.
    const stranger = await (
      await browser.newContext({ baseURL: test.info().project.use.baseURL ?? "" })
    ).newPage();
    await stranger.goto("/sign-in");
    await fillSignIn(stranger, slip.name, slip.password);
    await expect(refusal(stranger)).toContainText("don't match", { timeout: 30_000 });

    // Forgotten: the office gives a new slip, and what was open is closed at once.
    await office.goto("/settings/users");
    await office.getByRole("link", { name: fullName }).first().click();
    await office.getByRole("button", { name: "New password" }).click();
    const dialog = office.getByRole("dialog", { name: /new password\?$/ });
    await dialog.getByRole("button", { name: "New password" }).click();
    await confirmIfAsked(office, office.getByText(`New one-time password for ${fullName}`));
    const second = await readSlip(office);
    expect(second.name).toBe(slip.name);
    expect(second.password).not.toBe(slip.password);
    expect(await status(page, "/me")).toBe(401);
    await page.context().clearCookies();
    await firstSignIn(page, second, "another-velvet-tractor");
    await page.waitForURL((url) => !url.pathname.startsWith("/sign-in"), { timeout: 60_000 });
    await stranger.context().close();
    await office.context().close();
  });
});

/* ------------------------------------------------------------------------------------------
 * Two-step sign-in, with the codes an authenticator app would show. It needs a stack that asks for
 * them: SOS_AUTH_LOCAL_MFA=required in .env, restart `make dev-host`, then DEMO_MFA=required here.
 * Run it again only after another restart: the owner below has a phone nobody knows afterwards.
 * ---------------------------------------------------------------------------------------- */

const OWNER = "owner.synth-c"; // the demo school's own people stay as they are

/** On "Set up two-step sign-in": scan (read the key), type the code, keep the recovery codes. */
async function setUpPhone(page: Page): Promise<{ phone: Phone; recovery: string[] }> {
  await heading(page, "Set up two-step sign-in");
  const phone = new Phone(await readKey(page));
  await page.getByLabel("Type the six-digit code the app shows").fill(await phone.code(page));
  await heading(page, "Save your recovery codes");
  const items = page.getByRole("main").getByRole("listitem");
  await expect(items).toHaveCount(10);
  const recovery = (await items.allInnerTexts()).map((text) => text.trim());
  await page.getByLabel("I have saved or printed these codes").check();
  await page.getByRole("button", { name: "Continue to SchoolOS" }).click();
  await page.waitForURL((url) => !/\/sign-in(\/|$)/.test(url.pathname), { timeout: 60_000 });
  return { phone, recovery };
}

test.describe.serial("two-step sign-in on the real stack (FR-DEMO-051)", () => {
  test.skip(
    !LIVE || process.env.DEMO_MFA !== "required",
    "opt-in: a stack with SOS_AUTH_LOCAL_MFA=required, DEMO_LIVE=1 and DEMO_MFA=required",
  );
  test.setTimeout(10 * 60_000);
  let ownerPhone: Phone;

  test("set up, a wrong code, a code, a recovery code, a new phone", async ({ page }) => {
    await page.goto("/sign-in");
    await fillSignIn(page, OWNER, PASSWORD);
    const { phone, recovery } = await setUpPhone(page);

    const again = async () => {
      await page.context().clearCookies();
      await page.goto("/sign-in?next=%2Faccount");
      await fillSignIn(page, OWNER, PASSWORD);
      await heading(page, "Enter your code");
    };
    const code = page.getByLabel("Six-digit code from your app");
    await again();
    await code.fill("000000");
    await expect(page.getByText(/That code is not right/)).toBeVisible({ timeout: 60_000 });
    await code.fill(await phone.code(page));
    await heading(page, "Your account");
    await expect(page.getByText("10 codes left")).toBeVisible();

    await again();
    await expect(async () => {
      // `next dev` may still be loading the scripts this button needs.
      await page.getByRole("button", { name: "Use a recovery code instead" }).click();
      await expect(page.getByLabel("Recovery code")).toBeVisible({ timeout: 2_000 });
    }).toPass({ timeout: 60_000 });
    await page.getByLabel("Recovery code").fill(recovery[0] ?? "");
    await page.keyboard.press("Enter");
    await heading(page, "Your account");
    await expect(page.getByText("9 codes left")).toBeVisible();

    await page.getByRole("button", { name: "Use a new phone" }).click();
    const dialog = page.getByRole("dialog", { name: "Use a new phone" });
    await expect(dialog).toBeVisible({ timeout: 60_000 });
    ownerPhone = new Phone(await readKey(page));
    await dialog.getByLabel("Six-digit code from the app").fill(await ownerPhone.code(page));
    await dialog.getByLabel("I have saved or printed these codes").check({ timeout: 60_000 });
    await dialog.getByRole("button", { name: "Done" }).click();
    await again();
    await code.fill(await phone.code(page)); // the old one
    await expect(page.getByText(/That code is not right/)).toBeVisible({ timeout: 60_000 });
    await code.fill(await ownerPhone.code(page));
    await heading(page, "Your account");
  });

  test("an operator sets up a phone too", async ({ page }) => {
    await page.goto("/platform/sign-in");
    await fillSignIn(page, "operator.viewer@example.invalid", PASSWORD);
    await setUpPhone(page);
    await expect(page).toHaveURL((url) => url.pathname === "/platform");
  });

  test("a lost phone: the owner takes it off, and the next sign-in sets up another", async ({
    page,
    browser,
  }) => {
    const fullName = `Qphone ${RUN} Synthetic`;
    const owner = await (
      await browser.newContext({ baseURL: test.info().project.use.baseURL ?? "" })
    ).newPage();
    await owner.goto("/sign-in");
    await fillSignIn(owner, OWNER, PASSWORD);
    await owner.getByLabel("Six-digit code from your app").fill(await ownerPhone.code(owner));
    await owner.waitForURL((url) => !/\/sign-in(\/|$)/.test(url.pathname), { timeout: 60_000 });
    const slip = await addPerson(owner, fullName, "Office admin");
    await firstSignIn(page, slip, OTHER);
    await setUpPhone(page);
    expect(await status(page, "/me")).toBe(200);

    await owner.goto("/settings/users");
    await owner.getByRole("link", { name: fullName }).first().click();
    await owner.getByRole("button", { name: "Take the phone off" }).click();
    const dialog = owner.getByRole("dialog", { name: /Take the phone off/ });
    await dialog.getByRole("button", { name: "Take the phone off" }).click();
    const ask = confirmQuestion(owner);
    const done = owner.getByText(`The old phone no longer works for ${fullName}`);
    await expect(done.or(ask).first()).toBeVisible({ timeout: 60_000 });
    if (await ask.isVisible()) {
      await ask.getByLabel("Password", { exact: true }).fill(PASSWORD);
      await ask.getByRole("button", { name: "Confirm", exact: true }).click();
      await ask.getByLabel("Six-digit code from your app").fill(await ownerPhone.code(owner));
    }
    await expect(done).toBeVisible({ timeout: 60_000 });
    expect(await status(page, "/me")).toBe(401);
    await page.context().clearCookies();
    await page.goto("/sign-in");
    await fillSignIn(page, slip.name, OTHER);
    await heading(page, "Set up two-step sign-in");
    await owner.context().close();
  });
});

/* ------------------------------------------------------------------------------------------
 * SchoolOS's own people (FR-ACC-081..093): support opens a school with its approval, and two
 * owners of SchoolOS help a school's owner who is locked out.
 * ---------------------------------------------------------------------------------------- */

async function asOperator(browser: Browser, name: string): Promise<Page> {
  const page = await (
    await browser.newContext({ baseURL: test.info().project.use.baseURL ?? "" })
  ).newPage();
  await signIn(page, name, PASSWORD, "/platform/sign-in");
  return page;
}

test.describe("SchoolOS's own people on the real stack (FR-DEMO-051)", () => {
  test.skip(!LIVE, "opt-in: DEMO_LIVE=1 against the real local stack after make demo-reset");
  test.setTimeout(8 * 60_000);

  test("support opens the school after its approval, read only, until the school ends it", async ({
    page,
    browser,
  }) => {
    const support = await asOperator(browser, "operator.support@example.invalid");
    await support.goto("/platform/break-glass");
    await support.getByRole("button", { name: "Request access" }).click();
    const ask = support.getByRole("dialog", { name: "Request temporary access" });
    const school = ask.getByLabel("School", { exact: true });
    const demo = school.locator("option").filter({ hasText: /\((demo-g\d+-a|synth-a)\)/ });
    await expect(demo.first()).toBeAttached({ timeout: 30_000 });
    const options = await demo.evaluateAll((all) =>
      all.map((o) => ({ value: o.getAttribute("value") ?? "", text: o.textContent ?? "" })),
    );
    const chosen = options.find((o) => o.text.includes("(demo-")) ?? options[0];
    await school.selectOption(chosen?.value ?? "");
    const reason = `Live walk ${RUN}: the office asked why a finding stays open.`;
    await ask.getByLabel("Reason", { exact: true }).fill(reason);
    await ask.getByRole("button", { name: "Request access" }).click();
    await expect(ask).toBeHidden({ timeout: 60_000 });

    await signIn(page, chosen?.text.includes("(demo-") ? "principal.demo" : "principal.synth-a");
    await page.goto("/break-glass");
    await page
      .getByRole("link", { name: /^Decide/ })
      .first()
      .click({ timeout: 90_000 });
    await expect(page.getByText(reason)).toBeVisible({ timeout: 30_000 });
    await page.getByRole("main").getByRole("button", { name: "Approve" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
    const end = page.getByRole("main").getByRole("button", { name: /^End/ }).first();
    await confirmIfAsked(page, end);

    const row = support.getByRole("row").filter({ hasText: reason });
    const link = row.getByRole("link", { name: "Open the school" });
    await expect(async () => {
      await support.goto("/platform/break-glass");
      await expect(link).toBeVisible({ timeout: 10_000 });
    }).toPass({ timeout: 120_000 });
    await link.click();
    const banner = support.getByText("SchoolOS support access (read only)");
    await confirmIfAsked(support, banner);
    await expect(banner).toBeVisible({ timeout: 90_000 });
    expect(await status(support, "/students?limit=1")).toBe(200);
    expect(await status(support, "/users?limit=1")).toBe(403);

    await end.click();
    const ending = page.getByRole("dialog");
    await ending.getByRole("button", { name: /^End/ }).click();
    await expect(ending).toBeHidden({ timeout: 60_000 });
    await expect
      .poll(() => status(support, "/students?limit=1"), { timeout: 90_000 })
      .toBeGreaterThanOrEqual(401);
    await support.context().close();
  });

  test("two owners of SchoolOS give a locked-out school owner a new password", async ({
    page,
    browser,
  }) => {
    // The second one must have been an owner for a week (docs/16 §5.19), so no seed can make them.
    const second = process.env.DEMO_SECOND_OWNER;
    test.skip(!second, "set DEMO_SECOND_OWNER to another operator who is a platform owner");
    const first = await asOperator(browser, "operator.owner@example.invalid");
    const list = await first.request.get("/bff/api/v1/platform/tenants?limit=100&q=synth-b");
    const { data } = (await list.json()) as { data: { tenant_id: string; code: string }[] };
    const school = data.find((item) => item.code === "synth-b")?.tenant_id;
    expect(school, "the synthetic school synth-b is there").toBeTruthy();
    const tab = `/platform/schools/${school}?tab=owners`;
    await first.goto(tab);
    await first
      .getByRole("button", { name: /^Help this owner/ })
      .first()
      .click({ timeout: 60_000 });
    const ask = first.getByRole("dialog");
    await ask.getByLabel(/^The password, and they can't reset it/).check();
    await ask.getByLabel(/^The school asked in writing/).check();
    await ask.getByLabel(/^I called the number on the contract/).check();
    await ask.getByRole("button", { name: "Ask a second operator" }).click();
    await expect(ask).toBeHidden({ timeout: 60_000 });

    const other = await asOperator(browser, second ?? "");
    await other.goto(tab);
    await other
      .getByRole("button", { name: /^Confirm/ })
      .first()
      .click({ timeout: 60_000 });
    await other.getByRole("dialog").getByRole("button", { name: "Confirm" }).click();
    const told = other.getByRole("region", { name: "One-time password" });
    await expect(told).toContainText("owner.synth-b", { timeout: 60_000 });
    const shown = `${await told.innerText()} ${(await told.locator("input").count()) ? await told.locator("input").first().inputValue() : ""}`;
    const password = /[a-z0-9]{4}(?:-[a-z0-9]{4}){3}/.exec(shown)?.[0] ?? "";
    expect(password, "the password is shown once").not.toBe("");
    await firstSignIn(page, { name: "owner.synth-b", password });
    await page.waitForURL((url) => !url.pathname.startsWith("/sign-in"), { timeout: 60_000 });
    await first.context().close();
    await other.context().close();
  });
});
