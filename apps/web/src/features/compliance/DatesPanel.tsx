"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { Pill } from "@/components/ui/Badge";
import { buttonClasses } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { Link } from "@/i18n/navigation";
import { toLoadable, useBffClient } from "@/lib/bff/query";
import { formatDate } from "@/lib/format";
import { COMPLIANCE_KEYS, DATES_PRINT, dateHref, fetchDates, type ComplianceDate } from "./data";

/** The date with how far it is, in the words the register uses. */
function When({ item }: { item: ComplianceDate }) {
  const t = useTranslations("compliance.dates");
  return (
    <span className="flex flex-col items-start gap-1">
      <span className="num font-semibold whitespace-nowrap text-ink">
        {formatDate(item.due_on)}
      </span>
      {item.state === "later" ? null : (
        <Pill
          variant={item.state === "overdue" ? "negative" : "progress"}
          icon={item.state === "overdue" ? "alert" : null}
        >
          {item.days_left < 0
            ? t("late", { days: -item.days_left })
            : t("left", { days: item.days_left })}
        </Pill>
      )}
    </span>
  );
}

/**
 * All dates in one list (FR-FIT-105): what lapses or falls due in the next year over the
 * certificates, safety checks and returns, policies, committees and portal windows, soonest first,
 * with an A4 print for the office wall. The same dates live on their own screens; this only reads
 * them.
 */
export function DatesPanel() {
  const t = useTranslations("compliance.dates");
  const tp = useTranslations("compliance.packs.make");
  const api = useBffClient("staff");
  const dates = useQuery({
    queryKey: COMPLIANCE_KEYS.dates,
    queryFn: () => fetchDates(api),
    retry: false,
  });
  const data = dates.data;
  const columns: ColumnV2<ComplianceDate>[] = [
    { key: "when", header: t("colWhen"), cell: (item) => <When item={item} /> },
    {
      key: "what",
      stack: "title",
      header: t("colWhat"),
      cell: (item) => {
        const href = dateHref(item);
        return (
          <span className="flex flex-col gap-0.5">
            {href ? (
              <Link
                href={href}
                className="font-semibold break-words text-primary underline-offset-4 hover:underline"
              >
                {item.title}
              </Link>
            ) : (
              <span className="font-semibold break-words text-ink">{item.title}</span>
            )}
            {item.detail ? <span className="text-sm break-words">{item.detail}</span> : null}
          </span>
        );
      },
    },
    {
      key: "source",
      header: t("colDo"),
      cell: (item) => <span className="text-sm">{t(`source.${item.source}`)}</span>,
    },
    {
      key: "owner",
      header: t("colOwner"),
      cell: (item) =>
        item.owner_name ? <span className="text-sm break-words">{item.owner_name}</span> : null,
    },
  ];
  const undated = data ? data.certificates_missing + data.checks_never : 0;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-ink-muted" role="status">
          {data
            ? t("summary", { overdue: data.overdue, soon: data.due_soon, days: data.due_soon_days })
            : null}
        </p>
        <a
          href={DATES_PRINT}
          target="_blank"
          rel="noopener noreferrer"
          className={buttonClasses("secondary", "md")}
        >
          <Icon name="file" className="size-4" />
          {t("print")}
          <span className="sr-only"> ({tp("newTab")})</span>
        </a>
      </div>
      <DataTableV2
        id="compliance-dates"
        stacked
        caption={t("caption")}
        captionHidden
        columns={columns}
        state={toLoadable({ ...dates, data: data?.items })}
        rowKey={(item) => item.key}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
        onRetry={() => void dates.refetch()}
      />
      {data && undated > 0 ? (
        <p className="text-sm text-ink-muted">
          {t("undated", { certificates: data.certificates_missing, checks: data.checks_never })}
        </p>
      ) : null}
    </div>
  );
}
