"use client";

import { useLocale, useTranslations } from "next-intl";
import { DateField } from "@/components/form/DateField";
import { Alert } from "@/components/ui/Alert";
import { PageHeader } from "@/components/ui/PageHeader";
import { todayInIndia } from "@/features/change-requests/dates";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { ready } from "@/lib/loadable";
import { UUID_PATTERN } from "@/lib/validation";
import { PK, useSchoolDirectory } from "./data";
import { FilterCard, activeFilters } from "./FilterCard";
import { AiQuotaAlerts } from "./AiQuotaAlerts";
import { PlanLimitAlerts, loadPlanLimitAlerts } from "./PlanLimitAlerts";
import { SchoolField } from "./SchoolField";
import { UsageTable } from "./UsageTable";

export interface UsageFilters {
  from?: string;
  to?: string;
  tenantId?: string;
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Every school's usage is one unpaged list: the API takes at most 31 days without a
 * school (422 `range_too_long`, audit 2026-11-08 AZ-03); one school up to 400 days. */
export const ALL_SCHOOLS_MAX_DAYS = 31;

const DAY_MS = 86_400_000;

/** True when an all-schools query (no school) would span more than 31 days. With no
 * `from` the API takes the last 31 days, so only an explicit `from` can be too early. */
export function usageRangeTooLong(
  query: { from?: string; to?: string; tenant_id?: string },
  today: string,
): boolean {
  if (query.tenant_id || !query.from) return false;
  const end = Date.parse(`${query.to ?? today}T00:00:00Z`);
  const start = Date.parse(`${query.from}T00:00:00Z`);
  return (end - start) / DAY_MS + 1 > ALL_SCHOOLS_MAX_DAYS;
}

/** FR-PLT-020..021 (docs/16 §5.10): daily aggregates per school. */
export function UsageScreen({ filters = {} }: { filters?: UsageFilters }) {
  const t = useTranslations("platform.usage");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  const { nameOf, schools } = useSchoolDirectory();
  const query = {
    ...(filters.from && ISO_DATE.test(filters.from) ? { from: filters.from } : {}),
    ...(filters.to && ISO_DATE.test(filters.to) ? { to: filters.to } : {}),
    ...(filters.tenantId && UUID_PATTERN.test(filters.tenantId)
      ? { tenant_id: filters.tenantId }
      : {}),
  };
  const tooLong = usageRangeTooLong(query, todayInIndia());
  const usage = useApiQuery(
    [...PK.usage, "list", query],
    () => unwrap(api.GET("/api/v1/platform/usage", { params: { query } })),
    { enabled: !tooLong },
  );
  // ADR-0038 follow-up (docs/16 §19 Q16): schools at 80 % or 100 % of their included answers.
  const quotaAlerts = useApiQuery([...PK.usage, "ai-quota-alerts"], () =>
    unwrap(api.GET("/api/v1/platform/usage/ai-quota-alerts")),
  );
  // D57 (docs/16 §5.10): this billing period's plan-limit crossings per school.
  const locale = useLocale();
  const limitAlerts = useApiQuery([...PK.usage, "limit-alerts"], () => loadPlanLimitAlerts(locale));
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
      />
      <PlanLimitAlerts alerts={limitAlerts} schoolName={nameOf} />
      <AiQuotaAlerts alerts={quotaAlerts} schoolName={nameOf} />
      {tooLong ? (
        <Alert tone="warning" title={t("rangeTooLongTitle")}>
          <p>{t("rangeTooLongBody", { days: ALL_SCHOOLS_MAX_DAYS })}</p>
        </Alert>
      ) : null}
      <UsageTable
        toolbar={
          <FilterCard
            bare
            clearHref={
              filters.from || filters.to || filters.tenantId ? "/platform/usage" : undefined
            }
            path="/platform/usage"
            active={activeFilters([
              {
                param: "from",
                raw: filters.from ?? "",
                label: t("from"),
                value: filters.from ?? "",
              },
              { param: "to", raw: filters.to ?? "", label: t("to"), value: filters.to ?? "" },
              {
                param: "school",
                raw: filters.tenantId ?? "",
                label: t("colSchool"),
                value: nameOf(filters.tenantId),
              },
            ])}
          >
            <DateField
              name="from"
              label={t("from")}
              defaultValue={filters.from ?? ""}
              className="w-44"
            />
            <DateField name="to" label={t("to")} defaultValue={filters.to ?? ""} className="w-44" />
            <SchoolField
              name="school"
              label={t("colSchool")}
              placeholder={tc("all")}
              defaultValue={filters.tenantId ?? ""}
              schools={schools}
              className="w-72"
            />
          </FilterCard>
        }
        usage={tooLong ? ready([]) : usage}
        caption={t("title")}
        schoolName={nameOf}
      />
    </div>
  );
}
