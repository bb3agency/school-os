import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";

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

/* ------------------------------------------------------------------------------------------
 * Real mutations on the real stack (wave Q4-6). Each step is done through the UI as the role
 * that does it in the school, then the worker's part is checked: findings re-run, notifications,
 * PDFs. Synthetic data only; every name carries the run's stamp so the walk can run again on the
 * same demo school. PDF assertions are skipped when the host worker cannot print
 * (DEMO_PDFS=0, FR-DEMO-042: the Chromium build for the project Python is missing).
 * ---------------------------------------------------------------------------------------- */

const PDFS = process.env.DEMO_PDFS !== "0";
/** Letters only: names are validated as names. A..J for the digits of the time. */
const STAMP = String(Date.now() % 1_000_000)
  .split("")
  .map((d) => String.fromCharCode(65 + Number(d)))
  .join("");
const NEW_CHILD = `Qlive ${STAMP} Synthetic`;
const FIXED_CHILD = `Qlive ${STAMP} Corrected`;
const shared: {
  studentId?: string | undefined;
  changeId?: string | undefined;
  tcId?: string | undefined;
} = {};
/** The school day in IST (never the UTC date). */
const TODAY = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());

/** A tiny synthetic PDF (evidence document): no real document is ever uploaded. The stamp
 * makes the bytes new on every run (the same file twice is refused as duplicate_document). */
const EVIDENCE_PDF = Buffer.from(
  `%PDF-1.4\n% synthetic ${STAMP}\n1 0 obj` +
    "<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\n" +
    "trailer<</Root 1 0 R>>\n%%EOF\n",
);

async function bff<T>(page: Page, apiPath: string): Promise<T> {
  const response = await page.request.get(`/bff/api/v1${apiPath}`);
  expect(response.ok(), `GET ${apiPath} -> ${response.status()}`).toBe(true);
  return (await response.json()) as T;
}

/** Polls until the worker has done its part (the dev worker runs every queue, solo pool). */
async function eventually(check: () => Promise<boolean>, what: string, timeout = 60_000) {
  await expect.poll(check, { message: what, timeout, intervals: [1_000, 2_000, 3_000] }).toBe(true);
}

/**
 * "Confirm it's you" (ADR-0018 step-up) against the local stub: it opens a sign-in window; the
 * stub never sends auth_time by itself, so it goes in the claims box (the dev sign-in page's
 * "Copy step-up claims" does the same for a person).
 */
async function confirmItsYou(page: Page, subject: string): Promise<void> {
  const prompt = page.getByRole("button", { name: "Sign in again" });
  await prompt.waitFor({ state: "visible", timeout: 15_000 }).catch(() => undefined);
  if (!(await prompt.isVisible())) return; // a recent sign-in already counts
  const popupPromise = page.waitForEvent("popup");
  await prompt.click();
  const popup = await popupPromise;
  await popup.locator('input[name="username"]').fill(subject);
  await popup
    .locator('textarea[name="claims"]')
    .fill(JSON.stringify({ auth_time: Math.floor(Date.now() / 1000) }));
  await popup.getByRole("button", { name: /^sign[- ]in$/i }).click();
  await popup.waitForEvent("close", { timeout: 30_000 }).catch(() => undefined);
}

/** A second person, signed in in a browser context of their own. */
async function asRole(browser: Browser, role: string, ordinal = "1"): Promise<Page> {
  const context = await browser.newContext({
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
  });
  const page = await context.newPage();
  await signIn(page, `synthetic|${CODE}|${role}|${ordinal}`);
  return page;
}

function watchFailures(page: Page): string[] {
  const failures: string[] = [];
  page.on("response", (response) => {
    const url = new URL(response.url());
    if (url.pathname.startsWith("/bff/") && response.status() >= 500)
      failures.push(`${response.status()} ${response.request().method()} ${url.pathname}`);
  });
  page.on("pageerror", (error) => failures.push(`page error: ${error.message}`));
  return failures;
}

test.describe("demo school live mutations (wave Q4-6)", () => {
  test.skip(!LIVE, "opt-in: DEMO_LIVE=1 against the real local stack after make demo-reset");
  test.setTimeout(5 * 60_000);

  test("office admin adds a student by hand (US-301)", async ({ page }) => {
    const failures = watchFailures(page);
    await signIn(page, `synthetic|${CODE}|office_admin|1`);
    await page.goto("/students/new");
    await page.getByLabel("Admission number").fill(`Q4/${STAMP}`);
    await page.getByLabel("Full name").fill(NEW_CHILD);
    await page.getByLabel("Date of birth").fill("14/03/2015");
    await page.getByLabel("Gender").selectOption({ label: "Girl" });
    await page.getByLabel("Father's name").fill(`Qlive ${STAMP} Father`);
    await page.getByLabel("Mother's name").fill(`Qlive ${STAMP} Mother`);
    await page.getByLabel("Class and section").selectOption({ label: "Class VI · A" });
    await page.getByRole("button", { name: "Add student" }).click();
    await page.waitForURL(/\/students\/[0-9a-f-]{36}$/);
    shared.studentId = page.url().split("/").pop();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(NEW_CHILD);
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("office admin raises a change request with an evidence upload (US-601)", async ({
    page,
  }) => {
    test.skip(!shared.studentId, "needs the student from the step before");
    const failures = watchFailures(page);
    await signIn(page, `synthetic|${CODE}|office_admin|1`);
    await page.goto("/change-requests/new");
    await page.getByRole("searchbox", { name: "Find the student" }).fill(`Qlive ${STAMP}`);
    await page.getByRole("button", { name: "Find" }).click();
    await page.getByText(NEW_CHILD).first().click();
    await page.getByLabel("Field", { exact: true }).selectOption({ label: "Full name" });
    await page.getByLabel("Correct value").fill(FIXED_CHILD);
    await page.getByLabel("Reason").fill("Spelling differs from the birth certificate (synthetic)");
    const chooser = page.waitForEvent("filechooser");
    await page.getByRole("button", { name: "Scan or photo" }).click();
    await (
      await chooser
    ).setFiles({
      name: "synthetic-evidence.pdf",
      mimeType: "application/pdf",
      buffer: EVIDENCE_PDF,
    });
    await page.getByRole("button", { name: "Send for approval" }).click();
    // The upload went to the real SeaweedFS presigned URL; the request is then created.
    await expect(page.getByText("Request sent")).toBeVisible({ timeout: 60_000 });
    await page.getByRole("link", { name: "Open the request" }).click();
    await page.waitForURL(/\/change-requests\/[0-9a-f-]{36}$/);
    shared.changeId = page.url().split("/").pop();
    await expect(page.getByRole("main")).toContainText(/waiting for approval/i);
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("principal approves the change; the record and the requester's bell follow (US-602)", async ({
    page,
    browser,
  }) => {
    test.skip(!shared.changeId, "needs the change request from the step before");
    const failures = watchFailures(page);
    const principal = `synthetic|${CODE}|principal|1`;
    await signIn(page, principal);
    await page.goto(`/change-requests/${shared.changeId}`);
    await page.getByRole("button", { name: "Approve", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "Approve", exact: true }).click();
    await confirmItsYou(page, principal);
    await expect(page.getByRole("main")).toContainText(/approved/i, { timeout: 30_000 });
    await page.goto(`/students/${shared.studentId}`);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(FIXED_CHILD);
    expect(failures, failures.join("\n")).toEqual([]);

    // The office admin who asked is told in the bell (a second browser: a second person).
    const office = await asRole(browser, "office_admin");
    await eventually(async () => {
      const notes = await bff<unknown>(office, "/notifications?limit=50");
      return JSON.stringify(notes).includes("change_request.approved");
    }, "the requester gets change_request.approved");
    await office.context().close();
  });

  test("office admin prepares a TC from a logged request (US-1104)", async ({ page }) => {
    const failures = watchFailures(page);
    await signIn(page, `synthetic|${CODE}|office_admin|1`);
    await page.goto("/certificates/tc-requests");
    const links = page.getByRole("link", { name: /^Prepare the TC : / });
    await expect(links.first()).toBeVisible({ timeout: 15_000 });
    const hrefs = await links.evaluateAll((all) => all.map((a) => a.getAttribute("href") ?? ""));
    // A child with a blocking data-check finding cannot get a TC until it is fixed (the screen
    // says "Fix these first"); the demo plants such mismatches, so take the first clean one.
    let ready = false;
    for (const href of hrefs) {
      await page.goto(href);
      const blocked = page.getByText("Fix these first");
      const date = page.getByLabel("Date of leaving", { exact: true });
      await expect(blocked.or(date).first()).toBeVisible({ timeout: 15_000 });
      await page.waitForLoadState("networkidle");
      if (!(await blocked.isVisible())) {
        ready = true;
        break;
      }
    }
    test.skip(!ready, "every logged TC request has a blocking finding");
    await page.getByLabel("Date of leaving", { exact: true }).fill(TODAY);
    await page
      .getByLabel("Reason for leaving", { exact: true })
      .selectOption({ label: "Parent transferred" });
    await page
      .getByLabel("Qualified for promotion to a higher class", { exact: true })
      .selectOption({ label: "Not applicable" });
    await page.getByLabel("Conduct and character", { exact: true }).selectOption({ label: "Good" });
    await page.getByRole("button", { name: "Send for approval" }).click();
    await page.waitForURL(/\/certificates\/[0-9a-f-]{36}$/, { timeout: 30_000 });
    shared.tcId = page.url().split("/").pop();
    await expect(page.getByRole("main")).toContainText(/waiting for approval/i);
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("principal approves the TC: serial, enrolment ends, PDF rendered (US-1105)", async ({
    page,
  }) => {
    test.skip(!shared.tcId, "needs the TC from the step before");
    const failures = watchFailures(page);
    const principal = `synthetic|${CODE}|principal|1`;
    await signIn(page, principal);
    await page.goto(`/certificates/${shared.tcId}`);
    await page.getByRole("button", { name: "Approve and issue" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Approve and issue" }).click();
    await confirmItsYou(page, principal);
    await expect(page.getByRole("main")).toContainText(/TC\/\d{4}-\d{2}\/\d+/, {
      timeout: 30_000,
    });
    type Cert = { status: string; serial: string | null; pdf_status: string; student_id: string };
    const cert = await bff<Cert>(page, `/certificates/${shared.tcId}`);
    expect(cert.status).toBe("issued");
    if (PDFS) {
      await eventually(
        async () => (await bff<Cert>(page, `/certificates/${shared.tcId}`)).pdf_status === "ready",
        "the worker renders the TC PDF",
        120_000,
      );
    }
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("office admin records an admissions enquiry (US-4501)", async ({ page }) => {
    const failures = watchFailures(page);
    await signIn(page, `synthetic|${CODE}|office_admin|1`);
    await page.goto("/admissions");
    const form = page.getByRole("form", { name: "Record an enquiry" });
    await form.getByLabel("Child's first name").fill(`Qlive${STAMP.toLowerCase()}`);
    const sought = form.getByLabel("Class sought");
    // "Class VI (2 seats left)": the seats come from the live counts.
    const vi = sought.locator("option").filter({ hasText: /^Class VI\b(?! ?I)/ });
    await expect(vi).toBeAttached();
    await sought.selectOption((await vi.getAttribute("value")) ?? "");
    await form.getByLabel("Parent or guardian").fill(`Qlive ${STAMP} Parent`);
    await form.getByLabel("How they came to us").selectOption({ label: "Walk-in" });
    await form.getByRole("button", { name: "Save enquiry" }).click();
    await expect(
      page.getByRole("link", { name: `Qlive${STAMP.toLowerCase()}`, exact: true }),
    ).toBeVisible({ timeout: 15_000 });
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("class teacher takes today's attendance (US-1701)", async ({ page }) => {
    const failures = watchFailures(page);
    await signIn(page, `synthetic|${CODE}|class_teacher|${VI_A_TEACHER}`);
    await page.goto("/attendance");
    const [year, month, day] = TODAY.split("-");
    await expect(page.getByLabel("Date", { exact: true })).toHaveValue(`${day}/${month}/${year}`);
    const first = page.getByRole("group", { name: /^Attendance of / }).first();
    await first.getByRole("radio", { name: "Absent" }).click();
    await expect(first.getByRole("radio", { name: "Absent" })).toBeChecked();
    const posted = page.waitForResponse(
      (r) => r.request().method() === "POST" && /\/sections\/[^/]+\/attendance$/.test(r.url()),
      { timeout: 30_000 },
    );
    await page.getByRole("button", { name: "Save attendance" }).click();
    expect((await posted).status(), "attendance saved").toBeLessThan(300);
    await page.reload();
    await expect(
      page
        .getByRole("group", { name: /^Attendance of / })
        .first()
        .getByRole("radio", {
          name: "Absent",
        }),
    ).toBeChecked();
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("class teacher enters marks (US-1703)", async ({ page }) => {
    const failures = watchFailures(page);
    await signIn(page, `synthetic|${CODE}|class_teacher|${VI_A_TEACHER}`);
    await page.goto("/marks");
    await pickSection(page, "VI-A");
    const exam = page.getByLabel("Exam", { exact: true });
    await exam.selectOption({ label: await optionText(exam, /^Half-yearly exam/) });
    // The half-yearly exam is still open: one subject at a time, from paper.
    const entry = page.getByRole("region", { name: "Enter marks for one subject" });
    const subject = entry.getByLabel("Subject", { exact: true });
    await subject.selectOption({ label: await optionText(subject, /^Telugu/) });
    const cells = entry.getByRole("textbox", { name: /^Marks of / });
    await expect(cells.first()).toBeVisible({ timeout: 15_000 });
    await cells.first().fill("12");
    const posted = page.waitForResponse(
      (r) => ["POST", "PUT"].includes(r.request().method()) && /\/marks/.test(r.url()),
      { timeout: 30_000 },
    );
    await entry.getByRole("button", { name: "Save marks" }).click();
    expect((await posted).status(), "marks saved").toBeLessThan(300);
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("exam coordinator locks an exam (FR-RC-011)", async ({ page }) => {
    const failures = watchFailures(page);
    await signIn(page, `synthetic|${CODE}|exam_coordinator|1`);
    await page.goto("/marks");
    await pickSection(page, "VI-A");
    const exam = page.getByLabel("Exam", { exact: true });
    await exam.selectOption({ label: await optionText(exam, /^Quarterly exam/) });
    const lock = page.getByTestId("exam-lock");
    await expect(lock).toBeVisible({ timeout: 15_000 });
    // A second walk on the same demo school finds it locked already (make demo-reset first).
    test.skip(
      await lock.getByText("Locked", { exact: true }).isVisible(),
      "already locked by an earlier walk",
    );
    await lock.getByRole("button", { name: "Lock exam" }).click();
    const dialog = page.getByRole("dialog");
    if (await dialog.isVisible().catch(() => false))
      await dialog.getByRole("button", { name: "Lock exam" }).click();
    await expect(lock.getByText("Locked", { exact: true })).toBeVisible({ timeout: 15_000 });
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("accountant collects a fee, then asks to cancel the receipt (FR-FEE-010, FR-FEE-020)", async ({
    page,
  }) => {
    const failures = watchFailures(page);
    await signIn(page, `synthetic|${CODE}|accountant|1`);
    await page.goto("/fees/collect");
    const find = page.getByRole("combobox", { name: "Student name or admission number" });
    await find.fill("SYN-003");
    const match = page.getByRole("option").first();
    await expect(match).toBeVisible({ timeout: 15_000 });
    await match.click();
    await expect(page.getByText("What is due")).toBeVisible({ timeout: 15_000 });
    await page.getByLabel("Amount (₹)").fill("100");
    await page.getByRole("button", { name: "Save and print" }).click();
    await expect(page.getByText("Receipt saved")).toBeVisible({ timeout: 15_000 });
    await page.getByRole("link", { name: "Open the receipt" }).click();
    await page.waitForURL(/\/fees\/receipts\/[0-9a-f-]{36}$/);
    await page.getByRole("button", { name: "More" }).click();
    await page.getByRole("menuitem", { name: "Request cancellation" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("textbox").first().fill("Entered against the wrong student (synthetic)");
    await dialog.getByRole("button", { name: "Request cancellation" }).click();
    await confirmItsYou(page, `synthetic|${CODE}|accountant|1`);
    const cancellation = page.getByRole("region", { name: "Cancellation" });
    await expect(cancellation.getByText(/Waiting for approval/)).toBeVisible({
      timeout: 15_000,
    });
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("principal confirms year-end results for one section (FR-YRE-002)", async ({ page }) => {
    const failures = watchFailures(page);
    await signIn(page, `synthetic|${CODE}|principal|1`);
    await page.goto("/year-end");
    await pickSection(page, "VI-B");
    const decision = page.getByRole("combobox", { name: /^Result for / }).first();
    await expect(decision).toBeVisible({ timeout: 15_000 });
    // A different result from the one shown, so there is something to confirm on every walk.
    const current = await decision.inputValue();
    const values = await decision
      .locator("option")
      .evaluateAll((options) => options.map((o) => (o as HTMLOptionElement).value));
    await decision.selectOption(values.find((v) => v && v !== current && v !== "detained") ?? "");
    await page.getByRole("button", { name: /^Confirm \d+ results?$/ }).click();
    await confirmItsYou(page, `synthetic|${CODE}|principal|1`);
    await expect(page.getByText(/^Confirmed by /).first()).toBeVisible({ timeout: 15_000 });
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("principal approves VII-A's report cards (FR-RC-020)", async ({ page }) => {
    const failures = watchFailures(page);
    const principal = `synthetic|${CODE}|principal|1`;
    await signIn(page, principal);
    await page.goto("/report-cards");
    await pickSection(page, "VII-A");
    await page.getByRole("tab", { name: "Report cards" }).click();
    const approve = page.getByRole("button", { name: /^Approve \d+ report cards?$/ });
    const done = page.getByText(/Approved by the principal on/).first();
    await expect(approve.or(done)).toBeVisible({ timeout: 15_000 });
    // A second walk on the same demo school finds them approved already (make demo-reset first).
    test.skip(await done.isVisible(), "already approved by an earlier walk");
    await approve.click();
    const dialog = page.getByRole("dialog");
    if (await dialog.isVisible().catch(() => false))
      await dialog.getByRole("button", { name: /^Approve/ }).click();
    await confirmItsYou(page, principal);
    await expect(page.getByText(/Approved by the principal on/).first()).toBeVisible({
      timeout: 15_000,
    });
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("owner reads the weekly brief: counts, no student names (FR-BRIEF-001)", async ({
    page,
  }) => {
    const failures = watchFailures(page);
    await signIn(page, `synthetic|${CODE}|owner|1`);
    await page.goto("/brief");
    await expect(page.getByText("Loading…")).toHaveCount(0, { timeout: 60_000 });
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const text = await page.getByRole("main").innerText();
    expect(text).toMatch(/\d/);
    // The child added in this run never shows in the brief (counts only).
    expect(text).not.toContain(STAMP);
    expect(failures, failures.join("\n")).toEqual([]);
  });
});

/* ------------------------------------------------------------------------------------------
 * A new pilot school's first month (wave P1; FR-LIVE-015). Nothing is seeded: the operator makes
 * the school, its owner sets it up and everyone else signs in from an invitation, so this walk
 * meets what a demo school never shows (empty screens, first steps, module switches). It needs
 * the same local stack, with the synthetic operators (make seed-synthetic):
 *
 *   DEMO_LIVE=1 E2E_BASE_URL=http://localhost:3000 \
 *     npx playwright test e2e/demo-live.spec.ts -g "pilot school" --project=chromium --workers=1
 *
 * Every run makes its own school (code pilot-<letters>); nothing else is touched. The school
 * stays in the local database until it is offboarded or the volume is reset. The steps build on
 * each other: run them together. Synthetic data only.
 * ---------------------------------------------------------------------------------------- */

const OPERATOR = process.env.DEMO_OPERATOR ?? "synthetic|operator|platform_owner|1";
const PILOT = `pilot-${STAMP.toLowerCase()}`;
const pilotPerson = (role: string) => `synthetic|${PILOT}|${role}|1`;
const pilotState: { school?: string } = {};

/** The register as an office types it: mixed dates, capitals, a missing section, duplicates. */
const MESSY = [
  "S.No,Adm. No.,STUDENT NAME,Father's Name,Father Mobile,DOB,Gender,Class,Sec,Date of Admission",
  `1,P/1,SYNTHETICA ${STAMP} ANJALI,SYNTHETICA RAO,9999900001,03/02/2015,F,VI,A,14/06/2021`,
  `2,P/2,Synthetica ${STAMP} Kiran,Synthetica Venkat,+91 99999 00002,4-5-2015,Male,6,A,14-06-2021`,
  `3,P/3,synthetica ${STAMP} meena,Synthetica Suresh,9999900003.0,2015-11-05,girl,6th,a,2021-06-14`,
  `4,P/4,SYNTHETICA ${STAMP} ANJALI,SYNTHETICA RAO,099999 00001,03/02/2015,F,VI,A,14/06/2021`,
  `5,P/5,Synthetica ${STAMP} Baddate,Synthetica Gopal,9999900005,31/02/2015,F,VI,A,14/06/2021`,
  `6,P/6,Synthetica ${STAMP} Nosection,Synthetica Mohan,9.99E+09,07/07/2015,M,VI,,14/06/2021`,
].join("\n");

/** Operators sign in with their own client and land in the platform admin panel. */
async function signInOperator(page: Page): Promise<void> {
  await page.goto("/bff/auth/platform/login?next=%2Fplatform");
  await page.getByPlaceholder(/user\/subject/i).fill(OPERATOR);
  await page.getByRole("button", { name: /^sign[- ]in$/i }).click();
  await page.waitForURL((url) => url.pathname === "/platform", { timeout: 60_000 });
}

/**
 * After a submit: confirm it's you when asked, then wait for `done`, or (a submit from a dialog)
 * until no dialog is open.
 */
async function submitted(page: Page, subject: string, done?: Locator): Promise<void> {
  const prompt = page.getByRole("button", { name: "Sign in again" });
  const open = page.locator("dialog[open]");
  const finished = async () => (done ? await done.isVisible() : (await open.count()) === 0);
  await expect
    .poll(async () => (await prompt.isVisible()) || (await finished()), { timeout: 60_000 })
    .toBe(true);
  if (await prompt.isVisible()) await confirmItsYou(page, subject);
  await expect.poll(finished, { timeout: 60_000 }).toBe(true);
}

async function ready(page: Page, url: string): Promise<void> {
  await page.goto(url);
  await page.waitForLoadState("networkidle");
  await expect(page.getByText("Loading…")).toHaveCount(0, { timeout: 30_000 });
}

/** A module's placeholder text (`{student}`) on a screen is a bug wherever it appears. */
async function noPlaceholders(page: Page): Promise<void> {
  expect(await page.getByRole("main").innerText()).not.toMatch(/\{[a-z_]+\}/);
}

test.describe.serial("pilot school's first month (wave P1, FR-LIVE-015)", () => {
  test.skip(!LIVE, "opt-in: DEMO_LIVE=1 against the real local stack");
  test.setTimeout(8 * 60_000);

  let failures: string[] = [];
  test.beforeEach(({ page }) => {
    failures = watchFailures(page);
  });
  test.afterEach(() => {
    expect(failures, failures.join("\n")).toEqual([]);
  });

  test("day 1, operator: provision the school, open its modules and make it live", async ({
    page,
  }) => {
    await signInOperator(page);
    await ready(page, "/platform/provision");
    const field = (name: string) => page.locator(`[name="${name}"]`);
    const next = page.getByRole("button", { name: "Next", exact: true });
    await field("school_name").fill(`Lotus Synthetic Pilot School ${STAMP}`);
    await field("code").fill(PILOT);
    await page.getByRole("checkbox", { name: "AP State Board (SSC)" }).check();
    await next.click();
    await next.click();
    await field("owner.display_name").fill("Pilot Owner Synthetic");
    await field("owner.idp_subject").fill(pilotPerson("owner"));
    await next.click();
    await field("plan_id").selectOption({ index: 1 });
    await next.click();
    await field("billing_account.legal_name").fill("Lotus Synthetic Education Society");
    await field("billing_account.billing_email").fill(`accounts@${PILOT}.example.invalid`);
    await field("billing_account.address_line1").fill("1 Synthetic Road");
    await field("billing_account.city").fill("Vijayawada");
    await field("billing_account.postal_code").fill("520001");
    await next.click();
    await expect(page.getByText("AP State Board (SSC)").last()).toBeVisible();
    await page.getByRole("button", { name: "Provision school", exact: true }).click();
    // FR-LIVE-002: confirming who you are keeps the six steps that were typed.
    const created = page.getByRole("link", { name: "Open the school's page" });
    await submitted(page, OPERATOR, created);
    await created.click();
    await page.waitForURL(/\/platform\/schools\/[0-9a-f-]{36}/);
    pilotState.school = new URL(page.url()).pathname;
    await page.getByRole("button", { name: "Go live" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Go live" }).click();
    await submitted(page, OPERATOR);
    // FR-LIVE-004: the modules that wait for SchoolOS are listed for a new school.
    await ready(page, `${pilotState.school}?tab=flags`);
    for (const key of ["fees.enabled", "kb.ask.enabled"]) {
      await page.getByRole("row").filter({ hasText: key }).getByRole("button").first().click();
      const dialog = page.getByRole("dialog").filter({ hasText: key });
      await dialog.getByRole("radio", { name: "On", exact: true }).check();
      await dialog.getByRole("button", { name: "Save" }).click();
      await submitted(page, OPERATOR);
    }
  });

  test("day 1, owner: structure, module switches and invitations", async ({ page }) => {
    const owner = pilotPerson("owner");
    await signIn(page, owner);
    await ready(page, "/settings/structure");
    await page.getByRole("button", { name: "Add academic year" }).click();
    const year = page.getByRole("dialog");
    const [y, m] = TODAY.split("-").map(Number) as [number, number];
    const start = m >= 6 ? y : y - 1;
    await year.getByLabel("Year", { exact: true }).fill(`${start}-${String(start + 1).slice(2)}`);
    await year.getByLabel("Starts on").fill(`${start}-06-01`);
    await year.getByLabel("Ends on").fill(`${start + 1}-05-31`);
    await year.getByLabel("Make this the current year").check();
    await year.getByRole("button", { name: "Add year" }).click();
    await submitted(page, owner);
    await page.getByRole("button", { name: "Add standard classes" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Add missing classes" }).click();
    await submitted(page, owner);
    await page.getByRole("button", { name: "Add section" }).first().click();
    const section = page.getByRole("dialog");
    await section.getByLabel("Class", { exact: true }).selectOption({ label: "Class VI" });
    await section.getByLabel("Section name").fill("A");
    await section.getByRole("button", { name: "Add section" }).click();
    await submitted(page, owner);

    // FR-LIVE-001, FR-LIVE-003: the operator's board is ticked, and fees have a switch.
    await ready(page, "/settings/school");
    await expect(page.getByRole("checkbox", { name: "AP State Board (SSC)" })).toBeChecked();
    await page.getByRole("button", { name: "Turn fees on" }).click();
    await submitted(page, owner, page.getByRole("button", { name: "Turn fees off" }));
    await expect(page.getByText("Waiting for SchoolOS")).toHaveCount(0);
    await ready(page, "/settings/structure/subjects");
    await page.getByRole("button", { name: "Add the board's subjects" }).click();
    await expect(page.getByText("Mathematics").first()).toBeVisible({ timeout: 30_000 });

    for (const [role, label] of [
      ["principal", "Principal"],
      ["office_admin", "Office admin"],
      ["accountant", "Accountant"],
      ["exam_coordinator", "Exam coordinator"],
      ["class_teacher", "Class teacher"],
    ] as const) {
      await ready(page, "/settings/users/new");
      await page.getByLabel("Name", { exact: true }).fill(`Pilot ${label} Synthetic`);
      await page.getByLabel("Sign-in ID").fill(pilotPerson(role));
      await page.getByRole("checkbox", { name: new RegExp(`^${label}`) }).check();
      if (role === "class_teacher") {
        await page.getByRole("radio", { name: "Only some classes or sections" }).check();
        await page.getByRole("checkbox", { name: /VI.*A$/ }).check();
      }
      await page.getByRole("button", { name: "Send invitation" }).click();
      await submitted(page, owner, page.getByText("Waiting for them to sign in"));
    }
    // FR-LIVE-005: a principal reaches the whole school, not "None chosen".
    await ready(page, "/settings/users");
    await expect(
      page.getByRole("row").filter({ hasText: "Pilot Principal Synthetic" }),
    ).toContainText("Whole school");
  });

  test("week 1, office: import a messy sheet, undo it, import it again, read the findings", async ({
    page,
  }) => {
    const office = pilotPerson("office_admin");
    await signIn(page, office);
    const add = async (name: string) => {
      await ready(page, "/imports");
      await page.locator('input[type="file"]').setInputFiles({
        name,
        mimeType: "text/csv",
        // A new line at the end makes the bytes differ from the first upload.
        buffer: Buffer.from(`${MESSY}\n${name === "again.csv" ? "\n" : ""}`, "utf8"),
      });
      await page.getByRole("button", { name: "Upload and read the file" }).click();
      await page.waitForURL(/\/imports\/[0-9a-f-]{36}$/, { timeout: 60_000 });
      await page.getByRole("button", { name: "Add to student records" }).click({ timeout: 90_000 });
      const dialog = page.getByRole("dialog");
      await expect(dialog).toContainText("4 of 6 rows are ready to add");
      await dialog.getByRole("checkbox").first().check();
      await dialog.getByRole("button", { name: "Add rows" }).click();
      await submitted(page, office);
      await expect(page.getByRole("heading", { name: "Added to student records" })).toBeVisible({
        timeout: 60_000,
      });
    };
    await add("first.csv");
    await page.getByRole("button", { name: "Undo this import" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Undo import" }).click();
    await submitted(page, office);
    await expect(page.getByText("This import was undone.")).toBeVisible({ timeout: 60_000 });
    await add("again.csv");

    // FR-LIVE-007, FR-LIVE-008: the double entry is found, named in words and can be ended.
    await eventually(async () => {
      const list = await bff<{ data: { rule_id: string }[] }>(page, "/dq/findings?limit=50");
      return list.data.filter((f) => f.rule_id === "DQ-008").length === 2;
    }, "both copies of the child are flagged");
    await ready(page, "/findings/rules");
    await noPlaceholders(page);
    await ready(page, "/findings");
    await page
      .getByRole("row")
      .filter({ hasText: "Possible duplicate of P/1." })
      .getByRole("link", { name: /^Open/ })
      .click();
    await page.waitForURL(/\/findings\/[0-9a-f-]{36}/);
    await expect(page.getByText("If one child was entered twice").first()).toBeVisible();
    await noPlaceholders(page);
  });

  // FR-IMP-043: the gap this walk found: a school that had imported its register saw "No parent
  // on record" everywhere until somebody typed every parent.
  test("week 1, office: the imported parents are on the student, the meeting and the slips", async ({
    page,
  }) => {
    const office = pilotPerson("office_admin");
    await signIn(page, office);
    const found = await bff<{ data: { id: string; display_name: string }[] }>(
      page,
      `/students?limit=100`,
    );
    const child = (name: RegExp) =>
      found.data.filter((s) => name.test(s.display_name)).map((s) => s.id);
    type Parent = { id: string; full_name: string; has_phone: boolean; is_primary: boolean };
    const parents = async (id: string) => await bff<Parent[]>(page, `/students/${id}/guardians`);
    const [kiran] = await parents(child(/Kiran/)[0] ?? "");
    expect(kiran).toMatchObject({
      full_name: "Synthetica Venkat",
      has_phone: true,
      is_primary: true,
    });
    // FR-IMP-048: the same name and number on two rows is one parent.
    const shared = await Promise.all(child(/ANJALI/).map(parents));
    expect(shared.map((list) => list[0]?.id)).toHaveLength(2);
    expect(shared[0]?.[0]?.id).toBe(shared[1]?.[0]?.id);

    await ready(page, "/ptm");
    await page.getByRole("button", { name: "Plan a meeting" }).first().click();
    const plan = page.getByRole("dialog");
    await plan.getByLabel("Name", { exact: true }).fill(`Term 1 meeting ${STAMP}`);
    await plan.getByLabel("Date", { exact: true }).fill(TODAY);
    await plan.getByRole("checkbox", { name: /VI.*A$/ }).check();
    await plan.getByRole("button", { name: "Plan meeting" }).click();
    await page.waitForURL(/\/ptm\/[0-9a-f-]{36}/, { timeout: 30_000 });
    const section = page.getByLabel("Section", { exact: true });
    if (await section.isVisible()) {
      await section.selectOption({ label: await optionText(section, /VI.*A/) });
    }
    await expect(page.getByText("Synthetica Venkat (father)")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText("No parent on record")).toHaveCount(0);

    // FR-IMP-052: the import points to the join slips; nobody was signed up by it.
    await ready(page, "/imports");
    await page.getByRole("main").getByRole("link", { name: /^Open/ }).first().click();
    await page.waitForURL(/\/imports\/[0-9a-f-]{36}$/);
    await expect(page.getByText(/no parent gets WhatsApp messages yet/)).toBeVisible();
    await page.getByRole("link", { name: "Print join slips" }).click();
    await page.waitForURL(/\/messages\/slips/);
  });

  test("week 2, accountant: heads, a plan changed while a draft, a receipt, a concession", async ({
    page,
    browser,
  }) => {
    const accountant = pilotPerson("accountant");
    await signIn(page, accountant);
    await ready(page, "/fees/setup");
    await page.getByRole("button", { name: "Add fee head" }).first().click();
    const head = page.getByRole("dialog");
    await head.getByLabel("Code").fill("TUI");
    await head.getByLabel("Name").fill("Tuition fee");
    await head.getByRole("button", { name: "Add fee head" }).click();
    await submitted(page, accountant);
    await page.getByRole("button", { name: "New fee plan" }).click();
    await page.getByLabel("Class", { exact: true }).selectOption({ label: "Class VI" });
    await page.getByLabel("Plan name").fill("Class VI plan");
    await page.getByLabel("Due date of instalment 1").fill(TODAY);
    await page.getByLabel("Tuition fee, instalment 1", { exact: true }).fill("10000");
    await page.getByRole("button", { name: "Save draft" }).click();
    // FR-LIVE-009: the draft is corrected before it is activated.
    await page.getByRole("button", { name: /^Edit draft/ }).click({ timeout: 30_000 });
    await page.getByLabel("Tuition fee, instalment 1", { exact: true }).fill("12000");
    await page.getByRole("button", { name: "Save draft" }).click();
    await expect(page.getByText(/₹12,000\.00 a year/)).toBeVisible({ timeout: 30_000 });
    await page.getByRole("button", { name: "Activate" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Activate" }).click();
    await submitted(page, accountant);
    await page.getByRole("button", { name: "Apply to class" }).click();
    await page.getByRole("button", { name: "Apply now" }).click({ timeout: 30_000 });
    await expect(page.getByText("Plan applied")).toBeVisible({ timeout: 30_000 });

    await ready(page, "/fees/collect");
    await page.getByRole("combobox", { name: "Student name or admission number" }).fill("P/2");
    await page.getByRole("option").first().click();
    await page.getByLabel("Amount (₹)").fill("2000");
    await page.getByRole("button", { name: /^Save/ }).click();
    await expect(page.getByText("Receipt saved")).toBeVisible({ timeout: 30_000 });

    await ready(page, "/fees/collect");
    await page.getByRole("combobox", { name: "Student name or admission number" }).fill("P/3");
    await page.getByRole("option").first().click();
    await page.getByRole("link", { name: "Open the fee account" }).click();
    await page.waitForURL(/\/fees\/accounts\//);
    await page.getByRole("main").getByRole("button", { name: "More" }).first().click();
    await page.getByRole("menuitem", { name: "Request concession" }).click();
    const ask = page.getByRole("dialog");
    await ask.getByLabel("Type").selectOption({ label: "Merit" });
    await ask.getByLabel("Given as").selectOption({ label: "A percentage of the charge" });
    await ask.getByLabel("Amount or percentage").fill("10");
    await ask.getByLabel("Reason").fill("School topper last year (synthetic)");
    await ask.getByRole("button", { name: "Request concession" }).click();
    await submitted(page, accountant);

    // FR-LIVE-012: the principal sees what is being decided, then decides.
    const principal = pilotPerson("principal");
    const context = await browser.newContext({
      baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    });
    const second = await context.newPage();
    await signIn(second, principal);
    await ready(second, "/fees/approvals");
    const main = second.getByRole("main");
    await expect(main).toContainText("Merit");
    await expect(main).toContainText("Term 1 · Tuition fee");
    await expect(main).toContainText("10% of the charge");
    await second.getByRole("button", { name: "Approve" }).first().click();
    await second.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
    await submitted(second, principal);
    await expect(second.getByText("Nothing is waiting")).toBeVisible();
    await context.close();
    await ready(page, page.url());
    await expect(page.getByRole("main")).toContainText("₹10,800.00");
  });

  test("week 2, office: an enquiry becomes a student with a fee by UPI", async ({
    page,
    browser,
  }) => {
    const owner = pilotPerson("owner");
    const context = await browser.newContext({
      baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    });
    const settings = await context.newPage();
    await signIn(settings, owner);
    await ready(settings, "/admissions/settings");
    await settings.getByRole("switch").first().click();
    await settings.getByRole("button", { name: /^Save/ }).click();
    await submitted(settings, owner, settings.getByText("Saved", { exact: true }));
    await context.close();

    const office = pilotPerson("office_admin");
    await signIn(page, office);
    await ready(page, "/admissions");
    const form = page.getByRole("form", { name: "Record an enquiry" });
    const child = `Pilot${STAMP.toLowerCase()}`;
    await form.getByLabel("Child's first name").fill(child);
    const sought = form.getByLabel("Class sought");
    await sought.selectOption({ label: await optionText(sought, /^Class VI$/) });
    await form.getByLabel("Parent or guardian").fill(`Synthetic ${STAMP} Parent`);
    await form.getByLabel("How they came to us").selectOption({ label: "Walk-in" });
    await form.getByRole("button", { name: "Save enquiry" }).click();
    await page.getByRole("link", { name: child, exact: true }).first().click();
    await page.waitForURL(/\/admissions\/enquiries\//);
    await page.getByRole("button", { name: "Admit", exact: true }).click();
    const admit = page.getByRole("dialog");
    await admit.getByLabel("Child's full name").fill(`Synthetica ${STAMP} Admitted`);
    await admit.getByLabel("Admission number").fill("P/201");
    await admit.getByLabel("Date of admission").fill(TODAY);
    await admit.getByLabel("Section (optional)").selectOption({ label: "A" });
    await admit.getByLabel("Take the admission fee now").check();
    await admit.getByLabel("Amount received (₹)").fill("1500");
    await admit.getByLabel("Paid by").selectOption({ label: "UPI QR" });
    await admit.getByLabel(/UTR/).fill("512345678901");
    await admit.getByRole("button", { name: "Admit and create the student" }).click();
    await expect(
      admit.getByText(/^Admission fee receipt .* for ₹1,500\.00 is issued\.$/),
    ).toBeVisible({
      timeout: 30_000,
    });
  });

  test("week 2, class teacher on a phone: attendance, also without a network", async ({
    browser,
  }) => {
    const context = await browser.newContext({
      baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
      viewport: { width: 360, height: 740 },
      hasTouch: true,
      isMobile: true,
      timezoneId: "Asia/Kolkata",
    });
    const page = await context.newPage();
    await signIn(page, pilotPerson("class_teacher"));
    await ready(page, "/attendance");
    const child = page.getByRole("group", {
      name: new RegExp(`Attendance of Synthetica ${STAMP} Kiran`),
    });
    await child.getByRole("radio", { name: "Absent" }).tap();
    await page.getByRole("button", { name: "Save attendance" }).tap();
    await expect(page.getByText(/^Saved \d+ entries\.$/)).toBeVisible({ timeout: 30_000 });
    await context.setOffline(true);
    await child.getByRole("radio", { name: "Present" }).tap();
    await page.getByRole("button", { name: "Save attendance" }).tap();
    await expect(page.getByText(/It will be sent when the network is back/)).toBeVisible();
    await context.setOffline(false);
    await expect(page.getByText("Saved 1 entry.")).toBeVisible({ timeout: 60_000 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
    ).toBeLessThanOrEqual(0);
    await context.close();
  });

  test("week 3, principal: a TC says nothing the school does not know", async ({
    page,
    browser,
  }) => {
    const office = pilotPerson("office_admin");
    await signIn(page, office);
    await ready(page, "/students");
    await page
      .getByRole("link", { name: `synthetica ${STAMP} meena` })
      .first()
      .click();
    await page.waitForURL(/\/students\/[0-9a-f-]{36}/);
    await ready(page, `${new URL(page.url()).pathname}/certificates/new?type=transfer`);
    await page.getByLabel("Date of leaving", { exact: true }).fill(TODAY);
    await page
      .getByLabel("Reason for leaving", { exact: true })
      .selectOption({ label: "Parent transferred" });
    await page
      .getByLabel("Qualified for promotion to a higher class", { exact: true })
      .selectOption({ label: "Not applicable" });
    await page.getByLabel("Conduct and character", { exact: true }).selectOption({ label: "Good" });
    await page.getByRole("button", { name: "Send for approval" }).click();
    await page.waitForURL(/\/certificates\/[0-9a-f-]{36}$/, { timeout: 60_000 });
    const principal = pilotPerson("principal");
    const context = await browser.newContext({
      baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    });
    const second = await context.newPage();
    await signIn(second, principal);
    await ready(second, new URL(page.url()).pathname);
    await second.getByRole("button", { name: "Approve and issue" }).click();
    await second.getByRole("dialog").getByRole("button", { name: "Approve and issue" }).click();
    await submitted(second, principal);
    const main = second.getByRole("main");
    await expect(main).toContainText(/TC\/\d{4}-\d{2}\/0001/, { timeout: 30_000 });
    // FR-LIVE-014: admitted in 2021, first known class this year: the class admitted to is blank.
    await expect(main).toContainText(/Class to which admitted\s*—/);
    await context.close();
  });

  test("week 3, support: a ticket, an answer, a pause and back", async ({ page, browser }) => {
    const principal = pilotPerson("principal");
    await signIn(page, principal);
    await ready(page, "/support");
    await page.getByLabel("Subject").fill("Two rows of my sheet were skipped");
    await page.getByLabel("Topic").selectOption({ label: "Importing records" });
    await page.getByLabel("Message").fill("The check says a section is missing. What do we do?");
    await page.getByRole("button", { name: "Send", exact: true }).click();
    await expect(page.getByText(/^Ticket T-\d+ is open$/)).toBeVisible({ timeout: 30_000 });

    const context = await browser.newContext({
      baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    });
    const desk = await context.newPage();
    await signInOperator(desk);
    await ready(desk, `${pilotState.school}?tab=tickets`);
    await desk.getByRole("main").getByRole("link", { name: /T-\d+/ }).first().click();
    await desk.waitForURL(/\/platform\/support\//);
    await desk.locator('textarea[name="body"]').fill("Add the section under School structure.");
    await desk.getByRole("button", { name: "Send", exact: true }).click();
    await expect(desk.getByText("Add the section under School structure.").first()).toBeVisible({
      timeout: 30_000,
    });
    for (const [button, reason] of [
      ["Suspend school", "Synthetic check of a pause"],
      ["Reactivate school", "Synthetic check finished"],
    ] as const) {
      await ready(desk, pilotState.school ?? "/platform");
      await desk.getByRole("button", { name: button }).click();
      await desk.getByRole("dialog").getByRole("textbox").first().fill(reason);
      await desk.getByRole("dialog").getByRole("button", { name: button }).click();
      await submitted(desk, OPERATOR);
      await ready(page, "/students");
      const paused = page.getByText("This school's SchoolOS access is paused");
      if (button === "Suspend school") await expect(paused).toBeVisible();
      else await expect(paused).toHaveCount(0);
    }
    await context.close();
  });
});

/** The text of the first option matching ``pattern`` (labels carry dates or seat counts). */
async function optionText(select: Locator, pattern: RegExp): Promise<string> {
  const option = select.locator("option").filter({ hasText: pattern }).first();
  await expect(option).toBeAttached({ timeout: 15_000 });
  return (await option.textContent())?.trim() ?? "";
}

/** Choose a section such as "VI-A" whatever the picker's label style ("VI-A", "Class VI · A"). */
async function pickSection(page: Page, section: string): Promise<void> {
  const picker = page.getByLabel("Section", { exact: true });
  const [cls, letter] = section.split("-");
  const pattern = new RegExp(`^(Class )?${cls}\\s*[-·]\\s*${letter}$`);
  const option = picker.locator("option").filter({ hasText: pattern }).first();
  await expect(option).toBeAttached({ timeout: 15_000 });
  await picker.selectOption((await option.getAttribute("value")) ?? "");
}
