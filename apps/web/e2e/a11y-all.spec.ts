import { expect, test, type Page } from "@playwright/test";
import { settleAnimations, WCAG } from "./support/a11y-helpers";
import AxeBuilder from "@axe-core/playwright";
import {
  appRoutes,
  KNOWN_STAND_IN_GAPS,
  MAIN_ROLES,
  MARKETING_EXTRA,
  PRINCIPAL,
  schoolSubjectFor,
  SKIPPED,
  urlFor,
  type Area,
} from "./support/a11y-routes";
import { installFixtures } from "./support/layout-fixtures";
import { settle, signInAs } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * Accessibility sweep of every screen (NFR-A11Y-002..010; docs/17 §2 rule 1, docs/12 §2).
 *
 * The page list comes from the filesystem (src/app/**\/page.tsx, e2e/support/a11y-routes.ts),
 * so a new page is swept as soon as it exists; the guard test below fails when a dynamic page
 * has neither a fixture URL nor a documented skip. Every page, in English (Telugu screens keep
 * their own checks in a11y.spec.ts and responsive.spec.ts, ADR-0036):
 *
 * - axe-core with the WCAG 2.0/2.1/2.2 A and AA tags, no rule disabled (NFR-A11Y-003);
 * - exactly one visible h1 (NFR-A11Y-004);
 * - the first Tab stop shows a visible focus ring (NFR-A11Y-005);
 * - the page content is reachable by keyboard: the skip link moves focus into <main>, or Tab
 *   reaches a control inside it (NFR-A11Y-006).
 *
 * School pages at 1366×768, each signed in as the main role whose canned data covers it; the
 * operator console as the platform owner; marketing, account and public pages at 1366×768 and
 * at a 375×812 phone; the parent and verification pages on the public origin (tagged @parent,
 * project chromium-parent). Needs E2E_STAND_IN=1 (scripted IdP + canned API, Valkey).
 */

const standIn = process.env.E2E_STAND_IN === "1";
const PUBLIC_BASE = (process.env.E2E_PUBLIC_BASE_URL ?? process.env.PUBLIC_BASE_URL ?? "").replace(
  /\/+$/,
  "",
);
const PHONE = { width: 375, height: 812 };

const ROUTES = appRoutes();
/** URLs whose screen cannot render on the canned data yet (a11y-routes.ts KNOWN_STAND_IN_GAPS). */
const GAP_URLS = new Set([...KNOWN_STAND_IN_GAPS].map((pattern) => urlFor(pattern)));

function urlsOf(area: Area): string[] {
  return ROUTES.filter((r) => r.area === area && !(r.pattern in SKIPPED))
    .map((r) => urlFor(r.pattern))
    .filter((url): url is string => url !== null);
}

/** One page: axe, one h1, a visible ring on the first Tab stop, content reachable by keyboard. */
async function checkPage(page: Page, url: string, label = url): Promise<string[]> {
  const failures: string[] = [];
  const response = await page.goto(url);
  const status = response?.status() ?? 0;
  if (status >= 500) return [`${label}: answered ${status}`];
  await settle(page);
  await settleAnimations(page);
  // A page that threw shows the error screen (app/[locale]/error.tsx); the sweep reports it,
  // since the screen it should have checked never rendered (a stand-in gap or a real bug).
  if ((await page.locator("[data-crash-screen]").count()) > 0) {
    if (GAP_URLS.has(url)) {
      test.info().annotations.push({ type: "stand-in gap", description: `${url}: error screen` });
    } else {
      failures.push(`${label}: crashed`);
    }
  }

  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  for (const violation of results.violations) {
    const targets = violation.nodes
      .slice(0, 3)
      .map((node) => node.target.join(" "))
      .join(" | ");
    failures.push(`${label}: axe ${violation.id} (${violation.impact ?? "?"}): ${targets}`);
  }

  const h1 = await page.getByRole("heading", { level: 1 }).count();
  if (h1 !== 1) failures.push(`${label}: ${h1} visible h1 (expected exactly one)`);

  // First focus stop: visible focus indicator (WCAG 2.4.7). A screen that places focus itself
  // on load (the fee counter's search, docs/17 §5.8) is checked on that element; otherwise the
  // first Tab from the top of the document.
  const placed = await page.evaluate(() => {
    const el = document.activeElement;
    return el !== null && el !== document.body && !el.matches("main#main");
  });
  if (!placed) {
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.locator("body").focus();
    await page.keyboard.press("Tab");
  }
  const first = await page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    if (!el || el === document.body) return null;
    const style = getComputedStyle(el);
    const ring =
      (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0) ||
      style.boxShadow !== "none";
    const skip = el.matches("a[href='#main']");
    const name = (el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 30);
    return { ring, skip, name: `${el.tagName.toLowerCase()}[${name}]` };
  });
  if (!first) {
    // A text-only page (e.g. a parent's "link expired") has nothing to focus: nothing to reach.
    const tabbable = await page.evaluate(
      () =>
        Array.from(
          document.querySelectorAll<HTMLElement>(
            "a[href], button, input:not([type=hidden]), select, textarea, summary, [tabindex]",
          ),
        ).filter(
          (el) => el.tabIndex >= 0 && !el.hasAttribute("disabled") && el.getClientRects().length,
        ).length,
    );
    if (tabbable > 0) failures.push(`${label}: Tab reaches none of its ${tabbable} controls`);
    return failures;
  }
  if (!first.ring) failures.push(`${label}: first Tab stop ${first.name} has no visible focus`);

  // Keyboard reach: the skip link moves focus into <main>, or Tab gets there.
  const inMain = () =>
    page.evaluate(() => {
      const main = document.querySelector("main");
      const el = document.activeElement;
      return main !== null && el !== null && (el === main || main.contains(el));
    });
  const mainHasStop = await page.evaluate(() => {
    const main = document.querySelector("main");
    if (!main) return false;
    return Array.from(
      main.querySelectorAll<HTMLElement>(
        "a[href], button, input:not([type=hidden]), select, textarea, summary, [tabindex]",
      ),
    ).some(
      (el) =>
        el.tabIndex >= 0 &&
        !el.hasAttribute("disabled") &&
        el.getClientRects().length > 0 &&
        getComputedStyle(el).visibility !== "hidden",
    );
  });
  if (first.skip) {
    await page.keyboard.press("Enter");
    if (!(await inMain())) failures.push(`${label}: the skip link does not move focus to <main>`);
  } else if (mainHasStop) {
    let reached = await inMain();
    for (let i = 0; i < 60 && !reached; i += 1) {
      await page.keyboard.press("Tab");
      reached = await inMain();
    }
    if (!reached) failures.push(`${label}: no control inside <main> within 60 Tab stops`);
  }
  return failures;
}

async function sweep(page: Page, urls: string[], suffix = ""): Promise<string[]> {
  const failures: string[] = [];
  for (const url of urls) failures.push(...(await checkPage(page, url, `${url}${suffix}`)));
  return failures;
}

test.describe("accessibility sweep: the route list", () => {
  test("every page is swept, has a fixture URL, or a documented skip (NFR-A11Y-002)", () => {
    const missing = ROUTES.filter((r) => !(r.pattern in SKIPPED) && urlFor(r.pattern) === null);
    expect(
      missing.map((r) => r.pattern),
      "add a fixture URL (a11y-routes.ts)",
    ).toEqual([]);
    const known = new Set(ROUTES.map((r) => r.pattern));
    const stale = Object.keys(SKIPPED).filter((pattern) => !known.has(pattern));
    expect(stale, "skips for pages that no longer exist").toEqual([]);
    expect(ROUTES.length).toBeGreaterThan(200);
  });
});

test.describe("accessibility sweep: signed in (stand-in IdP)", () => {
  test.skip(!standIn, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeAll(async ({ request }) => {
    const reset = await request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
  });

  // School pages grouped by the role that opens them (a11y-routes.ts SCHOOL_SUBJECTS).
  const bySubject = new Map<string, string[]>();
  for (const route of ROUTES.filter((r) => r.area === "school" && !(r.pattern in SKIPPED))) {
    const url = urlFor(route.pattern);
    if (url === null) continue;
    const subject = schoolSubjectFor(route.pattern);
    bySubject.set(subject, [...(bySubject.get(subject) ?? []), url]);
  }
  // At most PAGES_PER_TEST pages per test: the principal's sweep was one test of about six
  // minutes, so a retry repeated all of it. Each slice signs in again; the pages are only read.
  const PAGES_PER_TEST = 25;
  for (const [subject, all] of bySubject) {
    const count = Math.ceil(all.length / PAGES_PER_TEST);
    for (let part = 0; part < count; part += 1) {
      const urls = all.slice(part * PAGES_PER_TEST, (part + 1) * PAGES_PER_TEST);
      const slice = count > 1 ? ` (${part + 1}/${count})` : "";
      test(`school console as ${subject}${slice}: ${urls.length} pages, axe WCAG 2.2 AA, one h1, focus, keyboard (NFR-A11Y-002..006)`, async ({
        page,
      }) => {
        test.setTimeout(urls.length * 20_000 + 30_000);
        // The principal reads the long synthetic layout fixtures (rows on every list).
        if (subject === PRINCIPAL) await installFixtures(page);
        await signInAs(page, "/support", subject);
        expect(await sweep(page, urls)).toEqual([]);
      });
    }
  }

  test("each main role's home page (NFR-A11Y-007)", async ({ browser }) => {
    test.setTimeout(MAIN_ROLES.length * 30_000);
    const failures: string[] = [];
    for (const [role, subject] of MAIN_ROLES) {
      const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
      const page = await context.newPage();
      await signInAs(page, "/support", subject);
      failures.push(...(await checkPage(page, "/", `/ as ${role}`)));
      await context.close();
    }
    expect(failures).toEqual([]);
  });

  test("operator console: every platform page (NFR-A11Y-002..006)", async ({ page }) => {
    const urls = urlsOf("platform");
    test.setTimeout(urls.length * 20_000 + 30_000);
    await installFixtures(page);
    await signInAs(page, "/platform", "operator-1");
    expect(await sweep(page, urls)).toEqual([]);
  });

  test("the school picker and account pages, signed in (NFR-A11Y-002..006)", async ({ page }) => {
    await signInAs(page, "/support", "multi");
    expect(await sweep(page, urlsOf("account"))).toEqual([]);
  });
});

test.describe("accessibility sweep: marketing and account pages, signed out", () => {
  const urls = [...urlsOf("marketing"), ...MARKETING_EXTRA, "/no-access", "/step-up-complete"];

  test("at 1366×768 (NFR-A11Y-002..006)", async ({ page }) => {
    test.setTimeout(urls.length * 20_000 + 30_000);
    expect(await sweep(page, urls)).toEqual([]);
  });

  test("on a 375×812 phone (NFR-A11Y-009)", async ({ page }) => {
    test.setTimeout(urls.length * 20_000 + 30_000);
    await page.setViewportSize(PHONE);
    expect(await sweep(page, urls, " @375")).toEqual([]);
  });
});

test.describe("accessibility sweep: parent and verification pages on the public origin @parent", () => {
  test.skip(!standIn, "set E2E_STAND_IN=1 (the canned disclosure and verification answers)");
  test.skip(!PUBLIC_BASE, "no public origin: playwright.config.ts starts one locally");
  const urls = urlsOf("public").map((path) => `${PUBLIC_BASE}${path}`);

  for (const [name, viewport] of [
    ["375×812 phone (NFR-A11Y-009)", PHONE],
    ["1366×768", { width: 1366, height: 768 }],
  ] as const) {
    test(`at ${name}`, async ({ page }) => {
      test.setTimeout(urls.length * 20_000 + 30_000);
      await page.setViewportSize(viewport);
      expect(await sweep(page, urls)).toEqual([]);
    });
  }
});
