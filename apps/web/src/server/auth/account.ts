import "server-only";
import { requestIdFrom } from "@/lib/problem";
import {
  csrfFailed,
  csrfOk,
  jsonResponse,
  kindParam,
  problem,
  readSession,
} from "@/server/bff/http";
import { callApi } from "@/server/bff/upstream";
import { logEvent } from "@/server/log";
import type { AuthRuntime } from "@/server/runtime";
import type { Session } from "@/server/session/store";
import { authApiError } from "./auth-api";
import { addressWait, clientHash, kindDisabled, problemCodeOf, readSmallJson } from "./flow";
import { nextFromReferer } from "./redirect";
import { SessionEndedError } from "./refresh";
import { cleanCode, refusalResponse } from "./sign-in";

/**
 * "Your account" (FR-ACC-039..043; docs/03 §3.115): `/bff/auth/account/*?kind=staff|operator`,
 * the only way to the API's own-account routes (`/api/v1/me/security`, `/me/password`, `/me/mfa*`,
 * `/me/email/verify`). They do not go through the general proxy because a wrong current password
 * is a 401 there, which would end the session, and because a changed password must also end this
 * person's other sessions here, not only when their tokens run out.
 *
 * A SchoolOS support session has no account of its own in the school: 404.
 */

type Field = "current_password" | "new_password" | "code" | "email";

interface Action {
  method: "GET" | "POST" | "DELETE";
  path: `/api/v1/me/${string}`;
  fields: readonly Field[];
  /** Answer fields the browser gets; everything else stays here. */
  answer: readonly string[];
  /** Two-step changed: take tokens that say so. */
  renew?: true;
  /** The password changed: this person's other sessions end now. */
  endOthers?: true;
}

const ACTIONS: Readonly<Record<string, Action>> = {
  "GET ": {
    method: "GET",
    path: "/api/v1/me/security",
    fields: [],
    answer: [
      "realm",
      "sign_in_name",
      "email",
      "email_verified",
      "mfa_enabled",
      "mfa_required",
      "recovery_codes_left",
      "password_changed_at",
    ],
  },
  "POST password": {
    method: "POST",
    path: "/api/v1/me/password",
    fields: ["current_password", "new_password"],
    answer: [],
    endOthers: true,
  },
  "POST mfa/setup": {
    method: "POST",
    path: "/api/v1/me/mfa/setup",
    fields: [],
    answer: ["secret", "qr_svg", "otpauth_uri"],
  },
  "POST mfa/setup/confirm": {
    method: "POST",
    path: "/api/v1/me/mfa/setup/confirm",
    fields: ["code"],
    answer: ["recovery_codes"],
    renew: true,
  },
  "DELETE mfa": {
    method: "DELETE",
    path: "/api/v1/me/mfa",
    fields: [],
    answer: [],
    renew: true,
  },
  "POST mfa/recovery-codes": {
    method: "POST",
    path: "/api/v1/me/mfa/recovery-codes",
    fields: [],
    answer: ["recovery_codes"],
  },
  "POST email/verify": {
    method: "POST",
    path: "/api/v1/me/email/verify",
    fields: ["email"],
    answer: [],
  },
};

const PREFIX = "/bff/auth/account";

function payloadFor(action: Action, body: unknown): Record<string, string> {
  const given = (body && typeof body === "object" ? body : {}) as Record<string, unknown>;
  return Object.fromEntries(
    action.fields.map((field) => {
      const value = given[field];
      const text = typeof value === "string" ? value : "";
      if (field === "code") return [field, cleanCode(text)];
      return [field, field === "email" ? text.trim() : text];
    }),
  );
}

/** The API call with the person's token; one refresh and retry for `token_expired` (XB-05). */
async function callAsPerson(
  request: Request,
  runtime: AuthRuntime,
  session: Session,
  action: Action,
  body: unknown,
  requestId: string,
): Promise<{ response: Response; body: unknown }> {
  let staleAccessToken: string | undefined;
  for (let attempt = 0; ; attempt += 1) {
    const fresh = await runtime.refresher.ensureFresh(
      session,
      attempt === 0 ? { force: false } : { force: true, staleAccessToken },
    );
    const stored = await runtime.store.tokens(fresh.id);
    if (!stored) throw new SessionEndedError("session_gone");
    const incomingHeaders = new Headers(request.headers);
    incomingHeaders.set("content-type", "application/json");
    const response = await callApi(runtime, {
      session: fresh,
      accessToken: stored.tokens.accessToken,
      method: action.method,
      path: action.path,
      incomingHeaders,
      body:
        action.method === "POST"
          ? new TextEncoder().encode(JSON.stringify(payloadFor(action, body)))
          : null,
      requestId,
      headersTimeoutMs: 15_000,
    });
    let answer: unknown = null;
    if ((response.headers.get("content-type") ?? "").includes("json")) {
      answer = await response.json().catch(() => null);
    } else {
      await response.body?.cancel();
    }
    if (response.status !== 401 || attempt > 0 || problemCodeOf(answer) !== "token_expired") {
      return { response, body: answer };
    }
    staleAccessToken = stored.tokens.accessToken;
  }
}

/** The whole `/bff/auth/account/*` surface: an allowlist of the API's own-account routes. */
export async function handleAccount(request: Request, runtime: AuthRuntime): Promise<Response> {
  const requestId = requestIdFrom(request.headers);
  const url = new URL(request.url);
  const name = url.pathname.slice(PREFIX.length).replace(/^\//, "");
  const key = `${request.method} ${name}`;
  const action = Object.hasOwn(ACTIONS, key) ? ACTIONS[key] : undefined;
  const kind = kindParam(request);
  if (!action || kind === "support" || kindDisabled(runtime, kind)) {
    return problem(requestId, 404, "not_found", "Not found");
  }
  const unauthenticated = () =>
    problem(requestId, 401, "unauthenticated", "Sign in to continue", {
      detail: "Your session has ended. Sign in again.",
    });
  const current = await readSession(request, runtime, kind, { touch: true });
  if (!current) return unauthenticated();
  const { session } = current;
  if (action.method !== "GET") {
    if (!csrfOk(request, session, runtime)) return csrfFailed(requestId);
    const wait = await addressWait(request, runtime, kind, clientHash(request, runtime), true);
    if (wait > 0) {
      return refusalResponse(requestId, {
        status: 429,
        code: "too_many_attempts",
        retryAfterS: wait,
      });
    }
  }
  const sent = action.method === "POST" ? await readSmallJson(request) : null;

  let result;
  try {
    result = await callAsPerson(request, runtime, session, action, sent, requestId);
  } catch (error) {
    if (error instanceof SessionEndedError) return unauthenticated();
    return problem(requestId, 503, "service_unavailable", "Try again in a moment");
  }
  const { response } = result;
  if (!response.ok) {
    const refused = authApiError(response.status, result.body, response.headers.get("retry-after"));
    if (refused.status === 428) {
      const next = nextFromReferer(
        request.headers.get("referer"),
        runtime.config.appBaseUrl.origin,
        kind,
      );
      const path = kind === "operator" ? "/bff/auth/platform/step-up" : "/bff/auth/step-up";
      return problem(requestId, 428, "step_up_required", "Confirm it's you", {
        step_up_url: `${path}?next=${encodeURIComponent(next)}`,
      });
    }
    if (refused.status === 401 && !["invalid_credentials", "invalid_code"].includes(refused.code)) {
      // The API no longer accepts this sign-in: end the session, as the proxy does (XB-02).
      await runtime.store.revoke(session.id);
      logEvent("session_ended_api_unauthenticated", { kind, request_id: requestId });
      return unauthenticated();
    }
    if (refused.status >= 500) {
      return problem(requestId, 503, "service_unavailable", "Try again in a moment");
    }
    return refusalResponse(requestId, {
      // 422, not 401: the session is fine, the password or code typed was not.
      status: refused.status === 401 ? 422 : refused.status,
      code: refused.code,
      retryAfterS: refused.retryAfterS,
      reasons: refused.reasons,
      field: "current_password",
    });
  }

  if (action.endOthers) {
    // The API ended the other sessions' tokens already; their browsers are signed out now, not
    // when the token runs out.
    for (const other of await runtime.store.listFor(session)) {
      if (other.id !== session.id) await runtime.store.revoke(other.id);
    }
  }
  if (action.renew) {
    const staleAccessToken = (await runtime.store.tokens(session.id))?.tokens.accessToken;
    // Best effort: the next ordinary refresh says the same.
    await runtime.refresher
      .ensureFresh(session, { force: true, staleAccessToken })
      .catch(() => undefined);
  }
  const answer = (result.body && typeof result.body === "object" ? result.body : {}) as Record<
    string,
    unknown
  >;
  return jsonResponse(
    Object.fromEntries(action.answer.map((field) => [field, answer[field] ?? null])),
    { requestId },
  );
}
