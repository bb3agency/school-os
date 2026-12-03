import { expect, test } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { F13_IDS, F13_OFFICE, F13_TEXT } from "./support/f13-links-api";
import { settle } from "./support/responsive";

/**
 * Browser acceptance of the wave F13 links (lead decision D99) against the stand-in and the
 * canned F13 API (e2e/support/f13-links-api.ts; synthetic data only), at 1366×768 with axe:
 *
 * - FR-FEE-281: the student record's "Fees" tab lists the fee account with the balance due and
 *   links to the account.
 * - FR-MSG-111: the join slip screen prints for selected students of a section; the print link
 *   carries the chosen ids only.
 * - FR-ONB-031: the go-live checklist shows the staff register step and links to the register.
 */

test.describe("wave F13 links (D99)", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test("the student record shows the fee accounts (FR-FEE-281)", async ({ page }) => {
    await signIn(page, `/students/${F13_IDS.student}`, F13_OFFICE);
    await settle(page);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.getByRole("tab", { name: "Fees" }).click();
    const panel = page.getByRole("tabpanel");
    await expect(panel.getByText("₹12,500.00")).toBeVisible();
    await expect(panel.getByText("₹2,500.00")).toBeVisible();
    const open = panel.getByRole("link", { name: /^Open account\s*:\s*2026-27$/ });
    await expect(open).toHaveAttribute("href", `/fees/accounts/${F13_IDS.account}`);
    await expectNoAxeViolations(page, "student record fees tab");
  });

  test("join slips for selected students (FR-MSG-111)", async ({ page }) => {
    await signIn(page, "/messages/slips", F13_OFFICE);
    await settle(page);
    await expect(
      page.getByRole("heading", { level: 1, name: "WhatsApp join slips" }),
    ).toBeVisible();
    // FR-MSG-112: the top bar places the page under Messages, like the other Messages pages.
    const where = page.getByRole("navigation", { name: "Where you are" });
    await expect(where.getByRole("link", { name: "Messages" })).toHaveAttribute(
      "href",
      "/messages",
    );
    await expect(page.getByText(/parent's language/)).toHaveCount(0);
    const section = page.getByLabel("Section", { exact: true });
    await expect(section.locator("option", { hasText: "A" }).first()).toBeAttached();
    await section.selectOption(F13_IDS.section);
    // The radios are segments: press the words, as a person does.
    await page.getByText("Selected students only", { exact: true }).click();
    await page.getByRole("checkbox", { name: new RegExp(F13_TEXT.second) }).check();
    await expect(page.getByText("1 student selected")).toBeVisible();
    const print = page.getByRole("link", { name: "Print join slips for selected students" });
    const href = (await print.getAttribute("href")) ?? "";
    expect(href).toContain(`/bff/api/v1/sections/${F13_IDS.section}/join-slips?`);
    expect(href).toContain(`student_ids=${F13_IDS.student2}`);
    expect(href).not.toContain(`student_ids=${F13_IDS.student}&`);
    expect(href).not.toContain("Synthetica");
    await expectNoAxeViolations(page, "join slips picker");
  });

  test("the go-live checklist has the staff register step (FR-ONB-031)", async ({ page }) => {
    await signIn(page, "/go-live", F13_OFFICE);
    await settle(page);
    await expect(page.getByRole("heading", { name: "Staff register filled in" })).toBeVisible();
    await expect(page.getByText("Nobody on the register yet · 0 teaching")).toBeVisible();
    await expect(page.getByRole("link", { name: "Open the staff register" })).toHaveAttribute(
      "href",
      "/staff-register",
    );
    await expectNoAxeViolations(page, "go-live staff register step");
  });
});
