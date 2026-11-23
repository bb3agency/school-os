import { expect, test, type Browser, type Page, type TestInfo } from "@playwright/test";
import { ADMITTED, DPO_OWNER } from "./support/privacy-api";
import { DPO_OFFICE, DPO_PRINCIPAL, R3_IDS, R3_STUDENT } from "./support/r3-api";
import { API_PORT } from "./support/stand-in";

/**
 * Journey Q4-4 (wave Q4, D103): the privacy lifecycle, the DPDP pack end to end, driven from the
 * shell navigation the way the office, the principal and the owner drive it (E2E_STAND_IN=1;
 * canned API e2e/support/r3-api.ts and privacy-api.ts; synthetic data only):
 *
 * 1. Every privacy step opens from the shell for the principal: DPDP readiness, notices,
 *    requests and complaints, the breach register, legal holds, consents (docs/17 §5.10); the
 *    office admin does not see legal holds (owner and principal only, ADR-0059).
 * 2. DPDP readiness (FR-DPDP-053..058): the notice given at admission is recorded for a family
 *    admitted after the parents' notice; the "one request handled end to end" item is done as
 *    soon as a complaint is answered and closed (FR-DPDP-016), on coming back to the checklist.
 * 3. A legal hold (FR-DPDP-039..045): the principal asks, the owner approves (a second session);
 *    the erasure plan of an open erasure request then says "held for legal reasons" for that
 *    kind of record; the owner asks to lift it, the principal approves, and the plan says
 *    erasable again.
 *
 * Proven against the real API instead (apps/api/tests/api/test_journey_privacy.py and
 * tests/platform/test_journey_privacy_offboarding.py): notices, Rule 10 consents and their
 * withdrawal, the access report built by the worker from every module, the breach notice
 * pulled from the control plane, the school's full data export, and offboarding (two-person
 * request, purge, keys destroyed, certificate, audit kept).
 */

const STAND_IN = process.env.E2E_STAND_IN === "1";

async function signIn(page: Page, path: string, subject: string) {
  await page.goto(path);
  await page.getByLabel("Subject").fill(subject);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL((url) => url.pathname === path);
}

/** A second person on another browser context (a separate session). */
async function secondPerson(browser: Browser, testInfo: TestInfo): Promise<Page> {
  const context = await browser.newContext({
    ...(testInfo.project.use.baseURL ? { baseURL: testInfo.project.use.baseURL } : {}),
    viewport: { width: 1366, height: 768 },
    locale: "en-IN",
    timezoneId: "Asia/Kolkata",
  });
  return context.newPage();
}

const nav = (page: Page) => page.getByRole("navigation", { name: "Main" });

/** A shell nav link opens its screen: the URL, a heading, and no screen left loading. */
async function openFromNav(page: Page, name: string, path: RegExp) {
  const link = nav(page).getByRole("link", { name, exact: true });
  await expect(link, `nav entry "${name}"`).toBeVisible();
  await link.click();
  await expect(page).toHaveURL(path);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Loading…")).toHaveCount(0);
  await expect(page.getByText("Something went wrong", { exact: false })).toHaveCount(0);
}

/** A checklist item's status badge (the card headed by the item's title). */
function item(page: Page, title: string) {
  return page
    .locator("div")
    .filter({ has: page.getByRole("heading", { name: title, exact: true }) });
}

test.describe.serial("Journey Q4-4: the privacy lifecycle", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    const reset = await page.request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
  });

  test("the principal reaches every privacy step from the shell (docs/17 §5.10, ADR-0059)", async ({
    page,
    browser,
  }, testInfo) => {
    await signIn(page, "/privacy/requests", DPO_PRINCIPAL);
    await openFromNav(page, "DPDP readiness", /\/privacy\/readiness$/);
    await openFromNav(page, "Notices", /\/privacy\/notices$/);
    await openFromNav(page, "Requests and complaints", /\/privacy\/requests$/);
    await openFromNav(page, "Breach register", /\/privacy\/breaches$/);
    await openFromNav(page, "Legal holds", /\/privacy\/holds$/);
    await openFromNav(page, "Consents", /\/consents$/);

    // The checklist links each computed item to the screen where the school does it.
    await page.goto("/privacy/readiness");
    await page.getByRole("link", { name: "Open requests" }).click();
    await expect(page).toHaveURL(/\/privacy\/requests$/);
    await page.goBack();
    await page.getByRole("link", { name: "Open the notices" }).click();
    await expect(page).toHaveURL(/\/privacy\/notices$/);

    // The office admin logs requests but holds are for the owner and the principal only.
    const office = await secondPerson(browser, testInfo);
    try {
      await signIn(office, "/privacy/requests", DPO_OFFICE);
      const menu = nav(office);
      await expect(menu.getByRole("link", { name: "Requests and complaints" })).toBeVisible();
      await expect(menu.getByRole("link", { name: "Legal holds", exact: true })).toHaveCount(0);
    } finally {
      await office.context().close();
    }
  });

  test("readiness: the notice at admission, then a closed complaint completes the test request (FR-DPDP-016, FR-DPDP-058)", async ({
    page,
    browser,
  }, testInfo) => {
    test.setTimeout(90_000);
    await signIn(page, "/privacy/readiness", DPO_PRINCIPAL);
    await expect(page.getByText("1 student admitted after", { exact: false })).toBeVisible();
    const testRequest = item(page, "One request handled end to end");
    await expect(testRequest.getByText("To do", { exact: true }).first()).toBeVisible();

    // The family admitted after the parents' notice: the office records how it was given.
    await page.getByRole("button", { name: `Record : ${ADMITTED.name}`, exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Record the notice for 1 student" });
    await dialog.getByLabel("How").selectOption("paper");
    await dialog.getByRole("button", { name: "Record it" }).click();
    await expect(dialog).toBeHidden();
    await expect(
      page.getByText("Every family admitted after", { exact: false }).first(),
    ).toBeVisible();

    // A complaint is logged by the office and answered by the principal.
    const office = await secondPerson(browser, testInfo);
    let requestPath = "";
    try {
      await signIn(office, "/privacy/requests/new", DPO_OFFICE);
      await office.getByRole("radio", { name: /^Complaint/ }).check();
      await office.getByRole("combobox", { name: "Find the student" }).fill("Synthetica Ravi");
      await office.getByRole("option", { name: new RegExp(R3_STUDENT.name) }).click();
      await office.getByLabel("Who asked").selectOption("mother");
      await office.getByLabel("What they asked").fill("Synthetic: my child's marks were shown.");
      // Someone else decides only once the office has checked who asked (FR-DPDP-005).
      await office.getByRole("radio", { name: "Saw an identity document in person" }).check();
      await office.getByRole("button", { name: "Log the request" }).click();
      await office.getByRole("link", { name: "Open the request" }).click();
      await expect(office).toHaveURL(/\/privacy\/requests\/[0-9a-f-]{36}$/);
      requestPath = new URL(office.url()).pathname;
    } finally {
      await office.context().close();
    }
    await page.goto(requestPath);
    await page.getByRole("button", { name: "Close with this answer" }).click();
    const answer = page.getByRole("dialog", { name: "Close with this answer" });
    await answer.getByLabel("Answer").fill("Synthetic: we have spoken to the class teacher.");
    await answer.getByRole("button", { name: "Close with this answer" }).click();
    await expect(answer).toBeHidden();

    // Back on the checklist (well inside the 30 s cache): the item is done.
    await nav(page).getByRole("link", { name: "DPDP readiness" }).click();
    await expect(page).toHaveURL(/\/privacy\/readiness$/);
    await expect(testRequest.getByText("Done", { exact: true }).first()).toBeVisible();
  });

  test("legal hold: placed and lifted by two holders, the erasure plan follows (FR-DPDP-042, FR-DPDP-045)", async ({
    page,
    browser,
  }, testInfo) => {
    test.setTimeout(120_000);
    const planPath = `/privacy/requests/${R3_IDS.erasureRequest}`;
    const consentsRow = (p: Page) =>
      p.getByRole("row").filter({ hasText: "Optional consents" }).first();

    // The principal opens the erasure request: optional consents can be erased.
    await signIn(page, planPath, DPO_PRINCIPAL);
    await expect(consentsRow(page)).toBeVisible();
    await expect(consentsRow(page)).not.toContainText("Held for legal reasons");

    // The principal asks for a hold on that kind of record.
    await nav(page).getByRole("link", { name: "Legal holds" }).click();
    await expect(page).toHaveURL(/\/privacy\/holds$/);
    await page.getByRole("button", { name: "Place a hold" }).click();
    const place = page.getByRole("dialog", { name: "Place a legal hold" });
    await place.getByText("One kind of record", { exact: true }).click();
    await place.getByRole("combobox", { name: "Kind of record" }).selectOption("consents");
    await place.getByRole("combobox", { name: "Reason" }).selectOption("court_case");
    const review = new Date(Date.now() + 30 * 86_400_000).toISOString().slice(0, 10);
    await place.getByLabel("Review by").fill(review);
    await place.getByRole("button", { name: "Ask for approval" }).click();
    await expect(place).toBeHidden();
    await expect(page.getByText("Waiting for approval")).toBeVisible();
    // The person who asked cannot approve their own hold.
    await expect(page.getByRole("button", { name: /^Approve the hold on/ })).toHaveCount(0);

    // The owner approves it from a second session, then asks to lift it later.
    const owner = await secondPerson(browser, testInfo);
    try {
      await signIn(owner, "/privacy/holds", DPO_OWNER);
      await owner.getByRole("button", { name: "Approve the hold on Optional consents" }).click();
      const approve = owner.getByRole("dialog", { name: "Approve this hold?" });
      await approve.getByRole("button", { name: "Approve" }).click();
      await expect(approve).toBeHidden();
      await expect(owner.getByText("Held", { exact: true })).toBeVisible();
    } finally {
      await owner.context().close();
    }

    // The erasure plan now keeps optional consents for the legal reason.
    await page.goto(planPath);
    await expect(consentsRow(page)).toContainText("Held for legal reasons");

    const lifter = await secondPerson(browser, testInfo);
    try {
      await signIn(lifter, "/privacy/holds", DPO_OWNER);
      await lifter
        .getByRole("button", { name: "Ask to lift the hold on Optional consents" })
        .click();
      const ask = lifter.getByRole("dialog", { name: "Ask to lift this hold?" });
      await ask.getByRole("button", { name: "Ask to lift" }).click();
      await expect(ask).toBeHidden();
      await expect(lifter.getByText("Held, lift waiting")).toBeVisible();
    } finally {
      await lifter.context().close();
    }

    // The principal approves the lift on the holds screen (reached in the app, so the plan read
    // above is still in the page's cache), then goes back to the request the way the office
    // does: the plan is read again and says erasable (FR-DPDP-045).
    await nav(page).getByRole("link", { name: "Legal holds" }).click();
    await expect(page).toHaveURL(/\/privacy\/holds$/);
    await page
      .getByRole("button", { name: "Approve lifting the hold on Optional consents" })
      .click();
    const lift = page.getByRole("dialog", { name: "Lift this hold?" });
    await lift.getByRole("button", { name: "Approve lift" }).click();
    await expect(lift).toBeHidden();
    await expect(page.getByText("Lifted", { exact: true })).toBeVisible();
    await nav(page).getByRole("link", { name: "Requests and complaints" }).click();
    await page.getByRole("link", { name: "PR-2026-0007" }).click();
    await expect(page).toHaveURL(new RegExp(`${planPath}$`));
    await expect(consentsRow(page)).not.toContainText("Held for legal reasons");
  });
});
