import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { InfoTip } from "./InfoTip";

/**
 * Settings as a list of facts: what it is and what it does on the left, how it is set on the
 * right, a hairline between. After the owner's Calevate `settingRow` and `settingsLayout`.
 *
 * ```tsx
 * <SettingRows label={t("title")}>
 *   <SettingRow title={t("quiet")} details={t("quietHelp")}>{value} <Button …/></SettingRow>
 * </SettingRows>
 * ```
 *
 * A control in a row has its own name (`Toggle labelFirst` already has both sides and needs no
 * row). On a phone the right side drops under the text, always at the same place.
 */
export function SettingRows({
  label,
  children,
  className,
}: {
  /** Names the list. */
  label: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <ul aria-label={label} className={cn("divide-y divide-border", className)}>
      {children}
    </ul>
  );
}

export function SettingRow({
  title,
  details,
  info,
  children,
}: {
  title: ReactNode;
  /** One or two quiet lines under it. */
  details?: ReactNode;
  /** The longer why, behind an (i): `about` names it. */
  info?: { about: string; text: ReactNode };
  /** The value, badge or control. */
  children?: ReactNode;
}) {
  return (
    <li className="flex flex-col gap-3 py-4 first:pt-0 last:pb-0 sm:flex-row sm:items-start sm:justify-between sm:gap-6">
      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex items-start gap-1">
          <div className="min-w-0 font-semibold break-anywhere text-ink">{title}</div>
          {info ? <InfoTip about={info.about}>{info.text}</InfoTip> : null}
        </div>
        {details ? <div className="space-y-1 text-sm text-ink-muted">{details}</div> : null}
      </div>
      {children ? (
        <div className="flex max-w-full shrink-0 flex-wrap items-center gap-2 sm:max-w-[50%] sm:justify-end">
          {children}
        </div>
      ) : null}
    </li>
  );
}

export interface SettingsSection {
  /** Anchor in the address (`#fees`), so a section can be linked to. Stable and lowercase. */
  id: string;
  label: string;
  content: ReactNode;
}

/**
 * A long settings page with its contents beside it: plain links to each section from xl (1280px) up, so
 * nobody scrolls through eight cards to find one. Everything stays on one page (nothing is
 * hidden behind a tab, unsaved text in another card is never lost). Below that the sections simply
 * follow each other, and "Find in page" still works.
 */
export function SettingsLayout({
  label,
  sections,
}: {
  /** Names the contents ("On this page"). */
  label: string;
  sections: readonly SettingsSection[];
}) {
  return (
    <div className="xl:grid xl:grid-cols-[11rem_minmax(0,1fr)] xl:items-start xl:gap-6">
      <nav aria-label={label} data-print="hide" className="sticky top-20 max-xl:hidden">
        <ul className="space-y-0.5 border-s border-border">
          {sections.map((section) => (
            <li key={section.id}>
              <a
                href={`#${section.id}`}
                className="-ms-px flex min-h-8 items-center border-s-2 border-transparent py-1 ps-3 text-sm text-ink-muted hover:border-accent hover:text-ink"
              >
                {section.label}
              </a>
            </li>
          ))}
        </ul>
      </nav>
      <div className="min-w-0 space-y-5">
        {sections.map((section) => (
          <div key={section.id} id={section.id} className="scroll-mt-4">
            {section.content}
          </div>
        ))}
      </div>
    </div>
  );
}
