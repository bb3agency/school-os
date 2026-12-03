import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { SLIP_PASSWORD } from "./support/people-sign-in-api";
import { measure, problems, settle } from "./support/responsive";

/**
 * Adding people and helping them sign in, as a school office does it (ADR-0080; FR-ACC-060..071, FR-ACC-073):
 * one person with the keyboard alone, a pasted list with its page of cut-out slips, and a forgotten
 * password, at the office PC's 1366×768 and on a 375 px phone, with axe on every screen. Canned
 * API: e2e/support/people-sign-in-api.ts; the rules are tested in tests/identity/test_people.py.
 */
const TEACHER = "/settings/users/0192f3a4-0000-7000-8000-0000000000d1";
const SIZES = [
  { name: "office PC", width: 1366, height: 768 },
  { name: "phone", width: 375, height: 812 },
] as const;

async function check(page: Page, what: string) {
  await settle(page);
  await expectNoAxeViolations(page, what);
  expect(problems(await measure(page)), what).toEqual([]);
}

/** window.print() counted, not opened. */
const noPrinter = (page: Page) =>
  page.addInitScript(() => {
    window.print = () => {
      document.documentElement.dataset.printed = "yes";
    };
  });

test.describe("people and their sign-in (FR-ACC-060..071)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");
  test.beforeEach(({ page }) => noPrinter(page));

  for (const size of SIZES) {
    test.describe(`${size.name} (${size.width} px)`, () => {
      test.use({ viewport: { width: size.width, height: size.height } });

      test("FR-ACC-060: a name, a role and Enter give a slip", async ({ page }) => {
        await signIn(page, "/settings/users/new", "clerk");
        await expect(page.getByRole("heading", { level: 1, name: "Add a person" })).toBeVisible();
        await check(page, "add a person");
        await page.getByLabel("Full name").focus();
        await page.keyboard.type("Synthetic Kavitha");
        await expect(page.getByText("synthetic.sshs")).toBeVisible();
        await page.getByRole("checkbox", { name: /^Office admin/ }).focus();
        await page.keyboard.press("Space");
        await page.keyboard.press("Enter");
        const slip = page.getByRole("article", { name: "Slip for Synthetic Kavitha" });
        await expect(slip.getByText(SLIP_PASSWORD)).toBeVisible();
        await expect(slip.getByText("Sri Saraswati High School")).toBeVisible();
        await check(page, "the slip");
        // The password is in no address and gone with the page.
        expect(page.url()).not.toContain(SLIP_PASSWORD);
        await page.getByRole("button", { name: "Print the slip" }).click();
        await expect(page.locator("html")).toHaveAttribute("data-printed", "yes");
        await page.getByRole("button", { name: "Add another person" }).click();
        await expect(page.getByText(SLIP_PASSWORD)).toHaveCount(0);
      });

      test("FR-ACC-064: a pasted list, who was refused, and one page of slips", async ({
        page,
      }) => {
        await signIn(page, "/settings/users/list", "clerk");
        const names = Array.from({ length: 11 }, (_, n) => `Person${n + 1} Sample, Office admin`);
        await page
          .getByLabel("Paste from Excel or Google Sheets")
          .fill(["Name,Role,Class", ...names, "Synthetic Teacher, Office admin"].join("\n"));
        await page.getByRole("button", { name: "Put on the list" }).click();
        await expect(page.getByRole("heading", { name: "12 people on the list" })).toBeVisible();
        await check(page, "the list");
        await page.getByRole("button", { name: "Add 12 people" }).click();
        await expect(page.getByText("11 people have been added")).toBeVisible();
        await expect(page.getByText(/Already has access to this school/)).toBeVisible();
        await expect(page.getByRole("article")).toHaveCount(11);
        await check(page, "the slips");

        // On paper: the slips and nothing else, two beside each other, none cut by a page break.
        await page.emulateMedia({ media: "print" });
        await expect(page.getByRole("button", { name: /Print all/ })).toBeHidden();
        await expect(page.getByLabel("Paste from Excel or Google Sheets")).toBeHidden();
        await expect(page.getByText("11 people have been added")).toBeHidden();
        await expect(page.getByRole("heading", { level: 1 })).toBeHidden();
        const slips = page.getByRole("article");
        await expect(slips.first()).toHaveCSS("break-inside", "avoid");
        const [first, second] = [
          await slips.nth(0).boundingBox(),
          await slips.nth(1).boundingBox(),
        ];
        expect(first?.y).toBe(second?.y);
        expect(second?.x).toBeGreaterThan(first?.x ?? 0);
      });

      test("FR-ACC-067, FR-ACC-068: a forgotten password, a lost phone", async ({ page }) => {
        await signIn(page, TEACHER, "clerk");
        await expect(page.getByRole("heading", { name: "Signing in" })).toBeVisible();
        await check(page, "a person's sign-in");
        await page.getByRole("button", { name: "New password" }).click();
        const dialog = page.getByRole("dialog");
        await expectNoAxeViolations(page, "new password");
        await dialog.getByRole("button", { name: "New password" }).click();
        await expect(page.getByText(SLIP_PASSWORD)).toBeVisible();
        await check(page, "the new password's slip");
        await page.emulateMedia({ media: "print" });
        await expect(page.getByText(SLIP_PASSWORD)).toBeVisible();
        await expect(page.getByText("Save roles")).toBeHidden();
        await expect(page.getByRole("heading", { name: "Signing in" })).toBeHidden();
        await page.emulateMedia({ media: "screen" });
        await page.getByRole("button", { name: "Take the phone off" }).click();
        await page.getByRole("dialog").getByRole("button", { name: "Take the phone off" }).click();
        await expect(page.getByText(/old phone no longer works/)).toBeVisible();
      });
    });
  }

  test("FR-ACC-048, FR-ACC-049: a one-time password left on the screen goes when another tab locks", async ({
    page,
    context,
  }) => {
    const asked: string[] = [];
    page.on("dialog", (dialog) => {
      asked.push(dialog.type());
      void dialog.dismiss(); // "Stay on this page"
    });
    await signIn(page, TEACHER, "clerk");
    await page.getByRole("button", { name: "New password" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "New password" }).click();
    await expect(page.getByText(SLIP_PASSWORD)).toBeVisible();

    const other = await context.newPage();
    await other.goto("/");
    await other.getByRole("button", { name: "Lock now" }).click();
    await expect(other).toHaveURL((url) => url.pathname === "/signed-out");

    await expect(page).toHaveURL((url) => url.pathname === "/signed-out");
    await expect(page.getByText(SLIP_PASSWORD)).toHaveCount(0);
    expect(asked).toEqual([]);
    await page.goBack();
    await expect(page.getByText(SLIP_PASSWORD)).toHaveCount(0);
    await expect(page).toHaveURL((url) => /^\/(sign-in|welcome|signed-out)/.test(url.pathname));
  });
});
