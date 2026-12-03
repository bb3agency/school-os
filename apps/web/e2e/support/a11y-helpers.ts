/**
 * Shared accessibility and keyboard helpers for the e2e specs (WCAG 2.2 AA via axe-core,
 * visible focus, 1366×768 without horizontal scroll; PRD §8, CLAUDE.md §8, §10).
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page } from "@playwright/test";

export const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/**
 * Let the finite enter animations end (skeleton-to-content `.content-in` fades over 200ms,
 * `.alert-in`, dialog motion; docs/17 §5.5). Measured mid-fade, text at partial opacity
 * reports false colour-contrast failures. Endless ones (skeleton shimmer, spinners) are
 * left running: they never finish.
 */
export async function settleAnimations(page: Page) {
  // Data still loading: its content fades in once it arrives, so wait for the skeletons
  // (LoadingState) to go first. A screen that keeps one is measured as it is.
  await page
    .waitForFunction(() => !document.querySelector(".skeleton"), undefined, { timeout: 10_000 })
    .catch(() => undefined);
  await page.evaluate(() =>
    Promise.all(
      document
        .getAnimations()
        .filter((animation) => Number.isFinite(animation.effect?.getComputedTiming().endTime))
        .map((animation) => animation.finished.catch(() => null)),
    ).then(() => undefined),
  );
}

/**
 * The WCAG violations of the page. A target half under the docked question box or a save bar is
 * reported as too small only because of where the page happens to be scrolled (target-size counts
 * the uncovered part), so each one is measured again in the middle of the screen: what is still
 * too small there is a violation.
 */
export async function axeViolations(page: Page, include?: string) {
  const builder = new AxeBuilder({ page }).withTags(WCAG);
  const { violations } = await (include ? builder.include(include) : builder).analyze();
  const size = violations.find((violation) => violation.id === "target-size");
  if (!size) return violations;
  const top = await page.evaluate(() => window.scrollY);
  const small: typeof size.nodes = [];
  for (const node of size.nodes) {
    const target = node.target.join(" ");
    await page
      .locator(target)
      .first()
      .evaluate((el) => el.scrollIntoView({ block: "center", behavior: "instant" }));
    const again = await new AxeBuilder({ page })
      .include(target)
      .withRules(["target-size"])
      .analyze();
    if (again.violations.length > 0) small.push(node);
  }
  await page.evaluate((y) => window.scrollTo({ top: y, behavior: "instant" }), top);
  size.nodes = small;
  return violations.filter((violation) => violation.nodes.length > 0);
}

/**
 * `include` limits the check to one region, e.g. an open overlay: a fixed popover covers part
 * of the page while it is open, and axe then reports the targets under it as too small
 * (target-size counts only the uncovered area). Check the page itself before opening it.
 */
export async function expectNoAxeViolations(page: Page, label: string, include?: string) {
  await settleAnimations(page);
  const summary = (await axeViolations(page, include)).map(
    (violation) =>
      `${violation.id} (${violation.impact ?? "?"}): ${violation.nodes
        .slice(0, 3)
        .map((node) => node.target.join(" "))
        .join(" | ")}`,
  );
  expect(summary, label).toEqual([]);
}

/**
 * Keyboard only (WCAG 2.4.7): Tab through the page from the top and require a visible focus
 * indicator (outline or box shadow) on every stop, including the parts of native controls
 * such as the date picker button.
 */
export async function expectVisibleFocusOnEveryStop(page: Page, label: string, maxStops = 60) {
  await page.locator("body").focus();
  const missing: string[] = [];
  let first: string | null = null;
  for (let i = 0; i < maxStops; i += 1) {
    await page.keyboard.press("Tab");
    const stop = await page.evaluate((index) => {
      const el = document.activeElement as HTMLElement | null;
      if (!el || el === document.body) return null;
      // A choice card draws the ring round the whole card, which is its radio's label.
      const ring = [el, el.closest("label")].some((node) => {
        if (!node) return false;
        // A card that is a link draws it round the whole card, on the link's ::after.
        return [getComputedStyle(node), getComputedStyle(node, "::after")].some(
          (style) =>
            (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0) ||
            style.boxShadow !== "none",
        );
      });
      const text = (el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 30);
      return { id: `${index}:${el.tagName.toLowerCase()}[${text}]`, ring };
    }, i);
    if (!stop) break;
    const key = stop.id.replace(/^\d+:/, "");
    if (first === key) break;
    first ??= key;
    if (!stop.ring) missing.push(stop.id);
  }
  expect(missing, `${label}: focus stops without a visible indicator`).toEqual([]);
}

/** 1366×768: the page never scrolls sideways (wide tables scroll inside their own region). */
export async function expectNoHorizontalOverflow(page: Page, label: string) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `${label} horizontal overflow`).toBeLessThanOrEqual(0);
}

/**
 * The focused element shows a visible focus indicator; a radio or checkbox may show it on the
 * card that is its label (`ChoiceCards`: the whole card is the target).
 */
export async function expectFocusRing(locator: Locator, label: string) {
  await expect(locator, label).toBeFocused();
  const ring = await locator.evaluate((el) => {
    const card = el.matches("input[type=radio], input[type=checkbox]") ? el.closest("label") : null;
    return [el, ...(card ? [card] : [])]
      .flatMap((shown) => [getComputedStyle(shown), getComputedStyle(shown, "::after")])
      .some(
        (style) =>
          (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0) ||
          style.boxShadow !== "none",
      );
  });
  expect(ring, `${label}: visible focus indicator`).toBe(true);
}

/** Keyboard only: move focus to the control, check its focus ring, then press the key. */
export async function pressOn(locator: Locator, key: "Enter" | "Space", label: string) {
  await locator.focus();
  await expectFocusRing(locator, label);
  await locator.page().keyboard.press(key);
}

/** Focus is inside the open modal <dialog> (on the dialog or one of its controls). */
export async function expectFocusInsideOpenDialog(page: Page) {
  await expect
    .poll(() =>
      page.evaluate(
        () => document.querySelector("dialog[open]")?.contains(document.activeElement) ?? false,
      ),
    )
    .toBe(true);
}

export { signIn } from "./sign-in";
