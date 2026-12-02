"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Card } from "@/components/ui/Card";
import { MetricRow } from "@/components/ui/MetricRow";
import { SelectField } from "@/components/ui/Select";
import { Link } from "@/i18n/navigation";
import { listAll, toLoadable, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { ADMISSIONS_KEYS, fetchReport, type Report } from "./data";
import {
  AdmissionsHeader,
  AdmissionsTabs,
  HiddenNotice,
  Loading,
  NoPermission,
  isHidden,
  useAdmissionsCan,
} from "./parts";

type SourceRow = Report["by_source"][number];
type ClassRow = Report["by_class"][number];
type WeekRow = Report["by_week"][number];
type OverdueRow = Report["overdue_list"][number];

function Count({ value }: { value: number }) {
  return <span className="num block text-end">{value}</span>;
}

/**
 * Admissions counts for the owner and principal (FR-ENQ-032..FR-ENQ-035): by source with
 * conversion, stage, class and week, lost reasons and follow-ups. Counts only; the names of
 * overdue enquiries only for those who work the register. Nothing to download (invariant 14).
 */
export function ReportsScreen() {
  const tc = useTranslations("common");
  const t = useTranslations("admissions.reportsPage");
  const ta = useTranslations("admissions");
  const api = useBffClient("staff");
  const access = useAdmissionsCan();
  const meLoaded = useStaffMe() !== undefined;
  const [year, setYear] = useState<string | null>(null);
  const report = useQuery({
    queryKey: ADMISSIONS_KEYS.report(year),
    queryFn: () => fetchReport(api, year),
    enabled: access.reports,
    retry: false,
  });
  const header = (
    <AdmissionsHeader
      title={t("title")}
      description={t("description")}
      crumbs={[{ label: t("title") }]}
    />
  );
  if (!meLoaded || (access.reports && report.isPending)) {
    return (
      <div className="space-y-5">
        {header}
        <Loading />
      </div>
    );
  }
  if (!access.reports) {
    return (
      <div className="space-y-5">
        {header}
        <NoPermission />
      </div>
    );
  }
  if (!report.data) {
    return (
      <div className="space-y-5">
        {header}
        {isHidden(report.error) ? <HiddenNotice /> : <ApiErrorAlert error={report.error} />}
      </div>
    );
  }
  const data = report.data;
  const sourceColumns: ColumnV2<SourceRow>[] = [
    {
      key: "source",
      stack: "title",
      header: t("colSource"),
      cell: (r) => ta(`source.${r.source}`),
    },
    { key: "enquiries", header: t("colEnquiries"), cell: (r) => <Count value={r.enquiries} /> },
    { key: "admitted", header: t("colAdmitted"), cell: (r) => <Count value={r.admitted} /> },
    {
      key: "conversion",
      header: t("colConversion"),
      cell: (r) => (
        <span className="num block text-end">
          {r.conversion_percent === null ? "—" : t("percent", { value: r.conversion_percent })}
        </span>
      ),
    },
  ];
  const classColumns: ColumnV2<ClassRow>[] = [
    { key: "class", stack: "title", header: t("colClass"), cell: (r) => r.class_label },
    { key: "enquiries", header: t("colEnquiries"), cell: (r) => <Count value={r.enquiries} /> },
    { key: "admitted", header: t("colAdmitted"), cell: (r) => <Count value={r.admitted} /> },
  ];
  const weekColumns: ColumnV2<WeekRow>[] = [
    {
      key: "week",
      stack: "title",
      header: t("colWeek"),
      cell: (r) => <span className="num">{formatDate(r.week_start)}</span>,
    },
    { key: "enquiries", header: t("colEnquiries"), cell: (r) => <Count value={r.enquiries} /> },
    { key: "admitted", header: t("colAdmitted"), cell: (r) => <Count value={r.admitted} /> },
  ];
  const overdueColumns: ColumnV2<OverdueRow>[] = [
    {
      key: "child",
      stack: "title",
      header: t("colChild"),
      cell: (r) => (
        <Link
          href={`/admissions/enquiries/${r.id}`}
          className="font-semibold text-primary underline"
        >
          {r.child_first_name}
        </Link>
      ),
    },
    { key: "class", header: t("colClass"), cell: (r) => r.class_label ?? "—" },
    { key: "assigned", header: t("colAssigned"), cell: (r) => r.assigned_name ?? t("unassigned") },
    {
      key: "due",
      header: t("colDue"),
      cell: (r) => <span className="num">{formatDate(r.next_follow_up_on)}</span>,
    },
  ];
  const stages = data.by_stage.filter((s) => s.count > 0);
  const lost = data.lost_reasons.filter((s) => s.count > 0);
  return (
    <div className="space-y-5">
      {header}
      <AdmissionsTabs active="reports" />
      <YearPicker year={year} onChange={setYear} />
      <MetricRow
        label={tc("numbers")}
        unavailableLabel={tc("notAvailable")}
        items={[
          { id: "total", label: t("total"), value: String(data.total) },
          { id: "admitted", label: t("admitted"), value: String(data.admitted) },
          { id: "dueToday", label: ta("counts.dueToday"), value: String(data.due_today) },
          { id: "overdue", label: ta("counts.overdue"), value: String(data.overdue) },
        ]}
      />
      <p className="text-sm text-ink-muted">{t("purposeNote")}</p>
      <DataTableV2
        id="admissions-by-source"
        stacked
        caption={t("bySource")}
        columns={sourceColumns}
        state={toLoadable({ ...report, data: data.by_source.filter((r) => r.enquiries > 0) })}
        rowKey={(r) => r.source}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
        onRetry={() => void report.refetch()}
      />
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <h2 className="text-base font-semibold text-ink">{t("byStage")}</h2>
          {stages.length ? (
            <dl className="mt-3 grid grid-cols-2 gap-2 text-sm">
              {stages.map((s) => (
                <div key={s.key} className="flex justify-between gap-2">
                  <dt>{ta(`stage.${s.key as "new"}`)}</dt>
                  <dd className="num">{s.count}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="mt-2 text-sm text-ink-muted">{t("emptyBody")}</p>
          )}
        </Card>
        <Card>
          <h2 className="text-base font-semibold text-ink">{t("lostReasons")}</h2>
          {lost.length ? (
            <dl className="mt-3 grid grid-cols-2 gap-2 text-sm">
              {lost.map((s) => (
                <div key={s.key} className="flex justify-between gap-2">
                  <dt>{ta(`lost.${s.key as "fees"}`)}</dt>
                  <dd className="num">{s.count}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="mt-2 text-sm text-ink-muted">{t("noLost")}</p>
          )}
        </Card>
      </div>
      <DataTableV2
        id="admissions-by-class"
        stacked
        caption={t("byClass")}
        columns={classColumns}
        state={toLoadable({ ...report, data: data.by_class })}
        rowKey={(r) => r.class_id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
        onRetry={() => void report.refetch()}
      />
      <DataTableV2
        id="admissions-by-week"
        stacked
        caption={t("byWeek")}
        columns={weekColumns}
        state={toLoadable({ ...report, data: [...data.by_week].reverse() })}
        rowKey={(r) => r.week_start}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
        onRetry={() => void report.refetch()}
      />
      {data.names_shown ? (
        <DataTableV2
          id="admissions-overdue"
          stacked
          caption={t("overdueTitle")}
          columns={overdueColumns}
          state={toLoadable({ ...report, data: data.overdue_list })}
          rowKey={(r) => r.id}
          emptyTitle={t("noOverdueTitle")}
          emptyBody={t("noOverdueBody")}
          onRetry={() => void report.refetch()}
        />
      ) : (
        <p className="text-sm text-ink-muted">{t("countsOnly")}</p>
      )}
    </div>
  );
}

function YearPicker({
  year,
  onChange,
}: {
  year: string | null;
  onChange: (y: string | null) => void;
}) {
  const t = useTranslations("admissions.reportsPage");
  const api = useBffClient("staff");
  const years = useQuery({
    // The key the student list and the structure screens share: every page, as they cache
    // it, and a failed read is an error, never an empty list cached for the other screens.
    queryKey: ["staff", "academic-years"],
    queryFn: () =>
      listAll((cursor) =>
        unwrap(
          api.GET("/api/v1/academic-years", {
            params: { query: { limit: 200, ...(cursor ? { cursor } : {}) } },
          }),
        ),
      ),
    retry: false,
  });
  if (!years.data?.length) return null;
  return (
    <SelectField
      label={t("year")}
      name="year"
      value={year ?? ""}
      placeholder={t("currentYear")}
      options={years.data.map((y) => ({ value: y.id, label: y.label }))}
      onChange={(event) => onChange(event.target.value || null)}
      className="max-w-xs"
    />
  );
}
