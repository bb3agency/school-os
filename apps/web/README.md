# @schoolos/web — school console, platform admin panel and BFF

Next.js 16 (App Router) app. The browser never holds a token: it talks only to the
same-origin BFF under `/bff/*`, which keeps the tokens server-side in Valkey
(docs/07 §5, docs/09 §1, ADR-0080).

## Design system

Tokens live in `src/app/globals.css` (Tailwind v4 `@theme`: gradient canvas, white cards,
ink scale, near-black primary, brand blue, status and chart colours, radii, shadows, fonts),
primitives in `src/components/ui/` (exported from `index.ts`) and the console layout in
`src/components/shell/` (`AppShell`: one collapsible sidebar, top bar; docs/17 §5.2). Fonts are
self-hosted `@fontsource` packages (Inter, Instrument Serif for big numbers, JetBrains Mono
for eyebrow labels; Noto Sans Telugu only while Telugu is switched on, served by
`/fonts/telugu`). `docs/17-ui-design-system.md` has the
component API, do/don't and the contrast table; `src/components/ui/tokens.test.ts` recomputes
every documented contrast pair. Under `next dev` on this
computer, `/dev/ui` shows every primitive and variant with synthetic content (a 404 anywhere
else: `src/features/dev-ui/enabled.ts`).

## Layout

| Path                               | What                                                                                                                                                                                                                                                                                                       |
| ---------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/server/config.ts`             | Env parsing; refuses short secrets, plain http outside localhost, dev placeholders on https                                                                                                                                                                                                                |
| `src/server/session/`              | Session store (Valkey, `sos:web:sess:*`), AES-256-GCM token sealing, cookies, RSC helpers (`getSession`, `requireStaff`, `requireOperator`)                                                                                                                                                                |
| `src/server/auth/`                 | Signing in (below), `next` validation, refresh rotation + reuse detection, rate limits, route handlers                                                                                                                                                                                                     |
| `src/server/bff/`                  | `/bff/api/v1/*` proxy, service token (jose HS256), CSRF checks, upstream call                                                                                                                                                                                                                              |
| `src/app/bff/**/route.ts`          | Thin route files that call the handlers above                                                                                                                                                                                                                                                              |
| `src/lib/bff/`                     | Browser side: session info, typed BFF client (CSRF header, 401 → sign-in, 428 → step-up), TanStack Query hooks                                                                                                                                                                                             |
| `src/components/session/`          | "Lock now" button and the idle-timeout `<dialog>`                                                                                                                                                                                                                                                          |
| `src/instrumentation.ts`           | Validates the BFF config once at server start                                                                                                                                                                                                                                                              |
| `src/features/platform/`           | Platform admin panel screens (C14): TanStack Query + `ActionDialog` forms against `/api/v1/platform/*`, incl. a school's provisioning state and "Resume provisioning"                                                                                                                                      |
| `src/features/school/`             | School console screens (audit log and chain check, plan & billing, support, home, announcements banner)                                                                                                                                                                                                    |
| `src/features/academic-structure/` | Academic structure (US-202, FR-TEN-010): years, classes, sections; add/edit/archive (If-Match), "Show archived", class teacher from `/staff` (`/settings/structure`)                                                                                                                                       |
| `src/features/settings/`           | School profile and settings (FR-TEN-012): languages, date format, idle timeout, AI switch and budget for `tenant.settings.manage`; step-up per call (`/settings/school`)                                                                                                                                   |
| `src/features/users/`              | Users and roles (US-102): staff list, invite, profile edits, status (not on own account), roles by API `grantable`, scopes (`/settings/users/*`; step-up)                                                                                                                                                  |
| `src/features/documents/`          | Documents (US-701, FR-DOC-001..008): list/filters in the URL, presigned upload, versions, who can see it, edit details, archive, uploader (`/documents/*`)                                                                                                                                                 |
| `src/features/ask/`                | Ask the school (US-801..803): `/ask` streams SSE via the BFF (Stop aborts), text answers with source chips, feedback; `/ask/search`, `/ask/verified`                                                                                                                                                       |
| `src/features/auth/`               | School picker (`/choose-school`), "no access yet" re-check, signed-out view                                                                                                                                                                                                                                |
| `src/features/dev-ui/`             | Dev-only design-system reference (`/dev/ui`, only with `next dev`)                                                                                                                                                                                                                              |
| `src/features/marketing/`          | Public marketing site (docs/17 §5.6): `/welcome` home, `/features`, `/security`, `/pricing`, `/about`; `MarketingShell`, `SiteHeader`, `Reveal`, sample-data mockups, settings (`settings.ts`, server only); no session                                                                                    |
| `src/lib/forms.ts`                 | `useApiForm`: native `<form>` + zod, server 422 `errors[].field` → inputs, Idempotency-Key per intent                                                                                                                                                                                                      |
| `src/lib/api-errors.ts`            | Problem `code` → plain-language message keys (`errors.api.*`, en/te), incl. `same_operator`, 428 step-up                                                                                                                                                                                                   |
| `src/lib/date-format.ts`           | Display dates in the school's `date_format` from GET /me (FR-TEN-012); `formatDate`/`formatDateTime` in `lib/format.ts` use it (browser only; the server renders DD/MM/YYYY). Typed dates too: `useDateInput` (placeholder, hint values, starting value) and `typedDateToIso` (reads D/M/YYYY or YYYY-M-D) |
| `src/lib/school-class.ts`          | `classLabel`: a class's name in the UI language (Telugu name in `te`, else English)                                                                                                                                                                                                                        |
| `src/features/promotions/`         | Year-end promotion (FR-TEN-011, US-202 AC2): preview, commit (Idempotency-Key, fingerprint), undo in 24 h, history with who did it (`/settings/structure/years/[yearId]/promotions`); menu entry "Promotions" under the structure lists the years (`/settings/structure/promotions`)                       |

## Sessions and security (summary)

- Cookies: `__Host-sos_session` (staff) and `__Host-sos_platform_session` (operators),
  `HttpOnly; Secure; SameSite=Lax; Path=/`, no `Max-Age` (end with the browser). Only when
  `APP_BASE_URL` is `http://localhost…` (or 127.0.0.1 / [::1]) are they named without the
  `__Host-` prefix and sent without `Secure`; any other http URL is a startup error.
- Cookie value: 256-bit random id. Valkey keys use its SHA-256. Tokens are sealed with
  AES-256-GCM (HKDF-SHA256 key from `SESSION_SECRET`, AAD binds each ciphertext to its session).
- Idle timeout 15 min (sliding on each authenticated request; the session-info GET does not
  slide it), absolute 12 h for staff, 8 h for operators. Warning dialog 1 min before idle expiry.
  Staff sessions take the active school's `idle_timeout_minutes` (5–30, clamped; FR-IAM-003)
  from the API's answer to `POST /me/active-tenant` and from `GET /me` in the school layout;
  a new school starts at the 15-minute default until its value is known, step-up keeps it,
  and it never runs past the absolute limit. A staff `GET /bff/api/v1/me` answer about the
  active school applies it too, so after the settings screen saves a new value (and re-reads
  /me and the session info) it applies without a reload. Operators always have 15 min.
- CSRF: synchronizer token (from `GET /bff/auth/session`, memory only) in `X-CSRF-Token` on
  every POST/PUT/PATCH/DELETE, compared in constant time; plus SameSite=Lax and Origin /
  `Sec-Fetch-Site` checks.
- Refresh: when the access token has < 60 s left, or the API says `token_expired`, under a
  Valkey `SET NX PX` lock (one call to the API across all web tasks). Spent refresh-token hashes are
  kept per family; a token presented twice revokes every session in the family (FR-IAM-004).
- API calls carry `Authorization: Bearer <access token>` and a fresh `X-Service-Token`
  (HS256, `iss=sos-web`, `aud=sos-api`, 60 s, random `jti`; key `SOS_SERVICE_TOKEN_KEY`),
  plus `X-Request-Id`, `X-Active-Tenant` (staff) and `Accept-Language`. Only allowlisted
  headers cross in either direction; `Set-Cookie` from the API is never forwarded.
- Operators may call only `/bff/api/v1/platform/*`; staff never. `SOS_DEPLOYMENT_MODE=dedicated`
  turns the platform panel and its BFF routes off (404).
- Step-up: the API's `428 step_up_required` becomes a problem with `step_up_url`. The page's
  dialog (`components/session/StepUpHost.tsx`) posts the password (and the code) to the same
  address and the request is sent once more; a page without the dialog goes to the address, which
  leads to `/sign-in/confirm`. The session keeps its family, CSRF token and active school but gets
  a new id.
- Logout (`POST /bff/auth/logout`, CSRF) ends the session here and its tokens at the API, and
  returns `/signed-out`.

## Signing in (ADR-0080; docs/03 §3.115)

Pages: `/sign-in`, `/sign-in/{two-step, set-up-two-step, new-password, confirm}`, the same under
`/platform/sign-in` for operators, `/forgot-password`, `/set-password#token=…`; and `/account`,
`/platform/account` ("Your account"). Code: `src/features/sign-in`, `src/features/account`,
`src/components/session/credentials.tsx`; server side `src/server/auth/`:

| File                                      | What                                                                              |
| ----------------------------------------- | --------------------------------------------------------------------------------- |
| `auth-api.ts`                             | Typed client of `/api/v1/auth/*` (service token, client address, answers checked) |
| `sign-in.ts`                              | Sign-in, the steps, forgotten passwords, links, "Confirm it's you"                |
| `step.ts`                                 | The sealed cookies between steps (`__Host-sos_sign_in`, `__Host-sos_link`)        |
| `account.ts`                              | `/bff/auth/account/*`: the allowlist of the API's own-account routes              |
| `handlers.ts`                             | Login redirect, logout, session facts, own sessions, active school                |
| `support.ts` | Break-glass: the hand-over from the operator console (ADR-0080 decision 11) |

Credential posts need `Origin`/`Sec-Fetch-Site` of this site (there is no CSRF token yet), count
per client address, and are refused for a while after too many wrong ones
(`login-protection.json`). Nothing typed there is logged.

## Staff sign-in: invitations and school choice (ADR-0019, FR-IAM-013)

After a staff sign-in (not a step-up) the BFF calls, in order:

1. `POST /api/v1/me/accept-invitations` — a `403 mfa_required` ends the sign-in without a
   session; signing in again leads through the two-step set-up.
2. `GET /api/v1/me/schools` —
   - exactly one **active** school: it becomes the active school (`X-Active-Tenant`) and the
     user lands on `next`;
   - several schools (or a single suspended one): `/choose-school?next=…`, which
     lists them with their status (suspended/offboarding disabled, with the reason) and
     POSTs `/bff/auth/active-tenant`;
   - none: `/no-access` ("ask the office to send the invitation again", with a
     "Check again" button that re-runs accept-invitations).
3. `POST /api/v1/me/login-event` once the school is known (right away for one school, or on
   the first choice in the picker), so the API can audit it in that school's log.

The school layout redirects to the picker when the session has no active school (or `/me`
answers `active_tenant_required`), hides menu items the user lacks (from `/me` effective
permissions; UX only, the API checks every call) and shows "Switch school" when `/me`
lists more than one school. Platform menus are filtered the same way from `/platform/me`.

**Public marketing pages (`src/features/marketing/`, docs/17 §5.6).** A signed-out visitor
to the bare school home `/` is sent to the public home page `/welcome` instead
of the sign-in page (`requireStaff` → `isSchoolHomePath` in `src/server/session/rsc.ts`); every deep link
still goes straight to `/bff/auth/login?next=…`, a SchoolOS support session still opens the
console, and the operator panel is unchanged. `/welcome`, `/features`, `/security`, `/pricing`
and `/about` need no session, are Server Components (client JS only for the header's phone
menu and the scroll reveal), stay `noindex` like the rest of the app, and link to sign-in; the
signed-out page links back to `/welcome`. Their claims come from docs/01, 07, 08, 14 and 16 (no
prices, counts or customer names; certificates are marked planned until M3). On a dedicated
host (`SOS_DEPLOYMENT_MODE=dedicated`) `/welcome` is a plain sign-in card and the other four
answer 404.

## URLs and languages

No URL carries a locale, in any language (product owner 2026-09-30; ADR-0036 note, docs/17
§5.4): every page has one address, `/`, `/students`, `/ask/c/<id>`, `/platform/schools`,
`/sign-in`, `/welcome`, … next-intl runs with `localePrefix: "never"` (`src/i18n/routing.ts`);
`src/proxy.ts` rewrites each request internally to `app/[locale]/…` (the folder stays: layouts
and pages still get a `locale` param) with the language from the `NEXT_LOCALE` cookie, then
`Accept-Language`, among switched-on locales only: with `SOS_TELUGU_ENABLED` off it is English
whatever the cookie or header says, and the proxy writes no language cookie. Old `/en/…` and
`/te/…` links answer **308** to the same path without the prefix (query kept, every security
header set; leading slashes collapsed so `/en//evil.example` stays on this site); with Telugu on,
an old `/te/…` link first stores `NEXT_LOCALE=te`. The language switcher (Telugu on only) is a
pair of buttons that set the cookie (`src/i18n/locale-cookie.ts`) and reload the same page.
Return addresses (`next`) are prefix-less paths; `safeNext` drops an old prefix. Links use
`Link`/`useRouter` from `@/i18n/navigation` or plain prefix-less paths; never build
`` `/${locale}/…` ``.

## BFF routes

| Route                                                                                                                       | Notes                                                                    |
| --------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| `GET /bff/auth/login?next=` · `GET /bff/auth/platform/login?next=`                                                          | Every "sign in" link: on to `next` when signed in, else the sign-in page |
| `POST /bff/auth/{sign-in, mfa, mfa/setup, mfa/setup/confirm, password/first, password/forgot, links/inspect, links/redeem}` | Signing in; same-origin posts; `{next}`                                  |
| `POST /bff/auth/step-up` · `POST /bff/auth/platform/step-up` (CSRF) `{password, code?}`                                     | "Confirm it's you"; `GET …?next=` leads to the whole page                |
| `/bff/auth/account/*?kind=` (CSRF)                                                                                          | "Your account"                                                           |
| `POST /bff/auth/logout?kind=`                                                                                               | CSRF; returns `{redirect_to}`                                            |
| `GET /bff/auth/session?kind=` · `POST` (CSRF)                                                                               | Non-secret session facts / stay signed in                                |
| `GET /bff/auth/sessions?kind=` · `DELETE ?id=` (CSRF)                                                                       | List / revoke your own sessions                                          |
| `POST /bff/auth/active-tenant` (CSRF) `{tenant_id}`                                                                         | Switch school (checked with `POST /api/v1/me/active-tenant`)             |
| `GET /bff/auth/support/{start, step-up}` · `POST /bff/auth/support/redeem` `{assertion}`                                    | Break-glass: the hand-over from the operator console                     |
| `/bff/api/v1/*`                                                                                                             | Proxy to `API_INTERNAL_URL/api/v1/*`                                     |

## Environment

`APP_BASE_URL`, `SESSION_SECRET` (≥ 32 bytes), `SOS_SERVICE_TOKEN_KEY` (same value as the
API), `REDIS_URL`, `API_INTERNAL_URL`; signing in needs no setting here (ADR-0080). Optional:
`SOS_TELUGU_ENABLED` (default `false`: English only, Telugu hidden; the same variable as the
API's, read at run time by `src/i18n/languages.ts`; ADR-0036, docs/17 §5.4),
`SOS_DEPLOYMENT_MODE`, `FILES_ORIGIN`, the optional public-site settings
`SOS_PUBLIC_CONTACT_EMAIL` ("Talk to us" mailto link; a plain address, else ignored),
`SOS_PUBLIC_COMPANY_NAME` (footer and About, up to 200 characters) and
`SOS_PUBLIC_COMPANY_ADDRESS` (About; lines split on `|` or `\n`), read at run time on the server
by `src/features/marketing/settings.ts` (unset or invalid: that part is not shown, no
placeholder; docs/17 §5.6), and on a school's own server `SOS_CONTROL_PLANE_URL`, where the
operator console is (unset there = break-glass off). See the root `.env.example`.

Break-glass (ADR-0080 decision 11, `src/server/auth/support.ts`): the operator console links to
`/bff/auth/support/start?request=<request id>&tenant=<school id>` on the school's host. The BFF
keeps a secret in a sealed cookie and sends the browser to the console's
`/platform/break-glass/open` with its SHA-256; the console confirms it's the operator, gets a
hand-over signed for this host, and goes to `/support-sign-in#assertion=…`. That page posts it once,
the API checks it against the secret, and the BFF keeps the tokens in `__Host-sos_support_session`,
calls `POST /api/v1/breakglass/support-session` and opens the school console with a read-only
banner. "Confirm it's you" in a support session is the same way again. When there is no staff session, the school console
(`requireStaff`, the `/bff/api` proxy, `/bff/auth/session?kind=staff`) runs as that support
session.

## Tests

`npm test -w @schoolos/web` (vitest). Signing in runs against a fake of the API's sign-in routes
(`src/test/fake-auth.ts`: tickets, links, rotating refresh tokens); Valkey is replaced by
`MemoryKeyValue`. A real-Valkey test runs when
`SOS_WEB_TEST_REDIS_URL` is set:

```bash
docker run --rm -d --name sos-valkey-test -p 127.0.0.1:6390:6379 valkey/valkey:8.1-alpine
SOS_WEB_TEST_REDIS_URL=redis://127.0.0.1:6390/15 npm test -w @schoolos/web
```

`npm run e2e -w @schoolos/web` (Playwright, after `npm run build`) starts two servers from the
build: Telugu off (port `E2E_PORT`, the product default, project `chromium`) and Telugu on
(`E2E_PORT + 100`, project `chromium-telugu`, which runs only the tests tagged `@telugu`;
ADR-0036). It checks the redirect to sign-in, English only with Telugu off
(`e2e/english-only.spec.ts`: old `/te` and `/en` URLs answer 308 to the prefix-less page, a
Telugu browser or a `NEXT_LOCALE=te` cookie still gets English, no Telugu font), the
signed-out page (CSP, and Telugu with it on), the health check, axe-core (WCAG 2.2 AA) on
the signed-out page, the public home page (`e2e/welcome.spec.ts`: home redirect, CSP, axe at
1366×768 and 375 px in both languages, keyboard tab-through) and every public marketing page
(`e2e/marketing.spec.ts`: CSP and console errors, axe and no sideways scroll at 1366×768 and
375 px with and without reduced motion, the scroll reveal never leaving content hidden, also at
400% zoom, focus not hidden under the sticky header, links, the phone menu by keyboard, print),
without the API.

With `E2E_STAND_IN=1` (and Valkey at `REDIS_URL`) it also signs in on the real sign-in page
against a canned API (`e2e/support/stand-in.ts`, `auth-api.ts`; any name with the password
`E2E_PASSWORD`; synthetic data only) and runs axe
plus keyboard-only paths on school pages (billing, support, home, the picker, settings,
structure and promotions, users, documents, the audit check, Ask the school with a streamed synthetic answer and Stop) and platform pages (dashboard, schools, a school
whose provisioning stopped, invoices, plans, the provision wizard, dialogs). It also fails on
horizontal overflow at 1366×768 and on any Tab stop without a visible focus indicator:

```bash
docker run --rm -d --name sos-e2e-valkey -p 127.0.0.1:6391:6379 valkey/valkey:8.1-alpine
npm run build -w @schoolos/web
E2E_STAND_IN=1 E2E_PORT=3100 REDIS_URL=redis://localhost:6391/1 npm run e2e -w @schoolos/web
```

CI runs exactly this on every pull request, in two shards (`make e2e E2E_ARGS=--shard=1/2`,
after `npm run build -w @schoolos/web` and `playwright install --with-deps chromium`).

If the Playwright browser download is blocked, run the same command inside
`mcr.microsoft.com/playwright:v1.63.0-noble` with `--network host`, or point
`PW_CHROMIUM_PATH` at a Chromium that is already installed. Outside CI, when the locked
Chromium build is missing, the newest `chromium_headless_shell-*` under
`PLAYWRIGHT_BROWSERS_PATH` is used automatically (`e2e/support/browser.ts`).

The same stand-in run includes the responsive layout checks (`e2e/responsive.spec.ts`,
docs/17 §5.1): every school and platform screen at 1366×768 and 375×812 in English (and in
Telugu in the Telugu-on project) must have no horizontal page scroll, nothing past the screen or its card, no clipped
text and no touch target under 24px; the menu drawer is driven keyboard-only on a phone, a
form dialog must fit a phone, and four screens are checked in print at A4 width.
`e2e/support/layout-fixtures.ts` answers the browser's API reads with long, mixed-script
synthetic content for these checks. For a wider sweep (ten viewports, screenshots, a JSON
report; nightly in CI) run the audit after `npm run build`; it starts the app and the stand-ins
itself and fails only on the two required viewports:

```bash
E2E_STAND_IN=1 REDIS_URL=redis://localhost:6391/1 make e2e-audit   # report in apps/web/audit-out
```

or against an app you started with the stand-in settings of `playwright.config.ts`:
`E2E_BASE_URL=http://localhost:3407 AUDIT_OUT=/tmp/audit npx playwright test -c e2e/audit/audit.config.ts`.

## Manual verification

`make dev-host` (or `make dev`) runs the same sign-in pages and accounts as production. Sign in at
<http://localhost:3000/sign-in> with one of the names and the password it prints
(`docs/guides/demo-school.md`). "Forgot password" and set-up links are in the text files of
`.data/e-mails`: nothing is sent from a laptop. With `SOS_AUTH_LOCAL_MFA=assumed` (the API refuses it outside
local and ci) a right password counts as two-step, so no phone is needed.
