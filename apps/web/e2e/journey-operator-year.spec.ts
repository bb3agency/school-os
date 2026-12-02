import { expect, test } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { SUBSCRIPTION } from "./support/ops-api";
import { measure, problems, settle } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * Journey: an operator's year (wave Y1-4; docs/03 §3.113; the books are kept by
 * apps/api/tests/platform/test_journey_operator_year.py). The dashboard's overdue number opens the
 * overdue invoices, and a cancellation is taken back on the subscription's page. Synthetic
 * control-plane data only. Needs E2E_STAND_IN=1.
 */
test.describe("operator's year (stand-in IdP)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    const reset = await page.request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
    await page.setViewportSize({ width: 1366, height: 768 });
  });

  test("the overdue number opens the overdue invoices (FR-PYR-007)", async ({ page }) => {
    await signIn(page, "/platform", "operator-1");
    await expect(page.getByText("1 invoice is overdue")).toBeVisible();
    await page.getByRole("link", { name: "Open invoices" }).click();
    await expect(page).toHaveURL(/\/platform\/invoices\?overdue=true$/);
    await expect(page.getByRole("checkbox", { name: "Overdue" })).toBeChecked();
    await settle(page);
    await expectNoAxeViolations(page, "overdue invoices");
    await page.goto("/platform/schools?no_subscription=true");
    await expect(page.getByRole("checkbox", { name: "No subscription" })).toBeChecked();
    for (const width of [1366, 375]) {
      await page.setViewportSize({ width, height: 800 });
      await settle(page);
      expect(problems(await measure(page)), `schools at ${width} px`).toEqual([]);
    }
  });

  test("a pending cancellation is taken back (FR-PYR-005)", async ({ page }) => {
    let kept = 0;
    const path = `/bff/api/v1/platform/subscriptions/${SUBSCRIPTION.id}`;
    await page.route(
      (url) => url.pathname === path || url.pathname === `${path}/keep`,
      (route) => {
        if (route.request().method() === "POST") kept += 1;
        return route.fulfill({
          contentType: "application/json",
          body: JSON.stringify({ ...SUBSCRIPTION, cancel_at_period_end: kept === 0 }),
        });
      },
    );
    await signIn(page, `/platform/subscriptions/${SUBSCRIPTION.id}`, "operator-1");
    await page.getByRole("button", { name: "Keep subscription" }).click();
    const dialog = page.getByRole("dialog", { name: "Keep this subscription?" });
    await settle(page);
    await expectNoAxeViolations(page, "keep dialog");
    await dialog.getByRole("button", { name: "Keep subscription" }).click();
    await expect(page.getByRole("button", { name: "Cancel subscription" })).toBeVisible();
    expect(kept).toBe(1);
  });
});
