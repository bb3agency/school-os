"use client";

import { useTranslations } from "next-intl";
import { useId, type ReactNode } from "react";
import { Link, usePathname } from "@/i18n/navigation";
import { cn } from "@/lib/cn";
import { Icon, type IconName } from "./Icon";
import { LinkPending } from "./LinkPending";
import { useMenuFolds } from "./menu-folds";

export interface NavItem {
  href: string;
  label: string;
  /** Match only this exact path (for section roots such as "/" or "/platform"). */
  exact?: boolean;
  /** A sub-entry of the item above it (shown indented). */
  nested?: boolean;
  /**
   * Also the current page for paths matching this regular expression (source text, so the
   * item stays serialisable from server components), e.g. a year's promotion screen.
   */
  activePattern?: string;
  /** Other words people type for the page in "Search or jump to". */
  words?: string;
  /** Leading icon (name from `Icon`, serialisable); the compact sidebar shows only this. */
  icon?: IconName;
  /**
   * A nested sub-list under the item with its own links and actions (e.g. Ask the school's
   * "New chat" and recent chats). A client component element; hidden in the compact sidebar.
   */
  sub?: ReactNode;
  /**
   * Paths whose current page is marked inside `sub` (source text of a regular expression):
   * there the item itself is not the current page, so exactly one link is.
   */
  subActivePattern?: string;
}

/** A titled group of items in the sidebar ("RECORDS", "CHECKS"). */
export interface NavSection {
  id: string;
  label: string;
  items: readonly NavItem[];
}

export type SidebarTheme = "school" | "platform";

/** How well `item` matches `pathname`: -1 not at all; longer prefixes and patterns win. */
function matchScore(pathname: string, item: NavItem): number {
  if (item.subActivePattern && new RegExp(item.subActivePattern).test(pathname)) return -1;
  if (item.activePattern && new RegExp(item.activePattern).test(pathname)) {
    return Number.MAX_SAFE_INTEGER;
  }
  if (item.exact) return pathname === item.href ? item.href.length : -1;
  return pathname === item.href || pathname.startsWith(`${item.href}/`) ? item.href.length : -1;
}

/**
 * The one item that is the current page: the most specific match, so a sub-entry such as
 * "Promotions" under "School structure" is marked alone, never together with its parent.
 */
export function activeHref(pathname: string, items: readonly NavItem[]): string | null {
  let best: NavItem | null = null;
  let bestScore = -1;
  for (const item of items) {
    const score = matchScore(pathname, item);
    if (score > bestScore) {
      best = item;
      bestScore = score;
    }
  }
  return best?.href ?? null;
}

/**
 * Item colours per theme (docs/17 §7): school on white, platform on the dark violet chrome.
 * The current page gets a tinted row, semibold text and a 2px accent bar at its start edge,
 * so it never depends on colour alone.
 */
const themes: Record<SidebarTheme, { link: string; active: string; bar: string; heading: string }> =
  {
    school: {
      link: "text-ink-muted hover:bg-surface-sunken hover:text-ink",
      active: "bg-accent-soft font-semibold text-ink",
      bar: "bg-accent",
      heading: "text-ink-subtle",
    },
    platform: {
      link: "text-platform-muted hover:bg-platform-hover hover:text-platform-ink",
      active: "bg-platform-hover font-semibold text-platform-ink",
      bar: "bg-platform-accent",
      heading: "text-platform-muted",
    },
  };

function ItemList({
  items,
  current,
  theme,
  labelledBy,
}: {
  items: readonly NavItem[];
  current: string | null;
  theme: SidebarTheme;
  labelledBy?: string;
}) {
  const styles = themes[theme];
  return (
    <ul className="space-y-px" aria-labelledby={labelledBy}>
      {items.map((item) => {
        const active = item.href === current;
        // Sub-entries without their own icon show a "corner" arrow, so the compact sidebar
        // still has something to point at.
        const icon: IconName | null = item.icon ?? (item.nested ? "cornerDownRight" : null);
        return (
          <li key={item.href} className={item.nested ? "ms-4 collapsed:ms-0" : undefined}>
            <Link
              href={item.href}
              aria-current={active ? "page" : undefined}
              data-tooltip={item.label}
              className={cn(
                // 40px rows (touch targets well over 24px, WCAG 2.5.8); labels wrap, never clip.
                "relative flex min-h-8 items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm transition-colors pointer-coarse:min-h-11",
                "collapsed:justify-center collapsed:px-0",
                active ? styles.active : styles.link,
              )}
            >
              {active ? (
                <span
                  aria-hidden="true"
                  className={cn(
                    "absolute inset-y-1.5 start-0 w-0.5 rounded-full",
                    "collapsed:inset-y-2",
                    styles.bar,
                  )}
                />
              ) : (
                // The bar it will have once the page is here.
                <LinkPending
                  className={cn("absolute inset-y-1.5 start-0 w-0.5 rounded-full", styles.bar)}
                />
              )}
              {icon ? <Icon name={icon} className={item.nested ? "size-4" : "size-4.5"} /> : null}
              <span className="min-w-0 flex-1 break-words collapsed:sr-only">{item.label}</span>
            </Link>
            {item.sub ? <div className="collapsed:hidden">{item.sub}</div> : null}
          </li>
        );
      })}
    </ul>
  );
}

/**
 * A group of a long menu: its heading is a button that opens and closes it. In the compact
 * sidebar the button is an arrow with the group's name as its tooltip.
 */
function FoldHeading({
  id,
  listId,
  label,
  open,
  theme,
  onToggle,
}: {
  id: string;
  listId: string;
  label: string;
  open: boolean;
  theme: SidebarTheme;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-controls={open ? listId : undefined}
      data-tooltip={label}
      onClick={onToggle}
      className={cn(
        "eyebrow flex min-h-8 w-full items-center gap-2 rounded-md px-2.5 text-start transition-colors pointer-coarse:min-h-11",
        "collapsed:justify-center collapsed:px-0",
        themes[theme].link,
      )}
    >
      <span id={id} className="min-w-0 flex-1 break-words collapsed:sr-only">
        {label}
      </span>
      <Icon
        name="chevronDown"
        className={cn("size-4 shrink-0 transition-transform", open ? "" : "-rotate-90")}
      />
    </button>
  );
}

/**
 * The sidebar's navigation. The current page is marked with aria-current="page" and an
 * accent bar. Pass `items` for a flat list, or `sections` for grouped lists with small
 * headings (each group is a list named by its heading). Exactly one item is current either
 * way. In the compact sidebar (`collapsed:` variant) only the icons show; the labels stay
 * in the DOM as the links' accessible names, and headings become thin dividers.
 *
 * `foldable` (a menu of many groups, FR-FIT-132): every group but the first opens and closes; the
 * one with the current page starts open. "Show the whole menu" at the end opens them all and is
 * remembered on this computer.
 */
export function SidebarNav({
  label,
  items = [],
  sections,
  foldable = false,
  theme = "school",
  className,
  id,
}: {
  label: string;
  items?: readonly NavItem[];
  sections?: readonly NavSection[];
  foldable?: boolean;
  theme?: SidebarTheme;
  className?: string;
  id?: string;
}) {
  const pathname = usePathname() ?? "";
  const baseId = useId();
  const all = sections ? sections.flatMap((section) => section.items) : items;
  const current = activeHref(pathname, all);
  const t = useTranslations("ui.menu");
  const folds = useMenuFolds();
  return (
    <nav aria-label={label} id={id} data-print="hide" className={className}>
      {sections ? (
        <div className="space-y-4 collapsed:space-y-2">
          {sections.map((section, index) => {
            const headingId = `${baseId}-${section.id}`;
            const listId = `${baseId}-${section.id}-list`;
            const folding = foldable && index > 0;
            const open =
              !folding ||
              folds.isOpen(
                section.id,
                section.items.some((item) => item.href === current),
              );
            return (
              <div
                key={section.id}
                className={cn(
                  // Closed groups stand close together: one line each.
                  foldable && index > 1 && "-mt-3 collapsed:mt-0",
                  index > 0 &&
                    "collapsed:border-t collapsed:pt-2 " +
                      (theme === "platform"
                        ? "collapsed:border-platform-hover"
                        : "collapsed:border-border"),
                )}
              >
                {folding ? (
                  <FoldHeading
                    id={headingId}
                    listId={listId}
                    label={section.label}
                    open={open}
                    theme={theme}
                    onToggle={() => folds.set(section.id, !open)}
                  />
                ) : (
                  <p
                    id={headingId}
                    className={cn("eyebrow mb-1 px-2.5 collapsed:sr-only", themes[theme].heading)}
                  >
                    {section.label}
                  </p>
                )}
                {open ? (
                  <div id={listId}>
                    <ItemList
                      items={section.items}
                      current={current}
                      theme={theme}
                      labelledBy={headingId}
                    />
                  </div>
                ) : null}
              </div>
            );
          })}
          {foldable ? (
            <button
              type="button"
              onClick={folds.toggleWhole}
              className={cn(
                "min-h-8 w-full rounded-md px-2.5 text-start text-sm pointer-coarse:min-h-11 collapsed:hidden",
                themes[theme].link,
              )}
            >
              {folds.whole ? t("fold") : t("whole")}
            </button>
          ) : null}
        </div>
      ) : (
        <ItemList items={items} current={current} theme={theme} />
      )}
      {/* While more of the menu is below, its last visible row fades into the edge. */}
      <span aria-hidden="true" className="menu-edge" />
    </nav>
  );
}
