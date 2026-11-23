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
    await expect(page.getByLabel("Date")).toHaveValue(TODAY);
    const first = page.getByRole("group", { name: /^Attendance of / }).first();
    // The radios are styled labels: click the visible label, as a teacher does.
    await first.getByText("Absent", { exact: true }).click();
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
