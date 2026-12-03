"use client";

import { useTranslations } from "next-intl";
import { useMemo } from "react";
import { useShellPages } from "@/components/shell/shell-pages";
import { Icon } from "@/components/ui/Icon";
import { Link } from "@/i18n/navigation";
import { pagesForQuestion } from "./where-to-look";

/** Ask itself is where the person is. */
const NOT_HERE = /^\/ask(\/|$)|^\/$/;

/**
 * Under an answer that found nothing (FR-FIT-134): the screens where a school keeps what the
 * question is about, of those this person may open. "Not found" alone sent people back to the menu.
 */
export function WhereToLook({ question }: { question: string }) {
  const t = useTranslations("ask.notFound");
  const pages = useShellPages();
  const found = useMemo(
    () =>
      pagesForQuestion(
        pages.filter((page) => !NOT_HERE.test(page.href)),
        question,
      ),
    [pages, question],
  );
  if (found.length === 0) return null;
  return (
    <section aria-label={t("look")} className="space-y-1.5 text-sm">
      <p className="text-ink-muted">{t("look")}</p>
      <ul className="flex flex-wrap gap-2">
        {found.map((page) => (
          <li key={page.href}>
            <Link
              href={page.href}
              className="inline-flex min-h-9 items-center gap-2 rounded-full border border-border bg-surface px-3 font-semibold text-ink hover:bg-surface-hover pointer-coarse:min-h-11"
            >
              {page.icon ? <Icon name={page.icon} className="size-4 text-ink-muted" /> : null}
              {page.label}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
