import { expect, test, type Page } from "@playwright/test";
import { FIXTURE_IDS, installFixtures } from "./support/layout-fixtures";
import { settle, signInAs } from "./support/responsive";

/**
 * Sticky record headers (docs/17 §5; NFR-A11Y-001, NFR-A11Y-002, WCAG 2.4.11): on a student
 * record at 1366×768 the header (name, class, admission number, actions) stays right under the
 * top bar while the page scrolls, without moving anything else; Tab never hides a control under
 * it; with reduced motion nothing animates; print and phones get a plain header.
 * Needs E2E_STAND_IN=1 (scripted IdP; the layout fixtures answer the record's GETs).
 */

const standIn = process.env.E2E_STAND_IN === "1";
const RECORD = `/students/${FIXTURE_IDS.student}`;
const HEADER = "[data-sticky-record]";

async function openRecord(page: Page): Promise<void> {
  await installFixtures(page);
  await signInAs(page, RECORD, "clerk");
  await settle(page);
  await expect(page.locator(HEADER)).toBeVisible();
}

async function geometry(page: Page) {
  return page.evaluate((selector) => {
    const header = document.querySelector<HTMLElement>(selector);
    const topbar = document.querySelector<HTMLElement>(".shell-topbar");
    const tabs = document.querySelector<HTMLElement>("[role='tablist']");
    if (!header || !topbar || !tabs) throw new Error("record page not rendered");
    return {
      position: getComputedStyle(header).position,
      headerTop: Math.round(header.getBoundingClientRect().top),
      headerBottom: Math.round(header.getBoundingClientRect().bottom),
      topbarBottom: Math.round(topbar.getBoundingClientRect().bottom),
      // Document position of the content under the header: moves only if layout shifts.
      tabsDocTop: Math.round(tabs.getBoundingClientRect().top + window.scrollY),
      stuck: header.hasAttribute("data-stuck"),
      transition: getComputedStyle(header).transitionDuration,
      scrollHeight: document.documentElement.scrollHeight,
    };
  }, HEADER);
}

test.describe("NFR-A11Y-011 sticky record header at 1366×768", () => {
  test.skip(!standIn, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");
  test.use({ viewport: { width: 1366, height: 768 }, reducedMotion: "reduce" });

  test("stays under the top bar while the record scrolls, with no layout shift", async ({
    page,
  }) => {
    await openRecord(page);
    const before = await geometry(page);
    expect(before.position).toBe("sticky");
    expect(before.stuck).toBe(false);
    // Room for the record below it: the bar stays compact on an office screen.
    expect(before.headerBottom - before.headerTop).toBeLessThan(160);

    // Make sure the page is long enough to scroll past the header.
    await page.evaluate(() => {
      const spacer = document.createElement("div");
      spacer.dataset.testSpacer = "";
      spacer.style.height = "150vh"; // CSSOM, allowed by the CSP
      document.querySelector("main")?.append(spacer);
    });
    await page.mouse.wheel(0, 600);
    await expect.poll(async () => (await geometry(page)).stuck).toBe(true);
    const after = await geometry(page);
    expect(after.headerTop).toBe(after.topbarBottom);
    expect(after.tabsDocTop).toBe(before.tabsDocTop);
    await expect(page.getByRole("heading", { level: 1 })).toBeInViewport();
    // Reduced motion: the stuck hairline does not animate (the global rule cuts to 0.01ms).
    expect(parseFloat(after.transition)).toBeLessThanOrEqual(0.0001);

    await page.mouse.wheel(0, -2000);
    await expect.poll(async () => (await geometry(page)).stuck).toBe(false);
  });

  test("keyboard focus is never hidden under it (WCAG 2.4.11)", async ({ page }) => {
    await openRecord(page);
    const padding = await page.evaluate(() =>
      parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop),
    );
    const { headerBottom, headerTop } = await geometry(page);
    expect(padding).toBeGreaterThanOrEqual(headerBottom - headerTop + 48);
    // Tab through the record; every focused control stays below the sticky bars.
    for (let i = 0; i < 40; i += 1) {
      await page.keyboard.press("Tab");
      const hidden = await page.evaluate((selector) => {
        const active = document.activeElement as HTMLElement | null;
        const header = document.querySelector<HTMLElement>(selector);
        if (!active || !header || header.contains(active) || active === document.body) return false;
        if (active.closest(".shell-topbar, nav[data-sidebar-mode], aside, dialog")) return false;
        // Obscured = wholly covered by the stuck header (WCAG 2.4.11, minimum).
        const rect = active.getBoundingClientRect();
        const bar = header.getBoundingClientRect();
        const covered =
          rect.height > 0 &&
          rect.top >= bar.top &&
          rect.bottom <= bar.bottom &&
          rect.left >= bar.left &&
          rect.right <= bar.right;
        return covered ? active.outerHTML.slice(0, 160) : false;
      }, HEADER);
      expect(hidden, `Tab stop ${i + 1} sits under the sticky header`).toBe(false);
    }
  });

  test("print: a plain header that does not stick", async ({ page }) => {
    await openRecord(page);
    await page.emulateMedia({ media: "print" });
    expect((await geometry(page)).position).toBe("static");
  });
});

test.describe("NFR-A11Y-011 sticky record header on a phone", () => {
  test.skip(!standIn, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");
  test.use({ viewport: { width: 375, height: 812 } });

  test("scrolls away with the page (the bottom bar keeps the screen)", async ({ page }) => {
    await openRecord(page);
    expect((await geometry(page)).position).toBe("static");
  });
});
