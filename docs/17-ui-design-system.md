# 17 · UI Design System (web)

| Field            | Value                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Version          | 1.8 · 2026-12-03                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| Changes          | 1.8 (2026-12-03, waves U1 and U2; D113): form parts (§4.6), charts (§4.6a), data display and feedback (§4.7), the shared motion layer (§5.5), and every feature screen moved to them. 1.7 (2026-11-20, wave F13-5; NFR-A11Y-011..013): sticky record headers (`PageHeader sticky`, `StickyHeader`; §4, §5) on the student, staff member and enquiry pages; `/dev/ui` shows the v1.0 components under a "Demo data / Worst case" switch; the remaining first-`DataTable` lists and the promises and Autopay lists moved to `DataTableV2`; §8 lists the screens still to move. 1.6 (2026-11-02): §5.6 the pricing page shows the published ADR-0038 catalogue before GST (owner decision 2026-11-02; replaces "never a price"). 1.5 (2026-11-01, wave R3-2F): §5.10 status moved to built (R3-1A..D, 2026-10-21; `/rte` stays designed); open items per wave listed (browser acceptance, e2e journeys); R3-2F built (Playwright journeys and axe, D47, D48 "Reopen" card); consent forms in English while `SOS_TELUGU_ENABLED` is off (D47) and the read-only closed incident with a two-operator reopen (D48), both built in R3-2F (ADR-0054). 1.4 (2026-10-21, planned): §5.10 R3 screens (privacy requests and complaints, notices, privacy contact and record classes, consent purposes and register, breach register, CBSE disclosure editor and public page, RTE register (not scheduled), portal calendar). 1.3: follow-ups (§5.8 "Follow-ups as built"): change-request "Waiting for me" and "Asked by me" tabs, one column per board or portal on board readiness, the fees "More" menus on controlled dialogs (no hidden triggers), one anchor offset on the marketing pages (no `scroll-mt` under the root's scroll padding), previous/next row in register-photo review, upload progress on /documents/new. 1.2: mobile pass (§5.7 "Mobile pass as built"): the phone bottom bar steps aside for the on-screen keyboard; docked bars (`SaveBar`, the bulk bar, the Ask composer) stand on it (`--dock-offset`); WCAG 2.4.11 scroll padding for the console bars; menus and popovers stay on screen; the palette stays at the top on phones; `SaveBar` `placement`, `SegmentedControl` full width on phones, `Pagination` thumb row, `DataTableV2` selection on phones and `noResultsState`, controlled `ActionDialog`/`FormDialog`, `HeroFigure`, `printer` icon; Lenis off on touch screens; the blue AI gradient tokens removed (the Ask panel is the accent tint). 1.1: page wave (operator console, public, marketing, session pages): Direction B "Register paper" on the marketing site and the parent and verification pages (§5.6, §5.8); line-interior illustrations in `public/illustrations` with `Illustration` and `EmptyState illustration` (§5.6); Lenis smooth wheel scrolling on the home page only, with its dependency check (§5.6); operator console lists on `DataTableV2` with filters in the toolbar, SOS Figures for money and times, a 2px amber marker on the operator chrome (§5.2); plain `MinimalShell`; `/dev/ui` shows the v1.0 components, figures, Register paper and every illustration. 1.0: "Quiet ledger" (owner decisions 2026-10-18; docs/research/2026-10-ui/report.md §6.1, §12): OKLCH warm neutral tokens behind the same names, one ink-blue accent, fixed status colours, one flat canvas (no gradient), hairline cards with shadows only on overlays, SOS Figures (Inter digits and ₹, tabular) for numbers, sentence-case group labels, density toggle (§3.4), wordmark (§3.5); shell: 240/56px sidebar, 48px top bar with "Where you are", Ctrl/⌘+K command palette, preferences menu, Ctrl+\ compact sidebar, phone bottom bars for teachers and principals, dark neutral operator chrome with amber (§5.2, §5.9); plain PageHeader; new components Menu, Popover, Drawer, Toaster, Pagination, ErrorSummary, Steps, SaveBar, FilterChips, Kbd, DataTableV2, CommandPalette (§4); page recipe for the redesign wave (§5); contrast table recomputed from OKLCH (§7). 0.9: mobile and touch (§5.7): breakpoints, 44px touch targets on coarse pointers, stacked record lists and reflowing field tables below 640px, dialogs as bottom sheets, safe areas, keyboard-safe composer, tap to edit in the sheet grid, tap citations. 0.8: calmer app (design-research review, owner decisions): solid tinted status pills instead of gradients (§4, §7); a near-neutral canvas behind dense record screens, chosen once by the shell (§3.2); separate app and marketing radius scales (§3); "Ask on WhatsApp" beside "Talk to us" (`SOS_PUBLIC_WHATSAPP_NUMBER`) and the pricing page as a packaging explainer without prices (§5.6); consequence line in decision dialogs and numeric table columns (§4). 0.7: fixes from the review of the motion and marketing work: reveals use the Web Animations API with a root margin (never stuck hidden at high zoom, shown at once for keyboard focus), the phone menu closes when focus or a click leaves it, fading panels are `inert`, Motion features load after hydration, the marketing press feedback respects reduced motion and focus clears the sticky header; e2e for every public page. 0.6: §5.6 public marketing pages (layout, settings, reveal pattern, dedicated hosts); §5.5 motion (tokens shared with Motion, CSP-safe pattern, what moves and what never does, reduced motion), §3.1 type scale and weights for PP Mori, §2 rule 6, component states (Button loading, dialog exits). 0.5: §5.4 English first, Telugu hidden behind `SOS_TELUGU_ENABLED` (ADR-0036); §2 rules 2 and 8, §3 fonts. 0.4: §5.3 Ask chat patterns (anatomy, motion tokens, reduced motion, a11y), sidebar sub-lists (`sub`, `subActivePattern`). 0.3: §5.2 one sidebar (the icon rail and the separate list panel are gone): anatomy, compact mode, drawer, themes, a11y; §7 sidebar contrast pairs. 0.2: §5.1 responsive layout (spacing scale, menu drawer, TableScroll, dialogs, checks). 0.1: new document: tokens, fonts, primitives, shells, do/don't, contrast table (UI refresh foundation) |
| Requirements     | NFR-A11Y-001 (WCAG 2.2 AA), NFR-I18N-001 (English; Telugu hidden while `SOS_TELUGU_ENABLED` is off, ADR-0036), SEC-010 (CSP, self-hosted assets)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| Related          | 02-PRD §8 (UX principles), 13 §5 (TypeScript/Next.js standards), CLAUDE.md §10                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| Code             | `apps/web/src/app/globals.css` (tokens), `apps/web/src/components/ui/` (primitives, exported from `index.ts`), `apps/web/src/components/console/` (CommandPalette, DataTableV2), `apps/web/src/components/form/` (fields and choosers, §4.6), `apps/web/src/components/shell/` (shells)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| Living reference | `/dev/ui`: every primitive and variant with synthetic content, and the v1.0 components (`DataTableV2`, `Pagination`, `FilterChips`, `ErrorSummary`, `SaveBar`, `Steps`, `ActionDialog`, `HeroFigure`) under a "Demo data / Worst case" switch (`features/dev-ui/WorstCaseReference.tsx`). Local development only (`features/dev-ui/enabled.ts`: `next dev` on this computer; a 404 everywhere else)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |

---

## 1. The look in one paragraph

**Quiet ledger** (v1.0, owner decision 2026-10-18). One **flat warm near-white canvas**
(`oklch(0.985 0.002 85)`) everywhere, dashboards included; content sits on **white surfaces
with a hairline border** and no shadow. Shadows exist only on things that float: popovers,
menus, the command palette, dialogs, drawers and toasts. Greys are warm and low in chroma
(hue 85). There is **one accent, ink blue** `oklch(0.50 0.13 258)` (#2f62ac): links, focus,
the current navigation item, selection and info. Status colours are fixed and independent of
the accent (success green, warning amber, danger red), always with text or an icon. The
primary button stays **near-black** (one per view). Text is PP Mori (two weights, 400 and
600); **figures** (amounts, counts, KPIs, numeric cells) use **SOS Figures**, Inter's
tabular digits and ₹ mapped into the sans, so columns line up; Instrument Serif is kept for
one page-level hero figure or a marketing headline only. Group labels are sentence case,
12px, semibold; JetBrains Mono is for IDs only (admission number, PEN, receipt number).
Navigation is **one grouped sidebar** (240px, compact 56px) plus a **48px top bar** with
"Where you are", **Ctrl/⌘+K "Search or jump to"** and a preferences menu (row density). Every
page starts with a **plain header row** (title, status, one line, actions). The operator
console (`/platform`) has **dark neutral chrome with amber markers** so operators always know
they are in the control plane. Motion is subtle (150-200ms, transform and opacity) and off
under reduced motion. Light theme only.

## 2. Hard rules (never traded for looks)

1. **WCAG 2.2 AA.** Text 4.5:1 (3:1 for large text and UI boundaries). Every token pair a primitive
   uses is listed in §7 and recomputed by `components/ui/tokens.test.ts`; add a row there when you add
   a pair. Gradients are checked at their **lightest** stop. Focus is always visible (3px ring,
   `--color-focus`, the accent; amber on the operator chrome). Colour is never the only
   signal: pills carry text, rings carry a number, the switch knob moves.
2. **Telugu (only while it is switched on, §5.4).** Noto Sans Telugu is then the fallback of the
   sans and mono stacks, `:lang(te)` keeps the taller line height, and the serif display and mono
   eyebrow switch back to the sans with normal spacing in Telugu (`.font-display:lang(te)`,
   `.eyebrow:lang(te)`). Never set tight line heights or letter-spacing on text that may be
   Telugu: data (a name copied from a register) can still be in Telugu script.
3. **CSP (SEC-010).** No `style` attributes, no external resources. Colours come from classes;
   SVG geometry uses presentation attributes (`strokeDashoffset`, `points`), which CSP allows.
   Fonts are self-hosted (`@fontsource` packages and the licensed PP Mori WOFF2 files; `font-src 'self'`).
4. **Baseline Widely Available** only (CLAUDE.md §10). Used: `oklch()` colours, CSS gradients, `:has()` (segmented
   control, drawer scroll lock), `:modal`, native `<dialog>`, `<details>`, `accent-color`,
   `env()`, `dvh` (after a `vh` fallback), `@media (prefers-reduced-motion)`,
   `@media (forced-colors)`, `:where()` (the `collapsed:` variant), `inert` (via the modal
   dialog). With a fallback: `scrollbar-width` / `scrollbar-color` / `scrollbar-gutter` (the
   `scrollbar-quiet` utility on the sidebar menu; a browser without them keeps its own scrollbar,
   and the compact rail's icons stay centred either way). Not used: `backdrop-filter` (slow office PCs), anchor positioning,
   container queries, `appearance: base-select`.
5. **Print.** Gradients, shadows and tints disappear; cards print as plain bordered boxes; chrome
   (`data-print="hide"`) is hidden; A4 margins; Telugu line height 1.8.
6. **Motion.** Few, short motions on transform and opacity only, from the shared tokens (§5.5):
   press feedback, dialog and drawer enter/exit, the command palette, menus and popovers, the
   bulk bar and toasts, the notification panel, live alerts, a changed KPI number, content
   replacing a skeleton, the skeleton shimmer and the Ask chat (§5.3).
   Never on page load, keyboard navigation, tables or high-frequency actions. Under
   `prefers-reduced-motion` nothing moves (Motion keeps opacity fades only). No `style`
   attribute is ever server-rendered (§5.5, CSP). The sidebar's compact switch is instant (no
   width animation). The public marketing pages (§5.6) add a one-time illustration entrance and
   scroll reveals on the same tokens and CSP pattern.
7. **`cn()` joins classes, it does not merge them.** A `className` can add spacing, width or
   layout, but it cannot reliably override a colour, padding or radius the component already sets
   (CSS order decides, not class order). Use the variant, size, `tone` or `padding` props instead,
   or ask for a new variant.
8. **English first (ADR-0036).** With `SOS_TELUGU_ENABLED` off (the default) a screen shows no
   Telugu at all: no language switch, no Telugu label, field, column, option, preview or font.
   Hide Telugu through `useTeluguEnabled()` (§5.4), never by deleting it.

## 3. Tokens (`globals.css`, Tailwind v4 `@theme`)

Use them as Tailwind utilities (`bg-surface`, `text-ink-muted`, `border-border`, `bg-accent-soft`,
`rounded-xl`, `num`). Values are `oklch()` (Baseline widely available); `tokens.test.ts`
converts each to sRGB and re-checks every pair in §7. Old names still work and point at the
new values (`primary` and `brand` are the accent, `canvas-from/via/to` and `canvas-neutral`
are the canvas).

| Group    | Tokens (value)                                                                                                                                                                                                                                                                                                       | Use                                                                                                    |
| -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Canvas   | `canvas` oklch(0.985 0.002 85) #fbfaf9; aliases `canvas-from`, `canvas-via`, `canvas-to`, `canvas-neutral`                                                                                                                                                                                                           | The body; the school sidebar and top bar sit on it                                                     |
| Surfaces | `surface` white; `surface-muted` 0.97 0.003 85 (table header, filled inputs, dialog footers); `surface-sunken` 0.955 0.005 85 (segmented track, sidebar hover); `surface-hover` 0.955 0.004 85 (row hover)                                                                                                           | Cards, panels, controls                                                                                |
| Borders  | `border` 0.92 0.004 85 (hairline, decorative); `border-soft` 0.86 0.008 85 (secondary buttons); `border-control` 0.62 0.006 85 (inputs, checkboxes, switch: 3:1); `border-strong` (legacy)                                                                                                                           |                                                                                                        |
| Ink      | `ink` 0.22 0.006 85 #1c1a17; `ink-muted` 0.45 0.008 85 #575550; `ink-subtle` 0.53 0.008 85 #6e6b67                                                                                                                                                                                                                   | Body, secondary, notes and group labels                                                                |
| Action   | `action` (= ink), `action-hover`, `on-action`                                                                                                                                                                                                                                                                        | The near-black primary button (one per view)                                                           |
| Accent   | `accent` 0.50 0.13 258 #2f62ac; `accent-strong` 0.40 0.11 258 (hover, selected text); `accent-soft` 0.95 0.025 258 (current nav item, selected rows, chips); `on-accent`. Aliases `primary`, `primary-hover`, `primary-soft`, `brand`, `brand-strong`, `focus`, `chart-1`                                            | Links, focus ring, current item, selection, info. Never a second accent                                |
| Status   | `success` 0.52 0.12 150 (graphics), `success-ink` 0.40 0.10 150 on `success-soft` 0.95 0.04 150; `warning-ink` 0.50 0.10 65 on `warning-soft` 0.95 0.05 70; `danger` 0.53 0.19 27 on `danger-soft`; `info-ink`/`info-soft` (the accent); `positive-*` (= success); `violet-*`, `teal-*` (Review and Done pills only) | Pills, alerts, toasts, error summary                                                                   |
| AI       | none of its own: `accent-soft` with an `info-border` hairline and `ink` text                                                                                                                                                                                                                                         | The Ask panel (`AiPanel`), the Ask composer and the assistant mark are on the accent tint; no gradient |
| Charts   | `chart-1` accent, `chart-2` amber, `chart-3` teal, `chart-4` violet, `chart-track`                                                                                                                                                                                                                                   | Series colours (3:1 on white)                                                                          |
| Operator | `platform` 0.22 0.01 85 (dark neutral), `platform-hover`, `platform-ink`, `platform-muted`, `platform-accent` amber 0.86 0.15 88, `platform-accent-ink`, `platform-soft`                                                                                                                                             | Control-plane chrome only                                                                              |
| Radii    | App: `xs` 4, `sm` 6, `md` 8 (buttons, inputs), `lg` 10 (menus, alerts), `xl` 12 (cards, dialogs, palette), `2xl` 14, `3xl` 16, `full`. Marketing (`.mk`): unchanged larger scale                                                                                                                                     | Same `rounded-*` names; the scope picks the scale                                                      |
| Shadows  | `shadow-card` (resting, 4% ink) · `shadow-raised` (selected segment, buttons) · `--shadow-lift` (a card that is a link, under the pointer) · `shadow-popover` (overlays only)                                                                                                                                        | Hairlines carry structure, §3.6                                                                        |
| Fonts    | `font-sans` PP Mori; `font-figures` / `num` (SOS Figures then the sans, tabular); `font-display` / `font-serif` Instrument Serif; `font-mono` JetBrains Mono (IDs)                                                                                                                                                   | See §3.1                                                                                               |
| Density  | `--row-height` 44px / 32px compact, `--cell-px`, `--cell-py`; variant `compact:`                                                                                                                                                                                                                                     | §3.4                                                                                                   |

Component classes (in `@layer components`): `.eyebrow`, `.select-chevron`, `.skeleton`,
`.canvas-neutral` (§3.2), `.quote-gradient`, `.platform-chrome` (amber focus ring), `.pressable` (press feedback, §5.5).
Motion classes: `.dialog-motion`, `.alert-in`, `.value-tick`, `.content-in` (§5.5).

### 3.1 Type scale

Sizes are `@theme` tokens with their line heights (`--text-*--line-height`), used as the normal
Tailwind utilities. Hierarchy comes from **size and weight**, never from tracking: page titles
and table cells can hold Telugu-script data (a student's name), where letter-spacing breaks
shaping. Only the serif display figures get optical tracking (`-0.01em`, reset by
`:lang(te)`).

| Token        | Size / line height         | Use                                                                 |
| ------------ | -------------------------- | ------------------------------------------------------------------- |
| `xs`         | 12 / 18                    | captions, table headers, badges, timestamps                         |
| `sm`         | 14 / 20                    | UI text: buttons, inputs, sidebar, tables, card body                |
| `base`       | 16 / 24                    | reading text, page descriptions                                     |
| `lg`         | 18 / 26                    | card, dialog and section titles (`font-semibold`)                   |
| `xl`         | 20 / 28                    | page title on phones                                                |
| 24/32        | `sm:text-2xl`              | page title (`PageHeader` `h1`, `font-semibold`)                     |
| 28/32        | `text-[1.75rem] leading-8` | `KpiCard`, `StatCard` number (`num`, semibold)                      |
| `4xl`, `5xl` | 36/40, 48/48               | Instrument Serif hero figure (one per dashboard) and marketing only |

Weights: PP Mori has 200/400/600 only, so there are **two weights, default (400) and
`font-semibold` (600)**. `font-medium` renders as 400 and `font-bold`/`font-extrabold` snap to a
600 or a synthetic bold, so none of the three is used anywhere (`components/ui/font-weights.test.ts`
fails on them in every source file; it has no allowlist and must never get one). The public
pages may also use `font-extralight` (200, served by PP Mori) for the large `h1` (§5.6). Pick
on purpose:

- **Semibold:** headings, card/section/dialog titles, legends and field labels (including a label
  `<dt>` set in `text-ink`), the name that identifies a row (student, school, user, ledger, the
  row's link), standalone action links ("Open", "Review", "Manage", "Switch school"), buttons,
  chips, tabs and segmented options, badges and pills, error and warning lines, key numbers (a
  price, a progress figure, a count badge) and the value in a boxed fact (muted label over value).
- **Default:** body and helper text, muted labels (`text-ink-muted` `<dt>`), values in long
  label-beside-value lists (the certificate's lines, settings rows, a review summary), links inside
  prose (an answer's Markdown), live status and progress lines, the AI panel's large greeting
  (size carries it), and anything in `font-mono` (JetBrains Mono ships 500 only, so the default
  already renders 500 and semibold would be synthesised).

Numbers (v1.0): amounts, counts, KPIs and numeric table cells use the `num` utility
(`font-family: var(--font-figures)` + `tabular-nums`). **SOS Figures** is an `@font-face` in
`globals.css` whose `unicode-range` covers only digits, `+ , - .`, `%`, `−` and `₹`, pointing
at the self-hosted Inter variable files from `@fontsource-variable/inter` (OFL-1.1; the same
hashed files the layout loads for Inter, so no extra download). Every other glyph stays PP
Mori. `Td numeric`, `Th numeric`, `KpiCard`, `StatCard`, `Pagination` and `DataTableV2` use it.
KPI and stat values are 28/32 semibold figures; Instrument Serif is for one page-level hero
figure or a marketing headline only.

UI text: PP Mori (Pangram Pangram, commercial web licence; `src/app/fonts/pp-mori/`, `@font-face` in `globals.css`; weights 200/400/600, so `font-medium` renders as 400; no tabular figures). **Never set `font-feature-settings`:** PP Mori's `ss01` swaps + ? ( ) % @ - / and quotes for hairlines in every weight (FR-UI-065; `app/fonts.test.ts`). Open fonts (all OFL-1.1, pinned exact in `apps/web/package.json`): `@fontsource-variable/inter`
(variable weights), `@fontsource/instrument-serif` (400), `@fontsource/jetbrains-mono` (500),
`@fontsource/noto-sans-telugu` (400/600/700, Telugu subset). Every file declares
`unicode-range`, so a page downloads only the scripts it shows. Noto Sans Telugu is **not**
bundled: `globals.css` names no Telugu font, and the locale layout links
`/fonts/telugu/noto-sans-telugu.css` (faces plus the two stacks above) only while Telugu is on;
that route answers 404 while it is off (§5.4).

### 3.2 Canvas: one flat canvas

Since v1.0 every console page, the school home and the platform dashboard included, is on
the same flat `canvas` (owner decision 2026-10-18, report §12.4). The body has no gradient
(`tokens.test.ts` fails if one comes back). `components/shell/canvas.ts` keeps its API
(`canvasFor`, `ShellCanvas`, the shell's `canvas` prop) so older callers compile, but it always
answers `"neutral"`, which paints the same colour. Never paint a background per screen. The
marketing pages keep their own `.mk` bands (Direction B, a later wave).

### 3.3 Radii: two scales, one set of class names

The signed-in app uses the calm scale in
`@theme` (cards, dialogs and panels 10-14px; buttons and inputs a step smaller, 8px). The
public marketing pages keep their larger, softer corners: `.mk` (the `MarketingShell` root,
`features/marketing/marketing.css`) redefines `--radius-sm` … `--radius-2xl`, and Tailwind's
`rounded-*` utilities read those variables, so a component needs no marketing variant.
Write `rounded-xl` for a card in both places; never hard-code a pixel radius.
`tokens.test.ts` pins both ranges.

### 3.4 Density: comfortable or compact

Comfortable is the default (44px rows). The viewer can choose **compact** (32px rows, 13px
table text) from the top bar's preferences menu ("Your preferences" → Row density) or the
palette ("Use compact rows"). The choice is `<html data-density="compact">` (absent means
comfortable), remembered per viewer on this computer (`localStorage` `sos.density`, a UI
preference only, every access in try/catch, `lib/ui-prefs.ts`) and applied before the first
paint by the root layout's nonce'd head script (`SHELL_STATE_SCRIPT`, with the compact
sidebar), read in React through `useDensity()` (`components/shell/density.ts`,
`useSyncExternalStore`, so hydration never mismatches).

- CSS: the `compact:` variant applies while an ancestor carries `data-density="compact"` and
  no nearer ancestor says `comfortable`, **and only on fine pointers** (touch keeps 44px
  targets). Variables `--row-height`, `--cell-px`, `--cell-py` follow the same rule.
- `Table`, `Th`, `Td` and `DataTable` follow the viewer's choice unless a page pins
  `density`. `DataTableV2` also offers a per-table choice in its Columns panel, remembered
  under `sos.table.<id>.density`.

### 3.5 Wordmark and icons

`Wordmark` (`components/shell/Brand.tsx`): an inline SVG mark (a 22px rounded square in the
accent with two white "ledger lines"; amber with dark lines on the operator chrome) plus
"SchoolOS" (`common.appName`) in PP Mori semibold. The text is the accessible name; the mark
is `aria-hidden`. `BrandMark` is the mark alone. Used by the sidebar, the phone top bar, the
minimal shell and the marketing header, footer and dedicated sign-in card. `size="lg"` for
sign-in cards and marketing.

Icons stay the in-house inline SVG set in `ui/Icon.tsx` (24×24, 2px stroke, `aria-hidden`,
CSP-safe). **lucide-react was not added**: the existing set already covers the shell and the
new components, and a new dependency would need the licence, maintenance and CVE review of
CLAUDE.md §11 for no gain (lucide-react is ISC-licensed; revisit only if the page wave needs
many new icons, pinning an exact version at least two weeks old after `npm audit`). Add a
missing icon to `Icon.tsx` in the same style.

### 3.6 Elevation (wave U1-3, owner request 2026-12-03)

Four steps, all neutral ink, never tinted. A step is a fact about the element, not a decoration:

| Step    | Token              | Where                                                                                      |
| ------- | ------------------ | ------------------------------------------------------------------------------------------ |
| resting | `--shadow-card`    | cards, table frames: 1px at 4%, with the hairline, so white separates from the canvas      |
| raised  | `--shadow-raised`  | the selected segment (`SegmentThumb`), filled buttons, the switch knob                     |
| lifted  | `--shadow-lift`    | a `.card-link` under a mouse. Only the opacity of its layer changes                        |
| floats  | `--shadow-popover` | menus, popovers, palette, dialogs, drawers, toasts, docked bars: five layers, a crisp edge |

`.card-link` (globals.css) makes a card with ONE link in it a link as a whole: the link's `::after`
covers the card, so there is one name and one tab stop, the focus ring goes round the card, and any
other control inside needs `relative z-[1]`. Use it on KPI cards with a list behind them; not on
cards with several actions. Under forced colours the border carries the shape; print drops all of it.

## 4. Components (`@/components/ui`)

Import from the files or from `@/components/ui` (index). All are Server-Component-safe unless
marked (client).

| Component                                                                            | Props (beyond children/className)                                                                                                                                                                                                                                                                         | Notes                                                                                                                                                                                                                                                                                                                     |
| ------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Button`                                                                             | `variant`: `primary` (near-black, default) · `primary-dark` (alias) · `brand` (blue) · `secondary` · `ghost` · `danger` · `inverse` (white, on dark/blue); `size`: `sm` · `md` · `lg`; `loading` (spinner + `aria-busy`); all `<button>` props                                                            | `type="button"` by default; press feedback (§5.5)                                                                                                                                                                                                                                                                         |
| `ButtonLink`, `buttonClasses(variant, size)`                                         | `href`, `variant`, `size`                                                                                                                                                                                                                                                                                 | Links that look like buttons (`buttonClasses` for plain `<a>` to BFF routes)                                                                                                                                                                                                                                              |
| `IconButton`, `iconButtonClasses`                                                    | `label` (required accessible name), `variant`: `secondary` · `ghost` · `primary` · `danger`; `size`: `sm` 32 · `md` 40 · `lg` 48; `dot`                                                                                                                                                                   | Round, hairline border. Put the unread count in `label` too                                                                                                                                                                                                                                                               |
| `Icon`, `ICON_NAMES`                                                                 | `name`                                                                                                                                                                                                                                                                                                    | Decorative 24×24 stroke icons; a size class replaces the 20px default                                                                                                                                                                                                                                                     |
| `Card`                                                                               | `title`, `eyebrow`, `description`, `actions`, `headingLevel` 2/3, `padding` `none`·`sm`·`md`·`lg`, `tone` `default`·`muted`·`outline`                                                                                                                                                                     | `<section>` named by its title                                                                                                                                                                                                                                                                                            |
| `CardHeader`, `cardClasses({padding, tone})`                                         | as above, `headingId`                                                                                                                                                                                                                                                                                     | For cards that are not a `<section>`                                                                                                                                                                                                                                                                                      |
| `PageHeader`                                                                         | `title` (the page's one `h1`), `description`, `actions`, `badge`, `breadcrumb` (`Crumb[]`), `eyebrow`, `plain` (kept, no effect), `sticky` (record pages)                                                                                                                                                 | v1.0: a plain row on the canvas, never a card. A `breadcrumb` of two crumbs ("Home › This page") is not shown: the top bar says where you are; three or more (a record under its list) show above the title. `sticky`: see "Sticky record header" in §5                                                                   |
| `Breadcrumb`                                                                         | `items: {label, href?}[]`, `label`                                                                                                                                                                                                                                                                        | Last crumb is `aria-current="page"`                                                                                                                                                                                                                                                                                       |
| `Eyebrow`                                                                            | `as` `p`·`span`·`div`·`h2`·`h3`, `tone` `muted`·`ink`·`brand`·`inverse`, `id`                                                                                                                                                                                                                             | Mono uppercase label                                                                                                                                                                                                                                                                                                      |
| `Badge`                                                                              | `tone`: `neutral` · `info` · `success` · `warning` · `danger` · `platform` · `violet` · `teal`                                                                                                                                                                                                            | Soft status label                                                                                                                                                                                                                                                                                                         |
| `Pill`                                                                               | `variant`: `progress` · `review` · `done` (solid tints: blue, violet, teal) · `dark` · `date` · `tag` · `sample` · `positive` · `negative` · `command`; `size` `sm`·`md`; `icon` (name, or `null`); `wrap` (an `sm` chip whose text is a sentence or five words or more, so it may wrap on phones)        | Always with text. Status variants: soft tint, strong text, hairline and a decorative icon (clock, eye, check; `icon={null}` removes it), so meaning never rests on colour                                                                                                                                                 |
| `DeltaPill`                                                                          | `value` ("+2.7%"), `direction` `up`·`down`·`flat`, `label` (read instead of the value)                                                                                                                                                                                                                    | Dark pill with arrow                                                                                                                                                                                                                                                                                                      |
| `StatCard`                                                                           | `label`, `value` (string or null), `unavailableLabel`, `hint`                                                                                                                                                                                                                                             | Inside a `<dl>`; 28px `num` figure                                                                                                                                                                                                                                                                                        |
| `KpiCard`                                                                            | `label`, `value`, `unavailableLabel`, `delta` (`{value, direction?, label?}`), `comparison`, `sparkline`, `aside`, `href` (the label links to the list behind the number)                                                                                                                                 | `role="group"` named by the label; 28px `num` figure; never invent numbers                                                                                                                                                                                                                                                |
| `Sparkline`                                                                          | `values: number[]`, `label` (text alternative, required), `color` 1–4, `area`                                                                                                                                                                                                                             | Inline SVG, `aria-hidden` + sr-only label                                                                                                                                                                                                                                                                                 |
| `ProgressRing`                                                                       | `value` 0–100, `label` (required), `size` `sm`·`md`·`lg`, `color` 1–4, `showValue`                                                                                                                                                                                                                        | `role="progressbar"` with `aria-valuetext`                                                                                                                                                                                                                                                                                |
| `Input`, `Textarea`, `TextField`, `TextAreaField`, `Field`, `controlClasses`         | unchanged                                                                                                                                                                                                                                                                                                 | Filled look (soft grey, 3:1 boundary)                                                                                                                                                                                                                                                                                     |
| `SearchInput`                                                                        | `label` (required), `labelVisible`, `icon`, `wrapperClassName`, `onClear` + `clearLabel`, input props                                                                                                                                                                                                     | `type="search"`; put it in `<form role="search">` with a "Filter" button                                                                                                                                                                                                                                                  |
| `Select`, `SelectField`                                                              | unchanged                                                                                                                                                                                                                                                                                                 | Native `<select>` with CSS chevron. `defaultValue` also applies when the options load later (FR-UX-OFF-002)                                                                                                                                                                                                               |
| `Toggle` (client)                                                                    | `label`, `description`, `checked`/`defaultChecked`, `onCheckedChange`, `disabled`, `name` (hidden input "on"/"off"), `labelFirst`                                                                                                                                                                         | `<button role="switch" aria-checked>`; green when on. For settings that apply at once                                                                                                                                                                                                                                     |
| `SegmentedControl` (client)                                                          | `legend` (required), `legendVisible`, `options` `{value,label,disabled?}[]`, `value`/`defaultValue`, `onValueChange`, `name`, `size` `sm`·`md`, `block` (`"phone"` default: full width below 640px; `true` always; `false` never)                                                                         | Fieldset of native radios: arrows, form value, announcements for free                                                                                                                                                                                                                                                     |
| `Tabs` (client)                                                                      | `label`, `items`, `defaultTabId`, `variant` `segmented` (default) · `underline`                                                                                                                                                                                                                           | WAI-ARIA tabs; panels stay in the DOM                                                                                                                                                                                                                                                                                     |
| `TabNav`                                                                             | `label`, `items`, `activeId`, `variant`                                                                                                                                                                                                                                                                   | Tabs that are links (`aria-current`)                                                                                                                                                                                                                                                                                      |
| `Table`, `THead`, `TBody`, `Tr`, `Th`, `Td`                                          | `Table` `density` `comfortable` (≈56px rows) · `compact`; `stickyFirstColumn` (below md); `reflow` (§5.7); `Th`/`Td` `numeric`                                                                                                                                                                            | Light header, dividers, hover. `numeric` (counts, amounts): right-aligned, tabular figures, no wrap; set it on the header and the cells                                                                                                                                                                                   |
| `TableScroll`                                                                        | `label` (required: names the region), `framed` (card frame)                                                                                                                                                                                                                                               | Wrap every hand-built `Table` in it: the table scrolls sideways inside a focusable region, never the page                                                                                                                                                                                                                 |
| `DataTable`                                                                          | + `density`, `stickyFirstColumn`, `stacked` (§5.7); column `numeric`, `stack`                                                                                                                                                                                                                             | Loading, error, empty states; renders `TableScroll framed`                                                                                                                                                                                                                                                                |
| `EmptyState`                                                                         | `title`, `body`, `action`, `icon`                                                                                                                                                                                                                                                                         | Say what to do next                                                                                                                                                                                                                                                                                                       |
| `LoadingState`, `Skeleton`                                                           | `label`, `rows`, `variant` `rows`·`cards`·`text`·`table`, `framed`                                                                                                                                                                                                                                        | `role="status"`; shimmer off under reduced motion                                                                                                                                                                                                                                                                         |
| `Alert`                                                                              | unchanged (`tone`, `title`, `live`)                                                                                                                                                                                                                                                                       |                                                                                                                                                                                                                                                                                                                           |
| `Dialog` (client), `ActionDialog` (client)                                           | unchanged; `ActionDialog` `consequence`; `ActionDialog` and `FormDialog` take a controlled `open` + `onOpenChange` (leave out `triggerLabel` and no trigger renders), so a "More" menu item opens them; every close reports `onOpenChange(false)` and focus returns to the element that had it on opening | Native `<dialog>`, restyled. `consequence`: one plain sentence of what confirming changes ("Nothing on the student's record changes."), shown just above the buttons and read as the confirm button's description; use it on consequential actions                                                                        |
| `Avatar`                                                                             | `name`, `size` `sm`·`md`·`lg`, `decorative`                                                                                                                                                                                                                                                               | Initials only, never photos                                                                                                                                                                                                                                                                                               |
| `AvatarStack`                                                                        | `names`, `label` (required), `max`, `size`                                                                                                                                                                                                                                                                | One image named by `label`, "+N"                                                                                                                                                                                                                                                                                          |
| `Timeline`                                                                           | `items` `{id, title, time?, body?, chips?, status? done·current·pending, statusLabel?}[]`, `label`                                                                                                                                                                                                        | Ordered list, mono times                                                                                                                                                                                                                                                                                                  |
| `AiPanel`                                                                            | `greeting` (its heading), `eyebrow`, `description`, `suggestions` `{id,label,href?                                                                                                                                                                                                                        | onSelect?}[]`, `suggestionsLabel`, children (question form)                                                                                                                                                                                                                                                               | For the Ask screens: a panel on the accent tint (`accent-soft`, `info-border` hairline, `ink` text, the sparkles icon in `accent`; the focus ring is the usual accent one). Answers go in normal cards **with source chips** (invariant 8) |
| `QuoteBlock`                                                                         | `label`, children                                                                                                                                                                                                                                                                                         | Pale green quote                                                                                                                                                                                                                                                                                                          |
| `SidebarNav` (client)                                                                | `label`, `items` **or** `sections` (`NavSection[]`: `{id, label, items}`; items `{href, label, icon?, exact?, nested?, activePattern?, sub?, subActivePattern?}`), `theme` `school`·`platform`, `id`                                                                                                      | One current page (`aria-current="page"` + accent bar); group headings name their lists; `collapsed:` compact styles. Used by the shell's `Sidebar`. `sub`: a client sub-list under an item (Ask: New chat, recents, All chats, Memory), hidden when compact; `subActivePattern`: paths whose current link is inside `sub` |
| `PasswordInput` (label, hint, error, `autoComplete` required, `advice` for new ones) | every password box. "Show"/"Hide" at its end (keeps the caret, hides again when the form is sent), "Caps Lock is on", and with `advice` one line on what is still missing; never a score or a coloured bar. Paste is never blocked                                                                        | not for secrets the API shows once (`SecretOnce`)                                                                                                                                                                                                                                                                         |
| `CodeInput` (label, error, `focus`, `submitWhenFull`)                                | the six-digit code of an authenticator app: one real input over six boxes, so autofill, paste and screen readers work; the last digit sends the form (the hint says so); a refused code is cleared                                                                                                        | not for recovery codes or the verification code of a certificate: a plain `TextField`                                                                                                                                                                                                                                     |
| `UsageMeter`, `LanguageSwitcher`, `Value`, `Label`, `SecretOnce`, `ApiErrorAlert`    | unchanged (`ApiErrorAlert` and `ActionDialog`: the error `namespace` may be a list, first match wins)                                                                                                                                                                                                     |                                                                                                                                                                                                                                                                                                                           |
| `Menu` (client)                                                                      | `label` (names the trigger and the menu), `entries` (`action` · `link` · `radio` · `separator` · `label`; `danger`, `disabled`, `icon`), `trigger` (default "⋯"), `variant` `icon`·`button`·`bare`, `align`                                                                                               | APG menu button: Enter/Space/Down open on the first item, Up on the last; arrows, Home/End, first-letter jump; Escape returns focus; Tab and a click outside close. Row menus, "More" actions, the top bar's preferences                                                                                                  |
| `Popover` (client)                                                                   | `trigger`, `label` (icon-only trigger), `title` (names the panel), `align`                                                                                                                                                                                                                                | Disclosure + non-modal `role="dialog"` panel: Escape returns focus, outside click and focus leaving close it. Column chooser, filter choices, help. (Native Popover API is not Baseline widely available until mid-2027)                                                                                                  |
| `Drawer` (client)                                                                    | `open`, `onClose`, `title`, `description`, `closeLabel`, `footer`                                                                                                                                                                                                                                         | End-edge side sheet on the native modal `<dialog>` (focus trapped, page inert, Escape and backdrop close, focus returns). Record details, filter panels                                                                                                                                                                   |
| `ToastProvider`, `useToast()` (client)                                               | `show({title, body?, tone: success·info·warning})`                                                                                                                                                                                                                                                        | CSS-only toasts in one polite `role="status"` region (bottom end), max 3, 6s each, held on hover/focus, dismiss button. Mounted once by `AppShell`. Background results only; **form errors stay inline**                                                                                                                  |
| `Pagination` (client)                                                                | `from`, `to`, `total?`, `hasPrevious`, `hasNext`, `onPrevious`, `onNext`, `pageSize`, `pageSizes`, `onPageSizeChange`, `label?`                                                                                                                                                                           | "1–50 of 1,240" (polite), rows per page, Previous/Next; works with cursor APIs (`CursorPagination` in `features/students/paging` gives it the range of a cursor page); `label` names the landmark when a page has more than one list                                                                                      |
| `ErrorSummary` (client)                                                              | `errors` (`{fieldId, message}[]`), `title` ("There is a problem"), `attempt`                                                                                                                                                                                                                              | GOV.UK pattern: at the top of a form after a failed submit, takes focus, each message links to and focuses its field; the field still shows its own message                                                                                                                                                               |
| `Steps`                                                                              | `steps` (`{id, label, href?}[]`), `current`, `label`, `failed`                                                                                                                                                                                                                                            | Ordered list: done (check + "Done", may link back), current (`aria-current="step"`), upcoming. `failed`: the current step stopped (danger mark, "Stopped here", `ui.steps.failed`); the steps after it stay upcoming                                                                                                      |
| `SaveBar`                                                                            | `dirty`, children (Save, Discard), `savedLabel`, `placement` `inset` (default) · `page`                                                                                                                                                                                                                   | Sticky footer of an explicit-save form: "Changes not saved" / "No changes"; last child of the `<form>`. `inset` bleeds to the edges of the padded card it sits in; `page` is a framed bar of its own for a form laid on the page without a card. On phones it stands on the bottom bar (`--dock-offset`, §5.7)            |
| `IconTile`                                                                           | `icon`, `tone` `neutral`·`accent`·`success`·`warning`·`danger`·`inverse`, `size` `sm`·`md`                                                                                                                                                                                                                | The one frame for an icon that stands for a thing or a state (home work rows, KPI corners, task cards). Colour only for state, always with words beside it. Not a button (`IconButton`), not on every heading. 0.3 kB                                                                                                     |
| `Milestone`                                                                          | `title`, children, `actions`, `celebrate`                                                                                                                                                                                                                                                                 | The calm moment for a big thing finished: day closed, report cards approved, go-live complete. `celebrate` from `useJustDone(key, done)`: plays once, when it happened in this session. Not for saves, not for anything done every few minutes, never for a child's result. 0.5 kB, CSS only                              |
| `LinkPending` (client)                                                               | `className`                                                                                                                                                                                                                                                                                               | Inside a `Link`: a marker while the next page is still on its way, shown after 120ms (patchy networks). The sidebar, the phone bottom bar and the home cards have it; the caller places it                                                                                                                                |
| `TBody`, `LiveBody`, `LiveList` (client)                                             | as `<tbody>`/`<ul>`                                                                                                                                                                                                                                                                                       | Lists whose added rows settle in (`useArrivals`); `Table`, `DataTable`, `DataTableV2` and the stacked phone rows use them                                                                                                                                                                                                 |
| `HeroFigure`                                                                         | `label`, `value`, `labelId`, `size` `md` · `lg`, children                                                                                                                                                                                                                                                 | The one big figure of a page or card (readiness share, a saved receipt number): muted label, then the value in `num`, a step smaller on phones, wrapping anywhere                                                                                                                                                         |
| `FilterChips`                                                                        | `chips` (`{id, label, value}[]`), `onRemove`, `onClear`                                                                                                                                                                                                                                                   | Active filters with named remove buttons ("Remove filter Class: 7-B") and "Clear all"                                                                                                                                                                                                                                     |
| `Kbd`                                                                                | children                                                                                                                                                                                                                                                                                                  | A key as printed ("Ctrl", "K")                                                                                                                                                                                                                                                                                            |

**Console patterns** (`@/components/console`):

| Component                 | Props                                                                                                                                                                                                                                                                                                                                                                                      | Notes                                                                                                     |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------- |
| `DataTableV2` (client)    | `caption`, `columns` (`ColumnV2`: `Column` + `name`, `hideable`, `defaultHidden`), `state` (`Loadable`), `rowKey`, `id` (remembers hidden columns and density), `toolbar`, `chips`/`onRemoveChip`/`onClearFilters`, `emptyTitle`/`emptyBody`/`emptyAction`, `noResultsTitle`, `onRetry`, `selection` (`rowLabel`, `actions(selected, clear)`), `footer` (Pagination), `stacked`, `density` | The record list (§4.3 below). Use it for new and redesigned lists; `DataTable` stays for existing callers |
| `CommandPalette` (client) | `open`, `onClose`, `items` (`{id, label, group, href? \| onRun?, hint, keywords, icon, shortcut}`), `groups`, `search?` (`{group, run(query, signal), messages}`, D72), `searchPlaceholder?`                                                                                                                                                                                               | Mounted by `AppShell` (§5.9); pages do not mount their own                                                |

### 4.3 DataTable v2

- **Toolbar** (white card header): `FilterToolbar` (§4.6), or the page's search (`SearchInput` in a `<form role="search">`)
  and 1-3 filter controls in `toolbar`; the **Columns** button (popover: show/hide columns, the
  first stays; this table's row density) on the right.
- **No empty band**: without `toolbar` the caption stands on the Columns button's line; without rows there
  is neither; a pager with nothing to page takes no room. Below 640px the
  toolbar has the whole width, and a table that shows cards has no Columns button (FR-QA5-084).
- **Filters that apply at once** (`lib/use-instant-filters.ts`): up to three short lists (a status
  as `SegmentedControl`, a type as `SelectField`) change the address and the list when chosen, with
  nothing to press after them. More boxes than that stay a form with one button, so a person who
  sets three filters waits for one list. Put a count on a choice (`Blocker 3`) only when it counts
  exactly the list shown (FR-UI-080, FR-UI-082).
- **Two tables on a page**: each table's heading goes into its own bar (`toolbar={<h2 …>}`), not
  above the card.
- **Chips** under the toolbar for active filters, with "Clear all".
- **Header** sticky inside the table's own scroll box (`max-h` 70dvh, focusable, named by the
  caption), header tint `surface-muted`.
- **Rows**: 44px (32px compact); hover `surface-hover`; numeric columns `num`, right-aligned
  (put ₹ in the header, "Due (₹)"); a trailing `Menu` for row actions.
- **Selection** only when the table has bulk actions: a named checkbox per row, "Select all rows
  on this page" (indeterminate when some are), a **bulk bar** pinned to the bottom of the card
  with "n selected", the actions and "Clear selection". New rows (paging, sorting, filtering)
  clear the selection. Record-changing bulk actions confirm through `ActionDialog` with the
  count and the consequence line.
- **Row link**: a row's main link may stretch over the whole row (`after:absolute
after:inset-0`): every `<tr>` is `position: relative`, so any other control in the row (a
  checkbox, a `Menu`, a second link) needs `relative z-[1]` to stay clickable. The stacked
  cards keep the stretched link; their field and action rows already lift links and buttons.
- **States**: loading (skeleton), error (with "Try again": `onRetry`, or the page's failed
  requests through `RetryFailed` when there is none), unavailable, first use
  (`emptyTitle` + one action), no results while filters are active ("Clear filters").
  `noResultsState={false}` keeps the first-use state while chips show (chips that are views,
  like "Waiting for me", rather than filters).
- **Paging** server-side under the table (`footer` = `Pagination`, 25/50/100).
- No motion on rows, sorting, paging or density (§5.5). Below 640px `stacked` shows cards
  (inside the table's own frame, no second border); with `selection` each card gets a
  labelled "Select" checkbox, so bulk actions work on phones too. The bulk bar docks above the
  phone bottom bar (§5.7).

### 4.4 Forms

Labels above fields; mark _optional_ fields, not required ones. Errors under the field
(`Field`) and, after a failed submit, an `ErrorSummary` at the top that takes focus. **Explicit
save** for official records, fees, settings and structure: a `SaveBar` as the form's last
child; never autosave official records or maker-checker changes (drafts such as notices may
autosave with a "Saved 10:42" line). Multi-step jobs show `Steps`. One primary button per
view.

**Boxes on one line** (FR-QA5-084): in a grid that holds only `Field`s (`Field` carries the class
`field`) each field stands at the end of its row, so a hint in one does not push its box below the
next one's. With an error under a box, a `textarea` or anything else in the grid, the fields stand at
the top as before. Nothing to add per form; do not add `items-end` for it.

**Names in the summary** (FR-QA5-079): `ErrorSummary` puts the field's label in front of a message
that does not say which field it means ("Title: Fill in this field."). Pass the same message as under
the field.

  `summary` says what is about to be saved, beside the button ("47 present, 3 absent", "31 of 50 typed").

Form dialogs follow the same rules (D75, 2026-11-08): `ActionDialog errorSummary` puts an
`ErrorSummary` at the top of the dialog body after a failed submit (focus moves to it; each
link finds its field by name, `fieldIdsByName` + `summaryFor`), and `ActionDialog
unsavedStatus` gives an edit dialog the `SaveBar` status line ("Changes not saved" / "No
changes") beside its Cancel and Save buttons; the dialog footer is its save bar, so no second
bar is docked inside a dialog. `useApiForm({ focusInvalid: false })` leaves focus to the
summary. Built on the operator console: the provision wizard (`Steps` + `ErrorSummary`), the
new announcement form, the plan dialogs (new plan, new version, edit draft with the status
line), the announcement edit dialog and the subscription dialogs (price override and AI bundle
with the status line); If-Match and the 412 handling of the edit dialogs are unchanged. The
operator lists with URL filters (schools, plans, subscriptions, invoices, support tickets,
usage, fleet, audit) show the filters set as `FilterChips` under the filter form
(`FilterCard path active`): removing a chip opens the same list without it, "Clear all" the
unfiltered list. The incidents list has no filters.

Shells (`@/components/shell`): `SchoolShell` (`permissions`, `features`, `schoolName`,
`canSwitchSchool`, `account`, `topbarActions`, `languages`, `banner`) and `PlatformShell`
(`permissions`, `account`) render `AppShell` (client): skip link, **one `Sidebar`** (beside the
page from lg, in the menu drawer below lg), the top bar ("Where you are", "Search or jump to",
bell, language, preferences; below lg the "Menu" button and wordmark), `<main id="main">`, the
command palette, the phone bottom bar and the toast region. See §5.2 and §5.9. `MinimalShell`
(`wide` for tables) and `Wordmark` serve pages outside a school.

### 4.6 Form and chooser components (`@/components/form`)

Wave U1 (lead decision D113). Ideas from Arc (uiarc.dev, MIT, `components/form/LICENSE-arc`) and
the owner's Calevate app, rewritten for SchoolOS: no new dependency, no style attribute, no
portal. Import each from its own file (there is no index, so a page pays only for what it uses);
their texts are `formKit.*` and an area lists the parts it needs in `i18n/school-areas.ts`
(`client-messages.test.ts` says which). See them under worst-case data in `/dev/ui`, "Forms and
choosers".

| Component                     | Use it for                                                                                                                                                                                                                                     | Not for                                                                                                           | First screen                                                                                             |
| ----------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `Combobox`                    | One choice from a list too long to scan: staff, sections, heads. Typing finds words anywhere; Enter picks; at most 100 rows are drawn. `search` asks the server after 200 ms and drops late answers; `onPick` empties the box for the next one | Up to about 12 options: `SelectField` (native, better on phones). Text of the person's own: it keeps only choices | Fee counter (find the student), admissions (follow-up by), privacy requests and holds (find the student) |
| `PickField` | One choice from the school's own list when its length differs from school to school: an owner, a teacher, a document. Up to 12 options it is a `SelectField`, from there a `Combobox`; same `name`, same value | A list that is always short (`SelectField`) or always long (`Combobox`) | Task owner, subject teachers, the document that answers an unanswered question |
| `MultiSelect`                 | Several from a long list: who attended, which sections. Native checkboxes in a panel, "Choose all found", `limit`                                                                                                                              | Up to about eight: show the checkboxes                                                                            | Wellbeing session: who attended                                                                          |
| `DateField`                   | A day on an office screen: `03/12/2026`, `3-12-2026`, `3 12 2026` or `03122026`, or Down for the calendar. `min`/`max`, holidays (`{...useSchoolDays()}`)                                                                                      | `datetime-local`, `month`, `time`: keep the native input                                                          | Admissions: next follow-up (entry, edit, stage, call)                                                    |
| `PeriodField`                 | From and to with the usual periods (today, this and last month, this financial year)                                                                                                                                                           | One day                                                                                                           | Fee reports: collections and registers                                                                   |
| `MoneyField` (`labelHidden` in a table whose column already says it)                  | Rupees: plain digits while typing, `1,25,000.50` after; selected on focus; `₹ 1,25,000` can be pasted. The value is text (`125000.50`), never a number                                                                                         | Counts, marks. A minus sign (adjustments): text field with the fees checks                                        | Fee counter: the amount                                                                                  |
| `NumberField`                 | Counts and marks: Up and Down step, the wheel does nothing, limits are said and never forced. Replaces `type="number"`                                                                                                                         | Money; a whole sheet of marks (`SheetGrid`)                                                                       | Exam rooms: rows, columns, seats                                                                         |
| `ChoiceCards`                 | 2 to 6 options that each need a sentence                                                                                                                                                                                                       | A word is enough: `SegmentedControl`                                                                              | New document: sensitivity                                                                                |
| `FileField`                   | Every upload: choose or drop, the files with their size and a way out, checked at once (a drop skips `accept`). The real file input stays                                                                                                      |                                                                                                                   | Import, register photos, new document (replaces `FileDropZone`)                                          |
| `FilterToolbar`, `SavedViews` | A list's search, filters, rare filters and saved views, as `DataTableV2`'s `toolbar`. On phones the filters fold behind "Filters (2)". Chips stay the table's                                                                                  | Grids; operator lists with their GET form (`FilterCard`)                                                          | Students, dues, receipts                                                                                                 |
| `InlineEdit`                  | Renaming something that is not a record: a view, a chat, a template. Saves on Enter or the tick only                                                                                                                                           | **Official records** (§4.4): never                                                                                | Saved view names                                                                                         |
| `InfoTip`                     | A sentence most people need once, behind an (i), pressed not hovered                                                                                                                                                                           | What is needed to fill a field or decide: that is the `hint` or the consequence line                              | What SchoolOS checks: "Only for a submission"                                                            |
| `Tooltip`                     | The name of an icon-only button for mouse and keyboard                                                                                                                                                                                         | Information found nowhere else; instead of `title`                                                                | Ask: the answer and chat buttons                                                                         |
| `SettingRows`, `SettingRow`   | Settings as a list: what and why left, how it is set right                                                                                                                                                                                     | `Toggle labelFirst` already is a row                                                                              | What SchoolOS checks                                                                                     |
| `SettingsLayout`              | A settings page with more than about four cards: links to each section beside it from 1280px. Nothing is hidden, no unsaved text is lost                                                                                                       | Pages of their own (`TabNav`)                                                                                     | School settings                                                                                          |
| `Checklist`                   | What is left to do, the first open step picked out; the page counts                                                                                                                                                                            | A job done in one go: `Steps`                                                                                     | Go-live checklist                                                                                        |

**Dates: ours on PCs, the phone's own on phones.** `<input type="date">` takes its order from the
browser's language, not from the page or the school: on an office PC whose Chrome or Edge is set
to English (United States), which is how many are sold, it shows and reads the month first, so
`03/12/2026` becomes 12 March without a warning. It also ignores the school's date format
(FR-TEN-012), cannot mark a holiday, and empties itself silently on an impossible day. On phones
and tablets without a mouse (`(hover: none) and (pointer: coarse)`) the native picker is large,
known and shows the month by name, so `DateField` renders it there. About 80 native date inputs
remain; they move screen by screen in the second half of the wave.

**What a form gets.** `DateField`, `MoneyField`, `Combobox` and `MultiSelect` submit the API's
value under `name` (an ISO day, a plain amount, ids) from a hidden text input, so `useApiForm`,
`form.reset()`, `useFormDirty` and an `ActionDialog`'s "Changes not saved" work unchanged, and
`fieldIdsByName` links an `ErrorSummary` to the box people see. Text that is not a date or an
amount is submitted **as typed**, so the form's own check refuses it: a typo never becomes "no
date". `onValueChange` gives "" for an unreadable date (as the native input does).

**Panels** (`panel.ts`) open inside the form, not in a portal: they move with a dialog's scrolling
body, open upwards when there is no room below, and stay inside a 375px screen. Escape closes the
panel and leaves the dialog open.

**Filters in the address** (`lib/use-url-filters.ts`): ids, dates and fixed words only, replaced
without a history entry, so Back from a student shows the same class. What is typed about a
person never goes there, nor into a saved view (SEC-008). Saved views are UI preferences in this
browser (`lib/ui-prefs.ts`, `sos.views.<list>`); on a shared PC everyone sees them, and the panel
says so.

**Improved instead of added:** `SearchInput` takes `onClear` and `clearLabel` (a 44px clear button
and Escape, for boxes that filter as you type); `Steps` is one line on phones (only the current
step shows its label); `Popover` children can be a function that gets `close`. Not taken from the
source: `TagInput` (no screen collects free tags), `StepFlow` (each wizard owns its form and
checks; `Steps` + `ErrorSummary` + `SaveBar` are the pattern), `FilterToolbar`'s own chips and
selection bar (`DataTableV2` has them), `SearchField` beside `SearchInput`.

**Cost** (gzip, on top of the primitives every form page already has): `PeriodField` 5.1 KB
(`DateField` inside), `DateField` 4.5, `Combobox` 3.6, `MultiSelect` 3.1, `FilterToolbar` 2.8
(saved views and `InlineEdit` inside), `SettingRow` 1.8 (`InfoTip` inside), `InfoTip`/`Tooltip`
1.6, `FileField` 1.5, `MoneyField` 1.5, `InlineEdit` 1.1, `NumberField` 1.1, `ChoiceCards` 0.9,
`Checklist` 0.8. Shared parts count once per page. No route budget was raised (NFR-PERF-030).

### 4.1 Sheet grid: editable tables (`@/features/sheets`)

`SheetGrid` (client) shows a spreadsheet page (an import's staged rows, an XLSX/CSV document) on
the `Table` primitives; use it for any table whose cells are edited in place, never `DataTable`.
Built for the import sheet (`/imports/{id}/sheet`, linked from the "Check rows" step and the
import page), the document sheet (`/documents/{id}/sheet`) and the read-only preview of the
first 10 rows on the document page (FR-IMP-008, FR-DOC-009..011).

| Part                     | Rule                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| ------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Layout                   | `TableScroll framed` with `max-h-[70dvh]`: the rows scroll sideways and down inside the labelled, focusable region, never the page (375px to 1366×768). Compact density on the neutral canvas; the row number column stays in view below md                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Header                   | Sticky (`top-0`, header tint): column letter (mono), the file's heading (semibold), what the column fills ("Fills: Date of birth") or "Not imported", and a lock for restricted (C3) columns                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| Rows                     | Row number as the row header (`th scope="row"`, red when the row has errors); optional check column with a status pill (`Valid`, `Has errors`, `Added` …) or a warning `Badge` ("Has warnings"), then the problems in plain words                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| Cells                    | Empty cells show "—" (read as "Empty"); restricted cells "Hidden" with a lock (never a value); formulas as mono text with "Formula, not run"; saved changes "Changed" (info tint); changes kept on the page or still being saved "Not saved yet" (warning tint, icon). Colour is never the only signal                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| Keyboard (WAI-ARIA grid) | One tab stop (roving `tabindex`): Tab enters on the last active cell, Tab again leaves. Arrows move (at an edge the key is left to the browser so the region scrolls), Home/End and Ctrl+Home/Ctrl+End jump; the focused cell scrolls into view (`block/inline: nearest`, `scroll-pt` clears the sticky header)                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Editing                  | Enter or F2 (or double click) opens a one-line input with the value; Enter saves, Escape cancels and returns focus to the cell, Tab saves and leaves the grid (Shift+Tab: before it). Read-only cells carry `aria-readonly`; a read-only grid says why in an info `Alert` above it                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| Checks before sending    | NFC, trimmed, blank clears; one line, at most 1,000 characters; a full Aadhaar number is refused with how to fix it ("enter only the last 4 digits"). The API applies the same rules                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| Announcements            | One polite `role="status"` line per screen for outcomes ("Row 3 saved. It has no problems now.", "Downloaded …"); "Saving…" is shown, not announced. Failures use `ProblemAlert` with the API's code, never cell values                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| Find on this page        | `SearchInput` + "In column" `SelectField` above the grid filter the rows of the current page (restricted columns are never searched); a polite count says how many match. Paging (100 rows) stays server-side                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| Unsaved work             | `useUnsavedChangesWarning`: an open editor with a changed value, or document changes not yet saved, make links inside SchoolOS ask first, the browser's Back and Forward buttons inside SchoolOS ask first, and the browser ask before the tab closes. Back/Forward (Baseline only, no Navigation API): the first warning pushes one guard history entry (same URL, the router's state kept); a capture-phase `popstate` listener holds the Next.js router back and asks; Cancel pushes the guard again (page and changes stay), OK goes on without a second "Leave site?". Once nothing is unsaved the entry stays but goes quiet, and the next Back skips it, so one press still leaves. Several warnings on a page share one entry; the hook removes its listeners on unmount |
| Conflicts (412)          | Imports: the sheet reloads and the person makes the change again. Documents: the changes stay on the page with "Download my changes (CSV)" and "Reload the sheet"; saving waits for the reload                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Downloads                | CSV (UTF-8 with BOM) and Excel buttons in the page header, through the BFF with the step-up prompt; the note under the grid says changes are included, Aadhaar-like numbers masked and formulas turned into text                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Motion                   | None (§2 rule 6: never on tables or keyboard navigation)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |

**A save whose answer was lost (FR-PHN-004).** `useApiForm` and `useApiMutation` read the lists in
`invalidate` again after a connection or server failure, so the page shows what the school has; a
grid whose typed values are then all stored says they arrived, not "Not saved". An `Alert` with
`focusOnMount` takes focus only when the pressed button went away with the form (FR-PHN-011).

**Entry recovery (ADR-0078, D95; FR-ATT-081..088, FR-MRK-061..066).** Entry grids that people
type into on patchy internet (marks; attendance has its FT-11 version; HPC takes the first and
last parts only) use `features/sheets/EntryRecovery.tsx` with `lib/use-entry-draft.ts`:

- **Offline line** (`OfflineNotice`): a warning `Alert` "You are offline" above the grid while
  `navigator.onLine` is false (`useOnline`, `online`/`offline` events); typing goes on.
- **Draft offer** (`DraftOffer`): when the grid opens and this person has a kept draft for it,
  an info `Alert` "You have unsaved entries from 10:42" with how many, "Nothing has been sent to
  the school", and two buttons: Restore (primary) and Discard (secondary). Nothing is filled in
  or sent before Restore; Save stays the only way to send.
- **Failed save** (`SaveFailedAlert`): a danger `Alert` "Not saved" in plain words (offline, or
  the school could not be reached), where the entries are kept (this screen and this computer,
  or this screen only when storage is blocked) and a Retry button. Retry resends the same body
  with the same `Idempotency-Key`; an edit hides the alert and the next Save uses a new key. A
  refusal with a reason keeps the screen's own error alert (no Retry).
- **Leaving**: `useUnsavedChangesWarning` with "You have entries that are not saved yet. Leave
  this page anyway?".
- The device copy holds ids and codes only and goes on sign-out (ADR-0078; docs/08 §28).

### 4.6a Charts (`@/components/charts`)

One small set on one core, drawn as SVG without a chart library (no style attributes, SEC-010).
Import each chart from its own file; a page that draws none loads none of it. Adapted from Arc
(MIT, `LICENSE-arc`). FR-UI-020..023.

| Component                                      | Use it for                                                                                                                                      | Not for                                                  |
| ---------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------- |
| `BarChart`                                     | Amounts and counts per day, month or class, up to four series side by side. Values below zero hang under the line                               | Parts of one whole, long lists of names, rates over time |
| `LineChart`                                    | A rate or a count followed over time (marks exam by exam); `range={[0, 100]}` for percentages. A missing reading breaks the line                | Amounts that add up                                      |
| `YearCalendar`                                 | A year laid out like the paper register (one row a month, one box a day): a child's attendance, or a class's share present (`step1` to `step4`) | Anything that is not one thing a day                     |
| `BarList`                                      | Parts of one whole or a ranked list, as bars in a real table, with shares                                                                       | Time; more than about 20 rows                            |
| `Sparkline`, `ProgressRing`, `UsageMeter` (§4) | A trend beside a number; one share; use against a limit                                                                                         | Anything with an axis                                    |

**No donut, no gauge.** Angles compare badly, the names end up in a key and a black-and-white
printer loses the parts: `BarList` says the same with lengths. A gauge is a `ProgressRing`.

**Every chart has** (`ChartFrame`): a `title` (names the figure and its table), a `summary` (one
sentence with the point, always visible), the drawing (`aria-hidden`, no tab stop), a key when
there are two series or more, and the same numbers as a table. "Show as table" opens it
(`tableOpen` starts with it open, for a report people copy from), screen readers always read it
and paper always prints it. The readout on hover or tap only repeats the table; Escape or a tap
elsewhere closes it. `loading` keeps the room, `empty` says what is missing.

**Colour.** `chart-1` to `chart-4` in that order, by the series' place and never by its rank; at
most four. The set passes the dataviz validator (lightness band, chroma, colour-blind separation
of at least 8, 3:1 on white; wave U1 moved `chart-3` to `oklch(0.57 0.103 178)` for it).
Colour never stands alone: lines differ by dash, calendar days by shape and lightness, and a
second bar series is hatched in print (`.chart-print`). Text stays in the ink tokens.

**Suppressed counts stay suppressed.** Pass `null` as the value and the API's words ("Fewer than
5") as the text. Nothing is drawn, and `BarList` shows no shares at all when one row is
suppressed, because the rest would give it away. Never fill a gap with zero, and never draw
something the viewer's own request did not return.

**Axis numbers** are in K, L and Cr (`axisNumber`); readouts and tables show the exact amount.

Adopters: fee reports, collections (`CollectionsSummary`), the student's timeline
(`StudentYear`). Cost: about 4 KB gzip for the core and one chart, under 2 KB for each more;
`BarList` alone is under 1 KB.

### 4.7 Data display and feedback

FR-UI-024..034. Import from the file, not the index.

| Component                     | Use it for                                                                                                                                                                                                                                                                                                                                 | Not for                                                                                                                 |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------- |
| `MetricRow`                   | Three to about twelve numbers in one card parted by hairlines, each with an optional `change` in words ("12% more than …"), `hint`, `aside` and `href`. The change comes from two numbers the API returned (`changeSince`); an arrow says up or down and no colour says good or bad                                                        | The one number that matters (`HeroFigure`); a number with its own drawing (`KpiCard`)                                   |
| `ToastProvider`, `useToast()` | Results of background work, and `action: { label: "Undo", onSelect }` where the API can take the step back. Three at once (one on a phone), the rest wait their turn; 6 s, 12 s with an action, held by hover, focus and a hidden tab; `id` says the new thing in the same place. F8 moves the keyboard to the newest and Escape closes it | Form errors, a result the button already shows, anything that must be decided. The same undo must also be on the screen |
| `JobProgress`                 | A job on our servers: `waiting`, `running`, `done`, `stopped`. With `done` and `total` it shows how far; without them the bar only moves and invents no percentage. Put `Steps` above it for the whole job                                                                                                                                 | Saving a form (`Button loading`)                                                                                        |
| `LoadMore`                    | "Show more" under a list without a total, with how many are shown; a failed page keeps the rows                                                                                                                                                                                                                                            | Tables people go back and forth in (`Pagination`). It never loads by itself while scrolling                             |
| `NewItemsPill`                | "Show 3 new" over a list being read; rows never move by themselves                                                                                                                                                                                                                                                                         | A card nobody is reading: just refetch                                                                                  |
| `SwipeActions`                | A row's actions also under a swipe on touch. The same actions are always beside the row (one button, or a "⋯" menu); a swipe only shows them                                                                                                                                                                                               | The only way to do something                                                                                            |
| `SheetHandle`                 | Inside `Dialog` and `ActionDialog`: on a phone, pull the sheet down to close it. It springs back when something was typed or is being sent                                                                                                                                                                                                 | Screens (the dialogs already have it)                                                                                   |
| `CopyButton`                  | Copy a link, a number or a draft; `label` names it, `icon` for dense rows. The text must also be on the screen                                                                                                                                                                                                                             | A secret shown once (`SecretOnce`)                                                                                      |
| `GuidanceNote` | What a list is based on when nobody has checked it against the official text: one quiet paragraph under that list, always in full | Something to act on now, or a limit of what was just done: `Alert` above the list |
| `progressClasses` | The look of a native `<progress>` (an upload, "142 of 160 ready"), with the number in words beside it | A job on our servers: `JobProgress` |
| `ExpandableText`              | Long words someone wrote, cut to 2, 3, 4 or 6 lines with "Show all" only when they overflow; prints in full                                                                                                                                                                                                                                | A record's fields, errors, text with links                                                                              |
| `FoldCard` | Work of once a month or once a term on a page people open every day for something else: read a register sheet, add an exam, the thresholds of the rules. A native `<details>` with a heading; `defaultOpen` is read once | The page's main job; anything that must be seen before a decision; more than about four in a row of unlike things (`SettingsLayout`) |
| `EmptyState`                  | + `plain` (inside a card), drawings `quiet-bell` and `all-done` for first-use and all-done states                                                                                                                                                                                                                                          | No results in a table: keep the icon                                                                                    |
| `Alert`                       | + `aside` (a small control beside the title, "Hide" on an announcement)                                                                                                                                                                                                                                                                    |                                                                                                                         |

**Skeletons** (`LoadingState`, chart `loading`) show after 200 ms (`.load-delay`), so a quick
answer never flashes one; their room is kept from the start. `LoadFade` fades the content in.

**Notifications** (`features/notifications`): the bell's panel and the page share
`NotificationDays`: days as headings, a topic word and icon for what each is about, "Mark as
read" without opening, "Mark all as read", a skeleton, an error with "Try again" and an empty
state that says what will come. A new `resource_type` needs a screen and a topic (both tested).

**A record's fields** (the student record is the pattern, FR-UI-081): first what needs a decision
(fields on which records disagree, as links), then the fields in groups with the group's rule said
once in its heading, the value used in the large text with its source beside it, and other sources
only where they add something. Mono only for codes people compare digit by digit.

**Not taken** from the Calevate kit, on purpose: donut, gauge, ridgeline and brush charts; hover
cards (no hover on a phone; use `Popover`); a second accordion (`<details>` does it); blur and
spring effects; loading while scrolling; typed-out text. The Ask answer progress (§5.3) already
says what it is doing.

## 5. Page recipe (for the page-redesign agents)

Redesign a page **inside** the shell; never add chrome. The shell already gives the sidebar,
the top bar with "Where you are" (section › page) and the palette.

```tsx
<div className="space-y-5">
  <PageHeader
    title={t("title")}                       // the page's one h1, 24px semibold
    badge={<Badge tone="success">{t("status.active")}</Badge>}  // record pages only
    description={t("description")}           // one line
    // breadcrumb only for records under a list (3+ crumbs): Home › Students › Sample student A
    actions={
      <>
        <ButtonLink href="/students/new">{t("add")}</ButtonLink>        {/* the one primary */}
        <Menu label={t("more")} variant="button" trigger={t("more")} entries={…} />
      </>
    }
  />
  <section aria-label={t("kpi.label")} className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
    {/* ≤ 4 KpiCard, real numbers only, each with href to the list behind it */}
  </section>
  <DataTableV2
    id="students" caption={t("list.caption")} captionHidden
    columns={columns} state={rows} rowKey={(row) => row.id}
    toolbar={<form role="search" …><SearchInput label={t("search")} name="q" />…</form>}
    chips={chips} onRemoveChip={removeChip} onClearFilters={clearAll}
    emptyTitle={t("empty.title")} emptyBody={t("empty.body")} emptyAction={…}
    footer={<Pagination … />} stacked
  />
</div>
```

- **Spacing**: `space-y-5` between page blocks, `gap-3` between KPI cards, `gap-4` between
  cards; cards pad themselves (`Card` `md`). A hairline and the resting shadow of §3.6, nothing more.
- **Headings**: one `h1` (PageHeader); sections `h2` (Card title, 16-18px semibold); cards
  inside cards `headingLevel={3}`.
- **Lists**: `DataTableV2` for record lists (selection only with bulk actions); `Table` +
  `TableScroll` for grids, ledgers and registers; `SheetGrid` for editable sheets (§4.1).
- **Numbers**: `num` on every amount, count and KPI; numeric columns `numeric`; ₹ in the
  header; Indian grouping from `lib/format`.
- **Status**: `Badge` for record states, `Pill` status tints for workflow states, always with
  text; colour never alone.
- **Forms** (§4.4): labels above, errors under the field plus `ErrorSummary` after a failed
  submit, `SaveBar` for explicit save, `Steps` for multi-step jobs, one primary button.
- **Empty states**: first use = what this is + one action; no results = "Clear filters"; no
  permission = who can grant access; error = "Try again".
- **Sticky record header** (NFR-A11Y-011): a page about one record (a student, a staff member,
  an enquiry, a fee account, a certificate, an import, a platform school) passes `sticky` to `PageHeader`. From md (768px) up the header (the name as the
  `h1`, the status badge, the key facts in `description`: class and section, admission number,
  and the actions) sticks under the top bar on the canvas, full width over the gutter; the
  breadcrumb above it scrolls away. `StickyHeader` measures the top bar (it wraps on narrow
  screens) and sets the offset through the CSSOM, never a `style` attribute; once stuck it shows
  the bottom hairline (`data-stuck`), nothing else changes, so there is no layout shift and no
  motion. While it sticks, the page's `scroll-padding-top` grows by its height (WCAG 2.4.11), and
  is given back when the page closes. Below md and in print it is a plain header. Keep the key
  facts on one or two lines so the bar stays under ~120px at 1366×768. List and settings pages
  never stick their header.
- **Overlays**: `ActionDialog` (with `consequence`) for decisions, `Drawer` for details or
  filters, `Menu` for row and "More" actions, `Popover` for small choices, `useToast()` for
  background results (never for form errors).
- **Strings**: every new string in `en` (and `te` for parity; `i18n/messages.test.ts`); reuse the
  `ui` namespace for generic component text.
- **Do not** change BFF routes, API calls or query keys while restyling; do not add
  dependencies; no `style` attributes; keyboard and 1366×768 first, then phones (§5.7).
- **Checks** per page: its feature tests, `app/english-only.test.tsx`, `npm run lint`,
  `typecheck`, `test`, `build` (apps/web), and the e2e responsive and a11y suites.

### 5.1 Responsive layout

Every screen must work at **1366×768** (office PC, the design baseline) and **375×812** (phone),
in English (and in Telugu while it is switched on, §5.4): no horizontal page scroll, nothing past the screen or its card edge, no
clipped text (a decorative, `aria-hidden` sample-data illustration with a caption may be
cropped, §5.6), touch targets of at least 24×24 px (WCAG 2.5.8; inline links in a sentence and
well-spaced small targets are the exceptions). Breadcrumb links (the page header trail and the
top bar's link back to the list) are `inline-flex min-h-6 min-w-6` (44px tall on touch), and on a
tablet (768-1023px) the top-bar label truncates inside the link, so the target keeps its size in
Telugu too (unit checks in `AppShell.test.tsx` and `primitives.test.tsx`). `e2e/responsive.spec.ts` checks all of it for
every screen (`make e2e` with `E2E_STAND_IN=1`, on every pull request); `e2e/audit/responsive.audit.ts`
sweeps ten viewports with screenshots (`make e2e-audit`, nightly).

- **Spacing scale** (`globals.css`): `--page-gutter` 16px on phones, 24px from md, 32px from lg
  (utility `px-page`, outside the consoles); `--shell-gutter` 16/24px (`shell-gutter`, inside
  the consoles); `--content-max` 108rem (`shell-frame`). Both gutter utilities add the
  safe-area insets (`viewport-fit=cover`), which are 0 on desktops.
- **Full height**: `min-h-viewport` / `h-viewport` write `100vh` first and `100dvh` second, so
  browsers without dynamic viewport units keep the `vh` value.
- **Shell**: one sidebar, beside the page from lg, in a modal drawer below lg (§5.2).
- **Cards** carry `min-w-0`, so in a grid or flex row they shrink to their track and a wide
  child scrolls inside instead of pushing the page wider.
- **Tables** always sit in `TableScroll` (or `DataTable`): `position: relative` keeps sr-only
  captions inside the scroll box. Use `stickyFirstColumn` when the first cell names the row.
- **Long strings**: `body` has `overflow-wrap: break-word`; `dd` values and the page title wrap
  anywhere; use `break-anywhere` for emails, IDs and URLs in flex rows.
- **Dialogs** are `w-[min(<n>rem,calc(100vw-2rem))]` and `m-auto` from 640px and bottom sheets below it (§5.7); padding tightens below sm
  and the footer buttons share the row on phones. The native modal keeps them inside the
  viewport and scrolls a tall body.
- **Buttons** wrap a long (Telugu) label below sm instead of overflowing.
- **Motion**: see §5.5. Buttons fade colour only on fine-pointer hover and only without
  `prefers-reduced-motion`; under it every transition and animation is cut to 0.01ms
  (`globals.css`). The drawer slides in (260ms, drawer curve) and out (150ms) only without
  reduced motion.
- **Print** is unchanged by all of this: chrome is hidden, scroll regions print in full, table
  headers wrap and A4 content stays inside the page (checked in `e2e/responsive.spec.ts`).

### 5.2 Shell: the one sidebar

**A long menu starts with the day (FR-FIT-132).** With more than 20 entries the sidebar shows a first
group "Every day" (`components/shell/daily-menu.ts`: the role's most used pages, each moved there, never
shown twice); the other groups fold (`SidebarNav` `foldable`, state in `components/ui/menu-folds.ts`), the
one with the current page is open, and "Show the whole menu" is a preference of the computer (`sos.menu`).
Other words for a page ("day book", "logo") live in `nav-words.ts`, matched by the palette and by Ask's
"where to look", never shown. A record search of the palette (`record-search.ts`) may have several groups
(`PaletteSearch.groups`).

There is exactly **one** navigation column. The icon rail and the separate list panel of 0.2
are gone (product owner, 2026-09-29). `components/shell/Sidebar.tsx` is rendered by `AppShell`
from the same props in two places: beside the page (`data-sidebar-mode="inline"`, lg and up) and
inside the menu drawer (below lg, only while open). Never both are visible or in the
accessibility tree.

**Anatomy, top to bottom**

| Part       | School                                                                                                                                                                            | Platform                                    |
| ---------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------- |
| Brand      | `Wordmark` (accent mark + "SchoolOS"), a link home; the collapse button at the right                                                                                              | Same, amber mark, link to `/platform`       |
| Context    | "Current school" + the school's name (GET `/me/schools`); "Switch school" for people in several schools                                                                           | The amber "Platform admin" badge            |
| Navigation | `<nav aria-label="Main">`, permission- and feature-filtered groups under sentence-case 12px headings; each item is icon + label in a 32px row (44px on touch); scrolls on its own | `<nav aria-label="Platform">`, same pattern |
| Account    | `<section aria-label="Your account">`: one row: initials, name (heard as "Signed in as …") and role as a link to "Your account", then the lock (seen as "Lock", named "Lock now")                                                        | Same with "Sign out"                        |

The **top bar** (48px, sticky, on the canvas with a hairline under it) holds, from lg, **"Where
you are"** (`<nav aria-label="Where you are">`: the current item's section, then the item, a
link back to its list on a sub-page; computed with `activeHref` from the same `sections` the
sidebar renders, so it never names a page the menu hides), then **"Search or jump to…"**
(`Ctrl K`, opens the palette, §5.9), the notification bell, the language switch and the
**preferences** menu ("Your preferences": Row density, Search or jump to). Below lg: the "Menu"
button, the wordmark (text hidden below sm) and the same tools. Page titles stay in each
page's `PageHeader`. Nothing is shown twice: "Switch school", the signed-in name and "Lock now" moved
from the top bar into the sidebar; the idle-timeout warning is mounted once by the shell
(`AppShell` `session`), never inside the sidebar.

**States.** Item: muted text and icon; hover: filled row (`surface-muted`, platform
`platform-hover`) with full-contrast text; keyboard focus: the 3px focus ring (accent; amber on
the platform chrome); current page: `aria-current="page"`, `accent-soft` row, semibold text and a 2px
accent bar at the start edge (the accent; platform amber `platform-accent`), so the state
never relies on colour alone. Exactly one item is current (the most specific match;
`activePattern` for sub-pages).

**Breakpoints.**

- **lg (1024px) and up:** sticky, full-height sidebar (`h-viewport`), 240px wide (compact 56px);
  the menu scrolls inside it (`overflow-y: auto`, `overscroll-behavior: contain`) while the
  header and the account stay put. At 1366×768 the page keeps 1126px minus gutters.
- **Below lg:** the "Menu" button (44px) opens the same sidebar in the **modal `<dialog>`
  drawer** (`.drawer`, 20rem or the screen minus 48px): focus moves to its close button and
  cannot leave it (the page behind is inert and does not scroll), Escape, the close button, a
  tap on the dimmed page, following a link or widening the window to lg close it, and focus
  returns to the button. It renders its content only while open, so there is one "Main"
  landmark. It is never compact.

**Compact mode.** The collapse button ("Collapse menu" / "Expand menu") or **Ctrl+\\** switches the wide
sidebar to icons only. Labels, headings and the school name stay in the DOM as `sr-only`, so
every link keeps its accessible name; headings become thin dividers. On hover and keyboard focus
a label appears beside the item (`.sidebar-tip`: fixed, so the scrolling menu does not clip it;
`aria-hidden`, because it repeats the name; it stays while the pointer is on it and Escape hides
it, WCAG 1.4.13; placed through the CSSOM, never a `style` attribute). The choice is remembered
per viewer on this computer: `localStorage` `sos.sidebar` (a UI preference only, never tokens or
personal data), every access in try/catch. The root layout runs a tiny inline script in `<head>`
(with the CSP nonce) that sets `<html data-sidebar="collapsed">` before the body is parsed, so
the compact width is right on the first paint (no layout shift); the `collapsed:` Tailwind
variant (`globals.css`) styles only inside the inline sidebar. React reads the attribute with
`useSyncExternalStore` (server snapshot "expanded"), so hydration never mismatches. Without
storage the sidebar simply starts expanded.

**Menu scrollbar.** The menu scrolls on its own with a thin, faded-ink thumb on a clear track
(`scrollbar-quiet`, a little darker while the pointer is over the menu; faded white on the operator
chrome). In the compact rail the scrollbar's room is reserved on both sides
(`scrollbar-gutter: stable both-edges`, no side padding), so the icons and the active highlight
stay centred whether or not the menu scrolls.

**Themes.** School: the sidebar and top bar sit on the canvas tone (so they read quieter than
the white content) with hairlines. Operator console: dark neutral sidebar and top bar
(`platform-chrome`: amber focus ring), amber mark, badge and active bar, and (v1.1) a 2px amber
marker along the top edge of the top bar and the sidebar; the phone bottom bar uses the
platform colours (owner decision 2026-10-18). Operator lists are `DataTableV2` with their
filter form in the toolbar (`FilterCard bare`), per-table preferences under `platform.*` ids;
money, counts, rates and times use SOS Figures (`Figure`, `numeric` columns), mono only for
IDs (plan version, audit sequence). Pairs in §7.

**Telugu.** Every label is in `messages/*.json` (`shell` namespace plus the existing nav keys);
the language switch in the top bar shows only while Telugu is switched on (§5.4).
Labels wrap to a second line instead of being cut off (no `truncate` in the sidebar); names and
school names use `break-anywhere`.

**Print.** Sidebar, top bar, drawer and label carry `data-print="hide"`; A4 pages are unchanged.

**Checks.** `components/shell/AppShell.test.tsx`, `SchoolShell.test.tsx`,
`ui/primitives.test.tsx` (vitest); `e2e/responsive.spec.ts` (drawer on a phone, sidebar and
compact mode at 1366×768, en and te, no horizontal scroll) and `e2e/a11y.spec.ts` (axe clean
expanded and compact, one Main landmark).

Web-platform features used here and their status: `dvh` (Baseline 2022, with the `vh`
fallback), `env(safe-area-inset-*)`, `:has()` and `:modal` (Baseline widely available),
media query range syntax, `overscroll-behavior`, `overflow-wrap: anywhere`, native modal
`<dialog>` (inert background, Escape close request).

### 5.3 Ask chat patterns

Ask the school is a chat (FR-KB-005, FR-KB-008, FR-KB-012; code in `features/ask/`). It lives
inside the one shell: **no second sidebar**. Conversation history is the Ask item's sub-list in
the sidebar (§5.2) and the All chats page.

**Routes.** `/ask` (new chat), `/ask/c/{conversationId}` (a conversation, deep-linkable; `#m-{query
id}` scrolls to one message and highlights it), `/ask/history` (All chats), `/ask/memory` (Manage
memory), `/ask/search` and `/ask/verified` (unchanged). `/ask` and `/ask/c/{id}` share the
`(chat)` layout, which mounts one streaming controller (`AskChatProvider`) and the chat screen,
so a new chat keeps streaming (and keeps focus in the composer) while the URL moves to its
conversation on the answer's `meta`. Leaving the chat stops the answer (the API records it
`cancelled`).

**Anatomy, top to bottom** (a full-height white card, `.chat-canvas`):

| Part           | What it is                                                                                                                                                                                                                                                                                                 |
| -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Header         | The chat's title as the page's `h1` (wraps, never cut off), "Chat options" (disclosure: pin, rename, delete, Manage memory, All chats) and the Ask tabs                                                                                                                                                    |
| Empty state    | Greeting with the first name ("Good morning, Lakshmi") and the school, the composer centred, four example cards (they only fill the box; nothing is sent until the member asks)                                                                                                                            |
| Thread         | `role="log"` with `aria-live="off"`, max 48rem wide. Each turn: the question as a right-aligned bubble (`surface-sunken`), then the answer (`<article aria-label="Answer">`) full-width beside the AI mark                                                                                                 |
| Answer         | Live status line → streamed preview ("Draft answer, not checked yet", caret) → the checked `final` text as restricted markdown with superscript citation chips → outcome alerts (search-only, not found, refused, error) → Sources (cards) → actions → memory notes → follow-up chips (latest answer only) |
| Composer       | Sticky at the bottom over a white fade (`.chat-dock`); auto-growing textarea (max 40vh, then scrolls), toolbar with the memory indicator, a counter from 800 of 1000 characters, and the send button that becomes Stop; hint and shortcuts below                                                           |
| Jump to latest | Floating pill above the composer when the reader scrolled up; a dot when new text arrived                                                                                                                                                                                                                  |

**Streaming semantics** (docs/06 §5.1, unchanged): `delta` is an unchecked preview; `final`
replaces it (crossfade) and later `token`s are ignored; `status` events drive the live line
(Understanding your question… · Searching school documents… 4 found · Searching your past chats… ·
Reading student records… · Writing the answer…), which folds into "Worked for 4 seconds · 3
sources" (a native `<details>` listing the steps). Events are folded as they arrive but painted at
most once per animation frame, and only the streaming turn re-renders (`ChatTurn` is memoised).
The preview holds back half-typed markdown (`**`, `[`, table rows, bare list markers) until it
closes, and is revealed word by word with `requestAnimationFrame` at a pace that grows with the
backlog (never splitting a Telugu word). The user's question appears at once and the status line
within a frame; a failed request puts the question back into the box. After Stop the partial
preview stays, marked "Stopped", with "Ask again".

**Markdown** (`markdown-parse.ts`, in-house, no dependency): paragraphs, bold lines for headings,
lists (one nested level), GFM tables (in a focusable `table-scroll` region), quotes, code,
bold/italic/strike, inline code. No HTML is ever rendered (tags are dropped as text); link targets
other than `sos://` are dropped and their label stays text; `sos://` links open the source's
screen. Only `[n]` markers of the answer's own citations become chips.

**Citations.** A chip is a link to its source card (`Source 1: <title>`); hover or keyboard focus
opens a popover (title, page, quote, "Open"), lazy-loaded, fixed-positioned by script through the
CSSOM, flipped above when there is no room, closed by Escape (focus stays on the chip), by
focus leaving or by scrolling (WCAG 1.4.13). Source cards: number, title link, page, the quote (at most 300 characters),
"Download version n" for documents. A source the member can no longer open reads "Source you can
no longer open", without text; the API then withholds that answer too (`answer_withheld`), which
reads "Answer hidden: … because you can no longer see one of its sources" with no copy or "Save as
verified answer". Past-chat sources (`sos://conversation/{id}#q{query}`) open that message.

**Stored answers still `streaming`** (being written in another window, or cut off unrecorded)
read "Answer not finished" with "Ask again", never as an error; while one is under five minutes
old the chat is read again every 10 seconds, so it appears when ready.

**Actions** (32px icon buttons with names and tooltips; always shown on the latest answer and on
touch screens, on hover and focus elsewhere; while streaming the row keeps its height but is
hidden so nothing jumps): copy (plain text with `[n]` and a numbered source list), ask again
(`regenerate_of`), helpful / not helpful (reason codes), "Save as verified answer"
(`kb.verified_answer.manage`), and "‹ 1 / 2 ›" between versions. The latest question can be
edited in place (`edit_of`; Enter sends, Escape cancels). "Answered from a recent identical
question" (`meta.cached`) offers "Get a fresh answer". "Earlier messages were summarised…" is a
quiet divider when the API says so.

**Memory.** "Memory updated · Manage memory" under an answer; a suggestion card ("Remember
this?") that saves only on Save (confirm) and deletes on Dismiss. The composer shows "Memory on"
(link to Manage memory, with a tooltip) when the school and the member have it on. Manage memory:
what memory is and is not, the switch (disabled with the reason when the school switched it
off in school settings, `ai_memory_enabled`), items with edit/delete and save/dismiss for
suggestions, add (1-200 characters), "Forget everything" (confirm). While memory is off for the
member, adding, editing and saving are disabled with the reason (deleting still works); at 30
items adding is disabled ("Memory is full"). Every refusal says why and what to do, from the
API's codes: a 422 field code (`memory_personal_number`, `memory_date`, `memory_long_number`,
`memory_too_long`, `memory_empty`, `memory_seen_record`, `memory_others`, `memory_unsure`: "This
can't be remembered" with the reason), 503 `memory_check_unavailable` (nothing saved, the text
stays in the box), 409 `memory_off` (the switch is read again) and `memory_full`, 404 for a
suggestion that expired after 24 hours. Renaming a chat refuses a full Aadhaar number before
sending and explains 422 `title_*`; a changed chat (412) says so; a question in a deleted chat
(404) and ask-again of a replaced answer (409 `message_superseded`, `message_not_revisable`) are
explained and the question stays in the box.

**Keyboard.** Enter sends, Shift+Enter adds a line, Ctrl+Enter always sends; never while an input
method composes (`isComposing`, keyCode 229: Telugu keyboards); on touch-first screens Enter adds
a line. `/` moves to the question box when not typing elsewhere (it only moves focus). Alt+N
starts a new chat (matched by `code`, so it works with the Telugu layout, and never with AltGr).
Chosen to avoid browser and AT shortcuts: Chrome/Edge use Ctrl+Shift+O (bookmarks/favourites) and
NVDA uses Ctrl+Alt+N (start NVDA).

**Scrolling.** The page scrolls (not an inner box). The thread follows new text while the reader
is within 96px of the end; wheel, touch or keys away from the end unpin it (our own scrolling
never does). Each conversation's position is remembered for the page view. Long threads render
the newest 30 turns ("Show earlier messages" adds more) and older turns use `content-visibility:
auto` where supported (progressive enhancement; the cap works everywhere).

**Motion tokens** (`globals.css`): `--motion-enter` 180ms (message, note and chat fade + 6px rise),
`--motion-quick` 120ms (popovers, dialogs, send/stop morph), `--motion-stagger` 50ms (follow-up
chips, example cards), `--ease-out` cubic-bezier(0.2, 0.8, 0.2, 1); the status shimmer is a 2s
gradient on one line of text; the caret blinks at 1s. Only transform and opacity animate (plus
the shimmer's background position). Under `prefers-reduced-motion: reduce` nothing moves: no
entrance, no shimmer (plain `ink-muted` text), no caret blink, streamed text appears at once and
scrolling is instant; a highlighted message keeps a still tint. Forced colours: the shimmer is
plain text and the caret `CanvasText`.

**Accessibility.** One polite status region announces the step names (not counts, not words) and
then "The answer is ready." with the checked answer as plain text once; the log itself is silent.
Everything is reachable by keyboard with the visible focus ring; popovers and menus close with
Escape and return focus. Colours reuse §7 pairs (`ink-muted` on white 7.45:1, `violet-ink` on
`violet-soft` 6.77:1, `primary` on `primary-soft` 5.22:1, `on-action` on `action` 17.36:1).
Telugu: the sans with `:lang(te)` line height; chat titles are the one place the sidebar
truncates (single line, `leading-relaxed` so glyphs are not clipped; full title in `title` and
the accessible name; the responsive check allows exactly this one-line ellipsis). Everything
else wraps: the chat title, source titles and quotes.

**Checks.** `features/ask/ask.test.tsx`, `chat.test.tsx`, `chat-units.test.tsx`,
`history-memory.test.tsx` (vitest); `e2e/ask.spec.ts` (keyboard journey, Stop, search-only, All
chats, memory, phone in Telugu, axe), the new pages in `e2e/responsive.spec.ts` and
`e2e/a11y.spec.ts`. Web-platform features used: `ResizeObserver`, `IntersectionObserver`,
`requestAnimationFrame`, `matchMedia`, `navigator.clipboard`, `background-clip: text`,
`content-visibility` (progressive), regex lookbehind (all Baseline widely available except
`content-visibility`, which has the DOM cap as its fallback).

### 5.4 Languages: English first, Telugu behind one switch (ADR-0036)

The product owner decided on 2026-09-30 to launch in English and hide Telugu everywhere for now.
Telugu is **hidden, not deleted**: catalogs, fields, previews, fonts and their tests stay in the
code, dormant, so it returns by configuration.

**Parent-facing surfaces are the exception (R2, ADR-0044, owner decision D9).** The public parent
pages and verification page (§5.8), WhatsApp templates and printed parent slips and forms follow
the school's `parent_language` (or the guardian's own choice), **not** this switch; they load Noto
Sans Telugu only when their language is Telugu. Everything staff see stays as described below.

**The switch.** `SOS_TELUGU_ENABLED` (default `false`), the same variable as the API's. The web app
reads it **only** in `src/i18n/languages.ts` (`teluguEnabled()`, `enabledLocales()`,
`uiLocale()`), at run time on the server: the proxy, layouts, pages, route handlers and the BFF.
It is never inlined into a browser bundle; one image serves both settings. Client components ask
`useTeluguEnabled()` / `useEnabledLocales()` from `src/i18n/LanguagesProvider.tsx`, which the
locale layout fills; without a provider only English is on. `app/client-boundary.test.ts` fails if
a client module imports the server reader or code reads the variable anywhere else.

**No locale in any URL** (product owner, 2026-09-30: "just remove the prefix system across
the site"). Every page has one address in every language: `/`, `/students`, `/ask/c/<id>`,
`/platform/schools`, `/sign-in`, `/welcome`, `/features`, … next-intl runs with
`localePrefix: "never"` (`src/i18n/routing.ts`); the proxy (`src/proxy.ts`) rewrites each
request internally to `app/[locale]/…` (the folder stays, so layouts and pages keep their
`locale` param and nothing else moved). The language comes from the `NEXT_LOCALE` cookie, then
`Accept-Language`, among the switched-on locales only. There are no `hreflang` alternates by
path (no `Link` header). Old `/en/…` and `/te/…` links answer **308** to the same path without
the prefix (query kept, every security header set, leading slashes collapsed so
`/en//evil.example` stays on this site); while Telugu is on, an old `/te/…` link (and `/en/…`)
first stores its language in the cookie. Links go through `Link`/`useRouter`/`redirect` from
`@/i18n/navigation` or are plain prefix-less paths; never build `` `/${locale}/…` ``. Return
addresses (`next`) are prefix-less paths (`safeNext` drops an old prefix and still refuses
anything that is not a same-origin path). The language switcher (Telugu on only) is a pair of
buttons (`aria-pressed`, each name in its own `lang`) that write the cookie
(`src/i18n/locale-cookie.ts`: `path=/`, one year, `SameSite=Lax`, `Secure` over https) and
reload the same page: a full reload, because `<html lang>` and every cached API answer change
with it.

**With the switch off:**

- **Routing.** Only English is negotiated: `Accept-Language: te` and a stored
  `NEXT_LOCALE=te` cookie are ignored (and left alone for when Telugu returns: the proxy writes
  no language cookie while Telugu is off), an old `/te/…` link lands on the same prefix-less
  English page, and the locale layout 404s a `te` param that slipped past the proxy. The BFF asks
  the API for English only.
- **Messages.** The Telugu catalog is never loaded (`src/i18n/messages.ts`). English strings that
  talk about Telugu ("in English and Telugu", "Write in English, Telugu or a mix") are replaced by
  their English-only wording from `messages/en.telugu-off.json`: same keys, same ICU arguments
  (tested). Keys that name Telugu for a Telugu-only control (`*.te`, `*_te`, `*.telugu`,
  `teField`, `summaryTe`, …) stay in `en.json` and are rendered only while Telugu is on.
- **Screens.** No language switch (school, platform, public pages); no `*_te` input (class names,
  letterhead, notices, platform banners); no language choice where English is the only one
  (school settings, invite and profile language, export file language, document language,
  verified-answer language, owner language when provisioning); no Telugu column, list line,
  summary or preview (notice list and preview, circular summary, finding explanation, UI
  reference). Where the API still requires a Telugu value (`ClassCreate.display_te`,
  `AnnouncementIn.title_te/body_te`), the English text stands in, never asked for; where a stored
  Telugu value exists (letterhead, class name, a person's or a school's language), it is kept
  and sent back unchanged. Data is not UI: a Telugu-script name copied from a register still
  shows as data.
- **Fonts.** No Telugu `@font-face`, preload or font-family stack reaches the browser (§3).

**How to write a screen.** Show a Telugu field, column, option or preview only under
`const telugu = useTeluguEnabled()`; build the form schema for the fields you show (see
`classCreateSchemaFor`, `announcementSchemaFor`, `noticeEnglishSchema`) and fill a hidden
required value through the form's `extra`. Pure helpers that combine languages take
`{ telugu }` and default to English (`noticeText`, `noticeComplete`).

**Strings.** Every UI string exists in `en`. While the switch is off, `te` entries are
optional: keep the existing ones and add a `te` value when you add a key (the parity test in
`i18n/messages.test.ts` still pins en/te keys so the catalog is ready when Telugu returns); if you
add an English string that mentions Telugu, add its English-only wording to
`en.telugu-off.json`.

**Tests.** Default renders are English-only: `renderWithIntl(ui)` renders with Telugu off and
the `en.telugu-off` wording; a Telugu render (`"te"`) or `{ telugu: true }` switches it on
explicitly, and every Telugu test does so. `app/english-only.test.tsx` renders every page under
`app/[locale]` with the switch off and fails on Telugu script, the word "Telugu", `lang`/`hreflang`
te, `/te` links, a link, form or resource whose address names a locale (`/en/…`, `/te/…`),
`*_te` fields or a language switch (`app/no-locale-urls.test.tsx` checks the shells' links and
the switch with Telugu on); each feature's tests pin its forms and
bodies. e2e: the default project runs with the switch off (`e2e/english-only.spec.ts`: the
308 from old `/te` and `/en` URLs, no open redirect, a Telugu browser with a `te` cookie, the font
404, school and platform pages); `chromium-telugu` runs a second server from the same build with
the switch on and re-runs the tests tagged `@telugu`, choosing Telugu the way the switcher does,
through the `NEXT_LOCALE` cookie (`e2e/support/telugu.ts`: `selectLanguage`, `inTelugu`,
`openIn`), plus the switcher, cookie and Accept-Language checks in `e2e/smoke.spec.ts`.

**Bringing Telugu back.** Set `SOS_TELUGU_ENABLED=true` (API and web), review the Telugu catalog,
templates and prompts, run the `@telugu` e2e and the Telugu evals, and record it in a new ADR.

### 5.5 Motion

SchoolOS is a crisp work tool used all day on office PCs: motion is **rare, short and
functional** (feedback, spatial consistency, preventing a jarring change). Rules follow the
design-engineering skills in `.claude/skills/` (Emil Kowalski); this section wins on conflict.

**Tokens** (`globals.css` `:root`, mirrored in `src/lib/motion.ts`; `lib/motion.test.ts` fails
when they drift):

| Token               | Value                             | Use                                             |
| ------------------- | --------------------------------- | ----------------------------------------------- |
| `--ease-out`        | `cubic-bezier(0.23, 1, 0.32, 1)`  | everything that enters or exits                 |
| `--ease-in-out`     | `cubic-bezier(0.77, 0, 0.175, 1)` | movement on screen                              |
| `--ease-drawer`     | `cubic-bezier(0.32, 0.72, 0, 1)`  | the menu drawer                                 |
| `--duration-swap`   | 120ms                             | a menu leaving, the next page or tab panel      |
| `--duration-press`  | 140ms                             | button press (scale 0.97)                       |
| `--duration-quick`  | 150ms                             | popovers, every exit                            |
| `--duration-enter`  | 200ms                             | dialogs, alerts, a changed number, content fade |
| `--duration-drawer` | 260ms                             | drawer slide-in                                 |

Never `ease-in`, `transition: all` or `scale(0)`; UI motion stays under 300ms; exits are faster
than entrances. The Ask chat keeps its own `--motion-*` durations (§5.3) on the shared curve.

**What moves**

| Where                                                | Motion                                                                                                                | Tool                                                    |
| ---------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| `Button`, `IconButton`, top-bar controls             | `.pressable`: scale 0.97 while pressed; colour fades only on fine-pointer hover                                       | CSS                                                     |
| `Dialog`, `ActionDialog`, `FormDialog`, `FlagSwitch` | enter: fade 150ms + scale 0.97→1 200ms, centred, backdrop fades; exit: 150ms fade + scale 0.97, then `close()`        | CSS (`.dialog-motion`) + WAAPI (`lib/dialog-motion.ts`) |
| Menu drawer (below lg)                               | slides in 260ms on the drawer curve, leaves the same way in 150ms; backdrop fades                                     | CSS + WAAPI                                             |
| Notification panel                                   | grows out of the bell (origin top right): fade + scale 0.97, 150ms, `inert` while it fades out; Escape closes at once | WAAPI (`useLeave`, `play`)                              |
| `Alert live`                                         | rises 4px while fading in, 200ms                                                                                      | CSS (`.alert-in`)                                       |
| `KpiCard` / `StatCard` value                         | a change from one real value to another rises in (`TickValue`); first value and "—"→value do not                      | CSS (`.value-tick`)                                     |
| `DataTable`, home work cards                         | content that replaces a skeleton fades in (`LoadFade`); cached/server data does not                                   | CSS (`.content-in`)                                     |
| Skeleton                                             | shimmer (flat under reduced motion)                                                                                   | CSS                                                     |
| Command palette                                      | fade + scale 0.98→1, 150ms; closes at once                                                                            | CSS (`dialog.palette[open]`)                            |
| `Menu`, `Popover` panels                             | fade + scale 0.97 from the trigger corner, 120ms                                                                      | CSS (`.menu-in`), only after a user action              |
| Bulk bar, toasts                                     | rise 8px + fade, 150ms                                                                                                | CSS (`.bar-in`)                                         |
| `Drawer` (end side sheet)                            | slides in from the end, 260ms drawer curve; leaves with the modal fade                                                | CSS + WAAPI                                             |

**The shared small motions (wave U1-3, FR-UI-040..047; `lib/use-feel.ts`, `lib/input-modality.ts`).**
They sit in the shared components and the shell, so a screen gets them without doing anything. A
rule for all: **after a pointer press only.** `usedPointer()` knows whether the last input was a
press or a key; someone working from the keyboard never sees any of them.

| Where                                       | Motion                                                                                                                               | Hook or class                   |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------- |
| `Menu`, `Popover` closing                   | back to the corner it came from: fade + scale 0.97, 120ms, `inert` meanwhile; Escape and keys close at once                          | `useLeave(open, ref)`           |
| `SegmentedControl`, `Tabs`                  | the white thumb slides to the new choice, 150ms, from where it is when pressed again                                                 | `useSlidingThumb(track, key)`   |
| `Tabs` panel, the page inside `AppShell`    | fades from 40% in 120ms; banners, sidebar and top bar stand still                                                                    | `useSwapFade(ref, key)`         |
| A link to a page that is slow to come       | the marker the destination will have (sidebar bar, bottom-bar line) after 120ms, breathing                                           | `LinkPending`                   |
| Up to three rows added to a list on screen  | rise in from 4px, 200ms; the first load, sorting, paging and filtering replace rows and never move (this one also after a key press) | `useArrivals` (`TBody`, lists)  |
| `SaveBar` "Saved"                           | a small tick lands beside the words                                                                                                  | `.saved-tick`                   |
| `Milestone` (day closed, cards approved, …) | the tick lands in 240ms and one ring leaves it in 600ms; a few times a day at most, and the words never wait                         | `useJustDone`, `data-celebrate` |
| A `.card-link` under a mouse                | lifts: the opacity of its shadow layer, 150ms                                                                                        | CSS                             |

Skeletons have the shape of what follows (`LoadingState` `variant="table"`: a header strip and rows
of `--row-height`; `"text"`: lines of small text), so content arrives where its placeholder stood.
Wide tables and the sidebar menu show a soft shade at an edge that has more behind it (CSS only,
gone when that end is reached).

**Deliberately not animated** (the skills' frequency and keyboard gates): the sidebar's active item
and compact switch; everything in the table above after a key press; `<details>` (often opened from
the keyboard; no Baseline height animation); rows leaving a table, sorting and keyboard movement in
grids; the first load of a page; the Escape close of the notification panel; density, column, sort
and paging changes. **Toasts (v1.0, owner decision 2026-10-18):** a CSS-only `ToastProvider`
(classes only, no injected `<style>`, so the nonce CSP holds) for results of background work;
form results and errors stay inline (`Alert live`, `ErrorSummary`). Sonner stays rejected (it
injects a `<style>` element at run time).

**Reduced motion.** Every rule sits in `@media (prefers-reduced-motion: no-preference)`; the
reduce query still cuts any leftover transition to 0.01ms. `closeDialog()` closes at once.
`play()` and `useLeave()` do nothing: the panel is simply there, or gone.

**No animation library, and the CSP (SEC-010).** The Motion library left in wave V1 (FR-SHW-060):
43 KB of every console page's first load, used by one panel. The CSP has no `'unsafe-inline'` for
styles, so nothing in the server HTML may carry a `style` **attribute**; motion comes from CSS
classes and the Web Animations API (`lib/motion.ts`), which set styles through the CSSOM (allowed).
Content is never hidden waiting for JavaScript. A panel that fades out stays in the DOM for its
exit (`useLeave`) and is rendered `inert` while it leaves, so it takes no focus and no click meant
for the page underneath. `server-html.test.tsx` renders the console to HTML and fails on any
`style=` attribute.

**Parts that load on demand (FR-SHW-061, FR-SHW-063).** A dialog or panel few people open is
`lazyPart(() => import("./X").then((module) => module.X))` (`components/ui/LazyPart.tsx`), never
`React.lazy`: when its script does not arrive it says so in its own place with "Try again", and the
rest of the page, with everything typed on it, stays. A form's rules are a function,
`schema={(z) => z.object({ … })}`: zod is fetched when the dialog opens (`prepareOnMount` for a form
that is the page) and a failure is told in the form. What a screen keeps on the device is checked
with `lib/shape.ts`.

**Checks.** `lib/use-feel.test.tsx` and `components/ui/feel.test.tsx` (the shared small motions:
transform and opacity only, under 250ms, pointer only, reduced motion), `lib/motion.test.ts` (tokens, gating, no `ease-in`/`transition: all`/`scale(0)`),
`lib/dialog-motion.test.tsx`, `components/ui/motion-states.test.tsx`,
`components/shell/server-html.test.tsx`, the bell tests in
`features/notifications/notifications.test.tsx` (including `inert` during the exit); the
CSP-violation checks of the e2e specs.

**Component states** (polished in this pass): `Button` `loading` (spinner + `aria-busy`, pair it
with `disabled` and a "Working…" label), press feedback, `aria-busy` cursor; dialogs share
`DialogCloseButton`, a muted footer and a semibold title; `Table` uses tabular figures;
`Alert` wraps long text (`min-w-0`).

### 5.6 Public marketing pages

The public site for prospects (FR-IAM-001 public entry): `/welcome` (home; signed-out visitors to
the bare school home land here), `/features`, `/security`, `/pricing` and `/about`. Code in
`features/marketing/`, routes in `app/[locale]/{welcome,features,security,pricing,about}` outside
the `(school)` group; no session needed. Links are locale-free paths through `Link` from
`@/i18n/navigation`. Strings are in the `marketing` namespace of `messages/en.json`.

**Layout.** `MarketingShell` (Server Component): skip link, `SiteHeader`, `<main id="main">`,
footer with every page link. `SiteHeader` (client) is sticky and transparent over the hero; once
the page scrolls it becomes a white bar with a hairline (`data-scrolled`, colour only). From lg
it shows the wordmark, the four pages (`aria-current="page"` plus a dot on the current one),
"Sign in" and "Talk to us"; below lg a 44px "Menu" button opens the same links as a disclosure
panel: focus moves to the first link, Escape or the button closes it and focus returns to the
button; following a link, widening to lg, a click outside the header or Tab moving focus out of
it closes it (the open panel covers the top of the page and must never hide the focused
control, WCAG 2.4.11); while it fades out it is `inert`. The root's scroll padding clears the
4rem sticky header, so anchors and keyboard focus (also Shift+Tab back up the page) never land
under it. Content column `max-w-7xl` inside
`px-page`; sections `py-20 md:py-28`; section intros `mb-12 md:mb-16`; grids `gap-4 md:gap-5`.
Every grid and flex child in `.mk` may shrink (`min-width: 0`), so a wide illustration never
pushes the page past a 360px screen.

**Direction B, "Register paper" (v1.1; report §6.2, decision §12.1).** `.mk` redefines the
semantic colour tokens for the marketing scope, so every utility draws the paper palette: canvas
paper `oklch(0.975 0.008 95)` #f8f7f1, sheet surface `oklch(0.995 0.004 95)`, ruled hairlines
`oklch(0.89 0.012 95)`, warm ink `oklch(0.24 0.01 95)` (15.3:1), ink-muted 6.9:1, ink-subtle
5.1:1, and ONE accent, ledger green `oklch(0.45 0.09 165)` #0e6549 (6.6:1; `primary`, `accent`,
`brand`, `focus`, `info` all point at it). The primary button stays near-black (warm ink).
Product mockups add `.mk-app`, which restores the app's Quiet ledger tokens: they show the real
UI. The hero has no glows or grid: `.mk-grid` draws ruled register lines with a faint
ledger-green margin line that fade out downwards; "How it works" is a ruled register of the three
steps (`.mk-ruled`) beside the office illustration; the dark band (`.mk-night`) is flat ledger
ink `oklch(0.27 0.035 165)` (white 14.9:1, `--mk-night-muted` 9.8:1) with a white focus ring.
`features/marketing/register-paper.test.ts` recomputes these pairs. The product stories lie on flat
**desks** (`.mk-desk`, `-amber`, `-rose`, `-blue`, `-sand`: the illustrations' own fills; never
text directly on them). `.mk-pen` is the blue-black pen of handwritten names, `.mk-stamp` the
office's rubber stamp.

**Type.** Headlines are Instrument Serif 400 (`.mk-display` h1, `.mk-title` h2; slight optical
tracking, balanced wrapping); the home headline's accent phrase is the serif italic in ledger
green (latin italic file loaded by `MarketingShell` only). Under `:lang(te)` headings switch to
the sans, semibold, normal spacing and line height 1.5, and nothing is slanted. Body is PP Mori with
no font features switched on (FR-UI-065, §3.1).
`SOS Rupee` takes ₹ from the device first (the Inter file for that one sign is 85 KB), and
`SOS Serif Wait` / `SOS Sans Wait` are system fonts scaled to the web fonts' widths, so the swap
moves nothing (FR-UI-064). No small label above a heading: the heading says it (the eyebrows went in wave U1-4).

**Calls to action (owner decisions).** "Talk to us" is a plain `mailto:` link, shown only when
`SOS_PUBLIC_CONTACT_EMAIL` is set; there is no form and no lead data. "Sign in" goes to
`/bff/auth/login`. Without an address "Sign in" becomes the primary button and the home hero
offers "See how it works". **"Ask on WhatsApp"** (`WhatsAppLink`) is a secondary button beside
"Talk to us" (after "Sign in" when there is no address), shown only when
`SOS_PUBLIC_WHATSAPP_NUMBER` is set: in the header bar from lg (labelled from xl, 1280px;
between 1024 and 1279px a 40px square icon button, `iconOnly`, whose accessible name is still
"Ask on WhatsApp (opens WhatsApp)" and whose tooltip is the label, so the bar never wraps or
crowds the page links), in the phone menu below lg (1024px), the hero, both plan cards on
/pricing and the closing bands. `welcome.spec.ts` (@contact) checks the header stays one 64px
row with every control inside the screen and no sideways scroll from 320 to 1920px. It is a plain link
to `https://wa.me/<digits>?text=<encoded>` with the fixed greeting "Hello, I'd like to see
SchoolOS for our school." (`marketing.cta.whatsappMessage`; never student or other personal
data), `rel="noopener noreferrer"`, same tab, and an accessible name that starts with the
visible label and adds "(opens WhatsApp)" (WCAG 2.5.3). Unset or invalid: nothing is shown, no
placeholder number. wa.me is the only address outside the site a public page may link to.

**Settings** (read on the server at request time by `features/marketing/settings.ts`, never in a
browser bundle; unset or invalid means that part is not shown, no placeholder anywhere):

| Variable                     | Default | Use                                                                                                                                                                                           |
| ---------------------------- | ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `SOS_PUBLIC_CONTACT_EMAIL`   | unset   | "Talk to us" mailto in the header, hero, plans, closing band, footer and About. Must be a plain address (no `?`, `,` or spaces), else ignored                                                 |
| `SOS_PUBLIC_COMPANY_NAME`    | unset   | Footer "© {company}" line and the About contact block (≤ 200 characters)                                                                                                                      |
| `SOS_PUBLIC_COMPANY_ADDRESS` | unset   | About contact block; lines split on `\|` or `\n`                                                                                                                                              |
| `SOS_PUBLIC_WHATSAPP_NUMBER` | unset   | "Ask on WhatsApp" (wa.me link). An international number of 8-15 ASCII digits with an optional leading `+`, first digit 1-9 (e.g. `+91XXXXXXXXXX`); spaces, dashes or anything else mean unset |

**Dedicated hosts.** With `SOS_DEPLOYMENT_MODE=dedicated` (`platformEnabled()`) `/features`,
`/security`, `/pricing` and `/about` answer 404 and `/welcome` is a branded sign-in card only: a
dedicated host is one school's own address, not a sales site.

**Line illustrations (v1.1).** Five drawings in the line-interior style (skills-review.md §5),
drawn for SchoolOS: `office-register` (a clerk in a saree writes in the admission register),
`fee-counter` (an accountant hands a receipt to a parent and her daughter), `certificate-check`
(a principal holds a certificate; a clerk checks its code on her phone), `timetable-board` (a
teacher at the class timetable with two students), `records-almirah` (a clerk files a folder in
a locked steel almirah). Indian clothing, mixed genders and ages, four skin tones; no
religious, festival, flag or caste-coded imagery. One 1.6px warm-ink line, paper, wood and steel
fills, the ledger green and amber as small accents only; no gradients, filters, opacity or text.
Files are static SVG in `apps/web/public/illustrations/` (480×360 viewBox, a `<title>`,
presentation attributes only, 7-12 KB each), served as `<img>` from `'self'` by
`components/ui/Illustration` (decorative `alt=""` by default; `alt` only when the picture adds
meaning), lazy unless `priority`. Decorative art is hidden under `forced-colors: active`
(`.sos-illustration[alt=""]`, globals.css) and always prints. `EmptyState` takes
`illustration` for first-use and session pages (keep the icon for no-results and in-table
states). Used on the home page (the readers' section and the closing call), the hero of /features, /pricing, /about and
/security (from lg), the not-found and no-access pages and `/dev/ui`. The Docker image copies
`public/` into the standalone output. `components/ui/illustrations.test.ts` lints every file
(registered in `ILLUSTRATIONS`, at most 30 KB, no script, style, class, handlers, `href`,
`url()`, `<image>`/`<use>`/`<foreignObject>`, gradients or opacity; colours only from the
illustration palette). The MengTo kit scripts were not run; their lint rules were ported.

**Product stories (wave U1-4; FR-UI-055..058).** The product explains itself with small live
mock-ups (`mockups.tsx`) built from the app's own parts (Badge, Pill, Avatar, Icon, button classes)
on the app's own tokens (`.mk-app`): HTML, CSS and inline SVG only, crisp at any DPI, no image
requests, no style attributes. Each carries a "Sample data" tag and made-up people and numbers
(kept in the file; labels are in `marketing.mock`), sits in a `<figure>` whose picture is
`aria-hidden` and whose `figcaption` (sr-only) describes it, holds nothing focusable and keeps AA
contrast like real UI. The hero is the school's admission register open beside the list typed for
the board; the others are a teacher's phone, the fee counter and its receipt, a change request, an
Ask answer, a notice on WhatsApp, the weekly brief, an import, a finding, a pre-check sheet, a
certificate and the audit log. Draw a mock **finished**; then give its parts `.mk-step` and
`.mk-at-1` to `-9` (350ms each) and wrap it in `Scene`. `.mk-before` in a `.mk-swap` is what a step
replaces ("Waiting for the principal" → "Approved by the principal"). On phones the three "how it
works" pictures are left out (the day tells the same with fewer screens). The responsive e2e skips
its clipped-text check inside `aria-hidden` content only.

**Page stories.** Home: the wrong spelling caught, then one school day by the clock, then each
reader's own way in, who can open a child's record, plans with prices, questions. Features: ten
sections in three groups. Security: who can see a child's record and who cannot. Pricing: every
price on one page, with the first invoice worked out (`QuoteCalculator`, native radios, amounts
from `catalogue.ts`). About: what SchoolOS holds to.

**Lenis smooth scrolling (home page only, owner request 2026-10-18).** `SmoothScroll`
(`features/marketing/SmoothScroll.tsx`, client) is mounted by `HomeView` only: never in the staff
app, the operator console or the parent and verification pages. It imports `lenis` after
hydration (its own chunk), smooths the wheel only (`smoothWheel`, touch native, `anchors` off),
is never created under `prefers-reduced-motion: reduce` (and destroyed if that is switched on,
and on unmount). Keyboard and focus scrolling stay native. A pointer click on an in-page link
glides there with `scrollTo` (honouring the root's `scroll-padding-top`, the header plus 1rem;
marketing sections carry no `scroll-margin-top`, so a target is not offset twice),
then moves focus to the target and updates the address bar; keyboard activation and the skip
link keep the browser's instant jump. Lenis writes styles only through the CSSOM
(`element.style.setProperty`) and classes on `<html>`; its dist has no `<style>` injection, so
`style-src 'self'` holds; the rules we need from `lenis/dist/lenis.css` live in
`marketing.css`. Dependency check (CLAUDE.md §11, 2026-10-18): **lenis 1.3.26**, MIT
(darkroomengineering/lenis, actively released: 1.3.27 on 2026-10-15, 2.0 in pre-release), pinned
exactly; 1.3.26 was published 2026-08-05 (1.3.27 is younger than two weeks, so not taken); no
runtime dependencies, React/Vue/Nuxt peers optional; `npm audit`: no advisory for lenis (the
five existing high findings are the dev-only eslint-config-next chain). Test:
`features/marketing/smooth-scroll.test.tsx`.

**Motion** (design-engineering skills in `.claude/skills/`; purpose first, transform and opacity
only, strong ease-out `cubic-bezier(0.23, 1, 0.32, 1)`):

| Where                   | What                                                                                                                            | Why                        | How                                                                                                                                                    |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------- | -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Hero register           | Names are ticked, the wrong spelling is ringed, corrected, approved and stamped, once, in under 4 s                             | Explanation, first visit   | CSS keyframes (`data-play="load"` in the server markup); runs without JS, always ends finished; headline and CTAs never animate                        |
| Product stories         | Their steps play once when the scene's top passes 70% of the viewport height; nothing loops, the whole story ends within 5 s    | Explanation                | `Scene` (client) writes `data-play` only: `wait` below the fold, `run` when seen; CSS does the rest (`.mk-step`, `-mark`, `-draw`, `-stamp`, `-print`) |
| Sections below the fold | Fade + 16px rise once when their top passes 85% of the viewport (600ms, 60ms stagger); keyboard focus inside shows them at once | Orientation on a long page | `Reveal` (client): Web Animations API + IntersectionObserver with a root margin (`0px 0px -15% 0px`), no Motion import                                 |
| Phone menu              | Scales in from the button's corner (200ms), out in 150ms                                                                        | Spatial consistency        | CSS `.mk-menu`; kept mounted and `inert` for its exit. No Motion library on public pages (FR-UI-063)                                                   |
| Buttons, tiles          | Press `scale(0.97)` (140ms); tiles lift 2px and arrows nudge on hover                                                           | Feedback                   | CSS; hover only under `(hover: hover) and (pointer: fine)`; nothing under reduced motion                                                               |
| Header                  | White bar after scrolling (200ms colour)                                                                                        | State                      | CSS transition on `data-scrolled`                                                                                                                      |

**CSP-safe animation pattern (SEC-010).** The nonce CSP has no `'unsafe-inline'` for styles, and
Motion's `initial`/`animate` props server-render a `style` attribute (a violation, and invisible
content if the style never lands). So: never give a server-rendered Motion component
`initial`/`animate`; render content **visible** on the server; after hydration hold start states
with a Web Animations API animation (no style attribute is written; cancelling it leaves the
element visible), and only for content that is still below the fold, so nothing on screen
blinks. Reveal on a root margin, never on a share of the block's own area (`amount`): a block
taller than the viewport at 400% zoom would never reach it and stay hidden (WCAG 1.4.10). Under
reduced motion (also switched on while the page is open), without JavaScript, the Web Animations
API or IntersectionObserver nothing is hidden; print resets revealed content (`marketing.css`). `app/marketing.test.tsx` renders every page to a
string and fails on any `style=` attribute.

**Weight (FR-UI-063).** The pages are server-rendered and send the browser only the header's texts
(`marketingHeader` in `i18n/client-messages.ts`; `marketing` is what the server uses). Client
components are the header, `Reveal`, `Scene`, `QuoteCalculator` (texts as props) and, on the home
page, Lenis after hydration.

**Pricing page: the published catalogue (owner decision 2026-11-02, replacing "never a price" of
2026-10-01).** /pricing shows the ADR-0038 catalogue's starting prices **before GST**: Shared ₹4,999 a
month plus the ₹15,000 one-time implementation and data verification fee, Dedicated ₹9,900 a month
plus ₹49,000 once, the AI answer bundles Lite / Standard / High (300 / 1,000 / 3,000 answers;
₹699 / ₹1,499 / ₹3,499 a month) and ₹1.50 for each answer above the bundle, charged on the next
invoice; GST at 18 % on every tax invoice (docs/16 §5.8). Only answers with sources count (a
not-found reply, a refusal and a search-only reply are free). Billing is monthly in advance (AI
bundles need a monthly plan). It also says what the one-time fee covers (data audit and cleaning,
historical import, board and UDISE+ mapping, certificate templates, admin training, go-live
reconciliation, custom domain for Dedicated), what SchoolOS never charges for (WhatsApp is paid to
Meta; online fee payments go to the school's own Razorpay), and the four steps after a school gets in
touch, with a written quote that always states migration, training and GST (docs/18 R4). The numbers
live only in `features/marketing/catalogue.ts`, pinned to `billing.yaml` → `public_pricing`, which is
pinned to the published catalogue rows (`catalogue.test.ts`, `tests/platform/test_catalogue.py`).
Dedicated is always "a managed, isolated SchoolOS environment with your own domain, a
dedicated database and a documented data export"; never "your own server", and nothing
implies the school owns the code.

**Honest claims.** Only what docs/01, 07, 08, 14 and 16 say: prices only from the published catalogue (above); no logos, testimonials,
ratings, customer counts or certifications, no "unlimited", no tokens, no "own server" (tests
scan the catalog). Feature statuses come only from `FEATURE_STATUS` in
`features/marketing/links.ts`; a "Planned" badge shows only where it says `planned`, and
`feature-status.test.ts` checks each status against the module and screen paths it names, so a
status cannot drift from the code (FR-MKT-001..003). Certificates and registers are built (M3) and
carry no badge (lead decision D101, PO to confirm). The copy never claims a feature that waits on
an owner decision (RTE, transport records, report cards on a parent link, Telugu) or has no
provider yet (register-photo reading), and the honest-claims test scans for them (FR-MKT-004).

**Checks.** `app/marketing.test.tsx` (vitest: headings, landmarks, CTA hrefs, contact shown only
when set, WhatsApp link hidden when unset or invalid and correctly encoded when set, the
pricing explainer's sections, dedicated 404s and sign-in page, no style attributes in DOM or server HTML, no external
resources, honest-claims scan, invalid settings), `features/marketing/marketing-motion.test.tsx`
(reveal: below the fold only, stagger, root margin, reduced motion, focus, cleanup; phone menu:
focus, Escape, outside click, Tab out, `inert` exit), the page scan in
`app/english-only.test.tsx`; e2e `e2e/welcome.spec.ts` (home) and `e2e/marketing.spec.ts` (every
page at 1366×768 and 375 px, with and without reduced motion: CSP and console errors, axe, no
sideways scroll, nothing left hidden also at 320 × 256 px, focus not under the sticky header,
links, the phone menu by keyboard, print). The dedicated-host variant is checked in vitest only
(the e2e servers run the shared mode).

### 5.7 Mobile and touch (owner request 2026-10-06)

Every screen works from 360px phones to 1920px screens; 1366×768 stays the design baseline.

**Breakpoints.** `sm` 640px (tables stack, dialogs become sheets), `md` 768px (gutters, sticky
first column), `lg` 1024px (sidebar beside the page; below it the menu drawer, §5.2). Touch is
a media feature, not a width: `pointer-coarse:` (Tailwind) / `@media (pointer: coarse)`, so an
office PC with a mouse keeps its density at any width.

**Touch targets.** Under `(pointer: coarse)` every primary control is at least 44×44px:
`Button` (all sizes), `IconButton`, `DialogCloseButton`, inputs, selects, segmented options,
tabs, sidebar items, breadcrumb links, the bell, the Ask controls and any label that wraps a
checkbox or radio (globals.css). Fine pointers keep 40px controls (WCAG 2.5.8 needs 24px).
Inline links in a sentence are the exception. Citation chips get a larger invisible hit area.

**Tables: one rule per kind.**

| Kind                                                          | Below 640px                                                                           | Use                                                                                                           |
| ------------------------------------------------------------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Record lists people scan and open (one row = one named thing) | Cards: `DataTable stacked` (or `StackedRows` + `NarrowSwitch` for a hand-built table) | Students, findings, documents, imports, users, certificates, tasks, platform schools, subscriptions, invoices |
| A record's fields (label, value, notes)                       | `Table reflow`: each row a block                                                      | The student's details and their sources                                                                       |
| Grids, ledgers, comparisons, registers, the sheet grid        | `TableScroll` (focusable named region, sticky first column)                           | Everything else                                                                                               |

`StackedRows`: one framed card, a list named by the caption; the title column (the first by
default, `stack: "title"`) is the first line, other columns are `<dl>` label/value pairs,
columns with an empty header (or `stack: "actions"`) are a row of actions (44px links on
touch), `stack: "wide"` puts a long value (a reason, a note) under its label across the whole
card instead of a narrow value column (invoice payments: a reversal's reason),
`stack: "hidden"` drops a repeat. A stretched row link still covers the card. Only one
layout is in the DOM (`NarrowSwitch`, `useMediaQuery`); the server and hydration render the
table, phones switch in the first browser render (before the rows usually load).

**Dialogs are bottom sheets below 640px** (every modal `<dialog>` except the drawer;
globals.css): full width, bottom edge, at most the screen minus 2.5rem (`dvh` after a `vh`
fallback), top corners rounded, one scrolling box with the footer stuck to its bottom
(`.dialog-footer`, also on desktop) clear of the home indicator. They rise on the drawer
curve (260ms) and leave downwards (150ms, `lib/dialog-motion.ts`); instant under reduced
motion. On touch, the grab strip at the top (`SheetHandle`, §4.7) pulls the sheet down to close
it, unless something was typed; Escape, the close button and Cancel always close it.

**Forms.** One column below `sm`, labels above fields, errors under the field (`Field`).
Every text input, select and textarea is 16px (`text-base`, no iOS zoom on focus); type and
`inputMode`/`autoComplete` match the value (`email`, `tel`, `numeric` for IDs and counts,
`decimal` for amounts; never `type="number"` for IDs).

**Safe areas and height.** `viewport-fit=cover`; the gutters, the body, the drawer, sheet
footers and the Ask composer add `env(safe-area-inset-*)`. Full-height layouts use
`min-h-viewport` / `h-viewport` (100vh, then 100dvh). The viewport asks for
`interactive-widget=resizes-content`, so docked controls (the Ask composer) stay above the
on-screen keyboard on Android; Safari scrolls the focused field into view itself.

**Ask on phones.** The conversation list lives in the menu drawer (the Ask sub-list, §5.3)
and on All chats; the composer is docked above the keyboard; the first tap on a citation
opens its preview, the second follows it, a tap outside closes it.

**Sheet grid on touch.** One tap (never a scroll) opens the cell editor; on touch screens the
editor is 16px and 44px high with Save and Cancel buttons (phones have no Escape key) and the
help line says so. Keyboard behaviour is unchanged (§4.1).

**Polish rules (all widths).** One primary button per view (near-black; `secondary` for the
rest); numbers in tables are `numeric` (tabular figures, right-aligned); long names wrap
(`break-anywhere`), and a one-line truncation always carries the full text in `title`; every
list has loading (skeleton), empty (what to do next) and error states; hover only on fine
pointers, focus ring always; motion per §5.5.

**Mobile pass as built (v1.2, 2026-10-18).**

- **On-screen keyboard.** `useOnScreenKeyboard()` (`components/shell/keyboard.ts`) says the
  keyboard is up when the visual viewport loses more than a quarter of the tallest height seen
  at that width, or when a text field has focus on a touch screen. The phone bottom bar is
  `[hidden]` meanwhile, so it never covers the field, a SaveBar or the Ask composer.
- **Docked bars.** Below md, while the bottom bar shows, `--dock-offset` is its height (56px +
  1px + the home-indicator inset) and `--dock-safe` is 0; otherwise 0 and the inset. `SaveBar`,
  the `DataTableV2` bulk bar and the Ask composer use `bottom: var(--dock-offset)` and
  `padding-bottom: max(…, var(--dock-safe))`, and carry `data-dock`.
- **Focus not obscured (WCAG 2.4.11).** In the consoles `html` keeps `scroll-padding-top` of
  the top bar plus 1rem and `scroll-padding-bottom` of the bottom bar plus 1rem (5rem more
  while a docked bar is on the page), so Tab and anchor jumps never land under a bar.
- **Top bar.** Phones: Menu, the mark, then icon buttons (search, bell, preferences), each at
  least 44px on touch; the page's own heading says where you are. Tablets (md to lg): the
  current page name on one line (truncated, full text in `title`); lg and up: section › page.
- **Overlays.** Menus and popovers measure themselves when they open and move sideways back
  inside the screen (8px margin; CSSOM `translate`, no style attribute). The command palette
  stays at the top on phones (full width less 8px), never a bottom sheet, so the keyboard
  cannot cover its results.
- **Forms.** On touch screens any text field, select or textarea that a screen set to
  `text-sm`/`text-xs` is 16px (globals.css), so iOS never zooms on focus. `SearchInput` fields
  keep `type="search"`; the marks stepper uses `enterKeyHint` next/done.
- **Small wins.** `SegmentedControl` fills the width below 640px; `Pagination` puts Previous and
  Next side by side across the width; more record lists stack (fee receipts, register-photo
  pages, import rows, operator tickets, operators, break-glass grants, fleet deployments).
- **Lenis** (§5.6) is not created on a touch screen (`pointer: coarse`) or under reduced
  motion, and a scroll key pressed during a wheel glide ends the glide first, so the key's
  native scroll is never overwritten.
- **Never**: a zoom lock (`maximum-scale`, `user-scalable=no`), hover-only controls, a
  server-rendered style attribute.

**Checks.** `components/ui/responsive.test.tsx` (stacked lists, `NarrowSwitch`, reflow, sheet
exit), `features/sheets/sheets.test.tsx` (tap to edit), `features/ask/citations-touch.test.tsx`;
e2e `responsive.spec.ts` "key screens" at 360, 390, 768 (touch) and 1366: no sideways scroll,
stacked lists below 640px only, 44px touch targets, dialogs that fit (sheets on phones), axe.

### 5.8 R2 screens: fees, messaging, parent pages, verification, Ask usage

**Status: built in the R2 waves (docs/02 C20-C25).** Same shell, tokens, components and rules as the rest of the app; everything below must work at 1366×768 and keyboard-only (WCAG 2.2 AA), print on A4 where printed, and keep personal data out of URLs (searches are `POST`).

**Sidebar.** A "Fees" item (visible with `fee.collect`, `finance.read` or `fee.manage`; hidden when fees are off or the school runs alongside its ERP) and a "Messages" item (`message.read`); WhatsApp and payments settings live under Settings.

#### Fees screens

| Route                 | Screen                                | Key interaction notes                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| --------------------- | ------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/fees/collect`       | **Counter** (the most used R2 screen) | One column, no scrolling at 1366×768 for a typical student. Focus starts in the search box (`/` or `F2` focuses it from anywhere in Fees). Typing a name or admission number shows up to 8 matches as a listbox (arrow keys, Enter); the chosen student's dues table appears below (instalment, head, due date, due, late fee, paid) with the total; focus moves to **Amount**, pre-filled with the total due and selected so typing replaces it. **Mode** is a radio group with mnemonic keys (C cash, Q cheque, B bank transfer, U UPI QR); choosing cheque, bank or UPI reveals only its fields (cheque number/bank/date; reference; UTR, 12 digits, `inputmode="numeric"`). Allocation shows below as read-only lines (oldest first) with "Change allocation" (opens editable amounts; totals must match before saving). **Save receipt** = `Ctrl+Enter`; the button shows the number it will not know until saved ("Save and print"). After saving: a success panel with the receipt number in large type, "Print" (focused; `P`), "Send on WhatsApp" (if a guardian is opted in; `W`), "Next student" (`N`, returns focus to search). Errors say what to fix next to the field ("This UTR is already on receipt RCT/2026-27/000118 — open it"). No modal dialogs in the happy path. Amounts in Indian grouping (₹1,25,000.00) |
| `/fees/receipts`      | Receipts list                         | Filters (date, mode, collector, status) as query params of ids/codes only; cancelled receipts struck through with "Cancelled on …"; row actions: print, download, request cancellation, refund                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `/fees/receipts/{id}` | Receipt detail                        | Frozen content, status, cancellation and refunds history, messages sent, parent link status                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `/fees/accounts/{id}` | Student fee account                   | Statement with running balance; tabs: dues, statement, concessions, payment links, messages; actions: collect, send payment link, request concession                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `/fees/approvals`     | Approvals inbox                       | Concessions, adjustments, cancellations, refunds waiting for me (never my own requests); approve requires step-up (the usual `428` flow), reject requires a reason                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `/fees/daily`         | Daily collection report               | Date picker (default today), totals by mode and collector, cash and cheque to hand over; Print (A4) and CSV (step-up); "Close day" with a confirmation showing the totals                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `/fees/dues`          | Dues list                             | Class/section filters; sort by oldest due; bulk "Send reminder" and "Send payment link" with a preview of recipients and skips; CSV (step-up)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `/fees/reconcile`     | Bank and online reconciliation        | Tabs: Bank statement (upload, proposed matches with checkboxes, "Confirm N matches"), UPI exceptions, Online (yesterday's report; "Mark explained" with a note)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `/fees/setup`         | Heads, plans, late-fee rules          | Plan editor as a sheet grid (§4.1) of heads × instalments with live totals; "Apply to class" shows a dry-run summary before the job; an active plan in use is read-only with "New version"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `/settings/payments`  | Razorpay connection                   | Owner only; plain statement "Money goes to the school's Razorpay account and bank. SchoolOS never holds it. Razorpay's fees apply."; Connect (redirect), status, token expiry, rotate webhook secret, disconnect (confirm)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `/settings/upi`       | UPI QR                                | Upload the bank's QR image, payee name, UPI ID; preview as parents will see it                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |

**Receipt print.** A5 portrait (default) or A4 half-page with a counterfoil line; school letterhead, receipt number and date prominent, student name, class, admission number, table of heads and instalments, amount in figures and words, mode details (UTR last 4 shown in full on the receipt only, since the parent needs it), "Education services: exempt from GST", collector's name, "Computer-generated receipt; verify at <public link>" only when the parent link exists. A cancelled receipt reprints with a diagonal "CANCELLED" mark.

**Fees as built (R2-1B, 2026-10-18; `apps/web/src/features/fees/`).** The fee screens above are built except `/fees/reconcile` and `/settings/payments` (R2-2E, R2-2D) and the WhatsApp actions (R2-3G). The sidebar has a "Fees" group (Collect fees, Receipts, Fee approvals, Daily collection, Fee dues, Fee setup) shown while `GET /fees/status` answers 200 for someone holding a fee permission; the Tally dues page stays at `/fees`. Counter: the search is a WAI-ARIA combobox (POST body only), `/` or `F2` returns to it, the mode radios take C/Q/B/U while one has focus, `Ctrl+Enter` saves with one `Idempotency-Key` per student, the success panel focuses Print (`P`) and offers Next student (`N`); amounts are added as whole paise in the browser (never floating-point rupees). The plan editor is a heads × instalments grid with live totals whose annual amount is the row total (so instalments always add up). CSV downloads go through the API client so the step-up prompt can run first, then save a file; nothing is kept in browser storage.

**UPI as built (R2-2E, 2026-10-18; `features/fees/UpiSettingsScreen.tsx`, `ReconcileScreen.tsx`, `UpiCounter.tsx`, `upi.ts`).** `/settings/upi` ("UPI QR" in the admin group, for any fee reader; editing needs `fee.manage`): the plain statement "SchoolOS never holds money", payee name, UPI ID and confirmation window, and a preview of the generated static QR with the payee name and UPI ID under it (an `<img>` of `/bff/api/v1/fees/upi-settings/qr.svg` with an alt text naming the payee); no image is uploaded. `/fees/reconcile` ("Reconcile UPI" in the Fees group, `fee.reconcile` only) has two tabs: **Bank statement** (bank format, "Find automatically" by default, file input; the note that the file is deleted once read and account numbers are never kept; the imported statements; "Review" opens the credits table with a checkbox for each proposal, exact UTR matches ticked and amount-and-date matches left for the person, the reason a credit needs a person, the receipt next to it (a conflicting receipt is marked "never corrected"), "Match receipt" (issued UPI receipts of the same amount) and "Not a fee" (reason code) per credit, and "Confirm N matches" with the consequence in the dialog) and **UPI exceptions** (confirmed vs not-yet-seen counts for 30 days, UPI receipts not seen in the bank after the window with days waiting, credits needing a person, "Find matches again"). The Online tab is R2-2D's. At the counter, choosing UPI shows "Show the school's UPI QR" (folded, so the counter still fits 1366×768) and checks a 12-digit UTR as it is typed (POST body), warning with a link when another receipt holds it and noting when the bank already reported it. The receipt page shows a "Seen in the bank statement on …" or "Not yet seen in a bank statement" pill for UPI receipts.

**Money screens on the new kit (wave U2-1, D113, FR-UI-070..075).** This replaces what the table above says about the same screens.
- *Counter.* The keys stand beside the title and only where there is a keyboard. Order: search, dues, amount, mode, its fields, **Save**, "Where the money goes", earlier years, family; from `lg` the payment stands beside the dues, on a phone it follows them. The amount takes the mode's letter (and goes on to the cheque number, the reference or the UTR) and Up and Down by instalment; under it "Overdue", the next instalment and "Everything". Bank names are suggested (`datalist`), never checked; the cheque's date is last because it is today already. "Cash given" shows what to give back and is never sent. The family is one line until opened. After "Next student" the last receipt can be printed again.
- *Dues.* Four numbers, two of them links that filter the list; find, class, follow-up, order, "Earlier years only" under "More filters", saved views, 50 rows a page. "Promises to pay" is in the header.
- *Receipts.* The filters are in the address; "Today" is one press. On phones the amount stands beside the receipt's number (`stack: "aside"`).
- *Daily.* Cash and cheques to hand over first (they are counted by hand), modes and collectors as `BarList`, "Day before" and "Next day".
- *Cheques.* Statuses with their counts as a segmented control; one tick for every cheque at school, with the sum.
- *Reports.* Demand: what each class owes as bars, then the table with the balance beside the class. Ageing: the bands as bars with shares. Totals of crores use `MetricRow`: at 28px in four cards they broke in the middle of a number.
- *Fee plan.* Names and due dates have their own block (a calendar in a table head would be cut off); "Due every month after the first" and "Same in each instalment".
- *Follow-up.* What was done, what was said, "In 3, 7 or 14 days", the note; another day and the pause are folded.

**Online payments as built (R2-2D, 2026-10-18; `apps/web/src/features/payments/`).** `/settings/payments` (sidebar "Online payments" under the school's admin items, `payments.configure` or `finance.read`, shown while fees are on): before connecting, the merchant statement as a four-point notice (own account, never held by SchoolOS, Razorpay's fees, cash and UPI QR unchanged); "Connect with Razorpay sign-in" (only when the partner application is configured) and "Connect with API keys" (pilot switch) in a step-up dialog whose result panel shows the webhook URL, the events to tick and the secret through `SecretOnce` (copy, "I have added it"); once connected, status, mode, environment, account, open links, waiting messages, webhook URL, "Test connection", "New webhook secret" (shown once, old one valid 7 days) and "Disconnect" (danger, step-up). `/settings/payments/callback` finishes Razorpay sign-in (the code and state leave the address before the request). The student's fee account has a fifth tab "Payment links": instalment checkboxes with their collectable due, the link in a read-only field with Copy, a table of links (code, instalments, amount, status pill, works until, receipt link, Cancel for open ones). `/fees/reconcile/online` (sidebar "Online reconciliation", `finance.read` or `fee.manage`): today's counts and last daily check, status and kind filters, a table of items with kind, plain reason, Razorpay payment id, receipt or account link, amounts (expected when it differs) and "Explain" (note 10-500 characters) for `fee.manage` holders; R2-2E adds the bank tab at `/fees/reconcile`. A receipt paid online offers "Request refund" back to the payer only. Nothing is kept in browser storage; no personal data in URLs.

**Follow-ups as built (v1.3, 2026-10-18).** `/change-requests` tabs are links: All, "Waiting for me" (`?waiting_for=me`, approvers only: open requests in their approve scope, never their own), "Asked by me" (`?requested_by=me`, makers only), then the statuses; an inbox tab clears the status and the other way round, each with its own empty state. No counts on the tabs: the list is cursor-paged without totals. `/findings/readiness` starts with "Every board and portal" when the school has two or more readiness checks (`GET /dq/readiness`, one call): a row per section (in class order, "All sections" first) and a column per check, each cell a `ReadyBar` linking to that check and section, "Not covered" where the check does not cover the class; the per-check tabs, hero figure and sections follow as before. `MoreActions` (`features/fees/parts.tsx`) renders each dialog item as `dialog(control)` with `open`/`onOpenChange`: the menu closes (focus on "More"), the dialog opens, and on close focus returns to "More"; no hidden trigger buttons remain. Register-photo review (`/register-photos/items/{id}`) shows "Previous row · Row n of N · Next row" (the batch's rows in page order, every status) with `P` and `N` as shortcuts while focus is outside a field and no dialog is open. `/documents/new` sends the file with `XMLHttpRequest` (upload events) and shows "Sending the file: 45% done" with a `<progress>` in a polite status region; the API is unchanged.

#### Messages screens

| Route                                   | Screen                   | Key interaction notes                                                                                                                                                                                                                                                                                                                                                                                                                          |
| --------------------------------------- | ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/settings/whatsapp`                    | Connect WhatsApp         | Embedded Signup button (Meta's popup; the only page that loads Meta's SDK), or the manual token form for pilots until SchoolOS is a Meta Tech Provider (D13); checklist after connecting: business verification, INR billing before 31 Dec 2026, template approvals (status chips), quality rating and limit; switches per purpose, absence alert time, quiet hours, office phone for auto-replies; Resume button when paused, with the reason |
| `/messages`                             | Broadcasts and history   | Recent broadcasts with live delivery bars (sent, delivered, read, failed); search history by student/guardian (POST); failure reasons in plain words ("Not on WhatsApp", "Number blocked the school", "Meta limit reached, will retry")                                                                                                                                                                                                        |
| `/notices/{id}` (existing)              | "Send on WhatsApp" panel | Section picker → preview card: recipients, skipped by reason (each a link to the list), languages, estimated Meta cost incl. GST ("paid by the school to Meta"); Confirm sends; the panel then shows live progress                                                                                                                                                                                                                             |
| `/students/{id}` → Guardians (existing) | Opt-in per guardian      | Three category toggles show the current state and method; changing opens a small form (method, date, evidence upload for a signed form); "Opted out by parent (STOP) on …" is shown read-only with "Record a new signed opt-in"; language: English / Telugu / school default                                                                                                                                                                   |
| `/messages/slips`                       | Join slips               | Pick a section → print A4 slips (two per page) in the parent language with the QR and the text "Send JOIN to … to get school messages on WhatsApp. Send STOP any time to stop."                                                                                                                                                                                                                                                                |

**As built (R2-1C, 2026-10-17; `apps/web/src/features/messaging/`).** `/settings/whatsapp` (owner and principal change; `message.read` holders see the state): the checklist before connecting (Meta paid by the school, INR before 31 Dec 2026, 250 a day until verification, opt-in only), "Connect WhatsApp" (Embedded Signup, shown when `SOS_META_APP_ID` and the configuration id are set) and "Connect with a token" (pilots), then the connected number with status pill, quality, limit (with SchoolOS's cap), billing currency, Resume (when paused, with the reason in words) and Disconnect (both step-up dialogs), the template table (status pill, "Paused by SchoolOS", Telugu review state) and the settings form (four switches as `Toggle`s, absence time, quiet hours, cap, office phone). The guardian opt-in panel is a card under the guardians table of `/students/{id}` (Guardians tab): per guardian the three categories as pills with method and date, "Stopped by the parent", "The number changed after this", "Record a decision" (category, decision, date, signed-form document id) and "Message language" (school's choice / English / Telugu; the existing guardian PATCH). `/messages` is the delivery log (POST search; purpose and status filters; last four digits only; failure and skip reasons in words); `/messages/slips` picks a section and categories and opens the A4 slips in a new tab. Sidebar items "Messages" and "WhatsApp" appear only where messaging is offered (`GET /messaging/settings` 200). Broadcast panels and live delivery bars are wave R2-3G.

**As built (R2-3G, 2026-10-18; `features/messaging/SendNoticePanel.tsx`, `BroadcastScreens.tsx`).** Approved notices get a "Send on WhatsApp" card (only for `message.send` holders where WhatsApp is offered): section checkboxes ("Choose all sections"), "Check who will get it" (secondary), then a preview region with messages to send, guardians and the estimated Meta cost as figures, the GST note, languages and fallbacks, "Not sent to" with plain reasons and counts, a warning with a settings link when nothing can be sent, "Send again" with a required reason, and the one primary button "Send to N parents" described by its consequence line; afterwards a live `<progress>` ("290 of 412 delivered") asked again every 5 s until done, with earlier sends listed. `/messages` shows "Notice broadcasts" (DataTableV2, link per notice to its report, live delivery) and "Automatic messages" (switch state and time per kind, messages waiting, recent runs) above the message history; both hide when the API refuses them; a class teacher's counts cover their sections. `/messages/broadcasts/{id}` is the delivery report (progress, by class and section, reasons in words). WhatsApp settings add "Days without automatic messages" (DD/MM/YYYY list). `useApiQuery` takes `refetchInterval` (number or a function of the last answer) for live counts; no inline styles (native `<progress>`).

**As built (R2-3J, 2026-10-21).** `/fees/dues`: for `message.send` holders where WhatsApp is offered the table gets row selection (visible page only) with the bulk action "Send reminder", and "More" gets "Send reminders to everyone in this list" (the class filter applies); both open one dialog (`features/messaging/FeeReminders.tsx`) that asks the API who would get a reminder, shows messages, guardians and the estimated Meta cost as figures, students and guardians left out with reasons in words, a warning with a settings link when nothing can be sent, and the primary "Send N reminders" described by its consequence line (disabled until the answer allows sending; `ActionDialog` gained `confirmDisabled`). The counter's saved panel and the receipt page show `ReceiptWhatsApp` (`features/messaging/ReceiptWhatsApp.tsx`): a secondary "Send on WhatsApp" button and one status line ("Waiting to go out…", "Delivered on WhatsApp.", "No guardian agreed…"); it never takes focus and has no shortcut (the planned `W` key was dropped so a stray key cannot send), and it is hidden where WhatsApp is off or not connected. `/settings/fees` (sidebar "Fee settings", `fee.manage` edits, `finance.read` reads): receipt paper and GST line, the reminder days as rows of When (before / on / after the due date) and Days with "Add a reminder day" (up to 5) and Remove, the minimum amount, ErrorSummary on save, SaveBar with Discard, If-Match; an info note when automatic fee reminders are off in WhatsApp settings. Notices: an approved notice has "Withdraw notice" in the page header for `notice.approve` holders (dialog with a required reason and the consequence line, danger confirm); a withdrawn notice shows the "Withdrawn" pill, who withdrew it, when and why, and its text muted, with nothing to copy or send.

**As built (R2-4, 2026-10-21).** `/fees/dues`: for `message.send` holders a row actions menu ("Actions for <name>": "Send reminder", "Send payment link"), "Send payment link" next to "Send reminder" in the bulk bar, and "Send payment links to everyone in this list" under More; the dialog is the reminder dialog with payment-link wording, and without online payments it says so with a link to payment settings and keeps the send button disabled. Fee account: "Send payment link on WhatsApp" under More and a "Messages" tab (the delivery log for the student, `message.read`). Delivery log (everywhere it appears): a "Parent link" column with a ghost "Stop link" button on sent, delivered or read messages that carried a link, for `message.send`; the danger confirm says the page stops working for the parent at once and cannot be undone. TC issue screen: an info alert "Fees outstanding (for your information)" with the balance, the overdue amount and date, "never printed on the TC and does not stop it being issued or approved" and a link to the fee account, above the printed lines and outside them.

#### Parent pages (public origin; ADR-0046)

Mobile-first (designed at 360 px, scales up), no sidebar, no sign-in, the school's name at the top and "From <school>, sent through SchoolOS" at the bottom. One column, 16 px base text, 44 px touch targets, system font stack plus self-hosted Noto Sans Telugu only on Telugu pages. No third-party scripts, analytics or external fonts. Text in the parent language (ADR-0044); numbers and dates in Indian formats.

- **Notice:** title, date, body, "Open the PDF" button.
- **Receipt:** a receipt card (number, date, child, class, amounts, mode) and "Save as PDF"; cancelled receipts show a red "Cancelled on …" banner above the card.
- **Dues:** list of instalments due with totals; primary button "Pay ₹X online" (when connected) that leaves to Razorpay; secondary "Pay by UPI" showing the school's QR and payee name; "Paid already? The school will send your receipt." Thank-you page after Razorpay returns.
- **Expired/unknown:** one calm page: "This link has expired or is not valid. Ask the school office, or reply to the school's WhatsApp message, for a new one." No school name.
- Every page footer: "Anyone with this link can see this page. Do not forward it."

**As built (v1.1, Direction B).** `app/(public)/public.css`: paper `#f8f7f1`, sheet `#fefdfa`,
ruled hairlines, warm ink, ledger green `#0e6549` for links, focus and the one button (the OKLCH
tokens written as hex, because old Android WebViews may not parse `oklch()`). The school's name
is the masthead in Instrument Serif (latin file only, about 21 KB, `font-display: swap`) over a
double rule; the page heading is serif; Telugu pages keep the sans (no serif glyphs) with the
self-hosted Telugu font. Each page is one ruled sheet with a faint ledger-green margin line; the
forwarding warning in the footer is semibold. Still server-rendered with no client JavaScript,
no Lenis or motion library, 44-52px controls, designed at 360px. Contrast pairs are recomputed
in `features/marketing/register-paper.test.ts`.

**Parent pages as built (R2-3H, 2026-10-18; `features/public/PublicPages.tsx`, `server/public/{view,actions,csrf}.ts`).** Each `/p/view` page is the masthead, one ruled sheet and the footer ("From <school>, sent through SchoolOS", "This link works until …", the forwarding warning). **Notice:** the title as the serif heading, "Dated DD/MM/YYYY", the text in paragraphs with its line breaks (`.public-prose`), "Open the PDF" (`/p/document`) on every approved notice; when its stored PDF has expired (D71, 2026-11-05) the page comes back (`?pdf=preparing`) with an amber polite status (`role=status`, `aria-live=polite`, clock icon) "The PDF is being prepared. Try again in a minute." and the button reads "Try again" (still `/p/document`, no client JavaScript). **Receipt:** "Fee receipt", a red "Cancelled on …" banner first when cancelled, the facts as ruled rows (number, date, student, class, admission number, paid by), a table of heads with a double-ruled total in SOS-style tabular figures (en-IN ₹1,23,45,678.50), the amount in words, "Save as PDF" once stored (else "The PDF is not ready yet"). **Dues:** "Fees due for <first name>", class and "As on", one row per instalment (label, "Overdue" tag, due date, late fee included, amount), the double-ruled total; with Razorpay connected a plain form (`/p/pay`): one instalment gives "Pay ₹X online", several give 44px checkbox rows (all ticked) and "Pay the ticked fees online" (no client JavaScript to recompute the sum); "Pay by UPI" as a native `<details>` (open when there is no online payment) with the QR as a `data:` SVG image, payee and UPI ID; "Paid already? The school will send your receipt.", the office phone as a `tel:` link and "This page never asks for card or bank details." Errors from the pay post come back as a reason code (`?pay=`) and show as a red banner with the next step. **Opt-in:** the three categories as ruled rows with "You get these" / "Stopped" / "Not joined", how to stop (reply STOP) and join (a joining slip), and a radio group "Read messages in" (English, తెలుగు, the school's choice) with "Save my choice". **Return page** `/p/paid`: "Thank you …" (green), "Waiting for Razorpay …" (amber, `<meta http-equiv=refresh">` every 5 s, 12 times, then "Check again"), "not completed" (red). Forms carry a CSRF token bound to the cookie; buttons and the UPI section are hidden in print; the parent texts live in `messages/parent.en.json` / `parent.te.json` (Telugu unreviewed).

#### Certificate verification (public origin; ADR-0045)

On the separate verification host (`SOS_VERIFY_BASE_URL`, for example `verify.schoolos.in`; D29), `/v` shows a single code box (16 characters, auto-groups as typed, paste-friendly) and "Check"; `/v/{code}` shows a status banner (green "Valid", amber "Duplicate copy n", red "Cancelled on …") and, for valid ones, the printed values as a two-column definition list in the certificate's order, with "This page shows only what the certificate prints." Works without JavaScript (server-rendered form).

**As built (R2-1A, 2026-10-17).** `/v` is a server-rendered form (one monospace code box, 44 px controls, `autocomplete="off"`, the hint "16 letters and numbers … Dashes and spaces do not matter", and the line that certificates are found only by code) posting to `/v/check`, which redirects (303) to `/v/{code}` or back with a field error; a code typed with dashes or in lower case is redirected to its canonical form. `/v/{code}` shows the status banner in words and colour (green "Valid: issued by <school> on <date>", amber "Duplicate copy n of serial …", red "Cancelled on …"), the school, serial, date of issue and code, then the printed lines as a definition list in the certificate's order ("Left blank on the certificate" for blank lines), "This page shows only what the certificate prints." and "Anyone with this code can see what the certificate shows."; unknown codes get one "We could not find a certificate with this code. Check the code or contact the school that issued it." page (404). English only (no school or language is known before the code is found). Not built: grouping the code while typing (needs client JavaScript). Staff side: the certificate detail has an **Online check** card (code in four groups, verification link, "Checked n times", last checked, how the code was made; principal: "Add verification code" for certificates from before R2, "Withdraw code" with a reason, both step-up); school settings has a **Transfer certificate format** card (current format, an "unconfirmed layout" warning while `verified` is false, switch buttons, and the religion-and-caste switch with its explanation); the issue screen shows "Format: Andhra Pradesh TC" with the same warning, each preview line's origin ("You type it", "Worked out from the record", "Printed only when verified", "Restricted") and "Typed below", "Not printed" or "Blank, filled by hand" in place of a value, and the format's inputs with the API's labels (working days as `inputmode="numeric"`).

**Verdict (v1.1).** The status banner has a 6px start border, its own icon (check, copies,
cross; `features/public/PublicIcon.tsx`, inline SVG, `aria-hidden`) and the words; the facts
and printed lines are ruled register rows; blank lines read "Left blank on the certificate" in
muted italics. The masthead is "SchoolOS" with "Certificate check for receiving schools,
offices and employers".

#### Ask usage (C25)

On the Ask page header for `tenant.billing.read` holders: a small meter "312 of 1,000 answers this month" (no colour alarm below 80%; at ≥ 80% amber text "Near your monthly answers"). For everyone, when answers are search-only: a dismissible banner above the composer with the reason and what to do ("The school's AI answers for this month are used up. You still get matching passages. Ask the principal about a bigger bundle."). Each search-only answer repeats the reason in its outcome alert (§5.3).

**As built (R2.4, 2026-10-17).** `features/ask/UsageNotices.tsx` (`AskUsageMeter` in the chat header, `AskUsageBanner` above the composer) over `useAskUsage` (`features/ask/usage.ts`, `GET /knowledge/usage`, refetched when an answer finishes). The meter shows only when the API sent numbers: "312 of 1,000 answers this month" with a native `<meter>` (`aria-label` "AI answers used this month"), or "312 answers this month" without a bundle; "Near your monthly answers" in `warning-ink` text from `near_limit`. The banner (`Alert`, warning for search-only, info for near-limit; dismiss button with an accessible name, keyed by month and state so a new state shows again) gives the reason (`kbErrors.*`) and the next step per reason; billing readers are pointed to SchoolOS support for a bigger bundle, other staff to the principal; near-limit only for billing readers. Stored answers keep their reason after a reload (`search_only_reason`); a search-only answer without one reads "could not be checked" (`kbErrors.unchecked`), not "unavailable". A `sos://` source of a kind this build does not know opens through `GET /knowledge/resolve` (`ResolveSource.tsx`; only app-relative paths are followed) and reads "Source you can no longer open" on 404. Checks: `features/ask/usage.test.tsx` (vitest), `e2e/ask.spec.ts` (meter, near-limit dismissed by keyboard at 1366×768, search-only banner and the stored reason after reload, axe).

### 5.9 Command palette, shortcuts and phone bottom bars

**Palette** (`components/console/CommandPalette.tsx`, mounted once by `AppShell`). **Ctrl+K**
(⌘K on macOS; it overrides the browser's own Ctrl+K on these pages, owner decision) or the
top bar's "Search or jump to…" opens a native modal `<dialog class="palette">` near the top of
the screen: focus goes to the search box (WAI-ARIA combobox with `aria-activedescendant`),
Up/Down move (wrapping), Ctrl+Home/End jump, Enter runs, Escape or a backdrop click closes,
the result count is announced politely after typing stops. Matching is a fuzzy subsequence
ranker (word starts first; adapted from interior.dev, MIT, `components/console/LICENSE-interior`).
Groups:

- **Go to**: exactly the items of the sidebar (`sections` after the permission and feature
  filter), with the section as a hint. A page the menu hides is never offered.
- **Actions**: quick actions passed by the console. School: `components/shell/school-actions.ts`
  (`SCHOOL_ACTIONS`: Add a student, Collect fees, Take attendance, Enter marks, New change
  request, Upload a document, Ask the school, Download a student list, Invite a staff member),
  each an existing page with its permission (and feature), filtered by the same `allowed()`
  as the menu. Operators: Set up a new school (`platform.tenants.provision`).
- **Preferences**: Use compact / comfortable rows, Collapse or expand the menu (Ctrl+\\).

- **Recent** (D72, empty box only, first): the last 5 pages and actions run from the palette,
  as item ids of the static groups above, re-resolved against the items offered now (a page
  the person lost access to drops out). Module memory for the tab, gone on reload; never
  browser storage, and never a search row, so never a name or a student id
  (`paletteRecents()`, `clearPaletteRecents()`).
- **Students** (D72, school console, only with `student.read_basic`; unknown permissions do not
  offer it): `SchoolShell` passes `studentSearch` (the session kind) to `AppShell`, which
  builds the search with `components/shell/student-search.ts` over the scoped
  `POST /students/search` (the name in the body, SEC-008; the caller's reach only, invariant 3).
  It runs 250 ms after typing stops, from 2 characters, `limit` 8, and aborts the previous
  request on new input; rows show the name ("Name not recorded" when absent), then class-section
  · admission number, and open `/students/{id}`. The group comes after the static groups, so
  the row under Enter does not jump when results arrive; arrows move across all groups. A
  status line under the results and the polite announcement say "Searching students…", "No
  students match…", "Could not search students…" or, with `navigator.onLine` false (no request
  sent), "You are offline…"; pages and actions keep working. The box then reads "Type a page,
  an action or a student's name…". Rows live only while the palette is open. Checks:
  `components/console/palette-search.test.tsx`.

**Shortcuts**: Ctrl/⌘+K palette, Ctrl+\\ compact sidebar (both `aria-keyshortcuts` on their
buttons), plus the existing Ask (`/`, Alt+N) and fee counter keys. Never single-key shortcuts
outside a focused widget.

**Phone bottom bars** (below md, `AppShell` `bottomBar`, `bottomBarFor()` in
`school-actions.ts`): teachers (`class_teacher`, `teacher`) get Home, Attendance, Marks, Ask;
principals and owners get Home, Approvals (change requests), Ask, Messages. Only destinations
their permission-filtered sidebar shows are kept; with fewer than two, there is no bar. It is a
`<nav aria-label="Quick links">` of 56px tap targets above the home indicator; the page gets
bottom padding so nothing hides under it. Menu stays in the top bar.

### 5.10 R3 screens (built): privacy, consents, breaches, disclosure, RTE, portal calendar

**Status: built 2026-10-21 (waves R3-1A..R3-1D; docs/02 C26-C31; ADR-0048..ADR-0053), except `/rte` (designed, not scheduled). Wave R3-2F (built 2026-11-01) added the Playwright journeys (10 journeys, including the disclosure page at 375 px) and axe on every R3 screen with no violations. Open for every R3 screen: the browser acceptance pass by a person (keyboard-only, 200% zoom, 375 px).** Built from existing primitives only (the §5 page recipe: `PageHeader` row with one primary action, `DataTableV2`, forms with `ErrorSummary` and `SaveBar`, `EmptyState`, `ActionDialog` with a consequence line on anything irreversible, step-up through the usual `428` flow, figures font for every number and date, status pills with words). Everything works at 1366×768 and keyboard-only (WCAG 2.2 AA), lists collapse to cards on phones (§5.7), 24 px minimum targets, no personal data in URLs (subject searches are `POST`), nothing kept in browser storage. Strings in `messages/en.json` with `te` kept in step. Copy is plain and never says "compliant": it says what the school did and when.

**R3-1B as built (2026-10-21):** `/settings/consent-purposes`, `/consents`, the student's Consents tab, `/privacy/breaches`, `/privacy/breaches/new`, `/privacy/breaches/{id}` and the operator pages `/platform/incidents`, `/platform/incidents/{id}` (`features/consents`, `features/breaches`, `features/platform/incidents`). Open: browser acceptance by a person (the e2e journeys were built in R3-2F). Built in R3-2F (ADR-0054): consent forms and their PDF print in English while `SOS_TELUGU_ENABLED` is off, whatever the parent language (lead decision D47); a `closed` incident page is read-only and shows a "Reopen" card: one operator asks with a reason, a different operator confirms or the request is withdrawn (lead decision D48). Built in D60 (2026-11-05): the print page `/privacy/breaches/{id}/drafts/{family_notice|board_outline}/print` (`features/breaches/DraftPrintScreen.tsx`; `privacy.breach.read`, text from `GET /privacy/breaches/{id}/drafts/{draft}`): one A4 sheet with the school's name as its header, the draft's title, text and template version; the breadcrumb, heading, "Print" button and the "Nothing is sent from here" note carry `data-print="hide"` with the console chrome, so printing gives only the sheet. An open draft on the breach page links to it ("Open the print page") beside Copy and Print. Built 2026-11-05 (D59): the affected-people picker, a "Count from the school's records" dialog inside "Edit the facts" (sections grouped by class, a student search, all staff, staff by role or one by one for holders of `user.manage`); it shows the counted children, parents and guardians and staff, and "Use these counts" fills the count fields, which the usual save stores. The picks are never stored.

**Sidebar.** A "Privacy" group for holders of `privacy.read` or `privacy.breach.read` (Requests and complaints, Breach register, Notices, Consent purposes); "Consents" under Students for `consent.read`; "CBSE disclosure" under the school's admin items for `disclosure.edit`, only in CBSE schools; "RTE register" for `rte.read` when the module is on; "Portal calendar" in the Findings group next to readiness for `dq.readiness.read`.

| Route                                                                                                                                                               | Screen                                                | Key interaction notes                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/privacy/requests`                                                                                                                                                 | **Requests and complaints** (the most used R3 screen) | PageHeader "Requests and complaints" with the primary "Log a request". Tabs as links: Open (default), Overdue, Closed. `DataTableV2`: reference, kind, about (child's or person's name as the reader may see it), received, due with days left as a figure ("2 days left", "Overdue by 1 day" in the danger pill), status pill. Filters by kind. Empty state: "No open requests. When a parent asks what the school holds, log it here so it is answered within 7 days."                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `/privacy/requests/new`                                                                                                                                             | Log a request                                         | One form: kind (radio cards with one-line explanations), who it is about (student search combobox, `POST`; or guardian or staff), who asked and relationship, received date (today by default, DD/MM/YYYY), what they asked (textarea, "Not shown in any log"), how you checked who they are (radio, required to decide later; "Not checked yet" allowed now). Save shows the reference and "Print acknowledgement"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `/privacy/requests/{id}`                                                                                                                                            | Request detail                                        | Header row: reference, kind, status pill, due date. Left column: the request text, notes (editable, `SaveBar`), verification; right column: the timeline of events (who, what, when). Kind-specific panel: **Access**: "Build the report" (secondary) → status → "Release the report" (primary; step-up; disabled with the reason "Someone else must release it" when you logged it; consequence line "The report will be ready to download for 24 hours. Hand it to the parent yourself."). **Correction**: linked change requests with their status and "Open a change request". **Erasure**: the erasure plan as a table (record kind, outcome pill: "Can be erased" / "Kept: school record" / "Kept: required by law" / "Kept until 31/03/2035", the reason in words), checkboxes only on erasable rows, primary "Erase the ticked records" (step-up; danger; consequence line names the counts). **Grievance**: response textarea required before "Close with this answer". Letters menu ("Print acknowledgement", "Print answer") opens print views (A4) |
| `/privacy/notices`                                                                                                                                                  | Notices                                               | The two templates with version, "Preview" and "Download PDF"; "Record that we issued it" (dialog: audience, version, language, date, how, optional PDF); the issue history table; an info `Alert` when a newer template version exists. The "Not legal advice" note under the heading                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `/settings/privacy`                                                                                                                                                 | Privacy contact and target                            | Form (name or designation, phone, e-mail; request target days 1-7) with `SaveBar`; step-up on save; the record classes table read-only below (kind of record, kept for, why, can it be erased) with "Matches the Data retention screen"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `/settings/consent-purposes`                                                                                                                                        | Consent purposes                                      | Suggested purposes as a checklist with their descriptions; "Add a purpose" (label, what, why, who receives it, for how long); editing an answered purpose warns "This makes version 2 of the form; earlier answers stay with version 1"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `/consents` and `/students/{id}` → Consents tab                                                                                                                     | Consent register                                      | Section summary as `ReadyBar`-style counts per purpose (given, refused, withdrawn, not answered); the student tab shows the one consent view: optional purposes (with "Record a decision", signed-form document required for "Agreed"), the APAAR decision (link to `/apaar`), each guardian's WhatsApp opt-ins (link to the opt-in panel); "Print forms" for a student or section, "Make PDF"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `/privacy/breaches`                                                                                                                                                 | Breach register                                       | PageHeader primary "Record a breach" (owner, principal). Table: noticed, origin pill ("From SchoolOS" / "Our school"), categories, people affected (approximate figures), next duty with time left ("Board report due in 41 h"), status. A processor notice arrives as an urgent notification and sits on top with a warning `Alert`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `/privacy/breaches/{id}`                                                                                                                                            | Breach detail                                         | Facts (description, categories, approximate counts, containment), three duty rows each with its clock, "Mark done" (date-time and how) and the template to use; "Draft the family notice" (opens the notice draft in M4) and "Board outline" (print view). Closing needs all three duties recorded or a reason                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `/settings/disclosure` (**built R3-1C**: `features/disclosure/DisclosureScreen.tsx`; sidebar item for `disclosure.edit` in CBSE schools only, feature `disclosure`) | CBSE disclosure (Appendix IX)                         | An unconfirmed-format `Alert` while `verified: false`. Sections as the format orders them; each item shows its fill: "From SchoolOS" values read-only with where they came from, inputs as fields, documents as a picker of the school's documents, the video link field. `SaveBar` for the draft. Primary "Publish" (step-up) opens a dialog listing what will be public, the checkbox "These documents contain no student's personal data" and the consequence line "Anyone with the link can see this page. Changes to records will not show until you publish again." After publishing: the link with Copy, "Download for our website" (HTML, PDF), "Change the link", "Withdraw" (danger, reason) and the published history                                                                                                                                                                                                                                                                                                                               |
| `/d/{key}` (public origin; **built R3-1C**: `(public)/d/[key]`, `features/public/DisclosurePages.tsx`, `/d/{key}/documents/{n}` answers 303)                        | Disclosure page                                       | Register-paper style of the parent pages (§5.8): the school's name as masthead, "Mandatory public disclosure (CBSE Appendix IX)", sections as ruled definition lists and tables in figures font, document links ("Open the PDF"), "Published by <school> on <date>", "Prepared with SchoolOS". Server-rendered, no client JavaScript, designed at 360 px, prints on A4. Unknown or withdrawn: the uniform "not found" page                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `/rte` (when built)                                                                                                                                                 | RTE register                                          | Not shown in navigation unless the module is on. Tabs: Admissions (table: child, entry year, class, category, status, documents seen n of m), Claims (year, period, status pill, claimed, received as figures). Admission detail: allotment reference, documents checklist from the state file with "Seen and checked" per document, "Request RTE concession" (secondary; consequence line "A principal or accountant must approve it in Fee approvals"). Claim detail: lines table, "Prepare from the register", "Mark as submitted" (freezes; consequence line), received amounts per line. An unconfirmed-rules `Alert` while the state file is `verified: false`                                                                                                                                                                                                                                                                                                                                                                                           |
| `/findings/calendar`                                                                                                                                                | Portal calendar                                       | One row per event in date order: portal, event, window ("Expected around Feb 2027" in muted text, or "Confirmed: 03/02/2027 - 05/02/2027"), owner, state pill (Expected, Confirmed, Open now, Closed), the linked readiness bar ("142 of 160 ready"). Row action "Confirm dates" (dialog: dates, where the date came from, document, owner) and "Add our own event" in the header. On `/findings/readiness` each profile shows "Next window: UDISE+ freeze, closes in 14 days"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |

_Portal calendar as built (R3-1D, branch `wip/r3-portal-calendar`, migration `0064_portal_calendar`, 2026-10-21):_ `/findings/calendar` (`features/portal-calendar`) follows the row above: `DataTableV2` (stacked on phones) with the event and its portal, the window ("Expected around Feb 2027" muted, or "Confirmed: 03/02/2027 – 05/02/2027" in figures), owner, a state badge with an icon and "Closes in n days", and one `ReadyBar` per linked readiness check; an info `Alert` says expected dates are not official. Holders of `readiness.calendar.manage` get "Add our own event" (the one primary) and per row "Confirm dates"/"Change dates" (`ActionDialog`: dates typed in the school's format, where the date came from, an optional circular, the owner; consequence line) and "Remove"/"Undo confirmation" (danger, consequence line). The readiness screen shows the `NextWindow` line under the header. Sidebar: "Portal calendar" in the checks group after Board readiness. On /tasks, an open circular task offers "Link to a portal window" (ghost; holders of `task.manage` and `readiness.calendar.manage`).

**As built (R3-1A, 2026-10-21; `apps/web/src/features/privacy`).** `/privacy/requests` (Open, Overdue, Closed as link tabs; POST search), `/privacy/requests/new`, `/privacy/requests/{id}`, `/privacy/notices` and `/settings/privacy` as in the table, with the sidebar group "Privacy" (Requests and complaints, Notices) and "Privacy contact" under School admin; the school's privacy contact shows in a small staff footer once set. Differences: the letters are two print links ("Print acknowledgement", "Print answer") because menu entries cannot open the A4 print view in a new tab; built later (D60, 2026-11-05): the notice-issue dialog has the checkbox "Also make the PDF of this notice"; once the notice is recorded the dialog shows "Notice recorded" and the PDF's state ("Making the PDF…", then "Download PDF"; a failed PDF request leaves the notice recorded and offers "Make the PDF"), through `POST /privacy/templates/{key}/pdf` and `GET /privacy/files/{id}`; the request page's closing card has "Mark as withdrawn" (secondary; `privacy.request.manage`, only while the request is open and not decided) with a confirm dialog and the consequence line, `PATCH` status `withdrawn` with `If-Match`; a 409 (`request_closed`, `request_decided`) or 412 shows its message in the dialog, and closing the dialog reloads the request; a staff member as the subject needs the staff directory (`tenant.structure.manage` or `user.manage`), and the form says so otherwise.

**Print.** Letters, access reports, consent forms and the disclosure PDF are A4 with the school letterhead, page numbers and the date printed; the access report starts with "This report lists what <school> holds about <name> in SchoolOS on <date>" and ends with the privacy contact. No Aadhaar number anywhere.

**Review before build.** Each wave runs the `schoolos-design` review loop on its screens: worst-case data (long Indian names, 0 and 1 requests, 300 sections, ₹ crores in fee tables, a 40-item disclosure), the slop audit, keyboard-only and 200% zoom acceptance, phone layouts at 375 px.

### 5.10 Signing in and "Your account" (ADR-0080; docs/03 §3.115)

**Pages:** `/sign-in`, `/sign-in/{two-step, set-up-two-step, new-password, confirm}`, the same under `/platform/sign-in`, `/forgot-password`, `/set-password`; all in `features/sign-in/SignInShell`. They are the first thing a school sees and are used on shared PCs at half past eight, so:

- One column (max 24rem) with the wordmark above it, one heading, one sentence, one primary button across the column. From lg a quiet panel beside it: for a school the office drawing, one serif line and the reminder to press "Lock now"; for operators the dark chrome, the amber "Platform admin" badge and a link to the school's page, so nobody types a school password there. Phones show the column only.
- Controls are 44px. `autocomplete` is always set (`username`, `current-password`, `new-password`, `one-time-code`); paste is never blocked; `PasswordInput` has "Show". A new password is typed twice.
- One message at the top for a refused sign-in (name kept, password selected); a refused code or new password shows at its field. A wait says how long, and that it ends by itself. Every page says what to do without an e-mail: ask the school office.
- Recovery codes: Print, Save as a file, Copy, then a tick before the only way on. They print on their own (no header, no buttons).
- **Confirm it's you** (`components/session/StepUpHost`): a small dialog over whatever is open, with the password and, when the account has two-step sign-in, the code. The page's own form keeps what was typed. A page without the dialog uses `/sign-in/confirm` with the same form (`StepUpForm`).
- **Your account** (`/account`, `/platform/account`): opened from the person's name at the foot of the sidebar. Rows of "what it is now" with the action beside it; "Sign out everywhere" lives here, after a question.

### 5.11 Operator console tables (wave U2-1, FR-UI-076, FR-UI-077)

- **Order of columns:** what the operator acts on first (status, what is owed, when it was due, the action), then the rest. A column that only matters on the record's own page is `defaultHidden`, one press away under "Columns": GST split and taxable value, host and region, app version of a school.
- **A school is chosen with `SchoolField`** (a `Combobox` over the whole directory, name or short code) in filters and dialogs; it submits the id like the select before it, so GET filters and shared links are unchanged.
- **Tickets** are named by their subject; the number stands under it in mono.
- **Standing explanations** (how invoice numbers and GST work) are behind an `InfoTip` in the header line. Warnings that protect people (never write student data into a ticket) stay in full.

## 6. Do and don't

| Do                                                                                      | Don't                                                                                                         |
| --------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Use the near-black `primary` for the main action of a view and `secondary` for the rest | Put two primary buttons on one view, or use the accent as a second brand colour                               |
| Put figures in `num`; align numeric columns end                                         | Use Instrument Serif for table or KPI numbers                                                                 |
| Keep cards hairline with `shadow-card`; real shadows only on overlays and hovered links | Add another shadow, a tint or a gradient to cards or the canvas                                               |
| Use `KpiCard` only for numbers the API returns; show "—" (`value={null}`) when missing  | Invent or estimate statistics, even on the welcome page                                                       |
| Give every icon-only control a `label`; give charts a text alternative                  | Rely on colour alone (always text in pills, a number in rings)                                                |
| Use `SegmentedControl` for a small choice, `Tabs` for panels, `TabNav` for pages        | Build tab-like controls from `div`s                                                                           |
| Keep Telugu in the sans (automatic with `:lang(te)`)                                    | Apply `font-display`, `tracking-*` or `leading-none` to text that may be Telugu without the `:lang(te)` guard |
| Pick a variant/size/tone prop                                                           | Override colours or padding with `className` (§2.7)                                                           |
| Use Avatar initials                                                                     | Show photos of children or staff                                                                              |
| Keep print in mind: chrome gets `data-print="hide"`                                     | Hide information only in print                                                                                |

## 7. Contrast table (recomputed by `tokens.test.ts`)

Every pair below is computed from the `oklch()` values in `globals.css` (converted to sRGB as
the browser shows them) by `components/ui/tokens.test.ts`. `canvas-from`, `canvas-to` and
`canvas-neutral` are aliases of `canvas` and `primary`/`brand`/`focus` of `accent` since v1.0;
their rows are kept so older components stay covered.

| Foreground                    | Background                | Ratio   | Needs | Used for                                       |
| ----------------------------- | ------------------------- | ------- | ----- | ---------------------------------------------- |
| `ink` #1c1a17                 | `surface` #ffffff         | 17.36:1 | 4.5:1 | body text on cards                             |
| `ink` #1c1a17                 | `canvas-from` #fbfaf9     | 16.65:1 | 4.5:1 | text on the canvas                             |
| `ink-muted` #575550           | `surface` #ffffff         | 7.45:1  | 4.5:1 | secondary text on cards                        |
| `ink-muted` #575550           | `canvas-from` #fbfaf9     | 7.14:1  | 4.5:1 | secondary text on the canvas                   |
| `ink-muted` #575550           | `canvas-to` #fbfaf9       | 7.14:1  | 4.5:1 | secondary text on the canvas                   |
| `ink-muted` #575550           | `surface-muted` #f6f5f3   | 6.83:1  | 4.5:1 | table header, filled input                     |
| `ink-muted` #575550           | `surface-sunken` #f2f0ec  | 6.54:1  | 4.5:1 | unselected segment                             |
| `ink-subtle` #6e6b67          | `surface` #ffffff         | 5.30:1  | 4.5:1 | comparison line on KPI cards                   |
| `ink-subtle` #6e6b67          | `canvas-from` #fbfaf9     | 5.08:1  | 4.5:1 | notes on the canvas                            |
| `ink-subtle` #6e6b67          | `canvas-to` #fbfaf9       | 5.08:1  | 4.5:1 | notes on the canvas                            |
| `ink-subtle` #6e6b67          | `surface-muted` #f6f5f3   | 4.86:1  | 4.5:1 | placeholder in filled inputs                   |
| `ink` #1c1a17                 | `surface-muted` #f6f5f3   | 15.94:1 | 4.5:1 | typed text in filled inputs                    |
| `primary` #2f62ac             | `surface` #ffffff         | 6.06:1  | 4.5:1 | links on cards                                 |
| `primary` #2f62ac             | `canvas-from` #fbfaf9     | 5.82:1  | 4.5:1 | links on the canvas                            |
| `primary` #2f62ac             | `primary-soft` #e4efff    | 5.22:1  | 4.5:1 | active nav item                                |
| `primary` #2f62ac             | `info-soft` #e4efff       | 5.22:1  | 4.5:1 | date chip                                      |
| `on-primary` #ffffff          | `primary` #2f62ac         | 6.06:1  | 4.5:1 | legacy brand fill                              |
| `white` #ffffff               | `brand` #2f62ac           | 6.06:1  | 4.5:1 | brand button                                   |
| `white` #ffffff               | `brand-strong` #1d4682    | 9.33:1  | 4.5:1 | brand button hover                             |
| `on-action` #ffffff           | `action` #1c1a17          | 17.36:1 | 4.5:1 | primary (near-black) button, delta pill        |
| `on-action` #ffffff           | `action-hover` #35332e    | 12.62:1 | 4.5:1 | primary button hover                           |
| `white` #ffffff               | `danger` #c22826          | 5.79:1  | 4.5:1 | danger button                                  |
| `danger` #c22826              | `danger-soft` #ffece9     | 5.08:1  | 4.5:1 | danger alert, negative chip                    |
| `danger` #c22826              | `surface` #ffffff         | 5.79:1  | 4.5:1 | error text                                     |
| `warning-ink` #8a5619         | `warning-soft` #ffe9cb    | 5.19:1  | 4.5:1 | warning alert                                  |
| `success-ink` #115629         | `success-soft` #dcf7e1    | 7.72:1  | 4.5:1 | success alert                                  |
| `positive-ink` #115629        | `positive-soft` #dcf7e1   | 7.72:1  | 4.5:1 | positive chip                                  |
| `info-ink` #1d4682            | `info-soft` #e4efff       | 8.04:1  | 4.5:1 | info alert                                     |
| `violet-ink` #5d4099          | `violet-soft` #efebff     | 6.77:1  | 4.5:1 | violet chip                                    |
| `teal-ink` #00635b            | `teal-soft` #d9f6f1       | 6.27:1  | 4.5:1 | teal chip                                      |
| `ink` #1c1a17                 | `canvas-neutral` #fbfaf9  | 16.65:1 | 4.5:1 | text on the neutral canvas                     |
| `ink-muted` #575550           | `canvas-neutral` #fbfaf9  | 7.14:1  | 4.5:1 | secondary text on the neutral canvas           |
| `ink-subtle` #6e6b67          | `canvas-neutral` #fbfaf9  | 5.08:1  | 4.5:1 | notes on the neutral canvas                    |
| `primary` #2f62ac             | `canvas-neutral` #fbfaf9  | 5.82:1  | 4.5:1 | links and breadcrumbs on the neutral canvas    |
| `focus` #2f62ac               | `canvas-neutral` #fbfaf9  | 5.82:1  | 3:1   | focus ring on the neutral canvas               |
| `platform-ink` #ffffff        | `platform` #1d1a15        | 17.34:1 | 4.5:1 | platform sidebar and top bar text              |
| `platform-ink` #ffffff        | `platform-hover` #312d27  | 13.68:1 | 4.5:1 | platform sidebar hover and active row          |
| `platform-muted` #d4d1ca      | `platform` #1d1a15        | 11.37:1 | 4.5:1 | platform sidebar items, headings, role line    |
| `platform-accent` #faca4b     | `platform` #1d1a15        | 11.24:1 | 3:1   | platform focus ring and active marker          |
| `platform-accent-ink` #1d1a15 | `platform-accent` #faca4b | 11.24:1 | 4.5:1 | platform badge                                 |
| `platform` #1d1a15            | `platform-soft` #fdf5df   | 15.94:1 | 4.5:1 | active platform nav item                       |
| `primary` #2f62ac             | `primary-soft` #e4efff    | 5.22:1  | 3:1   | sidebar active bar on the active row           |
| `primary` #2f62ac             | `surface-muted` #f6f5f3   | 5.56:1  | 4.5:1 | "Switch school" link on the school block       |
| `platform-accent` #faca4b     | `platform-hover` #312d27  | 8.87:1  | 3:1   | platform sidebar active bar                    |
| `border-control` #888682      | `surface` #ffffff         | 3.63:1  | 3:1   | input and switch boundary on cards             |
| `border-control` #888682      | `surface-muted` #f6f5f3   | 3.34:1  | 3:1   | input boundary against its fill                |
| `border-strong` #7c7a75       | `surface` #ffffff         | 4.29:1  | 3:1   | legacy control boundary                        |
| `focus` #2f62ac               | `surface` #ffffff         | 6.06:1  | 3:1   | focus ring on cards                            |
| `focus` #2f62ac               | `canvas-from` #fbfaf9     | 5.82:1  | 3:1   | focus ring on the canvas                       |
| `success` #287c42             | `surface` #ffffff         | 5.18:1  | 3:1   | switch on, timeline check                      |
| `chart-1` #2f62ac             | `surface` #ffffff         | 6.06:1  | 3:1   | chart series 1                                 |
| `chart-2` #be7100             | `surface` #ffffff         | 3.78:1  | 3:1   | chart series 2 (amber)                         |
| `chart-3` #0a8b77             | `surface` #ffffff         | 4.22:1  | 3:1   | chart series 3 (teal)                          |
| `chart-4` #6b4cae             | `surface` #ffffff         | 6.42:1  | 3:1   | chart series 4 (violet)                        |
| `ink` #1c1a17                 | `canvas` #fbfaf9          | 16.65:1 | 4.5:1 | text on the flat canvas                        |
| `ink-muted` #575550           | `canvas` #fbfaf9          | 7.14:1  | 4.5:1 | secondary text on the flat canvas              |
| `ink-subtle` #6e6b67          | `canvas` #fbfaf9          | 5.08:1  | 4.5:1 | notes and group labels on the canvas           |
| `ink-subtle` #6e6b67          | `surface-sunken` #f2f0ec  | 4.66:1  | 4.5:1 | notes on the sunken track                      |
| `accent` #2f62ac              | `surface` #ffffff         | 6.06:1  | 4.5:1 | links, breadcrumb links on white               |
| `accent` #2f62ac              | `canvas` #fbfaf9          | 5.82:1  | 4.5:1 | links and the top bar breadcrumb on the canvas |
| `accent` #2f62ac              | `accent-soft` #e4efff     | 5.22:1  | 4.5:1 | current nav item, selected row text            |
| `accent-strong` #1d4682       | `accent-soft` #e4efff     | 8.04:1  | 4.5:1 | selected chip text                             |
| `on-accent` #ffffff           | `accent` #2f62ac          | 6.06:1  | 4.5:1 | selection count badge, accent fill             |
| `on-accent` #ffffff           | `accent-strong` #1d4682   | 9.33:1  | 4.5:1 | accent fill hover                              |
| `accent` #2f62ac              | `accent-soft` #e4efff     | 5.22:1  | 3:1   | current nav item marker on its tint            |
| `focus` #2f62ac               | `canvas` #fbfaf9          | 5.82:1  | 3:1   | focus ring on the flat canvas                  |
| `focus` #2f62ac               | `surface-muted` #f6f5f3   | 5.56:1  | 3:1   | focus ring on table headers and filled inputs  |
| `ink` #1c1a17                 | `surface-hover` #f1f0ed   | 15.24:1 | 4.5:1 | row text on hover                              |
| `ink-muted` #575550           | `surface-hover` #f1f0ed   | 6.53:1  | 4.5:1 | secondary row text on hover                    |
| `border-control` #888682      | `canvas` #fbfaf9          | 3.49:1  | 3:1   | checkbox boundary on the canvas                |
| `platform-muted` #d4d1ca      | `platform-hover` #312d27  | 8.97:1  | 4.5:1 | operator sidebar muted text on hover           |
| `ink` #1c1a17                 | `accent-soft` #e4efff     | 14.96:1 | 4.5:1 | current sidebar item, palette option text      |
| `ink-muted` #575550           | `accent-soft` #e4efff     | 6.41:1  | 4.5:1 | filter chip label                              |
| `warning-ink` #8a5619         | `surface` #ffffff         | 6.13:1  | 4.5:1 | "Changes not saved" on the save bar            |

Secondary buttons and round icon buttons use the decorative `border-soft`: a text label or the
icon itself identifies the control, so WCAG 1.4.11 does not require a 3:1 boundary there. Inputs
and the switch have no text inside when empty, so they use `border-control` (3:1).

### 7.1 Accessibility checklist (every screen; checked by `e2e/a11y-all.spec.ts`, NFR-A11Y-002..010)

Before a screen is done:

1. **No axe-core violation** with the WCAG 2.0/2.1/2.2 A and AA tags, at 1366×768. Public, parent and verification pages are also checked at 375×812. No rule is switched off. A rule may be disabled only for a named third-party element, with the reason recorded here. There are none today.
2. **Exactly one visible `h1`.** It is the `PageHeader` title. Empty, error, not-found and no-access states keep it, and a section inside the page uses `h2`.
3. **Visible focus everywhere.** The 3px `--color-focus` ring (amber on the operator chrome). The first Tab stop is the skip link "Skip to main content" in the shells.
4. **Keyboard reach.** The skip link moves focus to `<main id="main">`, and every control in `<main>` is in the Tab order. Dialogs take focus inside and give it back on Escape.
5. **Names and roles.** Icon-only controls carry `label` / `aria-label`. Form fields have a visible `<label>`, and a table has a caption or an `aria-label`.
6. **Colour.** Every token pair is listed in §7. Colour is never the only signal.
7. **A new page** is swept the moment it exists. If it has a dynamic segment, add its fixture URL to `e2e/support/a11y-routes.ts`, or add a skip with its reason. A GET that no stand-in answers gets a canned answer in `e2e/support/*.ts`.

## 8. Open points

- v1.1 page wave (operator console, public, marketing, session pages), left open: the
  dev-mode render of `notFound()` under the `(public)` root layout
  is blank in `next dev` (production renders the uniform page; unchanged by this wave); the
  illustrations were drawn and reviewed by an agent, an owner or illustrator review is still
  worthwhile (figures are simple, faces minimal).
- v1.0 foundation (2026-10-18), for the page-redesign wave: screens still use their own layouts
  on the new tokens; each list screen moves to `DataTableV2` + `Pagination` + `FilterChips`,
  each form to `ErrorSummary` + `SaveBar` (+ `Steps`), per §5. Built since: sticky record page
  headers and the `/dev/ui` worst-case section (v1.7, F13-5); palette student search and recents
  (D72, §5.9). Not built yet: marketing in Direction B, illustrations. Pages that pass a two-crumb `breadcrumb` no
  longer show it (the top bar does); pages with deeper trails still show theirs, so the
  record trail and the top bar overlap slightly until each page is redesigned.

- Screens still to move (inventory 2026-11-20, F13-5; NFR-A11Y-013). No screen uses the first
  `DataTable` any more (academic structure, promotions, the student's guardians and class
  history, the users' roles table moved to `DataTableV2` in v1.7; so did the promises and Autopay
  lists). Still to review, smallest first:
  - _Hand-built record lists_ (`Table` + `TableScroll` where a `DataTableV2` would fit; grids,
    ledgers, registers, mark sheets and comparisons stay on `Table` by design, §5): fees cheques
    (its per-row "can deposit" checkbox needs a selection rule `DataTableV2` does not have yet),
    sponsors, siblings, add-ons, financing, payment links, report-card schemes, Tally vouchers,
    export packs, the insights flags list (one branch), the tasks list (one branch).
  - _Pager → Pagination_: done (wave T1, 2026-11-21). Every cursor list (Ask knowledge gaps and
    verified answers, notices, tasks, documents and the document sheet, exports, register photos
    and their queue, imports, import rows and the import sheet, insights flags, the platform
    subscriptions, invoices, schools and support lists, the school audit and support lists,
    users) uses `CursorPagination` (`features/students/paging`), which gives `Pagination` the row
    range ("51–100") from the page number, the page size and the rows returned; a cursor API has
    no total, so none is shown. Each list keeps its own landmark name (`Pagination label`). The
    old `Pager` ("Page n") is gone. For the product owner: the buttons now read "Previous" and
    "Next" (were "Previous page" and "Next page"), and the range replaces the "Page n" pill.
  - _Forms without `ErrorSummary`_ (non-search forms; review which are explicit-save forms and
    which are filters without `role="search"`): admissions settings, board marks, break-glass,
    certificates and letterhead, circular and notice details, inspection, documents, export
    packs, fees add-ons, counter years, family counter, financing, reconcile, siblings, insights
    attendance, exam lock, flags and sheet import, platform filter card, flag switch and support,
    privacy request detail, report cards, school audit, senior streams and subjects, the student
    form dialog, subject teachers, Tally connector and vouchers, user detail. Those marked with a
    `SaveBar` already (board candidates, second exam, siblings, attendance, privacy request,
    report cards, senior subjects, Tally connector) were reviewed in wave T1: they are grids,
    checkbox selections or dialog-backed forms that check nothing on the device before the save
    (the API answers, shown in `ApiErrorAlert`; the grids mark a typo in the cell), so there is
    no per-field list for an `ErrorSummary` to show. Adding one means adding device-side
    validation first, which changes what the office sees on save; that is a design change for
    each screen, not a mechanical move.
- Sticky record header (§5, NFR-A11Y-011), for the product owner: it sticks from 768px up only
  (phones keep the screen for the record; lead decision D99). Since wave T1 the fee account,
  certificate, import and platform school pages stick too (once the record has loaded).

- Motion (§5.5), for the product owner: the owner asked for a sliding tab/segmented indicator,
  an animated accordion and toasts; they were left out on purpose (keyboard-driven, no Baseline
  height animation, Sonner blocked by the CSP). The e2e axe checks run without waiting for
  animations; a fade is at most 200ms, but a slow CI machine could catch one mid-fade.
- Weights (§3.1): swept everywhere (2026-10-04); `font-weights.test.ts` has no allowlist left.
  On the public pages the former `font-medium` text (nav links, chips, the FAQ questions, the
  four sources, the dark-band points) is now semibold, which reads a little heavier than before
  (the old 500 rendered as 400); the product owner may ask for any of them to go back to the
  default weight.

- English first (§5.4, ADR-0036), for the product owner: while Telugu is off, a new class and a
  platform banner store their English text in the Telugu fields because the API still requires
  them (drop the requirement in the API, or accept that these need a Telugu pass when Telugu
  returns); notifications the API created in Telugu before the switch still show their stored
  text; the school's `languages` setting is kept but not shown.

- Sidebar (§5.2), for the product owner: below lg "Lock now" sits inside the drawer (one tap
  more on phones and tablets); the school's name costs a GET `/me/schools` on each full page
  load (a school name on GET `/me` would save it); there is no keyboard shortcut for the
  compact mode.

- Screens still use `PageHeader`, `Card` and the other primitives in their old arrangement; each
  screen adopts breadcrumbs, KPI rows and filter bars in its own change.
- Ask chat (§5.3), for the product owner: the recents show only while an Ask page is open (the
  menu stays short elsewhere; one click more from other pages); example cards fill the box
  instead of sending; `/` is a single-character shortcut (WCAG 2.1.4 asks for a way to turn it
  off; it only moves focus); a stream keeps going when you open another conversation but stops
  when you leave Ask. The conversation and memory endpoints use the generated client; the SSE
  event payloads, which OpenAPI does not describe, are typed in `features/ask/sse.ts` from
  `knowledge/domain.py` and must be changed together with it.
- Calmer app (0.8), for the product owner: between 1024 and 1279px "Ask on WhatsApp" in the
  header bar is an icon button (§5.6; the full label did not fit beside the page links without
  crowding them), which a visitor may not recognise as quickly as the labelled button; the
  neutral canvas covers the screens
  named in §3.2 only (Ask, notices, attendance and the other school pages keep the gradient
  until someone adds them to `NEUTRAL_CANVAS_PATHS`); the consequence line is used on the
  change-request and finding decisions so far; other dialogs adopt it in their own changes.
  The pricing page's fee factors (campuses) and the implementation fee are the owner's
  packaging decisions; docs/16 does not model campuses or a one-time fee yet.
- Mobile pass v1.2 (§5.7), for the product owner: the keyboard check is a heuristic (a
  hardware keyboard on a tablet hides the bottom bar while a field has focus); the remaining
  sideways-scrolling tables are grids and ledgers by design. (The fees "More" menus moved to the
  controlled `open` prop in v1.3.)
- Mobile (§5.7), for the product owner: dialogs are bottom sheets on phones without swipe to
  dismiss (a drag gesture needs custom pointer code; Escape, × and Cancel close them); other
  tables (registers, ledgers, plans, usage, audit) still scroll sideways on phones; touch
  controls are 44px only under a coarse pointer, so a touch laptop with a trackpad keeps
  desktop density; `interactive-widget` is not supported by Safari (it uses its own keyboard
  scrolling).
- `Sparkline` and `ProgressRing` cover small inline charts only; a chart library decision (if
  full charts are needed) needs an ADR (licence, bundle size, CSP).
