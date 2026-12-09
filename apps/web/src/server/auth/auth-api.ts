import "server-only";
import { requestIdFrom } from "@/lib/problem";
import { UUID_PATTERN } from "@/lib/validation";
import * as z from "@/lib/zod";
import { clientIp } from "@/server/auth/rate-limit";
import { mintServiceToken, SERVICE_TOKEN_HEADER } from "@/server/bff/service-token";
import type { AuthConfig } from "@/server/config";
import {
  GrantRefusedError,
  TOKEN_TIMEOUT_SECONDS,
  type FreshTokens,
  type TokenClient,
} from "./token-client";

/**
 * The BFF's client for SchoolOS's own sign-in routes, `/api/v1/auth/*` (ADR-0080, FR-ACC-030).
 *
 * Every call carries a fresh service token; calls made for a browser also carry its address
 * (`X-Forwarded-For`, only the entry our own proxy vouches for) for the API's per-address
 * limits. Answers are checked against the contract: anything else is an error, never a session.
 * No password, code, ticket, link or token is ever logged or put in an error.
 */

export type Realm = "staff" | "operator";

/** ISO 8601 text to milliseconds. */
const moment = z
  .string()
  .transform((value) => Date.parse(value))
  .refine((value) => Number.isFinite(value));

const tokensSchema = z.object({
  access_token: z.string().min(1),
  access_expires_at: moment,
  refresh_token: z.string().min(1),
  subject: z.string().min(1),
  display_name: z.string().nullish(),
  auth_time: moment.nullish(),
  mfa: z.boolean(),
});
export type SignInTokens = z.output<typeof tokensSchema>;

/** Break-glass: the tokens, and the grant they are for (from the signed hand-over). */
const supportTokens = tokensSchema.extend({
  request_id: z.string().regex(UUID_PATTERN),
  tenant_id: z.string().regex(UUID_PATTERN),
});
export type SupportTokens = z.output<typeof supportTokens>;

const signInResult = z.union([
  z.object({ status: z.literal("signed_in"), tokens: tokensSchema }),
  z.object({
    status: z.enum(["mfa_required", "mfa_setup_required", "password_change_required"]),
    ticket: z.string().min(1),
  }),
]);
export type SignInResult = z.output<typeof signInResult>;

/** A link that confirms an e-mail address signs nobody in. */
const redeemResult = z.union([signInResult, z.object({ status: z.literal("email_verified") })]);

const setupResult = z.object({
  secret: z.string().min(1),
  otpauth_uri: z.string().min(1),
  qr_svg: z.string().min(1),
});
/** An answer without the fact (an older API) changes nothing: as before. */
const forgotResult = z.object({ email_enabled: z.boolean() }).catch({ email_enabled: true });
const confirmResult = z.object({ recovery_codes: z.array(z.string()), next: signInResult });
const inspectResult = z.object({
  purpose: z.enum(["setup", "reset", "verify_email"]),
  realm: z.enum(["staff", "operator"]),
  sign_in_name: z.string().nullish(),
});

/** The API refused: its problem code and the few extra facts a form needs. */
export class AuthApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly retryAfterS: number,
    readonly reasons: readonly string[],
  ) {
    super(`auth api refused: ${status}`);
    this.name = "AuthApiError";
  }
}

/** A 2xx answer the contract does not know. */
export class AuthApiContractError extends Error {
  constructor(path: string) {
    super(`unexpected answer from ${path}`);
    this.name = "AuthApiContractError";
  }
}

const CODE = /^[a-z][a-z0-9_]{0,63}$/;

/** Read an API refusal; only well-formed codes and numbers are taken over. */
export function authApiError(
  status: number,
  body: unknown,
  retryHeader: string | null = null,
): AuthApiError {
  const problem = (body && typeof body === "object" ? body : {}) as Record<string, unknown>;
  const code =
    typeof problem.code === "string" && CODE.test(problem.code) ? problem.code : `http_${status}`;
  const retry = [problem.retry_after_s, problem.retry_after, Number(retryHeader)].find(
    (value): value is number => typeof value === "number" && Number.isFinite(value) && value > 0,
  );
  const reasons = Array.isArray(problem.reasons)
    ? problem.reasons.filter((r): r is string => typeof r === "string" && CODE.test(r)).slice(0, 10)
    : [];
  return new AuthApiError(status, code, retry ?? 0, reasons);
}

interface Deps {
  config: Pick<AuthConfig, "apiInternalUrl" | "serviceTokenKey" | "trustedProxyHops">;
  apiFetch: typeof fetch;
  now: () => number;
}

export class AuthApi implements TokenClient {
  constructor(private readonly deps: Deps) {}

  private async post(
    path: string,
    payload: unknown,
    browser: Request | null,
    accessToken?: string,
  ): Promise<unknown> {
    const { config, apiFetch, now } = this.deps;
    const headers = new Headers({
      accept: "application/json",
      "content-type": "application/json",
      [SERVICE_TOKEN_HEADER]: await mintServiceToken(config.serviceTokenKey, now),
      "x-request-id": browser ? requestIdFrom(browser.headers) : `req_${crypto.randomUUID()}`,
    });
    if (accessToken) headers.set("authorization", `Bearer ${accessToken}`);
    if (browser) {
      const ip = clientIp(browser.headers, config.trustedProxyHops);
      if (ip !== "unknown") headers.set("x-forwarded-for", ip);
    }
    const response = await apiFetch(new URL(`/api/v1/auth/${path}`, config.apiInternalUrl), {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(TOKEN_TIMEOUT_SECONDS * 1000),
    });
    let body: unknown = null;
    if ((response.headers.get("content-type") ?? "").includes("json")) {
      body = await response.json().catch(() => null);
    } else {
      await response.body?.cancel();
    }
    if (!response.ok) {
      throw authApiError(response.status, body, response.headers.get("retry-after"));
    }
    return body;
  }

  private async parsed<T extends z.ZodType>(
    schema: T,
    path: string,
    payload: unknown,
    browser: Request | null,
    accessToken?: string,
  ): Promise<z.output<T>> {
    const result = schema.safeParse(await this.post(path, payload, browser, accessToken));
    // Never the parse error itself: it can quote the answer.
    if (!result.success) throw new AuthApiContractError(path);
    return result.data;
  }

  /** `addressWaitS`: what is left of this address's wait; the API passes only who is known there. */
  signIn(
    browser: Request,
    realm: Realm,
    identifier: string,
    password: string,
    addressWaitS: number,
  ) {
    const payload = { realm, identifier, password };
    const waiting = addressWaitS > 0 ? { address_wait_s: addressWaitS } : {};
    return this.parsed(signInResult, "sign-in", { ...payload, ...waiting }, browser);
  }

  mfa(browser: Request, ticket: string, code: string) {
    return this.parsed(signInResult, "mfa", { ticket, code }, browser);
  }

  mfaSetup(browser: Request, ticket: string) {
    return this.parsed(setupResult, "mfa/setup", { ticket }, browser);
  }

  mfaSetupConfirm(browser: Request, ticket: string, code: string) {
    return this.parsed(confirmResult, "mfa/setup/confirm", { ticket, code }, browser);
  }

  firstPassword(browser: Request, ticket: string, newPassword: string) {
    const payload = { ticket, new_password: newPassword };
    return this.parsed(signInResult, "password/first", payload, browser);
  }

  /** Whether e-mail is switched on here at all: without it no link ever comes (FR-QA5-015). */
  async forgotPassword(browser: Request, realm: Realm, identifier: string): Promise<boolean> {
    const payload = { realm, identifier };
    return (await this.parsed(forgotResult, "password/forgot", payload, browser)).email_enabled;
  }

  inspectLink(browser: Request, token: string) {
    return this.parsed(inspectResult, "links/inspect", { token }, browser);
  }

  redeemLink(browser: Request, token: string, newPassword: string | null) {
    const payload = { token, ...(newPassword === null ? {} : { new_password: newPassword }) };
    return this.parsed(redeemResult, "links/redeem", payload, browser);
  }

  redeemSupport(browser: Request, assertion: string, verifier: string) {
    return this.parsed(supportTokens, "support/redeem", { assertion, verifier }, browser);
  }

  /** "Confirm it's you": new tokens in the same session family with a fresh `auth_time`. */
  stepUp(browser: Request, accessToken: string, password: string, code: string | null) {
    const payload = { password, ...(code === null ? {} : { code }) };
    return this.parsed(tokensSchema, "step-up", payload, browser, accessToken);
  }

  async refresh(refreshToken: string): Promise<FreshTokens> {
    let tokens: SignInTokens;
    try {
      tokens = await this.parsed(tokensSchema, "refresh", { refresh_token: refreshToken }, null);
    } catch (error) {
      if (error instanceof AuthApiError && error.status === 401) {
        throw new GrantRefusedError(error.code);
      }
      throw error;
    }
    return {
      accessToken: tokens.access_token,
      refreshToken: tokens.refresh_token,
      accessExpiresAt: tokens.access_expires_at,
      subject: tokens.subject,
      mfa: tokens.mfa,
    };
  }

  async revoke(refreshToken: string): Promise<void> {
    await this.post("revoke", { refresh_token: refreshToken }, null);
  }
}
