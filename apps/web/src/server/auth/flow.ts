import "server-only";
import { requestIdFrom } from "@/lib/problem";
import { problem } from "@/server/bff/http";
import { callApi } from "@/server/bff/upstream";
import { signedOutPath, type SessionKind } from "@/server/config";
import { clientIp, ipHash, retryMinutes } from "@/server/auth/rate-limit";
import { logEvent } from "@/server/log";
import type { AuthRuntime } from "@/server/runtime";
import type { Session } from "@/server/session/store";

/** Pieces shared by the sign-in, "Confirm it's you", account and support handlers. */

/** Step-up must be a sign-in within the last 5 minutes (docs/07 §5.2). */
export const STEP_UP_MAX_AGE_SECONDS = 5 * 60;
/** Clocks may differ a little; the API allows the same. */
export const CLOCK_SKEW_SECONDS = 30;
export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const MAX_SMALL_BODY = 4 * 1024;

export type SignInError =
  | "signin_expired"
  | "signin_failed"
  | "signin_unavailable"
  | "mfa_required"
  | "step_up_failed"
  | "support_not_allowed"
  | "support_ended"
  | "support_handover_invalid"
  | "support_off"
  | "too_many_attempts";

export function signedOutUrl(kind: SessionKind, error?: SignInError, retryAfterS = 0): string {
  const base = signedOutPath(kind);
  if (!error) return base;
  // "Try again in N minutes" (FR-IAM-015): whole minutes only, never anything else.
  const retry =
    error === "too_many_attempts" && retryAfterS > 0 ? `&retry=${retryMinutes(retryAfterS)}` : "";
  return `${base}${base.includes("?") ? "&" : "?"}error=${error}${retry}`;
}

export function platformDisabled(requestId: string): Response {
  return problem(requestId, 404, "not_found", "Not found");
}

/** Operator routes need the control plane on this host; support routes its address. */
export function kindDisabled(runtime: AuthRuntime, kind: SessionKind): boolean {
  if (kind === "operator") return !runtime.config.platformEnabled;
  if (kind === "support") return runtime.config.consoleUrl === null;
  return false;
}

export function clientHash(request: Request, runtime: AuthRuntime): string {
  return ipHash(
    runtime.config.serviceTokenKey,
    clientIp(request.headers, runtime.config.trustedProxyHops),
  );
}

/**
 * Per-address limit and failure backoff (P2-07, ASVS 2.2.1): seconds to wait, 0 to go ahead.
 * A refusal is logged as `auth_rate_limited` with the address's keyed hash only.
 * `ownProof`: the request carries proof that this person gave the right password (a sealed step, a
 * session), so what others typed at this address does not hold it up (FR-ACC-076).
 */
export async function addressWait(
  request: Request,
  runtime: AuthRuntime,
  kind: SessionKind,
  hash: string,
  ownProof = false,
): Promise<number> {
  const retryAfter = ownProof
    ? await runtime.authLimiter.checkWindow(hash)
    : await runtime.authLimiter.check(hash);
  if (retryAfter > 0) {
    logEvent("auth_rate_limited", {
      kind,
      ip_hash: hash,
      retry_after_s: retryAfter,
      request_id: requestIdFrom(request.headers),
    });
  }
  return retryAfter;
}

/** One JSON call from the BFF to the API on the user's behalf (sign-in helpers). */
export async function apiCall(
  runtime: AuthRuntime,
  session: Session,
  accessToken: string,
  method: "GET" | "POST",
  path: string,
  requestId: string,
  payload: unknown = {},
): Promise<{ status: number; body: unknown }> {
  const response = await callApi(runtime, {
    session,
    accessToken,
    method,
    path,
    incomingHeaders: new Headers({ "content-type": "application/json" }),
    body: method === "POST" ? new TextEncoder().encode(JSON.stringify(payload)) : null,
    requestId,
    headersTimeoutMs: 5_000,
  });
  let body: unknown = null;
  if ((response.headers.get("content-type") ?? "").includes("json")) {
    body = await response.json().catch(() => null);
  } else {
    await response.body?.cancel();
  }
  return { status: response.status, body };
}

export function problemCodeOf(body: unknown): string | null {
  return body && typeof body === "object" && typeof (body as { code?: unknown }).code === "string"
    ? (body as { code: string }).code
    : null;
}

/**
 * Best-effort audit of the sign-in by the API (`auth.login.succeeded` / `denied` in the
 * school's log). Sent with X-Active-Tenant when the school is known.
 */
export async function recordLoginEvent(
  runtime: AuthRuntime,
  session: Session,
  accessToken: string,
  requestId: string,
): Promise<void> {
  try {
    const { status } = await apiCall(
      runtime,
      session,
      accessToken,
      "POST",
      "/api/v1/me/login-event",
      requestId,
    );
    if (status >= 400 && status !== 404) {
      logEvent("login_event_not_recorded", { status, request_id: requestId });
    }
  } catch {
    logEvent("login_event_not_recorded", { code: "network", request_id: requestId });
  }
}

export interface SchoolChoice {
  tenant_id: string;
  status: string;
}

export function parseSchools(body: unknown): SchoolChoice[] | null {
  const data = body && typeof body === "object" ? (body as { data?: unknown }).data : undefined;
  if (!Array.isArray(data)) return null;
  return data.filter(
    (item): item is SchoolChoice =>
      item !== null &&
      typeof item === "object" &&
      typeof (item as SchoolChoice).tenant_id === "string" &&
      UUID.test((item as SchoolChoice).tenant_id) &&
      typeof (item as SchoolChoice).status === "string",
  );
}

export type StaffSignIn =
  | { kind: "mfa_required" }
  | { kind: "single"; tenantId: string }
  | { kind: "choose" }
  | { kind: "none" }
  | { kind: "unknown" };

/**
 * After a staff sign-in (ADR-0019, FR-IAM-013): accept pending invitations FIRST, then list
 * the user's schools. One usable school becomes the active school; several (or one that is
 * suspended) go to the picker; none shows "no access yet". The login event is audited once
 * the school is known (here, or when the user picks one).
 */
export async function afterStaffSignIn(
  runtime: AuthRuntime,
  session: Session,
  accessToken: string,
  requestId: string,
): Promise<StaffSignIn> {
  try {
    const accepted = await apiCall(
      runtime,
      session,
      accessToken,
      "POST",
      "/api/v1/me/accept-invitations",
      requestId,
    );
    if (accepted.status === 403 && problemCodeOf(accepted.body) === "mfa_required") {
      return { kind: "mfa_required" };
    }
    if (accepted.status >= 400) {
      logEvent("invitations_not_accepted", { status: accepted.status, request_id: requestId });
    }
  } catch {
    logEvent("invitations_not_accepted", { code: "network", request_id: requestId });
  }

  let schools: SchoolChoice[] | null = null;
  try {
    const listed = await apiCall(
      runtime,
      session,
      accessToken,
      "GET",
      "/api/v1/me/schools",
      requestId,
    );
    if (listed.status === 403 && problemCodeOf(listed.body) === "mfa_required") {
      return { kind: "mfa_required" };
    }
    if (listed.status === 200) schools = parseSchools(listed.body);
    else logEvent("schools_not_listed", { status: listed.status, request_id: requestId });
  } catch {
    logEvent("schools_not_listed", { code: "network", request_id: requestId });
  }

  if (schools === null) {
    // A hiccup: sign in as before; the school pages ask for a school if they need one.
    await recordLoginEvent(runtime, session, accessToken, requestId);
    return { kind: "unknown" };
  }
  if (schools.length === 0) return { kind: "none" };
  const only = schools.length === 1 ? schools[0] : undefined;
  if (only) {
    const tenantId = only.tenant_id.toLowerCase();
    // Audited either way: the API records a denial for a suspended school.
    await recordLoginEvent(
      runtime,
      { ...session, activeTenantId: tenantId },
      accessToken,
      requestId,
    );
    if (only.status === "active") {
      await runtime.store.setActiveTenant(session, tenantId);
      return { kind: "single", tenantId };
    }
    return { kind: "choose" };
  }
  await runtime.store.setActiveTenant(session, null, { loginEventPending: true });
  return { kind: "choose" };
}

/** End the session's tokens at the API. Best effort: the session goes anyway. */
export async function revokeTokens(runtime: AuthRuntime, session: Session): Promise<void> {
  try {
    const stored = await runtime.store.tokens(session.id);
    if (stored?.tokens.refreshToken) {
      await runtime.authApi.revoke(stored.tokens.refreshToken);
    }
  } catch {
    logEvent("session_revocation_failed", { kind: session.kind });
  }
}

/**
 * Login CSRF (FR-ACC-031): before there is a session there is no CSRF token, so a credential
 * post must prove it comes from our own page. Every browser sends `Origin` on a POST, so it must be
 * there and be exactly this origin (the admin host is the same *site*, not the same origin:
 * ADR-0030 D6.7), and `Sec-Fetch-Site`, where sent, must say "same-origin".
 */
export function sameOriginPost(request: Request, runtime: AuthRuntime): boolean {
  const site = request.headers.get("sec-fetch-site");
  if (site !== null && site !== "same-origin") return false;
  return request.headers.get("origin") === runtime.config.appBaseUrl.origin;
}

/**
 * Whether a sign-in is recent enough for a step-up, by the API's own rule (`require_recent_auth`):
 * a sign-in without auth_time is not fresh, nor one dated in the future (FR-IAM-036). Anything
 * looser here only sends the person back to a 428.
 */
export function isFresh(authTime: number | null, nowSeconds: number): boolean {
  if (authTime === null) return false;
  const age = nowSeconds - authTime;
  return age <= STEP_UP_MAX_AGE_SECONDS && age >= -CLOCK_SKEW_SECONDS;
}

export async function readSmallJson(request: Request): Promise<unknown> {
  const text = await request.text();
  if (text.length > MAX_SMALL_BODY) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return null;
  }
}
