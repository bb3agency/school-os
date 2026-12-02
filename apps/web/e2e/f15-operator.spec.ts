import { expect, test, type Page, type Route } from "@playwright/test";
import { expectFocusRing, expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { JOB, OPS_IDS, SUBSCRIPTION } from "./support/ops-api";
import { measure, problems, settle } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * Wave F15 (FR-PLT-118..121): the subscription page and the platform job page of the operator
 * console. Subscriptions list → one subscription by keyboard (plan, negotiated price, past-due
 * and grace dates, links to the school, its invoices and its audit events); a job page (an
 * invoice run with its counts); not found for both; and an operator without
 * `platform.subscriptions.read`. The stand-in serves the reads (support/ops-api.ts); only the
 * last case cans the client-side /platform/me with page.route. Control-plane data only
 * (synthetic). WCAG 2.2 AA axe and no layout problems at 1366×768 and 375 px. Needs
 * E2E_STAND_IN=1.
 */

const OPERATOR = "operator-1";
const OP_ID = "0192f3a4-0000-7000-8000-0000000000f1";
const SCHOOL = "Sri Saraswati High School (sshs)";
const MISSING_ID = "0192f3a4-0000-7000-8000-0000000de799";

function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: status >= 400 ? "application/problem+json" : "application/json",
    headers: { "cache-control": "no-store" },
    body: JSON.stringify(body),
  });
}

async function expectLayout(page: Page, label: string) {
  expect(problems(await measure(page)), `${label} layout`).toEqual([]);
}

test.describe("wave F15 operator detail pages (stand-in API)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    const reset = await page.request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
    await page.setViewportSize({ width: 1366, height: 768 });
  });

  test("subscriptions list → one subscription by keyboard (FR-PLT-120)", async ({ page }) => {
    await signIn(page, "/platform/subscriptions", OPERATOR);
    await expect(page.getByRole("heading", { level: 1, name: "Subscriptions" })).toBeVisible();
    const link = page.getByRole("link", { name: `Open subscription details of ${SCHOOL}` });
    await expect(link).toBeVisible();
    await expectNoAxeViolations(page, "subscriptions list");

    await link.focus();
    await expectFocusRing(link, "subscription link");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/platform/subscriptions/${SUBSCRIPTION.id}$`));
    await expect(page.getByRole("heading", { level: 1, name: SCHOOL })).toBeVisible();
    await settle(page);
    await expect(page.getByText("Payment is overdue")).toBeVisible();
    await expect(page.getByText(SUBSCRIPTION.override_reason)).toBeVisible();
    await expect(page.getByRole("link", { name: "Invoices of this school" })).toHaveAttribute(
      "href",
      new RegExp(`/platform/invoices\\?school=${SUBSCRIPTION.tenant_id}$`),
    );
    await expect(page.getByRole("link", { name: "Open the school" })).toBeVisible();
    await expectNoAxeViolations(page, "subscription page");
    await expectLayout(page, "subscription page");

    await page.setViewportSize({ width: 375, height: 812 });
    await settle(page);
    await expectLayout(page, "subscription page (phone)");
    await page.setViewportSize({ width: 1366, height: 768 });

    // The breadcrumb leads back to the list.
    await page.getByRole("main").getByRole("link", { name: "Subscriptions", exact: true }).click();
    await expect(page).toHaveURL(/\/platform\/subscriptions$/);
  });

  test("a draft invoice for one period shows its days first (FR-UX-ERR-005)", async ({ page }) => {
    const sent: Array<{ ifMatch: string | undefined; body: unknown }> = [];
    await page.route(
      (url) => url.pathname === "/bff/api/v1/platform/invoices",
      (route) => {
        const request = route.request();
        if (request.method() !== "POST") return json(route, { data: [], next_cursor: null });
        sent.push({ ifMatch: request.headers()["if-match"], body: request.postDataJSON() });
        return json(
          route,
          {
            id: MISSING_ID,
            tenant_id: SUBSCRIPTION.tenant_id,
            subscription_id: SUBSCRIPTION.id,
            invoice_number: null,
            status: "draft",
            period_start: SUBSCRIPTION.current_period_start,
            period_end: SUBSCRIPTION.current_period_end,
            total_inr: "4718.82",
            lines: [],
            version: 1,
          },
          201,
        );
      },
    );
    await signIn(page, `/platform/subscriptions/${SUBSCRIPTION.id}`, OPERATOR);
    const open = page.getByRole("button", { name: "Create a draft invoice" });
    await open.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "Create a draft invoice" });
    await expect(
      dialog.getByText("The school sees nothing until you issue the draft."),
    ).toBeVisible();
    await settle(page);
    await expectNoAxeViolations(page, "draft invoice dialog");
    await page.setViewportSize({ width: 375, height: 812 });
    await settle(page);
    await expectLayout(page, "draft invoice dialog (phone)");
    await page.setViewportSize({ width: 1366, height: 768 });
    await dialog.getByRole("button", { name: "Create draft" }).click();
    await expect(dialog.getByText("Draft created")).toBeVisible();
    expect(sent).toEqual([
      {
        ifMatch: expect.stringContaining(String(SUBSCRIPTION.version)),
        body: {
          subscription_id: SUBSCRIPTION.id,
          period_start: SUBSCRIPTION.current_period_start,
        },
      },
    ]);
    await expect(dialog.getByRole("link", { name: "Open the draft" })).toHaveAttribute(
      "href",
      new RegExp(`/platform/invoices/${MISSING_ID}$`),
    );
  });

  test("an unknown subscription says not found with the way back (FR-PLT-121)", async ({
    page,
  }) => {
    await signIn(page, `/platform/subscriptions/${MISSING_ID}`, OPERATOR);
    await expect(page.getByText("Subscription not found")).toBeVisible();
    await expectNoAxeViolations(page, "subscription not found");
    await page.getByRole("link", { name: "Back to Subscriptions" }).click();
    await expect(page).toHaveURL(/\/platform\/subscriptions$/);
  });

  test("without platform.subscriptions.read the page says so and asks nothing (FR-PLT-121)", async ({
    page,
  }) => {
    await page.route(
      (url) => url.pathname === "/bff/api/v1/platform/me",
      (route) =>
        json(route, {
          operator_id: OP_ID,
          roles: ["support_agent"],
          permissions: ["platform.tenants.read", "platform.support.read"],
          step_up_fresh: true,
        }),
    );
    const asked: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/bff/api/v1/platform/subscriptions/")) asked.push(request.url());
    });
    await signIn(page, `/platform/subscriptions/${OPS_IDS.subscription}`, OPERATOR);
    await expect(page.getByText("You cannot see subscriptions")).toBeVisible();
    await expectNoAxeViolations(page, "subscription no permission");
    expect(asked).toEqual([]);
  });

  test("a platform job shows its task, status and counts (FR-PLT-118..119)", async ({ page }) => {
    await signIn(page, `/platform/jobs/${JOB.id}`, OPERATOR);
    await expect(page.getByRole("heading", { level: 1, name: "Invoice run" })).toBeVisible();
    await settle(page);
    await expect(page.getByText("Finished", { exact: true }).first()).toBeVisible();
    await expect(page.getByText("Draft invoices made")).toBeVisible();
    await expect(page.getByText(JOB.idempotency_key)).toBeVisible();
    await expectNoAxeViolations(page, "job page");
    await expectLayout(page, "job page");
    await page.setViewportSize({ width: 375, height: 812 });
    await settle(page);
    await expectLayout(page, "job page (phone)");
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.getByRole("link", { name: "Open invoices" }).click();
    await expect(page).toHaveURL(/\/platform\/invoices$/);
  });

  test("an unknown job says not found and who can open a job (FR-PLT-119)", async ({ page }) => {
    await signIn(page, `/platform/jobs/${MISSING_ID}`, OPERATOR);
    await expect(page.getByText("Job not found")).toBeVisible();
    await expectNoAxeViolations(page, "job not found");
    await page.getByRole("link", { name: "Back to the dashboard" }).click();
    await expect(page).toHaveURL(/\/platform$/);
  });
});
