import { mkdirSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type ConsoleMessage, type Page, type Response } from "@playwright/test";
import { axeViolations } from "./support/a11y-helpers";
import { overlappingText, ribbonText, textProblems } from "./support/crawl";
import { signIn } from "./support/live";
import { measure, problems, settle } from "./support/responsive";

/**
 * Every screen, as every person, on the REAL local stack (FR-QA5-075).
 *
 * OPT-IN: skipped unless LIVE_CRAWL=1. Needs `make dev-host` with the demo school
 * (`make demo-reset`); signs in as each made-up person, follows every link (at most two records of
 * each kind), opens tabs, menus and dialogs, at 1366×768 and 375×812, and fails when a screen has a
 * console error, a refused call, unreadable text, text cut off or on top of other text, no heading,
 * a serious accessibility finding, or a link that ends at "no access" or "not found".
 *
 *   LIVE_CRAWL=1 E2E_BASE_URL=http://localhost:3000 \
 *     npx playwright test e2e/live-crawl.spec.ts --project=chromium --workers=1 --reporter=line
 *
 * It changes nothing: every call that is not a read is answered here, not by the API.
 * CRAWL_PEOPLE="office.demo,operator.owner@example.invalid" limits the people, CRAWL_ONLY (a regex
 * on the path) the screens, CRAWL_OPEN=0 leaves dialogs closed, CRAWL_SLOW_MS (default 3000) is the
 * slowest a page may be (`next dev` compiles on the first visit: raise it there). The report and one
 * picture per screen and size go to CRAWL_OUT (default <repo>/.data/live-crawl, git-ignored).
 * Synthetic data only (invariant 11).
 */
const LIVE = process.env.LIVE_CRAWL === "1";
const OPERATORS = ["owner", "support", "billing", "engineer", "viewer"].map(
  (role) => `operator.${role}@example.invalid`,
);
const PEOPLE = (
  process.env.CRAWL_PEOPLE?.split(",") ?? [
    ...[
      "owner",
      "principal",
      "office",
      "accounts",
      "exams",
      "teacher6a",
      "subject1",
      "auditor",
    ].map((role) => `${role}.demo`),
    ...OPERATORS,
  ]
).map((name) => name.trim());
const ONLY = process.env.CRAWL_ONLY ? new RegExp(process.env.CRAWL_ONLY) : null;
const OPEN = process.env.CRAWL_OPEN !== "0";
const SLOW_MS = Number(process.env.CRAWL_SLOW_MS ?? 3000);
const OUT = process.env.CRAWL_OUT ?? path.resolve(process.cwd(), "..", "..", ".data", "live-crawl");
const APP = path.resolve(process.cwd(), "src", "app", "[locale]");

const OFFICE_PC = { width: 1366, height: 768 };
const PHONE = { width: 375, height: 812 };
/** Records of one kind opened per person, and different overlays opened per screen. */
const PER_KIND = 2;
const PER_SCREEN = 12;

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;
/** Query values that choose another view; other values are the same screen again. */
const VIEW_KEYS = /^(tab|view|status|type|kind|mode|step|profile|source)$/;
const OVERLAY = "dialog[open], [popover]:popover-open";

function kindOf(url: URL): string {
  const query = [...url.searchParams.entries()]
    .map(([key, value]) => (VIEW_KEYS.test(key) ? `${key}=${value.replace(UUID, "ID")}` : key))
    .sort()
    .join("&");
  return url.pathname.replace(UUID, "ID") + (query ? `?${query}` : "");
}

/** The screens without an id in their path, from the app folder itself. */
function staticScreens(folder: string): string[] {
  const found: string[] = [];
  const walk = (dir: string, url: string) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      if (entry.name === "page.tsx") found.push(url || "/");
      if (!entry.isDirectory() || entry.name.startsWith("[")) continue;
      walk(path.join(dir, entry.name), entry.name.startsWith("(") ? url : `${url}/${entry.name}`);
    }
  };
  walk(path.join(APP, folder), folder.startsWith("(") ? "" : `/${folder}`);
  return found;
}

interface Finding {
  screen: string;
  from: string;
  size: string;
  problem: string;
}

/**
 * Calls whose refusal is the answer the screen is built on (FR-SHW-006): the API says "not found"
 * for the Tally connector while SchoolOS has not switched it on for the school (ADR-0032), and the
 * screen says that in words. Forgiven only where those words are on the screen.
 */
const TALLY_CALL = /^\/bff\/api\/v1\/tally\/(status|dues|parties|vouchers\/check)$/;
const TALLY_OFF = /The Tally connector is not (switched )?on/;

/** Not a fault of the page: what the crawler itself refused, and the dev server's own lines. */
const NOISE = /\[HMR\]|React DevTools|crawl-blocked|status of 418|status of [45]\d\d/;

class Crawl {
  readonly findings: Finding[] = [];
  readonly timings: Record<string, number> = {};
  private now = { screen: "", from: "", size: "1366" };
  private shot = 0;
  private tallyRefused: string[] = [];
  private readonly known = new Set<string>();
  private readonly tried = new Set<string>();

  constructor(
    private readonly page: Page,
    private readonly who: string,
  ) {
    page.on("console", (message: ConsoleMessage) => {
      const text = message.text();
      if ((message.type() === "error" || /hydrat/i.test(text)) && !NOISE.test(text))
        this.note(`console: ${text.slice(0, 600)}`);
    });
    page.on("pageerror", (error) => this.note(`page error: ${error.message.slice(0, 400)}`));
    page.on("response", (response: Response) => {
      const url = new URL(response.url());
      // 418: refused here. 428: the question "Confirm it's you".
      if (response.status() < 400 || [418, 428].includes(response.status())) return;
      const { screen, from, size } = this.now;
      void response
        .json()
        .catch(() => ({}))
        .then((problem: { code?: string }) => {
          // "Is this part of SchoolOS offered here?" is asked this way on a student's page.
          if (problem.code === "module_unavailable") return;
          // Two refusals are the answer to a button, and the person is told: evidence with sensitive
          // details ("This file is restricted ..."), and the cited page of a Word file, which opens
          // the document's own page instead. Only these two calls (FR-SHW-006).
          if (
            (problem.code === "sensitive_document" &&
              /\/documents\/[^/]+\/download-url$/.test(url.pathname) &&
              screen.startsWith("/change-requests/")) ||
            (problem.code === "page_not_viewable" &&
              /\/documents\/[^/]+\/pages\/\d+$/.test(url.pathname))
          )
            return;
          if (response.status() === 404 && TALLY_CALL.test(url.pathname)) {
            this.tallyRefused.push(`404 ${url.pathname}`);
            return;
          }
          const before = this.now;
          this.now = { screen, from, size };
          this.note(
            `${response.status()} ${problem.code ?? ""} ${url.pathname.replace(UUID, "ID")}${url.search}`,
          );
          this.now = before;
        });
    });
  }

  note(problem: string): void {
    const key = `${this.now.screen}|${problem.replace(UUID, "ID")}`;
    if (this.known.has(key)) return;
    this.known.add(key);
    this.findings.push({ ...this.now, problem });
  }

  /** What anybody could see is wrong with the page as it is now. */
  private async look(size: "1366" | "375", opened = ""): Promise<void> {
    const { page } = this;
    this.now.size = opened ? `${size} ${opened}` : size;
    const overlay = page.locator(OVERLAY).last();
    const inOverlay = opened !== "" && (await overlay.isVisible().catch(() => false));
    const text = await (inOverlay ? overlay : page.locator("main").first())
      .innerText()
      .catch(() => "");
    // The operators' audit log names its actions by their codes: its Action filter takes them.
    const said = this.now.screen.startsWith("/platform/audit")
      ? text.replace(/\b[a-z_]+(\.[a-z_]+)+\b/g, "")
      : text;
    for (const problem of textProblems(said)) this.note(problem);
    for (const problem of problems(await measure(page))) {
      // A text box scrolls what does not fit; what lies behind an open dialog is not pressed.
      if (/^clipped: .* input[#.]/.test(problem)) continue;
      // The digest of a closed pile of notices is two lines on purpose; opened, each says its own.
      if (/^clipped: .* span\.line-clamp-2.*group-open\/kind:hidden/.test(problem)) continue;
      if (opened && /^target under/.test(problem)) continue;
      this.note(`layout: ${problem}`);
    }
    for (const ribbon of await page.evaluate(ribbonText)) this.note(`ribbon: ${ribbon}`);
    for (const pair of await page.evaluate(overlappingText)) this.note(`overlap: ${pair}`);
    const name = [
      this.who.split("@")[0],
      String(this.shot).padStart(3, "0"),
      this.now.screen.replace(/[^a-z0-9]+/gi, "_").slice(0, 60),
      ...(opened ? [opened.replace(/[^a-z0-9]+/gi, "_").slice(0, 30)] : []),
      size,
    ].join("-");
    await page
      .screenshot({ path: path.join(OUT, `${name}.png`), fullPage: !inOverlay })
      .catch(() => undefined);
  }

  private async axe(include?: string): Promise<void> {
    const found = await axeViolations(this.page, include).catch(() => []);
    for (const violation of found)
      if (violation.impact === "serious" || violation.impact === "critical")
        this.note(
          `axe ${violation.id}: ${violation.nodes
            .slice(0, 2)
            .map((node) => node.target.join(" "))
            .join(" | ")}`,
        );
  }

  /** Opens the screen and returns the links on it. */
  async visit(target: string, from: string): Promise<string[]> {
    const { page } = this;
    this.shot += 1;
    this.now = { screen: target.replace(UUID, "ID"), from, size: "1366" };
    this.tallyRefused = [];
    await page.setViewportSize(OFFICE_PC);
    const started = Date.now();
    const response = await page.goto(target).catch((error: Error) => {
      this.note(`did not open: ${error.message.slice(0, 200)}`);
      return null;
    });
    if (!response) return [];
    await settle(page);
    // settle() waits for 500 ms without traffic.
    const took = Date.now() - started - 500;
    this.timings[this.now.screen] = took;
    if (took > SLOW_MS) this.note(`slow: ${took} ms`);
    const text = (
      await page
        .locator("main")
        .first()
        .innerText()
        .catch(() => "")
    ).trim();
    if (!TALLY_OFF.test(text)) for (const call of this.tallyRefused) this.note(call);
    const linked = from !== "(typed)";
    if (/you can.t open this|no access|don.t have access|not allowed to/i.test(text) && linked)
      this.note(`no access, linked from ${from}: "${text.slice(0, 120)}"`);
    if (/page not found|could not be found/i.test(text) && linked)
      this.note(`dead link from ${from}`);
    if (/something went wrong|couldn.t load|could not load|could not be shown/i.test(text))
      this.note(`error text: "${text.slice(0, 200)}"`);
    const headings = await page.locator("h1:visible").allInnerTexts();
    if (headings.length !== 1) this.note(`${headings.length} main headings`);
    if (text.length < (headings[0] ?? "").length + 15) this.note(`an empty screen: "${text}"`);
    await this.look("1366");
    await this.axe();
    const links = await page
      .locator("a[href]")
      .evaluateAll((all) => all.map((a) => (a as HTMLAnchorElement).href));
    await page.setViewportSize(PHONE);
    await page.waitForTimeout(250);
    await this.look("375");
    await page.setViewportSize(OFFICE_PC);
    if (OPEN) await this.openEverything();
    return links;
  }

  /** Presses what is on the screen (tabs, filters, menus, "Add ...") and looks at what opens. */
  private async openEverything(): Promise<void> {
    const { page } = this;
    const here = page.url();
    const kind = new URL(here).pathname.replace(UUID, "ID");
    const names = await page
      .locator("main :is(button, [role=tab], summary)")
      .evaluateAll((all) =>
        all
          .filter((el) => (el as HTMLElement).offsetParent && !(el as HTMLButtonElement).disabled)
          .map((el) => (el.getAttribute("aria-label") ?? el.textContent ?? "").trim()),
      );
    let opened = 0;
    for (const name of names) {
      const key = `${kind}|${name.replace(/\d+/g, "0").split(/[:,(]/)[0]}`;
      if (!name || this.tried.has(key) || opened >= PER_SCREEN) continue;
      this.tried.add(key);
      const pressed = await page.evaluate((wanted) => {
        const all = Array.from(
          document.querySelectorAll<HTMLElement>("main :is(button, [role=tab], summary)"),
        );
        const el = all.find(
          (one) =>
            one.offsetParent &&
            (one.getAttribute("aria-label") ?? one.textContent ?? "").trim() === wanted,
        );
        el?.click();
        return Boolean(el);
      }, name);
      if (!pressed) continue;
      opened += 1;
      await page.waitForTimeout(350);
      await settle(page);
      if (new URL(page.url()).pathname !== new URL(here).pathname) {
        await page.goto(here);
        await settle(page);
        continue;
      }
      await this.look("1366", name);
      const overlay = page.locator(OVERLAY).last();
      if (await overlay.isVisible().catch(() => false)) {
        await this.axe("dialog[open]");
        await page.setViewportSize(PHONE);
        await page.waitForTimeout(250);
        await this.look("375", name);
        await page.setViewportSize(OFFICE_PC);
        for (let i = 0; i < 2; i += 1) await page.keyboard.press("Escape");
        await page.waitForTimeout(250);
        if (await overlay.isVisible().catch(() => false)) {
          await page.goto(here);
          await settle(page);
        }
      }
    }
  }
}

test.describe("every screen on the real stack (FR-QA5-075)", () => {
  test.skip(!LIVE, "opt-in: LIVE_CRAWL=1 against the real local stack after make demo-reset");
  test.use({ actionTimeout: 15_000 });

  for (const who of PEOPLE) {
    test(`${who} opens everything`, async ({ page, baseURL }) => {
      test.setTimeout(120 * 60_000);
      mkdirSync(OUT, { recursive: true });
      const operator = who.includes("@");
      await signIn(page, who, undefined, operator ? "/platform/sign-in" : "/sign-in");
      const crawl = new Crawl(page, who);
      await page.addInitScript(() => {
        window.print = () => undefined;
        window.open = () => null;
      });
      await page.route("**/bff/**", async (route) => {
        const { pathname } = new URL(route.request().url());
        // A search is sent as a POST so that names stay out of addresses.
        if (route.request().method() === "POST" && /\/search$/.test(pathname))
          return route.fallback();
        if (["GET", "HEAD"].includes(route.request().method())) return route.fallback();
        await route.fulfill({
          status: 418,
          contentType: "application/problem+json",
          body: JSON.stringify({ type: "about:blank", title: "crawl-blocked", status: 418 }),
        });
      });

      const origin = new URL(baseURL ?? page.url()).origin;
      const seen = new Map<string, number>();
      const opened = new Set<string>();
      const queue: Array<{ target: string; from: string }> = [];
      const add = (href: string, from: string) => {
        const url = new URL(href, origin);
        if (url.origin !== origin || /^\/(bff|_next|dev|welcome)\b/.test(url.pathname)) return;
        if (operator !== url.pathname.startsWith("/platform")) return;
        if (/sign-in|sign-out|signed-out/.test(url.pathname)) return;
        const target = url.pathname + url.search;
        const kind = kindOf(url);
        const most = kind.includes("ID") ? PER_KIND : 1;
        if (opened.has(target) || (seen.get(kind) ?? 0) >= most) return;
        if (ONLY && !ONLY.test(target)) return;
        opened.add(target);
        seen.set(kind, (seen.get(kind) ?? 0) + 1);
        queue.push({ target, from });
      };
      const drain = async () => {
        for (let next = queue.shift(); next; next = queue.shift()) {
          const links = await crawl.visit(next.target, next.from).catch((error: Error) => {
            crawl.note(`the walk broke off: ${error.message.slice(0, 200)}`);
            return [];
          });
          for (const link of links) add(link, next.target);
          writeFileSync(
            path.join(OUT, `${who}.json`),
            JSON.stringify({ findings: crawl.findings, timings: crawl.timings }, null, 1),
          );
        }
      };
      add(operator ? "/platform" : "/", "(sign-in)");
      await drain();
      // Screens nobody links to for this person: typed, or kept as a bookmark.
      const all = staticScreens(operator ? "platform" : "(school)");
      for (const screen of all) add(screen, "(typed)");
      await drain();
      expect(crawl.findings.map((f) => `${f.screen} @${f.size}: ${f.problem}`)).toEqual([]);
    });
  }
});
