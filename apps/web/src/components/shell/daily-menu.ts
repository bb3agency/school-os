import type { NavSection } from "@/components/ui/SidebarNav";

/** The pages a person opens every day, for the top of a long menu (FR-FIT-132). */
export interface DailyMenu {
  label: string;
  /** Pages of the menu, in the order they are shown. */
  hrefs: readonly string[];
}

/** A menu with at most this many entries is read at a glance: it stays as it is. */
export const SHORT_MENU = 20;
/** Fewer than this many daily pages would not be worth a group of their own. */
const MIN_DAILY = 3;

/**
 * The menu with the daily pages moved to a first group. Each page stays in the menu once; a group
 * left empty goes. The same `sections` come back when the menu is short or has no daily pages, so
 * the caller can tell whether its groups fold.
 */
export function dailyFirst(
  sections: readonly NavSection[],
  daily: DailyMenu | null,
): readonly NavSection[] {
  const items = sections.flatMap((section) => section.items);
  if (!daily || items.length <= SHORT_MENU) return sections;
  const picked = daily.hrefs.flatMap((href) => items.filter((item) => item.href === href));
  if (picked.length < MIN_DAILY) return sections;
  const moved = new Set(picked.map((item) => item.href));
  return [
    { id: "daily", label: daily.label, items: picked },
    ...sections
      .map((section) => ({
        ...section,
        items: section.items.filter((item) => !moved.has(item.href)),
      }))
      .filter((section) => section.items.length > 0),
  ];
}

/**
 * What each role opens every day, most used first (our judgement from how an Andhra Pradesh school
 * office works: the counter, the register, papers to hand out, then what waits). Pages a person
 * may not open are already out of their menu.
 */
const DAILY_PAGES: Readonly<Record<string, readonly string[]>> = {
  principal: [
    "/",
    "/students",
    "/completeness",
    "/change-requests",
    "/certificates",
    "/fees/approvals",
    "/notices",
    "/tasks",
    "/ask",
  ],
  owner: [
    "/",
    "/brief",
    "/fees/daily",
    "/fees/dues",
    "/change-requests",
    "/certificates",
    "/tasks",
    "/ask",
  ],
  office_admin: [
    "/",
    "/students",
    "/fees/collect",
    "/certificates",
    "/attendance",
    "/change-requests",
    "/circulars",
    "/tasks",
    "/messages",
    "/ask",
  ],
  office_staff: [
    "/",
    "/students",
    "/fees/collect",
    "/fees/receipts",
    "/certificates",
    "/change-requests",
    "/circulars",
    "/tasks",
    "/ask",
  ],
  accountant: [
    "/",
    "/fees/collect",
    "/fees/receipts",
    "/fees/dues",
    "/fees/daily",
    "/fees/cheques",
    "/fees/approvals",
    "/students",
  ],
  exam_coordinator: [
    "/",
    "/marks",
    "/completeness",
    "/exam-schedule",
    "/report-cards",
    "/students",
    "/findings/readiness",
    "/tasks",
  ],
  class_teacher: [
    "/",
    "/attendance",
    "/marks",
    "/students",
    "/report-cards",
    "/flags",
    "/messages",
    "/tasks",
    "/ask",
  ],
  teacher: ["/", "/marks", "/exam-schedule", "/tasks", "/circulars", "/ask"],
};

/** Most pages in the group: a person with two jobs gets both lists, not a second long menu. */
const MAX_DAILY = 11;

/**
 * The daily pages of a person, by their roles: a clerk who is also the accountant gets both lists,
 * each page once. A school's own roles have no list: the office's, as on the home page.
 */
export function dailyPagesFor(roles: readonly string[] | null | undefined): readonly string[] {
  if (!roles || roles.length === 0) return [];
  const lists = Object.keys(DAILY_PAGES)
    .filter((role) => roles.includes(role))
    .flatMap((role) => DAILY_PAGES[role] ?? []);
  const pages = lists.length > 0 ? lists : (DAILY_PAGES.office_staff ?? []);
  return [...new Set(pages)].slice(0, MAX_DAILY);
}
