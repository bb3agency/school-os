import "server-only";
import { requestIdFrom } from "@/lib/problem";
import {
  csrfFailed,
  csrfOk,
  jsonResponse,
  kindParam,
  problem,
  readSchoolSession,
  readSession,
  seeOther,
} from "@/server/bff/http";
import { callApi } from "@/server/bff/upstream";
import { confirmPath, signInPath, type SessionKind } from "@/server/config";
import { accountHash } from "@/server/auth/rate-limit";
import { logEvent } from "@/server/log";
import type { AuthRuntime } from "@/server/runtime";
import { clearCookie, parseCookies, sessionCookieName } from "@/server/session/cookies";
import { schoolIdleTimeoutFromMe } from "@/server/session/school-settings";
import type { Session } from "@/server/session/store";
import {
  apiCall,
  kindDisabled,
  platformDisabled,
  problemCodeOf,
  readSmallJson,
  recordLoginEvent,
  revokeTokens,
  sameOriginPost,
  signedOutUrl,
  UUID,
} from "./flow";
import { safeNext } from "./redirect";
import { SessionEndedError } from "./refresh";

/**
 * BFF session route handlers (FR-IAM-001, FR-IAM-003, FR-IAM-004, SEC-004, SEC-005; docs/07 §5;
 * ADR-0080). Framework-free: each takes a Request and the runtime, returns a Response. Tokens
 * never leave the server. Signing in itself is in `sign-in.ts`, "Your account" in `account.ts`,
 * break-glass support in `support.ts`.
 */

/** A sign-in page address that comes back to `next` ("/" and "/platform" need no parameter). */
function withNext(path: string, next: string): string {
  return next === "/" || next === "/platform" ? path : `${path}?next=${encodeURIComponent(next)}`;
}

/**
 * GET /bff/auth/login?next= and /bff/auth/platform/login?next=: every "sign in" link leads here
 * (FR-ACC-032). Already signed in: straight on; otherwise our own sign-in page.
 */
export async function handleLogin(request: Request, runtime: AuthRuntime, kind: SessionKind) {
  // Support sessions start only from a grant: GET /bff/auth/support/start.
  if (kind === "support" || kindDisabled(runtime, kind)) {
    return platformDisabled(requestIdFrom(request.headers));
  }
  const next = safeNext(new URL(request.url).searchParams.get("next"), kind);
  if (await readSession(request, runtime, kind, { touch: false })) return seeOther(runtime, next);
  return seeOther(runtime, withNext(signInPath(kind), next));
}

/**
 * GET /bff/auth/step-up?next= : the whole-page "Confirm it's you", for a page without the dialog
 * (the dialog posts to the same address, `sign-in.ts` handleStepUp). Signed out: sign in instead.
 */
export async function handleStepUpPage(request: Request, runtime: AuthRuntime, kind: SessionKind) {
  if (kind === "support" || kindDisabled(runtime, kind)) {
    return platformDisabled(requestIdFrom(request.headers));
  }
  const next = safeNext(new URL(request.url).searchParams.get("next"), kind);
  const signedIn = await readSession(request, runtime, kind, { touch: false });
  return seeOther(runtime, withNext(signedIn ? confirmPath(kind) : signInPath(kind), next));
}

/**
 * Locking or signing out of the school console leaves no school session in this browser. A support
 * session has its own cookie, and the console would otherwise stay open as it for whoever sits
 * down next (FR-DDA-556). Call only once the request has been checked. Returns the clearing cookie.
 */
async function endSupportHere(request: Request, runtime: AuthRuntime): Promise<string[]> {
  const secure = runtime.config.secureCookies;
  const name = sessionCookieName("support", secure);
  if (!parseCookies(request.headers.get("cookie")).get(name)) return [];
  const support = await readSession(request, runtime, "support", { touch: false });
  if (support) {
    await revokeTokens(runtime, support.session);
    await runtime.store.revoke(support.session.id);
    logEvent("signed_out", { kind: "support" }, "info");
  }
  return [clearCookie(name, secure)];
}

/** POST /bff/auth/logout?kind= (CSRF): end the session here and its tokens at the API. */
export async function handleLogout(request: Request, runtime: AuthRuntime) {
  const requestId = requestIdFrom(request.headers);
  const requested = kindParam(request);
  const secure = runtime.config.secureCookies;
  // The school console signs out whichever school session it runs as (staff or support).
  const current =
    requested === "staff"
      ? await readSchoolSession(request, runtime, { touch: false })
      : await readSession(request, runtime, requested, { touch: false });
  const kind = current?.session.kind ?? requested;
  const clear = clearCookie(sessionCookieName(kind, secure), secure);
  if (!current) {
    // A form on another site comes here without the SameSite cookie: that is not "no session",
    // and clearing the cookie would sign the person out (FR-ACC-047).
    if (!sameOriginPost(request, runtime)) return csrfFailed(requestId);
    const also = kind === "staff" ? await endSupportHere(request, runtime) : [];
    return jsonResponse(
      { redirect_to: signedOutUrl(kind) },
      { cookies: [clear, ...also], requestId },
    );
  }
  if (!csrfOk(request, current.session, runtime)) return csrfFailed(requestId);

  await revokeTokens(runtime, current.session);
  await runtime.store.revoke(current.session.id);
  logEvent("signed_out", { kind }, "info");
  const also = kind === "staff" ? await endSupportHere(request, runtime) : [];
  return jsonResponse(
    { redirect_to: signedOutUrl(kind) },
    { cookies: [clear, ...also], requestId },
  );
}

/**
 * Non-secret session facts for the UI. Never tokens (SEC-004). `idle_timeout_ms` is only a
 * hint for the warning dialog: the store enforces the timeout on every request.
 */
export function sessionInfo(session: Session, runtime: AuthRuntime) {
  const now = runtime.now();
  return {
    authenticated: true as const,
    kind: session.kind,
    // Which person, without saying who: a page compares it with the person it was made for.
    person: accountHash(runtime.config.serviceTokenKey, session.issuer, session.subject),
    display_name: session.displayName,
    active_tenant_id: session.activeTenantId,
    mfa: session.mfa,
    csrf_token: session.csrfToken,
    idle_timeout_ms: session.idleTimeoutMs,
    idle_expires_at: new Date(session.idleExpiresAt).toISOString(),
    absolute_expires_at: new Date(session.absoluteExpiresAt).toISOString(),
    expires_in_ms: Math.max(0, Math.min(session.idleExpiresAt, session.absoluteExpiresAt) - now),
  };
}

/**
 * GET /bff/auth/session?kind= : read without sliding the idle timeout (polling must not
 * keep a shared PC signed in). POST (CSRF) : "Stay signed in", slides it.
 */
export async function handleSessionInfo(request: Request, runtime: AuthRuntime) {
  const requestId = requestIdFrom(request.headers);
  const kind = kindParam(request);
  const touch = request.method === "POST";
  const current =
    kind === "staff"
      ? await readSchoolSession(request, runtime, { touch: false })
      : await readSession(request, runtime, kind, { touch: false });
  if (!current) return jsonResponse({ authenticated: false, kind }, { requestId });
  let session = current.session;
  if (touch) {
    if (!csrfOk(request, session, runtime)) return csrfFailed(requestId);
    session = (await runtime.store.get(session.id, { touch: true })) ?? session;
  }
  return jsonResponse(sessionInfo(session, runtime), { requestId });
}

function unauthenticated(requestId: string) {
  return problem(requestId, 401, "unauthenticated", "Sign in to continue", {
    detail: "Your session has ended. Sign in again.",
  });
}

async function endAllAtApi(
  runtime: AuthRuntime,
  owner: Session,
  requestId: string,
): Promise<boolean> {
  if (owner.kind === "support") return false;
  try {
    const fresh = await runtime.refresher.ensureFresh(owner);
    const stored = await runtime.store.tokens(fresh.id);
    if (!stored) return false;
    const { status } = await apiCall(
      runtime,
      fresh,
      stored.tokens.accessToken,
      "POST",
      "/api/v1/me/sign-out-everywhere",
      requestId,
    );
    if (status < 400) return true;
  } catch {
    // Reported below; the sessions still end here.
  }
  logEvent("session_revocation_failed", { kind: owner.kind, request_id: requestId });
  return false;
}

/**
 * DELETE /bff/auth/sessions?kind=&all=1 (CSRF): "sign out everywhere" (audit 2026-10-05
 * hardening). Every session of this person and kind ends here and at the API, so other devices
 * are signed out at their next request. The API call also ends sessions this web server does not
 * know (Valkey was emptied, another host); if it fails, each known one is still revoked.
 */
async function signOutEverywhere(
  request: Request,
  runtime: AuthRuntime,
  owner: Session,
  kind: SessionKind,
  requestId: string,
): Promise<Response> {
  if (!(await endAllAtApi(runtime, owner, requestId))) {
    const sessions = await runtime.store.listFor(owner);
    for (const session of sessions) await revokeTokens(runtime, session);
  }
  const revoked = await runtime.store.revokeAllFor(owner);
  logEvent("signed_out_everywhere", { kind }, "info");
  const secure = runtime.config.secureCookies;
  const also = kind === "staff" ? await endSupportHere(request, runtime) : [];
  return jsonResponse(
    { redirect_to: signedOutUrl(kind), revoked: revoked.length },
    { cookies: [clearCookie(sessionCookieName(kind, secure), secure), ...also], requestId },
  );
}

/** GET /bff/auth/sessions?kind= (list own) · DELETE ?kind=&id=<handle> (CSRF, revoke one). */
export async function handleSessions(request: Request, runtime: AuthRuntime) {
  const requestId = requestIdFrom(request.headers);
  const kind = kindParam(request);
  const current = await readSession(request, runtime, kind, {
    touch: request.method === "DELETE",
  });
  if (!current) return unauthenticated(requestId);
  const owner = current.session;

  if (request.method === "DELETE") {
    if (!csrfOk(request, owner, runtime)) return csrfFailed(requestId);
    if (new URL(request.url).searchParams.get("all") === "1") {
      return signOutEverywhere(request, runtime, owner, kind, requestId);
    }
    const handle = new URL(request.url).searchParams.get("id") ?? "";
    const revoked = /^[A-Za-z0-9_-]{16,64}$/.test(handle)
      ? ((await runtime.store.listFor(owner)).find((session) => session.handle === handle) ?? null)
      : null;
    if (!revoked) return problem(requestId, 404, "not_found", "Session not found");
    await revokeTokens(runtime, revoked);
    await runtime.store.revoke(revoked.id);
    const secure = runtime.config.secureCookies;
    const own = revoked.id === owner.id;
    const cookies = own ? [clearCookie(sessionCookieName(kind, secure), secure)] : [];
    if (own && kind === "staff") cookies.push(...(await endSupportHere(request, runtime)));
    const response = jsonResponse(null, { status: 204, cookies, requestId });
    response.headers.delete("Content-Type");
    return response;
  }

  const sessions = await runtime.store.listFor(owner);
  return jsonResponse(
    {
      data: sessions.map((session) => ({
        id: session.handle,
        kind: session.kind,
        created_at: new Date(session.createdAt).toISOString(),
        last_seen_at: new Date(session.lastSeenAt).toISOString(),
        device: session.device,
        current: session.id === owner.id,
      })),
      next_cursor: null,
    },
    { requestId },
  );
}

/** POST /bff/auth/active-tenant (CSRF) {tenant_id}: school staff switch school. */
export async function handleActiveTenant(request: Request, runtime: AuthRuntime) {
  const requestId = requestIdFrom(request.headers);
  const current = await readSession(request, runtime, "staff", { touch: true });
  if (!current) return unauthenticated(requestId);
  const session = current.session;
  if (!csrfOk(request, session, runtime)) return csrfFailed(requestId);

  const body = await readSmallJson(request);
  const tenantId =
    body && typeof body === "object" && "tenant_id" in body
      ? (body as { tenant_id: unknown }).tenant_id
      : null;
  if (typeof tenantId !== "string" || !UUID.test(tenantId)) {
    return problem(requestId, 422, "validation_error", "Validation failed", {
      errors: [{ field: "tenant_id", code: "invalid_uuid", message_key: "errors.invalid_uuid" }],
    });
  }

  const chosen = tenantId.toLowerCase();
  // The chosen school's idle timeout from the API's answer (MeOut `settings`), if any.
  let idleTimeoutMinutes: number | null = null;
  // Ask the API (it re-checks membership on every request anyway; never reveals tenants).
  try {
    // XB-05: one refresh and retry for token_expired, as the API proxy does.
    let response: Response | null = null;
    let staleAccessToken: string | undefined;
    for (let attempt = 0; attempt < 2; attempt += 1) {
      const fresh = await runtime.refresher.ensureFresh(
        session,
        attempt === 0 ? { force: false } : { force: true, staleAccessToken },
      );
      const stored = await runtime.store.tokens(fresh.id);
      if (!stored) return unauthenticated(requestId);
      response = await callApi(runtime, {
        session: { ...fresh, activeTenantId: chosen },
        accessToken: stored.tokens.accessToken,
        method: "POST",
        path: "/api/v1/me/active-tenant",
        incomingHeaders: new Headers({ "content-type": "application/json" }),
        body: new TextEncoder().encode(JSON.stringify({ tenant_id: chosen })),
        requestId,
        headersTimeoutMs: 10_000,
      });
      if (response.status !== 401 || attempt > 0) break;
      const body: unknown = await response
        .clone()
        .json()
        .catch(() => null);
      if (problemCodeOf(body) !== "token_expired") break;
      await response.body?.cancel();
      staleAccessToken = stored.tokens.accessToken;
    }
    if (!response) return unauthenticated(requestId);
    if (response.status === 401) {
      // The API no longer accepts this sign-in: end the session (as the proxy does, XB-02) so
      // the person signs in again instead of reading "You can't open this school".
      await response.body?.cancel();
      await runtime.store.revoke(session.id);
      logEvent("session_ended_api_unauthenticated", { kind: "staff", request_id: requestId });
      const secure = runtime.config.secureCookies;
      return problem(
        requestId,
        401,
        "unauthenticated",
        "Sign in to continue",
        { detail: "Your session has ended. Sign in again.", login_url: "/bff/auth/login" },
        { "Set-Cookie": clearCookie(sessionCookieName("staff", secure), secure) },
      );
    }
    if (response.ok && (response.headers.get("content-type") ?? "").includes("json")) {
      const me: unknown = await response.json().catch(() => null);
      idleTimeoutMinutes = schoolIdleTimeoutFromMe(me, chosen);
    } else {
      await response.body?.cancel();
    }
    // The school is stored only when the API accepted it (2xx). Any other answer keeps the
    // school chosen before (audit 2026-10-04 hardening: a 404, 422 or 429 never sets it).
    if (!response.ok) {
      if (response.status === 429) {
        return problem(requestId, 429, "rate_limited", "Too many attempts", {
          detail: "Wait a minute, then choose the school again.",
        });
      }
      if (response.status >= 500) {
        return problem(requestId, 503, "service_unavailable", "Try again in a moment");
      }
      return problem(requestId, 403, "tenant_not_available", "You can't open this school", {
        detail: "Ask the school's office admin to give you access.",
      });
    }
  } catch (error) {
    if (error instanceof SessionEndedError) return unauthenticated(requestId);
    return problem(requestId, 503, "service_unavailable", "Try again in a moment");
  }

  if (session.loginEventPending) {
    // First school chosen after sign-in: now the API can audit the login in its log.
    const stored = await runtime.store.tokens(session.id);
    if (stored) {
      await recordLoginEvent(
        runtime,
        { ...session, activeTenantId: chosen },
        stored.tokens.accessToken,
        requestId,
      );
    }
  }
  await runtime.store.setActiveTenant(session, chosen, {
    loginEventPending: false,
    idleTimeoutMinutes,
  });
  const updated = (await runtime.store.get(session.id)) ?? session;
  return jsonResponse(sessionInfo(updated, runtime), { requestId });
}
