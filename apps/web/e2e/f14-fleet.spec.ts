import { expect, test, type Page, type Route } from "@playwright/test";
import { expectFocusRing, expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { DEPLOYMENT } from "./support/ops-api";
import { measure, problems, settle } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * Wave F14 (FR-PLT-115..117): the deployment page in the operator console. Fleet list → one
 * deployment (health, versions, key ids, WhatsApp relay), by keyboard; not found; and an
 * operator without `platform.fleet.read`. The stand-in serves the fleet list, the deployment
 * and its relay (support/ops-api.ts); only the last case cans the client-side /platform/me with
 * page.route to take `platform.fleet.read` away. Control-plane data only (synthetic). WCAG 2.2
 * AA axe and no layout problems at 1366×768 and 375 px. Needs E2E_STAND_IN=1.
 */

const OPERATOR = "operator-1";
const OP_ID = "0192f3a4-0000-7000-8000-0000000000f1";
const DEP_ID = DEPLOYMENT.id;
const MISSING_ID = "0192f3a4-0000-7000-8000-0000000de799";

function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: status >= 400 ? "application/problem+json" : "application/json",
    headers: { "cache-control": "no-store" },
    body: JSON.stringify(body),
  });
}

/** The operator's client-side permissions (the server-side layout keeps the stand-in's). */
async function cannedMe(page: Page, permissions: readonly string[]) {
  await page.route(
    (url) => url.pathname === "/bff/api/v1/platform/me",
    (route) =>
      json(route, {
        operator_id: OP_ID,
        roles: ["platform_support"],
        permissions,
        step_up_fresh: true,
      }),
  );
}

async function expectLayout(page: Page, label: string) {
  expect(problems(await measure(page)), `${label} layout`).toEqual([]);
}

test.describe("wave F14 deployment page (stand-in IdP)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    const reset = await page.request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
    await page.setViewportSize({ width: 1366, height: 768 });
  });

  test("fleet list → one deployment by keyboard (FR-PLT-115, FR-PLT-116)", async ({ page }) => {
    await signIn(page, "/platform/fleet", OPERATOR);
    await expect(page.getByRole("heading", { level: 1, name: "Fleet" })).toBeVisible();
    const link = page.getByRole("link", {
      name: `Open deployment details of ${DEPLOYMENT.school_name}`,
    });
    await expect(link).toBeVisible();
    await expectNoAxeViolations(page, "fleet list");

    await link.focus();
    await expectFocusRing(link, "deployment link");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/platform/fleet/${DEP_ID}$`));
    await expect(
      page.getByRole("heading", { level: 1, name: DEPLOYMENT.school_name }),
    ).toBeVisible();
    await settle(page);
    await expect(page.getByText("2026.11.2")).toBeVisible();
    await expect(page.getByText("Upgrade to the target version pending")).toBeVisible();
    await expect(page.getByText("hbk_synthetic_next")).toBeVisible();
    // FR-PLT-132: the stand-in deployment has no ignored-field count yet.
    await expect(
      page
        .getByText("Fields ignored in the last heartbeat")
        .locator("xpath=following-sibling::dd[1]"),
    ).toHaveText("Not reported yet");
    await expect(page.getByText("104857600123")).toBeVisible();
    await expect(page.getByText("SHA256:synthetic-host-key")).toBeVisible();
    await expectNoAxeViolations(page, "deployment page");
    await expectLayout(page, "deployment page");

    await page.setViewportSize({ width: 375, height: 812 });
    await settle(page);
    await expectLayout(page, "deployment page (phone)");
    await page.setViewportSize({ width: 1366, height: 768 });

    // The breadcrumb leads back to the list.
    await page.getByRole("main").getByRole("link", { name: "Fleet", exact: true }).click();
    await expect(page).toHaveURL(/\/platform\/fleet$/);
  });

  test("an unknown deployment says not found with the way back (FR-PLT-117)", async ({ page }) => {
    await signIn(page, `/platform/fleet/${MISSING_ID}`, OPERATOR);
    await expect(page.getByText("Deployment not found")).toBeVisible();
    await expectNoAxeViolations(page, "deployment not found");
    await page.getByRole("link", { name: "Back to Fleet" }).click();
    await expect(page).toHaveURL(/\/platform\/fleet$/);
  });

  test("without platform.fleet.read the page says so and asks nothing (FR-PLT-117)", async ({
    page,
  }) => {
    await cannedMe(page, ["platform.support.read"]);
    const asked: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/bff/api/v1/platform/deployments/")) asked.push(request.url());
    });
    await signIn(page, `/platform/fleet/${DEP_ID}`, OPERATOR);
    await expect(page.getByText("You cannot see the fleet")).toBeVisible();
    await expectNoAxeViolations(page, "deployment no permission");
    expect(asked).toEqual([]);
  });
});
