import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./support/a11y-helpers";
import { F3_OFFICE } from "./support/f3-api";
import { IDS, MAKER, STORAGE_PATH } from "./support/journey-api";
import { API_PORT } from "./support/stand-in";

/**
 * Journey Q3-2 (wave Q3, D98): student records through to official outputs, driven from the
 * shell navigation the way the office drives it (E2E_STAND_IN=1; synthetic data only):
 *
 * 1. Students → a student's record (US-301) and its "Go to" links: findings, correction
 *    requests, certificates (US-1101 starts on the checked record).
 * 2. Imports (US-401) → Check before submitting (US-501) → a finding.
 * 3. Correction requests (US-601, maker-checker with an evidence document) and Documents
 *    (FR-DOC-001..008: upload, versions, ACL).
 * 4. Certificates (US-1101..US-1107: TC requests, serials) and the registers (FR-REG-001..003).
 * 5. Exports: the pre-check form (UDISE+ and boards, FR-EXP-001..004).
 * 6. Board readiness (US-504) → Letters to fix owners (FR-DQ-050..057) → Portal calendar
 *    (US-3101, FR-RDY-006).
 *
 * The worker, outbox and notification handoffs between these screens (DQ re-check after an
 * approval, the TC ending the enrolment, the PDF and export jobs, the calendar reminder) are
 * proven against the real API in apps/api/tests/api/test_journey_records.py.
 */

/** A shell nav link opens its screen: the URL, a heading, and no screen left loading. */
async function openFromNav(page: Page, name: string, path: RegExp) {
  const nav = page.getByRole("navigation", { name: "Main" });
  const link = nav.getByRole("link", { name, exact: true });
  await expect(link, `nav entry "${name}"`).toBeVisible();
  await link.click();
  await expect(page).toHaveURL(path);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Loading…")).toHaveCount(0);
  // A screen whose data call failed shows the error card instead of its content.
  await expect(page.getByText("Something went wrong", { exact: false })).toHaveCount(0);
}

test.describe.serial("Journey Q3-2: student records to official outputs", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeAll(async ({ request }) => {
    const reset = await request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
  });

  test.beforeEach(async ({ page }) => {
    await page.route(`**${STORAGE_PATH}`, (route) => route.fulfill({ status: 204 }));
  });

  test("the clerk reaches each records step from the shell (US-301, US-401, US-501, US-601)", async ({
    page,
  }) => {
    await signIn(page, "/students", MAKER);
    await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();

    await openFromNav(page, "Students", /\/students$/);
    await openFromNav(page, "Imports", /\/imports$/);
    await openFromNav(page, "Check before submitting", /\/findings$/);
    await openFromNav(page, "Correction requests", /\/change-requests$/);
    await openFromNav(page, "Documents", /\/documents$/);
    await openFromNav(page, "Exports", /\/exports$/);

    // The pre-check form (UDISE+ and the boards) opens from the exports screen.
    await page.getByRole("main").getByRole("link", { name: "New pre-check" }).first().click();
    await expect(page).toHaveURL(/\/exports\/new\/precheck$/);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    // The student's record links on to the next steps, filtered to that student.
    await page.goto(`/students/${IDS.student}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    // An identity field that differs between sources offers the correction request (FR-CR-001).
    await page.getByRole("link", { name: "Request a change : Date of birth" }).click();
    await expect(page).toHaveURL(
      new RegExp(`/change-requests/new\\?student_id=${IDS.student}&attribute_key=dob$`),
    );
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.goBack();
    await page.getByRole("button", { name: "Go to" }).click();
    const findings = page.getByRole("menuitem", { name: "Data checks for this student" });
    await expect(findings).toBeVisible();
    await findings.click();
    await expect(page).toHaveURL(new RegExp(`/findings\\?student_id=${IDS.student}$`));
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("the office reaches certificates, registers, readiness, letters and the calendar (US-1101, US-504, US-3101)", async ({
    page,
  }) => {
    await signIn(page, "/certificates/tc-requests", F3_OFFICE);
    await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();

    await openFromNav(page, "Certificates", /\/certificates$/);
    // US-1104 (FO-09): the TC requests log is one step from the certificates screen.
    await page
      .getByRole("link", { name: /TC requests/ })
      .first()
      .click();
    await expect(page).toHaveURL(/\/certificates\/tc-requests$/);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    await openFromNav(page, "Registers", /\/registers$/);
    await openFromNav(page, "Board readiness", /\/findings\/readiness$/);
    await openFromNav(page, "Letters to fix owners", /\/findings\/fix-letters$/);
    await openFromNav(page, "Portal calendar", /\/findings\/calendar$/);
  });
});
