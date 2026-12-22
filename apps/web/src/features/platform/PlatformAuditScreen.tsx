"use client";

import type { PlatformAuditEvent, PlatformAuditVerify } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { DateField } from "@/components/form/DateField";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { DataTableV2 } from "@/components/console/DataTableV2";
import type { Column } from "@/components/ui/Table";
import { Value } from "@/components/ui/Value";
import { todayInIndia } from "@/features/change-requests/dates";
import { Link } from "@/i18n/navigation";
import { createBffFetch } from "@/lib/bff/fetch";
import { ApiError, unwrap, useApiMutation, useBffClient } from "@/lib/bff/query";
import { UUID_PATTERN } from "@/lib/patterns";
import { PK, usePagedList, useSchoolDirectory } from "./data";
import { FilterCard, activeFilters } from "./FilterCard";
import { jobHref } from "./jobs/data";
import { Mono, MonoTime } from "./pills";
import { ShowMore } from "./ShowMore";
import { SchoolField } from "./SchoolField";

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

export interface PlatformAuditFilters {
  actor?: string;
  action?: string;
  tenantId?: string;
  from?: string;
  to?: string;
}

/**
 * YYYY-MM-DD (IST day) → RFC 3339 bounds for the API. The API's range is `[from, to)`, so the
 * end of a day is the next day's IST midnight (23:59:59 left out the day's last second).
 */
function dayBound(value: string | undefined, end: boolean): string | undefined {
  if (!value || !ISO_DATE.test(value)) return undefined;
  const date = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return undefined;
  if (end) date.setUTCDate(date.getUTCDate() + 1);
  return `${date.toISOString().slice(0, 10)}T00:00:00+05:30`;
}

/** A code of the control plane in words: invoice_number → invoice number (FR-SHW-011). The CSV and
 * the Action column keep the codes: the Action filter takes them as they are. */
const words = (code: string): string =>
  /^[a-z]+(_[a-z0-9]+)+$/.test(code) ? code.replaceAll("_", " ") : code;

/** One value of an event's details in words; a value inside a value stands in brackets. */
function valueText(value: unknown): string {
  if (Array.isArray(value)) return value.map(valueText).join(", ");
  if (value !== null && typeof value === "object")
    return `(${summaryText(value as Record<string, unknown>)})`;
  return words(String(value));
}

/** What has no value (a filter that was not set) is left out. */
function summaryText(summary: Record<string, unknown>): string {
  return Object.entries(summary)
    .filter(([, value]) => value !== null && value !== undefined && value !== "")
    .map(([key, value]) => `${words(key)}: ${valueText(value)}`)
    .join("; ");
}

/** FR-PLT-029 (docs/16 §5.17): filters, CSV export and chain verification. */
export function PlatformAuditScreen({ filters = {} }: { filters?: PlatformAuditFilters }) {
  const t = useTranslations("platform.audit");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const locale = useLocale();
  const api = useBffClient("operator");
  const { nameOf, schools } = useSchoolDirectory();
  const [exportError, setExportError] = useState<unknown>(undefined);
  const [exporting, setExporting] = useState(false);
  // A part of an id (the table shows its first 8 characters) is no filter the API takes. It was
  // dropped while the chip said it was applied, so the list and the CSV held everyone's events.
  const actor = filters.actor?.trim() ?? "";
  const actorWrong = actor !== "" && !UUID_PATTERN.test(actor);
  const query = {
    limit: 200,
    ...(actor && !actorWrong ? { actor } : {}),
    ...(filters.action?.trim() ? { action: filters.action.trim() } : {}),
    ...(filters.tenantId && UUID_PATTERN.test(filters.tenantId)
      ? { tenant_id: filters.tenantId }
      : {}),
    ...(dayBound(filters.from, false) ? { from: dayBound(filters.from, false) as string } : {}),
    ...(dayBound(filters.to, true) ? { to: dayBound(filters.to, true) as string } : {}),
  };
  // FR-PLT-029: the log is cursor-paged; older events are on the next pages.
  const eventList = usePagedList(
    [...PK.audit, "list", query],
    (cursor) =>
      unwrap(
        api.GET("/api/v1/platform/audit/events", {
          params: { query: { ...query, ...(cursor ? { cursor: Number(cursor) } : {}) } },
        }),
      ),
    { enabled: !actorWrong },
  );
  const events = actorWrong ? { status: "ready" as const, data: [] } : eventList.state;
  const verify = useApiMutation<void, PlatformAuditVerify>(() =>
    unwrap(api.POST("/api/v1/platform/audit/verify")),
  );

  async function downloadCsv() {
    setExportError(undefined);
    setExporting(true);
    try {
      const search = new URLSearchParams(
        Object.entries(query).map(([key, value]) => [key, String(value)]),
      );
      const send = createBffFetch({ kind: "operator", locale });
      const response = await send(
        new Request(
          `${window.location.origin}/bff/api/v1/platform/audit/events?${search.toString()}`,
          { headers: { accept: "text/csv" } },
        ),
      );
      if (!response.ok) {
        const problem = (await response.json().catch(() => ({}))) as { code?: string };
        throw new ApiError(response.status, problem.code, problem);
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      // The operator's day in India, like the date filters (01:30 IST is still yesterday in UTC).
      link.download = `platform-audit-${todayInIndia()}.csv`;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1_000);
    } catch (error) {
      setExportError(error);
    } finally {
      setExporting(false);
    }
  }

  const columns: Column<PlatformAuditEvent>[] = [
    {
      key: "seq",
      header: t("colSeq"),
      className: "tabular-nums",
      cell: (row) => <Mono>{row.seq}</Mono>,
    },
    {
      key: "when",
      header: t("colWhen"),
      cell: (row) => <MonoTime value={row.occurred_at} />,
    },
    {
      key: "operator",
      header: t("colOperator"),
      cell: (row) =>
        row.actor_type === "system" ? (
          <Pill variant="tag">{t("system")}</Pill>
        ) : (
          <span className="whitespace-nowrap">
            {t("operatorShort")}{" "}
            {row.actor_id ? (
              <Link
                href={`/platform/audit?actor=${row.actor_id}`}
                className="underline underline-offset-4"
                title={t("onlyThisOperator")}
              >
                <code className="font-mono text-xs">{row.actor_id.slice(0, 8)}</code>
              </Link>
            ) : null}
          </span>
        ),
    },
    {
      key: "action",
      header: t("colAction"),
      cell: (row) => <code className="font-mono text-xs">{row.action}</code>,
    },
    {
      key: "school",
      header: t("colSchool"),
      cell: (row) => (
        <span className="block min-w-40">
          <Value>{row.subject_tenant_id ? nameOf(row.subject_tenant_id) : null}</Value>
        </span>
      ),
    },
    {
      key: "resource",
      header: t("colResource"),
      cell: (row) =>
        // FR-PLT-119: a job event (the chain check, audit.verify_run) opens the job's page.
        row.resource_type === "job" && row.resource_id ? (
          <Link
            href={jobHref(row.resource_id)}
            className="inline-flex min-h-6 items-center font-mono text-xs text-primary underline underline-offset-4"
            aria-label={t("openJob", { id: row.resource_id.slice(0, 8) })}
          >
            {`${row.resource_type} · ${row.resource_id.slice(0, 8)}`}
          </Link>
        ) : (
          <code className="font-mono text-xs">
            {`${words(row.resource_type)}${row.resource_id ? ` · ${row.resource_id.slice(0, 8)}` : ""}`}
          </code>
        ),
    },
    {
      key: "summary",
      header: t("colSummary"),
      cell: (row) => (
        <span className="block max-w-md min-w-56 break-words">{summaryText(row.summary)}</span>
      ),
    },
  ];

  const result = verify.data;
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
        actions={
          <>
            <Button variant="secondary" onClick={downloadCsv} disabled={exporting || actorWrong}>
              {exporting ? tc("working") : t("exportCsv")}
            </Button>
            <Button onClick={() => verify.mutate()} disabled={verify.isPending}>
              {verify.isPending ? t("verifying") : t("verify")}
            </Button>
          </>
        }
      />
      {result ? (
        result.ok ? (
          <Alert tone="success" live title={t("verifyOk")}>
            {t("verifyOkBody", { count: result.checked })}{" "}
            <Link href={jobHref(result.job_id)} className="underline underline-offset-4">
              {t("viewJob")}
            </Link>
          </Alert>
        ) : (
          <Alert tone="danger" live title={t("verifyFailed")}>
            {t("verifyFailedBody", { seq: result.first_bad_seq ?? 0 })}{" "}
            <Link href={jobHref(result.job_id)} className="underline underline-offset-4">
              {t("viewJob")}
            </Link>
          </Alert>
        )
      ) : null}
      <ApiErrorAlert error={verify.error ?? undefined} />
      <ApiErrorAlert error={exportError} />
      <DataTableV2
        toolbar={
          <FilterCard
            bare
            clearHref={
              filters.actor || filters.action || filters.tenantId || filters.from || filters.to
                ? "/platform/audit"
                : undefined
            }
            path="/platform/audit"
            active={activeFilters([
              {
                param: "actor",
                raw: filters.actor ?? "",
                label: t("filterOperator"),
                value: filters.actor ?? "",
              },
              {
                param: "action",
                raw: filters.action ?? "",
                label: t("colAction"),
                value: filters.action ?? "",
              },
              {
                param: "school",
                raw: filters.tenantId ?? "",
                label: t("colSchool"),
                value: nameOf(filters.tenantId),
              },
              {
                param: "from",
                raw: filters.from ?? "",
                label: t("from"),
                value: filters.from ?? "",
              },
              { param: "to", raw: filters.to ?? "", label: t("to"), value: filters.to ?? "" },
            ])}
          >
            <TextField
              name="actor"
              label={t("filterOperator")}
              hint={t("filterOperatorHint")}
              error={actorWrong ? t("filterOperatorInvalid") : undefined}
              defaultValue={filters.actor ?? ""}
              className="w-80"
              spellCheck={false}
            />
            <TextField
              name="action"
              label={t("colAction")}
              defaultValue={filters.action ?? ""}
              className="w-56"
            />
            <SchoolField
              name="school"
              label={t("colSchool")}
              placeholder={tc("all")}
              defaultValue={filters.tenantId ?? ""}
              schools={schools}
              className="w-64"
            />
            <DateField
              name="from"
              label={t("from")}
              defaultValue={filters.from ?? ""}
              className="w-44"
            />
            <DateField name="to" label={t("to")} defaultValue={filters.to ?? ""} className="w-44" />
          </FilterCard>
        }
        id="platform.audit"
        caption={t("title")}
        captionHidden
        columns={columns}
        state={events}
        rowKey={(row) => row.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      <ShowMore list={eventList} />
    </div>
  );
}
