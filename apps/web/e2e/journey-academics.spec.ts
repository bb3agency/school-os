import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { ACADEMICS_IDS, ACADEMICS_PRINCIPAL, ACADEMICS_TEXT } from "./support/academics-api";
import { API_PORT } from "./support/stand-in";

/**
 * Wave Q3 journey: academics through the year (lead decision D98), driven the way a principal
 * drives it, from the shell navigation, against the canned academics API
 * (e2e/support/academics-api.ts; synthetic data only).
 *
 * Steps (docs/02 and docs/03):
 *  1. Daily attendance (US-1701, FR-ATT-001) → board attendance eligibility (FR-ATT-060).
 *  2. Exam schedule (ADR-0074) → marks entry (US-1703; ADR-0078 recovery is e2e/f12.spec.ts).
 *  3. Report cards: Lock the exam from readiness (FR-RC-011); the marks grid, opened again
 *     from the navigation, shows the exam locked without a reload (cache invalidated).
 *  4. Progress cards (ADR-0066), students to follow up (insights, US-1705).
 *  5. Parent-teacher meetings (FR-PTM-030) → year-end results (FR-YRE-002) → its link on to
 *     promotions (FR-YRE-009, FR-TEN-011) → APAAR consent (ADR-0039).
 *  6. Admissions: enquiry → admit with the admission fee (FR-ENQ-024, FR-ENQ-029) → the
 *     student record and the receipt (which leads on to the fee account).
 *
 * The worker, outbox and notification steps (report card PDFs, HPC PDFs, insights evaluation,
 * follow-up reminders) are covered by the API suites and apps/worker/tests/test_wiring.py.
 */

const STAND_IN = process.env.E2E_STAND_IN === "1";
const STAND_IN_API = `http://localhost:${API_PORT}`;

function nav(page: Page) {
  return page.getByRole("navigation", { name: "Main" });
}

/** Clicks a shell navigation entry and waits for its page heading. */
async function go(page: Page, label: string, path: string) {
  const link = nav(page).getByRole("link", { name: label, exact: true });
  await expect(link, `nav entry ${label}`).toBeVisible();
  await link.click();
  await expect(page).toHaveURL((url) => url.pathname === path);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Loading…")).toHaveCount(0);
  // The page's own queries have answered without breaking it (a late shape error shows the
  // error boundary after the heading first appeared).
  await page.waitForTimeout(750);
  await expect(page.getByRole("heading", { name: "This page could not be shown" })).toHaveCount(0);
}

async function pickSection(page: Page) {
  const section = page.getByLabel("Section", { exact: true });
  await expect(section.locator("option", { hasText: "9" }).first()).toBeAttached();
  await section.selectOption(ACADEMICS_IDS.section9A);
}

async function openMarksGrid(page: Page) {
  await go(page, "Marks", "/marks");
  await pickSection(page);
  const exam = page.getByLabel("Exam", { exact: true });
  await expect(exam.locator("option", { hasText: ACADEMICS_TEXT.exam })).toBeAttached();
  await exam.selectOption(ACADEMICS_IDS.exam);
  await expect(page.getByText(ACADEMICS_TEXT.ravi).first()).toBeVisible();
}

test.describe("wave Q3 journey: academics through the year (stand-in API)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    const reset = await page.request.post(`${STAND_IN_API}/__e2e/reset`);
    expect(reset.status()).toBe(204);
    await page.setViewportSize({ width: 1366, height: 768 });
    await signIn(page, "/support", ACADEMICS_PRINCIPAL);
    await expect(page).toHaveURL((url) => url.pathname === "/support");
  });

  test("every step of the year is reachable from the navigation", async ({ page }) => {
    const steps: Array<[string, string]> = [
      ["Attendance", "/attendance"],
      ["Board attendance", "/attendance-eligibility"],
      ["Exam schedule", "/exam-schedule"],
      ["Marks", "/marks"],
      ["Entry progress", "/completeness"],
      ["Report cards", "/report-cards"],
      ["Progress cards (HPC)", "/hpc"],
      ["Students to follow up", "/flags"],
      ["Parent-teacher meetings", "/ptm"],
      ["Year-end results", "/year-end"],
      ["APAAR consent", "/apaar"],
      ["Admissions", "/admissions"],
      ["Promotions", "/settings/structure/promotions"],
    ];
    for (const [label, path] of steps) await go(page, label, path);
  });

  test("locking the exam from report cards shows on the marks grid (FR-RC-011)", async ({
    page,
  }) => {
    await openMarksGrid(page);
    const lock = page.getByTestId("exam-lock");
    await expect(lock.getByText("Open for marks")).toBeVisible();

    await go(page, "Report cards", "/report-cards");
    await pickSection(page);
    await page.getByRole("tab", { name: "Report cards" }).click();
    const generate = page.getByRole("button", { name: "Generate report cards" });
    await expect(generate).toBeDisabled();
    await page.getByRole("button", { name: "Lock FA1" }).click();
    await expect(generate).toBeEnabled();
    await expectNoAxeViolations(page, "report cards ready");

    // Back on the marks grid within the cache's fresh window: the lock is shown at once.
    await openMarksGrid(page);
    await expect(lock.getByText("Locked", { exact: true })).toBeVisible();
    await expect(lock.getByText("Open for marks")).toHaveCount(0);
  });

  test("year-end results lead on to promotions (FR-YRE-008, FR-YRE-009)", async ({ page }) => {
    await go(page, "Year-end results", "/year-end");
    await page.getByRole("link", { name: "Promote students to the next year" }).click();
    await expect(page).toHaveURL((url) => url.pathname === "/settings/structure/promotions");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("an enquiry is admitted with the fee; the result leads to the student and the receipt (FR-ENQ-029)", async ({
    page,
  }) => {
    await go(page, "Admissions", "/admissions");
    await page.goto(`/admissions/enquiries/${ACADEMICS_IDS.enquiry}`);
    await expect(page.getByRole("heading", { level: 1, name: ACADEMICS_TEXT.child })).toBeVisible();
    await page.getByRole("button", { name: "Admit", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: `Admit ${ACADEMICS_TEXT.child}` });
    await expect(dialog).toBeVisible();
    await dialog.getByLabel("Child's full name").fill(`${ACADEMICS_TEXT.child} Synthetic`);
    await dialog.getByLabel("Date of admission").fill("2026-06-10");
    await dialog.getByLabel("Section (optional)").selectOption(ACADEMICS_IDS.section9A);
    await dialog
      .getByLabel("The enquiring parent is the child's")
      .selectOption({ label: "Mother" });
    await dialog.getByLabel("Take the admission fee now").check();
    await dialog.getByLabel("Fee plan").selectOption(ACADEMICS_IDS.plan);
    await dialog.getByLabel("Amount received (₹)").fill("1000");
    await dialog.getByRole("button", { name: "Admit and create the student" }).click();

    await expect(
      dialog.getByText(`Admission fee receipt ${ACADEMICS_TEXT.receiptNumber}`),
    ).toBeVisible();
    const sent = (await (
      await page.request.get(`${STAND_IN_API}/__e2e/academics/last-admit`)
    ).json()) as { section_id?: string; fee?: { plan_id?: string; amount?: string } };
    expect(sent.section_id).toBe(ACADEMICS_IDS.section9A);
    expect(sent.fee).toMatchObject({ plan_id: ACADEMICS_IDS.plan, amount: "1000" });
    await expect(dialog.getByRole("link", { name: "Open the student record" })).toHaveAttribute(
      "href",
      `/students/${ACADEMICS_IDS.student}`,
    );
    await dialog.getByRole("link", { name: "Open the receipt" }).click();
    await expect(page).toHaveURL(
      (url) => url.pathname === `/fees/receipts/${ACADEMICS_IDS.receipt}`,
    );
    await expect(page.getByText(ACADEMICS_TEXT.receiptNumber).first()).toBeVisible();
    await expect(
      page.locator(`a[href="/fees/accounts/${ACADEMICS_IDS.account}"]`).first(),
    ).toBeVisible();

    // The admitted enquiry keeps both links.
    await page.goto(`/admissions/enquiries/${ACADEMICS_IDS.enquiry}`);
    await expect(
      page.getByRole("link", { name: "Open the admission fee receipt" }),
    ).toHaveAttribute("href", `/fees/receipts/${ACADEMICS_IDS.receipt}`);
  });
});
