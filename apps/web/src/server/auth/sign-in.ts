import "server-only";
import { requestIdFrom } from "@/lib/problem";
import {
  csrfFailed,
  csrfOk,
  jsonResponse,
  problem,
  readSession,
  seeOther,
} from "@/server/bff/http";
import { signInPath, type SessionKind } from "@/server/config";
import { accountHash, retryMinutes } from "@/server/auth/rate-limit";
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
import { AuthApiError, type Realm, type SignInResult, type SignInTokens } from "./auth-api";
import { deviceLabel } from "./device";
import {
  addressWait,
  afterStaffSignIn,
  clientHash,
  kindDisabled,
  platformDisabled,
  readSmallJson,
  revokeTokens,
  sameOriginPost,
} from "./flow";
import { DEFAULT_NEXT, safeNext } from "./redirect";
import { SessionEndedError } from "./refresh";
import { STEP_TTL_SECONDS, stepPath, type SignInStep } from "./step";

/**
 * Signing in with SchoolOS's own accounts (ADR-0080; docs/03 §3.115; SEC-004, SEC-005, SEC-056).
 *
 * The browser posts a name and a password (or a code, or a new password) to the BFF, the BFF asks
 * the API, and the browser gets either the next page or a session cookie. What the BFF itself
 * does: login CSRF (`sameOriginPost`), the per-address limit and backoff, the sealed step cookie,
 * a new session id every time, and the steps that follow a staff sign-in (invitations, school).
 * The API decides whether a password or code is right, and locks accounts.
 *
 * Posts are JSON from our own pages. The name/password and the code forms also work as plain HTML
 * forms, so a person on a slow line can sign in before the page's scripts have arrived.
 */

type Body = Record<string, unknown>;

export interface Refusal {
  status: number;
  code: string;
  retryAfterS?: number;
  reasons?: readonly string[];
  /** The form field the refusal is about, when it is about one. */
  field?: string;
}

/** Why a new password was refused: `app/identity/password_screen.py`. */
const PASSWORD_REASONS = new Set([
  "too_short",
  "too_long",
  "common_password",
  "context_word",
  "low_variety",
  "repeated_pattern",
  "sequence",
  "same_as_before",
]);

/** The refusal as field errors (docs/09 §3), so the message shows at the field it is about. */
function fieldErrors({ code, field, reasons = [] }: Refusal) {
  const at = (name: string, key: string) => ({
    field: name,
    code: key,
    message_key: `errors.${key}`,
  });
  if (code === "password_not_allowed") {
    const known = reasons.filter((reason) => PASSWORD_REASONS.has(reason));
    const first = known[0];
    return [at("new_password", first ? `password_${first}` : "password_refused")];
  }
  if (code === "invalid_code" || code === "code_required") return [at("code", code)];
  if (code === "invalid_credentials" && field) return [at(field, "wrong_password")];
  return [];
}

const TITLES: Record<string, string> = {
  invalid_credentials: "The sign-in name or password is not right",
  invalid_code: "The code is not right",
  too_many_attempts: "Too many attempts",
  signin_expired: "This took too long",
  busy: "Too many people are signing in right now",
  signin_unavailable: "Signing in is not available right now",
  link_invalid: "This link no longer works",
  email_in_use: "Another account uses this e-mail",
  password_not_allowed: "Choose another password",
  code_required: "Enter your code",
  mfa_required: "Two-step sign-in is needed",
};
/** Refusals that say someone guessed: they count against the address. */
const GUESSES = new Set(["invalid_credentials", "invalid_code", "link_invalid"]);

function isForm(request: Request): boolean {
  return (request.headers.get("content-type") ?? "").startsWith(
    "application/x-www-form-urlencoded",
  );
}

async function readBody(request: Request): Promise<Body> {
  if (isForm(request)) {
    const text = await request.text();
    return text.length > 4096 ? {} : Object.fromEntries(new URLSearchParams(text));
  }
  const body = await readSmallJson(request);
  return body && typeof body === "object" ? (body as Body) : {};
}

function text(body: Body, field: string, max = MAX_PASSWORD): string {
  const value = body[field];
  return typeof value === "string" && value.length <= max ? value : "";
}

function realmOf(value: unknown): Realm {
  return value === "operator" ? "operator" : "staff";
}

/** The longest password the API takes (`SignInIn`); the boxes stop there too. */
const MAX_PASSWORD = 512;

/**
 * What an API refusal or outage means for the person. Never echoes the API's own text.
 * `impossible`: what a value the API cannot even read (422: too long, odd characters) counts as,
 * so that it is answered like any other wrong one.
 */
export function refusalOf(error: unknown, impossible?: string): Refusal {
  if (error instanceof AuthApiError) {
    if (error.status === 429) {
      return { status: 429, code: "too_many_attempts", retryAfterS: error.retryAfterS };
    }
    if (error.code === "ticket_invalid") return { status: 401, code: "signin_expired" };
    if (error.code in TITLES) {
      return { status: error.status, code: error.code, reasons: error.reasons };
    }
    if (error.status === 422 && impossible) {
      return { status: impossible === "link_invalid" ? 404 : 401, code: impossible };
    }
  }
  return { status: 503, code: "signin_unavailable" };
}

export function refusalResponse(requestId: string, refusal: Refusal, cookies: string[] = []) {
  const errors = fieldErrors(refusal);
  const response = problem(
    requestId,
    refusal.status,
    refusal.code,
    TITLES[refusal.code] ?? "Something went wrong",
    {
      ...(refusal.retryAfterS ? { retry_after_s: refusal.retryAfterS } : {}),
      ...(errors.length ? { errors } : {}),
    },
    refusal.retryAfterS ? { "Retry-After": String(refusal.retryAfterS) } : {},
  );
  for (const cookie of cookies) response.headers.append("Set-Cookie", cookie);
  return response;
}

/** One credential post: the checks every one of them shares, and the two ways to answer. */
class Attempt {
  readonly requestId: string;
  readonly hash: string;
  private readonly cookies: Map<string, string>;

  constructor(
    readonly request: Request,
    readonly runtime: AuthRuntime,
  ) {
    this.requestId = requestIdFrom(request.headers);
    this.hash = clientHash(request, runtime);
    this.cookies = parseCookies(request.headers.get("cookie"));
  }

  private get secure(): boolean {
    return this.runtime.config.secureCookies;
  }

  /**
   * Refuse before any work: another site's post, or an address that has to wait (`ownProof`: for
   * its own number of requests only, `addressWait`).
   */
  async guard(realm: Realm, ownProof = false): Promise<Response | null> {
    if (!sameOriginPost(this.request, this.runtime)) return csrfFailed(this.requestId);
    const wait = await addressWait(this.request, this.runtime, realm, this.hash, ownProof);
    if (wait === 0) return null;
    return this.reply(realm, { status: 429, code: "too_many_attempts", retryAfterS: wait });
  }

  step(realm: Realm, status: SignInStep["status"]): SignInStep | null {
    const value = this.cookies.get(stepCookieName(realm, this.secure));
    const step = this.runtime.steps.openStep(value, realm);
    return step?.status === status ? step : null;
  }

  link() {
    return this.runtime.steps.openLink(this.cookies.get(stepCookieName("link", this.secure)));
  }

  stepCookie(step: SignInStep): string {
    return serializeCookie(
      stepCookieName(step.realm, this.secure),
      this.runtime.steps.sealStep(step),
      { secure: this.secure, maxAge: STEP_TTL_SECONDS },
    );
  }

  clear(which: Realm | "link"): string {
    return clearCookie(stepCookieName(which, this.secure), this.secure);
  }

  /** The refusal: JSON for our pages, back to the form's page for a plain HTML post. */
  reply(
    realm: Realm,
    refusal: Refusal,
    cookies: string[] = [],
    page = signInPath(realm),
    next = "",
  ) {
    if (!isForm(this.request)) return refusalResponse(this.requestId, refusal, cookies);
    const params = new URLSearchParams({ error: refusal.code });
    if (refusal.retryAfterS) params.set("retry", String(retryMinutes(refusal.retryAfterS)));
    if (next && next !== DEFAULT_NEXT[realm]) params.set("next", next);
    return seeOther(this.runtime, `${page}?${params.toString()}`, cookies);
  }

  /** This address waits, and the API does not know the person here (FR-ACC-076). */
  mustWait(realm: Realm, retryAfterS: number, next: string): Response {
    logEvent("auth_rate_limited", {
      kind: realm,
      ip_hash: this.hash,
      retry_after_s: retryAfterS,
      request_id: this.requestId,
    });
    const refusal = { status: 429, code: "too_many_attempts", retryAfterS };
    return this.reply(realm, refusal, [], signInPath(realm), next);
  }

  /** An API refusal: logged without personal data, and counted when it was a guess. */
  async refuse(
    realm: Realm,
    error: unknown,
    { page, next, impossible }: { page?: string; next?: string; impossible?: string } = {},
  ): Promise<Response> {
    const refusal = refusalOf(error, impossible);
    let delay = 0;
    if (GUESSES.has(refusal.code)) delay = await this.runtime.authLimiter.fail(this.hash);
    if (refusal.code !== "password_not_allowed") {
      logEvent("signin_failed", {
        kind: realm,
        code: refusal.code,
        ip_hash: this.hash,
        retry_after_s: Math.max(delay, refusal.retryAfterS ?? 0),
        request_id: this.requestId,
      });
    }
    const dead = refusal.code === "signin_expired";
    return this.reply(
      realm,
      refusal,
      dead ? [this.clear(realm)] : [],
      dead ? signInPath(realm) : page,
      next,
    );
  }

  expired(realm: Realm): Response {
    const refusal = { status: 401, code: "signin_expired" };
    return this.reply(realm, refusal, [this.clear(realm)]);
  }

  go(next: string, cookies: string[], extra: Body = {}): Response {
    if (isForm(this.request)) return seeOther(this.runtime, next, cookies);
    return jsonResponse({ ...extra, next }, { cookies, requestId: this.requestId });
  }

  /** The API accepted this step: the next page, or a session. */
  async advance(realm: Realm, result: SignInResult, next: string) {
    if (result.status !== "signed_in") {
      const step = { realm, status: result.status, ticket: result.ticket, next };
      return { next: stepPath(realm, result.status), cookies: [this.stepCookie(step)] };
    }
    const signedIn = await startSession(this.request, this.runtime, realm, result.tokens, next);
    if (!signedIn) {
      // A privileged role without two-step gets no session at all (FR-IAM-002).
      throw new AuthApiError(403, "mfa_required", 0, []);
    }
    await this.runtime.authLimiter.clear(this.hash);
    logEvent("signin_completed", { kind: realm }, "info");
    return { next: signedIn.next, cookies: [signedIn.cookie, this.clear(realm)] };
  }
}

/**
 * Tokens from the API → a server-side session with a new id (session fixation defence). Staff
 * then accept invitations and get their school (ADR-0019, FR-IAM-013). null: no session, because
 * the person's role needs two-step sign-in and this sign-in was not.
 */
async function startSession(
  request: Request,
  runtime: AuthRuntime,
  realm: Realm,
  tokens: SignInTokens,
  wanted: string,
): Promise<{ next: string; cookie: string } | null> {
  const { store, config } = runtime;
  const secure = config.secureCookies;
  if (realm === "operator" && !tokens.mfa) return null;
  const previous = await readSession(request, runtime, realm, { touch: false });
  if (previous) {
    await revokeTokens(runtime, previous.session);
    await store.revoke(previous.session.id);
  }
  const { cookieValue, session } = await store.create({
    kind: realm,
    subject: tokens.subject,
    issuer: sessionIssuer(realm),
    ...fromTokens(tokens),
    device: deviceLabel(request.headers.get("user-agent")),
  });
  let next = wanted;
  if (realm === "staff") {
    const requestId = requestIdFrom(request.headers);
    const outcome = await afterStaffSignIn(runtime, session, tokens.access_token, requestId);
    if (outcome.kind === "mfa_required") {
      await revokeTokens(runtime, session);
      await store.revoke(session.id);
      return null;
    }
    // No locale in any URL (ADR-0036 note): the page's language comes from the cookie.
    if (outcome.kind === "choose") next = `/choose-school?next=${encodeURIComponent(next)}`;
    else if (outcome.kind === "none") next = "/no-access";
  }
  return {
    next,
    cookie: serializeCookie(sessionCookieName(realm, secure), cookieValue, { secure }),
  };
}

/** Groups a person's sessions in the store; the API's own issuer stays inside the tokens. */
function sessionIssuer(realm: Realm): string {
  return `schoolos:${realm}`;
}

function fromTokens(tokens: SignInTokens) {
  return {
    displayName: tokens.display_name?.trim().slice(0, 120) || null,
    authTime: tokens.auth_time ? Math.floor(tokens.auth_time / 1000) : null,
    mfa: tokens.mfa,
    tokens: {
      accessToken: tokens.access_token,
      refreshToken: tokens.refresh_token,
    },
    accessExpiresAt: tokens.access_expires_at,
  };
}

/** POST /bff/auth/sign-in {realm, identifier, password, next} */
export async function handleSignIn(request: Request, runtime: AuthRuntime) {
  const attempt = new Attempt(request, runtime);
  const body = await readBody(request);
  const realm = realmOf(body.realm);
  if (kindDisabled(runtime, realm)) return platformDisabled(attempt.requestId);
  // The API decides who passes while the address waits (FR-ACC-076): it knows who was here before.
  const stopped = await attempt.guard(realm, true);
  if (stopped) return stopped;
  const addressWaitS = await runtime.authLimiter.failureWait(attempt.hash);
  const next = safeNext(text(body, "next", 2048), realm);
  try {
    const identifier = text(body, "identifier", 254).trim();
    const password = text(body, "password");
    // An empty field never reaches the API, and is answered like any other wrong pair.
    if (!identifier || !password) {
      if (addressWaitS > 0) return attempt.mustWait(realm, addressWaitS, next);
      throw new AuthApiError(401, "invalid_credentials", 0, []);
    }
    const result = await runtime.authApi.signIn(request, realm, identifier, password, addressWaitS);
    const done = await attempt.advance(realm, result, next);
    return attempt.go(done.next, done.cookies);
  } catch (error) {
    if (addressWaitS > 0 && error instanceof AuthApiError && error.status === 429) {
      return attempt.mustWait(realm, Math.max(addressWaitS, error.retryAfterS), next);
    }
    return attempt.refuse(realm, error, { next, impossible: "invalid_credentials" });
  }
}

/** Run one step that carries a ticket, from the sealed cookie of its realm. */
async function ticketStep(
  request: Request,
  runtime: AuthRuntime,
  status: SignInStep["status"],
  work: (attempt: Attempt, step: SignInStep, body: Body) => Promise<Response>,
): Promise<Response> {
  const attempt = new Attempt(request, runtime);
  const body = await readBody(request);
  const realm = realmOf(body.realm);
  if (kindDisabled(runtime, realm)) return platformDisabled(attempt.requestId);
  const step = attempt.step(realm, status);
  const stopped = await attempt.guard(realm, step !== null);
  if (stopped) return stopped;
  if (!step) return attempt.expired(realm);
  try {
    return await work(attempt, step, body);
  } catch (error) {
    const impossible =
      status === "password_change_required" ? "password_not_allowed" : "invalid_code";
    return attempt.refuse(realm, error, { page: stepPath(realm, status), impossible });
  }
}

/** What people type or paste as a code: "123 456", or a recovery code with its dashes. */
export function cleanCode(value: string): string {
  return value.replace(/\s+/g, "");
}

/** POST /bff/auth/mfa {realm, code}: six digits from the app, or a recovery code. */
export function handleMfa(request: Request, runtime: AuthRuntime) {
  return ticketStep(request, runtime, "mfa_required", async (attempt, step, body) => {
    const code = cleanCode(text(body, "code", 40));
    if (!code) throw new AuthApiError(401, "invalid_code", 0, []);
    const result = await runtime.authApi.mfa(request, step.ticket, code);
    const done = await attempt.advance(step.realm, result, step.next);
    return attempt.go(done.next, done.cookies);
  });
}

/** POST /bff/auth/mfa/setup {realm}: the QR and the key to type. A new pair on every call. */
export function handleMfaSetup(request: Request, runtime: AuthRuntime) {
  return ticketStep(request, runtime, "mfa_setup_required", async (attempt, step) => {
    const { secret, qr_svg, otpauth_uri } = await runtime.authApi.mfaSetup(request, step.ticket);
    return jsonResponse({ secret, qr_svg, otpauth_uri }, { requestId: attempt.requestId });
  });
}

/**
 * POST /bff/auth/mfa/setup/confirm {realm, code}: two-step is on. The recovery codes are in this
 * answer only, so they are shown even in the unlikely case that the session cannot start.
 */
export function handleMfaSetupConfirm(request: Request, runtime: AuthRuntime) {
  return ticketStep(request, runtime, "mfa_setup_required", async (attempt, step, body) => {
    const code = cleanCode(text(body, "code", 40));
    if (!code) throw new AuthApiError(401, "invalid_code", 0, []);
    const confirmed = await runtime.authApi.mfaSetupConfirm(request, step.ticket, code);
    const done = await attempt
      .advance(step.realm, confirmed.next, step.next)
      .catch(() => ({ next: signInPath(step.realm), cookies: [attempt.clear(step.realm)] }));
    return attempt.go(done.next, done.cookies, { recovery_codes: confirmed.recovery_codes });
  });
}

/** POST /bff/auth/password/first {realm, new_password}: replaces a one-time password. */
export function handleFirstPassword(request: Request, runtime: AuthRuntime) {
  return ticketStep(request, runtime, "password_change_required", async (attempt, step, body) => {
    const result = await runtime.authApi.firstPassword(
      request,
      step.ticket,
      text(body, "new_password"),
    );
    const done = await attempt.advance(step.realm, result, step.next);
    return attempt.go(done.next, done.cookies);
  });
}

/** POST /bff/auth/password/forgot {realm, identifier}: always the same answer. */
export async function handleForgotPassword(request: Request, runtime: AuthRuntime) {
  const attempt = new Attempt(request, runtime);
  const body = await readBody(request);
  const realm = realmOf(body.realm);
  if (kindDisabled(runtime, realm)) return platformDisabled(attempt.requestId);
  const stopped = await attempt.guard(realm);
  if (stopped) return stopped;
  const identifier = text(body, "identifier", 254).trim();
  let email = true;
  try {
    if (identifier) email = await runtime.authApi.forgotPassword(request, realm, identifier);
  } catch (error) {
    // Only "wait" and "not available" may differ; anything else says nothing about the name.
    const refusal = refusalOf(error);
    const says =
      refusal.code === "too_many_attempts" || ["signin_unavailable", "busy"].includes(refusal.code);
    const impossible = error instanceof AuthApiError && error.status === 422;
    if (says && !impossible) return attempt.reply(realm, refusal);
  }
  // `email: false`: this SchoolOS sends no e-mail at all, so the page promises none.
  return jsonResponse({ sent: true, email }, { status: 202, requestId: attempt.requestId });
}

/**
 * POST /bff/auth/links/inspect {token?}: the page sends the token from its address once; it then
 * lives in the sealed cookie, so the address can be cleaned and the page reloaded (FR-ACC-038).
 */
export async function handleLinkInspect(request: Request, runtime: AuthRuntime) {
  const attempt = new Attempt(request, runtime);
  const body = await readBody(request);
  const stopped = await attempt.guard("staff");
  if (stopped) return stopped;
  const secure = runtime.config.secureCookies;
  // A token from the address (even a nonsense one) is the link meant; without one, the cookie's.
  const token = "token" in body ? text(body, "token", 100) : attempt.link()?.token;
  if (!token) return refusalResponse(attempt.requestId, { status: 404, code: "link_invalid" });
  try {
    const info = await runtime.authApi.inspectLink(request, token);
    if (kindDisabled(runtime, info.realm)) return platformDisabled(attempt.requestId);
    const signInName = info.sign_in_name ?? null;
    const sealed = runtime.steps.sealLink({
      realm: info.realm,
      purpose: info.purpose,
      token,
      signInName,
    });
    return jsonResponse(
      { purpose: info.purpose, realm: info.realm, sign_in_name: signInName },
      {
        requestId: attempt.requestId,
        cookies: [
          serializeCookie(stepCookieName("link", secure), sealed, {
            secure,
            maxAge: STEP_TTL_SECONDS,
          }),
        ],
      },
    );
  } catch (error) {
    const impossible = "link_invalid";
    const response = await attempt.refuse("staff", error, { impossible });
    if (refusalOf(error, impossible).code === impossible) {
      response.headers.append("Set-Cookie", attempt.clear("link"));
    }
    return response;
  }
}

/** POST /bff/auth/links/redeem {new_password?}: the link from the cookie, used once. */
export async function handleLinkRedeem(request: Request, runtime: AuthRuntime) {
  const attempt = new Attempt(request, runtime);
  const body = await readBody(request);
  const link = attempt.link();
  const realm = link?.realm ?? "staff";
  const stopped = await attempt.guard(realm);
  if (stopped) return stopped;
  if (!link) return refusalResponse(attempt.requestId, { status: 404, code: "link_invalid" });
  if (kindDisabled(runtime, realm)) return platformDisabled(attempt.requestId);
  try {
    const password = link.purpose === "verify_email" ? null : text(body, "new_password");
    const result = await runtime.authApi.redeemLink(request, link.token, password);
    const used = attempt.clear("link");
    if (result.status === "email_verified") {
      const info = { cookies: [used], requestId: attempt.requestId };
      return jsonResponse({ email_verified: true, next: signInPath(realm) }, info);
    }
    const done = await attempt.advance(realm, result, DEFAULT_NEXT[realm]);
    return attempt.go(done.next, [...done.cookies, used]);
  } catch (error) {
    return attempt.refuse(realm, error, { impossible: "password_not_allowed" });
  }
}

/** The session as it goes on after a step-up: everything but its id and its tokens. */
function carriedOver(session: Session) {
  return {
    familyId: session.familyId,
    // The absolute limit counts from the sign-in, not from the last "confirm it's you".
    createdAt: session.createdAt,
    handle: session.handle,
    csrfToken: session.csrfToken,
    activeTenantId: session.activeTenantId,
    loginEventPending: session.loginEventPending,
    device: session.device,
    // The school's idle timeout stays with the session (FR-IAM-003).
    idleTimeoutMs: session.idleTimeoutMs,
  };
}

/**
 * POST /bff/auth/step-up and /bff/auth/platform/step-up {password, code?} (session + CSRF): the
 * person at the keyboard is still the one who signed in (SEC-005, FR-ACC-036). Never signs in
 * anyone else: the API checks the password of the account in the session's own token.
 */
export async function handleStepUp(request: Request, runtime: AuthRuntime, kind: SessionKind) {
  const requestId = requestIdFrom(request.headers);
  if (kind === "support" || kindDisabled(runtime, kind)) return platformDisabled(requestId);
  const current = await readSession(request, runtime, kind, { touch: true });
  if (!current) {
    return problem(requestId, 401, "unauthenticated", "Sign in to continue", {
      detail: "Your session has ended. Sign in again.",
    });
  }
  const { session } = current;
  if (!csrfOk(request, session, runtime)) return csrfFailed(requestId);
  const { config, store, authLimiter } = runtime;
  const hash = clientHash(request, runtime);
  const account = accountHash(config.serviceTokenKey, session.issuer, session.subject);
  const accountWait = await authLimiter.checkAccount(account);
  if (accountWait > 0) {
    logEvent("auth_account_locked", {
      kind,
      account_hash: account,
      ip_hash: hash,
      retry_after_s: accountWait,
      request_id: requestId,
    });
  }
  const wait = accountWait || (await addressWait(request, runtime, kind, hash, true));
  if (wait > 0) {
    return refusalResponse(requestId, {
      status: 429,
      code: "too_many_attempts",
      retryAfterS: wait,
    });
  }
  const body = await readBody(request);
  try {
    const fresh = await runtime.refresher.ensureFresh(session);
    const stored = await store.tokens(fresh.id);
    if (!stored) throw new SessionEndedError("session_gone");
    const tokens = await runtime.authApi.stepUp(
      request,
      stored.tokens.accessToken,
      text(body, "password"),
      cleanCode(text(body, "code", 40)) || null,
    );
    if (tokens.subject !== session.subject) throw new SessionEndedError("subject_changed");
    // A new session id after every step-up (session fixation defence). The old one ends only
    // once the new one exists: the page's other requests carry the new cookie from now on.
    const { cookieValue } = await store.create({
      kind,
      subject: session.subject,
      issuer: session.issuer,
      ...fromTokens(tokens),
      displayName: session.displayName,
      ...carriedOver(session),
    });
    await store.revoke(session.id);
    await authLimiter.clear(hash);
    await authLimiter.clearAccount(account);
    logEvent("step_up_completed", { kind }, "info");
    const secure = config.secureCookies;
    return jsonResponse(
      { confirmed: true },
      {
        requestId,
        cookies: [serializeCookie(sessionCookieName(kind, secure), cookieValue, { secure })],
      },
    );
  } catch (error) {
    const apiEnded =
      error instanceof AuthApiError && error.status === 401 && !GUESSES.has(error.code);
    if (error instanceof SessionEndedError || apiEnded) {
      await store.revoke(session.id);
      return problem(requestId, 401, "unauthenticated", "Sign in to continue", {
        detail: "Your session has ended. Sign in again.",
      });
    }
    const refusal = refusalOf(error, body.code ? "invalid_code" : "invalid_credentials");
    if (refusal.code === "code_required") return refusalResponse(requestId, refusal);
    const guessed = GUESSES.has(refusal.code);
    const delay = guessed
      ? Math.max(await authLimiter.fail(hash), await authLimiter.failAccount(account))
      : 0;
    logEvent("step_up_failed", {
      kind,
      code: refusal.code,
      ip_hash: hash,
      account_hash: account,
      retry_after_s: Math.max(delay, refusal.retryAfterS ?? 0),
      request_id: requestId,
    });
    // 422, not 401: the session is fine, the password or code typed was not.
    return refusalResponse(
      requestId,
      guessed ? { ...refusal, status: 422, field: "password" } : refusal,
    );
  }
}
