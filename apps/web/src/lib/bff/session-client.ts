/**
 * Browser side of the BFF session (docs/07 §5.2). The browser only ever sees non-secret
 * facts: signed in or not, display name, CSRF token and idle expiry. Nothing here is
 * stored in localStorage/sessionStorage; the CSRF token lives in memory only. Sign-out also
 * clears the unsent drafts other screens keep on the device (`lib/device-drafts`, FT-11).
 */

import { clearDeviceDrafts } from "@/lib/device-drafts";

/** `support`: a SchoolOS operator using an approved break-glass grant (ADR-0023). */
export type SessionKind = "staff" | "operator" | "support";

export type SessionInfo =
  | {
      authenticated: true;
      kind: SessionKind;
      /** Opaque, and the same for one person: who, without saying who. */
      person: string;
      display_name: string | null;
      active_tenant_id: string | null;
      mfa: boolean;
      csrf_token: string;
      idle_timeout_ms: number;
      idle_expires_at: string;
      absolute_expires_at: string;
      expires_in_ms: number;
    }
  | { authenticated: false; kind: SessionKind };

export type Navigate = (url: string) => void;

export const defaultNavigate: Navigate = (url) => {
  window.location.assign(url);
};

/** Fired after every successful BFF call: the server slid the idle timeout. */
export const ACTIVITY_EVENT = "sos:session-activity";

export function reportActivity(kind: SessionKind): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(ACTIVITY_EVENT, { detail: { kind } }));
}

/**
 * A session request that failed: `status` is the HTTP status, or null when nothing came back
 * (offline, DNS, connection reset). Only 401 means the session is gone (FR-UX-NAV-005, F13):
 * offline and 5xx are passing trouble, and the idle timer keeps the session and tries again.
 */
export class SessionRequestError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
  ) {
    super(message);
    this.name = "SessionRequestError";
  }
}

/** Whether a failed session request proves the session ended (401), not a connection problem. */
export function sessionEnded(error: unknown): boolean {
  return error instanceof SessionRequestError && error.status === 401;
}

/** fetch that turns a network failure into SessionRequestError(status null). */
async function sessionFetch(what: string, url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init);
  } catch {
    throw new SessionRequestError(`${what} unreachable`, null);
  }
}

const cache = new Map<SessionKind, Promise<SessionInfo>>();

/**
 * Whose page this is: the person and school of the first session facts this page load read. The
 * cookie is shared by every tab, so on an office PC another person (or the same one, in another
 * school) can be signed in by the time this page sends something (FR-ACC-048).
 */
const pageOf = new Map<SessionKind, { person: string; tenant: string | null }>();

const personOf = (info: SessionInfo & { authenticated: true }) => `${info.kind}:${info.person}`;

export type PageSession = "mine" | "other_school" | "someone_else" | "ended";

export function pageSession(kind: SessionKind, info: SessionInfo): PageSession {
  if (!info.authenticated) return "ended";
  const page = pageOf.get(kind);
  if (!page) return "mine";
  if (page.person !== personOf(info)) return "someone_else";
  return page.tenant === info.active_tenant_id ? "mine" : "other_school";
}

/** This page was made for another person or school: what is typed on it is not sent for this one. */
export class NotThisPageError extends Error {
  constructor(readonly now: "other_school" | "someone_else") {
    super(`the page belongs to another session: ${now}`);
    this.name = "NotThisPageError";
  }
}

/** Where a page goes when it finds somebody else signed in: their own home, loaded afresh. */
export function homeOf(kind: SessionKind): string {
  return kind === "operator" ? "/platform" : "/";
}

/** Fired before a page goes because its session is over: nothing on it may ask to stay. */
export const SESSION_OVER_EVENT = "sos:session-over";

/**
 * Leave a page whose session is over. "Leave site? Changes may not be saved" must not hold it back:
 * the changes can't be saved any more, and one-time passwords or marks would stay on the screen of a
 * shared PC behind that question (FR-ACC-049).
 */
export function leaveSession(url: string, navigate: Navigate = defaultNavigate): void {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(SESSION_OVER_EVENT));
  navigate(url);
}

/**
 * True from "Lock now" until the page is gone. Requests that were still under way then answer 401;
 * they must not take the page to sign-in instead of "You are signed out" (FR-ACC-049).
 */
let signingOut = false;
export function isSigningOut(): boolean {
  return signingOut;
}

async function whileSigningOut(work: () => Promise<void>): Promise<void> {
  signingOut = true;
  try {
    await work();
  } catch (error) {
    signingOut = false;
    throw error;
  }
}

/** One channel per page: a page never gets its own message back. */
let channel: BroadcastChannel | null | undefined;
function tabs(): BroadcastChannel | null {
  channel ??= typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel("sos-session");
  return channel;
}

/** Tell the other tabs of this browser that the session changed. The message itself says nothing. */
export function announceSessionChange(): void {
  tabs()?.postMessage("changed");
}

/** `check` runs when another tab signed in or out, and when this page is shown again. */
export function onSessionDoubt(check: () => void): () => void {
  const visible = () => {
    if (document.visibilityState === "visible") check();
  };
  // Back to a page the browser had kept as it was.
  const shown = (event: PageTransitionEvent) => {
    if (!event.persisted) return;
    signingOut = false;
    check();
  };
  const other = tabs();
  other?.addEventListener("message", check);
  document.addEventListener("visibilitychange", visible);
  window.addEventListener("pageshow", shown);
  return () => {
    other?.removeEventListener("message", check);
    document.removeEventListener("visibilitychange", visible);
    window.removeEventListener("pageshow", shown);
  };
}

function sessionUrl(kind: SessionKind): string {
  return `/bff/auth/session?kind=${kind}`;
}

/** Session facts, fetched once per page load (pass `fresh` to re-read). */
export function loadSessionInfo(kind: SessionKind, options: { fresh?: boolean } = {}) {
  let pending = options.fresh ? undefined : cache.get(kind);
  if (!pending) {
    pending = sessionFetch("session info", sessionUrl(kind), {
      credentials: "same-origin",
      cache: "no-store",
      headers: { accept: "application/json" },
    }).then(async (response) => {
      if (!response.ok) {
        throw new SessionRequestError(`session info ${response.status}`, response.status);
      }
      const info = (await response.json()) as SessionInfo;
      if (info.authenticated && !pageOf.has(kind)) {
        pageOf.set(kind, { person: personOf(info), tenant: info.active_tenant_id });
      }
      return info;
    });
    pending.catch(() => cache.delete(kind));
    cache.set(kind, pending);
  }
  return pending;
}

/** Fired with fresh session facts (e.g. a new idle timeout after a settings change). */
export const SESSION_INFO_EVENT = "sos:session-info";

/**
 * Re-read the session facts and tell the idle warning (FR-TEN-012): after the school's idle
 * timeout changed and GET /me applied it server-side, the warning times the new value
 * without a reload. The server keeps enforcing the timeout on every request either way.
 */
export async function refreshSessionInfo(kind: SessionKind): Promise<SessionInfo> {
  const info = await loadSessionInfo(kind, { fresh: true });
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(SESSION_INFO_EVENT, { detail: { kind, info } }));
  }
  return info;
}

/**
 * Read the session facts again next time. The page still belongs to whoever it was made for;
 * without a kind (tests only) everything is as after a new page load.
 */
export function forgetSessionInfo(kind?: SessionKind): void {
  if (kind) cache.delete(kind);
  else {
    cache.clear();
    pageOf.clear();
    signingOut = false;
  }
}

/**
 * The CSRF token for something this page sends. Throws `NotThisPageError` when the session is not
 * the one the page was made for: the cookie would carry it out in somebody else's name.
 */
export async function csrfToken(kind: SessionKind): Promise<string | null> {
  const info = await loadSessionInfo(kind);
  if (!info.authenticated) return null;
  const now = pageSession(kind, info);
  if (now === "other_school" || now === "someone_else") throw new NotThisPageError(now);
  return info.csrf_token;
}

/** For ending, keeping or moving the session: always about the session as it is now. */
async function currentToken(kind: SessionKind): Promise<string | null> {
  const info = await loadSessionInfo(kind).catch(() => null);
  return info?.authenticated ? info.csrf_token : null;
}

/**
 * A state-changing BFF auth call (CSRF). The cached token can belong to an older session: after
 * another tab signed in again, the shared cookie names a new session with a new token, and the
 * BFF answers 403 csrf_failed. Re-read the token once and send again, so "Lock now", the idle
 * sign-out and "Stay signed in" still work in this tab (docs/07 §5.2).
 */
async function sendWithCsrf(
  kind: SessionKind,
  send: (token: string | null) => Promise<Response>,
): Promise<Response> {
  const response = await send(await currentToken(kind));
  if (response.status !== 403) return response;
  const code = (
    (await response
      .clone()
      .json()
      .catch(() => ({}))) as { code?: string }
  ).code;
  if (code !== "csrf_failed") return response;
  forgetSessionInfo(kind);
  return send(await currentToken(kind));
}

export function loginUrl(kind: SessionKind, next: string): string {
  // A support session starts again only from the admin panel (it needs the approved request).
  if (kind === "support") return "/signed-out?kind=support";
  const path = kind === "operator" ? "/bff/auth/platform/login" : "/bff/auth/login";
  return `${path}?next=${encodeURIComponent(next)}`;
}

export function currentPath(): string {
  if (typeof window === "undefined") return "/";
  return `${window.location.pathname}${window.location.search}`;
}

/** "Stay signed in": slide the idle timeout now. */
export async function keepAlive(kind: SessionKind): Promise<SessionInfo> {
  const response = await sendWithCsrf(kind, (token) =>
    sessionFetch("keep alive", sessionUrl(kind), {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: { accept: "application/json", ...(token ? { "x-csrf-token": token } : {}) },
    }),
  );
  if (!response.ok) {
    throw new SessionRequestError(`keep alive ${response.status}`, response.status);
  }
  const info = (await response.json()) as SessionInfo;
  cache.set(kind, Promise.resolve(info));
  return info;
}

/**
 * Make `tenantId` the active school of this staff session (POST /bff/auth/active-tenant,
 * CSRF). The BFF checks it with the API first. Resolves to null on success, otherwise
 * to the problem code (`tenant_not_available`, `csrf_failed`, …).
 */
export async function chooseSchool(tenantId: string): Promise<string | null> {
  const send = async () => {
    const token = await currentToken("staff");
    return fetch("/bff/auth/active-tenant", {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        accept: "application/json",
        "content-type": "application/json",
        ...(token ? { "x-csrf-token": token } : {}),
      },
      body: JSON.stringify({ tenant_id: tenantId }),
    });
  };
  let response = await send();
  if (response.status === 403) {
    const code = (
      (await response
        .clone()
        .json()
        .catch(() => ({}))) as { code?: string }
    ).code;
    if (code === "csrf_failed") {
      forgetSessionInfo("staff");
      response = await send();
    }
  }
  if (response.ok) {
    forgetSessionInfo("staff");
    pageOf.delete("staff");
    announceSessionChange();
    // ADR-0078 (FR-ATT-082): another school is another session; no draft of this one stays.
    clearDeviceDrafts();
    return null;
  }
  const problem = (await response.json().catch(() => ({}))) as { code?: string };
  return problem.code ?? `http_${response.status}`;
}

async function leaveSignedOut(kind: SessionKind, response: Response, navigate: Navigate) {
  const { redirect_to: redirectTo } = (await response.json()) as { redirect_to: string };
  forgetSessionInfo(kind);
  // FT-11 (FR-ATT-032): unsent attendance kept on this device goes with the session.
  clearDeviceDrafts();
  announceSessionChange();
  leaveSession(redirectTo, navigate);
}

/**
 * Sign out on the server (the session and its tokens end), then leave the page. Used by "Lock now" and the idle timeout.
 */
export function signOut(kind: SessionKind, navigate: Navigate = defaultNavigate) {
  return whileSigningOut(async () => {
    const response = await sendWithCsrf(kind, (token) =>
      fetch(`/bff/auth/logout?kind=${kind}`, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { accept: "application/json", ...(token ? { "x-csrf-token": token } : {}) },
      }),
    );
    if (!response.ok) throw new Error(`sign out ${response.status}`);
    await leaveSignedOut(kind, response, navigate);
  });
}

/**
 * "Sign out everywhere" (audit 2026-10-05 hardening): ends every session of this person and
 * kind, then leaves the page like Sign out.
 */
export function signOutEverywhere(kind: SessionKind, navigate: Navigate = defaultNavigate) {
  return whileSigningOut(async () => {
    const response = await sendWithCsrf(kind, (token) =>
      fetch(`/bff/auth/sessions?kind=${kind}&all=1`, {
        method: "DELETE",
        credentials: "same-origin",
        cache: "no-store",
        headers: { accept: "application/json", ...(token ? { "x-csrf-token": token } : {}) },
      }),
    );
    if (!response.ok) throw new Error(`sign out everywhere ${response.status}`);
    await leaveSignedOut(kind, response, navigate);
  });
}
