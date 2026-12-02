import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./support/a11y-helpers";

/**
 * The feel of the app in a real browser (docs/17 §5.5; FR-UI-040..045): what moves after a pointer
 * press, what must not after a key press or under reduced motion, and content that arrives where
 * its placeholder stood. Needs E2E_STAND_IN=1.
 */

const standIn = process.env.E2E_STAND_IN === "1";
test.skip(!standIn, "needs the stand-in IdP and API (E2E_STAND_IN=1)");

/** Records every script-played animation: the element's tag or role, its properties, its length. */
async function recordMotion(page: Page) {
  await page.addInitScript(() => {
    const log: string[] = [];
    (window as unknown as { motionLog: string[] }).motionLog = log;
    const original = Element.prototype.animate;
    Element.prototype.animate = function animate(frames, options) {
      const properties = (Array.isArray(frames) ? frames : [])
        .flatMap((frame) => Object.keys(frame))
        .filter((name, index, all) => all.indexOf(name) === index)
        .join("+");
      const duration = typeof options === "object" ? options.duration : options;
      const what = this.getAttribute("role") ?? this.tagName.toLowerCase();
      log.push(`${what} ${properties} ${String(duration)}`);
      return original.call(this, frames, options);
    };
  });
}
const motion = (page: Page) =>
  page.evaluate(() => {
    const { motionLog } = window as unknown as { motionLog: string[] };
    return motionLog.splice(0);
  });

/** An office admin whose home has numbers, work rows and the go-live card (f3-api.ts). */
async function openHome(page: Page) {
  await signIn(page, "/support", "f3-office");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Good");
}

test("pages and menus move after a pointer press, never after a key press (FR-UI-041, FR-UI-042)", async ({
  page,
}) => {
  await recordMotion(page);
  await openHome(page);
  await motion(page);

  // A page by pointer: one 120ms fade of the page, the sidebar stands still.
  const menu = page.getByRole("navigation", { name: "Main" });
  await menu.getByRole("link", { name: "Students", exact: true }).click();
  await expect(page).toHaveURL((url) => url.pathname === "/students");
  await expect.poll(() => motion(page)).toContain("div opacity 120");

  // The same by keyboard: nothing.
  await menu.getByRole("link", { name: "Home", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Good");
  expect((await motion(page)).filter((entry) => entry.startsWith("div opacity"))).toEqual([]);

  // A menu by pointer leaves in 120ms; Escape closes it at once.
  const preferences = page.getByRole("button", { name: "Your preferences" });
  await preferences.click();
  await page.getByRole("menuitemradio", { name: "Comfortable" }).click();
  await expect(page.getByRole("menu")).toHaveCount(0);
  expect(await motion(page)).toContain("menu opacity+transform 120");
  await preferences.click();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  expect(await motion(page)).toEqual([]);
});

test("reduced motion: no script plays anything (FR-UI-040)", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await recordMotion(page);
  await openHome(page);
  await page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "Students", exact: true })
    .click();
  await expect(page).toHaveURL((url) => url.pathname === "/students");
  await page.getByRole("button", { name: "Your preferences" }).click();
  await page.getByRole("menuitemradio", { name: "Comfortable" }).click();
  await expect(page.getByRole("menu")).toHaveCount(0);
  expect(await motion(page)).toEqual([]);
});

test("a slow page: the pressed link answers while it is on its way (FR-UI-043)", async ({
  page,
}) => {
  await openHome(page);
  // The page's own request (not a prefetch) takes a second and a half.
  await page.route("**/support?*", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await route.continue();
  });
  const link = page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "Support", exact: true });
  await link.click();
  await expect(link.locator("[data-link-pending]")).toBeVisible();
  await expect(page).toHaveURL((url) => url.pathname === "/support");
  await expect(page.locator("[data-link-pending]")).toHaveCount(0);
});

for (const [width, height] of [
  [1366, 768],
  [375, 812],
] as const) {
  test(`the home settles without jumping at ${width}px, and passes axe (FR-UI-045, FR-UI-050)`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height });
    await page.addInitScript(() => {
      const total = { value: 0 };
      (window as unknown as { shift: { value: number } }).shift = total;
      new PerformanceObserver((list) => {
        for (const entry of list.getEntries() as unknown as { value: number }[]) {
          total.value += entry.value;
        }
      }).observe({ type: "layout-shift", buffered: true });
    });
    await openHome(page);
    await page.waitForLoadState("networkidle");
    const shift = await page.evaluate(
      () => (window as unknown as { shift: { value: number } }).shift.value,
    );
    // "Good" is under 0.1 (web.dev/cls); the home loads its numbers in several answers.
    expect(shift).toBeLessThan(0.1);
    await expectNoAxeViolations(page, `home at ${width}px`);
  });
}
