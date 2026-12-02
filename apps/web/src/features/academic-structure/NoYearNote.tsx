"use client";

import { useTranslations } from "next-intl";
import { Alert } from "@/components/ui/Alert";

/**
 * A school without an academic year yet: screens that work on one year say so. Their year
 * query is never sent then, so without this they showed "Loading" for ever.
 */
export function NoYearNote() {
  const t = useTranslations("common");
  return (
    <Alert tone="info" title={t("noYearTitle")}>
      {t("noYearBody")}
    </Alert>
  );
}
