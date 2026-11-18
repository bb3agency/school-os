import { expect, test, type Page } from "@playwright/test";
import { expectFocusRing, expectNoAxeViolations, pressOn, signIn } from "./support/a11y-helpers";
import { F12_IDS, F12_TEACHER, F12_TEXT, type F12MarksWrite } from "./support/f12-api";
import { measure, problems, settle } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * Browser acceptance of unsaved entry recovery in the marks grid (ADR-0078, lead decision D95;
 * FR-MRK-061..FR-MRK-066, FR-ATT-081, FR-ATT-088) against the stand-in IdP and the canned F12
 * API (e2e/support/f12-api.ts; synthetic data only).
 *
 * The browser goes offline (`context.setOffline`), the teacher types marks by keyboard, the save
 * fails and the entries stay with a plain-language error and Retry; back online, Retry saves
 * once with the same Idempotency-Key. A reload offers the kept draft (Restore / Discard), never
 * sends it on its own, and the device copy holds ids and marks only. At 1366×768: no WCAG 2.2
 * AA axe violations and no layout problems. Needs E2E_STAND_IN=1, like the other signed-in
 * suites.
 */

const STAND_IN = process.env.E2E_STAND_IN === "1";
const STAND_IN_API = `http://localhost:${API_PORT}`;
const DRAFT_PREFIX = "sos.draft.entry.";

async function lastWrite(page: Page): Promise<{ marks: F12MarksWrite | null; stored: number }> {
  const response = await page.request.get(`${STAND_IN_API}/__e2e/f12/last-write`);
  return response.json() as never;
}

/** The entry drafts this device keeps, with their stored text (the app origin's storage). */
async function drafts(page: Page): Promise<Record<string, string>> {
  return page.evaluate((prefix) => {
    const out: Record<string, string> = {};
    // Reads only (ADR-0078): the test checks what the app keeps on the device.
    // eslint-disable-next-line no-restricted-properties
    const store = window.localStorage;
    for (const key of Object.keys(store)) {
      if (key.startsWith(prefix)) out[key] = store.getItem(key) ?? "";
    }
    return out;
  }, DRAFT_PREFIX);
}

async function expectLayout(page: Page, label: string) {
  expect(problems(await measure(page)), `${label} layout`).toEqual([]);
}

async function openGrid(page: Page) {
  await page.goto("/marks");
  await settle(page);
  await expect(page.getByRole("heading", { level: 1, name: "Marks" })).toBeVisible();
  const section = page.getByLabel("Section", { exact: true });
  await expect(section.locator("option", { hasText: "9" }).first()).toBeAttached();
  await section.focus();
  await expectFocusRing(section, "Section");
  await section.selectOption(F12_IDS.section9A);
  const exam = page.getByLabel("Exam", { exact: true });
  await expect(exam.locator("option", { hasText: F12_TEXT.exam })).toBeAttached();
  await exam.selectOption(F12_IDS.exam);
  await expect(page.getByLabel(`Marks of ${F12_TEXT.kiran}`)).toBeVisible();
}

test.describe("wave F12 unsaved entry recovery (stand-in IdP)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    const reset = await page.request.post(`${STAND_IN_API}/__e2e/reset`);
    expect(reset.status()).toBe(204);
    await page.setViewportSize({ width: 1366, height: 768 });
    await signIn(page, "/support", F12_TEACHER);
    await expect(page).toHaveURL((url) => url.pathname === "/support");
  });

  test("marks: offline save keeps the entries, Retry saves once with the same key (FR-MRK-061..066)", async ({
    page,
    context,
  }) => {
    await openGrid(page);
    await expectNoAxeViolations(page, "marks grid");
    await expectLayout(page, "marks grid");

    // The connection drops: the offline line shows, typing goes on (keyboard only).
    await context.setOffline(true);
    await expect(page.getByText("You are offline")).toBeVisible();
    const subject = page.getByLabel("Subject", { exact: true });
    await subject.focus();
    await page.keyboard.type("Maths");
    const ravi = page.getByLabel(`Marks of ${F12_TEXT.ravi}`);
    await ravi.focus();
    await page.keyboard.type("42");
    await page.keyboard.press("Enter"); // next student
    await page.keyboard.type("ab");
    await page.keyboard.press("Enter");
    await page.keyboard.type("67.5");
    await expect.poll(async () => Object.keys(await drafts(page))).toHaveLength(1);

    // The device copy holds ids and marks only: no names, no admission numbers.
    const stored = Object.values(await drafts(page)).join("\n");
    expect(stored).not.toMatch(/Synthetica|SYN-|Ravi|Anusha|Kiran/);
    expect(stored).toContain(F12_IDS.ravi);

    await pressOn(page.getByRole("button", { name: "Save marks" }), "Enter", "save");
    const failed = page.getByRole("alert").filter({ hasText: "Not saved" });
    await expect(failed).toContainText("This computer is offline.");
    await expect(ravi).toHaveValue("42");
    await expectNoAxeViolations(page, "marks save failed");
    await expectLayout(page, "marks save failed");
    expect((await lastWrite(page)).stored).toBe(0);

    // Back online: Retry saves once; the device copy goes.
    await context.setOffline(false);
    await expect(page.getByText("You are offline")).toHaveCount(0);
    await pressOn(failed.getByRole("button", { name: "Retry" }), "Enter", "retry");
    await expect(page.getByText("Not saved", { exact: true })).toHaveCount(0);
    await expect(ravi).toHaveValue("");
    await expect.poll(async () => Object.keys(await drafts(page))).toHaveLength(0);
    const write = await lastWrite(page);
    expect(write.stored).toBe(1);
    expect(write.marks?.idempotency_key).toMatch(/^[A-Za-z0-9_-]{8,128}$/);
    expect(write.marks?.entries).toContainEqual(
      expect.objectContaining({ student_id: F12_IDS.anusha, absent: true }),
    );
  });

  test("marks: a reload offers the kept entries and sends nothing until Restore and Save (FR-MRK-061)", async ({
    page,
  }) => {
    await openGrid(page);
    await page.getByLabel("Subject", { exact: true }).fill("Science");
    await page.getByLabel(`Marks of ${F12_TEXT.kiran}`).fill("55");
    await expect.poll(async () => Object.keys(await drafts(page))).toHaveLength(1);

    // The tab closes with marks not saved: the browser asks first; accept and reload.
    page.on("dialog", (dialog) => void dialog.accept());
    await page.reload();
    await settle(page);
    await openGrid(page);
    const offer = page.getByText(/You have unsaved entries from/);
    await expect(offer).toBeVisible();
    await expect(page.getByLabel(`Marks of ${F12_TEXT.kiran}`)).toHaveValue("");
    expect((await lastWrite(page)).stored).toBe(0);
    await expectNoAxeViolations(page, "marks draft offer");
    await expectLayout(page, "marks draft offer");

    await pressOn(page.getByRole("button", { name: "Restore" }), "Enter", "restore");
    await expect(page.getByLabel(`Marks of ${F12_TEXT.kiran}`)).toHaveValue("55");
    expect((await lastWrite(page)).stored).toBe(0);
    await pressOn(page.getByRole("button", { name: "Save marks" }), "Enter", "save");
    await expect.poll(async () => (await lastWrite(page)).stored).toBe(1);
    await expect.poll(async () => Object.keys(await drafts(page))).toHaveLength(0);
  });
});
