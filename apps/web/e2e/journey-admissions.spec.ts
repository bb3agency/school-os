import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./support/a11y-helpers";
import { ACADEMICS_IDS, ACADEMICS_TEXT } from "./support/academics-api";
import { Q4_OFFICE, Q4_TEXT } from "./support/admissions-journey-api";
import { API_PORT } from "./support/stand-in";

/**
 * Wave Q4-1 journey (lead decisions D103): admissions to leaving, driven the way the office
 * drives it, from the shell navigation, against the canned API
 * (e2e/support/admissions-journey-api.ts; synthetic data only).
 *
 * Steps (docs/02 and docs/03):
 *  1. Admissions: the enquiry register, the follow-ups due view (FR-ENQ-011, FR-ENQ-019).
 *  2. Admit with the admission fee (FR-ENQ-024, FR-ENQ-029): the section's attendance register
 *     shows the new child at once, without a reload (the admission refreshes it).
 *  3. Daily attendance (FR-ATT-001) and board attendance at 75 % with its letters
 *     (FR-ATT-036..080).
 *  4. The bell's daily overdue TC request count opens the TC request log (FR-CERT-045), where
 *     the overdue request is flagged (FR-CERT-036) and leads on to preparing the TC.
 *  5. Fees: the "left with dues" view (FR-FEE-038).
 *
 * The worker, outbox and notification handoffs (the WhatsApp confirmation and join slip, the
 * letter's message, the overdue job, the TC PDF and verification code, the enrolment ending)
 * are proven against the real API in apps/api/tests/api/test_journey_admissions.py.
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
  await page.waitForTimeout(500);
  await expect(page.getByRole("heading", { name: "This page could not be shown" })).toHaveCount(0);
}

test.describe("wave Q4 journey: admissions to leaving (stand-in API)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    const reset = await page.request.post(`${STAND_IN_API}/__e2e/reset`);
    expect(reset.status()).toBe(204);
    await page.setViewportSize({ width: 1366, height: 768 });
    // A day not marked yet counts as unsaved on the attendance screen (XA-05, XA-06): leaving
    // it asks first. The office looked only, so it leaves.
    page.on("dialog", (dialog) => void dialog.accept());
    await signIn(page, "/support", Q4_OFFICE);
    await expect(page).toHaveURL((url) => url.pathname === "/support");
  });

  test("every step from enquiry to leaving is reachable from the navigation", async ({ page }) => {
    await go(page, "Admissions", "/admissions");
    // The desk's follow-ups due view (FR-ENQ-019), which the daily reminder opens.
    await page.getByRole("link", { name: "Follow-ups due", exact: true }).click();
    await expect(page).toHaveURL((url) => url.pathname === "/admissions/today");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    await go(page, "Attendance", "/attendance");
    await go(page, "Board attendance", "/attendance-eligibility");
    await go(page, "Certificates", "/certificates");
    // The TC request log opens from Certificates (FO-09, FR-CERT-044).
    await page.getByRole("main").getByRole("link", { name: "TC requests" }).click();
    await expect(page).toHaveURL((url) => url.pathname === "/certificates/tc-requests");
    await expect(page.getByRole("heading", { level: 1, name: "TC requests" })).toBeVisible();
    await go(page, "Left with dues", "/fees/left-with-dues");
  });

  test("an admitted child shows on the section's register without a reload (FR-ENQ-025)", async ({
    page,
  }) => {
    await go(page, "Attendance", "/attendance");
    await expect(page.getByText(ACADEMICS_TEXT.ravi).first()).toBeVisible();
    await expect(page.getByText(Q4_TEXT.admittedChild)).toHaveCount(0);

    // Admit from the enquiry, placed in 9A with the admission fee (FR-ENQ-024, FR-ENQ-029).
    await go(page, "Admissions", "/admissions");
    await page.goto(`/admissions/enquiries/${ACADEMICS_IDS.enquiry}`);
    await expect(page.getByRole("heading", { level: 1, name: ACADEMICS_TEXT.child })).toBeVisible();
    await page.getByRole("button", { name: "Admit", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: `Admit ${ACADEMICS_TEXT.child}` });
    await dialog.getByLabel("Child's full name").fill(Q4_TEXT.admittedChild);
    await dialog.getByLabel("Date of admission").fill("2026-06-10");
    await dialog.getByLabel("Section (optional)").selectOption(ACADEMICS_IDS.section9A);
    // FR-ENQ-041 (wave F15): the parents' names from the register, so the TC is not blocked.
    await dialog
      .getByLabel("The enquiring parent is the child's")
      .selectOption({ label: "Father" });
    await dialog.getByLabel("Father's name").fill("Synthetic Father Rao");
    await dialog.getByLabel("Take the admission fee now").check();
    await dialog.getByLabel("Fee plan").selectOption(ACADEMICS_IDS.plan);
    await dialog.getByLabel("Amount received (₹)").fill("1000");
    await dialog.getByRole("button", { name: "Admit and create the student" }).click();
    await expect(
      dialog.getByText(`Admission fee receipt ${ACADEMICS_TEXT.receiptNumber}`),
    ).toBeVisible();
    const sent = (await (
      await page.request.get(`${STAND_IN_API}/__e2e/academics/last-admit`)
    ).json()) as Record<string, unknown>;
    expect(sent).toMatchObject({
      father_name: "Synthetic Father Rao",
      mother_name: null,
      guardian_name: null,
    });
    await page.keyboard.press("Escape");

    // Back on the register within the cache's fresh window: the child is listed at once.
    await go(page, "Attendance", "/attendance");
    await expect(page.getByText(Q4_TEXT.admittedChild).first()).toBeVisible();
  });

  test("the overdue TC request count opens the TC request log (FR-CERT-045)", async ({ page }) => {
    await page.goto("/notifications");
    const notice = page.getByRole("link", { name: new RegExp(Q4_TEXT.overdueTitle) }).first();
    await expect(notice).toHaveAttribute("href", "/certificates/tc-requests");
    await notice.click();
    await expect(page).toHaveURL((url) => url.pathname === "/certificates/tc-requests");
    await expect(page.getByRole("heading", { level: 1, name: "TC requests" })).toBeVisible();
    // The overdue request is flagged in the log (FR-CERT-036).
    await expect(page.getByText("Overdue", { exact: false }).first()).toBeVisible();
  });
});
