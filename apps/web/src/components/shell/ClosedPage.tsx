"use client";

import { useTranslations } from "next-intl";
import { ButtonLink } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";

/**
 * What a page shows to somebody whose role does not include it (FR-SHW-001): said once, in plain
 * words, instead of an empty list with "We couldn't load this information" in every card.
 */
export function ClosedPage({ homeHref }: { homeHref: string }) {
  const t = useTranslations("shell.closed");
  return (
    <div className="space-y-5">
      <PageHeader title={t("title")} description={t("body")} />
      <ButtonLink href={homeHref} variant="secondary">
        {t("home")}
      </ButtonLink>
    </div>
  );
}
