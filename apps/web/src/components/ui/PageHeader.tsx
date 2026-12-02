import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/cn";
import { Eyebrow } from "./Eyebrow";
import { Icon } from "./Icon";
import { StickyHeader } from "./StickyHeader";

export interface Crumb {
  label: ReactNode;
  /** Omit for the current page (the last crumb). */
  href?: string;
}

/**
 * Trail of links to the pages above this one ("Home › Students › Sample student A").
 * The last crumb is the current page (`aria-current="page"`, not a link).
 */
export function Breadcrumb({ items, label }: { items: readonly Crumb[]; label?: string }) {
  const t = useTranslations("common");
  return (
    <nav aria-label={label ?? t("breadcrumb")} data-print="hide">
      <ol className="flex flex-wrap items-center gap-1 text-sm text-ink-muted">
        {items.map((item, index) => {
          const last = index === items.length - 1;
          return (
            <li key={index} className="inline-flex min-w-0 items-center gap-1 break-anywhere">
              {item.href && !last ? (
                // WCAG 2.5.8: at least 24×24 (44px tall on touch), in Telugu too; a long
                // label wraps inside the link instead of squeezing it.
                <Link
                  href={item.href}
                  className="inline-flex min-h-6 min-w-6 items-center rounded-sm underline-offset-4 hover:text-ink hover:underline pointer-coarse:min-h-11"
                >
                  {item.label}
                </Link>
              ) : (
                <span aria-current={last ? "page" : undefined} className={last ? "text-ink" : ""}>
                  {item.label}
                </span>
              )}
              {last ? null : <Icon name="chevronRight" className="size-3.5 text-ink-muted" />}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/**
 * Top of every page (docs/17 v1.0): a plain header row on the canvas, no card: the page's one
 * `<h1>` (24px semibold), a badge, a one-line description and the actions on the right (one
 * primary, the rest secondary or in a menu). Inside the console the top bar already shows
 * where the page sits (section and page), so a two-crumb trail ("Home › This page") is not
 * repeated here; a deeper trail (a record under its list) still shows above the title.
 * `plain` is kept for older callers; every header is plain now.
 *
 * `sticky` (record pages: a student, a staff member, an enquiry, a fee account, a certificate,
 * an import, a platform school): from md up the title row, badge, key facts (`description`)
 * and actions stay in view under the top bar while the record scrolls; the breadcrumb above it
 * scrolls away (`StickyHeader`, docs/17 §5).
 */
export function PageHeader({
  title,
  description,
  actions,
  badge,
  breadcrumb,
  eyebrow,
  sticky = false,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  badge?: ReactNode;
  breadcrumb?: readonly Crumb[];
  /** Mono uppercase label above the title. */
  eyebrow?: ReactNode;
  /** No card: for pages outside the shell (sign-in picker) or inside another card. */
  plain?: boolean;
  /** Record pages: keep the header in view while the page scrolls (md and up, not in print). */
  sticky?: boolean;
  className?: string;
}) {
  const trail = breadcrumb && breadcrumb.length > 2 ? <Breadcrumb items={breadcrumb} /> : null;
  const layout = "flex flex-wrap items-start justify-between gap-x-4 gap-y-3";
  const body = (
    <>
      {/* Title block takes the row; actions sit on its right when they fit, else below. */}
      <div className="min-w-0 max-w-3xl flex-[1_1_18rem] space-y-1.5">
        {sticky ? null : trail}
        {eyebrow ? <Eyebrow>{eyebrow}</Eyebrow> : null}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="min-w-0 text-xl font-semibold text-balance break-anywhere text-ink sm:text-2xl">
            {title}
          </h1>
          {badge}
        </div>
        {description ? (
          <div className="text-sm text-pretty text-ink-muted sm:text-base">{description}</div>
        ) : null}
      </div>
      {actions ? (
        <div className="flex max-w-full min-w-0 flex-wrap items-center gap-2" data-print="hide">
          {actions}
        </div>
      ) : null}
    </>
  );
  if (sticky) {
    // The trail scrolls away; the header row keeps the same total spacing as a plain header
    // (pt-2 + 1rem/1.5rem below), split into padding inside the bar and margin under it.
    return (
      <>
        {trail ? (
          <div className="mb-0 pt-2 print:p-0" data-print="hide">
            {trail}
          </div>
        ) : null}
        <StickyHeader className={cn(layout, "pt-2 pb-3 mb-1 md:mb-3 print:p-0", className)}>
          {body}
        </StickyHeader>
      </>
    );
  }
  return (
    <header className={cn(layout, "mb-4 md:mb-6", "pt-2 print:p-0", className)}>{body}</header>
  );
}
