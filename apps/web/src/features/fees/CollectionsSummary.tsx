"use client";

import { useLocale, useTranslations } from "next-intl";
import { BarChart } from "@/components/charts/BarChart";
import { changeSince } from "@/components/charts/core";
import { MetricRow } from "@/components/ui/MetricRow";
import type { Locale } from "@/i18n/routing";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatCount, formatDate, formatInr, formatMonth } from "@/lib/format";
import { collectionBuckets, earlierPeriod } from "./collection-days";
import { toPaise } from "./data";
import { Amount } from "./parts";
import { PERIOD_KEYS, type CollectionRegister } from "./period";

/**
 * The period's totals, the net with its change since the earlier period (FR-UI-024). The
 * earlier period is asked for only after the report itself, and without it there is simply no
 * change to show.
 */
export function CollectionTotals({
  report,
  from,
  to,
}: {
  report: CollectionRegister;
  from: string;
  to: string;
}) {
  const t = useTranslations("fees.periodReports");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const earlier = earlierPeriod(from, to);
  const before = useApiQuery(
    PERIOD_KEYS.collections(earlier?.from ?? "", earlier?.to ?? ""),
    () =>
      unwrap(
        api.GET("/api/v1/fees/reports/collections", {
          params: { query: { from: earlier?.from ?? null, to: earlier?.to ?? null } },
        }),
      ),
    { enabled: earlier !== null },
  );
  const change =
    earlier && before.status === "ready"
      ? changeSince(toPaise(report.net_total), toPaise(before.data.net_total))
      : null;
  return (
    <MetricRow
      label={t("totalsLabel")}
      unavailableLabel={tc("notAvailable")}
      items={[
        {
          id: "gross",
          label: t("gross"),
          value: formatInr(report.receipts_total, locale),
          hint: t("receiptsCount", { count: report.receipts_count }),
        },
        {
          id: "cancelled",
          label: t("cancelled"),
          value: formatInr(report.cancelled_total, locale),
        },
        { id: "refunded", label: t("refunded"), value: formatInr(report.refunded_total, locale) },
        {
          id: "net",
          label: t("net"),
          value: formatInr(report.net_total, locale),
          change:
            change && earlier
              ? {
                  direction: change.direction,
                  text: t("netChange", {
                    direction: change.direction,
                    percent: change.percent,
                    from: formatDate(earlier.from) ?? earlier.from,
                    to: formatDate(earlier.to) ?? earlier.to,
                  }),
                }
              : null,
        },
      ]}
    />
  );
}

/** Net collected each day (each month for a long period), above the table of the days. */
export function CollectionsByDay({
  report,
  from,
  to,
}: {
  report: CollectionRegister;
  from: string;
  to: string;
}) {
  const t = useTranslations("fees.periodReports");
  const locale = useLocale() as Locale;
  const { by, buckets } = collectionBuckets(report.by_day, from, to);
  const nameOf = (id: string) =>
    by === "month" ? formatMonth(id, locale) : (formatDate(id) ?? id);
  const short = (id: string) =>
    new Intl.DateTimeFormat(locale === "te" ? "te-IN" : "en-IN", {
      month: "short",
      ...(by === "day" ? { day: "numeric" as const } : {}),
      numberingSystem: "latn",
      timeZone: "UTC",
    }).format(new Date(by === "day" ? `${id}T00:00:00Z` : `${id}-01T00:00:00Z`));
  const top = buckets.reduce<(typeof buckets)[number] | null>(
    (best, one) => (one.paise > (best?.paise ?? 0) ? one : best),
    null,
  );
  const quiet = buckets.filter((one) => one.paise === 0).length;
  return (
    <BarChart
      title={t("byDay")}
      titleHidden
      summary={
        top
          ? t("byDaySummary", {
              by,
              when: nameOf(top.id),
              amount: formatInr(top.amount, locale) ?? top.amount,
              quiet,
              total: buckets.length,
            })
          : t("byDayNothing")
      }
      pointHeader={t("columns.date")}
      points={buckets.map((one) => ({ id: one.id, label: short(one.id), name: nameOf(one.id) }))}
      series={[
        {
          id: "net",
          label: t("net"),
          values: buckets.map((one) => one.paise / 100),
          texts: buckets.map((one) => formatInr(one.amount, locale) ?? one.amount),
        },
      ]}
      // The days with their receipts stay in view, as accountants copy them.
      tableOpen
      table={{
        columns: [t("columns.date"), t("columns.receipts"), t("columns.netInr")],
        rows: report.by_day.map((day) => ({
          id: day.date,
          cells: [
            formatDate(day.date) ?? day.date,
            formatCount(day.receipts, locale),
            <Amount key="net" value={day.net} />,
          ],
        })),
      }}
      empty={t("none")}
    />
  );
}
