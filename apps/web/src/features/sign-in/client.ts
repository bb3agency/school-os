import type { Problem } from "@schoolos/api-client";
import { ApiError } from "@/lib/bff/query";
import { announceSessionChange, defaultNavigate, type Navigate } from "@/lib/bff/session-client";

/**
 * Browser side of signing in (ADR-0080): JSON posts to `/bff/auth/*`. The answer is the next
 * page; a session, when there is one, is an HttpOnly cookie. Nothing is kept in the browser.
 */

export type Realm = "staff" | "operator";

export async function postSignIn<T>(path: string, payload: Record<string, unknown>): Promise<T> {
  const response = await fetch(`/bff/auth/${path}`, {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    headers: { accept: "application/json", "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const problem = (body && typeof body === "object" ? body : {}) as Partial<Problem>;
    throw new ApiError(response.status, problem.code, problem);
  }
  return body as T;
}

let navigateOverride: Navigate | undefined;
/** Tests only: capture where a finished sign-in goes. */
export function setSignInNavigateForTesting(navigate: Navigate | undefined): void {
  navigateOverride = navigate;
}

/** A whole page load: the new session's pages never start from this page's cached data. */
export function goTo(next: string): void {
  const safe = next.startsWith("/") && !next.startsWith("//") ? next : "/";
  announceSessionChange();
  (navigateOverride ?? defaultNavigate)(safe);
}

const SIGN_IN_CODES = [
  "invalid_credentials",
  "too_many_attempts",
  "signin_expired",
  "signin_unavailable",
  "busy",
  "link_invalid",
  "email_in_use",
  "mfa_required",
  "csrf_failed",
] as const;
export type SignInCode = (typeof SIGN_IN_CODES)[number] | "offline";

export interface SignInProblem {
  code: SignInCode;
  retryAfterS: number;
}

/** What the form says about a failure. A network failure is the person's connection. */
export function signInProblem(error: unknown): SignInProblem | null {
  if (error === undefined || error === null) return null;
  if (!(error instanceof ApiError)) return { code: "offline", retryAfterS: 0 };
  const retry = (error.problem as { retry_after_s?: unknown }).retry_after_s;
  return {
    code: SIGN_IN_CODES.find((code) => code === error.code) ?? "signin_unavailable",
    retryAfterS: typeof retry === "number" ? retry : 0,
  };
}

/** The same from a plain HTML form's return address (`?error=&retry=<minutes>`): codes only. */
export function signInProblemFromQuery(
  error: string | undefined,
  retryMinutes: string | undefined,
): SignInProblem | null {
  const code = SIGN_IN_CODES.find((known) => known === error);
  if (!code) return null;
  const minutes = /^\d{1,4}$/.test(retryMinutes ?? "") ? Number(retryMinutes) : 0;
  return { code, retryAfterS: minutes * 60 };
}
