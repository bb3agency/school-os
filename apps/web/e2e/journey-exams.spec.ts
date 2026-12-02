import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { ACADEMICS_IDS, ACADEMICS_TEXT } from "./support/academics-api";
import { EXAMS_IDS, EXAMS_PRINCIPAL, EXAMS_TEACHER, EXAMS_TEXT } from "./support/exams-api";
import { API_PORT } from "./support/stand-in";

/**
 * Wave Q4 journey: exams to parents (lead decision D103), driven the way the principal and a
 * subject teacher drive it, from the shell navigation, against the canned
 * exams API (e2e/support/exams-api.ts on the Q3 academics school; synthetic data only).
 * Q3-3 (journey-academics.spec.ts) walked marks entry and the exam lock; this walks the rest.
 *
 * Steps (docs/02 and docs/03):
 *  1. Subject catalogue (FR-MRK-026) and subject teachers (FR-MRK-030, FR-MRK-031); assessment
 *     schemes from report cards (FR-MRK-042).
 *  2. Exam schedule, rooms and seating, hall tickets (ADR-0074; FR-EXM-*).
 *  3. "My duties": the subject teacher's invigilation duty (FR-EXM-036).
 *  4. Marks entry and the lock (Q3-3; journey-academics.spec.ts).
 *  5. Results and remarks (FR-MRK-047, FR-RC-008; drafts ADR-0065).
 *  6. Report cards: the principal approves; the card PDFs are made by the print workers and
 *     Download appears without a reload (FR-RC-016, FR-RC-018, FR-RC-022). The parent link
 *     stays off (FR-PUB-023; owner decision pending).
 *  7. HPC, 8. PTM, 9. year-end results and promotions: reachable from the navigation (their
 *     actions are in journey-academics.spec.ts and the API journey).
 *
 * The worker, outbox and notification steps (hall-ticket and PTM pack PDFs, report card and HPC
 * PDFs, the WhatsApp invite, the promotion) are walked by apps/api/tests/api/test_journey_exams.py.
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
  // The page's own queries have answered without breaking it.
  await page.waitForTimeout(750);
  await expect(page.getByRole("heading", { name: "This page could not be shown" })).toHaveCount(0);
}

async function pickSection(page: Page) {
  const section = page.getByLabel("Section", { exact: true });
  await expect(section.locator("option", { hasText: "9" }).first()).toBeAttached();
  await section.selectOption(ACADEMICS_IDS.section9A);
}

test.describe("wave Q4 journey: exams to parents (stand-in API)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    const reset = await page.request.post(`${STAND_IN_API}/__e2e/reset`);
    expect(reset.status()).toBe(204);
    await page.setViewportSize({ width: 1366, height: 768 });
  });

  test("the principal reaches every step from the navigation", async ({ page }) => {
    await signIn(page, "/support", EXAMS_PRINCIPAL);
    const steps: Array<[string, string]> = [
      ["Subjects", "/settings/structure/subjects"],
      ["Subject teachers", "/settings/structure/subject-teachers"],
      ["Exam schedule", "/exam-schedule"],
      ["Marks", "/marks"],
      ["Report cards", "/report-cards"],
      ["Progress cards (HPC)", "/hpc"],
      ["Parent-teacher meetings", "/ptm"],
      ["Year-end results", "/year-end"],
      ["Promotions", "/settings/structure/promotions"],
    ];
    for (const [label, path] of steps) await go(page, label, path);
    // Assessment schemes hang off report cards (FR-MRK-042).
    await go(page, "Report cards", "/report-cards");
    await page.getByRole("link", { name: "Assessment schemes" }).click();
    await expect(page).toHaveURL((url) => url.pathname === "/report-cards/schemes");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("the subject catalogue lists the class's subjects and who teaches them (FR-MRK-030)", async ({
    page,
  }) => {
    await signIn(page, "/support", EXAMS_PRINCIPAL);
    await go(page, "Subjects", "/settings/structure/subjects");
    await expect(page.getByText("Mathematics").first()).toBeVisible();
    await expect(page.getByText("English").first()).toBeVisible();
    await go(page, "Subject teachers", "/settings/structure/subject-teachers");
    await pickSection(page);
    await expect(page.getByRole("combobox", { name: "Teacher of Mathematics" })).toHaveValue(
      EXAMS_TEXT.teacher,
    );
    await expect(page.getByRole("combobox", { name: "Teacher of English" })).toBeVisible();
  });

  test("approved report cards show Download once the workers made the PDFs; parent links stay off (FR-RC-018)", async ({
    page,
  }) => {
    await signIn(page, "/support", EXAMS_PRINCIPAL);
    await go(page, "Report cards", "/report-cards");
    await pickSection(page);
    await page.getByRole("tab", { name: "Report cards" }).click();
    await expect(page.getByText("Draft until approved")).toBeVisible();
    await page.getByRole("button", { name: "Approve 2 report cards" }).click();
    // Queued on the print workers first, then ready: no reload in between.
    await expect(page.getByText("Being made").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Download PDF" })).toHaveCount(2, {
      timeout: 15_000,
    });
    await expect(page.getByText("2 of 2 PDFs ready.")).toBeVisible();

    // The parent link waits on an owner decision: the switch is off and nothing is shared.
    const share = page.getByRole("region", { name: "Share with parents" });
    await expect(share.getByText("Report card links are off")).toBeVisible();
    await expect(
      share.getByRole("switch", { name: "Let parents open approved report cards" }),
    ).not.toBeChecked();
    await expectNoAxeViolations(page, "report cards approved");
  });

  test("the subject teacher sees their invigilation duty under Exam schedule (FR-EXM-036)", async ({
    page,
  }) => {
    await signIn(page, "/support", EXAMS_TEACHER);
    await go(page, "Exam schedule", "/exam-schedule");
    await expect(page.getByText("Your invigilation duties")).toBeVisible();
    await expect(page.getByText(EXAMS_TEXT.room)).toBeVisible();
    await expect(page.getByText("You have no invigilation duty yet.")).toHaveCount(0);
    await expect(page.getByText(ACADEMICS_TEXT.exam).first()).toBeVisible();
    // Nothing the teacher cannot open is offered (no 403 from the navigation).
    await expect(nav(page).getByRole("link", { name: "Marks", exact: true })).toBeVisible();
    for (const hidden of ["Report cards", "Year-end results", "Parent-teacher meetings"]) {
      await expect(nav(page).getByRole("link", { name: hidden, exact: true })).toHaveCount(0);
    }
  });
});
