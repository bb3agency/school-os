import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations } from "./support/a11y-helpers";
import { E2E_PASSWORD } from "./support/auth-api";
import { measure, problems, settle } from "./support/responsive";
import { signIn } from "./support/sign-in";
import { ONE_TIME_PASSWORD, SECOND_OPERATOR, SUPPORT_OPERATOR } from "./support/support-access-api";

/**
 * SchoolOS's own people (ADR-0080 decisions 8 and 11; docs/16 §5.15, §5.16, §5.20): an operator opens
 * a school with its approval, through a signed hand-over, and two operators help an owner who is
 * locked out. In the real browser, with the canned API of e2e/support/support-access-api.ts; the
 * API's own rules are tested in apps/api/tests/breakglass/test_handover.py and
 * tests/platform/test_recovery.py. Synthetic people only.
 */

const API = `http://localhost:${process.env.E2E_API_PORT ?? 8099}`;
const T1 = "0192f3a4-0000-7000-8000-000000000001";

async function check(page: Page, what: string) {
  await settle(page);
  await expectNoAxeViolations(page, what);
  expect(problems(await measure(page)), what).toEqual([]);
}

async function confirmItsYou(page: Page) {
  const dialog = page.getByRole("dialog", { name: "Confirm it's you" });
  await dialog.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
  await page.keyboard.press("Enter");
}

test.describe("SchoolOS support and operators", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  // Two people in two browsers, and axe on every page.
  test.setTimeout(90_000);

  test.beforeEach(async ({ request }) => {
    expect((await request.post(`${API}/__e2e/reset`)).status()).toBe(204);
  });

  test("FR-ACC-086, FR-ACC-087: opening an approved school, once, in this browser", async ({
    page,
    browser,
  }) => {
    const asked: string[] = [];
    page.on("request", (request) => asked.push(request.url()));
    let copied = "";
    page.on("request", (request) => {
      if (request.url().endsWith("/bff/auth/support/redeem")) copied = request.postData() ?? "";
    });
    await signIn(page, "/platform/break-glass", SUPPORT_OPERATOR);
    const open = page.getByRole("link", { name: "Open the school" });
    await expect(open).toBeVisible();
    await check(page, "break-glass requests");
    await open.click();
    await expect(page).toHaveURL((url) => url.pathname === "/platform/break-glass/open");
    await confirmItsYou(page);
    await expect(
      page.getByRole("region", { name: "SchoolOS support access (read only)" }),
    ).toBeVisible();
    expect(new URL(page.url()).hash).toBe("");
    // The hand-over was in no address a server saw.
    expect(copied).toContain("e2e.");
    const assertion = (JSON.parse(copied) as { assertion: string }).assertion;
    expect(asked.filter((url) => url.includes(assertion) && !url.includes("#"))).toEqual([]);

    // The same hand-over once more, and in somebody else's browser.
    const again = await page.request.post("/bff/auth/support/redeem", {
      headers: { origin: new URL(page.url()).origin },
      data: { assertion },
    });
    expect(again.status()).toBe(403);
    const elsewhere = await browser.newContext();
    const thief = await elsewhere.newPage();
    await thief.goto(`/support-sign-in#assertion=${assertion}`);
    await expect(thief.getByRole("alert")).toContainText("Signing in took too long");
    await check(thief, "refused hand-over");
    await elsewhere.close();

    await page
      .getByRole("button", { name: /^(Lock now|Sign out)$/ })
      .first()
      .click();
    await expect(page.getByText("Your SchoolOS support session has ended")).toBeVisible();
    await page.getByRole("link", { name: "Back to break-glass requests" }).click();
    await expect(page).toHaveURL((url) => url.pathname === "/platform/break-glass");
  });

  test("an address that is not complete says what to do", async ({ page }) => {
    await signIn(page, "/platform/break-glass/open", SUPPORT_OPERATOR);
    await expect(page.getByRole("main").getByRole("alert")).toContainText("not complete");
    await check(page, "open the school");
  });

  for (const size of [
    { name: "office PC", width: 1366, height: 768 },
    { name: "phone", width: 375, height: 812 },
  ]) {
    test(`FR-ACC-092: two operators help a locked-out owner (${size.name})`, async ({
      page,
      browser,
    }) => {
      const viewport = { width: size.width, height: size.height };
      await page.setViewportSize(viewport);
      await signIn(page, `/platform/schools/${T1}?tab=owners`, SUPPORT_OPERATOR);
      await page.getByRole("button", { name: "Help this owner" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("The password, and they can't reset it by e-mail").check();
      await dialog.getByLabel(/The school asked in writing/).check();
      await dialog.getByLabel(/I called the number on the contract/).check();
      await check(page, "asking for an owner");
      await dialog.getByRole("button", { name: "Ask a second operator" }).click();
      await expect(page.getByText("A different operator must confirm.")).toBeVisible();
      await check(page, "owners of a school");

      const other = await browser.newContext({ viewport });
      const second = await other.newPage();
      await signIn(second, "/platform/operators", SECOND_OPERATOR);
      await check(second, "operators");
      await second.getByRole("button", { name: "Confirm" }).click();
      const confirm = second.getByRole("dialog");
      await expect(confirm).toContainText("Synthetica Support checked the person");
      await confirm.getByRole("button", { name: "Confirm" }).click();
      const shown = second.getByRole("region", { name: "One-time password" });
      await expect(shown.getByLabel("One-time password")).toHaveValue(ONE_TIME_PASSWORD);
      await check(second, "one-time password");
      await shown.getByRole("checkbox").check();
      await shown.getByRole("button", { name: "Done" }).click();
      await expect(second.getByText("Confirmed by Synthetica Second")).toBeVisible();
      await other.close();
    });
  }
});
