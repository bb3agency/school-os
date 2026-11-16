"use client";

import { useTranslations } from "next-intl";
import { MinimalShell } from "@/components/shell/MinimalShell";
import { Button, ButtonLink } from "@/components/ui/Button";

/**
 * A page that failed while rendering in the browser. Without this boundary Next.js replaced
 * the whole document with its bare fallback: no `lang`, no title, no heading and nothing to
 * focus (NFR-A11Y-003, NFR-A11Y-004). This screen keeps the minimal shell (skip link, one h1),
 * says what to do, and offers "Try again" and the home page. No error detail is shown or
 * logged here (CLAUDE.md invariant 5).
 */
export default function PageError({ reset }: { error: Error; reset: () => void }) {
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
          <Button onClick={() => reset()}>{tc("retry")}</Button>
          <ButtonLink href="/" variant="secondary">
            {t("goHome")}
          </ButtonLink>
        </div>
      </div>
    </MinimalShell>
  );
}
