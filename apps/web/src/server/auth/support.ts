import "server-only";
import * as oauth from "openid-client";
import { requestIdFrom } from "@/lib/problem";
import { readSession, seeOther } from "@/server/bff/http";
import { accountHash } from "@/server/auth/rate-limit";
import { logEvent } from "@/server/log";
import type { AuthRuntime } from "@/server/runtime";
import {
  clearCookie,
  parseCookies,
  serializeCookie,
  sessionCookieName,
  transactionCookieName,
} from "@/server/session/cookies";
import type { Session } from "@/server/session/store";
import {
  addressWait,
  apiCall,
  clientHash,
  isFresh,
  platformDisabled,
  revokeTokens,
  recordLoginEvent,
  signedOutUrl,
  UUID,
  type SignInError,
} from "./flow";
import { sessionClaims, type OidcClient } from "./oidc";
import { safeNext } from "./redirect";
import { TRANSACTION_TTL_SECONDS } from "./transaction";

/**
 * Break-glass support sign-in (ADR-0023 option C; SEC-021). THE LAST OIDC CODE IN THE BFF:
 * wave I1-5 replaces it with the signed hand-over of ADR-0080 decision 11, and then this file,
 * `oidc.ts`, `TransactionCodec`, the SUPPORT_OIDC_* settings and `SupportStepUpHost` go.
 *
 * An operator opens an approved grant from the admin panel
 * (`/bff/auth/support/login?request=&tenant=`). The BFF runs Authorization Code + PKCE against
 * the support client with a forced fresh sign-in, keeps the tokens in its own
 * `__Host-sos_support_session` session, and starts the support session with the API
 * (`POST /api/v1/breakglass/support-session`, audited in the school's and the control-plane
 * chains) before the operator sees any school page.
 */

/** The support client, or null while support sign-in is off on this host (fail closed). */
function supportClient(runtime: AuthRuntime): OidcClient | null {
  return runtime.config.supportEnabled ? runtime.supportOidc : null;
}

/** Redirect the browser to the IdP with a new sign-in transaction (PKCE S256, state, nonce). */
async function startSignIn(
  request: Request,
  runtime: AuthRuntime,
  client: OidcClient,
  next: string,
  stepUpSessionId: string | null,
  support?: { requestId: string; tenantId: string },
): Promise<Response> {
  const wait = await addressWait(request, runtime, "support", clientHash(request, runtime));
  if (wait > 0) return seeOther(runtime, signedOutUrl("support", "too_many_attempts", wait));
  const state = oauth.randomState();
  const nonce = oauth.randomNonce();
  const codeVerifier = oauth.randomPKCECodeVerifier();
  let authorizationUrl: URL;
  try {
    authorizationUrl = await client.authorizationUrl({
      state,
      nonce,
      codeChallenge: await oauth.calculatePKCECodeChallenge(codeVerifier),
      // Support sign-in always re-authenticates: step-up at session start (ADR-0023 §4).
      stepUp: true,
    });
  } catch (error) {
    logEvent(
      "oidc_discovery_failed",
      { kind: "support", code: error instanceof Error ? error.name : "unknown" },
      "error",
    );
    return seeOther(runtime, signedOutUrl("support", "signin_unavailable"));
  }
  const secure = runtime.config.secureCookies;
  const transaction = runtime.transactions.encode({
    kind: "support",
    state,
    nonce,
    codeVerifier,
    next,
    stepUpSessionId,
    ...(support ? { support } : {}),
  });
  return seeOther(runtime, authorizationUrl.href, [
    serializeCookie(transactionCookieName(secure), transaction, {
      secure,
      maxAge: TRANSACTION_TTL_SECONDS,
    }),
  ]);
}

/** GET /bff/auth/support/step-up?next= : re-authenticate now (prompt=login; ADR-0018). */
export async function handleSupportStepUp(request: Request, runtime: AuthRuntime) {
  const client = supportClient(runtime);
  if (!client) return platformDisabled(requestIdFrom(request.headers));
  const next = safeNext(new URL(request.url).searchParams.get("next"), "support");
  const current = await readSession(request, runtime, "support", { touch: false });
  return startSignIn(request, runtime, client, next, current?.session.id ?? null);
}

/**
 * Start the support session with the API (ADR-0023 §4): the API checks the grant, the school
 * and a fresh sign-in, and audits `breakglass.session_started`. Anything but 200 refuses.
 */
async function startSupportSession(
  runtime: AuthRuntime,
  session: Session,
  accessToken: string,
  platformRequestId: string,
  requestId: string,
): Promise<"ok" | SignInError> {
  try {
    const { status } = await apiCall(
      runtime,
      session,
      accessToken,
      "POST",
      "/api/v1/breakglass/support-session",
      requestId,
      { platform_request_id: platformRequestId },
    );
    if (status === 200) return "ok";
    logEvent("support_session_refused", { status, request_id: requestId });
    if (status === 409) return "support_ended";
    if (status === 428) return "step_up_failed";
    if ([401, 403, 404].includes(status)) return "support_not_allowed";
    return "signin_unavailable";
  } catch {
    logEvent("support_session_refused", { code: "network", request_id: requestId });
    return "signin_unavailable";
  }
}

/**
 * GET /bff/auth/support/login?request=<control-plane request id>&tenant=<school id>
 * (ADR-0023): start a fresh, MFA sign-in with the support client for one approved grant.
 *
 * The admin panel may live on another host (`admin.<domain>`), and the sign-in cookies are
 * host-only (`__Host-`), so the first request is always sent once to the school app's own
 * address (APP_BASE_URL, never the Host header) with `c=1`; the sign-in starts there.
 */
export async function handleSupportLogin(request: Request, runtime: AuthRuntime) {
  const client = supportClient(runtime);
  if (!client) return platformDisabled(requestIdFrom(request.headers));
  const params = new URL(request.url).searchParams;
  const platformRequestId = params.get("request") ?? "";
  const tenantId = params.get("tenant") ?? "";
  if (!UUID.test(platformRequestId) || !UUID.test(tenantId)) {
    return seeOther(runtime, signedOutUrl("support", "support_not_allowed"));
  }
  if (params.get("c") !== "1") {
    const canonical = new URLSearchParams({
      request: platformRequestId.toLowerCase(),
      tenant: tenantId.toLowerCase(),
      c: "1",
    });
    return seeOther(runtime, `/bff/auth/support/login?${canonical.toString()}`);
  }
  const next = safeNext(params.get("next"), "support");
  return startSignIn(request, runtime, client, next, null, {
    requestId: platformRequestId.toLowerCase(),
    tenantId: tenantId.toLowerCase(),
  });
}

/** GET /bff/auth/support/callback */
export async function handleSupportCallback(request: Request, runtime: AuthRuntime) {
  const requestId = requestIdFrom(request.headers);
  const client = supportClient(runtime);
  const { config, store } = runtime;
  if (!client || !config.support) return platformDisabled(requestId);
  const issuer = config.support.issuer.href;
  const secure = config.secureCookies;
  const cookies = parseCookies(request.headers.get("cookie"));
  const clearTransaction = clearCookie(transactionCookieName(secure), secure);
  const hash = clientHash(request, runtime);
  let stepUp = false;
  // Set once the IdP has accepted the credentials (the tokens name the person).
  let account: string | null = null;
  // Every refused callback is a failed sign-in (or step-up) from this address (P2-07, ASVS 2.2.1),
  // and counts against the person once they are known (FR-IAM-015, ADR-0075).
  const fail = async (error: SignInError) => {
    const delay = await runtime.authLimiter.fail(hash);
    const accountDelay = account ? await runtime.authLimiter.failAccount(account) : 0;
    logEvent(stepUp ? "step_up_failed" : "signin_failed", {
      kind: "support",
      code: error,
      ip_hash: hash,
      ...(account ? { account_hash: account } : {}),
      retry_after_s: Math.max(delay, accountDelay),
      request_id: requestId,
    });
    return seeOther(runtime, signedOutUrl("support", error), [clearTransaction]);
  };
  const wait = await addressWait(request, runtime, "support", hash);
  if (wait > 0) return seeOther(runtime, signedOutUrl("support", "too_many_attempts", wait));

  const transaction = runtime.transactions.decode(
    cookies.get(transactionCookieName(secure)),
    "support",
  );
  if (!transaction) return fail("signin_expired");
  stepUp = transaction.stepUpSessionId !== null;

  // The IdP redirected to our registered callback; rebuild it from APP_BASE_URL, not Host.
  const incoming = new URL(request.url);
  const callbackUrl = new URL(`${incoming.pathname}${incoming.search}`, config.appBaseUrl);
  let tokens;
  try {
    tokens = await client.exchangeCode(callbackUrl, {
      state: transaction.state,
      nonce: transaction.nonce,
      codeVerifier: transaction.codeVerifier,
    });
  } catch (error) {
    logEvent("oidc_callback_rejected", {
      kind: "support",
      code: error instanceof Error ? error.name : "unknown",
      request_id: requestId,
    });
    return fail("signin_failed");
  }
  const claims = sessionClaims(tokens);
  if (!claims) return fail("signin_failed");
  account = accountHash(config.serviceTokenKey, issuer, claims.subject);
  // A locked identity gets no session from any address until the wait is over (FR-IAM-015).
  const accountWait = await runtime.authLimiter.checkAccount(account);
  if (accountWait > 0) {
    logEvent("auth_account_locked", {
      kind: "support",
      account_hash: account,
      ip_hash: hash,
      retry_after_s: accountWait,
      request_id: requestId,
    });
    return seeOther(runtime, signedOutUrl("support", "too_many_attempts", accountWait), [
      clearTransaction,
    ]);
  }
  // Operators always need MFA, also as SchoolOS support (ADR-0023); the API checks it again.
  if (!claims.mfa) return fail("mfa_required");
  // A support session starts only for a grant, with a sign-in within 5 minutes (step-up).
  const support = stepUp ? null : transaction.support;
  if (!stepUp && !support) return fail("support_not_allowed");
  if (!isFresh(claims.apiAuthTime, Math.floor(runtime.now() / 1000))) return fail("step_up_failed");

  const existing = await store.load(cookies.get(sessionCookieName("support", secure)), {
    touch: false,
  });
  let carried: Partial<
    Pick<Session, "familyId" | "handle" | "csrfToken" | "activeTenantId" | "idleTimeoutMs">
  > = {};
  if (stepUp) {
    const sameSession =
      existing !== null &&
      existing.id === transaction.stepUpSessionId &&
      existing.subject === claims.subject &&
      existing.issuer === issuer;
    // A support session starts only from a grant in the admin panel, never from a step-up where
    // someone else signed in (ADR-0023).
    if (!sameSession) return fail("support_not_allowed");
    carried = {
      familyId: existing.familyId,
      handle: existing.handle,
      csrfToken: existing.csrfToken,
      activeTenantId: existing.activeTenantId,
      idleTimeoutMs: existing.idleTimeoutMs,
    };
  }
  if (existing) {
    // New session id after every sign-in or step-up (session fixation defence).
    if (!carried.familyId) await revokeTokens(runtime, existing);
    await store.revoke(existing.id);
  }

  const { cookieValue, session } = await store.create({
    kind: "support",
    subject: claims.subject,
    issuer,
    displayName: claims.displayName,
    authTime: claims.authTime,
    mfa: claims.mfa,
    tokens: {
      accessToken: tokens.accessToken,
      refreshToken: tokens.refreshToken,
      idToken: tokens.idToken,
    },
    accessExpiresAt: tokens.accessExpiresAt,
    ...carried,
    // The support session is pinned to the grant's school (the API refuses any other).
    ...(support ? { activeTenantId: support.tenantId } : {}),
  });
  if (support) {
    const started = await startSupportSession(
      runtime,
      session,
      tokens.accessToken,
      support.requestId,
      requestId,
    );
    if (started !== "ok") {
      await revokeTokens(runtime, session);
      await store.revoke(session.id);
      return fail(started);
    }
    await recordLoginEvent(runtime, session, tokens.accessToken, requestId);
  }
  await runtime.authLimiter.clear(hash);
  await runtime.authLimiter.clearAccount(account);
  logEvent(stepUp ? "step_up_completed" : "signin_completed", { kind: "support" }, "info");
  return seeOther(runtime, transaction.next, [
    serializeCookie(sessionCookieName("support", secure), cookieValue, { secure }),
    clearTransaction,
  ]);
}

/** The address the IdP ends the operator's own session at, when it has one. */
export async function supportEndSessionUrl(runtime: AuthRuntime): Promise<string | null> {
  try {
    // client_id + post_logout_redirect_uri only: the ID token never goes to the browser.
    return (await supportClient(runtime)?.endSessionUrl(null))?.href ?? null;
  } catch {
    logEvent("end_session_unavailable", { kind: "support" });
    return null;
  }
}
