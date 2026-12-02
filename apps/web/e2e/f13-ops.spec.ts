import { expect, test, type Page, type Route } from "@playwright/test";
import { expectFocusRing, expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { measure, problems, settle } from "./support/responsive";
import { OPS_IDS } from "./support/ops-api";
import { API_PORT } from "./support/stand-in";

/**
 * Wave F13 (lead decision D99; FR-PLT-113, FR-PLT-114): the restore drill page in the operator
 * console. Drills list → one restore drill (facts, RPO and RTO against targets, every check),
 * by keyboard; not found; and an operator without `platform.drills.read`. The stand-in platform
 * owner reads drills and incidents and the stand-in serves the drill (support/ops-api.ts; T1,
 * D100); only the last case cans the client-side /platform/me with page.route to take
 * `platform.drills.read` away. Control-plane data only (labels, times and check codes;
 * synthetic). WCAG 2.2 AA axe and no layout problems at 1366×768. Needs E2E_STAND_IN=1, like
 * the other signed-in suites.
 */

const OPERATOR = "operator-1";
const OP_ID = "0192f3a4-0000-7000-8000-0000000000f1";
const DRILL_ID = OPS_IDS.restoreDrill;
const MISSING_ID = "0192f3a4-0000-7000-8000-0000000d7999";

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
        roles: ["platform_engineer"],
        permissions,
        step_up_fresh: true,
      }),
  );
}

async function expectLayout(page: Page, label: string) {
  expect(problems(await measure(page)), `${label} layout`).toEqual([]);
}

test.describe("wave F13 restore drill page (stand-in API)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    const reset = await page.request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
    await page.setViewportSize({ width: 1366, height: 768 });
  });

  test("drills list → one restore drill by keyboard (FR-PLT-113)", async ({ page }) => {
    await signIn(page, "/platform/drills", OPERATOR);
    await expect(page.getByRole("heading", { level: 1, name: "Drills" })).toBeVisible();
    const link = page.getByRole("link", { name: /^Open restore drill of/ });
    await expect(link).toBeVisible();
    await expectNoAxeViolations(page, "drills list");

    await link.focus();
    await expectFocusRing(link, "restore drill link");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/platform/drills/restore/${DRILL_ID}$`));
    await expect(page.getByRole("heading", { level: 1, name: /^Restore of/ })).toBeVisible();
    await settle(page);
    await expect(page.getByText("275 of 240 min")).toBeVisible();
    await expect(page.getByText("Missed")).toBeVisible();
    await expect(page.getByText("Application health on the copy")).toBeVisible();
    await expect(page.getByText("by you")).toBeVisible();
    await expectNoAxeViolations(page, "restore drill page");
    await expectLayout(page, "restore drill page");

    // The breadcrumb leads back to the list.
    await page.getByRole("main").getByRole("link", { name: "Drills", exact: true }).click();
    await expect(page).toHaveURL(/\/platform\/drills$/);
  });

  test("the stand-in owner sees Drills and Incidents in the nav, with data (T1, D100)", async ({
    page,
  }) => {
    await signIn(page, "/platform", OPERATOR);
    const nav = page.getByRole("navigation").first();
    await expect(nav.getByRole("link", { name: "Drills", exact: true })).toBeVisible();
    await nav.getByRole("link", { name: "Incidents", exact: true }).click();
    await expect(page).toHaveURL(/\/platform\/incidents$/);
    await expect(
      page.getByText("Synthetic: a misconfigured backup bucket was readable for two hours."),
    ).toBeVisible();
  });

  test("an unknown drill says not found with the way back (FR-PLT-114)", async ({ page }) => {
    await signIn(page, `/platform/drills/restore/${MISSING_ID}`, OPERATOR);
    await expect(page.getByText("Restore drill not found")).toBeVisible();
    await expectNoAxeViolations(page, "restore drill not found");
    await page.getByRole("link", { name: "Back to Drills" }).click();
    await expect(page).toHaveURL(/\/platform\/drills$/);
  });

  test("without platform.drills.read the page says so and asks nothing (FR-PLT-114)", async ({
    page,
  }) => {
    await cannedMe(page, ["platform.incidents.read"]);
    const asked: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/bff/api/v1/platform/restore-drills/")) asked.push(request.url());
    });
    await signIn(page, `/platform/drills/restore/${DRILL_ID}`, OPERATOR);
    await expect(page.getByText("You cannot see restore drills")).toBeVisible();
    await expectNoAxeViolations(page, "restore drill no permission");
    expect(asked).toEqual([]);
  });
});
