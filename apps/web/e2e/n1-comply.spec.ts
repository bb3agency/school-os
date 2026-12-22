/**
 * Wave N1: the two days that matter to the principal and the office admin (stand-in API,
 * synthetic data): an inspector comes tomorrow, and the first day in SchoolOS.
 *
 *  1. Two fire certificates side by side, a renewal, the earlier one, all dates in one list and the
 *     print pages (FR-FIT-100..106).
 *  2. Year, classes and 26 sections in three dialogs (FR-FIT-109..111).
 *
 * `N1_SHOTS=<folder>` keeps screenshots at 1366×768 and 375×812.
 */
import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, expectNoHorizontalOverflow, signIn } from "./support/a11y-helpers";
import { PRINCIPAL } from "./support/a11y-routes";
import { F3_OFFICE } from "./support/f3-api";
import { ONB_OFFICE } from "./support/onboarding-api";
import { DPO_PRINCIPAL } from "./support/r3-api";
import { API_PORT } from "./support/stand-in";

const SHOTS = process.env.N1_SHOTS;

async function look(page: Page, name: string) {
  await expectNoAxeViolations(page, name);
  await expectNoHorizontalOverflow(page, name);
  if (!SHOTS) return;
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

test.describe.serial("wave N1: papers, dates and the first day", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeAll(async ({ request }) => {
    const reset = await request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
  });

  test("a second building's certificate stands beside the first (FR-FIT-100, FR-FIT-101)", async ({
    page,
  }) => {
    await signIn(page, "/compliance", F3_OFFICE);
    const row = page.getByRole("row").filter({ hasText: "SYN-FIRE-001" });
    await expect(row).toContainText("Covers: Main block, ground and two floors, 39 classrooms");
    await expect(page.getByText(/Apply for renewal by/)).toBeVisible();
    await look(page, "certificates");

    await row.getByRole("button", { name: /^More for the/ }).click();
    await page.getByRole("menuitem", { name: "Add another of this kind" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText(/The school has one of this kind already/)).toBeVisible();
    await dialog.getByLabel(/What it covers/).fill("New block, 43 classrooms");
    await dialog.getByLabel("Certificate number").fill("SYN-FIRE-002");
    await look(page, "certificate-another");
    await dialog.getByRole("button", { name: "Record certificate" }).click();
    await expect(dialog).toBeHidden();
    await expect(page.getByRole("row").filter({ hasText: "SYN-FIRE-002" })).toBeVisible();
    await expect(row).toBeVisible();
    // Recorded without its date: the row says so instead of "No expiry".
    await expect(page.getByRole("row").filter({ hasText: "SYN-FIRE-002" })).toContainText(
      "No end date typed",
    );

    // Renewing the first one: office, cover and person are there; the other stays.
    await row.getByRole("button", { name: /^Record the renewed/ }).click();
    const renew = page.getByRole("dialog");
    await expect(renew.getByLabel("Issued by")).toHaveValue("Synthetic Fire Station");
    await expect(renew.getByLabel(/What it covers/)).toHaveValue(/^Main block/);
    await renew.getByLabel("Certificate number").fill("SYN-FIRE-003");
    await renew.getByRole("button", { name: "Record certificate" }).click();
    await expect(renew).toBeHidden();
    await expect(page.getByRole("row").filter({ hasText: "SYN-FIRE-001" })).toHaveCount(0);
    await expect(page.getByRole("row").filter({ hasText: "SYN-FIRE-002" })).toBeVisible();

    const renewed = page.getByRole("row").filter({ hasText: "SYN-FIRE-003" });
    await renewed.getByRole("button", { name: /^More for the/ }).click();
    await page.getByRole("menuitem", { name: "Earlier certificates" }).click();
    const drawer = page.getByRole("dialog", { name: "Earlier certificates" });
    await expect(drawer.getByText("No. SYN-FIRE-001")).toBeVisible();
    await expect(drawer.getByText("No. SYN-FIRE-000")).toBeVisible();
    await look(page, "certificate-earlier");
  });

  test("all dates in one list, with its print, and the drills register (FR-FIT-105, FR-FIT-106)", async ({
    page,
    context,
  }) => {
    await signIn(page, "/compliance", F3_OFFICE);
    await page.getByRole("tab", { name: "All dates" }).click();
    await expect(page.getByText("School Safety Committee")).toBeVisible();
    await expect(page.getByText("SSC nominal rolls (BSEAP)")).toBeVisible();
    await look(page, "dates");
    const [print] = await Promise.all([
      context.waitForEvent("page"),
      page.getByRole("link", { name: /Print for the office wall/ }).click(),
    ]);
    await expect(print.getByRole("heading", { name: /Dates to keep/ })).toBeVisible();
    await print.close();

    await page.goto("/compliance/checks");
    await expect(page.getByText("Every year by 31 January")).toBeVisible();
    await look(page, "checks");
    const [register] = await Promise.all([
      context.waitForEvent("page"),
      page.getByRole("link", { name: /Print the register/ }).click(),
    ]);
    await expect(register.getByRole("heading", { name: /Register of safety/ })).toBeVisible();
    await register.close();

    await page.goto("/compliance/inspection");
    await expect(page.getByText("New block")).toBeVisible();
    await expect(page.getByText(/1 of 2 up to date · last logged/)).toBeVisible();
    await look(page, "inspection");
  });

  test("certificates and dates on the principal's phone (375×812)", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await signIn(page, "/compliance", F3_OFFICE);
    await expect(page.getByText("SYN-BLD-07")).toBeVisible();
    await look(page, "certificates-phone");
    await page.getByRole("tab", { name: "All dates" }).click();
    await expect(page.getByText("School Safety Committee")).toBeVisible();
    await look(page, "dates-phone");
  });

  test("the audit log, the roles and the DPDP list in words (FR-FIT-112, FR-FIT-113)", async ({
    page,
  }) => {
    await signIn(page, "/audit", F3_OFFICE);
    await expect(page.getByRole("combobox", { name: "Action" })).toBeVisible();
    // No row shows a raw code such as "student.created" (the code stays as the row's tooltip).
    await expect(page.getByText("Fee receipt issued", { exact: true }).last()).toBeVisible();
    await expect(page.getByText("Record check run completed")).toBeVisible();
    await expect(page.getByRole("row").getByText(/^[a-z_]+\.[a-z_.]+$/)).toHaveCount(0);
    await look(page, "audit");
    await page.getByRole("combobox", { name: "Action" }).selectOption("student.created");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page).toHaveURL(/action=student\.created/);
    await expect(
      page.getByRole("button", { name: "Remove filter Action: Student added" }),
    ).toBeVisible();
    // The page still asks for the filtered rows: signed out before the answers are in, it goes to
    // the sign-in page by itself and cuts off the next page.goto.
    await page.waitForLoadState("networkidle");

    await page.context().clearCookies();
    await signIn(page, "/settings/users", PRINCIPAL);
    await expect(page.getByText(/^Head of the office/)).toBeVisible();
    await look(page, "roles");

    await page.context().clearCookies();
    await signIn(page, "/privacy/readiness", DPO_PRINCIPAL);
    await expect(page.getByText(/Digital Personal Data Protection Act, 2023/)).toBeVisible();
    await look(page, "dpdp");
  });

  test("first day: year, classes and every section in three dialogs (FR-FIT-109..111)", async ({
    page,
  }) => {
    await signIn(page, "/settings/structure", ONB_OFFICE);
    await expect(page.getByText("No academic years yet")).toBeVisible();
    await page.getByRole("button", { name: "Add academic year" }).click();
    const year = page.getByRole("dialog", { name: "Add academic year" });
    await expect(year.getByLabel("Year", { exact: true })).toHaveValue(/^\d{4}-\d{2}$/);
    await expect(year.getByLabel("Make this the current year")).toBeChecked();
    const label = await year.getByLabel("Year", { exact: true }).inputValue();
    const start = Number(label.slice(0, 4));
    await year.getByLabel("Starts on").fill(`${start}-06-12`);
    await year.getByLabel("Ends on").fill(`${start + 1}-04-23`);
    await year.getByRole("button", { name: "Add year" }).click();
    await expect(year).toBeHidden();

    await page.getByRole("button", { name: "Add standard classes" }).click();
    const classes = page.getByRole("dialog", { name: "Add standard classes" });
    await classes.getByLabel("How you write them").selectOption("number");
    await look(page, "first-day-classes");
    await classes.getByRole("button", { name: "Add missing classes" }).click();
    await expect(classes).toBeHidden();
    await expect(page.getByRole("cell", { name: "Class 10", exact: true })).toBeVisible();

    await page.getByRole("button", { name: "Sections for many classes" }).click();
    const sections = page.getByRole("dialog", { name: `Add sections to ${label}` });
    await expect(sections.getByRole("checkbox", { checked: true })).toHaveCount(13);
    await look(page, "first-day-sections");
    await sections.getByRole("button", { name: "Add sections" }).click();
    await expect(sections).toBeHidden();
    await expect(
      page.getByRole("region", { name: "Sections" }).getByRole("cell", { name: "B", exact: true }),
    ).toHaveCount(13);
    await look(page, "first-day-structure");
  });
});
