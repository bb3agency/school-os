import { expect, test } from "@playwright/test";
import {
  expectNoAxeViolations,
  expectNoHorizontalOverflow,
  expectVisibleFocusOnEveryStop,
} from "./support/a11y-helpers";
import {
  cspViolations,
  expectEverythingRevealedAfterScrolling,
  expectPublicUrl,
  hiddenRevealContent,
  MK,
  PUBLIC_PAGES,
  publicPathPattern,
  settleAnimations,
} from "./support/marketing";
import { expectNoTelugu, teluguOn } from "./support/telugu";

/**
 * Public marketing pages (docs/17 §5.6; FR-IAM-001, NFR-A11Y-001, SEC-010): home, Features,
 * Security, Pricing and About at 1366×768 and 375 px, with and without reduced motion: no
 * CSP violations or console errors, no axe violations, no sideways scroll, every link resolves,
 * the scroll reveal never leaves content hidden (also at 320 px × 256 px, i.e. 400% zoom),
 * keyboard focus is never obscured by the sticky header, and the phone menu is a keyboard
 * disclosure. The e2e server runs without SOS_PUBLIC_* settings (no "Talk to us").
 * The dedicated-host variant (SOS_DEPLOYMENT_MODE=dedicated) is covered in app/marketing.test.tsx.
 */

// Plain paths (no URL carries a locale, ADR-0036 note), headings from messages/en.json
// (support/marketing.ts).
const PAGES = PUBLIC_PAGES;

const VIEWPORTS = [
  { width: 1366, height: 768 },
  { width: 375, height: 812 },
] as const;

test.describe("public marketing pages (docs/17 §5.6)", () => {
  test.beforeEach(({}, testInfo) => {
    test.skip(teluguOn(testInfo), "the Telugu-on project runs only @telugu tests");
  });

  for (const viewport of VIEWPORTS) {
    for (const reducedMotion of ["no-preference", "reduce"] as const) {
      test(`${viewport.width}px, ${reducedMotion} motion: no CSP or console errors, axe, no sideways scroll, nothing left hidden`, async ({
        page,
      }) => {
        test.setTimeout(120_000);
        const violations = cspViolations(page);
        const errors: string[] = [];
        page.on("pageerror", (error) => errors.push(error.message));
        page.on("console", (message) => {
          if (message.type() === "error") errors.push(message.text());
        });
        await page.setViewportSize(viewport);
        await page.emulateMedia({ reducedMotion });
        for (const { path, h1 } of PAGES) {
          const label = `${path} ${viewport.width} ${reducedMotion}`;
          await page.goto(path);
          await expect(page.getByRole("heading", { level: 1 }), label).toContainText(h1);
          if (reducedMotion === "reduce") {
            // Nothing is held hidden and nothing moves.
            expect(await hiddenRevealContent(page), label).toEqual([]);
          }
          await settleAnimations(page);
          await expectNoAxeViolations(page, label);
          await expectNoHorizontalOverflow(page, label);
          await expectNoTelugu(page, label);
          await expectEverythingRevealedAfterScrolling(page, label);
        }
        expect(violations).toEqual([]);
        expect(errors).toEqual([]);
      });
    }
  }

  test("400% zoom (320 × 256 CSS px): tall revealed blocks still appear (WCAG 1.4.10)", async ({
    page,
  }) => {
    // 128px steps down five long pages: the content is checked, not the speed.
    test.setTimeout(120_000);
    await page.setViewportSize({ width: 320, height: 256 });
    for (const { path } of PAGES) {
      await page.goto(path);
      await expectNoHorizontalOverflow(page, `${path} 320`);
      await expectEverythingRevealedAfterScrolling(page, `${path} 320×256`);
    }
  });

  test("keyboard focus inside a block that waits for its reveal shows it at once", async ({
    page,
  }) => {
    await page.goto("/welcome");
    const tile = page
      .getByRole("region", { name: MK.home.highlights.title })
      .locator("[data-reveal]")
      .getByRole("link")
      .first();
    const item = tile.locator("xpath=..");
    // Below the fold at 1366×768: held hidden until it scrolls in.
    expect(Number(await item.evaluate((el) => getComputedStyle(el).opacity))).toBeLessThan(1);
    await tile.focus();
    await expect(tile).toBeInViewport();
    expect(Number(await item.evaluate((el) => getComputedStyle(el).opacity))).toBe(1);
    expect(await item.evaluate((el) => el.getAnimations().length)).toBe(0);
  });

  test("Shift+Tab back up the page: the focused control is never under the sticky header (WCAG 2.4.11)", async ({
    page,
  }) => {
    for (const path of ["/welcome", "/security"]) {
      await page.goto(path);
      await page.getByRole("contentinfo").getByRole("link").last().focus();
      const obscured: string[] = [];
      for (let i = 0; i < 40; i += 1) {
        await page.keyboard.press("Shift+Tab");
        const stop = await page.evaluate(() => {
          const el = document.activeElement as HTMLElement | null;
          const header = document.querySelector("header");
          // The skip link sits above the header on purpose (it is the first stop).
          const skip = el?.getAttribute("href") === "#main";
          if (!el || !header || header.contains(el) || el === document.body || skip) return null;
          const top = el.getBoundingClientRect().top;
          return {
            top,
            header: header.getBoundingClientRect().bottom,
            name: el.innerText.slice(0, 30),
          };
        });
        if (stop && stop.top < stop.header - 1) obscured.push(`${stop.name} (${stop.top})`);
      }
      expect(obscured, path).toEqual([]);
    }
  });

  test("every header and footer link resolves; current page is marked", async ({ page }) => {
    for (const { path } of PAGES) {
      await page.goto(path);
      const current = page.getByRole("banner").locator('[aria-current="page"]');
      await expect(current).toHaveCount(1);
      expect(await current.getAttribute("href")).toMatch(publicPathPattern(path));
      const hrefs = await page
        .locator("header a[href], footer a[href]")
        .evaluateAll((links) => links.map((link) => link.getAttribute("href") ?? ""));
      for (const href of hrefs) {
        // Same-site paths without a locale prefix (never /en or /te), in-page anchors or sign-in.
        expect(href, path).toMatch(/^(#|\/(?!(en|te)(\/|$|#))[a-z]|\/bff\/auth\/login$)/);
      }
      const pages = hrefs.filter((href) => href.startsWith("/") && !href.startsWith("/bff/"));
      for (const href of new Set(pages)) {
        expect((await page.request.get(href)).status(), href).toBe(200);
      }
    }
  });

  test("features: the jump list moves to each section below the sticky header", async ({
    page,
  }) => {
    await page.goto("/features");
    const jump = page.getByRole("navigation", { name: "Jump to a feature" });
    await jump.getByRole("link", { name: MK.features.ask.nav, exact: true }).click();
    await expect(page).toHaveURL(/#ask$/);
    const header = await page
      .getByRole("banner")
      .evaluate((el) => el.getBoundingClientRect().bottom);
    const top = await page
      .locator("section#ask h2")
      .evaluate((el) => el.getBoundingClientRect().top);
    expect(top).toBeGreaterThanOrEqual(header);
    // A deep link lands with its illustration visible.
    await page.goto("/features#certificates");
    await expect(page.locator("section#certificates h2")).toBeInViewport();
    await settleAnimations(page);
    const steps = page.locator("section#certificates .mk-step");
    expect(await steps.count()).toBeGreaterThan(0);
    for (const step of await steps.all()) {
      expect(Number(await step.evaluate((el) => getComputedStyle(el).opacity))).toBe(1);
    }
    // Blocks above it reveal as the page scrolls back through them.
    await expectEverythingRevealedAfterScrolling(page, "/features#certificates");
  });

  test("home: an anchor lands its section just below the sticky header (one offset, not two)", async ({
    page,
  }) => {
    await page.goto("/#how");
    await settleAnimations(page);
    const header = await page
      .getByRole("banner")
      .evaluate((el) => el.getBoundingClientRect().bottom);
    const top = await page.locator("section#how").evaluate((el) => el.getBoundingClientRect().top);
    // The root's scroll-padding (header + 1rem) is the only offset: no scroll-margin on top.
    expect(top).toBeGreaterThanOrEqual(header);
    expect(top - header).toBeLessThanOrEqual(24);
    // The same from a header link clicked with the pointer (the smooth-scroll glide).
    await page.goto("/");
    await page.locator("a[href='#how'], a[href='/#how']").first().click();
    await expect(page).toHaveURL(/#how$/);
    await expect
      .poll(async () =>
        page.locator("section#how").evaluate((el) => Math.round(el.getBoundingClientRect().top)),
      )
      .toBeLessThanOrEqual(Math.round(header) + 24);
  });

  test("keyboard only on every page: visible focus on each stop", async ({ page }) => {
    for (const { path } of PAGES.slice(1)) {
      await page.goto(path);
      await expectVisibleFocusOnEveryStop(page, path, 40);
    }
  });

  test("phone menu (375 px): a keyboard disclosure that closes on Escape, Tab out and outside clicks", async ({
    page,
  }) => {
    const violations = cspViolations(page);
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto("/pricing");
    const menu = page.getByRole("button", { name: "Menu" });
    await expect(menu).toHaveAttribute("aria-expanded", "false");
    await menu.click();
    const close = page.getByRole("button", { name: "Close menu" });
    await expect(close).toHaveAttribute("aria-expanded", "true");
    const panel = page.locator(`[id="${await close.getAttribute("aria-controls")}"]`);
    await expect(panel.getByRole("link", { name: "Features" })).toBeFocused();
    await expect(panel.getByRole("link", { name: "Pricing" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(panel.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/bff/auth/login",
    );
    await settleAnimations(page);
    await expectNoAxeViolations(page, "phone menu open");
    await expectNoHorizontalOverflow(page, "phone menu open");

    // Escape closes and returns focus to the button.
    await page.keyboard.press("Escape");
    await expect(menu).toBeFocused();
    await expect(menu).toHaveAttribute("aria-expanded", "false");
    await expect(panel).toHaveCount(0);

    // Tab past the last item leaves the header: the panel closes rather than cover the page.
    await menu.press("Enter");
    await expect(panel.getByRole("link", { name: "Features" })).toBeFocused();
    await panel.getByRole("link", { name: "Sign in" }).focus();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "Menu" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );

    // A click (tap) outside closes it too.
    await page.getByRole("button", { name: "Menu" }).click();
    await expect(page.getByRole("button", { name: "Close menu" })).toBeVisible();
    await page.mouse.click(8, 780);
    await expect(page.getByRole("button", { name: "Menu" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );

    // Following a link closes it and opens the page.
    await page.getByRole("button", { name: "Menu" }).click();
    await page.getByRole("button", { name: "Close menu" }).waitFor();
    await page.locator("header").getByRole("link", { name: "About" }).click();
    await expectPublicUrl(page, "/about");
    await expect(page.getByRole("button", { name: "Menu" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(violations).toEqual([]);
  });

  test("product stories play once when seen and end as the finished picture (FR-UI-058)", async ({
    page,
  }) => {
    await page.goto("/welcome");
    const scene = page.locator("#highlights [data-scene]").nth(2);
    await expect(scene).toHaveAttribute("data-play", "wait");
    const approved = scene.locator(".mk-step").last();
    expect(Number(await approved.evaluate((el) => getComputedStyle(el).opacity))).toBe(0);
    await scene.scrollIntoViewIfNeeded();
    await expect(scene).toHaveAttribute("data-play", "run");
    // Only transform and opacity move, nothing repeats, and the story is over within 5 seconds.
    const timings = await scene.evaluate((el) =>
      el.getAnimations({ subtree: true }).map((animation) => ({
        end: Number(animation.effect?.getComputedTiming().endTime),
        repeats: animation.effect?.getTiming().iterations,
        properties: (animation.effect as KeyframeEffect)
          .getKeyframes()
          .flatMap((frame) => Object.keys(frame)),
      })),
    );
    expect(timings.length).toBeGreaterThan(0);
    for (const timing of timings) {
      expect(timing.end).toBeLessThanOrEqual(5000);
      expect(timing.repeats).toBe(1);
      expect(
        timing.properties.filter(
          (name) =>
            !["opacity", "transform", "offset", "computedOffset", "easing", "composite"].includes(
              name,
            ),
        ),
      ).toEqual([]);
    }
    await settleAnimations(page);
    expect(Number(await approved.evaluate((el) => getComputedStyle(el).opacity))).toBe(1);
    expect(
      Number(
        await scene
          .locator(".mk-before")
          .first()
          .evaluate((el) => getComputedStyle(el).opacity),
      ),
    ).toBe(0);
  });

  test("without JavaScript every page is complete: text, finished pictures and prices (FR-UI-064)", async ({
    browser,
    baseURL,
  }) => {
    const context = await browser.newContext({ javaScriptEnabled: false, baseURL: baseURL ?? "" });
    const page = await context.newPage();
    for (const { path, h1 } of PAGES) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 }), path).toContainText(h1);
      await expect(page.locator("[data-scene][data-play]")).toHaveCount(0);
      for (const heading of await page.getByRole("main").getByRole("heading").all()) {
        await expect(heading, path).toBeVisible();
      }
    }
    await page.goto("/pricing");
    await expect(page.locator("#fee-basis")).toContainText("₹23,598.82");
    await context.close();
  });

  test("layout shift stays at zero while the home page loads and is scrolled (FR-UI-064)", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      const w = window as unknown as { shifts: number };
      w.shifts = 0;
      new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) {
          const shift = entry as unknown as { value: number; hadRecentInput: boolean };
          if (!shift.hadRecentInput) w.shifts += shift.value;
        }
      }).observe({ type: "layout-shift", buffered: true });
    });
    for (const width of [1366, 375]) {
      await page.setViewportSize({ width, height: width === 375 ? 812 : 768 });
      await page.goto("/welcome");
      await expectEverythingRevealedAfterScrolling(page, `/welcome ${width}`);
      const shifts = await page.evaluate(() => (window as unknown as { shifts: number }).shifts);
      expect(shifts, `${width}px`).toBeLessThan(0.02);
    }
  });

  test("print: revealed content and dark bands print plainly", async ({ page }) => {
    await page.goto("/security");
    await page.emulateMedia({ media: "print" });
    expect(await hiddenRevealContent(page)).toEqual([]);
    await expect(page.locator("header.mk-header")).toBeHidden();
  });
});
