import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { STORAGE_PATH } from "./support/journey-api";
import { PEOPLE_OWNER, PEOPLE_PRINCIPAL, PEOPLE_TEXT } from "./support/people-api";
import { API_PORT } from "./support/stand-in";

/**
 * Journey Q4-3, people and compliance (wave Q4, lead decisions D103), driven from the shell
 * navigation the way the principal and the owner drive it (stand-in IdP and canned API,
 * E2E_STAND_IN=1; synthetic data only):
 *
 * 1. The staff register is off: its menu entry is hidden, and the switch has its own entry,
 *    "Staff register settings" (FR-STF-001, FR-STF-039; D103). The principal switches it on and
 *    the register's entry appears without a reload (the shell is rendered again); the register
 *    lists people with and without a login (FR-STF-003..005), its trainings (FR-STF-020) and
 *    safety checks (FR-STF-010) tabs open.
 * 2. Compliance: certificates (FC-01), safety checks (FC-09), policies (FC-10), committees
 *    (FC-05) and the wellbeing checklist (FR-WEL) open from the menu; the wellbeing referral
 *    register stays off by default (FR-WEL-031).
 * 3. The CBSE disclosure (US-2901) and the go-live checklist, whose staff register step counts
 *    the register (FR-ONB-031), and the weekly brief (FR-BRF-001).
 * 4. The owner: the switch is offered, the register is not (no `staff.read`; ADR-0067 decision 6
 *    waits on an owner decision), and the go-live step says so.
 *
 * The hand-offs behind these screens (invitation accepted notices, the policy acknowledgement of
 * the exact version, the 90/60/30/7/0-day certificate reminders through beat, the disclosure's
 * render through the outbox and its public page, the brief's small cells) are proved against the
 * real API in apps/api/tests/api/test_journey_people.py.
 */

const main = (page: Page) => page.getByRole("navigation", { name: "Main" });

async function settled(page: Page, label: string) {
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Loading…")).toHaveCount(0);
  await expect(page.getByText("Something went wrong", { exact: false })).toHaveCount(0);
  await expectNoAxeViolations(page, label);
}

/** A shell nav link opens its screen: the URL, a heading, and no screen left loading. */
async function openFromNav(page: Page, name: string, path: RegExp) {
  const link = main(page).getByRole("link", { name, exact: true });
  await expect(link, `nav entry "${name}"`).toBeVisible();
  await link.click();
  await expect(page).toHaveURL(path);
  await settled(page, name);
}

test.describe.serial("journey Q4-3: people and compliance (D103)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeAll(async ({ request }) => {
    const reset = await request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
  });

  test.beforeEach(async ({ page }) => {
    await page.route(`**${STORAGE_PATH}`, (route) => route.fulfill({ status: 204 }));
  });

  test("the principal switches the staff register on and reaches it from the menu (FR-STF-001, FR-STF-039)", async ({
    page,
  }) => {
    await signIn(page, "/go-live", PEOPLE_PRINCIPAL);
    await expect(main(page)).toBeVisible();
    await settled(page, "go-live (register off)");
    await expect(main(page).getByRole("link", { name: "Staff register", exact: true })).toHaveCount(
      0,
    );

    await openFromNav(page, "Staff register settings", /\/staff-register\/settings$/);
    const toggle = page.getByRole("switch", { name: /Keep the staff register in SchoolOS/ });
    await expect(toggle).not.toBeChecked();
    await toggle.click();
    await expect(toggle).toBeChecked();
    // The shell is rendered again: the register's entry appears without a reload.
    await openFromNav(page, "Staff register", /\/staff-register$/);
    await expect(page.getByRole("link", { name: PEOPLE_TEXT.driver })).toBeVisible();
    await expect(page.getByRole("link", { name: PEOPLE_TEXT.teacher })).toBeVisible();
    await expect(page.getByText("No login")).toBeVisible();

    const tabs = page.getByRole("navigation", { name: "Staff register sections" });
    await tabs.getByRole("link", { name: "Trainings" }).click();
    await expect(page).toHaveURL(/\/staff-register\/trainings$/);
    await settled(page, "staff trainings");
    await page
      .getByRole("navigation", { name: "Staff register sections" })
      .getByRole("link", { name: "Safety checks" })
      .click();
    await expect(page).toHaveURL(/\/staff-register\/safety$/);
    await settled(page, "staff safety");
  });

  test("the principal reaches compliance, wellbeing, the disclosure, go-live and the brief (FC-01, FC-05, FC-09, FC-10, FR-WEL-031)", async ({
    page,
  }) => {
    await signIn(page, "/compliance", PEOPLE_PRINCIPAL);
    await expect(main(page)).toBeVisible();
    await openFromNav(page, "Compliance certificates", /\/compliance$/);
    await openFromNav(page, "Safety checks", /\/compliance\/checks$/);
    await openFromNav(page, "Policies", /\/compliance\/policies$/);
    await openFromNav(page, "Committees", /\/compliance\/committees$/);
    await openFromNav(page, "Student wellbeing", /\/compliance\/wellbeing$/);
    // ADR-0062: the referral register is off by default; the principal may switch it on.
    await openFromNav(page, "Wellbeing referrals", /\/compliance\/wellbeing\/referrals$/);
    await expect(page.getByText("The referral register is off")).toBeVisible();

    await openFromNav(page, "CBSE disclosure", /\/settings\/disclosure$/);
    await openFromNav(page, "Go-live checklist", /\/go-live$/);
    const step = page
      .getByRole("listitem")
      .filter({ has: page.getByRole("heading", { name: "Staff register filled in" }) });
    await expect(step).toContainText("Done");
    await expect(step).toContainText("2 people working · 1 teaching");
    await openFromNav(page, "Weekly brief", /\/brief$/);
  });

  test("the owner is offered the switch but not the register (ADR-0067 decision 6, owner decision open)", async ({
    page,
  }) => {
    await signIn(page, "/go-live", PEOPLE_OWNER);
    await expect(main(page)).toBeVisible();
    await settled(page, "go-live (owner)");
    await expect(main(page).getByRole("link", { name: "Staff register", exact: true })).toHaveCount(
      0,
    );
    await expect(
      main(page).getByRole("link", { name: "Staff register settings", exact: true }),
    ).toBeVisible();
    await openFromNav(page, "Staff register settings", /\/staff-register\/settings$/);
    await expect(
      page.getByRole("switch", { name: /Keep the staff register in SchoolOS/ }),
    ).toBeChecked();
    await openFromNav(page, "Go-live checklist", /\/go-live$/);
    const step = page
      .getByRole("listitem")
      .filter({ has: page.getByRole("heading", { name: "Staff register filled in" }) });
    await expect(step).toContainText("Not visible to you");
    await openFromNav(page, "Weekly brief", /\/brief$/);
  });
});
