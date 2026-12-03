import {
  createApiClient,
  type ApiClient,
  type FetchLike,
  type Problem,
} from "@schoolos/api-client";
import {
  csrfToken,
  currentPath,
  defaultNavigate,
  forgetSessionInfo,
  homeOf,
  isSigningOut,
  leaveSession,
  loadSessionInfo,
  loginUrl,
  NotThisPageError,
  pageSession,
  reportActivity,
  type Navigate,
  type SessionKind,
} from "./session-client";
import { StepUpCancelledError, stepUpHandler } from "./step-up";

/**
 * Typed browser client for the BFF (`/bff/api/v1/*`) built on @schoolos/api-client.
 *
 * - Adds X-CSRF-Token on state-changing requests (token from /bff/auth/session, memory only).
 * - Sends the UI language as Accept-Language.
 * - Another person is signed in by now (another tab, the same browser): nothing is sent, and the
 *   page goes to their home. The same person in another school: the BFF's own refusal stands,
 *   "reload the page" (FR-ACC-048).
 * - 401: the session has ended → go to sign-in and come back here afterwards. First the session is
 *   asked again: "Confirm it's you" gives it a new id, and a request that was on its way with the
 *   old one is refused although the person is signed in. It is sent once more; leaving would lose
 *   what they typed (FR-QA5-013).
 * - 428 step_up_required → the page's step-up handler (StepUpHost) confirms the user in a
 *   dialog on the page and the request is sent once more (FR-ACC-036). If the API still asks, the
 *   action needs two-step sign-in, which this account does not have: the screen says so
 *   (`two_step_needed`). Without a handler, go to the problem's `step_up_url` (the whole page).
 * - 403 tenant_suspended → tell the page (TENANT_SUSPENDED_EVENT) so the suspended-school
 *   banner can explain it, whatever screen made the call (BR-08).
 * - Passive calls (PASSIVE_HEADER, e.g. the notification bell's polling) do not count as
 *   activity: the BFF does not slide the idle timeout, and a 401 or 428 does not leave the page.
 */

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

/**
 * Request header for background polls. The BFF then reads the session without sliding the
 * idle timeout (an unattended office PC still locks after 15 minutes), and this client neither
 * reports activity nor navigates to sign-in on 401. GET only.
 */
export const PASSIVE_HEADER = "x-sos-passive";

/** Window event fired when the API answers 403 tenant_suspended (BR-08, FR-PLT-004). */
export const TENANT_SUSPENDED_EVENT = "sos:tenant-suspended";

function reportTenantSuspended(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(TENANT_SUSPENDED_EVENT));
}

/** Thrown while the page navigates away to sign in or step up. */
export class AuthRedirectError extends Error {
  constructor(readonly target: string) {
    super("redirecting to sign-in");
    this.name = "AuthRedirectError";
  }
}

export interface BffFetchOptions {
  kind: SessionKind;
  locale: string;
  navigate?: Navigate;
  fetchImpl?: (request: Request) => Promise<Response>;
}

type BffProblem = Partial<Problem> & { step_up_url?: string; login_url?: string };

async function readProblem(response: Response): Promise<BffProblem> {
  try {
    return (await response.clone().json()) as BffProblem;
  } catch {
    return {};
  }
}

/**
 * The BFF's own step-up routes only: staff, operator and SchoolOS support
 * (`/bff/auth/support/step-up`, ADR-0023), whose session the school console also serves.
 */
function safeStepUpUrl(value: unknown): string | null {
  return typeof value === "string" &&
    /^\/bff\/auth\/(platform\/|support\/)?step-up(\?|$)/.test(value)
    ? value
    : null;
}

/** Asking the same person for the same password again would never end (FR-IAM-036). */
function twoStepNeeded(): Response {
  return Response.json(
    { status: 403, code: "two_step_needed", title: "Two-step sign-in is needed" },
    { status: 403, headers: { "content-type": "application/problem+json" } },
  );
}

/** Whether the cookie still names this page's own session; nothing is kept from before. */
async function stillSignedIn(kind: SessionKind): Promise<boolean> {
  if (isSigningOut()) return false;
  forgetSessionInfo(kind);
  try {
    const info = await loadSessionInfo(kind);
    return info.authenticated && pageSession(kind, info) === "mine";
  } catch {
    return false;
  }
}

/** Where the BFF sends a SchoolOS support session that has ended (ADR-0023). */
const SUPPORT_SIGNED_OUT = "/signed-out?kind=support";

export function createBffFetch(options: BffFetchOptions): FetchLike {
  const navigate = options.navigate ?? defaultNavigate;
  const send = options.fetchImpl ?? ((request: Request) => fetch(request));

  return async (input) => {
    const headers = new Headers(input.headers);
    headers.set("accept-language", options.locale);
    const unsafe = UNSAFE.has(input.method.toUpperCase());
    const passive = !unsafe && headers.get(PASSIVE_HEADER) === "1";
    /** The token of this page's own session; null when it can't be read or is another school's. */
    const ownToken = async (): Promise<string | null> => {
      try {
        return await csrfToken(options.kind);
      } catch (error) {
        if (!(error instanceof NotThisPageError) || error.now !== "someone_else") return null;
        const target = homeOf(options.kind);
        leaveSession(target, navigate);
        throw new AuthRedirectError(target);
      }
    };
    if (unsafe) {
      const token = await ownToken();
      if (token) headers.set("x-csrf-token", token);
    }
    // Keep a copy of the body for the retries below (constructing a Request consumes it).
    const spare = input.clone();
    const again = async (): Promise<Response> => {
      const retry = new Request(spare.clone(), { headers, credentials: "same-origin" });
      if (unsafe) {
        const token = await ownToken();
        if (token) retry.headers.set("x-csrf-token", token);
        else retry.headers.delete("x-csrf-token");
      }
      return send(retry);
    };
    let response = await send(new Request(input, { headers, credentials: "same-origin" }));

    if (response.status === 401 && !passive && (await stillSignedIn(options.kind))) {
      response = await again();
    }

    if (response.status === 403 && unsafe && (await readProblem(response)).code === "csrf_failed") {
      // The token may be stale (new session after step-up): re-read it once and retry.
      forgetSessionInfo(options.kind);
      response = await again();
    }

    if (response.status === 428 && !passive) {
      const problem = await readProblem(response);
      const target =
        safeStepUpUrl(problem.step_up_url) ??
        `${options.kind === "operator" ? "/bff/auth/platform/step-up" : "/bff/auth/step-up"}?next=${encodeURIComponent(currentPath())}`;
      const handler = stepUpHandler(options.kind);
      if (handler) {
        // Confirm it's you, then send the same request once more. The form on this page (and
        // whatever was typed) stays as it is.
        if (!(await handler(target))) throw new StepUpCancelledError();
        forgetSessionInfo(options.kind);
        response = await again();
        if (response.status === 428) return twoStepNeeded();
      } else {
        navigate(target);
        throw new AuthRedirectError(target);
      }
    }

    if (response.status === 403 && (await readProblem(response)).code === "tenant_suspended") {
      reportTenantSuspended();
    }
    if (response.status === 401) {
      forgetSessionInfo(options.kind);
      // A background poll never takes the user away: the idle-timeout dialog handles that.
      if (passive) return response;
      // The school console also serves a SchoolOS support session (client kind "staff"). It
      // starts again only from the admin panel, so it never goes to the staff sign-in.
      const support = (await readProblem(response)).login_url === SUPPORT_SIGNED_OUT;
      const target = support ? SUPPORT_SIGNED_OUT : loginUrl(options.kind, currentPath());
      // "Lock now" ended it and is already taking the page away.
      if (!isSigningOut()) navigate(target);
      throw new AuthRedirectError(target);
    }
    if (response.ok && !passive) reportActivity(options.kind);
    return response;
  };
}

/** Absolute base so it also works where relative URLs are not allowed (tests). */
function bffBase(): string {
  return typeof window === "undefined" ? "http://localhost/bff" : `${window.location.origin}/bff`;
}

export function createBffClient(options: BffFetchOptions): ApiClient {
  return createApiClient(bffBase(), createBffFetch(options));
}
