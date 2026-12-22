"use client";

import { useTranslations } from "next-intl";
import { MinimalShell } from "@/components/shell/MinimalShell";
import { buttonClasses } from "@/components/ui/button-classes";

/**
 * A page that failed while rendering in the browser. Without this boundary Next.js replaced
 * the whole document with its bare fallback: no `lang`, no title, no heading and nothing to
 * focus (NFR-A11Y-003, NFR-A11Y-004). This screen keeps the minimal shell (skip link, one h1),
 * says what to do, and offers "Try again" and the home page. No error detail is shown or
 * logged here (CLAUDE.md invariant 5).
 *
 * A page whose script did not arrive (the connection dropped, or a new release took the old file
 * away) needs a full load: drawing it again would fail the same way (FR-SHW-063). Plain button and
 * link: this screen comes with every page, so it stays light and depends on nothing else.
 */
export default function PageError({ error, reset }: { error: Error; reset: () => void }) {
  const t = useTranslations("errors");
  const tc = useTranslations("common");
  return (
    <MinimalShell>
      <div
        data-crash-screen
        className="mx-auto flex max-w-xl flex-col items-center gap-4 text-center"
      >
        <h1 className="text-2xl font-semibold text-ink">{t("crashTitle")}</h1>
        <p className="text-ink-muted">{t("crashBody")}</p>
        <div className="flex flex-wrap justify-center gap-3">
          <button
            type="button"
            className={buttonClasses()}
            onClick={() => (error.name === "ChunkLoadError" ? window.location.reload() : reset())}
          >
            {tc("retry")}
          </button>
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- a full load on purpose */}
          <a href="/" className={buttonClasses("secondary")}>
            {t("goHome")}
          </a>
        </div>
      </div>
    </MinimalShell>
  );
}
