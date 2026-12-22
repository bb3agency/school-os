/**
 * Responsive layout checks shared by e2e/responsive.spec.ts (pass/fail, `make e2e` with
 * E2E_STAND_IN=1) and e2e/audit/responsive.audit.ts (the wide sweep with screenshots and a
 * JSON report). NFR-A11Y-001, NFR-I18N-001, CLAUDE.md §8 and §10: no horizontal page scroll
 * and no clipped content at 1366×768 and 375×812, touch targets of at least 24px (WCAG 2.2
 * 2.5.8), card gutters on phones. Synthetic data only (stand-in API + audit fixtures).
 */
import { expect, type Locator, type Page } from "@playwright/test";
import { OPS_IDS } from "./ops-api";
import { R3_IDS } from "./r3-api";
import { signIn } from "./sign-in";

/**
 * The viewports every screen must pass: the office PC, a phone, the smallest common Android
 * phone (360×640, teachers and parents; docs/17 §5.7) and a portrait tablet (the fee counter).
 */
export const REQUIRED_VIEWPORTS: ReadonlyArray<readonly [number, number]> = [
  [1366, 768],
  [375, 812],
  [360, 640],
  [768, 1024],
];

export const LOCALES = ["en", "te"] as const;

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const T3 = "0192f3a4-0000-7000-8000-000000000003";
/** A paid invoice with two payments, one reversed (layout-fixtures `invoicePayments`). */
const INVOICE = "0192f3a4-0000-7000-8000-0000000c2002";
const STUDENT = "0192f3a4-0000-7000-8000-00000000e501";
const FINDING = "0192f3a4-0000-7000-8000-0000000f1001";
const YEAR = "0192f3a4-0000-7000-8000-0000000000a1";
const USER = "0192f3a4-0000-7000-8000-0000000000d1";
const CERTIFICATE = "0192f3a4-0000-7000-8000-0000000ce001";
const FLAG = "0192f3a4-0000-7000-8000-00000000f501";
/** R1 stand-in (r1-api.ts): a student who needs the parent, and section A. */
const R1_STUDENT = "0192f3a4-0000-7000-8000-00000000f601";
const R1_SECTION = "0192f3a4-0000-7000-8000-000000000500";
/** Ask conversation with long, mixed-script content (layout-fixtures.ts). */
const ASK_CHAT = "0192f3a4-0000-7000-8000-00000000e9a1";
/** A support ticket whose thread has an unbroken 40-character token and a long URL (F13). */
const TICKET = "0192f3a4-0000-7000-8000-00000000cc01";

export interface ScreenGroup {
  /** Stand-in sign-in name to sign in as (null: public pages). */
  subject: string | null;
  /** Page that starts the sign-in. */
  signInPath: string;
  /** Paths (no URL carries a locale; the language is the NEXT_LOCALE cookie). */
  pages: string[];
}

/**
 * Every screen under src/app/[locale] with synthetic data behind it. Imports and documents
 * are left to their own feature work (their sheet editors are being rebuilt), dev-only pages
 * are local tools, and the pages that only redirect have no layout of their own.
 */
export const SCREEN_GROUPS: Record<string, ScreenGroup> = {
  public: {
    subject: null,
    signInPath: "",
    pages: [
      "/welcome",
      "/features",
      "/security",
      "/pricing",
      "/about",
      "/signed-out",
      "/signed-out?error=signin_failed",
      "/sign-in",
      "/sign-in?error=too_many_attempts&retry=9",
      "/platform/sign-in",
      "/forgot-password",
      "/set-password",
    ],
  },
  multi: { subject: "multi", signInPath: "/support", pages: ["/choose-school"] },
  school: {
    subject: "clerk",
    signInPath: "/support",
    pages: [
      "",
      "/account",
      "/students",
      `/students/${STUDENT}`,
      "/students/new",
      "/findings",
      `/findings/${FINDING}`,
      "/findings/rules",
      "/change-requests",
      "/change-requests/new",
      "/certificates",
      `/certificates/${CERTIFICATE}`,
      `/students/${STUDENT}/certificates/new`,
      `/students/${STUDENT}/certificates/new?type=transfer`,
      "/registers",
      "/exports",
      "/exports/new/precheck",
      "/exports/new/student-list",
      "/register-photos",
      "/ask",
      "/ask/search",
      "/ask/verified",
      // Ask chat (FR-KB-012): a long conversation, all chats, memory.
      `/ask/c/${ASK_CHAT}`,
      "/ask/history",
      "/ask/memory",
      // M4: circulars inbox, tasks and parent notices.
      "/circulars",
      "/tasks",
      "/notices",
      // M5: attendance, marks and early-warning flags.
      "/attendance",
      "/marks",
      "/flags",
      `/flags/${FLAG}`,
      // M6 (ADR-0032 Proposed): Tally screens; with the flag off they say the connector is off.
      "/fees",
      "/settings/tally",
      "/settings/tally/ledgers",
      "/notifications",
      "/audit",
      "/audit/verify",
      "/settings/school",
      "/settings/structure",
      "/settings/structure/promotions",
      `/settings/structure/years/${YEAR}/promotions`,
      "/settings/users",
      "/settings/users/new",
      "/settings/users/list",
      `/settings/users/${USER}`,
      "/settings/billing",
      "/settings/retention",
      "/settings/data-export",
      "/support",
      `/support/${TICKET}`,
      "/break-glass",
    ],
  },
  // R1 (board and portal readiness, APAAR consent, PEN check, boards, import templates) as
  // the office admin of a BSEAP school (e2e/support/r1-api.ts).
  r1: {
    subject: "office",
    signInPath: "/support",
    pages: [
      "/findings/readiness",
      `/findings/readiness?profile=bseap-ssc-2027&section=${R1_SECTION}`,
      `/findings/readiness/${R1_STUDENT}?profile=bseap-ssc-2027`,
      "/apaar",
      `/apaar/students/${R1_STUDENT}`,
      "/students/new",
      "/settings/school",
      "/imports",
    ],
  },
  platform: {
    subject: "operator-1",
    signInPath: "/platform",
    pages: [
      "/platform",
      "/platform/schools",
      ...[
        "overview",
        "subscription",
        "invoices",
        "usage",
        "deployment",
        "flags",
        "tickets",
        "owners",
      ].map((tab) => `/platform/schools/${T1}?tab=${tab}`),
      `/platform/schools/${T3}`,
      "/platform/provision",
      "/platform/plans",
      "/platform/subscriptions",
      "/platform/invoices",
      `/platform/invoices/${INVOICE}`,
      "/platform/usage",
      "/platform/fleet",
      "/platform/flags",
      "/platform/announcements",
      "/platform/operators",
      "/platform/support",
      `/platform/support/${TICKET}`,
      "/platform/audit",
      "/platform/break-glass",
      "/platform/break-glass/open",
      // T1 (D100): the stand-in owner reads drills and incidents (ops-api.ts).
      "/platform/drills",
      `/platform/drills/restore/${OPS_IDS.restoreDrill}`,
      "/platform/incidents",
      "/platform/account",
      `/platform/incidents/${R3_IDS.incident}`,
    ],
  },
};

/**
 * Sign in through the sign-in page. A user of several schools ("multi") lands on the school
 * picker, which is the screen checked for them.
 */
export async function signInAs(page: Page, path: string, subject: string): Promise<void> {
  await signIn(page, path, subject);
  await page.waitForLoadState("networkidle");
}

/** Wait until the data has loaded and the (self-hosted) fonts are in use. */
export async function settle(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await page
    .getByText(/Loading…|లోడ్/)
    .first()
    .waitFor({ state: "hidden", timeout: 5000 })
    .catch(() => undefined);
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
}

export interface LayoutReport {
  /** documentElement.scrollWidth - clientWidth: > 0 means the page scrolls sideways. */
  docOverflow: number;
  /** Visible elements past the viewport edge and not inside a scroll box that is on screen. */
  bleedViewport: string[];
  /** Elements that stick out of their card without a scroll box in between. */
  bleedCard: string[];
  /** Text cut off by overflow: hidden/clip (x or y; ellipsis included). */
  clipped: string[];
  /** Controls under 24×24 CSS px that meet neither WCAG 2.5.8 exception. */
  smallTargets: string[];
  /** Cards closer than 12px to the screen edge on phones. */
  edge: string[];
}

/** The failures of a report (empty when the screen passes). */
export function problems(report: LayoutReport): string[] {
  return [
    ...(report.docOverflow > 0 ? [`page scrolls sideways by ${report.docOverflow}px`] : []),
    ...report.bleedViewport.map((item) => `past the screen edge: ${item}`),
    ...report.bleedCard.map((item) => `out of its card: ${item}`),
    ...report.clipped.map((item) => `clipped: ${item}`),
    ...report.smallTargets.map((item) => `target under 24px: ${item}`),
    ...report.edge.map((item) => `card touches the edge: ${item}`),
  ];
}

/** Measure the current page (runs in the browser; self-contained for page.evaluate). */
export function detectLayout({ vw }: { vw: number }): LayoutReport {
  const desc = (el: Element) => {
    const cls = (el.getAttribute("class") ?? "").split(/\s+/).slice(0, 6).join(".");
    const text = (el.textContent ?? "").trim().replace(/\s+/g, " ").slice(0, 40);
    return `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${cls ? "." + cls : ""} "${text}"`;
  };
  // Developer overlays (next dev) are not part of the page.
  const ignored = (el: Element) => el.closest("nextjs-portal, [data-nextjs-toast]") !== null;
  const visible = (el: Element) => {
    if (ignored(el)) return false;
    const s = getComputedStyle(el);
    if (s.display === "none" || s.visibility === "hidden") return false;
    const r = el.getBoundingClientRect();
    if (r.width <= 1 && r.height <= 1) return false;
    if (s.position === "absolute" && s.clip.startsWith("rect(0")) return false;
    // What a closed <details> holds has a box (at the place it would open) but is not on screen.
    const closed = el.closest("details:not([open])");
    if (closed && closed !== el && !el.closest("summary")) return false;
    return !el.closest("[hidden], dialog:not([open]), .sr-only");
  };
  // The nearest ancestor (below `stop`) that clips or scrolls sideways; SVG boxes clip by
  // default but are graphics, not layout, so they are skipped.
  const scrollAncestor = (el: Element, stop?: Element | null) => {
    for (let p = el.parentElement; p && p !== document.body && p !== stop; p = p.parentElement) {
      if (p instanceof SVGElement) continue;
      const s = getComputedStyle(p);
      if (/(auto|scroll|hidden|clip)/.test(s.overflowX)) return p;
    }
    return null;
  };
  // Past the screen edge unless a clipping or scrolling ancestor on screen contains it.
  const offScreen = (el: Element) => {
    for (let p = scrollAncestor(el); p; p = scrollAncestor(p)) {
      const pr = p.getBoundingClientRect();
      if (pr.right <= vw + 1 && pr.left >= -1) return false;
    }
    return true;
  };
  const isCard = (el: Element) => {
    const c = el.getAttribute("class") ?? "";
    return /\brounded-(xl|2xl)\b/.test(c) && /\bborder\b/.test(c);
  };
  const out: LayoutReport = {
    docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    bleedViewport: [],
    bleedCard: [],
    clipped: [],
    smallTargets: [],
    edge: [],
  };
  const TARGETS =
    "a[href], button, select, textarea, input:not([type=hidden]):not(.sr-only), summary, " +
    "[role=button], [role=tab], [role=switch], label:has(> input.sr-only)";
  const targets: Array<{ el: Element; r: DOMRect; small: boolean }> = [];
  const reportedVp = new Set<Element>();
  const reportedCard = new Set<Element>();
  for (const el of Array.from(document.body.querySelectorAll("*"))) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.right > vw + 1 || r.left < -1) {
      if (offScreen(el)) {
        if (!el.parentElement || !reportedVp.has(el.parentElement)) {
          out.bleedViewport.push(`${Math.round(r.left)}..${Math.round(r.right)} ${desc(el)}`);
        }
        reportedVp.add(el);
      }
    }
    // A modal dialog sits in the top layer, not in the card that holds its trigger: its own
    // box is measured against the screen and its content against the dialog (or cards inside
    // it), never against a card outside it (docs/17 §5.7: phone dialogs are full-width sheets).
    let card: Element | null = el.tagName === "DIALOG" ? null : el.parentElement;
    while (card && !isCard(card) && card.tagName !== "DIALOG") card = card.parentElement;
    if (card?.tagName === "DIALOG" && !isCard(card)) card = null;
    // A framed scroll region (TableScroll) is its own card: what it scrolls may be wider.
    if (card && !/(auto|scroll)/.test(getComputedStyle(card).overflowX)) {
      const cr = card.getBoundingClientRect();
      if (r.right > cr.right + 1 || r.left < cr.left - 1) {
        if (!scrollAncestor(el, card)) {
          if (!el.parentElement || !reportedCard.has(el.parentElement))
            out.bleedCard.push(
              `${Math.round(r.left)}..${Math.round(r.right)} card ${Math.round(cr.left)}..${Math.round(cr.right)} ${desc(el)}`,
            );
          reportedCard.add(el);
        }
      }
    }
    const s = getComputedStyle(el);
    const scrollable = /(auto|scroll)/.test(s.overflowX) || /(auto|scroll)/.test(s.overflowY);
    if (!scrollable) {
      // One documented exception (docs/17 §5.3): a one-line ellipsis whose full text is the
      // link's tooltip and accessible name (Ask recents in the sidebar).
      const fullTextKept =
        s.textOverflow === "ellipsis" &&
        el.closest("[title]")?.getAttribute("title") === (el.textContent ?? "").trim();
      // Second exception (docs/17 §5.6): on the public marketing pages (`.mk`), a decorative
      // sample-data illustration, hidden from assistive technology and described by a
      // caption, is cropped on purpose. Only its clipping is exempt; it still must not widen
      // the page or overflow the screen.
      const decorative =
        el.closest(".mk") !== null &&
        (el.closest('[aria-hidden="true"]') !== null ||
          (el.children.length > 0 &&
            Array.from(el.children).every(
              (child) => child.getAttribute("aria-hidden") === "true",
            )));
      // Third exception (docs/17 §4.4, CodeInput): the transparent input is wider than the six
      // boxes behind it, so that the last digit never scrolls; only empty space is cut off.
      const codeInput = el.classList.contains("code-input");
      // Fourth exception (docs/17 §4.7, ExpandableText): long words cut to a few lines on
      // purpose, with the button beside them that shows all of them.
      const expandable =
        el.id !== "" &&
        document.querySelector(
          `button[aria-expanded="false"][aria-controls="${CSS.escape(el.id)}"]`,
        ) !== null;
      // Fifth exception (FR-SHW-005, notifications of one kind): the digest in the line that opens
      // them, cut to two lines; pressing that same line shows every one of them whole.
      const digest =
        s.webkitLineClamp !== "none" && el.closest("details:not([open]) > summary") !== null;
      // Sixth exception (docs/17 §4.6, FileField): the browser's own file picker lies fully
      // transparent over the drop area, so its button text is never seen; the area's words are.
      const filePicker = el instanceof HTMLInputElement && el.type === "file" && s.opacity === "0";
      if (
        !decorative &&
        !codeInput &&
        !expandable &&
        !digest &&
        !filePicker &&
        /(hidden|clip)/.test(s.overflowX) &&
        el.scrollWidth > el.clientWidth + 1 &&
        !fullTextKept
      )
        out.clipped.push(
          `${s.textOverflow === "ellipsis" ? "ellipsis " : ""}x ${el.scrollWidth}>${el.clientWidth} ${desc(el)}`,
        );
      if (
        !decorative &&
        !expandable &&
        /(hidden|clip)/.test(s.overflowY) &&
        el.scrollHeight > el.clientHeight + 1
      )
        out.clipped.push(`y ${el.scrollHeight}>${el.clientHeight} ${desc(el)}`);
    }
    if (el.matches(TARGETS)) {
      // WCAG 2.5.8 inline exception: a link inside a sentence is sized by the line of text.
      const inline =
        s.display === "inline" &&
        (el.parentElement?.textContent ?? "").trim().length >
          (el.textContent ?? "").trim().length + 5;
      // A row scrolled out of its table lies, on paper, where the buttons under the table are
      // (FR-SHW-005): nobody sees or presses it there.
      const box = scrollAncestor(el)?.getBoundingClientRect();
      const y = r.top + r.height / 2;
      const scrolledAway = box !== undefined && (y < box.top || y > box.bottom);
      // A tick box counts by the label around it, which is what is pressed.
      const pressed = el.matches("input[type=checkbox], input[type=radio]")
        ? (el.closest("label") ?? el).getBoundingClientRect()
        : r;
      if (!inline && !scrolledAway)
        targets.push({ el, r: pressed, small: pressed.width < 24 || pressed.height < 24 });
    }
    if (vw < 768 && isCard(el) && (r.left < 12 || r.right > vw - 12) && !el.closest("dialog"))
      out.edge.push(`${Math.round(r.left)}..${Math.round(r.right)} ${desc(el)}`);
  }
  // WCAG 2.5.8 spacing exception: an undersized target passes when a 24px circle centred on
  // it intersects no other target and no other undersized target's circle.
  const centre = (r: DOMRect) => ({ x: r.left + r.width / 2, y: r.top + r.height / 2 });
  const circleHitsRect = (c: { x: number; y: number }, r: DOMRect) => {
    const dx = Math.max(r.left - c.x, 0, c.x - r.right);
    const dy = Math.max(r.top - c.y, 0, c.y - r.bottom);
    return dx * dx + dy * dy < 12 * 12;
  };
  for (const target of targets) {
    if (!target.small) continue;
    const c = centre(target.r);
    const crowded = targets.some((other) => {
      if (other === target || other.el.contains(target.el) || target.el.contains(other.el))
        return false;
      // The console's sticky top bar, the phone bottom bar and docked bars (SaveBar, bulk bar,
      // Ask composer) sit over the page: a page control that happens to scroll under one is
      // on another layer, not next to it (it is tapped once scrolled into view).
      const layer = (el: Element) => el.closest(".bottom-bar, .shell-topbar, [data-dock]");
      if (layer(target.el) !== layer(other.el)) return false;
      if (circleHitsRect(c, other.r)) return true;
      if (!other.small) return false;
      const o = centre(other.r);
      return Math.hypot(c.x - o.x, c.y - o.y) < 24;
    });
    if (crowded)
      out.smallTargets.push(
        `${Math.round(target.r.width)}x${Math.round(target.r.height)} ${desc(target.el)}`,
      );
  }
  return out;
}

/** Measure the page as it is now. */
export async function measure(page: Page): Promise<LayoutReport> {
  const width = page.viewportSize()?.width ?? 1366;
  return page.evaluate(detectLayout, { vw: width });
}

/**
 * docs/17 §5.7: below 640px a dialog is a bottom sheet: the full width, on the bottom edge
 * (after its short rise, which reduced motion skips), never taller than the screen, and every
 * action in its footer on screen without scrolling.
 */
export async function expectBottomSheet(
  dialog: Locator,
  width: number,
  height: number,
): Promise<void> {
  await expect
    .poll(async () => {
      const box = await dialog.boundingBox();
      return box ? Math.round(box.y + box.height) : -1;
    })
    .toBe(height);
  const box = await dialog.boundingBox();
  expect(box).not.toBeNull();
  expect(Math.round(box!.x)).toBe(0);
  expect(Math.round(box!.width)).toBe(width);
  expect(box!.y).toBeGreaterThanOrEqual(0);
  const actions = dialog.locator(".dialog-footer button:visible");
  const count = await actions.count();
  expect(count, "the sheet keeps its actions in a footer").toBeGreaterThan(0);
  for (let i = 0; i < count; i += 1) {
    const action = await actions.nth(i).boundingBox();
    expect(action).not.toBeNull();
    expect(action!.y).toBeGreaterThanOrEqual(0);
    expect(action!.y + action!.height).toBeLessThanOrEqual(height + 0.5);
  }
}

/**
 * Primary controls on a touch screen (docs/17 §5.7): buttons (`.pressable`), text fields,
 * selects and tabs at least 44×44 CSS px under (pointer: coarse); checkboxes and radios count
 * by their label. Runs in the browser (self-contained for page.evaluate).
 */
export function smallTouchTargets(): string[] {
  const out: string[] = [];
  const SELECTOR =
    ".pressable, input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not(.sr-only), " +
    "select, textarea, [role=tab], label:has(> input:is([type=checkbox], [type=radio]))";
  for (const el of Array.from(document.querySelectorAll(SELECTOR))) {
    if (el.closest("[hidden], dialog:not([open]), .sr-only, [aria-hidden='true'], nextjs-portal"))
      continue;
    const s = getComputedStyle(el);
    if (s.display === "none" || s.visibility === "hidden") continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 1 && r.height <= 1) continue;
    if (r.height < 43.5 || r.width < 43.5) {
      const text = (el.textContent || el.getAttribute("aria-label") || "").trim().slice(0, 40);
      out.push(
        `${Math.round(r.width)}x${Math.round(r.height)} ${el.tagName.toLowerCase()} "${text}"`,
      );
    }
  }
  return out;
}
