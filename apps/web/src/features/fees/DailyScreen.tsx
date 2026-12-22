"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { BarList } from "@/components/charts/BarList";
import { DateField } from "@/components/form/DateField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { Menu, type MenuEntry } from "@/components/ui/Menu";
import { MetricRow } from "@/components/ui/MetricRow";
import { Milestone } from "@/components/ui/Milestone";
import { PageHeader } from "@/components/ui/PageHeader";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { addDays } from "@/lib/days";
import { useJustDone } from "@/lib/use-feel";
import { formatCount, formatDate, formatInr } from "@/lib/format";
import { CashCounted, cashCountOf, CashCountFields, HANDED_TO } from "./CashCount";
import {
  FINANCE_READ,
  KEYS,
  MANAGE,
  REPORT,
  toPaise,
  useFeeStatus,
  type DailyReport,
} from "./data";
import { Amount, FeesGate, ModeText, NoAccess, PrintLink, ReceiptStatusPill } from "./parts";
import { useCsvDownload } from "./report-parts";

/** The day is closed: quiet when the page opens on it, a calm moment when it was closed just now. */
function DayClosed({ report }: { report: DailyReport }) {
  const t = useTranslations("fees.daily");
  const locale = useLocale() as Locale;
  const closed = report.closed;
  const justClosed = useJustDone(`fees-day:${report.date}`, Boolean(closed));
  if (!closed) return null;
  const body = t("closedBody", {
    name: closed.closed_by_name ?? "—",
    count: closed.receipt_count,
  });
  const drawer = <CashCounted closed={closed} />;
  return justClosed ? (
    <Milestone celebrate title={t("closedTitle")}>
      <p className="num text-base font-semibold">{formatInr(report.net_total, locale)}</p>
      <p>{body}</p>
      {drawer}
    </Milestone>
  ) : (
    <Alert tone="info" title={t("closedTitle")}>
      <p>{body}</p>
      {drawer}
    </Alert>
  );
}

type DailyReceipt = DailyReport["receipts"][number];

/**
 * Daily collection report (FR-FEE-018) and day close (FR-FEE-019): totals by mode and by
 * collector, cancellations and refunds of the day, cash and cheques to hand over; A4 print, the
 * day book CSV (step-up) and "Close day" with the totals in the confirmation.
 */
export function DailyScreen() {
  const t = useTranslations("fees.daily");
  const tn = useTranslations("school.nav");
  const tc = useTranslations("common");
  const tu = useTranslations("ui");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = can(FINANCE_READ);
  const status = useFeeStatus(me !== undefined && allowed);
  const [date, setDate] = useState("");
  const day = date || (status.status === "ready" ? status.data.today : "");
  const api = useBffClient("staff");
  const report = useApiQuery(
    KEYS.daily(day),
    () => unwrap(api.GET("/api/v1/fees/reports/daily", { params: { query: { date: day } } })),
    { enabled: me !== undefined && allowed && day !== "" },
  );
  const current = report.status === "ready" ? report.data : null;
  const queryClient = useQueryClient();
  const csv = useCsvDownload(async () => {
    const reportDate = current?.date ?? day;
    return {
      name: `day-book-${reportDate}.csv`,
      text: await unwrap(
        api.GET("/api/v1/fees/reports/daily.csv", {
          params: { query: { date: reportDate } },
          parseAs: "text",
        }),
      ),
    };
  });
  const receiptColumns = useMemo<ColumnV2<DailyReceipt>[]>(
    () => [
      {
        key: "number",
        name: t("columns.number"),
        header: t("columns.number"),
        hideable: false,
        cell: (x) => (
          <Link
            href={`/fees/receipts/${x.id}`}
            className="num font-mono whitespace-nowrap text-primary underline underline-offset-4"
          >
            {x.receipt_number}
          </Link>
        ),
      },
      {
        key: "student",
        name: t("columns.student"),
        header: t("columns.student"),
        cell: (x) => (
          <>
            {x.student_name} <span className="text-xs text-ink-muted">{x.class_section}</span>
          </>
        ),
      },
      {
        key: "mode",
        name: t("columns.mode"),
        header: t("columns.mode"),
        cell: (x) => <ModeText mode={x.mode} />,
      },
      {
        key: "status",
        name: t("columns.status"),
        header: t("columns.status"),
        cell: (x) => <ReceiptStatusPill status={x.status} />,
      },
      {
        key: "amount",
        name: t("columns.amount"),
        header: t("columns.amountInr"),
        numeric: true,
        stack: "aside",
        cell: (x) => <Amount value={x.amount} />,
      },
    ],
    [t],
  );

  const moreEntries: MenuEntry[] =
    current && can(REPORT)
      ? [
          {
            id: "csv",
            label: csv.pending ? tc("working") : t("csv"),
            icon: "file",
            disabled: csv.pending,
            onSelect: csv.run,
          },
        ]
      : [];
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
      actions={
        current ? (
          <>
            {can(MANAGE) && !current.closed ? (
              <ActionDialog
                triggerLabel={t("close")}
                triggerVariant="primary"
                title={t("closeTitle", { date: formatDate(current.date) ?? "" })}
                description={t("closeBody")}
                confirmLabel={t("close")}
                consequence={t("closeConsequence", {
                  count: current.receipts.length,
                  net: formatInr(current.net_total, locale) ?? "",
                })}
                // XF-02: the totals in the confirmation are what is closed, so the report is
                // read again when it opens (receipts taken at the counter since the page loaded).
                onOpenChange={(open) => {
                  if (open) void queryClient.invalidateQueries({ queryKey: KEYS.daily(day) });
                }}
                schema={(z) =>
                  z.object({
                    handed_to: z.enum(["", ...HANDED_TO]).default(""),
                    note: z.string().trim().max(200, { error: "tooLong" }).default(""),
                    cash_count: z
                      .object({ notes: z.record(z.string(), z.number()), coins: z.string() })
                      .nullable(),
                  })
                }
                extra={(form) => ({ cash_count: cashCountOf(new FormData(form)) })}
                invalidate={[KEYS.all]}
                errorNamespace="fees"
                submit={(input) =>
                  unwrap(
                    api.POST("/api/v1/fees/day-closes", {
                      body: {
                        date: current.date,
                        cash_count: input.cash_count,
                        handed_to: input.handed_to || null,
                        note: input.note || null,
                      },
                    }),
                  )
                }
              >
                {(errors) => (
                  <>
                    <dl className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-md border border-border p-3 text-sm">
                      <dt className="text-ink-muted">{t("receipts")}</dt>
                      <dd className="num text-end">{formatInr(current.receipts_total, locale)}</dd>
                      <dt className="text-ink-muted">{t("net")}</dt>
                      <dd className="num text-end font-semibold">
                        {formatInr(current.net_total, locale)}
                      </dd>
                      <dt className="text-ink-muted">{t("cash")}</dt>
                      <dd className="num text-end">
                        {formatInr(current.cash_to_hand_over, locale)}
                      </dd>
                      <dt className="text-ink-muted">{t("cheques")}</dt>
                      <dd className="num text-end">
                        {formatInr(current.cheque_to_hand_over, locale)}
                      </dd>
                    </dl>
                    <CashCountFields report={current} errors={errors} />
                  </>
                )}
              </ActionDialog>
            ) : null}
            <PrintLink
              path={`/api/v1/fees/reports/daily/print?date=${current.date}`}
              label={t("print")}
            />
            {moreEntries.length > 0 ? (
              <Menu
                label={tu("moreActions")}
                variant="button"
                trigger={tu("more")}
                align="end"
                entries={moreEntries}
              />
            ) : null}
          </>
        ) : null
      }
    />
  );
  if (me !== undefined && !allowed) {
    return (
      <div className="space-y-5">
        {header}
        <NoAccess />
      </div>
    );
  }
  return (
    <div className="space-y-5">
      {header}
      <ApiErrorAlert error={csv.error} namespace="fees" />
      <FeesGate data={status}>
        {(info) => (
          <>
            <form
              role="search"
              aria-label={t("filterLabel")}
              className="flex flex-wrap items-end gap-2"
              onSubmit={(e) => e.preventDefault()}
            >
              <DateField
                name="date"
                label={t("date")}
                max={info.today}
                value={day}
                className="w-44"
                // A half-typed day keeps the one on the screen.
                onValueChange={(next) => {
                  if (next) setDate(next);
                }}
                required
              />
              <Button variant="secondary" onClick={() => setDate(addDays(day, -1))}>
                <Icon name="chevronLeft" className="size-4" />
                {t("dayBefore")}
              </Button>
              {day < info.today ? (
                <>
                  <Button variant="secondary" onClick={() => setDate(addDays(day, 1))}>
                    {t("dayAfter")}
                    <Icon name="chevronRight" className="size-4" />
                  </Button>
                  <Button variant="ghost" onClick={() => setDate("")}>
                    {t("today")}
                  </Button>
                </>
              ) : null}
            </form>
            <FeesGate data={report}>
              {(r) => (
                <>
                  <DayClosed report={r} />
                  {r.open_days?.length ? (
                    // FR-FYR-004: a forgotten day stays open, and its Tally file is refused.
                    <Alert tone="warning" title={t("openDaysTitle")}>
                      <p>{t("openDaysBody", { count: r.open_days.length })}</p>
                      <ul className="mt-2 flex flex-wrap gap-2">
                        {r.open_days.map((d) => (
                          <li key={d}>
                            <Button variant="secondary" size="sm" onClick={() => setDate(d)}>
                              {formatDate(d)}
                            </Button>
                          </li>
                        ))}
                      </ul>
                    </Alert>
                  ) : null}
                  {/* First what is counted by hand at the end of the day, then the books. */}
                  <MetricRow
                    label={t("totalsLabel")}
                    unavailableLabel={tc("notAvailable")}
                    items={[
                      {
                        id: "cash",
                        label: t("cash"),
                        value: formatInr(r.cash_to_hand_over, locale),
                        hint: r.cash_to_hand_over.startsWith("-") ? t("cashBelowZero") : undefined,
                      },
                      {
                        id: "cheques",
                        label: t("cheques"),
                        value: formatInr(r.cheque_to_hand_over, locale),
                      },
                      {
                        id: "receipts",
                        label: t("receipts"),
                        value: formatInr(r.receipts_total, locale),
                        hint: t("count", { count: r.receipts.length }),
                      },
                      { id: "net", label: t("net"), value: formatInr(r.net_total, locale) },
                    ]}
                  />
                  {r.first_receipt_number ? (
                    <p className="num text-sm text-ink-muted">
                      {t("numbers", {
                        first: r.first_receipt_number,
                        last: r.last_receipt_number ?? "",
                      })}
                    </p>
                  ) : null}
                  <div className="grid gap-4 lg:grid-cols-2">
                    <Card title={t("byMode")} className="min-w-0">
                      <BarList
                        caption={t("byMode")}
                        nameHeader={t("columns.mode")}
                        extraHeaders={[t("columns.count")]}
                        valueHeader={t("columns.amountInr")}
                        share
                        empty={t("none")}
                        rows={r.by_mode.map((m) => ({
                          id: m.mode,
                          name: <ModeText mode={m.mode} />,
                          extra: [formatCount(m.count, locale)],
                          value: toPaise(m.total),
                          text: <Amount value={m.total} />,
                        }))}
                      />
                    </Card>
                    {/* FR-FIT-047: tuition, bus, books… as the day book is written. */}
                    <Card title={t("byHead")} className="min-w-0">
                      <BarList
                        caption={t("byHead")}
                        nameHeader={t("columns.head")}
                        valueHeader={t("columns.amountInr")}
                        share
                        empty={t("none")}
                        rows={(r.by_head ?? []).map((h) => ({
                          id: h.head_id ?? "late",
                          name: h.head_name,
                          value: toPaise(h.total),
                          text: <Amount value={h.total} />,
                        }))}
                      />
                    </Card>
                    <Card title={t("byCollector")} className="min-w-0">
                      <BarList
                        caption={t("byCollector")}
                        nameHeader={t("columns.collector")}
                        extraHeaders={[t("columns.count")]}
                        valueHeader={t("columns.amountInr")}
                        share
                        empty={t("none")}
                        rows={r.by_collector.map((x) => ({
                          id: x.membership_id ?? "online",
                          name: x.name ?? t("online"),
                          extra: [formatCount(x.count, locale)],
                          value: toPaise(x.total),
                          text: <Amount value={x.total} />,
                        }))}
                      />
                    </Card>
                  </div>
                  <DataTableV2
                    id="fees-daily-receipts"
                    caption={t("receiptsTitle")}
                    columns={receiptColumns}
                    state={{ status: "ready", data: r.receipts }}
                    rowKey={(x) => x.id}
                    emptyTitle={t("emptyTitle")}
                    emptyBody={t("emptyBody")}
                    stacked
                  />
                  {r.cancellations.length || r.refunds.length ? (
                    <Card title={t("reversalsTitle")} className="min-w-0">
                      <TableScroll label={t("reversalsTitle")}>
                        <Table density="compact">
                          <THead>
                            <Tr>
                              <Th>{t("columns.reversal")}</Th>
                              <Th numeric>{t("columns.amountInr")}</Th>
                            </Tr>
                          </THead>
                          <TBody>
                            {r.cancellations.map((x) => (
                              <Tr key={x.cancellation_id}>
                                <Td>
                                  <span className="num">
                                    {t("cancelled", { number: x.receipt_number })}
                                  </span>
                                </Td>
                                <Td numeric>
                                  <Amount value={x.amount} />
                                </Td>
                              </Tr>
                            ))}
                            {r.refunds.map((x) => (
                              <Tr key={x.refund_id}>
                                <Td>
                                  <span className="num">
                                    {t("refunded", {
                                      voucher: x.voucher_number,
                                      number: x.receipt_number,
                                    })}
                                  </span>
                                </Td>
                                <Td numeric>
                                  <Amount value={x.amount} />
                                </Td>
                              </Tr>
                            ))}
                          </TBody>
                        </Table>
                      </TableScroll>
                    </Card>
                  ) : null}
                </>
              )}
            </FeesGate>
          </>
        )}
      </FeesGate>
    </div>
  );
}
