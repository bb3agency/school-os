import { expect, test, type Locator, type Page } from "@playwright/test";
import {
  expectFocusInsideOpenDialog,
  expectFocusRing,
  expectNoAxeViolations,
  expectVisibleFocusOnEveryStop,
  pressOn,
  signIn,
} from "./support/a11y-helpers";
import {
  F4_COORDINATOR,
  F4_IDS,
  F4_OFFICE,
  F4_OPERATOR,
  F4_TEXT,
  type F4AttendanceWrite,
} from "./support/f4-api";
import { measure, problems, settle } from "./support/responsive";
import { API_PORT } from "./support/stand-in";

/**
 * Browser acceptance of the wave F4 screens (D87; NFR-A11Y-001; CLAUDE.md §8, §10) against the
 * stand-in IdP and the canned F4 API (e2e/support/f4-api.ts; synthetic data only):
 *
 * - FO-10 board candidates: the per-section grid (scheme, medium, languages, subjects, photo
 *   tick, save, what is missing), read-only for a role that can read but not save, and the
 *   student profile's board candidate card (FR-STU-020..035).
 * - FA-13 invoice payment links: the operator invoice detail panel (create, manual check, needs
 *   review, off) and the school billing page's "Pay online", only for a Razorpay link
 *   (FR-PAY-017..030).
 * - FT-11 offline attendance drafts: a day marked while the save fails is kept on the device,
 *   restored after a reload, saved with its Idempotency-Key, then cleared; drafts go on sign-out
 *   (FR-ATT-026..035).
 * - The flags list's "Review due" filter (FT-13 follow-up, FR-EW-030).
 *
 * Each screen at 1366×768: no WCAG 2.2 AA axe violations, no sideways page scroll, nothing
 * clipped, no target under 24px, a visible focus indicator on every Tab stop; the main actions
 * by keyboard. Needs E2E_STAND_IN=1 (and Valkey at REDIS_URL), like the other signed-in suites.
 */

const STAND_IN = process.env.E2E_STAND_IN === "1";
const STAND_IN_API = `http://localhost:${API_PORT}`;
const DRAFT_PREFIX = "sos.draft.";

async function resetStandIn(page: Page) {
  const reset = await page.request.post(`${STAND_IN_API}/__e2e/reset`);
  expect(reset.status()).toBe(204);
}

async function lastWrite(page: Page): Promise<{
  attendance: F4AttendanceWrite | null;
  candidates: Record<string, unknown> | null;
  linkKey: string | null;
}> {
  const response = await page.request.get(`${STAND_IN_API}/__e2e/f4/last-write`);
  return response.json() as never;
}

/** Open a screen and wait for its data (the skeletons gone, the proof text shown). */
async function open(page: Page, path: string, heading: string | RegExp, proof: string) {
  await page.goto(path);
  await settle(page);
  await expect(page.getByRole("heading", { level: 1, name: heading }).first()).toBeVisible();
  await expect(page.getByText(proof).filter({ visible: true }).first()).toBeVisible();
}

/** The layout rules of responsive.spec.ts at 1366×768 (sideways scroll, clipping, targets). */
async function expectLayout(page: Page, label: string) {
  expect(problems(await measure(page)), `${label} layout`).toEqual([]);
}

/** Keys of the drafts this device keeps (the app origin's localStorage). */
async function draftKeys(page: Page): Promise<string[]> {
  return page.evaluate(
    // Reads only (FT-11): the test checks what the app keeps on the device.
    // eslint-disable-next-line no-restricted-properties
    (prefix) => Object.keys(window.localStorage).filter((key) => key.startsWith(prefix)),
    DRAFT_PREFIX,
  );
}

/** Choose an option of a native select with the keyboard focus on it (focus ring checked). */
async function choose(
  page: Page,
  label: string | RegExp,
  value: string,
  scope: Page | Locator = page,
) {
  const select = scope.getByLabel(label, { exact: typeof label === "string" });
  await select.focus();
  await expectFocusRing(select, String(label));
  await select.selectOption(value);
}

test.describe("wave F4 screens (stand-in IdP)", () => {
  test.skip(!STAND_IN, "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeEach(async ({ page }) => {
    await resetStandIn(page);
  });

  test.describe("school office", () => {
    test.beforeEach(async ({ page }) => {
      await signIn(page, "/support", F4_OFFICE);
      await expect(page).toHaveURL((url) => url.pathname === "/support");
    });

    test("board candidates: scheme, fill, edit a candidate and save by keyboard (FR-STU-026..029)", async ({
      page,
    }) => {
      await open(page, "/students/board-candidates", "Board candidates", "Choose a section");
      await expectNoAxeViolations(page, "board candidates, no section");

      // A section that is not a board class says so.
      await choose(page, "Section", F4_IDS.section6A);
      await expect(page.getByText("This is not a board class")).toBeVisible();

      await choose(page, "Section", F4_IDS.section10A);
      const form = page.getByRole("form", { name: "Board candidate details" });
      await expect(form.getByText("Candidates of Class 10 · A")).toBeVisible();
      await expect(form.getByText("1 of 2 ready for the board")).toBeVisible();
      await expect(form.getByText("Lists not yet confirmed")).toBeVisible();

      // What is missing for the blank candidate (the DQ-032 rules).
      const ravi = form.getByRole("row", { name: new RegExp(F4_TEXT.ravi) });
      await expect(ravi.getByText("Medium: not recorded")).toBeVisible();
      await expect(ravi.getByText("Choose Mathematics paper")).toBeVisible();
      await expect(ravi.getByText("Photo and signature not collected")).toBeVisible();
      await expect(
        form.getByRole("row", { name: new RegExp(F4_TEXT.anusha) }).getByText("Ready"),
      ).toBeVisible();

      await expectNoAxeViolations(page, "board candidates grid");
      await expectLayout(page, "board candidates grid");
      await expectVisibleFocusOnEveryStop(page, "board candidates grid", 120);

      // The other board of the class, then back.
      await choose(page, "Board", "cbse-secondary");
      await expect(form.getByRole("columnheader", { name: "Language subject" })).toBeVisible();
      await expect(form.getByText("0 of 2 ready for the board")).toBeVisible();
      await choose(page, "Board", "bseap-ssc");
      await expect(form.getByRole("columnheader", { name: "Mathematics paper" })).toBeVisible();

      // "Same for the whole section" fills only the empty cells.
      const fill = form.getByRole("group", { name: "Same for the whole section" });
      await choose(page, "Medium", "english", fill);
      await pressOn(fill.getByRole("button", { name: "Fill empty cells" }), "Enter", "fill");
      await expect(form.getByLabel(`Medium: ${F4_TEXT.ravi}`)).toHaveValue("english");

      await choose(page, `First language: ${F4_TEXT.ravi}`, "TEL", form);
      await choose(page, `Second language: ${F4_TEXT.ravi}`, "HIN", form);
      await choose(page, `Third language: ${F4_TEXT.ravi}`, "ENG", form);
      await choose(page, `Mathematics paper: ${F4_TEXT.ravi}`, "MAT-BAS", form);
      const photo = form.getByRole("checkbox", { name: `Collected : ${F4_TEXT.ravi}` });
      await photo.focus();
      await expectFocusRing(photo, "photo tick");
      await page.keyboard.press("Space");
      await expect(photo).toBeChecked();

      const save = page.getByRole("button", { name: "Save 1 student" });
      await expectNoAxeViolations(page, "board candidates with unsaved changes");
      await expectLayout(page, "board candidates with unsaved changes");
      await pressOn(save, "Enter", "save");
      await expect(page.getByText("Saved 6 values.")).toBeVisible();
      await expect(form.getByText("2 of 2 ready for the board")).toBeVisible();
      await expect(ravi.getByText("Ready")).toBeVisible();

      const sent = (await lastWrite(page)).candidates;
      expect(sent).toEqual({
        scheme: "bseap-ssc",
        source: "parent_form",
        rows: [
          {
            student_id: F4_IDS.ravi,
            exam_medium: "english",
            first_language: "TEL",
            second_language: "HIN",
            third_language: "ENG",
            board_subjects: ["MAT-BAS"],
            photo_signature_ready: true,
          },
        ],
      });
    });

    test("board candidate card on the student profile (FR-STU-026)", async ({ page }) => {
      await open(page, `/students/${F4_IDS.profileStudent}`, /./, "Board candidate");
      const card = page.getByRole("region", { name: "Board candidate" });
      await expect(card.getByText("AP SSC (BSEAP), Class X", { exact: false })).toBeVisible();
      await expect(card.getByText("Telugu (TEL)")).toBeVisible();
      await expect(card.getByText("Choose Mathematics paper")).toBeVisible();
      await expect(card.getByText("Photo and signature not collected")).toBeVisible();
      await expectNoAxeViolations(page, "student profile with board candidate card");
      await expectLayout(page, "student profile with board candidate card");
      await pressOn(card.getByRole("link", { name: "Open the section grid" }), "Enter", "grid");
      await expect(page).toHaveURL((url) => url.pathname === "/students/board-candidates");
    });

    test("attendance: kept offline, restored after a reload, saved once with its Idempotency-Key (FR-ATT-026..035)", async ({
      page,
    }) => {
      // Leaving with unsaved statuses asks first (XA-05): accept, the draft is on the device.
      page.on("dialog", (dialog) => void dialog.accept());
      const keys: string[] = [];
      // The school cannot be reached: every save fails as a network error.
      await page.route("**/bff/api/v1/sections/*/attendance", async (route) => {
        if (route.request().method() !== "POST") return route.fallback();
        keys.push((await route.request().headerValue("idempotency-key")) ?? "");
        return route.abort("internetdisconnected");
      });

      await open(page, "/attendance", "Attendance", "Choose a section");
      await choose(page, "Section", F4_IDS.section10A);
      await expect(page.getByText(F4_TEXT.kiran, { exact: true })).toBeVisible();
      await expectNoAxeViolations(page, "attendance day");
      await expectLayout(page, "attendance day");

      // Kiran absent, by keyboard (a radio group per student).
      const kiran = page.getByRole("group", { name: `Attendance of ${F4_TEXT.kiran}` });
      const absent = kiran.getByRole("radio", { name: "Absent" });
      await absent.focus();
      await page.keyboard.press("Space");
      await expect(absent).toBeChecked();
      await expect(page.getByText(/Your changes are kept on this device until/)).toBeVisible();
      expect(await draftKeys(page)).toHaveLength(1);

      await pressOn(page.getByRole("button", { name: "Save attendance" }), "Enter", "save");
      const status = page.getByRole("status").filter({ hasText: "Not saved yet." });
      await expect(status).toContainText(
        "The school couldn't be reached. Trying again automatically.",
      );
      await expect(status.getByRole("button", { name: "Try now" })).toBeVisible();
      await expectNoAxeViolations(page, "attendance save failed");
      await expectLayout(page, "attendance save failed");
      expect(keys.length).toBeGreaterThanOrEqual(1);
      const key = keys[0] ?? "";
      expect(key).toMatch(/^att-[A-Za-z0-9-]+-\d+$/);

      // A reload (the tab closed, the PC restarted): the draft comes back with Kiran absent.
      await page.reload();
      await settle(page);
      await choose(page, "Section", F4_IDS.section10A);
      await expect(page.getByText("Your unsaved changes are back")).toBeVisible();
      await expect(
        page
          .getByRole("group", { name: `Attendance of ${F4_TEXT.kiran}` })
          .getByRole("radio", { name: "Absent" }),
      ).toBeChecked();
      // Restored as queued: it is sent again at once, with the same key (repeat-safe).
      await expect.poll(() => keys.length).toBeGreaterThanOrEqual(2);
      expect(new Set(keys)).toEqual(new Set([key]));
      await expectNoAxeViolations(page, "attendance draft restored");

      // The network is back: "Try now" saves it once, and the device copy goes.
      await page.unroute("**/bff/api/v1/sections/*/attendance");
      await pressOn(page.getByRole("button", { name: "Try now" }), "Enter", "try now");
      await expect(page.getByText("Saved 3 entries.")).toBeVisible();
      await expect(page.getByText("Not saved yet.")).toHaveCount(0);
      expect(await draftKeys(page)).toEqual([]);
      const write = (await lastWrite(page)).attendance;
      expect(write?.idempotency_key).toBe(key);
      expect(write?.seen).toBe(1);
      expect(write?.entries).toContainEqual(
        expect.objectContaining({ student_id: F4_IDS.kiran, status: "absent" }),
      );
    });

    test("attendance: drafts are cleared on sign-out (FR-ATT-032)", async ({ page }) => {
      await page.route("**/bff/api/v1/sections/*/attendance", (route) =>
        route.request().method() === "POST"
          ? route.abort("internetdisconnected")
          : route.fallback(),
      );
      await open(page, "/attendance", "Attendance", "Choose a section");
      await choose(page, "Section", F4_IDS.section10A);
      const absent = page
        .getByRole("group", { name: `Attendance of ${F4_TEXT.ravi}` })
        .getByRole("radio", { name: "Absent" });
      await absent.focus();
      await page.keyboard.press("Space");
      await expect.poll(() => draftKeys(page)).toHaveLength(1);

      page.on("dialog", (dialog) => void dialog.accept());
      await pressOn(page.getByRole("button", { name: "Lock now" }).first(), "Enter", "lock now");
      await expect(page).toHaveURL((url) => url.pathname.endsWith("/signed-out"));
      expect(await draftKeys(page)).toEqual([]);
    });

    test("flags: the 'Review due' filter lists the flags whose review has come (FR-EW-030)", async ({
      page,
    }) => {
      await open(page, "/flags", "Students to follow up", F4_TEXT.overdueStudent);
      await expect(page.getByText(F4_TEXT.reviewStudent).first()).toBeVisible();
      const asked = page.waitForRequest(
        (request) =>
          new URL(request.url()).pathname === "/bff/api/v1/insights/flags" &&
          new URL(request.url()).searchParams.get("due") === "review_due",
      );
      await choose(page, "Due", "review_due");
      await asked;
      await expect(page.getByText(F4_TEXT.overdueStudent)).toHaveCount(0);
      await expect(page.getByRole("link", { name: F4_TEXT.reviewStudent })).toBeVisible();
      await expect(page.getByRole("button", { name: /Review due/ }).first()).toBeVisible();
      await expectNoAxeViolations(page, "flags filtered by review due");
      await expectLayout(page, "flags filtered by review due");
      await expectVisibleFocusOnEveryStop(page, "flags filtered by review due", 120);
    });

    test("billing: 'Pay online' only for SchoolOS's Razorpay link, opens in a new tab (FR-PAY-027)", async ({
      page,
    }) => {
      await open(page, "/settings/billing", /./, F4_TEXT.invoiceOpen);
      const pay = page.getByRole("link", { name: `Pay online: invoice ${F4_TEXT.invoiceOpen}` });
      await expect(pay).toHaveAttribute("href", F4_TEXT.payUrl);
      await expect(pay).toHaveAttribute("target", "_blank");
      await expect(pay).toHaveAttribute("rel", /noopener/);
      // Not a Razorpay host, and a paid invoice: no button.
      await expect(page.getByRole("link", { name: /^Pay online/ })).toHaveCount(1);
      await expect(
        page.getByText(/"Pay online" opens SchoolOS's secure Razorpay page/),
      ).toBeVisible();
      await pay.focus();
      await expectFocusRing(pay, "pay online");
      await expectNoAxeViolations(page, "school billing with pay online");
      await expectLayout(page, "school billing with pay online");
      await expectVisibleFocusOnEveryStop(page, "school billing", 120);
    });
  });

  test("board candidates: read-only for a role that can read but not save (FR-STU-028)", async ({
    page,
  }) => {
    await signIn(page, "/support", F4_COORDINATOR);
    await expect(page).toHaveURL((url) => url.pathname === "/support");
    await open(page, "/students/board-candidates", "Board candidates", "Choose a section");
    await choose(page, "Section", F4_IDS.section10A);
    const form = page.getByRole("form", { name: "Board candidate details" });
    await expect(form.getByText("1 of 2 ready for the board")).toBeVisible();
    await expect(form.getByLabel(`Medium: ${F4_TEXT.ravi}`)).toBeDisabled();
    await expect(
      form.getByRole("checkbox", { name: `Collected : ${F4_TEXT.ravi}` }),
    ).toBeDisabled();
    await expect(form.getByRole("group", { name: "Same for the whole section" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^Save/ })).toHaveCount(0);
    await expect(
      form.getByRole("row", { name: new RegExp(F4_TEXT.ravi) }).getByText("Medium: not recorded"),
    ).toBeVisible();
    await expectNoAxeViolations(page, "board candidates read-only");
    await expectLayout(page, "board candidates read-only");
  });

  test("operator invoice: create a payment link, check it, needs review (FR-PAY-017..024)", async ({
    page,
  }) => {
    const detail = `/platform/invoices/${F4_IDS.invoiceOpen}`;
    await signIn(page, detail, F4_OPERATOR);
    await expect(page.getByRole("heading", { level: 1, name: F4_TEXT.invoiceOpen })).toBeVisible();
    await settle(page);
    const panel = page.getByRole("region", { name: "Online payment" });
    await expect(panel.getByText("No payment links yet")).toBeVisible();
    await expectNoAxeViolations(page, "invoice detail, no links");
    await expectLayout(page, "invoice detail, no links");
    await expectVisibleFocusOnEveryStop(page, "invoice detail", 120);

    const create = panel.getByRole("button", { name: "Create payment link" });
    await pressOn(create, "Enter", "create link");
    await expectFocusInsideOpenDialog(page);
    const dialog = page.getByRole("dialog", { name: "Create a payment link?" });
    await expect(dialog).toContainText("₹5,898.82");
    await expectNoAxeViolations(page, "create payment link dialog");
    await pressOn(dialog.getByRole("button", { name: "Create payment link" }), "Enter", "confirm");
    await expect(dialog).toBeHidden();
    await expect(panel.getByText(F4_TEXT.shortUrl)).toBeVisible();
    await expect(panel.getByText("Waiting for payment")).toBeVisible();
    await expect(create).toHaveCount(0);
    expect((await lastWrite(page)).linkKey ?? "").not.toBe("");
    await expectNoAxeViolations(page, "invoice detail, active link");
    await expectLayout(page, "invoice detail, active link");

    // The manual check finds a payment that cannot be applied as it is: needs review.
    await pressOn(panel.getByRole("button", { name: "Check payment" }), "Enter", "check");
    await expect(panel.getByText("Needs review")).toBeVisible();
    await expect(panel.getByText(/Paid after another payment lowered the balance/)).toBeVisible();
    await expect(panel.getByText("No longer payable")).toBeVisible();
    await expectNoAxeViolations(page, "invoice detail, needs review");
    await expectLayout(page, "invoice detail, needs review");

    // Online payment off: the panel says so and offers nothing.
    await page.goto(`/platform/invoices/${F4_IDS.invoiceOff}`);
    await expect(page.getByRole("heading", { level: 1, name: F4_TEXT.invoiceOff })).toBeVisible();
    const off = page.getByRole("region", { name: "Online payment" });
    await expect(off.getByText(/Online payment of invoices is not set up yet/)).toBeVisible();
    await expect(off.getByRole("button", { name: "Create payment link" })).toHaveCount(0);
  });
});
