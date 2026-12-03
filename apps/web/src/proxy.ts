import createIntlMiddleware from "next-intl/middleware";
import { NextResponse, type NextRequest } from "next/server";
import { legacyLocalePath, teluguEnabled, uiLocale } from "@/i18n/languages";
import { englishRouting, LOCALE_COOKIE, routing } from "@/i18n/routing";
import {
  buildPublicCsp,
  isPublicPath,
  isVerifyPath,
  PUBLIC_EXPIRED_PATH,
  publicSecurityHeaders,
  routeSurface,
  VERIFY_UNKNOWN_PATH,
} from "@/lib/public-surface";
import {
  applySecurityHeaders,
  EMBEDDED_SIGNUP_PATH,
  buildContentSecurityPolicy,
  generateNonce,
  isHttpsDeployment,
} from "@/lib/security-headers";

// ADR-0036: English and Telugu when SOS_TELUGU_ENABLED is on, English only otherwise.
const handleBilingualRouting = createIntlMiddleware(routing);
const handleEnglishRouting = createIntlMiddleware(englishRouting);

/** Same name as PATH_HEADER in src/server/session/rsc.ts (kept here: no server-only import). */
const PATH_HEADER = "x-sos-path";

/** Paths that are not localised: health check and the BFF (docs/09 §1). */
const NON_LOCALISED_PREFIXES = ["/bff/", "/healthz"] as const;

/**
 * BFF paths that serve an API page with its own strict Content-Security-Policy (FR-CR-005:
 * the correction memo allows exactly one hashed style block). The page-wide policy would
 * block that style, and Next.js keeps the header set here over the route's, so these paths
 * get every other security header here and their CSP from the BFF handler, which keeps the
 * API's policy only when it denies everything by default (server/bff/proxy.ts).
 */
const OWN_CSP_PATHS: readonly RegExp[] = [
  /^\/bff\/api\/v1\/change-requests\/[0-9a-f-]{36}\/memo$/i,
  // FR-CERT-011, FR-REG-004: certificate (one, or many together: FR-FIT-029) and
  // register print views (hashed style blocks only).
  /^\/bff\/api\/v1\/certificates\/([0-9a-f-]{36}\/)?print$/i,
  /^\/bff\/api\/v1\/registers\/(transfer-certificates|certificates|admission-withdrawal)$/i,
  // FR-DQ-045 (ADR-0040): parent verification slips of board and portal readiness.
  /^\/bff\/api\/v1\/dq\/readiness\/[a-z0-9][a-z0-9-]{0,63}\/slips$/i,
  // XB-01: the other print pages the browser opens from the BFF (each API answer carries a
  // policy of hashed style blocks only): fee receipts, refund vouchers and the day report
  // (R2-1B), APAAR consent forms (ADR-0039), consent forms, WhatsApp join slips
  // (FR-MSG-009), privacy notice previews and request letters (ADR-0048).
  /^\/bff\/api\/v1\/fees\/(receipts|refunds)\/[0-9a-f-]{36}\/print$/i,
  // FM-04 (FR-FEE-062): the collection register print view, as the day report.
  /^\/bff\/api\/v1\/fees\/reports\/(daily|collections)\/print$/i,
  // FM-06 (FR-FEE-046..056): tuition fee tax certificate print view.
  /^\/bff\/api\/v1\/fees\/tax-certificates\/[0-9a-f-]{36}\/print$/i,
  // FM-07 (FR-FEE-107): the family payment hand-over slip; FM-10 (FR-FEE-115): the fee
  // structure notice (each answer carries its own policy of hashed style blocks).
  /^\/bff\/api\/v1\/fees\/(family-payments\/(slip|receipts)|structure-notice\/print)$/i,
  // FR-FIT-050, FR-FIT-051: fee due slips and a student's fee statement.
  /^\/bff\/api\/v1\/fees\/(dues\/slips|accounts\/[0-9a-f-]{36}\/statement)\/print$/i,
  // FM-08 (FR-FEE-136): the list of cheques deposited on a day, for the bank's pay-in slip.
  /^\/bff\/api\/v1\/fees\/cheques\/deposit-slip\/print$/i,
  // FR-FEE-150/151 (D89): fees due before an exam, the accountant's list and the count summary.
  /^\/bff\/api\/v1\/fees\/before-exams\/(summary\/)?print$/i,
  // FM-11 (FR-FEE-215): a sponsor's statement print view (D91).
  /^\/bff\/api\/v1\/fees\/sponsors\/[0-9a-f-]{36}\/statement\/print$/i,
  /^\/bff\/api\/v1\/students\/[0-9a-f-]{36}\/apaar-consent\/form$/i,
  /^\/bff\/api\/v1\/sections\/[0-9a-f-]{36}\/(apaar-consent-forms|join-slips)$/i,
  // FP-06 (FR-MSG-077): the change-of-number slip for one guardian.
  /^\/bff\/api\/v1\/guardians\/[0-9a-f-]{36}\/contact-change-slip$/i,
  /^\/bff\/api\/v1\/consents\/forms$/i,
  /^\/bff\/api\/v1\/privacy\/templates\/[a-z_]{1,40}\/preview$/i,
  /^\/bff\/api\/v1\/privacy\/requests\/[0-9a-f-]{36}\/letters\/[a-z_]{1,40}$/i,
  // FO-02 (FR-UDI-007): the UDISE+ correction request letter to the MEO.
  /^\/bff\/api\/v1\/dq\/udise-corrections\/[0-9a-f-]{36}\/letter$/i,
  // FA-08 (FR-DQ-051, FR-DQ-054): the fix-owner letters to parents and to the board office.
  /^\/bff\/api\/v1\/dq\/readiness\/[a-z0-9][a-z0-9-]{0,63}\/(parent-letters|board-letter|class-list)$/i,
  // FR-APC-015: the APAAR on board forms list (A4).
  /^\/bff\/api\/v1\/dq\/apaar-board\/print$/i,
  // FO-06 (FR-EXP-013) enrolment statistics and FO-11 (FR-EXP-022) scheme attendance list.
  /^\/bff\/api\/v1\/reports\/enrolment-statistics\/print$/i,
  /^\/bff\/api\/v1\/scheme-packs\/attendance\/print$/i,
  // FC-07 / FO-12 (FR-COMP-038): the inspection pack index.
  /^\/bff\/api\/v1\/compliance\/inspection-packs\/[0-9a-f-]{36}\/index$/i,
  // FR-FIT-105, FR-FIT-106: the year's dates and the drills and checks register.
  /^\/bff\/api\/v1\/compliance\/(dates|checks)\/print$/i,
  // FT-04 (FR-RC-014): report-card print views, one batch or one card (hashed style + data: logo).
  /^\/bff\/api\/v1\/(report-card-batches|report-cards)\/[0-9a-f-]{36}\/print$/i,
  // ADR-0066 (FR-HPC-024): holistic progress card print views (hashed style only).
  /^\/bff\/api\/v1\/(hpc-batches|hpc-cards)\/[0-9a-f-]{36}\/print$/i,
  // FT-07 (FR-ATT-043, FR-ATT-055): the attendance eligibility sheet and the condonation register.
  /^\/bff\/api\/v1\/sections\/[0-9a-f-]{36}\/attendance-eligibility\/print$/i,
  /^\/bff\/api\/v1\/attendance-condonations\/print$/i,
  // FT-07 (FR-ATT-064, FR-ATT-065): one attendance letter and an issue's batch of letters.
  /^\/bff\/api\/v1\/attendance-letters\/[0-9a-f-]{36}\/print$/i,
  /^\/bff\/api\/v1\/attendance-letter-batches\/[0-9a-f-]{36}\/print$/i,
  // FR-WEL-018..020: the wellbeing checklist, the helpline notice and the policy template.
  /^\/bff\/api\/v1\/compliance\/wellbeing\/(print|helplines\/print|policy-template)$/i,
  // Wave F10 (ADR-0074; FR-EXM-025, FR-EXM-037, FR-EXM-038): hall tickets, door lists and the
  // invigilation duty chart (hashed style only).
  /^\/bff\/api\/v1\/exams\/[0-9a-f-]{36}\/sections\/[0-9a-f-]{36}\/hall-tickets\/print$/i,
  /^\/bff\/api\/v1\/seating-plans\/[0-9a-f-]{36}\/door-lists\/print$/i,
  /^\/bff\/api\/v1\/exams\/[0-9a-f-]{36}\/duty-chart\/print$/i,
];

function isNonLocalised(pathname: string): boolean {
  return NON_LOCALISED_PREFIXES.some(
    (prefix) => pathname === prefix.replace(/\/$/, "") || pathname.startsWith(prefix),
  );
}

/**
 * An old URL with a locale prefix (`/en/x`, `/te/x`): 308 to the same path without it, query
 * kept (product owner 2026-09-30: no URL carries a locale; ADR-0036 note). While Telugu is on
 * the old prefix still names a language, so it is stored in the language cookie first; while
 * it is off the redirect sets nothing (English whatever the old link said). The target is
 * built on this request's own URL with a single leading slash (`legacyLocalePath`), so
 * `/en//evil.example` stays on this site.
 */
function redirectLegacyPrefix(request: NextRequest): NextResponse | null {
  const legacy = legacyLocalePath(request.nextUrl.pathname);
  if (!legacy) return null;
  const target = request.nextUrl.clone();
  target.pathname = legacy.pathname;
  const response = NextResponse.redirect(target, 308);
  if (teluguEnabled()) {
    const { name, ...options } = LOCALE_COOKIE;
    response.cookies.set(name, uiLocale(legacy.locale), { ...options, path: "/" });
  }
  return response;
}

/**
 * Locale routing (NFR-I18N-001) with no prefix in any URL: next-intl rewrites `/x` to the
 * internal `/<locale>/x`, the language taken from the NEXT_LOCALE cookie, then
 * Accept-Language. With Telugu switched off (ADR-0036) only English is negotiated.
 */
function localise(request: NextRequest): NextResponse {
  const legacy = redirectLegacyPrefix(request);
  if (legacy) return legacy;
  return teluguEnabled() ? handleBilingualRouting(request) : handleEnglishRouting(request);
}

/**
 * The parent pages (`(public)` route group, `/p/*`) on `PUBLIC_BASE_URL` (ADR-0046, SEC-036):
 * their own strict CSP and headers (no referrer, no caching, no indexing), no locale routing,
 * no staff sign-in path header. A path under /p the group does not serve gets the same expired
 * page as a dead link.
 */
function publicPage(
  request: NextRequest,
  served: boolean,
  surface: "public" | "verify" = "public",
): NextResponse {
  const nonce = generateNonce();
  // R2-1A: the verification pages live on VERIFY_BASE_URL (ADR-0045 decision 9).
  const https = isHttpsDeployment(
    surface === "verify" ? process.env.VERIFY_BASE_URL : process.env.PUBLIC_BASE_URL,
  );
  const csp = buildPublicCsp({
    nonce,
    isDev: process.env.NODE_ENV === "development",
    https,
    pay: surface === "public",
  });
  request.headers.set("x-nonce", nonce);
  request.headers.set("Content-Security-Policy", csp);
  request.headers.delete(PATH_HEADER);
  const init = { request: { headers: request.headers } };
  const response = served
    ? NextResponse.next(init)
    : NextResponse.rewrite(
        new URL(surface === "verify" ? VERIFY_UNKNOWN_PATH : PUBLIC_EXPIRED_PATH, request.url),
        init,
      );
  for (const [name, value] of Object.entries(publicSecurityHeaders(csp, https))) {
    response.headers.set(name, value);
  }
  return response;
}

/** A plain 404 for a surface that does not exist on this host (staff page on the public host,
 * parent page on the staff host). Says nothing about the other surface. */
function wrongHost(publicHost: boolean): NextResponse {
  const response = new NextResponse("Not found", {
    status: 404,
    headers: { "Content-Type": "text/plain; charset=utf-8" },
  });
  const csp = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
  const https = isHttpsDeployment(
    publicHost ? process.env.PUBLIC_BASE_URL : process.env.APP_BASE_URL,
  );
  if (publicHost) {
    for (const [name, value] of Object.entries(publicSecurityHeaders(csp, https))) {
      response.headers.set(name, value);
    }
  } else {
    applySecurityHeaders(response.headers, { csp, hsts: https });
  }
  return response;
}

/**
 * One address for the staff and operator pages (FR-ACC-045). A credential or CSRF post is taken
 * only from `APP_BASE_URL` itself (ADR-0080, FR-ACC-031), so a page opened under another name of
 * the same server (the operators' `admin.<domain>`, a school's custom domain) could sign nobody
 * in. Such a visit goes to the one address instead; the browser keeps the fragment, so a link from
 * an e-mail still works. The target is our own setting, never the Host header.
 */
function toOneAddress(request: NextRequest, host: string): NextResponse | null {
  if (request.method !== "GET" && request.method !== "HEAD") return null;
  const app = URL.parse(process.env.APP_BASE_URL?.trim() ?? "");
  // A plain-http address is this machine only (server/config.ts); nothing to bring together.
  if (app?.protocol !== "https:" || app.host === host.toLowerCase()) return null;
  const target = new URL(app.origin);
  // Assigned, not parsed: "//evil.example" stays a path of our own site.
  target.pathname = request.nextUrl.pathname;
  target.search = request.nextUrl.search;
  return NextResponse.redirect(target, 307);
}

/**
 * Next.js 16 proxy (formerly middleware): per-request CSP nonce + security headers
 * (SEC-010) and locale negotiation without URL prefixes (NFR-I18N-001); the parent pages on
 * their own origin (ADR-0046).
 */
export function proxy(request: NextRequest): NextResponse {
  const host = request.headers.get("host") ?? request.nextUrl.host;
  const surface = routeSurface(host, request.nextUrl.pathname);
  if (surface.kind === "public") return publicPage(request, surface.served);
  if (surface.kind === "verify") return publicPage(request, surface.served, "verify");
  if (surface.kind === "not_found") {
    // On the public host a staff path; on the staff host a parent path.
    const path = request.nextUrl.pathname;
    return wrongHost(!isPublicPath(path) && !isVerifyPath(path));
  }
  const nonce = generateNonce();
  const https = isHttpsDeployment(process.env.APP_BASE_URL);
  // R2-1C: Meta's Embedded Signup is allowed on the WhatsApp settings page only.
  const embeddedSignup = EMBEDDED_SIGNUP_PATH.test(request.nextUrl.pathname);
  const csp = buildContentSecurityPolicy({
    nonce,
    isDev: process.env.NODE_ENV === "development",
    filesOrigin: process.env.FILES_ORIGIN,
    upgradeInsecureRequests: https,
    embeddedSignup,
  });

  // Next.js reads the nonce from the request's CSP header while rendering. next-intl
  // forwards request.headers on its rewrite/next responses, so set them here first.
  request.headers.set("x-nonce", nonce);
  request.headers.set("Content-Security-Policy", csp);
  // Current path for the sign-in return address (layouts cannot see the URL). Always
  // overwritten here, never taken from the client; the login route re-validates it.
  request.headers.set(PATH_HEADER, `${request.nextUrl.pathname}${request.nextUrl.search}`);

  const response = isNonLocalised(request.nextUrl.pathname)
    ? NextResponse.next({ request: { headers: request.headers } })
    : (toOneAddress(request, host) ?? localise(request));

  applySecurityHeaders(response.headers, { csp, hsts: https, allowPopups: embeddedSignup });
  if (OWN_CSP_PATHS.some((pattern) => pattern.test(request.nextUrl.pathname))) {
    response.headers.delete("Content-Security-Policy");
  }
  return response;
}

export const config = {
  matcher: [
    // Everything but Next.js's own files and our static ones, each named. Never "anything with a
    // dot": `/en/students/x.y` is a page too, and would come without its policy (FR-ACC-046).
    "/((?!_next/static|_next/image|_vercel|illustrations/[^/]+\.svg$|(?:p/)?fonts/telugu/[^/]+\.woff2$).*)",
  ],
};
