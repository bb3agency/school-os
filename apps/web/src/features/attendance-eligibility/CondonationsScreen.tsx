"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { DateField } from "@/components/form/DateField";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatCount, formatDate } from "@/lib/format";
import {
  ELIGIBILITY_KEYS,
  ELIGIBILITY_MANAGE,
  ELIGIBILITY_RECOMMEND,
  REGISTER_PRINT_HREF,
  eligibilityApi,
  nextStatuses,
  percentText,
  recommendCondonation,
  setCondonationStatus,
  type Condonation,
  type CondonationStatus,
} from "./data";
import { recommendFormSchema, statusFormSchema } from "./schemas";

const TONE: Record<CondonationStatus, BadgeTone> = {
  draft: "neutral",
  sent: "info",
  accepted: "success",
  rejected: "danger",
  withdrawn: "neutral",
};

const printClass =
  "inline-flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-2 text-sm font-semibold text-ink hover:bg-surface-muted print:hidden";

function RecommendDialog({ item, onClose }: { item: Condonation; onClose: () => void }) {
  const t = useTranslations("attendanceEligibility.recommend");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title", { name: item.student.full_name ?? "" })}
      description={t("description")}
      confirmLabel={t("save")}
      schema={recommendFormSchema}
      invalidate={[ELIGIBILITY_KEYS.all]}
      errorNamespace="attendanceEligibility"
      submit={(data) => recommendCondonation(api, item, data.recommendation)}
      onSuccess={onClose}
    >
      {(errors) => (
        <SelectField
          label={t("label")}
          name="recommendation"
          defaultValue={item.recommendation ?? ""}
          placeholder={t("choose")}
          options={[
            { value: "recommended", label: t("recommended") },
            { value: "not_recommended", label: t("not_recommended") },
          ]}
          error={errors.recommendation}
          required
        />
      )}
    </ActionDialog>
  );
}

function StatusDialog({ item, onClose }: { item: Condonation; onClose: () => void }) {
  const t = useTranslations("attendanceEligibility.statusDialog");
  const ts = useTranslations("attendanceEligibility.condonationStatus");
  const api = useBffClient("staff");
  const options = nextStatuses(item);
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title", { name: item.student.full_name ?? "" })}
      description={t("description")}
      confirmLabel={t("save")}
      consequence={t("consequence")}
      schema={statusFormSchema}
      invalidate={[ELIGIBILITY_KEYS.all]}
      errorNamespace="attendanceEligibility"
      errorSummary
      submit={(data) => setCondonationStatus(api, item, data)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <SelectField
            label={t("status")}
            name="status"
            defaultValue=""
            placeholder={t("choose")}
            options={options.map((s) => ({ value: s, label: ts(s) }))}
            error={errors.status}
            required
          />
          <DateField label={t("on")} hint={t("onHint")} name="on" error={errors.on} />
          <TextField
            label={t("reference")}
            hint={t("referenceHint")}
            name="board_reference"
            maxLength={60}
            defaultValue={item.board_reference ?? ""}
            error={errors.board_reference}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/**
 * The condonation request register (FT-07; FR-ATT-047..FR-ATT-055): every request of the year
 * with its reason category, supporting document, the principal's recommendation and what the
 * staff recorded (sent, accepted or rejected by the board, withdrawn). SchoolOS sends nothing to
 * the board. Medical requests carry no typed note.
 */
export function CondonationsScreen() {
  const t = useTranslations("attendanceEligibility");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const can = useStaffCan();
  const manage = can(ELIGIBILITY_MANAGE);
  const recommend = can(ELIGIBILITY_RECOMMEND);
  const [recommending, setRecommending] = useState<Condonation | null>(null);
  const [changing, setChanging] = useState<Condonation | null>(null);
  const list = useQuery({
    queryKey: ELIGIBILITY_KEYS.condonations,
    queryFn: () => eligibilityApi.condonations(api),
    retry: false,
  });
  const date = (value: string | null | undefined) => (value ? (formatDate(value) ?? value) : null);
  const dash = (
    <>
      <span aria-hidden="true">—</span>
      <span className="sr-only">{tc("notAvailable")}</span>
    </>
  );

  const columns: ColumnV2<Condonation>[] = [
    {
      key: "student",
      stack: "title",
      header: t("colStudent"),
      cell: (row) => (
        <span className="block min-w-36">
          <span className="block font-semibold">
            <Value>{row.student.full_name}</Value>
          </span>
          <span className="block text-xs text-ink-muted">
            {row.section.label}
            {row.student.admission_no ? (
              <span className="font-mono"> · {row.student.admission_no}</span>
            ) : null}
          </span>
        </span>
      ),
    },
    {
      key: "reason",
      header: t("colReason"),
      cell: (row) => (
        <span className="block max-w-64">
          <span className="block">{row.reason_label}</span>
          {row.note ? <span className="block text-xs text-ink-muted">{row.note}</span> : null}
          {row.document ? (
            <span className="block text-xs text-ink-muted">
              {t("documentKept", { title: row.document.title ?? t("documentHidden") })}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "percent",
      numeric: true,
      header: t("colPercentShown"),
      cell: (row) => {
        const shown = percentText(row.percent_shown);
        return shown === null ? dash : `${shown}%`;
      },
    },
    {
      key: "recommendation",
      header: t("colRecommendation"),
      cell: (row) =>
        row.recommendation ? (
          <span className="block">
            <span className="block">{t(`recommend.${row.recommendation}`)}</span>
            {row.recommended_by_name ? (
              <span className="block text-xs text-ink-muted">{row.recommended_by_name}</span>
            ) : null}
          </span>
        ) : (
          <span className="text-ink-muted">{t("awaitingPrincipal")}</span>
        ),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => (
        <span className="flex flex-col items-start gap-1">
          <Badge tone={TONE[row.status]}>{t(`condonationStatus.${row.status}`)}</Badge>
          <span className="text-xs text-ink-muted">
            {row.sent_on ? t("sentOn", { date: date(row.sent_on) ?? "" }) : null}
            {row.decided_on ? ` · ${t("decidedOn", { date: date(row.decided_on) ?? "" })}` : null}
          </span>
          {row.board_reference ? (
            <span className="font-mono text-xs text-ink-muted">{row.board_reference}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "actions",
      stack: "actions",
      header: tc("actions"),
      className: "print:hidden",
      cell: (row) => (
        <span className="flex flex-wrap gap-2">
          {recommend && row.status === "draft" ? (
            <Button size="sm" variant="secondary" onClick={() => setRecommending(row)}>
              {t("recommendAction")}
              <span className="sr-only">: {row.student.full_name}</span>
            </Button>
          ) : null}
          {manage && nextStatuses(row).length > 0 ? (
            <Button size="sm" variant="secondary" onClick={() => setChanging(row)}>
              {t("statusAction")}
              <span className="sr-only">: {row.student.full_name}</span>
            </Button>
          ) : null}
        </span>
      ),
    },
  ];

  const data = list.data;
  return (
    <div className="space-y-5">
      <PageHeader
        title={t("registerTitle")}
        description={t("registerDescription")}
        breadcrumb={[
          { label: t("crumbHome"), href: "/" },
          { label: t("title"), href: "/attendance-eligibility" },
          { label: t("registerTitle") },
        ]}
        actions={
          <a
            href={REGISTER_PRINT_HREF}
            target="_blank"
            rel="noopener noreferrer"
            className={printClass}
          >
            <Icon name="printer" className="size-4" />
            {t("printRegister")}
          </a>
        }
      />
      {list.isError ? (
        <ApiErrorAlert error={list.error} namespace="attendanceEligibility" />
      ) : (
        <>
          {data ? (
            <p className="text-sm text-ink-muted">
              {t("registerCount", { count: formatCount(data.total, locale) ?? "0" })}
              {data.truncated ? ` ${t("registerTruncated")}` : null}
            </p>
          ) : null}
          <DataTableV2
            id="condonation-register"
            stacked
            caption={t("registerTitle")}
            captionHidden
            columns={columns}
            state={
              list.isPending ? { status: "loading" } : { status: "ready", data: data?.items ?? [] }
            }
            rowKey={(row) => row.id}
            emptyTitle={t("registerEmpty")}
            onRetry={() => void list.refetch()}
          />
        </>
      )}
      <p className="text-sm text-ink-muted">
        <strong className="font-semibold text-ink">{t("registerInfoTitle")}</strong>.{" "}
        {t("registerInfoBody")}
      </p>
      {recommending ? (
        <RecommendDialog item={recommending} onClose={() => setRecommending(null)} />
      ) : null}
      {changing ? <StatusDialog item={changing} onClose={() => setChanging(null)} /> : null}
    </div>
  );
}
