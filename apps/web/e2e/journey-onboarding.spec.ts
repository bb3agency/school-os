import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, expectNoHorizontalOverflow, signIn } from "./support/a11y-helpers";
import { IDS, STORAGE_PATH } from "./support/journey-api";
import { ONB_IDS, ONB_OFFICE, ONB_OPERATOR } from "./support/onboarding-api";
import { SLIP_PASSWORD } from "./support/people-sign-in-api";
import { API_PORT } from "./support/stand-in";

/**
 * Journey Q3-1, onboarding and go-live (wave Q3, lead decisions D98), driven as the people who
 * do it, through the shell navigation and each screen's own links (stand-in API,
 * E2E_STAND_IN=1; synthetic data only):
 *
 * 1. The operator provisions a school with the wizard (US-1301, FR-PLT-002), opens its page and
 *    makes it live (FR-PLT-004), then starts its paid plan (US-1304 AC2, FR-PLT-012).
 * 2. The office admin signs in (US-101); the home page shows the go-live checklist (US-4903).
 * 3. The checklist's structure step opens the structure screen; the admin adds the year (as the
 *    current one), a class and a section (US-202, FR-TEN-010..013). Back on the checklist (shell
 *    navigation, no reload) the step is done (FR-ONB-004; the checklist is read again on open).
 * 4. The admin adds a colleague with a role and gets their slip (US-102, FR-ACC-060); the checklist
 *    counts them (FR-ONB-006).
 * 5. The admin imports the class list (US-401, FR-IMP-001..005), the checklist counts the
 *    students (FR-ONB-005), the admin undoes the import within 24 hours (US-401 AC3) and the
 *    checklist goes back to "To do"; the bell has the import's notifications (FR-NOT-001).
 *
 * The cross-module hand-offs behind these steps (owner invitation email, outbox, worker, revert
 * and re-import) are proved over HTTP in apps/api/tests/api/test_journey_onboarding.py.
 */

const CSV = [
  "Admission No,Student Name,Date of Birth,Gender,Class,Remarks,Father's Name,Father Mobile",
  "SYN-2026-101,Synthetica Anjali Devi,03/02/2014,female,6A,,Synthetica Ramana,9999900001",
  "SYN-2026-102,Synthetica Kiran Kumar,04/05/2014,male,6A,,Synthetica Ramana,9999900001",
  "SYN-2026-103,Synthetica Meena Kumari,31/31/2014,female,6B,,,",
].join("\n");

async function screen(page: Page, label: string) {
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Loading…")).toHaveCount(0);
  await expectNoAxeViolations(page, label);
  await expectNoHorizontalOverflow(page, label);
}

/** The shell's own navigation (client-side: the query cache stays, as for a real user). */
async function nav(page: Page, name: string) {
  await page.getByRole("navigation").getByRole("link", { name, exact: true }).first().click();
}

function step(page: Page, title: string) {
  return page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: title }) });
}

test.describe.serial("journey Q3-1: onboarding and go-live (D98)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeAll(async ({ request }) => {
    const reset = await request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
  });

  test.beforeEach(async ({ page }) => {
    await page.route(`**${STORAGE_PATH}`, (route) => route.fulfill({ status: 204 }));
  });

  test("operator: provision the school, make it live, start its plan (US-1301, US-1304)", async ({
    page,
  }) => {
    await signIn(page, "/platform/schools", ONB_OPERATOR);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.getByRole("link", { name: "Provision school" }).first().click();
    await expect(page).toHaveURL(/\/platform\/provision$/);
    await screen(page, "provision wizard");

    const next = page.getByRole("button", { name: "Next" });
    const field = (name: string) => page.locator(`[name="${name}"]`);
    await field("school_name").fill("Synthetica Onboarding School");
    await field("code").fill("synthetica-onb");
    await next.click();
    await expect(page.getByRole("heading", { level: 2, name: "Deployment" })).toBeVisible();
    await next.click();
    await field("owner.display_name").fill("Synthetica Owner");
    await field("owner.email").fill("owner@onboarding.example.test");
    await next.click();
    await field("plan_id").selectOption(ONB_IDS.plan);
    await next.click();
    await field("billing_account.legal_name").fill("Synthetica Education Society");
    await field("billing_account.billing_email").fill("accounts@onboarding.example.test");
    await field("billing_account.address_line1").fill("1 Synthetic Road");
    await field("billing_account.city").fill("Vijayawada");
    await field("billing_account.postal_code").fill("520001");
    await field("billing_account.state_code").fill("37");
    await next.click();
    // The last Next opens the review; nothing is provisioned before the operator confirms it.
    await expect(page.getByRole("heading", { level: 2, name: "Review" })).toBeVisible();
    await expect(page.getByText("Synthetica Onboarding School").first()).toBeVisible();
    await expect(page.getByText("School provisioned")).toHaveCount(0);
    await page.getByRole("button", { name: "Provision school" }).click();
    await expect(page.getByText("School provisioned")).toBeVisible();
    await expect(page.getByText("The owner has been added.")).toBeVisible();
    // FR-ACC-072: nobody typed an id; the operator hands the owner this slip.
    const ownerSlip = page.getByRole("article", { name: "Slip for Synthetica Owner" });
    await expect(ownerSlip.getByText(SLIP_PASSWORD)).toBeVisible();
    await screen(page, "provisioned, the owner's slip");
    page.once("dialog", (dialog) => void dialog.accept());

    await page.getByRole("link", { name: "Open the school's page" }).click();
    await expect(page).toHaveURL(new RegExp(`/platform/schools/${ONB_IDS.tenant}`));
    await expect(
      page.getByRole("heading", { level: 1, name: "Synthetica Onboarding School" }),
    ).toBeVisible();
    await screen(page, "provisioned school");
    await page.getByRole("button", { name: "Go live" }).click();
    const live = page.getByRole("dialog", { name: "Make this school live?" });
    await live.getByRole("button", { name: "Go live" }).click();
    await expect(live).toBeHidden();
    await expect(page.getByRole("button", { name: "Go live" })).toHaveCount(0);

    await page.goto(`/platform/schools/${ONB_IDS.tenant}?tab=subscription`);
    await page
      .getByRole("button", { name: /^Start paid plan/ })
      .first()
      .click();
    const paid = page.getByRole("dialog");
    await paid.getByRole("button", { name: "Start paid plan" }).click();
    await expect(paid).toBeHidden();
    await expect(page.getByRole("button", { name: /^Start paid plan/ })).toHaveCount(0);
  });

  test("office admin: checklist, structure, invite (US-4901..US-4903, US-202, US-102)", async ({
    page,
  }) => {
    // Signed-out visitors to "/" get the welcome page; a deep link goes to sign-in.
    await signIn(page, "/settings/users", ONB_OFFICE);
    await nav(page, "Home");
    await expect(page.getByRole("heading", { name: "Go-live checklist" })).toBeVisible();
    await page.getByRole("link", { name: "Open the checklist" }).click();
    await expect(page).toHaveURL(/\/go-live$/);
    await screen(page, "go-live (new school)");
    const structure = step(page, "Academic year and structure");
    await expect(structure.getByText("To do")).toBeVisible();

    // The step opens the screen that fixes it.
    await structure.getByRole("link", { name: "Set up the structure" }).click();
    await expect(page).toHaveURL(/\/settings\/structure$/);
    await expect(page.getByText("No academic years yet")).toBeVisible();
    await screen(page, "structure (empty)");

    await page.getByRole("button", { name: "Add academic year" }).click();
    const year = page.getByRole("dialog", { name: "Add academic year" });
    await year.getByLabel("Year", { exact: true }).fill("2026-27");
    await year.getByLabel("Starts on").fill("2026-06-01");
    await year.getByLabel("Ends on").fill("2027-04-30");
    await year.getByLabel("Make this the current year").check();
    await year.getByRole("button", { name: "Add year" }).click();
    await expect(year).toBeHidden();
    await expect(page.getByRole("heading", { level: 3, name: "2026-27" })).toBeVisible();

    await page.getByRole("button", { name: "Add class" }).click();
    const klass = page.getByRole("dialog", { name: "Add class" });
    await klass.getByLabel("Class code").fill("6");
    await klass.getByLabel("Name in English").fill("Class 6");
    await klass.getByLabel("Position in lists").fill("6");
    await klass.getByRole("button", { name: "Add class" }).click();
    await expect(klass).toBeHidden();

    await page.getByRole("button", { name: "Add section" }).click();
    const section = page.getByRole("dialog", { name: "Add a section to 2026-27" });
    await section.getByLabel("Class", { exact: true }).selectOption({ label: "Class 6" });
    await section.getByLabel("Section name").fill("A");
    await section.getByRole("button", { name: "Add section" }).click();
    await expect(section).toBeHidden();
    await screen(page, "structure (set up)");

    // Back through the menu, no reload: the checklist is counted again (FR-ONB-004).
    await nav(page, "Go-live checklist");
    await expect(page).toHaveURL(/\/go-live$/);
    await expect(structure.getByText("Done")).toBeVisible();
    await expect(
      structure.getByText(/Current year set · 1 class · 1 section this year/),
    ).toBeVisible();

    // Staff step: add a colleague with a role.
    const staff = step(page, "Staff added and roles given");
    await expect(staff.getByText(/0 people not signed in yet/)).toBeVisible();
    await staff.getByRole("link", { name: "Add staff" }).click();
    await expect(page).toHaveURL(/\/settings\/users$/);
    await page.getByRole("link", { name: "Add a person" }).first().click();
    await expect(page).toHaveURL(/\/settings\/users\/new$/);
    await screen(page, "add a person");
    await page.getByLabel("Full name").fill("Synthetica Colleague");
    await page.getByRole("checkbox", { name: /Office admin/ }).check();
    await page.getByRole("button", { name: "Add this person" }).click();
    await expect(page.getByText("Synthetica Colleague has been added")).toBeVisible();
    await expect(
      page.getByRole("article", { name: "Slip for Synthetica Colleague" }).getByText(SLIP_PASSWORD),
    ).toBeVisible();
    await screen(page, "the new person's slip");

    page.once("dialog", (dialog) => void dialog.accept());
    await nav(page, "Go-live checklist");
    await expect(staff.getByText(/1 person not signed in yet/)).toBeVisible();
  });

  test("office admin: import, the checklist counts it, undo within 24 hours (US-401, FR-ONB-005)", async ({
    page,
  }) => {
    await signIn(page, "/go-live", ONB_OFFICE);
    const students = step(page, "Students imported");
    await expect(students.getByText("No students yet")).toBeVisible();
    await students.getByRole("link", { name: "Import students" }).click();
    await expect(page).toHaveURL(/\/imports$/);
    await screen(page, "imports");

    const chooser = page.waitForEvent("filechooser");
    await page.getByLabel("Spreadsheet file").click();
    await (
      await chooser
    ).setFiles({
      name: "class-6-admissions.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(CSV, "utf8"),
    });
    await page.getByRole("button", { name: "Upload and read the file" }).click();
    await expect(page).toHaveURL(new RegExp(`/imports/${IDS.importNew}$`));
    // FR-IMP-043, FR-IMP-052: the parents come with the list; a number is not an opt-in.
    await expect(page.getByLabel("Field for the column Father Mobile")).toHaveValue("father_phone");
    await expect(page.getByText(/does not sign anyone up for WhatsApp/)).toBeVisible();
    await page.getByRole("button", { name: "Check the rows" }).click();
    await expect(page.getByRole("heading", { name: "Ready to add" })).toBeVisible();
    await expect(page.getByText("Linked to a brother's or sister's parent")).toBeVisible();
    await page.getByLabel("Show", { exact: true }).selectOption("all");
    await expect(page.getByText(/same person as a brother's or sister's parent/)).toBeVisible();
    await screen(page, "import checked with parents");
    await page.getByRole("button", { name: "Add to student records" }).click();
    const commit = page.getByRole("dialog", { name: "Add these rows to student records?" });
    await commit.getByRole("checkbox", { name: /skip the 1 rows with errors/ }).check();
    await commit.getByRole("button", { name: "Add rows" }).click();
    await expect(page.getByRole("heading", { name: "Added to student records" })).toBeVisible();
    await expect(page.getByText(/no parent gets WhatsApp messages yet/)).toBeVisible();

    await nav(page, "Go-live checklist");
    await expect(students.getByText("2 students on the register")).toBeVisible();
    await expect(students.getByText("Done")).toBeVisible();

    // Undo within 24 hours: back to the import from the imports list.
    await nav(page, "Imports");
    await page.locator(`a[href$="/imports/${IDS.importNew}"]`).first().click();
    await expect(page).toHaveURL(new RegExp(`/imports/${IDS.importNew}$`));
    await page.getByRole("button", { name: "Undo this import" }).click();
    const undo = page.getByRole("dialog", { name: "Undo this import?" });
    await undo.getByRole("button", { name: "Undo import" }).click();
    await expect(undo).toBeHidden();
    await expect(page.getByText("Undone").first()).toBeVisible();
    await screen(page, "import undone");

    await nav(page, "Go-live checklist");
    await expect(students.getByText("No students yet")).toBeVisible();
    await expect(students.getByText("To do")).toBeVisible();

    // The bell: what the import raised (FR-NOT-001).
    await page.goto("/notifications");
    await expect(page.getByText("Import added to student records").first()).toBeVisible();
    await screen(page, "notifications");
  });
});
