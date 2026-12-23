import { expect, test, type Dialog, type Page } from "@playwright/test";
import { signIn } from "./support/a11y-helpers";
import { PHONE_TEACHER, childName } from "./support/phone-api";
import { settle } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * "You have unsaved changes" in a real browser, with the real Next.js router (docs/17 §4.1;
 * FR-DDA-511, FR-DDA-515): menu links, Back, the skip link and closing the tab. jsdom has no history
 * traversal and no router, so component tests cannot show these. Needs E2E_STAND_IN=1.
 */

const STAND_IN = process.env.E2E_STAND_IN === "1";
const STAND_IN_API = `http://localhost:${API_PORT}`;

/** Answer every dialog the page opens, and keep what was asked. */
function answering(page: Page, ok: () => boolean): string[] {
  const asked: string[] = [];
  page.on("dialog", (dialog: Dialog) => {
    asked.push(dialog.type());
    void (ok() ? dialog.accept() : dialog.dismiss());
  });
  return asked;
}

const at = (page: Page, pathname: string) =>
  expect(page).toHaveURL((url) => url.pathname === pathname);

const menuLink = (page: Page, name: string) =>
  page.getByRole("navigation", { name: "Main" }).getByRole("link", { name, exact: true });

const absent = (page: Page, roll: number) =>
  page
    .getByRole("group", { name: `Attendance of ${childName(roll)}`, exact: true })
    .getByRole("radio", { name: "Absent" });

const attendanceHeading = (page: Page) =>
  page.getByRole("heading", { level: 1, name: "Attendance", exact: true });

/** /support, then Attendance through the menu (so Back stays inside the app), one mark typed. */
async function dirtyAttendance(page: Page) {
  expect((await page.request.post(`${STAND_IN_API}/__e2e/reset`)).status()).toBe(204);
  await signIn(page, "/support", PHONE_TEACHER);
  await at(page, "/support");
  await settle(page);
  await menuLink(page, "Attendance").click();
  await at(page, "/attendance");
  await absent(page, 3).check();
}

test.describe("unsaved entries and leaving the page (stand-in API)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test("a menu link and Back ask once; Cancel keeps the page and the marks (FR-DDA-515)", async ({
    page,
  }) => {
    await dirtyAttendance(page);
    let ok = false;
    const asked = answering(page, () => ok);

    await menuLink(page, "Home").click();
    await expect.poll(() => asked).toEqual(["confirm"]);
    await at(page, "/attendance");
    await expect(absent(page, 3)).toBeChecked();

    for (const times of [2, 3]) {
      await page.goBack();
      await expect.poll(() => asked.length).toBe(times);
      await at(page, "/attendance");
      await expect(absent(page, 3)).toBeChecked();
    }

    // OK: one Back press reaches the page before, and that page is the one drawn.
    ok = true;
    await page.goBack();
    await expect.poll(() => asked.length).toBe(4);
    await at(page, "/support");
    await expect(attendanceHeading(page)).toHaveCount(0);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Support");
    expect(asked).toHaveLength(4);
  });

  test("FR-DDA-511: Back to the kept marks asks nothing on arrival; leaving again asks once", async ({
    page,
  }) => {
    await dirtyAttendance(page);
    const asked = answering(page, () => true);

    await menuLink(page, "Home").click();
    await at(page, "/");
    expect(asked).toEqual(["confirm"]);

    // Attendance keeps what was typed (FR-ATT-034), so the marks are unsaved again on arrival.
    await page.goBack();
    await at(page, "/attendance");
    await expect(absent(page, 3)).toBeChecked();
    await settle(page);
    await at(page, "/attendance");
    expect(asked).toEqual(["confirm"]);

    await page.goBack();
    await expect.poll(() => asked).toEqual(["confirm", "confirm"]);
    await at(page, "/support");
    await expect(attendanceHeading(page)).toHaveCount(0);
  });

  test("the skip link asks nothing and Back still asks after it (FR-DDA-515)", async ({ page }) => {
    await dirtyAttendance(page);
    const asked = answering(page, () => false);

    const skip = page.getByRole("link", { name: "Skip to main content" });
    await skip.focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/attendance#/);
    expect(asked).toEqual([]);

    // The first Back only leaves the "#main" part of the address; the next one leaves the page.
    await page.goBack();
    await at(page, "/attendance");
    await page.goBack();
    await expect.poll(() => asked).toEqual(["confirm"]);
    await at(page, "/attendance");
    await expect(absent(page, 3)).toBeChecked();
  });

  test("closing the tab asks the browser's own question (FR-DDA-515)", async ({ page }) => {
    await dirtyAttendance(page);
    const asked = answering(page, () => false);
    await page.close({ runBeforeUnload: true });
    await expect.poll(() => asked).toEqual(["beforeunload"]);
    await expect(absent(page, 3)).toBeChecked();
  });
});
