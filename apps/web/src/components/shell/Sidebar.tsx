"use client";

import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { SidebarNav, type NavSection, type SidebarTheme } from "@/components/ui/SidebarNav";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/cn";
import { Wordmark } from "./Brand";
import { sidebarThemes } from "./sidebar-theme";

export interface SidebarProps {
  /** "inline": the wide-screen sidebar (may be compact); "drawer": inside the menu dialog. */
  mode: "inline" | "drawer";
  theme: SidebarTheme;
  homeHref: string;
  /** Accessible name of the navigation ("Main", "Platform"). */
  navLabel: string;
  sections: readonly NavSection[];
  /** A long menu: its groups open and close (FR-FIT-132). */
  foldable?: boolean;
  /** Under the wordmark: the school and "Switch school", or the platform badge. */
  context?: ReactNode;
  /** Bottom of the sidebar: who is signed in and "Lock now" / "Sign out". */
  account?: ReactNode;
  /** Header button: the collapse toggle (inline) or the close button (drawer). */
  control: ReactNode;
}

/**
 * The one sidebar (docs/17 §5.2), top to bottom: brand, school (or platform) context, the
 * grouped navigation (scrolls on its own when it is taller than the screen) and the signed-in
 * account. AppShell renders it beside the page from lg and in the menu drawer below lg.
 * In the drawer the wordmark is plain text, so the close button is the first focus stop.
 */
export function Sidebar({
  mode,
  theme,
  homeHref,
  navLabel,
  sections,
  foldable = false,
  context,
  account,
  control,
}: SidebarProps) {
  const t = useTranslations("common");
  const styles = sidebarThemes[theme];
  const wordmark = <Wordmark tone={theme} textClassName="collapsed:sr-only" />;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-1 px-2 pt-3 pb-2 collapsed:flex-col collapsed:gap-2">
        {mode === "inline" ? (
          <Link
            href={homeHref}
            data-tooltip={t("appName")}
            className={cn(
              "flex min-h-9 min-w-0 flex-1 items-center rounded-md px-2 py-1 transition-colors",
              "collapsed:flex-none collapsed:px-1",
              styles.brand,
            )}
          >
            {wordmark}
          </Link>
        ) : (
          <p className="flex min-w-0 flex-1 items-center px-2 py-1">{wordmark}</p>
        )}
        {control}
      </div>
      {context ? <div className="px-2 pb-2">{context}</div> : null}
      <SidebarNav
        label={navLabel}
        sections={sections}
        foldable={foldable}
        theme={theme}
        className={cn(
          "scrollbar-quiet min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 pt-1",
          // Compact rail (56px): the scrollbar's room is kept on both sides, so the icons and
          // the active highlight stay centred whether or not the menu scrolls.
          "collapsed:px-0 collapsed:[scrollbar-gutter:stable_both-edges]",
          // The menu scrolls on its own; its edge shows where the account area starts.
          account ? cn("border-b", styles.divider) : undefined,
        )}
      />
      {account ? <div className="p-2">{account}</div> : null}
    </div>
  );
}
