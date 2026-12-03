import { expect, type Page } from "@playwright/test";
import { fillSignIn } from "./sign-in";

/**
 * Signing in on the real local stack (`make dev-host`): the made-up people of the seeders, and the
 * people a walk adds itself. Used by demo-live.spec.ts and sign-in-live.spec.ts (opt-in).
 */

/** The documented password of every made-up person (FR-DEMO-046). */
export const PASSWORD = process.env.DEMO_PASSWORD || "green-mango-tree";

const away = (url: URL) => !/\/sign-in(\/|$)/.test(url.pathname);

export async function signIn(
  page: Page,
  name: string,
  password = PASSWORD,
  at = "/sign-in",
): Promise<void> {
  await page.goto(at);
  await fillSignIn(page, name, password);
  await page.waitForURL(away, { timeout: 60_000 });
}

/** "Confirm it's you" (SEC-005): the password again, on the page. */
export function confirmQuestion(page: Page) {
  return page.getByRole("dialog", { name: "Confirm it's you" });
}

export async function confirmItsYou(page: Page): Promise<void> {
  const question = confirmQuestion(page);
  await question.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await question.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(question).toBeHidden({ timeout: 60_000 });
}

/** A sign-in name and the password shown once with it, as the office hands them over. */
export interface Slip {
  name: string;
  password: string;
}

/** Read the slip on the page and press Print, as the office does before it goes on. */
export async function readSlip(page: Page): Promise<Slip> {
  const values = page.getByRole("main").getByRole("article").locator("dd");
  await expect(values).toHaveCount(2, { timeout: 60_000 });
  const [name = "", password = ""] = (await values.allInnerTexts()).map((text) => text.trim());
  await page.evaluate("window.print = () => undefined");
  await page
    .getByRole("main")
    .getByRole("button", { name: /^Print/ })
    .first()
    .click();
  return { name, password };
}

/** The first sign-in with a slip: the one-time password, then one of their own. */
export async function firstSignIn(page: Page, slip: Slip, own = PASSWORD): Promise<void> {
  await page.goto("/sign-in");
  await fillSignIn(page, slip.name, slip.password);
  await expect(
    page.getByRole("heading", { level: 1, name: "Choose your own password" }),
  ).toBeVisible({ timeout: 60_000 });
  await ownPassword(page, own);
}

export async function ownPassword(page: Page, own: string): Promise<void> {
  await page.getByLabel("New password", { exact: true }).fill(own);
  await page.getByLabel("Type the new password again").fill(own);
  await page.getByRole("button", { name: "Save and continue" }).click();
}
