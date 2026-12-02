import type { Page } from "@playwright/test";
import { E2E_PASSWORD } from "./auth-api";

/** Fill the sign-in page the browser is on; by field name, so it works in both languages. */
export async function fillSignIn(
  page: Page,
  name: string,
  password: string = E2E_PASSWORD,
): Promise<void> {
  await page.locator('input[name="identifier"]').fill(name, { timeout: 15_000 });
  await page.locator('input[name="password"]').fill(password);
  await page.locator('main button[type="submit"]').click();
}

/**
 * Open `path` signed out, sign in on the page it leads to, and wait to be past it. The
 * name is the stand-in's subject: who the canned API answers as.
 */
export async function signIn(page: Page, path: string, subject: string): Promise<void> {
  await page.goto(path);
  await fillSignIn(page, subject);
  await page.waitForURL((url) => !/\/sign-in(\/|$)/.test(url.pathname));
}

/** The same with the keyboard only: type the name, Tab, the password, Enter. */
export async function signInByKeyboard(page: Page, path: string, subject: string): Promise<void> {
  await page.goto(path);
  await page.locator('input[name="identifier"]').focus();
  await page.keyboard.type(subject);
  await page.keyboard.press("Tab");
  await page.keyboard.type(E2E_PASSWORD);
  await page.keyboard.press("Enter");
  await page.waitForURL((url) => !/\/sign-in(\/|$)/.test(url.pathname));
}
