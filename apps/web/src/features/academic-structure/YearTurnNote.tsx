"use client";

import type { AcademicYear } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { Alert } from "@/components/ui/Alert";
import { ButtonLink } from "@/components/ui/Button";
import { todayInIndia } from "@/features/change-requests/dates";
import { useStructureLists } from "./data";

/** The year that has begun while an earlier one is still the current year, if any. */
export function yearThatHasBegun(
  years: readonly AcademicYear[],
  today: string,
): { current: AcademicYear; next: AcademicYear } | null {
  const current = years.find((year) => year.is_current);
  if (!current) return null;
  const next = years
    .filter((y) => !y.archived_at && y.starts_on > current.starts_on && y.starts_on <= today)
    .sort((a, b) => b.starts_on.localeCompare(a.starts_on))[0];
  return next ? { current, next } : null;
}

/**
 * On the home of whoever sets the school up: the new year has begun and nobody made it the
 * current one (FR-YEAR-011). Until then nobody can take attendance, and every list is last
 * year's; the teachers only see that a date is refused.
 */
export function YearTurnNote() {
  const t = useTranslations("academicStructure.yearTurn");
  const { years } = useStructureLists();
  const turn = years.status === "ready" ? yearThatHasBegun(years.data, todayInIndia()) : null;
  if (!turn) return null;
  return (
    <Alert tone="warning" title={t("title", { next: turn.next.label })}>
      <p>{t("body", { current: turn.current.label, next: turn.next.label })}</p>
      <ButtonLink href="/settings/structure" variant="secondary" className="mt-3">
        {t("link")}
      </ButtonLink>
    </Alert>
  );
}
