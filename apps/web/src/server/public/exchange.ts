import "server-only";
import { teluguEnabled } from "@/i18n/languages";
import {
  PARENT_TOKEN,
  parentCookieName,
  PUBLIC_EXPIRED_PATH,
  PUBLIC_VIEW_PATH,
  publicOrigins,
} from "@/lib/public-surface";
import { logEvent } from "@/server/log";
import { clearCookie, serializeCookie } from "@/server/session/cookies";
import { callPublicApi, type PublicRuntime } from "./client";

/**
 * `GET /p/{token}`: exchange-and-redirect (ADR-0046 decision 6, FR-PUB-010).
 *
 * The token is checked by the API (`POST /api/v1/public/links/exchange`, service token only).
 * A live link sets the parent cookie (`__Host-sos_parent`: Secure, HttpOnly, SameSite=Lax,
 * Path=/, Max-Age = the link's remaining lifetime) and answers 303 to `/p/view`, so the token
 * leaves the address bar and the history at once. A dead link (unknown, malformed, expired,
 * revoked, suspended school) clears the cookie and answers 303 to `/p/expired`, which shows the
 * same expired page with 404 for all of them. Link preview fetchers that do not follow the
 * redirect see only the 303 and never count as a view (the API counts views on `/p/view`).
 */

const EXCHANGE_PATH = "/api/v1/public/links/exchange";

const PUBLIC_HEADERS = {
  "Cache-Control": "private, no-store",
  "Referrer-Policy": "no-referrer",
  "X-Robots-Tag": "noindex, nofollow",
} as const;

function redirect(location: string, cookie: string): Response {
  return new Response(null, {
    status: 303,
    headers: { ...PUBLIC_HEADERS, Location: location, "Set-Cookie": cookie },
  });
}

function plain(status: number, text: string, extra: Record<string, string> = {}): Response {
  return new Response(text, {
    status,
    headers: { ...PUBLIC_HEADERS, "Content-Type": "text/plain; charset=utf-8", ...extra },
  });
}

/**
 * Answers for a parent whose link (so whose school and language) is not known yet: English, and
 * Telugu under it only while Telugu is switched on (ADR-0036; the pages of a known link follow the
 * parent language instead, ADR-0044). No school is named.
 */
const BUSY_EN = "Too many tries from this connection. Wait a few minutes and try again.";
const BUSY_TE =
  "ఈ కనెక్షన్ నుండి చాలా ప్రయత్నాలు జరిగాయి. కొన్ని నిమిషాలు ఆగి మళ్ళీ ప్రయత్నించండి.";
const UNAVAILABLE_EN = "This page is not available right now. Try again in a few minutes.";
const UNAVAILABLE_TE =
  "ఈ పేజీ ఇప్పుడు అందుబాటులో లేదు. కొన్ని నిమిషాల తర్వాత మళ్ళీ ప్రయత్నించండి.";

/** Too many tries (the API's 429, ADR-0046 decision 7). */
export function busyText(): string {
  return teluguEnabled() ? `${BUSY_EN}\n${BUSY_TE}` : BUSY_EN;
}

/** The API did not answer. */
export function unavailableText(): string {
  return teluguEnabled() ? `${UNAVAILABLE_EN}\n${UNAVAILABLE_TE}` : UNAVAILABLE_EN;
}

/**
 * Whether the API says the link is dead (404 on the exchange, which never counts as a view).
 * Anything else, an unreachable API included, is "not known to be dead".
 */
export async function linkIsDead(
  runtime: PublicRuntime,
  headers: Headers,
  token: string,
): Promise<boolean> {
  try {
    const upstream = await callPublicApi(runtime, {
      method: "POST",
      path: EXCHANGE_PATH,
      body: { token },
      incomingHeaders: headers,
    });
    await upstream.body?.cancel();
    return upstream.status === 404;
  } catch {
    return false;
  }
}

/** 303 to the expired page, forgetting the dead link's cookie. */
export function expiredRedirect(): Response {
  const secure = publicOrigins()?.secure ?? true;
  return redirect(PUBLIC_EXPIRED_PATH, clearCookie(parentCookieName(secure), secure));
}

interface ExchangeAnswer {
  kind: string;
  expires_at: string;
}

function isAnswer(value: unknown): value is ExchangeAnswer {
  const v = value as Partial<ExchangeAnswer> | null;
  return typeof v?.kind === "string" && typeof v.expires_at === "string";
}

export async function exchangeParentLink(
  request: Request,
  runtime: PublicRuntime,
  token: string,
): Promise<Response> {
  const origins = publicOrigins();
  const secure = origins?.secure ?? true;
  const name = parentCookieName(secure);
  if (!PARENT_TOKEN.test(token)) return expiredRedirect();

  let upstream: Response;
  try {
    upstream = await callPublicApi(runtime, {
      method: "POST",
      path: EXCHANGE_PATH,
      body: { token },
      incomingHeaders: request.headers,
    });
  } catch {
    logEvent("public_api_unreachable_exchange", {}, "error");
    return plain(503, unavailableText(), { "Retry-After": "60" });
  }
  if (upstream.status === 404) {
    await upstream.body?.cancel();
    return expiredRedirect();
  }
  if (upstream.status === 429) {
    await upstream.body?.cancel();
    const retry = upstream.headers.get("retry-after");
    return plain(429, busyText(), retry && /^\d{1,6}$/.test(retry) ? { "Retry-After": retry } : {});
  }
  if (upstream.status !== 200) {
    await upstream.body?.cancel();
    logEvent("public_exchange_failed", { status: upstream.status }, "error");
    return plain(503, unavailableText(), { "Retry-After": "60" });
  }
  const answer: unknown = await upstream.json().catch(() => null);
  const expires = isAnswer(answer) ? Date.parse(answer.expires_at) : Number.NaN;
  const maxAge = Math.floor((expires - runtime.now()) / 1000);
  if (!Number.isFinite(maxAge) || maxAge <= 0) return expiredRedirect();
  return redirect(PUBLIC_VIEW_PATH, serializeCookie(name, token, { secure, maxAge }));
}
