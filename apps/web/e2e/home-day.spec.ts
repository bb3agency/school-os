import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import {
  HOME_CLERK,
  HOME_IDS,
  HOME_OFFICE,
  HOME_OWNER,
  HOME_PRINCIPAL,
  type homeState,
} from "./support/home-api";
import { measure, problems, settle, smallTouchTargets } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * Wave N1-7 (lead decision D114, docs/03 §3.132): the first two minutes of a school day. The owner's
 * evening on a phone, the principal's and the clerk's menu, the clerk while the phone rings, and a
 * circular that came as a photo. Canned API e2e/support/home-api.ts; synthetic data only. Needs
 * E2E_STAND_IN=1.
 */

const STAND_IN = process.env.E2E_STAND_IN === "1";
const STAND_IN_API = `http://localhost:${API_PORT}`;

// The menu people start with: folded (the other specs show it whole, playwright.config.ts).
test.use({ storageState: { cookies: [], origins: [] } });

async function open(page: Page, subject: string, path: string) {
  expect((await page.request.post(`${STAND_IN_API}/__e2e/reset`)).status()).toBe(204);
  await signIn(page, "/support", subject);
  await page.goto(path);
  await settle(page);
}

test.describe("wave N1-7: the day at a glance and finding things (stand-in API)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.describe("on a phone", () => {
    test.use({ viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true });

    test("the owner's evening on one screen, nothing opened (FR-FIT-124..127)", async ({
      page,
    }) => {
      await open(page, HOME_OWNER, "/");
      const hide = page.getByRole("button", { name: /^Hide/ });
      if (await hide.count()) await hide.first().tap();
      const card = page.getByRole("region", { name: "The school today" });
      await expect(card).toContainText("1,102 of 1,180");
      for (const answer of [
        "₹1,84,500",
        "₹12,40,000",
        "2 corrections, 1 certificate",
        "2 tasks late",
      ]) {
        await expect(card.getByText(answer)).toBeInViewport();
      }
      // The bottom bar covers the last 57 px: the answers stand above it.
      const late = await card.getByText("2 tasks late").boundingBox();
      expect((late?.y ?? 999) + (late?.height ?? 0)).toBeLessThan(667 - 57);
      expect(problems(await measure(page)), "home layout").toEqual([]);
      expect(await page.evaluate(smallTouchTargets), "targets under 44 px").toEqual([]);
      await expectNoAxeViolations(page, "owner home");
    });

    test("the principal's menu is one screen, not a hundred rows (FR-FIT-132)", async ({
      page,
    }) => {
      await open(page, HOME_PRINCIPAL, "/");
      await page.getByRole("button", { name: "Menu", exact: true }).tap();
      const menu = page.getByRole("navigation", { name: "Main" });
      const daily = menu.getByRole("list", { name: "Every day" });
      await expect(daily.getByRole("link", { name: "Correction requests" })).toBeVisible();
      expect(await menu.getByRole("link").count()).toBeLessThanOrEqual(12);
      await menu.getByRole("button", { name: "Fees" }).tap();
      await expect(menu.getByRole("link", { name: "Fee dues" })).toBeVisible();
      await expectNoAxeViolations(page, "folded menu");
    });
  });

  test("the phone rings: a name, a receipt number, a circular, a page by its own word (FR-FIT-133)", async ({
    page,
  }) => {
    await open(page, HOME_CLERK, "/");
    const box = page.getByRole("combobox", { name: "Search or jump to" });
    // Ctrl+K, three letters, Enter: the child's page, not a menu page with the same letters.
    await page.keyboard.press("Control+k");
    await box.fill("sai");
    await expect(page.getByRole("option")).toHaveCount(1);
    await expect(page.getByRole("option")).toContainText("Synthetica Sai Teja");
    await expectNoAxeViolations(page, "search");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL((url) => url.pathname === `/students/${HOME_IDS.student}`);

    await page.keyboard.press("Control+k");
    await box.fill("receipt 412");
    await expect(page.getByRole("option", { name: /RCT\/2026-27\/000412/ })).toContainText(
      "Synthetica Sai Teja",
    );
    await box.fill("nominal deo");
    await expect(page.getByRole("group", { name: "Documents" })).toContainText(
      "SSC nominal rolls: correction of names",
    );
    await box.fill("bonafide");
    await expect(page.getByRole("option").first()).toContainText("Certificates");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL((url) => url.pathname === "/certificates");
  });

  test("a photo of a circular gets a person and a last day (FR-FIT-128)", async ({ page }) => {
    await open(page, HOME_OFFICE, "/circulars");
    await expect(page.getByRole("link", { name: "Add a circular" })).toBeVisible();
    await page.getByRole("link", { name: "SSC nominal rolls: correction of names" }).click();
    await page.getByRole("combobox", { name: "Give it to" }).selectOption(HOME_IDS.clerk);
    await page.getByRole("textbox", { name: "Due date" }).fill("15/12/2099");
    await expectNoAxeViolations(page, "circular photo");
    await page.getByRole("button", { name: "Give it to someone" }).click();
    await expect(page.getByText("Synthetica Clerk Lakshmi").first()).toBeVisible();
    const state = (await (
      await page.request.get(`${STAND_IN_API}/__e2e/home/state`)
    ).json()) as ReturnType<typeof homeState>;
    expect(state.given).toBe(true);
    // It is no longer among those nobody deals with.
    await page.goto("/circulars");
    await expect(page.getByText("Every circular is dealt with")).toBeVisible();
    await page.getByText("All", { exact: true }).click();
    await expect(page.getByRole("row", { name: /SSC nominal rolls/ })).toContainText(
      "Synthetica Clerk Lakshmi",
    );
  });
});
