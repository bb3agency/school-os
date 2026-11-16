"use client";

import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { StatCard } from "@/components/ui/StatCard";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount, formatDate, formatInr } from "@/lib/format";
import { FollowupLimits, promiseTone } from "./FollowupPanel";
import { FOLLOWUP_READ, PROMISE_FILTERS, usePromises, type PromiseFilter } from "./followups";
import { FeesGate, NoAccess } from "./parts";

/**
 * Fees > Promises to pay (FM-09; FR-FEE-255, FR-FEE-256, FR-FEE-265): the latest promise of each
 * account of the dues list, due ones soonest first and broken ones with the highest overdue
 * first, with the counts. Private to the office: never printed as a list for parents or a class.
 */
export function PromisesScreen() {
  const t = useTranslations("fees.promises");
  const tf = useTranslations("fees.followups");
  const tn = useTranslations("school.nav");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = can(FOLLOWUP_READ);
  const [status, setStatus] = useState<PromiseFilter>("open");
  const promises = usePromises(status, me !== undefined && allowed);
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[
        { label: tn("home"), href: "/" },
        { label: t("dues"), href: "/fees/dues" },
        { label: t("title") },
      ]}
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
      <FollowupLimits />
      <FeesGate data={promises}>
        {(data) => (
          <div className="space-y-5">
            <dl aria-label={t("countsLabel")} className="grid gap-3 sm:grid-cols-3">
              <StatCard
                label={t("due")}
                value={formatCount(data.due, locale)}
                hint={t("dueSoon", { count: data.due_soon, days: data.due_soon_days })}
                unavailableLabel={tc("notAvailable")}
              />
              <StatCard
                label={t("broken")}
                value={formatCount(data.broken, locale)}
                unavailableLabel={tc("notAvailable")}
              />
              <StatCard
                label={t("kept")}
                value={formatCount(data.kept, locale)}
                unavailableLabel={tc("notAvailable")}
              />
            </dl>
            <form
              role="search"
              aria-label={t("filterLabel")}
              className="flex flex-wrap items-end gap-3"
              onSubmit={(e) => e.preventDefault()}
            >
              <SelectField
                name="status"
                label={t("show")}
                value={status}
                onChange={(e) => {
                  const next = PROMISE_FILTERS.find((f) => f === e.target.value);
                  if (next) setStatus(next);
                }}
                options={PROMISE_FILTERS.map((f) => ({ value: f, label: t(`filters.${f}`) }))}
              />
            </form>
            {data.rows.length === 0 ? (
              <p>{t("empty")}</p>
            ) : (
              <TableScroll label={t("caption")}>
                <Table>
                  <caption className="sr-only">{t("caption")}</caption>
                  <THead>
                    <Tr>
                      <Th>{t("columns.student")}</Th>
                      <Th>{t("columns.class")}</Th>
                      <Th>{t("columns.promisedBy")}</Th>
                      <Th numeric>{t("columns.amount")}</Th>
                      <Th numeric>{t("columns.paidSince")}</Th>
                      <Th numeric>{t("columns.overdue")}</Th>
                      <Th>{t("columns.status")}</Th>
                      <Th>{t("columns.lastContact")}</Th>
                    </Tr>
                  </THead>
                  <TBody>
                    {data.rows.map((r) => (
                      <Tr key={r.account_id}>
                        <Td>
                          <Link
                            href={`/fees/accounts/${r.account_id}`}
                            className="font-semibold text-primary underline underline-offset-4"
                          >
                            {r.display_name ?? t("noName")}
                          </Link>
                          <span className="block font-mono text-xs text-ink-muted">
                            {r.admission_no}
                          </span>
                          {r.earlier_year ? (
                            <span className="block text-xs text-ink-muted">
                              {t("earlierYear", { year: r.academic_year_label ?? "" })}
                            </span>
                          ) : null}
                        </Td>
                        <Td>{r.class_section ?? "—"}</Td>
                        <Td className="num whitespace-nowrap">
                          {formatDate(r.promise.promised_by)}
                        </Td>
                        <Td numeric>
                          {r.promise.amount ? formatInr(r.promise.amount, locale) : "—"}
                        </Td>
                        <Td numeric>{formatInr(r.promise.paid_since, locale)}</Td>
                        <Td numeric>{formatInr(r.overdue, locale)}</Td>
                        <Td>
                          <Badge tone={promiseTone(r.promise.status)}>
                            {tf(`promiseStatus.${r.promise.status}`)}
                          </Badge>
                          {r.paused_until ? (
                            <span className="block text-xs text-ink-muted">
                              {t("pausedUntil", { date: formatDate(r.paused_until) ?? "" })}
                            </span>
                          ) : null}
                        </Td>
                        <Td className="num whitespace-nowrap">
                          {formatDate(r.last_contact_on) ?? "—"}
                        </Td>
                      </Tr>
                    ))}
                  </TBody>
                </Table>
              </TableScroll>
            )}
          </div>
        )}
      </FeesGate>
    </div>
  );
}
