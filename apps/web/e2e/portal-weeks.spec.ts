import type { components } from "@schoolos/api-client";
import { expect, test, type Page } from "@playwright/test";
import { expectNoAxeViolations, expectNoHorizontalOverflow, signIn } from "./support/a11y-helpers";
import { CHECKER } from "./support/journey-api";
import { API_PORT } from "./support/stand-in";

/**
 * FR-FIT-064..066: the weeks before a portal closes, with many children whose Aadhaar leaves out
 * the surname (E2E_STAND_IN=1). The findings are answered in the browser; synthetic data only.
 */
type Finding = components["schemas"]["FindingOut"];

const id = (n: number) => `0192f3a4-0000-7000-8000-0000000f9${String(n).padStart(3, "0")}`;
const GIVEN = [
  "Sai Charan",
  "Hasini",
  "Yamini Durga",
  "Harshith",
  "Likhitha",
  "Siva Ganesh",
  "Nazeema",
  "John Wesley",
];
const SURNAME = ["Synthetica Pothula", "Synthetica Tangirala", "Synthetica Medisetti"];

function findings(base: Finding): Finding[] {
  return Array.from({ length: 24 }, (_, n) => {
    const given = GIVEN[n % GIVEN.length]!;
    const full = `${SURNAME[n % SURNAME.length]} ${given}`;
    const blocker = n === 0;
    const value = (key: string, source: string, text: string | null, masked: string) => ({
      attribute_key: key,
      source,
      value_id: id(500 + n * 2 + (source === "admission_register" ? 0 : 1)),
      masked,
      value: text,
      sensitive: text === null,
    });
    return {
      ...base,
      id: id(n),
      rule_id: blocker ? "DQ-002" : "DQ-001",
      attribute_key: blocker ? "dob" : "full_name",
      match_class: blocker ? null : "PARTIAL",
      severity: blocker ? "blocker" : "medium",
      blocker,
      status: "open",
      version: 1,
      student: {
        id: id(800 + n),
        display_name: full,
        admission_no: `SYN-${2300 + n}`,
        class_section: n % 2 ? "X-B" : "X-A",
      },
      explanation: blocker
        ? base.explanation
        : { code: "DQ-001", en: "Name differs between admission register and Aadhaar.", te: "" },
      match_explanation: blocker
        ? null
        : {
            code: "NM-PARTIAL",
            en: 'One record leaves out part of the name, often the surname (for example, "SAI CHARAN" and "POTHULA SAI CHARAN"). It is most likely the same child, but a portal that checks against Aadhaar needs the same full name in both.',
            te: "",
          },
      values: blocker
        ? base.values
        : [
            value("full_name", "admission_register", full, "S•••"),
            value("aadhaar_name_as_printed", "aadhaar_as_printed", null, "••••"),
          ],
    };
  });
}

/** Answers the findings of this spec in the browser; returns what the bulk accept sent. */
async function serve(page: Page) {
  const sent: { items: { id: string; version: number }[]; reason: string }[] = [];
  let all: Finding[] = [];
  await page.route(/\/bff\/api\/v1\/dq\/findings(\/|\?|$)/, async (route) => {
    const url = new URL(route.request().url());
    if (all.length === 0) {
      const base = (await (
        await route.fetch({
          url: `${url.origin}${url.pathname.split("/findings")[0]}/findings?limit=100`,
          method: "GET",
        })
      ).json()) as { data: Finding[] };
      all = findings(base.data[0]!);
    }
    if (route.request().method() === "POST") {
      const body = route.request().postDataJSON() as (typeof sent)[number];
      sent.push(body);
      const ids = new Set(body.items.map((item) => item.id));
      all = all.filter((one) => !ids.has(one.id));
      return route.fulfill({ json: { done: body.items.length, skipped: 0 } });
    }
    const one = /\/findings\/([0-9a-f-]{36})$/.exec(url.pathname)?.[1];
    if (one) return route.fulfill({ json: all.find((item) => item.id === one) });
    const kind = url.searchParams.get("match_class");
    const data = all.filter((item) => !kind || item.match_class === kind);
    return route.fulfill({ json: { data, next_cursor: null } });
  });
  return sent;
}

test.describe.serial("Portal weeks: many names without a surname", () => {
  test.skip(process.env.E2E_STAND_IN !== "1", "set E2E_STAND_IN=1 (needs Valkey at REDIS_URL)");

  test.beforeAll(async ({ request }) => {
    const reset = await request.post(`http://localhost:${API_PORT}/__e2e/reset`);
    expect(reset.status()).toBe(204);
  });

  test("decides all of one kind with one reason (FR-FIT-064, FR-FIT-065)", async ({ page }) => {
    const sent = await serve(page);
    await signIn(page, "/findings", CHECKER);
    await page.getByLabel("Name difference").selectOption("PARTIAL");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page).toHaveURL(/match_class=PARTIAL/);
    await expect(page.getByText("Class X-A").first()).toBeVisible();
    await expectNoAxeViolations(page, "findings with the name filter");
    await page.getByRole("checkbox", { name: /select all/i }).check();
    await expectNoHorizontalOverflow(page, "findings with a selection");
    await page.screenshot({ path: "test-results/findings-select.png" });
    await page.getByRole("button", { name: "Accept as they are" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Usual reasons").selectOption("surname");
    await expect(dialog.getByLabel(/Why is it right/)).toHaveValue(/leaves out the surname/);
    await page.screenshot({ path: "test-results/findings-accept.png" });
    await dialog.getByRole("button", { name: "Accept as they are" }).click();
    await expect(page.getByText("23 problems closed.")).toBeVisible();
    expect(sent).toHaveLength(1);
    expect(sent[0]!.items).toHaveLength(23); // never the blocker
  });

  test("goes from one problem to the next with N (FR-FIT-066)", async ({ page }) => {
    await serve(page);
    await signIn(page, "/findings?match_class=PARTIAL", CHECKER);
    await page.getByRole("link", { name: /^Synthetica Tangirala Hasini/ }).click();
    const nav = page.getByRole("navigation", { name: "Problems of this list" });
    await expect(nav.getByText("1 of 23")).toBeVisible();
    await page.screenshot({ path: "test-results/finding-next.png" });
    await page.keyboard.press("n");
    await expect(nav.getByText("2 of 23")).toBeVisible();
    await page.keyboard.press("p");
    await expect(nav.getByText("1 of 23")).toBeVisible();
    await expectNoAxeViolations(page, "a problem opened from the list");
  });

  test("works on a phone (375 px)", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 740 });
    await serve(page);
    await signIn(page, "/findings?match_class=PARTIAL", CHECKER);
    await expect(page.getByText("Class X-B").first()).toBeVisible();
    await expectNoHorizontalOverflow(page, "findings on a phone");
    await page
      .getByRole("checkbox", { name: /^Select Synthetica/ })
      .first()
      .check();
    await expect(page.getByRole("button", { name: "Accept as they are" })).toBeInViewport();
    await page.screenshot({ path: "test-results/findings-phone.png" });
    await expectNoAxeViolations(page, "findings on a phone");
  });
});
