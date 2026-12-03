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

- Motion is loaded through `LazyMotion` with its features in a separate chunk loaded after
  hydration (`lib/motion-features.ts`).
- zod is imported by name through `lib/zod.ts` (audit WEB-10).
- The home screen keeps per-card data fetches client-side and lazy (WP-04).
- The repository has no chart, data-grid or PDF-preview library. Charts are hand-written SVG or
  CSS, and PDFs open as presigned files. So there was no heavy client-only component to move
  behind `next/dynamic`.

## Left as findings (not cheap, or outside this item)

- **The console shell is about 145 KB gzip above the shared root.** It includes the sidebar,
  CommandPalette, Menu, Toaster, `motion/react` (LazyMotion, `m`), TanStack Query and next-intl's
  client.
  - The command palette (about 5 KB) could load on first Ctrl+K through `next/dynamic`. The gain is
    small and the shell tests drive the palette directly, so this is left as a follow-up.
- **`/fees/accounts/[accountId]` (347 KB) is the heaviest route.** The fee screens belong to wave
  F12-F, so they were not touched here. Split its request dialogs (concession, refund,
  cancellation) behind `next/dynamic` when fees is next changed.
- **`/students/[studentId]` (326 KB).** The student record's tabs could load per tab. Follow-up.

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
