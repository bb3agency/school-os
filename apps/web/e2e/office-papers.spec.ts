import { expect, test, type Page, type Request } from "@playwright/test";
import { expectNoAxeViolations, expectNoHorizontalOverflow } from "./support/a11y-helpers";
import { FIXTURE_IDS, installFixtures } from "./support/layout-fixtures";
import { settle, signInAs } from "./support/responsive";

/**
 * Certificates at the counter and on the principal's phone (wave N1-2; FR-FIT-021..029). The
 * canned stand-in signs in (E2E_STAND_IN=1); the browser's reads are answered by the layout
 * fixtures (long synthetic names), so the same screens are checked with the hard cases. What the
 * API prints is checked in apps/api/tests/certificates/test_office_papers.py and test_pdf.py.
 */
test.describe.configure({ mode: "parallel" });

const NEW = `/students/${FIXTURE_IDS.student}/certificates/new`;

async function open(page: Page, path: string) {
  await installFixtures(page);
  await signInAs(page, "/support", "clerk");
  await page.goto(path);
  await settle(page);
}

const SHOTS = process.env.E2E_SHOTS;
async function shot(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

for (const [width, height] of [
  [1366, 768],
  [375, 812],
] as const) {
  test.describe(`${width}x${height}`, () => {
    test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");
    test.use({ viewport: { width, height } });

    test("FR-FIT-023: the clerk sees what the Aadhaar centre wants, and issues", async ({
      page,
    }) => {
      await open(page, `${NEW}?type=bonafide`);
      await page.getByRole("button", { name: "Hide" }).first().click(); // a maintenance notice
      await page.getByLabel("Purpose", { exact: true }).selectOption("aadhaar_update");
      await expect(page.getByText(/only on UIDAI's own form/)).toBeVisible();
      await shot(page, `issue-bonafide-${width}`);
      if (width === 1366) {
        // What it prints and the button that issues it fit one screen of an office PC.
        await expect(page.getByRole("button", { name: "Issue certificate" })).toBeInViewport();
      }
      await expectNoHorizontalOverflow(page, NEW);
      await expectNoAxeViolations(page, NEW);
    });

    test("FR-FIT-022: the earlier years of a study certificate are typed or counted back", async ({
      page,
    }) => {
      await open(page, `${NEW}?type=study`);
      await page.getByRole("button", { name: /Fill 2 years, counting back/ }).click();
      await expect(page.getByLabel("Class in 2024-25")).toHaveValue("Class 8");
      await page.getByLabel("Class in 2024-25").fill("Class 7");
      const posted = page.waitForRequest(
        (request: Request) =>
          request.method() === "POST" && request.url().endsWith("/certificates"),
      );
      await page.getByRole("button", { name: "Issue certificate" }).click();
      expect((await posted).postDataJSON()).toMatchObject({
        certificate_type: "study",
        inputs: { class_in_2024: "Class 7", class_in_2025: "Class 9" },
      });
      await expectNoHorizontalOverflow(page, NEW);
      await shot(page, `issue-study-${width}`);
    });

    test("FR-FIT-029: the clerk finds a child on Certificates and prints several together", async ({
      page,
    }) => {
      await open(page, "/certificates?status=issued");
      const boxes = page.getByRole("checkbox", { name: /^Select .* certificate/ });
      await boxes.nth(0).check();
      await boxes.nth(1).check();
      const together = page.getByRole("link", { name: "Print 2 certificates together" });
      await expect(together).toHaveAttribute("href", /\/certificates\/print\?id=.+&id=.+/);
      await shot(page, `list-${width}`);
      const find = page.getByRole("combobox", { name: "Find the student" });
      await find.fill("synth");
      await page
        .getByRole("listbox", { name: "Matching students" })
        .getByRole("option")
        .first()
        .click();
      await expect(page).toHaveURL(/student_id=/);
      await expectNoHorizontalOverflow(page, "/certificates");
    });

    test("FR-FIT-021: the paper is chosen for one print", async ({ page }) => {
      await open(page, "/certificates?status=issued");
      await page
        .getByRole("link", { name: /Bonafide certificate BC/ })
        .first()
        .click();
      await page.getByLabel("Paper", { exact: true }).selectOption("half");
      await page.getByRole("switch", { name: "Box for a photograph" }).click();
      await expect(page.getByRole("link", { name: /Print it this way/ })).toHaveAttribute(
        "href",
        /paper=half&photo=true$/,
      );
      await expectNoHorizontalOverflow(page, "/certificates/[id]");
      await expectNoAxeViolations(page, "/certificates/[id]");
      await shot(page, `certificate-${width}`);
    });
  });
}
