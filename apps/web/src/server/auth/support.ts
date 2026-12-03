import "server-only";
import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { requestIdFrom } from "@/lib/problem";
import { csrfFailed, jsonResponse, problem, readSession, seeOther } from "@/server/bff/http";
import { logEvent } from "@/server/log";
import type { AuthRuntime } from "@/server/runtime";
import {
  clearCookie,
  parseCookies,
  serializeCookie,
  sessionCookieName,
  stepCookieName,
} from "@/server/session/cookies";
import type { Session } from "@/server/session/store";
import { AuthApiError, type SupportTokens } from "./auth-api";
import { deviceLabel } from "./device";
import {
  addressWait,
  apiCall,
  clientHash,
  kindDisabled,
  platformDisabled,
  readSmallJson,
  recordLoginEvent,
  revokeTokens,
  sameOriginPost,
  signedOutUrl,
  UUID,
  type SignInError,
} from "./flow";
import { safeNext } from "./redirect";
import { STEP_TTL_SECONDS } from "./step";

/**
 * Break-glass on the school's host (ADR-0080 decision 11, ADR-0030 D7.11; FR-ACC-086..091; SEC-021).
 *
 * 1. `GET /bff/auth/support/start?request=&tenant=`, linked from the operator console: this browser
 *    gets a secret in a sealed cookie, and goes to the console with only its SHA-256.
 * 2. The console confirms it's the operator and the control plane signs a hand-over for exactly
 *    this host, grant and secret. It comes back in the fragment of `/support-sign-in`.
 * 3. `POST /bff/auth/support/redeem {assertion}`: the API checks it against the secret, once, and
 *    the support session starts with `POST /breakglass/support-session` (audited in the school's
 *    chain) before the operator sees any school page.
 *
 * A copied address or hand-over is worth nothing in another browser, because the secret is not in
 * it. There is no password here, so "confirm it's you" in a support session is steps 1 to 3 again.
 */

const OPEN_PAGE = "/platform/break-glass/open";
const LIST_PAGE = "/platform/break-glass";

/** The operator console's own address; another host than this one for a school on its own server. */
function consoleUrl(runtime: AuthRuntime, path: string): string {
  return new URL(path, runtime.config.consoleUrl ?? runtime.config.appBaseUrl).href;
}

function begin(
  runtime: AuthRuntime,
  grant: { requestId: string; tenantId: string },
  next: string,
): Response {
  const verifier = randomBytes(32).toString("base64url");
  const secure = runtime.config.secureCookies;
  const params = new URLSearchParams({
    request: grant.requestId,
    challenge: createHash("sha256").update(verifier).digest("base64url"),
  });
  return seeOther(runtime, consoleUrl(runtime, `${OPEN_PAGE}?${params.toString()}`), [
    serializeCookie(
      stepCookieName("support", secure),
      runtime.steps.sealSupport({ ...grant, verifier, next }),
      { secure, maxAge: STEP_TTL_SECONDS },
    ),
  ]);
}

/** GET /bff/auth/support/start?request=<control-plane request>&tenant=<school>; without: the list. */
export async function handleSupportStart(request: Request, runtime: AuthRuntime) {
  if (kindDisabled(runtime, "support")) return platformDisabled(requestIdFrom(request.headers));
  const params = new URL(request.url).searchParams;
  const requestId = (params.get("request") ?? "").toLowerCase();
  const tenantId = (params.get("tenant") ?? "").toLowerCase();
  if (!UUID.test(requestId) || !UUID.test(tenantId)) {
    return seeOther(runtime, consoleUrl(runtime, LIST_PAGE));
  }
  return begin(runtime, { requestId, tenantId }, safeNext(params.get("next"), "support"));
}

/** GET /bff/auth/support/step-up?next= : the hand-over again for the open support session. */
export async function handleSupportStepUp(request: Request, runtime: AuthRuntime) {
  if (kindDisabled(runtime, "support")) return platformDisabled(requestIdFrom(request.headers));
  const current = await readSession(request, runtime, "support", { touch: false });
  const requestId = current?.session.supportRequestId;
  const tenantId = current?.session.activeTenantId;
  if (!requestId || !tenantId) return seeOther(runtime, signedOutUrl("support", "support_ended"));
  const next = safeNext(new URL(request.url).searchParams.get("next"), "support");
  return begin(runtime, { requestId, tenantId }, next);
}

/** Anything but 200 refuses: the API checks the grant and writes the school's audit log first. */
async function startSupportSession(
  runtime: AuthRuntime,
  session: Session,
  tokens: SupportTokens,
  requestId: string,
): Promise<SignInError | null> {
  try {
    const { status } = await apiCall(
      runtime,
      session,
      tokens.access_token,
      "POST",
      "/api/v1/breakglass/support-session",
      requestId,
      { platform_request_id: tokens.request_id },
    );
    if (status === 200) return null;
    logEvent("support_session_refused", { status, request_id: requestId });
    if (status === 409) return "support_ended";
    if (status === 428) return "step_up_failed";
    return [401, 403, 404].includes(status) ? "support_not_allowed" : "signin_unavailable";
  } catch {
    logEvent("support_session_refused", { code: "network", request_id: requestId });
    return "signin_unavailable";
  }
}

function same(a: string, b: string): boolean {
  const [left, right] = [Buffer.from(a), Buffer.from(b)];
  return left.length === right.length && timingSafeEqual(left, right);
}

/** POST /bff/auth/support/redeem {assertion}: `next` is a page to go to, also when refused. */
export async function handleSupportRedeem(request: Request, runtime: AuthRuntime) {
  const requestId = requestIdFrom(request.headers);
  if (kindDisabled(runtime, "support")) return platformDisabled(requestId);
  if (!sameOriginPost(request, runtime)) return csrfFailed(requestId);
  const { store, config, authLimiter } = runtime;
  const secure = config.secureCookies;
  const spent = clearCookie(stepCookieName("support", secure), secure);
  const hash = clientHash(request, runtime);
  const refuse = (error: SignInError, retryAfterS = 0) => {
    logEvent("signin_failed", {
      kind: "support",
      code: error,
      ip_hash: hash,
      retry_after_s: retryAfterS,
      request_id: requestId,
    });
    return problem(
      requestId,
      error === "too_many_attempts" ? 429 : 403,
      error,
      "Support access could not be opened",
      { next: signedOutUrl("support", error, retryAfterS) },
      { "Set-Cookie": spent },
    );
  };
  const wait = await addressWait(request, runtime, "support", hash);
  if (wait > 0) return refuse("too_many_attempts", wait);

  const cookies = parseCookies(request.headers.get("cookie"));
  const handover = runtime.steps.openSupport(cookies.get(stepCookieName("support", secure)));
  if (!handover) return refuse("signin_expired");
  const body = (await readSmallJson(request)) as { assertion?: unknown } | null;
  const assertion = typeof body?.assertion === "string" ? body.assertion : "";
  let tokens: SupportTokens;
  try {
    tokens = await runtime.authApi.redeemSupport(request, assertion, handover.verifier);
  } catch (error) {
    if (!(error instanceof AuthApiError)) return refuse("signin_unavailable");
    if (error.status === 404) return refuse("support_off");
    if (error.status === 429) return refuse("too_many_attempts", error.retryAfterS);
    if (error.status >= 500) return refuse("signin_unavailable");
    await authLimiter.fail(hash);
    return refuse("support_handover_invalid");
  }

  const previous = await readSession(request, runtime, "support", { touch: false });
  if (previous) {
    await revokeTokens(runtime, previous.session);
    await store.revoke(previous.session.id);
  }
  // A new session id every time (session fixation defence), pinned to the grant's school.
  const { cookieValue, session } = await store.create({
    kind: "support",
    subject: tokens.subject,
    issuer: "schoolos:support",
    displayName: tokens.display_name ?? null,
    authTime: tokens.auth_time ? Math.floor(tokens.auth_time / 1000) : null,
    mfa: tokens.mfa,
    tokens: { accessToken: tokens.access_token, refreshToken: tokens.refresh_token },
    accessExpiresAt: tokens.access_expires_at,
    activeTenantId: tokens.tenant_id,
    supportRequestId: tokens.request_id,
    device: deviceLabel(request.headers.get("user-agent")),
  });
  // The signed grant is the one this browser asked for; then the API's own checks.
  const refused =
    same(tokens.request_id, handover.requestId) && same(tokens.tenant_id, handover.tenantId)
      ? await startSupportSession(runtime, session, tokens, requestId)
      : "support_not_allowed";
  if (refused) {
    await revokeTokens(runtime, session);
    await store.revoke(session.id);
    return refuse(refused);
  }
  await recordLoginEvent(runtime, session, tokens.access_token, requestId);
  await authLimiter.clear(hash);
  logEvent("signin_completed", { kind: "support" }, "info");
  return jsonResponse(
    { next: handover.next },
    {
      requestId,
      cookies: [
        serializeCookie(sessionCookieName("support", secure), cookieValue, { secure }),
        spent,
      ],
    },
  );
}
