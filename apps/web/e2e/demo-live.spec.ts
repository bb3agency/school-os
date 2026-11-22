import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

/**
 * Live walk of the demo school (wave F14; FR-DEMO-034; docs/guides/demo-school.md v0.3).
 *
 * OPT-IN: skipped unless DEMO_LIVE=1. It runs against the REAL local stack (`make dev-host`
 * after `make demo-reset`), never the stand-in API, and signs in at the local OIDC provider by
 * typing `synthetic|<code>|<role>|<n>`:
 *
 *   DEMO_LIVE=1 E2E_BASE_URL=http://localhost:3000 DEMO_CODE=demo-g3-a \
 *     npx playwright test e2e/demo-live.spec.ts --project=chromium --reporter=line
 *
 * DEMO_CODE is `tenants[0].code` from the demo-reset summary. DEMO_SHOTS (default
 * <repo>/.data/demo-screens, git-ignored) receives one screenshot per main screen, named
 * <nn>-<role>-<screen>.png, for the sales deck. Synthetic data only (invariant 11).
 * Every screen must answer without a server error, an error page or a failed BFF call.
 */

const LIVE = process.env.DEMO_LIVE === "1";
const CODE = process.env.DEMO_CODE ?? "demo-g1-a";
/** Class teacher of VI-A (report cards, remarks): `class_teacher_ordinal` in demo_modules.py. */
const VI_A_TEACHER = process.env.DEMO_CLASS_TEACHER ?? "27";
/** Playwright runs from apps/web: the repository's git-ignored .data folder is two levels up. */
const SHOTS =
  process.env.DEMO_SHOTS ?? path.resolve(process.cwd(), "..", "..", ".data", "demo-screens");

type Screen = { name: string; path: string; text?: RegExp };
type Walk = { role: string; ordinal?: string; screens: Screen[] };

const WALKS: Walk[] = [
  {
    role: "office_admin",
    screens: [
      { name: "home", path: "/" },
      { name: "students", path: "/students" },
      { name: "imports", path: "/imports" },
      { name: "findings", path: "/findings" },
      { name: "readiness", path: "/findings/readiness" },
      { name: "follow-ups", path: "/findings/readiness/follow-ups" },
      { name: "udise-todo", path: "/findings/udise-todo" },
      { name: "change-requests", path: "/change-requests" },
      { name: "attendance", path: "/attendance" },
      { name: "tc-requests", path: "/certificates/tc-requests" },
      { name: "certificates", path: "/certificates" },
      { name: "admissions", path: "/admissions" },
      { name: "admissions-board", path: "/admissions/board" },
      { name: "ptm", path: "/ptm" },
      { name: "staff-register", path: "/staff-register" },
      { name: "staff-trainings", path: "/staff-register/trainings" },
      { name: "staff-safety", path: "/staff-register/safety" },
      { name: "compliance-checks", path: "/compliance/checks" },
      { name: "committees", path: "/compliance/committees" },
      { name: "join-slips", path: "/messages/slips" },
    ],
  },
  {
    role: "principal",
    screens: [
      { name: "home", path: "/" },
      { name: "ask", path: "/ask" },
      { name: "compliance", path: "/compliance" },
      { name: "policies", path: "/compliance/policies" },
      { name: "disclosure", path: "/settings/disclosure" },
      { name: "calendar", path: "/settings/structure/calendar" },
      { name: "report-cards", path: "/report-cards" },
      { name: "hpc", path: "/hpc" },
      { name: "flags", path: "/flags" },
      { name: "year-end", path: "/year-end" },
      { name: "completeness", path: "/completeness" },
      { name: "eligibility", path: "/attendance-eligibility" },
      { name: "shortage-letters", path: "/attendance-eligibility/letters" },
      { name: "fee-approvals", path: "/fees/approvals" },
      { name: "go-live", path: "/go-live" },
      { name: "brief", path: "/brief" },
    ],
  },
  {
    role: "accountant",
    screens: [
      { name: "fees", path: "/fees" },
      { name: "dues", path: "/fees/dues" },
      { name: "collect", path: "/fees/collect" },
      { name: "addons", path: "/fees/addons" },
      { name: "sponsors", path: "/fees/sponsors" },
      { name: "siblings", path: "/fees/siblings" },
      { name: "promises", path: "/fees/promises" },
      { name: "receipts", path: "/fees/receipts" },
      { name: "fee-reports", path: "/fees/reports" },
    ],
  },
  {
    role: "exam_coordinator",
    screens: [
      { name: "marks", path: "/marks" },
      { name: "exam-schedule", path: "/exam-schedule" },
      { name: "exam-rooms", path: "/exam-schedule/rooms" },
      { name: "report-cards", path: "/report-cards" },
      { name: "schemes", path: "/report-cards/schemes" },
      { name: "subjects", path: "/settings/structure/subjects" },
      { name: "eligibility", path: "/attendance-eligibility" },
    ],
  },
  {
    role: "class_teacher",
    ordinal: VI_A_TEACHER,
    screens: [
      { name: "home", path: "/" },
      { name: "attendance", path: "/attendance" },
      { name: "marks", path: "/marks" },
      { name: "report-cards", path: "/report-cards" },
      { name: "flags", path: "/flags" },
      { name: "ptm", path: "/ptm" },
      { name: "acknowledge", path: "/compliance/acknowledge" },
    ],
  },
  {
    role: "owner",
    screens: [
      { name: "home", path: "/" },
      { name: "brief", path: "/brief" },
      { name: "users", path: "/settings/users" },
      { name: "school-settings", path: "/settings/school" },
      { name: "billing", path: "/settings/billing" },
      { name: "privacy-readiness", path: "/privacy/readiness" },
      { name: "go-live", path: "/go-live" },
    ],
  },
];

async function signIn(page: Page, subject: string): Promise<void> {
  await page.goto("/bff/auth/login?next=%2F");
  const provider = new URL(page.url()).origin; // the local sign-in page
  // The dev OIDC stub (mock-oauth2-server: placeholder "Enter any user/subject", button
  // "Sign-in") or a stand-in provider with a "Subject" label and a "Sign in" button.
  await page
    .getByPlaceholder(/user\/subject/i)
    .or(page.getByLabel("Subject"))
    .first()
    .fill(subject);
  await page.getByRole("button", { name: /^sign[- ]in$/i }).click();
  // Back on the app (not the provider's page, not a BFF hop) with a working session.
  await page.waitForURL((url) => url.origin !== provider && !url.pathname.startsWith("/bff/"), {
    timeout: 30_000,
  });
  await expect(page).not.toHaveURL(/no-access|signed-out|choose-school/);
  const session = await page.request.get("/bff/auth/session?kind=staff");
  expect(session.ok(), "signed in").toBe(true);
  await page.goto("/");
  await expect(page).not.toHaveURL(/\/bff\/|:\d+\/schoolos\//);
}

test.describe("demo school live walk (FR-DEMO-034)", () => {
  test.skip(!LIVE, "opt-in: DEMO_LIVE=1 against the real local stack after make demo-reset");
  test.setTimeout(10 * 60_000);

  for (const [index, walk] of WALKS.entries()) {
    // Screenshot numbers run on across the roles: <nn> is the screen's place in the whole walk.
    const first = WALKS.slice(0, index).reduce((n, w) => n + w.screens.length, 0);
    test(`${walk.role} sees every demo screen`, async ({ page }) => {
      mkdirSync(SHOTS, { recursive: true });
      const failures: string[] = [];
      page.on("response", (response) => {
        const url = new URL(response.url());
        if (url.pathname.startsWith("/bff/") && response.status() >= 500)
          failures.push(`${response.status()} ${url.pathname}`);
      });
      page.on("pageerror", (error) => failures.push(`page error: ${error.message}`));
      await signIn(page, `synthetic|${CODE}|${walk.role}|${walk.ordinal ?? "1"}`);
      for (const [offset, screen] of walk.screens.entries()) {
        const before = failures.length;
        const response = await page.goto(screen.path);
        expect.soft(response?.status() ?? 0, screen.path).toBeLessThan(400);
        await page.waitForLoadState("networkidle");
        const main = page.locator("main");
        await expect.soft(main, screen.path).toBeVisible();
        const body = (await main.innerText().catch(() => "")) ?? "";
        const problem =
          /something went wrong|couldn.t load|could not load|not responding|page not found/i.exec(
            body,
          );
        if (problem) failures.push(`${screen.path}: "${problem[0]}" on the page`);
        if (screen.text) await expect.soft(main, screen.path).toContainText(screen.text);
        const name = `${String(first + offset + 1).padStart(2, "0")}-${walk.role}-${screen.name}.png`;
        await page.screenshot({ path: path.join(SHOTS, name), fullPage: false });
        if (failures.length > before) failures.splice(before, 0, `-- ${screen.path}`);
      }
      expect(failures, failures.join("\n")).toEqual([]);
    });
  }
});
