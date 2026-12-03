import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, signIn } from "./support/a11y-helpers";
import {
  PHONE_IDS,
  PHONE_PRINCIPAL,
  PHONE_TEACHER,
  childId,
  childName,
  type phoneSaves,
} from "./support/phone-api";
import { measure, problems, settle, smallTouchTargets } from "./support/responsive";
import { API_PORT } from "./support/stand-in";
import { fillSignIn } from "./support/sign-in";

/**
 * Wave Y1-3 (lead decision D111, docs/03 §3.112): a class teacher's school days and the
 * principal's decisions on an Android phone (360×800, touch) over a connection that drops.
 * Requests are cut off before they leave, or after the school has answered (the save was stored
 * but the phone never heard), with Playwright's own network control against the stand-in and
 * the canned API of e2e/support/phone-api.ts, which checks versions and Idempotency-Keys like the
 * API. Synthetic data only. Needs E2E_STAND_IN=1.
 */

const STAND_IN = process.env.E2E_STAND_IN === "1";
const STAND_IN_API = `http://localhost:${API_PORT}`;

test.use({ viewport: { width: 360, height: 800 }, hasTouch: true, isMobile: true });

type Saves = ReturnType<typeof phoneSaves>;

async function stored(page: Page): Promise<Saves> {
  return (await page.request.get(`${STAND_IN_API}/__e2e/phone/saves`)).json() as Promise<Saves>;
}

/** The next matching request reaches the school and is stored; its answer never arrives. */
async function loseAnswer(page: Page, path: RegExp, method: string) {
  let lost = false;
  await page.route(path, async (route) => {
    if (lost || route.request().method() !== method) return route.fallback();
    lost = true;
    await route.fetch();
    return route.abort("connectionreset");
  });
}

/** The next matching GETs are cut off before they leave the phone. */
async function dropReads(page: Page, path: RegExp, times: number) {
  let left = times;
  await page.route(path, (route) => {
    if (left <= 0 || route.request().method() !== "GET") return route.fallback();
    left -= 1;
    return route.abort("connectionreset");
  });
}

async function expectPhoneLayout(page: Page, label: string) {
  expect(problems(await measure(page)), `${label} layout`).toEqual([]);
  expect(await page.evaluate(smallTouchTargets), `${label}: targets under 44 px`).toEqual([]);
}

async function start(page: Page, subject: string, path: string) {
  expect((await page.request.post(`${STAND_IN_API}/__e2e/reset`)).status()).toBe(204);
  await signIn(page, "/support", subject);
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

test.describe("wave Y1-3: the teacher's phone on a bad connection (stand-in API)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test("attendance: three taps from home, a double tap and a lost answer save once (FR-PHN-004)", async ({
    page,
  }) => {
    await start(page, PHONE_TEACHER, "/");
    // The only section and today open by themselves.
    await page.getByRole("link", { name: /Take attendance/ }).tap();
    const second = page.getByRole("group", { name: `Attendance of ${childName(2)}`, exact: true });
    const absent = second.getByRole("radio", { name: "Absent" });
    await absent.tap();
    await expect(page.getByText("49 present, 1 absent")).toBeVisible();
    await expectPhoneLayout(page, "attendance");

    await loseAnswer(page, /\/sections\/[^/]+\/attendance$/, "POST");
    const save = page.getByRole("button", { name: "Save attendance" });
    await save.dblclick();
    await expect(page.getByText(/Trying again automatically/)).toBeVisible();
    await page.getByRole("button", { name: "Try now" }).tap();
    await expect(page.getByText(/^Saved/).first()).toBeVisible();
    await expect(page.getByText("Changes not saved")).toHaveCount(0);
    const { saves, attendance } = await stored(page);
    expect(saves.attendance).toBe(1);
    const [key] = Object.keys(attendance).filter((k) => k.startsWith(childId(2)));
    expect(attendance[key ?? ""]).toEqual({ status: "absent", version: 1 });
  });

  test("half a day, the day across classes and the month's register (FR-FIT-080, FR-FIT-083, FR-FIT-084)", async ({
    page,
  }) => {
    await start(page, PHONE_TEACHER, "/attendance");
    const mark = (roll: number, status: string) =>
      page
        .getByRole("group", { name: `Attendance of ${childName(roll)}`, exact: true })
        .getByRole("radio", { name: status })
        .tap();
    await mark(2, "Half day");
    await mark(3, "Absent");
    await expect(page.getByText("48 present, 1 absent, 1 half day")).toBeVisible();
    await expectPhoneLayout(page, "attendance with half days");
    await page.getByRole("button", { name: "Save attendance" }).tap();
    await expect(page.getByText(/^Saved/).first()).toBeVisible();
    const { attendance } = await stored(page);
    expect(Object.entries(attendance).find(([k]) => k.startsWith(childId(2)))?.[1]).toEqual({
      status: "half_day",
      version: 1,
    });

    await expect(page.getByText("Changes not saved")).toHaveCount(0);
    await expect(async () => {
      await page.getByText("All classes", { exact: true }).tap();
      await expect(page.getByRole("radio", { name: "All classes" })).toBeChecked({ timeout: 1000 });
    }).toPass();
    await expect(page.getByText(/children came/)).toHaveText("88 of 92 children came.");
    await expect(page.getByText(/Not marked yet: 10-A/)).toBeVisible();
    const away = page.getByRole("list", { name: "Children to ask after" });
    await expect(away.getByRole("listitem")).toHaveCount(4);
    await expect(away.getByText("4 days in a row").first()).toBeVisible();
    await expectPhoneLayout(page, "the day across classes");
    await expectNoAxeViolations(page, "the day across classes");

    await expect(async () => {
      await page.getByText("Month register", { exact: true }).tap();
      await expect(page.getByRole("radio", { name: "Month register" })).toBeChecked({
        timeout: 1000,
      });
    }).toPass();
    const register = page.getByRole("table");
    await expect(register.getByRole("rowheader", { name: "Children present" })).toBeAttached();
    await expect(register.getByText("½", { exact: false }).first()).toBeAttached();
    await expectPhoneLayout(page, "the month register");
    // FR-FIT-082: a class of 50 in a month of at most 27 days on two sheets (it was eight).
    await page.setViewportSize({ width: 1366, height: 768 });
    const pdf = (await page.pdf({ preferCSSPageSize: true })).toString("latin1");
    expect(pdf.match(/\/Type\s*\/Page\b/g)?.length).toBeLessThanOrEqual(2);
  });

  test("attendance saved without a network survives a reload and is sent when it returns", async ({
    page,
    context,
  }) => {
    await start(page, PHONE_TEACHER, "/attendance");
    await page
      .getByRole("group", { name: `Attendance of ${childName(4)}`, exact: true })
      .getByRole("radio", { name: "Absent" })
      .tap();
    await context.setOffline(true);
    await page.getByRole("button", { name: "Save attendance" }).tap();
    await expect(
      page.getByText("No network. It will be sent when the network is back."),
    ).toBeVisible();
    expect((await stored(page)).saves.attendance).toBeUndefined();
    // The phone closes the tab; the teacher opens the page again later.
    page.on("dialog", (dialog) => void dialog.accept());
    await context.setOffline(false);
    await page.reload();
    await expect.poll(async () => (await stored(page)).saves.attendance).toBe(1);
    await expect(page.getByText("Changes not saved")).toHaveCount(0);
  });

  test("marks: the boxes come first, the keypad stays open and Absent is one tap (FR-PHN-001, FR-PHN-010)", async ({
    page,
  }) => {
    await start(page, PHONE_TEACHER, "/marks");
    await openMarks(page);
    const subject = await page.getByLabel("Subject", { exact: true }).boundingBox();
    const table = await page
      .getByRole("heading", { name: /Synthetica Formative 1/ })
      .last()
      .boundingBox();
    expect(subject?.y ?? 0).toBeLessThan(table?.y ?? 0);

    const box = (roll: number) => page.getByLabel(`Marks of ${childName(roll)}`, { exact: true });
    await expect(page.getByText("0 of 50 typed")).toBeVisible();
    await expect(box(1)).toHaveAttribute("inputmode", "decimal");
    await box(1).tap();
    await page.keyboard.type("42");
    await page.getByRole("button", { name: "Next student" }).tap();
    await expect(box(2)).toBeFocused();
    // The number keypad has no letters: absent is a button, pressed again it is undone.
    const absent = page.getByRole("button", { name: `${childName(2)} was absent` });
    await absent.tap();
    await expect(absent).toHaveAttribute("aria-pressed", "true");
    await expect(box(2)).toHaveValue("AB");
    await page.getByRole("button", { name: "Next student" }).tap();
    await expect(box(3)).toBeFocused();
    await page.keyboard.type("31.5");
    await expectPhoneLayout(page, "marks");
    await expectNoAxeViolations(page, "marks on a phone");

    await loseAnswer(page, /\/exams\/[^/]+\/marks$/, "POST");
    await expect(page.getByText("3 of 50 typed")).toBeVisible();
    await page.getByRole("button", { name: "Save marks" }).dblclick();
    const failed = page.getByRole("alert").filter({ hasText: "Not saved" });
    await failed.getByRole("button", { name: "Retry" }).tap();
    await expect(page.getByText("Saved 3 marks.")).toBeVisible();
    const { saves, marks } = await stored(page);
    expect(saves.marks).toBe(1);
    expect(marks[`${childId(2)}:Mathematics`]).toMatchObject({ absent: true, marks: null });
  });

  test("marks typed before the tab was lost or the session ended are found again (FR-PHN-007)", async ({
    page,
    context,
  }) => {
    page.on("dialog", (dialog) => void dialog.accept());
    await start(page, PHONE_TEACHER, "/marks");
    await openMarks(page);
    await page.getByLabel(`Marks of ${childName(1)}`, { exact: true }).fill("42");
    // The session ends while the teacher types: Save leads to sign-in and back to this page.
    await context.clearCookies();
    await page.getByRole("button", { name: "Save marks" }).tap();
    await page.waitForURL((url) => url.pathname !== "/marks");
    await fillSignIn(page, PHONE_TEACHER);
    await expect(page).toHaveURL((url) => url.pathname === "/marks");

    const waiting = page.getByText("Marks not saved yet");
    await expect(waiting).toBeVisible();
    await page.getByRole("button", { name: /Synthetica Formative 1/ }).tap();
    await page.getByRole("button", { name: "Restore" }).tap();
    await expect(page.getByLabel(`Marks of ${childName(1)}`, { exact: true })).toHaveValue("42");
    await expect(waiting).toHaveCount(0);
    await page.getByRole("button", { name: "Save marks" }).tap();
    await expect.poll(async () => (await stored(page)).saves.marks).toBe(1);
  });

  test("remarks: Back asks, a lost answer is not an error, someone else's remark is shown (FR-PHN-002..004, FR-PHN-012)", async ({
    page,
  }) => {
    await start(page, PHONE_TEACHER, "/report-cards");
    await page.getByRole("tab", { name: "Remarks" }).tap();
    const box = (roll: number) => page.getByLabel(`Remark for ${childName(roll)}`, { exact: true });
    await box(1).fill("Reads well and helps others.");
    await expectPhoneLayout(page, "remarks");
    // Nothing of this is kept on the device (text about a child): Back must not drop it.
    const asked: string[] = [];
    page.on("dialog", (dialog) => {
      asked.push(dialog.message());
      void dialog.dismiss();
    });
    await page.evaluate(() => window.history.back());
    await expect.poll(() => asked.length).toBe(1);
    expect(asked[0]).toContain("not saved yet");
    await expect(box(1)).toHaveValue("Reads well and helps others.");

    await loseAnswer(page, /\/report-card-remarks$/, "PUT");
    // FR-PHN-012: one tap, right after typing. Save must not slip from under the finger when the
    // bottom bar comes back.
    await box(1).tap();
    const spot = await page.getByRole("button", { name: "Save 1 remark" }).boundingBox();
    if (!spot) throw new Error("no Save button");
    await page.touchscreen.tap(spot.x + spot.width / 2, spot.y + spot.height / 2);
    await expect(page.getByText(/had reached the school/)).toBeVisible();
    await expect(page.getByText("Not saved", { exact: true })).toHaveCount(0);
    expect((await stored(page)).saves.remarks).toBe(1);

    // Someone else writes the next child's remark while the teacher types one.
    await box(2).fill("Works steadily in class.");
    await page.request.post(`${STAND_IN_API}/__e2e/phone/remark`, {
      data: { student: childId(2), text: "Good progress in Telugu." },
    });
    await page.getByRole("button", { name: "Save 1 remark" }).tap();
    await expect(page.getByText("Saved now: Good progress in Telugu.")).toBeVisible();
    await expect(box(2)).toHaveValue("Works steadily in class.");
    expect((await stored(page)).remarks[childId(2)]).toBe("Good progress in Telugu.");
    // Seen and decided: the next save goes through.
    await page.getByRole("button", { name: "Save 1 remark" }).tap();
    await expect
      .poll(async () => (await stored(page)).remarks[childId(2)])
      .toBe("Works steadily in class.");
    await expect(page.getByText(/Saved now:/)).toHaveCount(0);
  });

  test("parent-teacher meeting: one tap per family, kept over a reload, saved once (FR-PHN-004, FR-PHN-005)", async ({
    page,
  }) => {
    await start(page, PHONE_TEACHER, `/ptm/${PHONE_IDS.meeting}`);
    const family = (roll: number) =>
      page.getByRole("group", { name: `Did the family of ${childName(roll)} come` });
    await family(1).getByText("Came", { exact: true }).tap();
    await family(2).getByText("Did not come", { exact: true }).tap();
    await expect(page.getByRole("button", { name: "Save attendance" })).toBeInViewport();
    await expectPhoneLayout(page, "meeting");

    page.on("dialog", (dialog) => void dialog.accept());
    await page.reload();
    await page.getByRole("button", { name: "Restore" }).tap();
    await expect(family(2).getByRole("radio", { name: "Did not come" })).toBeChecked();

    await loseAnswer(page, /\/ptm-events\/[^/]+\/sections\/[^/]+\/attendance$/, "PUT");
    await page.getByRole("button", { name: "Save attendance" }).dblclick();
    await expect(page.getByText("Saved.", { exact: true })).toBeVisible();
    await expect(page.getByText("Not saved", { exact: true })).toHaveCount(0);
    const { saves, came } = await stored(page);
    expect(saves.came).toBe(1);
    expect(came[childId(1)]?.attended).toBe(true);
    expect(came[childId(2)]?.attended).toBe(false);
  });

  test("a dropped request leaves Try again, never an empty list (FR-PHN-006)", async ({ page }) => {
    await start(page, PHONE_TEACHER, "/support");
    // One lost GET /me is asked again without anyone noticing.
    await dropReads(page, /\/bff\/api\/v1\/me$/, 1);
    await dropReads(page, /\/bff\/api\/v1\/classes/, 1);
    await page.goto("/attendance");
    await expect(page.getByText("We couldn't load this information")).toBeVisible();
    await page.getByRole("button", { name: "Try again" }).tap();
    await expect(page.getByText(childName(1), { exact: true })).toBeVisible();
    // The day itself: the same.
    await dropReads(page, /\/sections\/[^/]+\/attendance/, 2);
    await page.getByLabel("Date", { exact: true }).fill("2026-11-02");
    // An unmarked day counts as not saved (XA-05).
    await page.getByRole("dialog").getByRole("button", { name: "Discard" }).tap();
    await page.getByRole("button", { name: "Try again" }).tap();
    await expect(page.getByText(childName(1), { exact: true })).toBeVisible();
  });

  test("a class teacher's Messages page links only to what they can open (FR-PHN-008)", async ({
    page,
  }) => {
    await start(page, PHONE_TEACHER, "/messages");
    await expect(page.getByRole("link", { name: "Who WhatsApp reaches" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Urgent closure message" })).toHaveCount(0);
  });

  test("principal: the Messages page on a phone, with what may be missing from a message", async ({
    page,
  }) => {
    await start(page, PHONE_PRINCIPAL, "/messages");
    await expect(page.getByRole("heading", { level: 1, name: "Messages" })).toBeVisible();
    await expect(page.getByText("20 of 50 delivered")).toBeVisible();
    await expect(
      page.getByText("The guardian has not agreed to these messages").first(),
    ).toBeVisible();
    await expectPhoneLayout(page, "messages");
    await expectNoAxeViolations(page, "messages on a phone");
  });

  test("principal: an approval whose answer was lost shows as approved (FR-PHN-004)", async ({
    page,
  }) => {
    await start(page, PHONE_PRINCIPAL, `/change-requests/${PHONE_IDS.change}`);
    await page.getByRole("button", { name: "Approve" }).tap();
    const dialog = page.getByRole("dialog", { name: "Approve this correction" });
    await loseAnswer(page, /\/change-requests\/[^/]+\/approve$/, "POST");
    await dialog.getByRole("button", { name: "Approve" }).dblclick();
    await expect(page.getByText("Approved", { exact: true }).first()).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
    expect((await stored(page)).saves.change).toBe(1);
  });
});
