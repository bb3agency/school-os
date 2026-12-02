import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./support/a11y-helpers";
import { Q4_IDS, Q4_OFFICE, Q4_TEACHER, Q4_TEXT } from "./support/ask-journey-api";
import { API_PORT } from "./support/stand-in";

/**
 * Journey Q4-5 (wave Q4, D103): documents, Ask and notices, driven from the shell navigation
 * the way the office and a class teacher drive it (E2E_STAND_IN=1; synthetic data only):
 *
 * 1. Documents → Upload (US-701, FR-DOC-001..012).
 * 2. Circulars → the circular read with AI → confirm its suggested deadline as a task
 *    (US-1601, US-1602) → Tasks, "Next 7 days" (US-1603).
 * 3. Ask the school: "What's due this week?" streamed with its source chip (US-801, D74), the
 *    Verified answers and Unanswered questions tabs (US-802, FR-KB-085).
 * 4. Draft a parent notice from the circular (US-1605, US-1607: a draft only, a person edits and
 *    approves) → Notices lists it.
 * 5. Messages → Who WhatsApp reaches → the families not reached in IX-A, as the class teacher
 *    (FR-MSG-039..044) → the urgent closure screen (FR-MSG-048).
 *
 * The worker, outbox and notification handoffs between these screens (scan → ingestion →
 * reading, task reminders, the AI draft job, the WhatsApp send, delivery webhooks, STOP, the
 * closure and reopening sends, the AI answer quota pull) are proven against the real API in
 * apps/api/tests/api/test_journey_ask.py.
 */

/** A shell nav link opens its screen: the URL, a heading, and no screen left loading. */
async function openFromNav(page: Page, name: string, path: RegExp) {
  const nav = page.getByRole("navigation", { name: "Main" });
  const link = nav.getByRole("link", { name, exact: true });
  await expect(link, `nav entry "${name}"`).toBeVisible();
  await link.click();
  await expect(page).toHaveURL(path);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expectSettled(page);
}

async function expectSettled(page: Page) {
  await expect(page.getByText("Loading…")).toHaveCount(0);
  // A screen whose data call failed shows the error card instead of its content.
  await expect(page.getByText("Something went wrong", { exact: false })).toHaveCount(0);
}

test.describe.serial("Journey Q4-5: documents, Ask and notices", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeAll(async ({ request }) => {
    const reset = await request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
  });

  test("the office turns a circular into a task and finds it due this week (US-701, US-1601..US-1603)", async ({
    page,
  }) => {
    await signIn(page, "/documents", Q4_OFFICE);
    await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();

    await openFromNav(page, "Documents", /\/documents$/);
    await page
      .getByRole("main")
      .getByRole("link", { name: /Upload/ })
      .first()
      .click();
    await expect(page).toHaveURL(/\/documents\/new/);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    await openFromNav(page, "Circulars", /\/circulars$/);
    await page.getByRole("link", { name: Q4_TEXT.circular }).click();
    await expect(page).toHaveURL(new RegExp(`/circulars/${Q4_IDS.circular}$`));
    await expectSettled(page);
    await expect(page.getByText("Rc.No.789/Q4/2026")).toBeVisible();

    // Confirm the suggested deadline as a task with an owner (US-1602).
    const suggestion = page.getByRole("listitem").filter({ hasText: Q4_TEXT.suggestion });
    await suggestion.getByLabel("Owner").selectOption({ label: "Synthetica Office Admin" });
    await suggestion.getByLabel("Task").fill(Q4_TEXT.task);
    await suggestion.getByRole("button", { name: "Confirm as task" }).click();
    await expect(suggestion.getByText("Task created")).toBeVisible();
    await suggestion.getByRole("link", { name: "See it in Tasks" }).click();
    await expect(page).toHaveURL(/\/tasks$/);
    await expectSettled(page);
    await expect(page.getByText(Q4_TEXT.task).first()).toBeVisible();

    // Back through the nav: still there under "Next 7 days" (no stale list after the confirm).
    await openFromNav(page, "Tasks", /\/tasks/);
    await page.getByLabel("Due", { exact: true }).selectOption({ label: "Next 7 days" });
    await expect(page.getByText(Q4_TEXT.task).first()).toBeVisible();
  });

  test("Ask: what is due this week, with the source chip, and the library tabs (US-801, US-802, D74)", async ({
    page,
  }) => {
    await signIn(page, "/ask", Q4_OFFICE);
    await openFromNav(page, "Ask the school", /\/ask$/);
    const box = page.getByLabel(/^Your question/);
    await box.fill("What's due this week?");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/ask\/c\/[0-9a-f-]{36}$/);
    const answer = page.getByRole("log", { name: "Conversation" }).getByRole("article", {
      name: "Answer",
    });
    await expect(answer).toBeVisible();
    // Each answer shows its source chips (§10); the chip opens the cited document.
    const chip = answer.getByRole("link", { name: /\(open the document\)$/ }).first();
    await expect(chip).toHaveAttribute("href", /^\/documents\/[0-9a-f-]{36}/);

    await page.goto("/ask");
    const tabs = page.getByRole("navigation", { name: /Ask/ });
    await tabs.getByRole("link", { name: "Verified answers" }).click();
    await expect(page).toHaveURL(/\/ask\/verified$/);
    await expectSettled(page);
    await page
      .getByRole("navigation", { name: /Ask/ })
      .getByRole("link", { name: /Unanswered/ })
      .click();
    await expect(page).toHaveURL(/\/ask\/gaps$/);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("a parent notice is drafted with AI from the circular, as a draft (US-1605, US-1607)", async ({
    page,
  }) => {
    await signIn(page, `/circulars/${Q4_IDS.circular}`, Q4_OFFICE);
    await expectSettled(page);
    await page.getByRole("button", { name: "Draft a parent notice" }).click();
    await expect(page).toHaveURL(new RegExp(`/notices/${Q4_IDS.notice}$`));
    await expectSettled(page);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText("Draft", { exact: true }).first()).toBeVisible();

    await openFromNav(page, "Parent notices", /\/notices$/);
    await expect(page.getByText(Q4_TEXT.notice).first()).toBeVisible();
  });

  test("the class teacher follows up the families WhatsApp does not reach (FR-MSG-039..044)", async ({
    page,
  }) => {
    await signIn(page, "/messages", Q4_TEACHER);
    await openFromNav(page, "Messages", /\/messages$/);
    await page.getByRole("link", { name: "Who WhatsApp reaches" }).click();
    await expect(page).toHaveURL(/\/messages\/reach$/);
    await expectSettled(page);
    await page.getByRole("button", { name: "See who is missing in IX-A" }).click();
    const missing = page.getByRole("table", { name: /Students not reached in IX-A/ });
    await expect(missing.getByText(Q4_TEXT.child)).toBeVisible();

    // Messages offers a class teacher only the screens they can use (FR-PHN-008); an old link to
    // the urgent closure screen still says who sends it.
    await page.goto("/messages");
    await expect(page.getByRole("link", { name: "Who WhatsApp reaches" })).toBeVisible();
    await expect(page.getByRole("link", { name: /closure/i })).toHaveCount(0);
    await page.goto("/messages/closures");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(
      page.getByText("Only the principal can send an urgent closure message."),
    ).toBeVisible();
  });
});
