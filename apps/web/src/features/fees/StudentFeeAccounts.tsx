"use client";

import { useLocale, useTranslations } from "next-intl";
import { Badge } from "@/components/ui/Badge";
import { ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { DataTable, type Column } from "@/components/ui/Table";
import { useSchoolStructure } from "@/features/students/StudentList";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import type { Locale } from "@/i18n/routing";
import { formatInr } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import { COLLECT, FINANCE_READ, KEYS, useFeeStatus, type AccountSummary } from "./data";

/**
 * The student record's fee accounts (FR-FEE-281; F13): every fee account of the student,
 * newest year first, with the balance due and the overdue amount, and a link to the account
 * (dues, statement with running balance, requests). For holders of `fee.collect` or
 * `finance.read` while fees are on; fee data is school-wide only (invariant 3), so a
 * section-scoped holder (403) and a school with fees off (404 `module_hidden`) never see the
 * tab. Amounts come from the API as exact decimal strings; nothing goes into the URL but ids.
 */

export const FEE_READERS = [COLLECT, FINANCE_READ] as const;

export const studentFeeAccountsKey = (studentId: string) =>
  [...KEYS.all, "student-accounts", studentId] as const;

/** GET /students/{id}/fee-accounts, only once the reader may see fees and fees are on. */
export function useStudentFeeAccounts(studentId: string): {
  visible: boolean;
  accounts: Loadable<AccountSummary[]>;
} {
  const api = useBffClient("staff");
  const can = useStaffCan();
  const allowed = can(FEE_READERS);
  const status = useFeeStatus(allowed);
  const on = status.status === "ready" && status.data.enabled !== false;
  const accounts = useApiQuery(
    studentFeeAccountsKey(studentId),
    () =>
      unwrap(
        api.GET("/api/v1/students/{student_id}/fee-accounts", {
          params: { path: { student_id: studentId } },
        }),
      ),
    { enabled: allowed && on },
  );
  // A scoped holder (403) or fees switched off meanwhile (404) has no fee tab at all.
  const refused =
    accounts.status === "error" &&
    (accounts.reason === "forbidden" || accounts.reason === "not_found");
  return { visible: allowed && on && !refused, accounts };
}

export function StudentFeeAccountsCard({ accounts }: { accounts: Loadable<AccountSummary[]> }) {
  const t = useTranslations("fees.studentAccounts");
  const locale = useLocale() as Locale;
  const money = (value: string) => (
    <span className="num whitespace-nowrap">{formatInr(value, locale) ?? "—"}</span>
  );
  const structure = useSchoolStructure();
  const years = structure.years.status === "ready" ? structure.years.data : [];
  const yearLabel = (id: string) => years.find((y) => y.id === id)?.label ?? t("unknownYear");

  const columns: Column<AccountSummary>[] = [
    { key: "year", header: t("colYear"), cell: (row) => yearLabel(row.academic_year_id) },
    {
      key: "balance",
      header: t("colBalance"),
      cell: (row) => money(row.balance),
    },
    {
      key: "overdue",
      header: t("colOverdue"),
      cell: (row) => money(row.overdue),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => (
        <Badge tone={row.status === "open" ? "info" : "neutral"}>{t(`status.${row.status}`)}</Badge>
      ),
    },
    {
      key: "open",
      header: <span className="sr-only">{t("colOpen")}</span>,
      cell: (row) => (
        <ButtonLink
          href={`/fees/accounts/${encodeURIComponent(row.account_id)}`}
          variant="secondary"
          size="sm"
        >
          {t("open")}
          <span className="sr-only">: {yearLabel(row.academic_year_id)}</span>
        </ButtonLink>
      ),
    },
  ];

  return (
    <Card title={t("title")} description={t("description")}>
      <DataTable
        caption={t("title")}
        captionHidden
        columns={columns}
        state={accounts}
        rowKey={(row) => row.account_id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
    </Card>
  );
}
