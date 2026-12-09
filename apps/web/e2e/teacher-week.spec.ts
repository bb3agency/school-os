import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import { PHONE_IDS, PHONE_TEACHER, childId, childName, type phoneSaves } from "./support/phone-api";
import { measure, problems, settle, smallTouchTargets } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * Wave Q5-14 (docs/03 §3.146): a teacher's week, on an Android phone (375×812, touch, slow 3G,
 * signal lost and back) and on the shared office PC by keyboard only and at 200% zoom. The canned
 * class of 50 of e2e/support/phone-api.ts; synthetic data only. Needs E2E_STAND_IN=1.
 */

const STAND_IN = process.env.E2E_STAND_IN === "1";
const STAND_IN_API = `http://localhost:${API_PORT}`;

type Saves = ReturnType<typeof phoneSaves>;

async function stored(page: Page): Promise<Saves> {
  return (await page.request.get(`${STAND_IN_API}/__e2e/phone/saves`)).json() as Promise<Saves>;
}

async function start(page: Page, path: string) {
  expect((await page.request.post(`${STAND_IN_API}/__e2e/reset`)).status()).toBe(204);
  await signIn(page, "/support", PHONE_TEACHER);
  await expect(page).toHaveURL((url) => url.pathname === "/support");
  await page.goto(path);
  await settle(page);
}

async function openMarks(page: Page) {
  const exam = page.getByLabel("Exam", { exact: true });
  await expect(exam.locator(`option[value="${PHONE_IDS.exam}"]`)).toBeAttached();
  await exam.selectOption(PHONE_IDS.exam);
  await page.getByLabel("Subject", { exact: true }).selectOption("Mathematics");
}

/** What Excel or Google Sheets puts on the clipboard for a few cells of one column. */
async function pasteInto(page: Page, label: string, text: string) {
  await page.getByLabel(label, { exact: true }).evaluate((box, value) => {
    const data = new DataTransfer();
    data.setData("text/plain", value);
    box.dispatchEvent(
      new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }),
    );
  }, text);
}

/** Chrome's "Slow 3G" preset. */
async function slow3g(page: Page) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Network.enable");
  await cdp.send("Network.emulateNetworkConditions", {
    offline: false,
    latency: 400,
    downloadThroughput: (500 * 1024) / 8,
    uploadThroughput: (500 * 1024) / 8,
  });
}

test.describe("wave Q5-14: a teacher's week (stand-in API)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.describe("on an Android phone", () => {
    test.use({ viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true });

    test("attendance over slow 3G, the signal lost while saving and back: saved once (FR-QA5-198)", async ({
      page,
      context,
    }) => {
      await start(page, "/attendance");
      await slow3g(page);
      for (const roll of [3, 17, 45]) {
        await page
          .getByRole("group", { name: `Attendance of ${childName(roll)}`, exact: true })
          .getByRole("radio", { name: "Absent" })
          .tap();
      }
      await page
        .getByRole("group", { name: `Attendance of ${childName(8)}`, exact: true })
        .getByRole("radio", { name: "Late" })
        .tap();
      await expect(page.getByText("46 present, 3 absent, 1 late")).toBeVisible();
      expect(await page.evaluate(smallTouchTargets), "targets under 44 px").toEqual([]);
      expect(problems(await measure(page)), "attendance layout").toEqual([]);

      await context.setOffline(true);
      await page.getByRole("button", { name: "Save attendance" }).tap();
      await expect(
        page.getByText("No network. It will be sent when the network is back."),
      ).toBeVisible();
      // The radios wait while the day is being sent: a stray tap changes nothing.
      await expect(
        page
          .getByRole("group", { name: `Attendance of ${childName(4)}`, exact: true })
          .getByRole("radio", { name: "Absent" }),
      ).toBeDisabled();
      expect((await stored(page)).saves.attendance).toBeUndefined();
      await context.setOffline(false);
      await expect.poll(async () => (await stored(page)).saves.attendance).toBe(1);
      await expect(page.getByText(/^Saved/).first()).toBeVisible();
      const { attendance } = await stored(page);
      const of = (roll: number) =>
        Object.entries(attendance).find(([key]) => key.startsWith(childId(roll)))?.[1];
      expect(of(17)).toMatchObject({ status: "absent" });
      expect(of(8)).toMatchObject({ status: "late" });
    });

    test("marks: a column pasted from a sheet fills the next students, not one box (FR-QA5-195)", async ({
      page,
    }) => {
      await start(page, "/marks");
      await openMarks(page);
      await pasteInto(page, `Marks of ${childName(1)}`, "41\r\n38.5\r\nAB\r\n");
      await expect(page.getByLabel(`Marks of ${childName(1)}`, { exact: true })).toHaveValue("41");
      await expect(page.getByText("3 of 50 typed")).toBeVisible();
      await expect(
        page.getByText(`Pasted 3 marks: from 1 ${childName(1)} to 3 ${childName(3)}.`, {
          exact: false,
        }),
      ).toBeVisible();
      await page.getByRole("button", { name: "Next student" }).tap();
      await expect(page.getByLabel(`Marks of ${childName(2)}`, { exact: true })).toHaveValue(
        "38.5",
      );
      await expectNoAxeViolations(page, "marks after a paste");
      await page.getByRole("button", { name: "Save marks" }).tap();
      await expect(page.getByText("Saved 3 marks.")).toBeVisible();
      const { marks } = await stored(page);
      expect(marks[`${childId(2)}:Mathematics`]).toMatchObject({ marks: "38.5", absent: false });
      expect(marks[`${childId(3)}:Mathematics`]).toMatchObject({ marks: null, absent: true });
    });
  });

  test.describe("on the shared office PC", () => {
    test.use({ viewport: { width: 1366, height: 768 } });

    test("keyboard only: marks down a column, then Lock now asks before dropping them (FR-QA5-196)", async ({
      page,
    }) => {
      await start(page, "/marks");
      await openMarks(page);
      const box = (roll: number) => page.getByLabel(`Marks of ${childName(roll)}`, { exact: true });
      await box(1).focus();
      await page.keyboard.type("44");
      await page.keyboard.press("Enter");
      await expect(box(2)).toBeFocused();
      await page.keyboard.type("51");
      await page.keyboard.press("ArrowDown");
      await expect(box(3)).toBeFocused();
      await expect(page.getByText("2 of 50 typed")).toBeVisible();

      const asked: string[] = [];
      page.once("dialog", (dialog) => {
        asked.push(dialog.message());
        void dialog.dismiss();
      });
      const lock = page.getByRole("button", { name: "Lock now" }).first();
      await lock.focus();
      await page.keyboard.press("Enter");
      await expect.poll(() => asked.length).toBe(1);
      expect(asked[0]).toContain("If you lock now, it is lost.");
      await expect(page).toHaveURL((url) => url.pathname === "/marks");
      await expect(box(2)).toHaveValue("51");

      page.on("dialog", (dialog) => void dialog.accept());
      await lock.focus();
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL((url) => url.pathname.endsWith("/signed-out"));
    });

    test("at 200% zoom attendance still fits and Save is in reach (FR-QA5-199)", async ({
      page,
    }) => {
      // 1366×768 at 200%: the page lays out in 683×384 CSS pixels.
      await page.setViewportSize({ width: 683, height: 384 });
      await start(page, "/attendance");
      await page
        .getByRole("group", { name: `Attendance of ${childName(5)}`, exact: true })
        .getByRole("radio", { name: "Absent" })
        .check();
      expect(problems(await measure(page)), "attendance at 200%").toEqual([]);
      const save = page.getByRole("button", { name: "Save attendance" });
      await expect(save).toBeInViewport();
      await save.focus();
      await page.keyboard.press("Enter");
      await expect.poll(async () => (await stored(page)).saves.attendance).toBe(1);
    });
  });
});
