import { expect, test, type Page, type Route } from "@playwright/test";
import { expectFocusRing, expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { measure, problems, settle } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * Wave F13 (lead decision D99; FR-PLT-113, FR-PLT-114): the restore drill page in the operator
 * console. Drills list → one restore drill (facts, RPO and RTO against targets, every check),
 * by keyboard; not found; and an operator without `platform.drills.read`. The operator's
 * client-side permissions and the drill reads are canned with page.route (control-plane data
 * only: labels, times and check codes; synthetic). WCAG 2.2 AA axe and no layout problems at
 * 1366×768. Needs E2E_STAND_IN=1, like the other signed-in suites.
 */

const OPERATOR = "operator-1";
const OP_ID = "0192f3a4-0000-7000-8000-0000000000f1";
const DRILL_ID = "0192f3a4-0000-7000-8000-0000000d7001";
const MISSING_ID = "0192f3a4-0000-7000-8000-0000000d7999";
const CHECKS = [
  "alembic_revision",
  "row_counts",
  "rls_forced",
  "no_bypassrls",
  "audit_chains",
  "tenant_isolation",
  "app_health",
] as const;
const DRILL = {
  id: DRILL_ID,
  environment: "staging",
  host_label: null,
  backup_point_at: "2026-11-10T04:50:00Z",
  failure_at: "2026-11-10T04:55:00Z",
  restore_started_at: "2026-11-10T05:00:00Z",
  restore_finished_at: "2026-11-10T09:30:00Z",
  checks: { ...Object.fromEntries(CHECKS.map((c) => [c, "pass"])), app_health: "skipped" },
  result: "failed",
  rpo_minutes: 5,
  rto_minutes: 275,
  rpo_target_minutes: 15,
  rto_target_minutes: 240,
  rpo_met: true,
  rto_met: false,
  recorded_by: OP_ID,
  created_at: "2026-11-10T10:00:00Z",
};

function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: status >= 400 ? "application/problem+json" : "application/json",
    headers: { "cache-control": "no-store" },
    body: JSON.stringify(body),
  });
}

async function cannedDrills(page: Page, permissions: readonly string[]) {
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
  await page.route(
    (url) => url.pathname === "/bff/api/v1/platform/settings/cert-in-contact",
    (route) => json(route, { current: null }),
  );
  await page.route(
    (url) => url.pathname === "/bff/api/v1/platform/restore-drills",
    (route) => json(route, { data: [DRILL], next_cursor: null }),
  );
  await page.route(
    (url) => url.pathname.startsWith("/bff/api/v1/platform/restore-drills/"),
    (route) =>
      route.request().url().endsWith(DRILL_ID)
        ? json(route, DRILL)
        : json(
            route,
            { type: "about:blank", title: "Not found", status: 404, code: "not_found" },
            404,
          ),
  );
}

async function expectLayout(page: Page, label: string) {
  expect(problems(await measure(page)), `${label} layout`).toEqual([]);
}

test.describe("wave F13 restore drill page (stand-in IdP)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    const reset = await page.request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
    await page.setViewportSize({ width: 1366, height: 768 });
  });

  test("drills list → one restore drill by keyboard (FR-PLT-113)", async ({ page }) => {
    await cannedDrills(page, ["platform.drills.read", "platform.incidents.read"]);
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

  test("an unknown drill says not found with the way back (FR-PLT-114)", async ({ page }) => {
    await cannedDrills(page, ["platform.drills.read"]);
    await signIn(page, `/platform/drills/restore/${MISSING_ID}`, OPERATOR);
    await expect(page.getByText("Restore drill not found")).toBeVisible();
    await expectNoAxeViolations(page, "restore drill not found");
    await page.getByRole("link", { name: "Back to Drills" }).click();
    await expect(page).toHaveURL(/\/platform\/drills$/);
  });

  test("without platform.drills.read the page says so and asks nothing (FR-PLT-114)", async ({
    page,
  }) => {
    await cannedDrills(page, ["platform.incidents.read"]);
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
