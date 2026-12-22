import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./support/a11y-helpers";
import { cspViolations } from "./support/marketing";
import { PHONE_IDS, PHONE_PRINCIPAL, PHONE_TEACHER, childName } from "./support/phone-api";
import { settle } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * Wave V1-4 (docs/03 §3.153): what loads on demand on a slow, patchy line. A part whose script does
 * not arrive (the line dropped, or a release took the old file away) says how to go on in its own
 * place, and what was typed stays. Needs E2E_STAND_IN=1.
 */

const STAND_IN = process.env.E2E_STAND_IN === "1";
const STAND_IN_API = `http://localhost:${API_PORT}`;
const CHUNKS = "**/_next/static/chunks/**";

async function start(page: Page, subject: string, path: string) {
  expect((await page.request.post(`${STAND_IN_API}/__e2e/reset`)).status()).toBe(204);
  await signIn(page, "/support", subject);
  await expect(page).toHaveURL((url) => url.pathname === "/support");
  await page.goto(path);
  await settle(page);
}

test.describe("parts that load on demand (stand-in API)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test("a panel whose script is gone says so, the marks typed beside it stay, Try again brings it (FR-SHW-063)", async ({
    page,
  }) => {
    const violations = cspViolations(page);
    await start(page, PHONE_TEACHER, "/support");
    // From here on every script the page asks for later is missing.
    let missing = true;
    let asked = 0;
    await page.goto("/marks");
    const exam = page.getByLabel("Exam", { exact: true });
    await expect(exam.locator(`option[value="${PHONE_IDS.exam}"]`)).toBeAttached();
    await page.route(CHUNKS, (route) => {
      if (!missing) return route.fallback();
      asked += 1;
      return route.fulfill({ status: 404, body: "" });
    });
    await exam.selectOption(PHONE_IDS.exam);
    await page.getByLabel("Subject", { exact: true }).selectOption("Mathematics");
    const mark = page.getByLabel(`Marks of ${childName(1)}`, { exact: true });
    await mark.fill("42");
    const notice = page
      .getByRole("alert")
      .filter({ hasText: "This part of the page did not load" });
    await expect(notice).toBeVisible();
    await expect(notice).toContainText("Check your internet connection, then try again");
    expect(asked).toBeGreaterThan(0);
    missing = false;
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(notice).toHaveCount(0);
    await expect(page.locator('input[type="file"]')).toBeAttached();
    await expect(mark).toHaveValue("42");
    expect(violations).toEqual([]);
  });

  test("the first answer about the person comes with the page, not from a second trip (FR-SHW-064)", async ({
    page,
  }) => {
    await start(page, PHONE_PRINCIPAL, "/support");
    const trips: string[] = [];
    page.on("request", (request) => {
      const { pathname } = new URL(request.url());
      if (pathname.startsWith("/bff/api/v1/")) trips.push(pathname.slice("/bff/api/v1".length));
    });
    await page.goto("/attendance");
    await expect(page.getByLabel("Section", { exact: true })).toBeEnabled();
    expect(trips).toContain("/sections");
    expect(trips).not.toContain("/me");
  });
});
