import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { confirmItsYou, confirmQuestion, signIn } from "./support/live";

/**
 * The guided walks of docs/pilot/07-guided-walk.md, clicked as they are written (FR-SHW-009).
 *
 * OPT-IN, on the real local stack after `make demo-reset`: every step uses only the words the page
 * tells the presenter to look for. A correction can be approved once, so reset before each walk:
 *
 *   DEMO_LIVE=1 E2E_BASE_URL=http://localhost:3000 [GUIDED_WALK=short] \
 *     npx playwright test e2e/guided-walk-live.spec.ts --project=chromium --workers=1
 *
 * On a Sunday or a school holiday step 6 has no register to mark (the page says so).
 */
const LIVE = process.env.DEMO_LIVE === "1";
const SHORT = process.env.GUIDED_WALK === "short";
const SHOTS = path.resolve(process.cwd(), "..", "..", ".data", "guided-walk");
const SHORT_STEPS = [2, 4, 8, 9, 10];

test.use({ actionTimeout: 30_000, viewport: { width: 1366, height: 768 } });

/** A page by its name in the menu: straight, or by Ctrl K as the page says. */
async function openByMenu(page: Page, menu: string, address: string): Promise<void> {
  const link = page.getByRole("navigation").getByRole("link", { name: menu, exact: true }).first();
  if (await link.isVisible()) await link.click();
  else {
    await page.keyboard.press("Control+k");
    const box = page.getByRole("dialog").getByRole("combobox");
    await box.fill(menu);
    await page.getByRole("option", { name: menu }).first().click();
  }
  await page.waitForURL((url) => url.pathname === address);
}

const main = (page: Page) => page.getByRole("main");
const button = (page: Page, name: string) =>
  main(page).getByRole("button", { name, exact: true }).first();

interface Step {
  no: number;
  who: string;
  menu: string;
  address: string;
  run: (page: Page) => Promise<void>;
}

const STEPS: Step[] = [
  {
    no: 1,
    who: "principal.demo",
    menu: "Home",
    address: "/",
    run: async (page) => {
      await expect(main(page).getByText("The school today")).toBeVisible();
      await expect(main(page).getByText("Blocking problems")).toBeVisible();
    },
  },
  {
    no: 2,
    who: "office.demo",
    menu: "Board readiness",
    address: "/findings/readiness",
    run: async (page) => {
      await main(page)
        .getByRole("link", { name: /AP SSC/ })
        .first()
        .click();
      await expect(main(page).getByText("Format not yet confirmed").first()).toBeVisible();
      await main(page)
        .getByRole("row", { name: /Class X · A/ })
        .getByRole("link", { name: /Open section/ })
        .click();
      await page.waitForURL(/[?&]section=/);
      // The children of the section; "Open follow-ups" and the sections' own links are not theirs.
      await main(page)
        .getByRole("row")
        .getByRole("link", { name: /^Open(?! section| follow)/ })
        .first()
        .click();
      await expect(main(page).getByText("Print parent slip").first()).toBeVisible();
    },
  },
  {
    no: 3,
    who: "office.demo",
    menu: "Check before submitting",
    address: "/findings",
    run: async (page) => {
      await main(page).getByRole("row").nth(1).getByRole("link").first().click();
      for (const words of ["What was found", "How to fix it", "Request a correction"])
        await expect(main(page).getByText(words).first(), words).toBeVisible();
    },
  },
  {
    no: 4,
    who: "principal.demo",
    menu: "Correction requests",
    address: "/change-requests",
    run: async (page) => {
      await main(page).getByRole("link", { name: "Waiting for me", exact: true }).click();
      await main(page).getByRole("row").nth(1).getByRole("link").first().click();
      await main(page).getByText("Show the evidence").first().click();
      await button(page, "Approve").click();
      await page.getByRole("dialog").getByRole("button", { name: "Approve", exact: true }).click();
      const question = confirmQuestion(page);
      await question.waitFor({ state: "visible", timeout: 6_000 }).catch(() => undefined);
      if (await question.isVisible()) await confirmItsYou(page);
      await expect(main(page).getByText("Timeline").first()).toBeVisible();
      await expect(button(page, "Approve")).toBeHidden();
    },
  },
  {
    no: 5,
    who: "office.demo",
    menu: "Students",
    address: "/students",
    run: async (page) => {
      await main(page).getByLabel("Name, number, class or village").fill("vi-a");
      const answered = page.waitForResponse(/\/students\/search$/);
      await main(page).getByRole("button", { name: "Search", exact: true }).click();
      await answered;
      // A child with a blocking problem says "Fix these first"; the page says to take another.
      const rows = main(page).getByRole("row").locator('a[href*="/students/"]');
      await expect(rows.first()).toBeVisible();
      const children = await rows.evaluateAll((all) => all.map((a) => a.getAttribute("href")));
      for (const child of children) {
        await page.goto(child ?? "");
        await button(page, "Go to").click();
        await page.getByRole("menuitem", { name: "Issue a certificate" }).click();
        await main(page).getByText("Bonafide certificate").first().click();
        const issue = main(page).getByRole("button", { name: "Issue certificate" }).first();
        const blocked = main(page).getByText("Fix these first").first();
        await expect(issue.or(blocked).first()).toBeVisible();
        await page.waitForLoadState("networkidle");
        if (await blocked.isVisible()) continue;
        await main(page).getByLabel("Purpose", { exact: true }).selectOption({ index: 1 });
        await issue.click();
        await expect(
          main(page)
            .getByText(/BC\/\d{4}-\d{2}\/\d{4}/)
            .first(),
        ).toBeVisible();
        return;
      }
      throw new Error("no child of the class can get a certificate");
    },
  },
  {
    no: 6,
    who: "teacher6a.demo",
    menu: "Attendance",
    address: "/attendance",
    run: async (page) => {
      await page.setViewportSize({ width: 375, height: 812 });
      await expect(main(page).getByLabel("Section")).toContainText("Class VI · A");
      await main(page)
        .getByRole("radio", { name: /Absent/ })
        .first()
        .check({ force: true });
      await button(page, "Save attendance").click();
      await expect(main(page).getByText(/saved/i).first()).toBeVisible();
    },
  },
  {
    no: 7,
    who: "accounts.demo",
    menu: "Collect fees",
    address: "/fees/collect",
    run: async (page) => {
      await page.addInitScript("window.print = () => undefined");
      await page.reload();
      const box = main(page).getByLabel("Student name or admission number");
      await box.fill("SYN-003");
      const found = page.getByRole("option");
      await expect(found.first()).toBeVisible();
      const count = await found.count();
      for (let i = 0; i < count; i += 1) {
        if (i > 0) {
          await page.goto("/fees/collect");
          await box.fill("SYN-003");
          await expect(found.first()).toBeVisible();
        }
        await found.nth(i).click();
        await page.waitForLoadState("networkidle");
        const amount = main(page).getByLabel("Amount (₹)").first();
        if (!(await amount.isVisible())) continue;
        await amount.fill("100");
        await main(page)
          .getByRole("button", { name: /^Save and print/ })
          .click();
        await main(page)
          .getByRole("link", { name: "Open the receipt" })
          .or(main(page).getByRole("button", { name: "Open the receipt" }))
          .first()
          .click();
        await page.waitForURL(/\/fees\/receipts\//);
        return;
      }
      throw new Error("no student found by SYN-003 owes a fee");
    },
  },
  {
    no: 8,
    who: "principal.demo",
    menu: "Ask the school",
    address: "/ask",
    run: async (page) => {
      const box = main(page).getByRole("textbox").first();
      await box.fill("When does our fire NOC expire?");
      await main(page).getByRole("button", { name: "Ask", exact: true }).click();
      await expect(
        main(page)
          .getByText(/\d{2}\/\d{2}\/\d{4}|\d{1,2} \w+ \d{4}/)
          .last(),
      ).toBeVisible({ timeout: 60_000 });
      await expect(main(page).getByText(/fire/i).nth(1)).toBeVisible();
      await box.fill("When does the swimming pool open?");
      await main(page).getByRole("button", { name: "Ask", exact: true }).click();
      await expect(
        main(page)
          .getByText(/not found in (the )?school records/i)
          .first(),
      ).toBeVisible({ timeout: 60_000 });
    },
  },
  {
    no: 9,
    who: "owner.demo",
    menu: "Compliance certificates",
    address: "/compliance",
    run: async (page) => {
      await expect(main(page).getByText("Expires soon").first()).toBeVisible();
      await expect(main(page).getByText("Expired").first()).toBeVisible();
    },
  },
  {
    no: 10,
    who: "owner.demo",
    menu: "Weekly brief",
    address: "/brief",
    run: async (page) => {
      await main(page).getByText("Readiness by board and portal").scrollIntoViewIfNeeded();
      await main(page).getByText("More about fees").scrollIntoViewIfNeeded();
    },
  },
];

test.describe(`guided walk, ${SHORT ? "7" : "20"} minutes (FR-SHW-009)`, () => {
  test.skip(!LIVE, "opt-in: DEMO_LIVE=1 against the real local stack after make demo-reset");
  test.setTimeout(100_000);

  for (const step of STEPS.filter((s) => !SHORT || SHORT_STEPS.includes(s.no))) {
    test(`step ${step.no}: ${step.who}, ${step.menu}`, async ({ page }) => {
      mkdirSync(SHOTS, { recursive: true });
      const failed: string[] = [];
      page.on("response", async (response) => {
        const url = new URL(response.url());
        if (!url.pathname.startsWith("/bff/") || response.status() < 400) return;
        // A part the school has switched off (WhatsApp in the demo) answers 404 "module_unavailable".
        const body = await response.text().catch(() => "");
        if (response.status() === 404 && body.includes("module_unavailable")) return;
        failed.push(`${response.status()} ${url.pathname}`);
      });
      page.on("pageerror", (error) => failed.push(`page error: ${error.message}`));
      await signIn(page, step.who);
      if (step.no !== 1) await openByMenu(page, step.menu, step.address);
      try {
        await step.run(page);
      } finally {
        const name = `${SHORT ? "short" : "long"}-${String(step.no).padStart(2, "0")}.png`;
        await page.screenshot({ path: path.join(SHOTS, name) });
      }
      // "Confirm it's you" is asked by a refusal: that one is the design (SEC-005).
      expect(failed.filter((f) => !/^40[13] .*\/change-requests\//.test(f))).toEqual([]);
    });
  }
});
