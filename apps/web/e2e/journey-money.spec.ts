import { expect, test, type Locator, type Page } from "@playwright/test";
import { expectNoAxeViolations } from "./support/a11y-helpers";
import { MONEY_ACCOUNTANT, MONEY_TEXT } from "./support/money-api";
import { R2_RECEIPT_NUMBER, R2_STUDENT } from "./support/r2-api";
import { API_PORT } from "./support/stand-in";
import { signInByKeyboard } from "./support/sign-in";

/**
 * Journey: money and parent communication (wave Q3-4; lead decisions D98). The school's
 * accountant, driven the way they work at 1366×768, against the stand-in API
 * (E2E_STAND_IN=1; synthetic data only, e2e/support/money-api.ts and r2-api.ts):
 *
 *  1. fee heads and plans: the fee setup screen (US-2101, FR-FEE-002..004)
 *  2. student accounts and 3. a payment at the counter (US-2102, FR-FEE-010)
 *  4. the gap-free receipt number on the saved receipt (FR-FEE-022)
 *  5. the day close on the daily collection (US-2110)
 *  6. a concession decided in the approvals inbox (maker-checker, FR-FEE-007/008)
 *  7. the dues list (FR-FEE-020) and 8. the reminder pause and its lift in the follow-up log
 *     (FR-FEE-246, FR-FEE-250, FR-FEE-251)
 *  9. the WhatsApp delivery log (US-2208, FR-MSG-016)
 * 10. circulars, tasks and parent notices (US-1601..US-1606)
 * 12. fee dues synced from Tally (US-1804, FR-TALLY-007)
 *
 * Every screen is opened from the shell menu, as a user would. The worker, outbox and parent
 * steps (receipt PDF and WhatsApp receipt, the sender, STOP, reminders skipped while paused)
 * run over HTTP in apps/api/tests/api/test_journey_money.py; the parent link pages (step 11,
 * ADR-0046) in e2e/parent-pages.spec.ts.
 */

const signIn = (page: Page, path: string) => signInByKeyboard(page, path, MONEY_ACCOUNTANT);

function menu(page: Page): Locator {
  return page.getByRole("navigation", { name: "Main" });
}

/** Open a screen from the shell menu and wait for its heading. */
async function openFromMenu(page: Page, link: string, heading: string, href: string) {
  const item = menu(page)
    .getByRole("link", { name: link, exact: true })
    .and(page.locator(`a[href="${href}"]`));
  await expect(item).toHaveAttribute("href", href);
  await item.click();
  await expect(page).toHaveURL(new RegExp(`:\\d+${href.replace(/\//g, "\\/")}$`));
  await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
}

test.describe.serial("journey: money and parent communication (Q3-4, D98)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");
  test.use({ viewport: { width: 1366, height: 768 } });

  test.beforeAll(async ({ request }) => {
    const reset = await request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
  });

  test("the shell menu reaches every step of the journey (FR-FEE-001, FR-MSG-024, FR-TALLY-007)", async ({
    page,
  }) => {
    await signIn(page, "/fees/setup");
    await expect(page.getByRole("heading", { level: 1, name: "Fee setup" })).toBeVisible();
    // Step 1: the heads and the active plan (FR-FEE-002..004).
    await expect(page.getByText(MONEY_TEXT.plan).first()).toBeVisible();
    const nav = menu(page);
    const expected: [string, string][] = [
      ["Fee setup", "/fees/setup"],
      ["Collect fees", "/fees/collect"],
      ["Receipts", "/fees/receipts"],
      ["Fee approvals", "/fees/approvals"],
      ["Daily collection", "/fees/daily"],
      ["Promises to pay", "/fees/promises"],
      ["Fee reports", "/fees/reports/collections"],
      ["Fee settings", "/settings/fees"],
      ["Messages", "/messages"],
      ["WhatsApp", "/settings/whatsapp"],
      ["Circulars", "/circulars"],
      ["Tasks", "/tasks"],
      ["Tally connector", "/settings/tally"],
    ];
    await expect(nav.locator('a[href="/fees/dues"]')).toHaveText(/Fee dues/);
    await expect(nav.locator('a[href="/fees"]')).toHaveText(/Tally fee dues/);
    for (const [name, href] of expected) {
      await expect(nav.getByRole("link", { name, exact: true }), name).toHaveAttribute(
        "href",
        href,
      );
    }
    // The ledger and the Tally dues have distinct names (lead fix in wave Q3, D98).
    await expect(nav.getByRole("link", { name: "Fee dues", exact: true })).toHaveCount(1);
    await expect(nav.getByRole("link", { name: "Tally fee dues", exact: true })).toHaveCount(1);
  });

  test("the counter takes a payment and saves a numbered receipt (FR-FEE-010, FR-FEE-022)", async ({
    page,
  }) => {
    await signIn(page, "/fees/setup");
    await openFromMenu(page, "Collect fees", "Collect fees", "/fees/collect");
    const search = page.getByRole("combobox", { name: "Student name or admission number" });
    await search.fill("Synthetica Laksh");
    const matches = page.getByRole("listbox", { name: "Matching students" });
    await matches.getByRole("option", { name: new RegExp(R2_STUDENT.name) }).click();
    const payment = page.getByRole("form", { name: "Take the payment" });
    const amount = payment.getByRole("textbox", { name: /^Amount \(₹\)/ });
    await amount.fill("7600");
    await payment.getByRole("button", { name: /^Save/ }).click();
    await expect(page.getByRole("heading", { name: "Receipt saved" })).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: R2_RECEIPT_NUMBER })).toBeVisible();
  });

  test("the approvals inbox decides a concession someone else asked for (FR-FEE-007, FR-FEE-008)", async ({
    page,
  }) => {
    await signIn(page, "/fees/setup");
    await openFromMenu(page, "Fee approvals", "Fee approvals", "/fees/approvals");
    const item = page.getByRole("listitem").filter({ hasText: MONEY_TEXT.concessionReason });
    await expect(item).toContainText(MONEY_TEXT.maker);
    await item.getByRole("button", { name: /^Approve/ }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "Approve", exact: true }).click();
    await expect(page.getByText(MONEY_TEXT.concessionReason)).toHaveCount(0);
  });

  test("the daily collection closes the day with the cash counted (US-2110, FR-FIT-046, FR-FIT-047)", async ({
    page,
  }) => {
    await signIn(page, "/fees/setup");
    await openFromMenu(page, "Daily collection", "Daily collection", "/fees/daily");
    await page.getByRole("button", { name: "Close day" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Number of ₹500 notes").fill("15");
    await expect(dialog.getByRole("status").filter({ hasText: "₹100.00 short" })).toBeVisible();
    await dialog.getByLabel("Number of ₹100 notes").fill("1");
    await expect(dialog.getByText("agrees with the receipts")).toBeVisible();
    await dialog.getByLabel("Where the cash goes").selectOption("bank");
    await expectNoAxeViolations(page, "/fees/daily closing");
    await dialog.getByRole("button", { name: "Close day" }).click();
    await expect(page.getByText("This day is closed")).toBeVisible();
    await expect(page.getByText("Paid in at the bank")).toBeVisible();
  });

  test("the dues list opens the account; a reminder pause is logged and lifted (FR-FEE-250, FR-FEE-251)", async ({
    page,
  }) => {
    await signIn(page, "/fees/setup");
    await openFromMenu(page, "Fee dues", "Fee dues", "/fees/dues");
    await page.getByRole("link", { name: R2_STUDENT.name }).first().click();
    await expect(page).toHaveURL(/\/fees\/accounts\//);
    await page.getByRole("tab", { name: "Follow-ups" }).click();
    const panel = page.getByRole("tabpanel", { name: "Follow-ups" });
    await expect(panel.getByText("Not paused")).toBeVisible();

    await panel.getByRole("button", { name: /^Log follow-up/ }).click();
    const log = page.getByRole("dialog");
    await log.getByLabel("What you did").selectOption("spoke_to_guardian");
    // Rare, so folded: another day than today, and the pause of reminders.
    await log.getByText("Another day, or pause the reminders").click();
    const until = new Date(Date.now() + 7 * 86_400_000).toISOString().slice(0, 10);
    await log.getByLabel(/^Pause until/).fill(until);
    await log.getByLabel(/^Reason for the pause/).selectOption("hardship");
    await log.getByRole("button", { name: "Save entry" }).click();
    await expect(panel.getByText(/Paused until/).first()).toBeVisible();

    await panel.getByRole("button", { name: /^Lift pause/ }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Lift pause" }).click();
    await expect(panel.getByText("Not paused")).toBeVisible();
  });

  test("the WhatsApp delivery log shows the fee receipt sent to the parent (FR-MSG-016)", async ({
    page,
  }) => {
    await signIn(page, "/fees/setup");
    await openFromMenu(page, "Messages", "Messages", "/messages");
    const row = page.getByRole("row").filter({ hasText: "Fee receipt" });
    await expect(row).toContainText("ending 0042");
  });

  test("circulars and tasks open from the menu (US-1601..US-1606)", async ({ page }) => {
    await signIn(page, "/fees/setup");
    await openFromMenu(page, "Circulars", "Circulars", "/circulars");
    await openFromMenu(page, "Tasks", "Tasks", "/tasks");
  });

  test("the Tally fee dues list the synced student (US-1804, FR-TALLY-007)", async ({ page }) => {
    await signIn(page, "/fees/setup");
    await openFromMenu(page, "Tally fee dues", "Tally fee dues", "/fees");
    await expect(page.getByText(MONEY_TEXT.tallyStudent)).toBeVisible();
  });
});
