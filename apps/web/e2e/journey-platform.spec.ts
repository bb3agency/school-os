import { expect, test, type Page, type Route } from "@playwright/test";
import { signIn } from "./support/a11y-helpers";
import { installFixtures } from "./support/layout-fixtures";
import { DPO_OFFICE, R3_IDS } from "./support/r3-api";
import { API_PORT } from "./support/stand-in";

/**
 * Wave Q3 journey: the control plane, privacy and AI, walked the way the people who use them do
 * (E2E_STAND_IN=1; synthetic data only). Each step starts from the shell navigation.
 *
 * Operator (FR-PLT-015..030, docs/16):
 *  1. Dashboard → Invoices → an issued invoice → payment reminders paused with a reason, then
 *     resumed (FR-PLT-067, FR-PLT-068).
 *  2. Usage and quotas: plan-limit crossings and AI answer quota alerts (FR-PLT-021, D57).
 *  3. Fleet: deployments and their heartbeat (FR-PLT-024, FR-PLT-025).
 *  4. Support tickets → a school-opened ticket (FR-PLT-027).
 *  5. Break-glass requests (FR-BG-*, the school sees and decides them).
 *  6. Announcements (FR-PLT-026).
 *  7. Platform audit log → CSV export of the filtered selection, not one page of it (D98).
 * School:
 *  8. An AI answer quota alert pulled by quota_sync opens Settings > Plan and billing
 *     (ADR-0038 follow-up; Q3 fix: the notice carried no link).
 *  9. Privacy > Requests → a consent withdrawal request records the withdrawal in the consent
 *     register (FR-DPDP-026; Q3 fix: the API had no screen).
 * The rest of the journey has its own specs: privacy access report, erasure, breach register,
 * disclosure draft → snapshot → public page and consents (r3.spec.ts), Ask with citations
 * (ask.spec.ts), compliance registers and their reminders (d57-d62.spec.ts, a11y-all.spec.ts).
 */

const OPERATOR = "operator-1";
/** An issued invoice's reminder steps (InvoiceRemindersOut.steps): the first sent. */
const REMINDER_STEPS = (
  [
    ["issued", "issue", 0, "2026-09-01", "sent"],
    ["due_soon", "due", -3, "2026-09-12", "scheduled"],
    ["due_today", "due", 0, "2026-09-15", "scheduled"],
    ["overdue_7", "due", 7, "2026-09-22", "scheduled"],
    ["overdue_14", "due", 14, "2026-09-29", "scheduled"],
  ] as const
).map(([key, relative_to, offset_days, send_on, status]) => ({
  key,
  relative_to,
  offset_days,
  send_on,
  status,
  sent_at: status === "sent" ? `${send_on}T03:30:00Z` : null,
  with_payment_link: false,
}));
const SCHOOL = "clerk";

async function navTo(page: Page, name: string | RegExp) {
  const nav = page.getByRole("navigation").first();
  await nav.getByRole("link", { name }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Loading…")).toHaveCount(0);
}

function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: "application/json",
    headers: { "cache-control": "no-store" },
    body: JSON.stringify(body),
  });
}

test.describe.serial("Q3 journey: control plane, privacy and AI", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeAll(async ({ request }) => {
    const reset = await request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
  });

  test("operator: invoices and reminders, usage, fleet, support, break-glass, announcements, audit CSV", async ({
    page,
  }) => {
    await installFixtures(page);
    // Reminders: the card follows what the API answers after each step (FR-PLT-068).
    let paused = false;
    const reminderBodies: unknown[] = [];
    await page.route(
      (url) =>
        /\/bff\/api\/v1\/platform\/invoices\/[^/]+\/reminders(\/(pause|resume))?$/.test(
          url.pathname,
        ),
      async (route) => {
        const request = route.request();
        const path = new URL(request.url()).pathname;
        if (request.method() === "POST") {
          paused = path.endsWith("/pause");
          reminderBodies.push(request.postDataJSON() ?? null);
        }
        return json(route, {
          steps: REMINDER_STEPS,
          enabled: true,
          paused,
          paused_at: paused ? "2026-11-18T05:30:00Z" : null,
          paused_by_name: paused ? "Synthetica Billing Admin" : null,
          pause_reason: paused ? "School asked for time until the trust meeting" : null,
        });
      },
    );
    // D98: the CSV holds the whole filtered selection (the API test proves the row count).
    const csvRequests: URL[] = [];
    await page.route(
      (url) => url.pathname === "/bff/api/v1/platform/audit/events",
      async (route) => {
        if (route.request().headers()["accept"] !== "text/csv") return route.fallback();
        csvRequests.push(new URL(route.request().url()));
        return route.fulfill({
          status: 200,
          contentType: "text/csv; charset=utf-8",
          headers: { "x-audit-export-rows": "2" },
          body: "seq,occurred_at,action\n2,2026-11-18T05:30:00Z,invoice.issued\n1,2026-11-01T05:30:00Z,tenant.provisioned\n",
        });
      },
    );

    await signIn(page, "/platform", OPERATOR);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    // 1. Invoices → an issued invoice → pause, then resume its reminders.
    await navTo(page, "Invoices");
    await expect(page).toHaveURL(/\/platform\/invoices$/);
    // An issued invoice (layout fixtures: SOS/2026-27/000123, status Issued).
    await page.getByRole("link", { name: "Open invoice SOS/2026-27/000123" }).first().click();
    await expect(page).toHaveURL(/\/platform\/invoices\/[0-9a-f-]{36}$/);
    const reminders = page.getByRole("tab", { name: "Payment reminders" });
    if (await reminders.count()) await reminders.click();
    await page.getByRole("button", { name: "Pause reminders" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("textbox").first().fill("School asked for time until the trust meeting");
    await dialog.getByRole("button", { name: "Pause reminders" }).click();
    await expect(page.getByText("Reminders are paused")).toBeVisible();
    await page.getByRole("button", { name: "Resume reminders" }).click();
    const resume = page.getByRole("dialog");
    if (await resume.count())
      await resume.getByRole("button", { name: "Resume reminders" }).click();
    await expect(page.getByText("Reminders are paused")).toHaveCount(0);
    expect(reminderBodies[0]).toEqual({ reason: "School asked for time until the trust meeting" });

    // 2-6. Usage, fleet, support, break-glass, announcements: each reached from the navigation.
    await navTo(page, "Usage and quotas");
    await expect(page).toHaveURL(/\/platform\/usage/);
    await navTo(page, "Fleet");
    await expect(page).toHaveURL(/\/platform\/fleet/);
    await navTo(page, "Support tickets");
    await expect(page).toHaveURL(/\/platform\/support/);
    await page.getByRole("row").nth(1).getByRole("link").first().click();
    await expect(page).toHaveURL(/\/platform\/support\/[0-9a-f-]{36}$/);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await navTo(page, "Break-glass requests");
    await expect(page).toHaveURL(/\/platform\/break-glass/);
    await navTo(page, "Announcements");
    await expect(page).toHaveURL(/\/platform\/announcements/);

    // 7. Platform audit log → CSV of the whole selection.
    await navTo(page, "Platform audit log");
    await expect(page).toHaveURL(/\/platform\/audit/);
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: /Export CSV|Download CSV/ }).click();
    expect((await download).suggestedFilename()).toMatch(/^platform-audit-\d{4}-\d{2}-\d{2}\.csv$/);
    expect(csvRequests).toHaveLength(1);
    // The screen sends its page size too; the API ignores limit and cursor for the file (D98).
    expect(csvRequests[0]?.searchParams.has("cursor")).toBe(false);
  });

  test("school: an AI answer quota alert opens Plan and billing", async ({ page }) => {
    const notice = {
      id: "0192f3a4-0000-7000-8000-00000000a901",
      template_key: "billing.ai_answers_quota",
      language: "en",
      title: "80% of this month's AI answers are used",
      body: "Your school has used 80% of the 500 answers included in its AI answer bundle this month.",
      params: { level: "near", included: 500 },
      // Q3: list notices carry the school id, so the type (and the link) is kept.
      resource_type: "plan_billing",
      resource_id: "0192f3a4-0000-7000-8000-000000000001",
      created_at: "2026-11-18T05:30:00Z",
      read_at: null,
    };
    await page.route(
      (url) => url.pathname === "/bff/api/v1/notifications",
      (route) =>
        route.request().method() === "GET"
          ? json(route, { data: [notice], next_cursor: null })
          : route.fallback(),
    );
    await page.route(
      (url) => url.pathname === "/bff/api/v1/notifications/unread-count",
      (route) => json(route, { unread: 1 }),
    );
    await signIn(page, "/notifications", SCHOOL);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page
      .getByRole("link", { name: new RegExp(notice.title) })
      .first()
      .click();
    await expect(page).toHaveURL(/\/settings\/billing$/);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("school: a consent withdrawal request records the withdrawal (FR-DPDP-026)", async ({
    page,
  }) => {
    const id = R3_IDS.erasureRequest;
    const purposeId = R3_IDS.purpose;
    let links: unknown[] = [];
    const sent: unknown[] = [];
    await page.route(
      (url) => url.pathname === `/bff/api/v1/privacy/requests/${id}`,
      async (route) => {
        if (route.request().method() !== "GET") return route.fallback();
        const base = (await (await route.fetch()).json()) as Record<string, unknown>;
        return json(route, {
          ...base,
          kind: "consent_withdrawal",
          status: "in_progress",
          requester_relationship: "mother",
          verification_method: "in_person_document",
          links,
        });
      },
    );
    await page.route(
      (url) => /\/bff\/api\/v1\/students\/[^/]+\/consents$/.test(url.pathname),
      (route) =>
        json(route, {
          student_id: R3_IDS.student,
          version: 1,
          purposes: [
            {
              purpose_id: purposeId,
              key: "website_photos",
              label_en: "Photos on the school website",
              active: true,
              form_version: 1,
              answer: links.length ? "withdrawn" : "given",
              state: links.length ? "not_given" : "given",
              current: null,
            },
          ],
        }),
    );
    await page.route(
      (url) => url.pathname === `/bff/api/v1/privacy/requests/${id}/consent-withdrawal`,
      async (route) => {
        sent.push(route.request().postDataJSON());
        links = [
          {
            link_kind: "consent",
            target_id: "0192f3a4-0000-7000-8000-0000000003c9",
            created_at: "2026-11-18T05:30:00Z",
            status: null,
          },
        ];
        const base = (await (
          await route.fetch({
            method: "GET",
            url: route
              .request()
              .url()
              .replace(/\/consent-withdrawal$/, ""),
          })
        ).json()) as Record<string, unknown>;
        return json(route, { ...base, kind: "consent_withdrawal", links });
      },
    );

    await signIn(page, "/privacy/notices", DPO_OFFICE);
    await navTo(page, /Requests and complaints/);
    await expect(page).toHaveURL(/\/privacy\/requests/);
    await page.goto(`/privacy/requests/${id}`);
    const card = page.getByRole("region", { name: "Consent withdrawal" }).or(
      page
        .locator("section, div")
        .filter({ has: page.getByRole("heading", { name: "Consent withdrawal" }) })
        .last(),
    );
    await expect(page.getByText("No withdrawal is recorded for this request yet.")).toBeVisible();
    await page.getByRole("button", { name: "Record the withdrawal" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByLabel("Relationship to the student")).toHaveValue("mother");
    await dialog.getByRole("button", { name: "Record the withdrawal" }).click();
    await expect(page.getByText(/Withdrawal recorded in the consent register on/)).toBeVisible();
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ purpose_id: purposeId, relationship: "mother" });
    await expect(card.first()).toBeVisible();
  });
});
