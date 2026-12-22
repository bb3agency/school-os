# Web performance budgets: first-load JavaScript per route

Wave F12-J, 2026-11-17. Requirements: NFR-PERF-030..032 (docs/03 §3.71). Why it matters: office PCs
on slow or patchy lines (CLAUDE.md §10). Every kilobyte of JavaScript a screen needs before it
responds is downloaded, parsed and run on that PC.

## How it is measured

- Run `npm run build -w @schoolos/web`, then `make web-budgets`
  (`node scripts/check-web-budgets.mjs --report`). It needs no network and no new dependency.
- Next 16 with Turbopack no longer prints "First Load JS" in the build table, so the script reads
  the build's own manifests. A route's first-load JS is:
  - the `rootMainFiles` of `.next/build-manifest.json` (the framework and runtime chunks every
    page loads);
  - plus every chunk in `entryJSFiles` of the route's `page_client-reference-manifest.js` (its
    layouts, its page and the not-found boundary).
- Sizes are gzip bytes (`node:zlib`, level 9), which is what crosses the line. Raw sizes are about
  3.5 times larger.
- Route groups such as `(school)` are not in the URL. When two segment keys name one URL, the
  heavier one counts.
- Budgets live in `apps/web/perf-budgets.json`. Each route has `measured` (bytes at the last
  update) and `budget` (measured plus 10 %, rounded up). The shared root JS has its own budget.
- The check fails when:
  - a route is over its budget;
  - a built page has no budget (a new page adds its budget in the same change);
  - a budgeted route is no longer built (stale entry).
- CI runs it in the `e2e (1/2)` job right after `next build` (NFR-PERF-031). It is not part of
  `make check` because it needs a production build.
- Refresh the budgets with `node scripts/check-web-budgets.mjs --update` after `next build`. Lower
  budgets after a reduction. A raised budget needs a PR note saying which import grew and why
  (NFR-PERF-032).

Linux CI and a Windows workstation give the same chunk graph. The bytes can differ by a few tenths
of a percent, and the 10 % margin covers that.

## Measurements (2026-11-17, Windows 11 workstation, Next 16.4.3, 227 routes)

Shared root JS: 128.8 KB gzip (the floor; public pages such as `/v/[code]` load only this, 132.2 KB).

| Route | Before (KB gzip) | After (KB gzip) |
|---|---|---|
| `/[locale]/fees/accounts/[accountId]` | 353.0 | 347.2 |
| `/[locale]/students/[studentId]` | 331.4 | 325.6 |
| `/[locale]/ask/c/[conversationId]` | 317.1 | 317.2 |
| `/[locale]/ask` | 317.1 | 317.2 |
| `/[locale]/imports/[importId]/sheet` | 318.5 | 312.7 |
| `/[locale]/messages` | 317.9 | 312.1 |
| `/[locale]/messages/slips` | 317.9 | 312.1 |
| `/[locale]/messages/broadcasts/[broadcastId]` | 315.9 | 310.1 |
| `/[locale]/exports/enrolment-statistics` | 313.6 | 307.7 |
| `/[locale]/exports/scheme-packs` | 313.6 | 307.7 |
| `/[locale]` (school home) | 308.3 | 302.6 |
| `/[locale]/attendance` | 301.6 | 295.8 |
| `/[locale]/students` | 297.6 | 291.9 |
| `/[locale]/audit` | 292.2 | 251.6 |
| `/[locale]/platform` | 252.7 | 252.7 |

Over all 227 routes:

- the mean fell from 282.4 KB to 273.8 KB, and the median from 295.2 KB to 289.2 KB;
- 166 routes lost more than 5 KB, and 26 lost 40.6 KB (pages with no form validation, such as
  `/audit`, `/brief`, `/certificates`, `/fees/receipts` and `/findings/rules`);
- no route grew. The Ask pages grew by 0.1 KB because `NEW_CHAT_EVENT` now has its own module.

## What was reduced

**The console shell carried the Ask chat and zod into every page.** `SchoolShell` renders the Ask
sub-list in the sidebar (`AskRecents`). That list imported one constant (`NEW_CHAT_EVENT`) from
`features/ask/chat.tsx`, which pulled in:

- the chat controller;
- the answer parser (`answer.ts`);
- the SSE parser (`sse.ts`);
- through them, zod (about 34 KB gzip on its own).

All of it landed in the first-load JS of every school console route. The constant now lives in
`features/ask/events.ts`, and `chat.tsx` re-exports it. Pages that validate forms still load zod
on their own; pages that do not are 40.6 KB lighter.

**Already in place before F12** (checked, no change needed):

- Motion was loaded through `LazyMotion` (removed altogether in wave V1, below).
- zod is imported by name through `lib/zod.ts` (audit WEB-10).
- The home screen keeps per-card data fetches client-side and lazy (WP-04).
- The repository has no chart, data-grid or PDF-preview library. Charts are hand-written SVG or
  CSS, and PDFs open as presigned files. So there was no heavy client-only component to move
  behind `next/dynamic`.

## Left as findings (not cheap, or outside this item)

- **The console shell is about 145 KB gzip above the shared root.** It includes the sidebar,
  CommandPalette, Menu, Toaster, TanStack Query and next-intl's client. (Motion, 43 KB of it, left in
  wave V1.)
  - The command palette (about 5 KB) could load on first Ctrl+K through `next/dynamic`. The gain is
    small and the shell tests drive the palette directly, so this is left as a follow-up.
- **`/fees/accounts/[accountId]` (347 KB) is the heaviest route.** The fee screens belong to wave
  F12-F, so they were not touched here. Split its request dialogs (concession, refund,
  cancellation) behind `next/dynamic` when fees is next changed.
- **`/students/[studentId]` (326 KB).** The student record's tabs could load per tab. Follow-up.

## Wave V1-4 (2026-12-22): 100 KB off the everyday screens

| Route | Before (KB gzip) | After | Less |
|---|---|---|---|
| `/[locale]` (school home) | 335.3 | 231.3 | 104.0 |
| `/[locale]/students` | 319.9 | 232.3 | 87.5 |
| `/[locale]/students/[studentId]` | 353.0 | 256.3 | 96.6 |
| `/[locale]/students/new` | 334.6 | 232.5 | 102.1 |
| `/[locale]/attendance` | 326.9 | 238.3 | 88.5 |
| `/[locale]/marks` | 323.1 | 236.0 | 87.1 |
| `/[locale]/fees` | 312.6 | 225.6 | 87.0 |
| `/[locale]/fees/collect` | 337.9 | 249.7 | 88.2 |
| `/[locale]/fees/dues` | 337.3 | 247.9 | 89.4 |
| `/[locale]/fees/accounts/[accountId]` | 381.7 | 285.0 | 96.7 |
| `/[locale]/certificates` | 283.8 | 230.9 | 52.9 |
| `/[locale]/certificates/[certificateId]` | 313.2 | 226.4 | 86.8 |
| `/[locale]/imports` | 319.6 | 231.8 | 87.8 |
| `/[locale]/imports/[importId]` | 337.4 | 250.0 | 87.4 |
| `/[locale]/messages` | 344.6 | 246.4 | 98.2 |
| `/[locale]/tasks` | 320.1 | 233.6 | 86.5 |
| `/[locale]/documents` | 317.6 | 230.5 | 87.1 |
| `/[locale]/ask` | 346.8 | 294.0 | 52.7 |

Over all 247 routes the mean fell from 292.8 to 237.8 KB and the median from 314.1 to 235.7 KB; 72 routes lost 80 KB or more, 191 lost 40 KB or more, and none grew. Budgets of 239 routes are now the measured size + 2%; the other 8 (public link pages) did not change. Every route: the last section.

What went (docs/03 §3.153; found with the build's own source maps, module by module):

- **The Motion library, 43 KB on every console page**, for one panel. The notification panel now uses
  the Web Animations API like the other panels (FR-SHW-060).
- **zod, 34 KB, on 179 of 247 routes.** Most pages only have dialogs that are opened now and then. A
  form's rules are now a function (`schema={(z) => z.object({ … })}`), and the library is fetched when
  the dialog opens. Patterns live in `lib/patterns.ts`, rules in `schemas.ts` beside the data module,
  and the kept entries of attendance and marks are checked by `lib/shape.ts` (FR-SHW-061).
- **Whole screens carried by other screens**: the student list by fourteen of them (for the school's
  sections), the upload screen by the home page (FR-SHW-062).
- **A second and third copy of the router's link (13 KB)**, in the crash and not-found screens that
  come with every page (FR-SHW-062).

`apps/web/src/app/first-load.test.ts` names the import that would bring any of these back, without a
build. On a slow line the first page also waits for fewer answers in a row (FR-SHW-064).

Left:

- About 100 routes still carry zod (`node scripts/check-web-budgets.mjs --report`; the platform, compliance,
  breach, admissions and exam-schedule screens, `/findings`, `/ask` for its event stream). The same change fits
  each: give the form a function.
- next-intl parses its messages in the browser (about 8 KB). It can compile them during the build
  (`experimental.messages.precompile`), which is still experimental and changes how every text is read.

## Raised with a reason

- **Wave U2-3 (2026-12-03), six routes, 2% over what they measure now:** `/students/[studentId]`,
  `/messages/closures`, `/compliance/wellbeing`, `/compliance/wellbeing/referrals`, `/report-cards` and
  `/exam-schedule/[examId]`. Their native date inputs, long checkbox lists and pasted ids became the
  kit's `DateField`, `MultiSelect`, `Combobox` and `FileField` (docs/17 §4.6: 2 to 5 KB each, once a
  page). What is rare was taken out of the first load instead: the sheet imports of attendance and
  marks, a new exam, a new task and its edit fields, planning a parent-teacher meeting, and the
  date and file of a guardian's WhatsApp decision load when they are used; the student page no
  longer carries the whole flag screen, nor `/messages` the send panel.
- **Wave N1-7 (2026-12-03), 23 routes, 2% over what they measure now:** the sidebar that folds, the menu
  of the day and the search over receipts, certificates and documents are part of the shell every page
  has (about 1 KB), and these routes stood within 1.7 KB of their budget; the home page also got the
  Today card. What the search asks (`record-sources.ts`) loads with the first search, and the home page
  no longer carries the circulars' forms (`features/circulars/due.ts`). Loading the search box itself
  on the first Ctrl+K was tried and dropped: the first letters typed would be lost.
- **Wave N1 joined (2026-12-03), eight routes, 2% over what they measure now:** `/notices/[noticeId]`,
  `/students/new`, `/attendance`, `/staff-register`, `/settings/school`, `/fees/cheques`,
  `/settings/structure/promotions` and `/registers`, by 0.4 to 3 KB: the whole admission form, the half
  day and all classes, the paper settings, and the shell of N1-7. The list of problems
  (`features/findings/finding-pages.ts`) was taken out of the shared findings data, which had carried the
  validation library (35 KB) into the other screens that read it.

## Every route, wave V1-4 (2026-12-22)

"Before" was built with source maps on, which adds about 0.4 KB of comments a page.

| Route | Before (KB gzip) | After | Less |
|---|---|---|---|
| `/[locale]` | 335.3 | 231.3 | 104.0 |
| `/[locale]/[...rest]` | 165.9 | 155.6 | 10.2 |
| `/[locale]/about` | 177.2 | 166.7 | 10.5 |
| `/[locale]/account` | 275.4 | 222.5 | 52.9 |
| `/[locale]/admissions` | 328.0 | 277.3 | 50.6 |
| `/[locale]/admissions/board` | 309.5 | 220.2 | 89.3 |
| `/[locale]/admissions/enquiries/[enquiryId]` | 322.2 | 270.3 | 51.8 |
| `/[locale]/admissions/reports` | 320.5 | 231.2 | 89.3 |
| `/[locale]/admissions/settings` | 310.3 | 221.0 | 89.3 |
| `/[locale]/admissions/today` | 328.0 | 277.3 | 50.6 |
| `/[locale]/apaar` | 326.4 | 229.4 | 96.9 |
| `/[locale]/apaar/students/[studentId]` | 324.4 | 270.5 | 53.9 |
| `/[locale]/ask` | 346.8 | 294.0 | 52.7 |
| `/[locale]/ask/c/[conversationId]` | 346.8 | 294.0 | 52.7 |
| `/[locale]/ask/gaps` | 330.6 | 276.8 | 53.8 |
| `/[locale]/ask/history` | 322.0 | 269.3 | 52.7 |
| `/[locale]/ask/memory` | 323.0 | 270.3 | 52.7 |
| `/[locale]/ask/search` | 320.4 | 268.0 | 52.5 |
| `/[locale]/ask/verified` | 326.5 | 274.6 | 52.0 |
| `/[locale]/attendance` | 326.9 | 238.3 | 88.5 |
| `/[locale]/attendance-eligibility` | 327.9 | 275.0 | 52.9 |
| `/[locale]/attendance-eligibility/condonations` | 320.5 | 267.6 | 52.9 |
| `/[locale]/attendance-eligibility/letters` | 316.3 | 263.4 | 52.9 |
| `/[locale]/audit` | 279.6 | 226.7 | 52.9 |
| `/[locale]/audit/verify` | 271.2 | 218.4 | 52.9 |
| `/[locale]/break-glass` | 317.2 | 264.2 | 52.9 |
| `/[locale]/break-glass/[grantId]` | 317.2 | 264.2 | 52.9 |
| `/[locale]/brief` | 273.2 | 220.3 | 52.9 |
| `/[locale]/certificates` | 283.8 | 230.9 | 52.9 |
| `/[locale]/certificates/[certificateId]` | 313.2 | 226.4 | 86.8 |
| `/[locale]/certificates/tc-requests` | 324.9 | 271.9 | 53.0 |
| `/[locale]/change-requests` | 312.7 | 224.2 | 88.5 |
| `/[locale]/change-requests/[changeRequestId]` | 321.6 | 268.0 | 53.6 |
| `/[locale]/change-requests/new` | 325.9 | 273.6 | 52.3 |
| `/[locale]/choose-school` | 187.4 | 177.1 | 10.3 |
| `/[locale]/circulars` | 312.8 | 225.7 | 87.1 |
| `/[locale]/circulars/[documentId]` | 329.7 | 277.0 | 52.7 |
| `/[locale]/completeness` | 315.2 | 228.0 | 87.2 |
| `/[locale]/compliance` | 325.7 | 272.8 | 53.0 |
| `/[locale]/compliance/acknowledge` | 310.8 | 223.3 | 87.5 |
| `/[locale]/compliance/checks` | 323.9 | 271.0 | 53.0 |
| `/[locale]/compliance/committees` | 323.3 | 270.3 | 53.0 |
| `/[locale]/compliance/committees/[committeeId]` | 326.5 | 273.6 | 52.9 |
| `/[locale]/compliance/committees/[committeeId]/meetings/[meetingId]` | 308.8 | 255.5 | 53.3 |
| `/[locale]/compliance/inspection` | 319.7 | 232.7 | 86.9 |
| `/[locale]/compliance/policies` | 322.9 | 270.0 | 52.9 |
| `/[locale]/compliance/policies/[policyId]` | 323.8 | 270.8 | 52.9 |
| `/[locale]/compliance/policies/templates` | 304.3 | 217.2 | 87.1 |
| `/[locale]/compliance/wellbeing` | 326.5 | 273.6 | 52.9 |
| `/[locale]/compliance/wellbeing/referrals` | 325.9 | 272.6 | 53.3 |
| `/[locale]/consents` | 325.9 | 227.7 | 98.2 |
| `/[locale]/dev/ui` | 287.8 | 278.0 | 9.8 |
| `/[locale]/documents` | 317.6 | 230.5 | 87.1 |
| `/[locale]/documents/[documentId]` | 334.3 | 280.3 | 54.0 |
| `/[locale]/documents/[documentId]/sheet` | 283.1 | 229.4 | 53.7 |
| `/[locale]/documents/new` | 326.6 | 272.2 | 54.4 |
| `/[locale]/exam-schedule` | 316.7 | 263.8 | 52.9 |
| `/[locale]/exam-schedule/[examId]` | 314.1 | 227.0 | 87.1 |
| `/[locale]/exam-schedule/plans/[planId]` | 315.2 | 262.3 | 52.9 |
| `/[locale]/exam-schedule/rooms` | 316.7 | 263.8 | 52.9 |
| `/[locale]/exports` | 317.2 | 229.5 | 87.7 |
| `/[locale]/exports/[exportId]` | 311.6 | 223.7 | 87.9 |
| `/[locale]/exports/enrolment-statistics` | 337.7 | 237.1 | 100.6 |
| `/[locale]/exports/new/precheck` | 310.8 | 258.0 | 52.8 |
| `/[locale]/exports/new/student-list` | 310.3 | 257.5 | 52.8 |
| `/[locale]/exports/scheme-packs` | 337.7 | 237.1 | 100.6 |
| `/[locale]/features` | 177.6 | 167.2 | 10.4 |
| `/[locale]/fees` | 312.6 | 225.6 | 87.0 |
| `/[locale]/fees/accounts/[accountId]` | 381.7 | 285.0 | 96.7 |
| `/[locale]/fees/addons` | 280.2 | 227.3 | 52.9 |
| `/[locale]/fees/approvals` | 310.8 | 224.0 | 86.8 |
| `/[locale]/fees/autopay` | 319.3 | 232.4 | 86.9 |
| `/[locale]/fees/before-exams` | 322.1 | 267.8 | 54.3 |
| `/[locale]/fees/cheques` | 319.9 | 233.0 | 86.9 |
| `/[locale]/fees/collect` | 337.9 | 249.7 | 88.2 |
| `/[locale]/fees/daily` | 326.0 | 239.1 | 86.9 |
| `/[locale]/fees/dues` | 337.3 | 247.9 | 89.4 |
| `/[locale]/fees/financing` | 323.5 | 236.7 | 86.8 |
| `/[locale]/fees/left-with-dues` | 278.9 | 225.9 | 52.9 |
| `/[locale]/fees/promises` | 325.1 | 238.2 | 86.9 |
| `/[locale]/fees/receipts` | 286.9 | 234.0 | 52.9 |
| `/[locale]/fees/receipts/[receiptId]` | 319.8 | 230.8 | 89.0 |
| `/[locale]/fees/reconcile` | 321.9 | 269.0 | 52.9 |
| `/[locale]/fees/reconcile/online` | 317.8 | 264.9 | 52.9 |
| `/[locale]/fees/reports` | 289.7 | 235.7 | 54.0 |
| `/[locale]/fees/reports/[report]` | 289.7 | 235.7 | 54.0 |
| `/[locale]/fees/setup` | 326.0 | 273.1 | 52.9 |
| `/[locale]/fees/siblings` | 319.4 | 266.5 | 52.9 |
| `/[locale]/fees/sponsors` | 316.5 | 229.6 | 86.9 |
| `/[locale]/fees/sponsors/[sponsorId]` | 323.5 | 236.7 | 86.9 |
| `/[locale]/fees/tax-certificates` | 320.1 | 233.3 | 86.9 |
| `/[locale]/findings` | 325.9 | 273.2 | 52.7 |
| `/[locale]/findings/[findingId]` | 315.4 | 262.6 | 52.8 |
| `/[locale]/findings/calendar` | 322.2 | 269.1 | 53.1 |
| `/[locale]/findings/fix-letters` | 319.0 | 266.0 | 53.0 |
| `/[locale]/findings/readiness` | 336.5 | 282.4 | 54.1 |
| `/[locale]/findings/readiness/[studentId]` | 276.7 | 223.8 | 52.9 |
| `/[locale]/findings/readiness/apaar-board` | 280.1 | 226.3 | 53.8 |
| `/[locale]/findings/readiness/follow-ups` | 321.3 | 268.4 | 52.9 |
| `/[locale]/findings/rules` | 274.7 | 221.8 | 52.9 |
| `/[locale]/findings/runs/[runId]` | 312.1 | 224.3 | 87.8 |
| `/[locale]/findings/udise-corrections` | 320.0 | 267.0 | 52.9 |
| `/[locale]/findings/udise-corrections/[requestId]` | 320.0 | 267.0 | 52.9 |
| `/[locale]/findings/udise-todo` | 312.5 | 225.6 | 87.0 |
| `/[locale]/flags` | 321.9 | 233.5 | 88.4 |
| `/[locale]/flags/[flagId]` | 322.0 | 269.1 | 52.9 |
| `/[locale]/follow-up-counts` | 309.3 | 222.1 | 87.2 |
| `/[locale]/forgot-password` | 196.7 | 186.9 | 9.8 |
| `/[locale]/go-live` | 272.5 | 219.6 | 52.9 |
| `/[locale]/hpc` | 319.0 | 231.9 | 87.1 |
| `/[locale]/hpc/setup` | 316.7 | 228.3 | 88.4 |
| `/[locale]/imports` | 319.6 | 231.8 | 87.8 |
| `/[locale]/imports/[importId]` | 337.4 | 250.0 | 87.4 |
| `/[locale]/imports/[importId]/sheet` | 343.2 | 255.8 | 87.4 |
| `/[locale]/marks` | 323.1 | 236.0 | 87.1 |
| `/[locale]/marks/board-marks` | 276.8 | 223.9 | 52.9 |
| `/[locale]/marks/second-exam` | 279.2 | 226.3 | 52.9 |
| `/[locale]/messages` | 344.6 | 246.4 | 98.2 |
| `/[locale]/messages/broadcasts/[broadcastId]` | 330.2 | 242.4 | 87.8 |
| `/[locale]/messages/closures` | 333.6 | 235.3 | 98.3 |
| `/[locale]/messages/numbers` | 316.9 | 262.9 | 54.0 |
| `/[locale]/messages/reach` | 314.5 | 226.0 | 88.6 |
| `/[locale]/messages/slips` | 344.6 | 246.4 | 98.2 |
| `/[locale]/no-access` | 185.7 | 175.4 | 10.3 |
| `/[locale]/notices` | 313.9 | 226.8 | 87.1 |
| `/[locale]/notices/[noticeId]` | 339.5 | 270.1 | 69.4 |
| `/[locale]/notifications` | 270.6 | 217.7 | 52.9 |
| `/[locale]/platform` | 279.3 | 222.3 | 57.0 |
| `/[locale]/platform/account` | 233.9 | 212.4 | 21.4 |
| `/[locale]/platform/announcements` | 274.4 | 253.0 | 21.4 |
| `/[locale]/platform/audit` | 280.0 | 223.9 | 56.1 |
| `/[locale]/platform/break-glass` | 282.5 | 262.3 | 20.2 |
| `/[locale]/platform/break-glass/open` | 226.8 | 205.3 | 21.4 |
| `/[locale]/platform/drills` | 279.1 | 257.9 | 21.1 |
| `/[locale]/platform/drills/restore/[drillId]` | 272.2 | 215.4 | 56.8 |
| `/[locale]/platform/flags` | 282.5 | 262.3 | 20.2 |
| `/[locale]/platform/fleet` | 278.5 | 257.0 | 21.5 |
| `/[locale]/platform/fleet/[deploymentId]` | 272.5 | 251.1 | 21.4 |
| `/[locale]/platform/groups` | 275.8 | 254.0 | 21.7 |
| `/[locale]/platform/groups/[groupId]` | 293.6 | 273.1 | 20.5 |
| `/[locale]/platform/incidents` | 278.2 | 256.8 | 21.4 |
| `/[locale]/platform/incidents/[incidentId]` | 284.3 | 262.9 | 21.4 |
| `/[locale]/platform/invoices` | 297.7 | 274.9 | 22.8 |
| `/[locale]/platform/invoices/[invoiceId]` | 289.8 | 268.3 | 21.5 |
| `/[locale]/platform/jobs/[jobId]` | 229.4 | 208.0 | 21.4 |
| `/[locale]/platform/operators` | 278.6 | 257.2 | 21.3 |
| `/[locale]/platform/plans` | 297.7 | 274.9 | 22.8 |
| `/[locale]/platform/provision` | 271.7 | 250.4 | 21.4 |
| `/[locale]/platform/schools` | 279.3 | 222.3 | 57.0 |
| `/[locale]/platform/schools/[schoolId]` | 309.9 | 288.6 | 21.3 |
| `/[locale]/platform/sign-in` | 198.9 | 188.2 | 10.7 |
| `/[locale]/platform/sign-in/confirm` | 198.9 | 188.2 | 10.7 |
| `/[locale]/platform/sign-in/new-password` | 198.9 | 188.2 | 10.7 |
| `/[locale]/platform/sign-in/set-up-two-step` | 198.9 | 188.2 | 10.7 |
| `/[locale]/platform/sign-in/two-step` | 198.9 | 188.2 | 10.7 |
| `/[locale]/platform/subscriptions` | 297.7 | 274.9 | 22.8 |
| `/[locale]/platform/subscriptions/[subscriptionId]` | 278.1 | 256.7 | 21.4 |
| `/[locale]/platform/support` | 284.2 | 262.8 | 21.4 |
| `/[locale]/platform/support/[ticketId]` | 284.2 | 262.8 | 21.4 |
| `/[locale]/platform/usage` | 278.5 | 256.9 | 21.6 |
| `/[locale]/platform/whatsapp-relay` | 274.5 | 253.0 | 21.5 |
| `/[locale]/pricing` | 178.9 | 168.5 | 10.4 |
| `/[locale]/privacy/breaches` | 276.4 | 223.5 | 52.9 |
| `/[locale]/privacy/breaches/[breachId]` | 326.0 | 273.2 | 52.8 |
| `/[locale]/privacy/breaches/[breachId]/drafts/[draft]/print` | 270.0 | 217.1 | 52.9 |
| `/[locale]/privacy/breaches/new` | 307.4 | 254.6 | 52.8 |
| `/[locale]/privacy/holds` | 323.4 | 270.5 | 53.0 |
| `/[locale]/privacy/notices` | 324.4 | 271.5 | 53.0 |
| `/[locale]/privacy/notices/[noticeId]/delivery` | 276.9 | 224.0 | 52.9 |
| `/[locale]/privacy/notices/whatsapp` | 276.9 | 224.0 | 52.9 |
| `/[locale]/privacy/readiness` | 320.3 | 267.2 | 53.1 |
| `/[locale]/privacy/requests` | 280.7 | 227.0 | 53.8 |
| `/[locale]/privacy/requests/[requestId]` | 324.4 | 270.7 | 53.6 |
| `/[locale]/privacy/requests/new` | 316.4 | 263.5 | 52.9 |
| `/[locale]/ptm` | 314.3 | 225.8 | 88.4 |
| `/[locale]/ptm/[ptmId]` | 326.4 | 271.5 | 54.9 |
| `/[locale]/register-photos` | 282.3 | 229.4 | 52.9 |
| `/[locale]/register-photos/[batchId]` | 288.0 | 235.1 | 52.9 |
| `/[locale]/register-photos/[batchId]/next` | 336.8 | 276.0 | 60.7 |
| `/[locale]/register-photos/items/[itemId]` | 336.8 | 276.0 | 60.7 |
| `/[locale]/registers` | 272.6 | 219.7 | 52.9 |
| `/[locale]/report-cards` | 327.9 | 240.8 | 87.1 |
| `/[locale]/report-cards/schemes` | 319.5 | 231.2 | 88.3 |
| `/[locale]/security` | 178.6 | 168.2 | 10.4 |
| `/[locale]/set-password` | 198.1 | 188.1 | 10.0 |
| `/[locale]/settings/ai-data` | 270.6 | 217.7 | 52.9 |
| `/[locale]/settings/billing` | 278.1 | 225.2 | 52.9 |
| `/[locale]/settings/consent-purposes` | 315.2 | 262.2 | 52.9 |
| `/[locale]/settings/data-export` | 313.3 | 226.3 | 87.0 |
| `/[locale]/settings/disclosure` | 331.2 | 278.3 | 52.9 |
| `/[locale]/settings/fees` | 313.8 | 225.3 | 88.5 |
| `/[locale]/settings/fees/financing` | 313.9 | 261.0 | 52.9 |
| `/[locale]/settings/payments` | 310.6 | 257.8 | 52.9 |
| `/[locale]/settings/payments/callback` | 304.2 | 217.2 | 87.0 |
| `/[locale]/settings/privacy` | 313.9 | 260.2 | 53.7 |
| `/[locale]/settings/retention` | 310.4 | 257.5 | 52.9 |
| `/[locale]/settings/school` | 323.9 | 271.7 | 52.2 |
| `/[locale]/settings/structure` | 326.1 | 273.3 | 52.8 |
| `/[locale]/settings/structure/calendar` | 317.9 | 263.8 | 54.1 |
| `/[locale]/settings/structure/promotions` | 313.4 | 225.1 | 88.3 |
| `/[locale]/settings/structure/subject-teachers` | 311.9 | 223.9 | 88.1 |
| `/[locale]/settings/structure/subjects` | 321.3 | 266.9 | 54.4 |
| `/[locale]/settings/structure/years/[yearId]/promotions` | 323.3 | 269.0 | 54.3 |
| `/[locale]/settings/tally` | 312.9 | 260.0 | 52.9 |
| `/[locale]/settings/tally/ledgers` | 316.2 | 263.2 | 53.0 |
| `/[locale]/settings/tally/vouchers` | 318.0 | 231.0 | 86.9 |
| `/[locale]/settings/upi` | 275.9 | 223.0 | 52.9 |
| `/[locale]/settings/users` | 316.8 | 228.8 | 88.0 |
| `/[locale]/settings/users/[userId]` | 318.3 | 265.5 | 52.8 |
| `/[locale]/settings/users/list` | 316.6 | 228.7 | 87.9 |
| `/[locale]/settings/users/new` | 315.8 | 262.9 | 52.8 |
| `/[locale]/settings/whatsapp` | 319.4 | 230.6 | 88.8 |
| `/[locale]/sign-in` | 198.9 | 188.2 | 10.7 |
| `/[locale]/sign-in/confirm` | 198.9 | 188.2 | 10.7 |
| `/[locale]/sign-in/new-password` | 198.9 | 188.2 | 10.7 |
| `/[locale]/sign-in/set-up-two-step` | 198.9 | 188.2 | 10.7 |
| `/[locale]/sign-in/two-step` | 198.9 | 188.2 | 10.7 |
| `/[locale]/signed-out` | 171.5 | 161.3 | 10.3 |
| `/[locale]/staff-register` | 323.9 | 271.1 | 52.9 |
| `/[locale]/staff-register/[staffId]` | 320.5 | 267.6 | 52.9 |
| `/[locale]/staff-register/safety` | 314.1 | 226.1 | 88.0 |
| `/[locale]/staff-register/settings` | 307.2 | 219.3 | 88.0 |
| `/[locale]/staff-register/trainings` | 322.6 | 269.7 | 52.9 |
| `/[locale]/staff-register/trainings/[trainingId]` | 308.4 | 220.4 | 88.0 |
| `/[locale]/students` | 319.9 | 232.3 | 87.5 |
| `/[locale]/students/[studentId]` | 353.0 | 256.3 | 96.6 |
| `/[locale]/students/[studentId]/certificates/new` | 318.4 | 231.5 | 86.8 |
| `/[locale]/students/board-candidates` | 276.3 | 223.4 | 52.9 |
| `/[locale]/students/new` | 334.6 | 232.5 | 102.1 |
| `/[locale]/students/senior-precheck` | 274.5 | 221.6 | 52.9 |
| `/[locale]/students/senior-streams` | 272.6 | 219.7 | 52.9 |
| `/[locale]/students/senior-subjects` | 276.6 | 223.8 | 52.9 |
| `/[locale]/support` | 315.2 | 262.5 | 52.7 |
| `/[locale]/support-sign-in` | 187.4 | 177.1 | 10.3 |
| `/[locale]/support/[ticketId]` | 315.2 | 262.5 | 52.7 |
| `/[locale]/tasks` | 320.1 | 233.6 | 86.5 |
| `/[locale]/welcome` | 178.6 | 168.2 | 10.4 |
| `/[locale]/year-end` | 314.3 | 228.1 | 86.2 |
| `/[locale]/year-end/progression` | 315.7 | 227.5 | 88.2 |
| `/_global-error` | 132.2 | 132.0 | 0.1 |
| `/_not-found` | 132.2 | 132.0 | 0.1 |
| `/d/[key]` | 132.2 | 132.0 | 0.1 |
| `/p/expired` | 132.2 | 132.0 | 0.1 |
| `/p/paid` | 132.2 | 132.0 | 0.1 |
| `/p/view` | 132.2 | 132.0 | 0.1 |
| `/v` | 132.2 | 132.0 | 0.1 |
| `/v/[code]` | 132.2 | 132.0 | 0.1 |
