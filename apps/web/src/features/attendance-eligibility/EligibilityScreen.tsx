"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useId, useState, type ReactNode } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { Icon, type IconName } from "@/components/ui/Icon";
import { Field, TextAreaField, TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { KpiCard } from "@/components/ui/StatCard";
import { Value } from "@/components/ui/Value";
import { EVIDENCE_ACCEPT } from "@/features/change-requests/upload";
import { useEvidenceUpload } from "@/features/change-requests/use-evidence-upload";
import { useDocumentOptions } from "@/features/documents/data";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatCount, formatDate } from "@/lib/format";
import { formList } from "@/lib/forms";
import {
  ELIGIBILITY_KEYS,
  ELIGIBILITY_MANAGE,
  condonationFormSchema,
  eligibilityApi,
  percentText,
  recordCondonation,
  saveSettings,
  settingsFormSchema,
  sheetHref,
  type EligibilitySectionSummary,
  type EligibilitySettings,
  type EligibilityStatus,
  type EligibilityStudent,
} from "./data";
import { IssueLettersDialog } from "./LettersScreen";

const STATUS_TONE: Record<EligibilityStatus, BadgeTone> = {
  short: "danger",
  at_risk: "warning",
  watch: "info",
  no_data: "neutral",
  eligible: "success",
};
const STATUS_ICON: Record<EligibilityStatus, IconName> = {
  short: "alert",
  at_risk: "clock",
  watch: "eye",
  no_data: "info",
  eligible: "checkCircle",
};

/** The student's place against the threshold; an icon and words, never colour alone. */
export function EligibilityBadge({ status }: { status: EligibilityStatus }) {
  const t = useTranslations("attendanceEligibility.status");
  return (
    <Badge tone={STATUS_TONE[status]}>
      <Icon name={STATUS_ICON[status]} className="size-3.5" />
      {t(status)}
    </Badge>
  );
}

const linkClass = "font-semibold text-primary underline-offset-4 hover:underline";
const printClass =
  "inline-flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-2 text-sm font-semibold text-ink hover:bg-surface-muted print:hidden";

function Block({
  title,
  hint,
  actions,
  children,
}: {
  title: string;
  hint?: string | undefined;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id={headingId} className="text-base font-semibold text-ink">
            {title}
          </h2>
          {hint ? <p className="text-sm text-ink-muted">{hint}</p> : null}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

/** The counting window and the optional classes (FR-ATT-038); the board's classes stay. */
function SettingsDialog({
  settings,
  onClose,
}: {
  settings: EligibilitySettings;
  onClose: () => void;
}) {
  const t = useTranslations("attendanceEligibility.settings");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={t("description", { classes: settings.rule.classes.join(", ") })}
      confirmLabel={t("save")}
      schema={settingsFormSchema}
      invalidate={[ELIGIBILITY_KEYS.all]}
      errorNamespace="attendanceEligibility"
      errorSummary
      extra={(form) => ({ optional_classes: formList(form, "optional_classes") })}
      submit={(data) => saveSettings(api, settings, data)}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField
              label={t("startsOn")}
              name="starts_on"
              type="date"
              defaultValue={settings.starts_on}
              error={errors.starts_on}
              required
            />
            <TextField
              label={t("endsOn")}
              hint={t("endsOnHint")}
              name="ends_on"
              type="date"
              defaultValue={settings.ends_on}
              error={errors.ends_on}
              required
            />
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-semibold text-ink">{t("optionalClasses")}</legend>
            <p className="text-sm text-ink-muted">{t("optionalHint")}</p>
            {settings.rule.optional_classes.map((code) => (
              <label key={code} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  name="optional_classes"
                  value={code}
                  defaultChecked={settings.class_codes.includes(code)}
                  className="size-4"
                />
                {t("classLabel", { code })}
              </label>
            ))}
          </fieldset>
        </div>
      )}
    </ActionDialog>
  );
}

/** Record a condonation request for one student (FR-ATT-045, FR-ATT-046). */
function RecordDialog({
  student,
  settings,
  onClose,
}: {
  student: EligibilityStudent;
  settings: EligibilitySettings;
  onClose: () => void;
}) {
  const t = useTranslations("attendanceEligibility.record");
  const api = useBffClient("staff");
  const [reason, setReason] = useState("");
  const sensitive = settings.reasons.find((r) => r.code === reason)?.sensitive ?? false;
  const docs = useDocumentOptions(
    { purpose: "evidence", docType: null, status: "active" },
    null,
    "",
  );
  const name = student.student.full_name ?? student.student.admission_no ?? "";
  const evidence = useEvidenceUpload(api);
  const evidenceId = useId();
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title", { name })}
      description={t("description")}
      confirmLabel={t("save")}
      consequence={t("consequence")}
      schema={condonationFormSchema}
      invalidate={[ELIGIBILITY_KEYS.all]}
      errorNamespace="attendanceEligibility"
      errorSummary
      extra={(form) => {
        const input = form.elements.namedItem("evidence");
        const file = input instanceof HTMLInputElement ? input.files?.[0] : undefined;
        return {
          student_id: student.student.student_id,
          ...(file ? { evidence: file } : {}),
        };
      }}
      submit={async ({ evidence: file, ...data }, key) => {
        // FR-PHN-009: the scan goes up as evidence (Documents takes none), then the request
        // names it. The title says what it is for, never the illness.
        const documentId = file
          ? await evidence.upload(file, t("documentTitle"), () => undefined)
          : data.document_id;
        return recordCondonation(api, { ...data, document_id: documentId }, settings.reasons, key);
      }}
      onSuccess={onClose}
    >
      {(errors) => (
        <div className="space-y-4">
          <SelectField
            label={t("reason")}
            name="reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={t("choose")}
            options={settings.reasons.map((r) => ({ value: r.code, label: r.label }))}
            error={errors.reason}
            required
          />
          {sensitive ? (
            <Alert tone="info" title={t("sensitiveTitle")}>
              {t("sensitiveBody")}
            </Alert>
          ) : (
            <TextAreaField
              label={t("note")}
              hint={t("noteHint")}
              name="note"
              maxLength={300}
              rows={3}
              error={errors.note}
            />
          )}
          <Field
            id={evidenceId}
            label={t("document")}
            hint={t("documentHint")}
            error={errors.evidence}
          >
            {({ id, describedBy, invalid }) => (
              <input
                id={id}
                name="evidence"
                type="file"
                accept={EVIDENCE_ACCEPT}
                aria-describedby={describedBy}
                aria-invalid={invalid || undefined}
                className="block w-full text-sm file:mr-3 file:min-h-10 file:rounded-md file:border file:border-border-strong file:bg-surface file:px-3 file:py-2 file:font-semibold pointer-coarse:file:min-h-11"
              />
            )}
          </Field>
          <SelectField
            label={t("documentKept")}
            hint={docs.problem ?? t("documentKeptHint")}
            name="document_id"
            defaultValue=""
            placeholder={docs.ready ? t("noDocument") : t("loading")}
            options={docs.options}
            error={errors.document_id}
          />
          <TextField
            label={t("days")}
            hint={t("daysHint")}
            name="days_requested"
            inputMode="numeric"
            maxLength={3}
            error={errors.days_requested}
          />
        </div>
      )}
    </ActionDialog>
  );
}

/**
 * Board attendance eligibility (FT-07; FR-ATT-039..FR-ATT-044, FR-ATT-060): per Class X and XII
 * section the counts against the board's threshold, then one section's students with the days
 * counted, attended, %, the best % still possible at the cut-off and the days still needed.
 * Information only: never blocks an admit card or an exam. The A4 sheet prints from the API.
 * Without `?section=`, a caller who reaches exactly one section has it opened (FR-UX-SEL-001);
 * with several the list waits for a choice.
 */
export function EligibilityScreen({
  sectionId: requested,
  belowOnly,
}: {
  sectionId: string | null;
  belowOnly: boolean;
}) {
  const t = useTranslations("attendanceEligibility");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const can = useStaffCan();
  const manage = can(ELIGIBILITY_MANAGE);
  const [editing, setEditing] = useState(false);
  const [recording, setRecording] = useState<EligibilityStudent | null>(null);
  // FT-07 (FR-ATT-061): the students chosen for parent letters.
  const [issuing, setIssuing] = useState<readonly EligibilityStudent[] | null>(null);
  const overview = useQuery({
    queryKey: ELIGIBILITY_KEYS.overview,
    queryFn: () => eligibilityApi.overview(api),
    retry: false,
  });
  const yearId = overview.data?.academic_year_id ?? "";
  const reachable = overview.data?.sections ?? [];
  const sectionId =
    requested ?? (reachable.length === 1 ? (reachable[0]?.section.id ?? null) : null);
  const settings = useQuery({
    queryKey: ELIGIBILITY_KEYS.settings(yearId),
    queryFn: () => eligibilityApi.settings(api, yearId),
    enabled: yearId !== "",
    retry: false,
  });
  const section = useQuery({
    queryKey: ELIGIBILITY_KEYS.section(sectionId ?? "", belowOnly),
    queryFn: () => eligibilityApi.section(api, sectionId ?? "", belowOnly),
    enabled: sectionId !== null,
    retry: false,
  });
  const count = (value: number | null | undefined) => formatCount(value, locale) ?? "0";
  const date = (value: string) => formatDate(value) ?? value;
  const data = overview.data;
  const rule = settings.data?.rule;
  const dash = (
    <>
      <span aria-hidden="true">—</span>
      <span className="sr-only">{tc("notAvailable")}</span>
    </>
  );
  const percent = (value: number | null | undefined) => {
    const shown = percentText(value);
    return shown === null ? dash : `${shown}%`;
  };

  const sectionColumns: ColumnV2<EligibilitySectionSummary>[] = [
    {
      key: "section",
      stack: "title",
      header: t("colSection"),
      cell: (row) => <span className="font-semibold">{row.section.label}</span>,
    },
    {
      key: "students",
      numeric: true,
      header: t("colStudents"),
      cell: (r) => count(r.counts.students),
    },
    { key: "short", numeric: true, header: t("status.short"), cell: (r) => count(r.counts.short) },
    {
      key: "at_risk",
      numeric: true,
      header: t("status.at_risk"),
      cell: (r) => count(r.counts.at_risk),
    },
    { key: "watch", numeric: true, header: t("status.watch"), cell: (r) => count(r.counts.watch) },
    {
      key: "open",
      numeric: true,
      header: t("colRequests"),
      cell: (r) => count(r.counts.condonations_open),
    },
    {
      key: "actions",
      stack: "actions",
      header: tc("actions"),
      className: "print:hidden",
      cell: (row) => (
        <Link
          href={`/attendance-eligibility?section=${row.section.id}`}
          className={`${linkClass} whitespace-nowrap`}
          aria-current={row.section.id === sectionId ? "true" : undefined}
        >
          {t("openSection")}
          <span className="sr-only">: {row.section.label}</span>
        </Link>
      ),
    },
  ];

  const studentColumns: ColumnV2<EligibilityStudent>[] = [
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
            {row.student.roll_no ? t("roll", { roll: row.student.roll_no }) : null}
            {row.student.roll_no && row.student.admission_no ? " · " : null}
            {row.student.admission_no ? (
              <span className="font-mono">{row.student.admission_no}</span>
            ) : null}
          </span>
        </span>
      ),
    },
    {
      key: "days",
      numeric: true,
      header: t("colDays"),
      cell: (row) =>
        t("attendedOf", { attended: count(row.attended), counted: count(row.counted_days) }),
    },
    { key: "percent", numeric: true, header: t("colPercent"), cell: (row) => percent(row.percent) },
    {
      key: "best",
      numeric: true,
      header: t("colBest"),
      cell: (row) => percent(row.max_percent),
    },
    {
      key: "needed",
      numeric: true,
      header: t("colNeeded"),
      cell: (row) => (row.days_needed === null ? dash : count(row.days_needed)),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => (
        <span className="flex flex-col items-start gap-1">
          <EligibilityBadge status={row.status} />
          {row.beyond_relaxation ? (
            <span className="text-xs text-ink-muted">{t("beyondRelaxation")}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "condonation",
      header: t("colCondonation"),
      cell: (row) =>
        row.condonation ? (
          <Link href="/attendance-eligibility/condonations" className={linkClass}>
            {t(`condonationStatus.${row.condonation.status}`)}
            <span className="sr-only">: {row.student.full_name}</span>
          </Link>
        ) : manage && settings.data && (row.status === "short" || row.status === "at_risk") ? (
          <Button size="sm" variant="secondary" onClick={() => setRecording(row)}>
            {t("recordRequest")}
            <span className="sr-only">: {row.student.full_name}</span>
          </Button>
        ) : (
          <span className="text-ink-muted">{t("noRequest")}</span>
        ),
    },
  ];

  const current = section.data;

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: t("crumbHome"), href: "/" }, { label: t("title") }]}
        actions={
          <div className="flex flex-wrap gap-2">
            <Link href="/attendance-eligibility/condonations" className={printClass}>
              <Icon name="clipboard" className="size-4" />
              {t("registerLink")}
            </Link>
            <Link href="/attendance-eligibility/letters" className={printClass}>
              <Icon name="clipboard" className="size-4" />
              {t("letters.registerLink")}
            </Link>
            {manage && settings.data ? (
              <Button variant="secondary" onClick={() => setEditing(true)}>
                {t("settings.open")}
              </Button>
            ) : null}
          </div>
        }
      />

      <Alert tone="info" title={t("infoTitle")}>
        {t("infoBody")}
      </Alert>

      {rule && !rule.verified ? (
        <Alert tone="warning" title={t("unverifiedTitle")}>
          <p>
            {t("unverifiedBody", {
              threshold: rule.threshold_percent,
              relaxation: rule.relaxation_points,
            })}
          </p>
          <details className="mt-2 print:hidden">
            <summary className="cursor-pointer font-semibold">{t("sources")}</summary>
            <p className="mt-1 text-sm">{rule.source_note}</p>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-sm break-all">
              {rule.sources.map((url) => (
                <li key={url}>
                  <a href={url} target="_blank" rel="noopener noreferrer" className="underline">
                    {url}
                  </a>
                </li>
              ))}
            </ul>
          </details>
        </Alert>
      ) : null}

      {overview.isError ? (
        <ApiErrorAlert error={overview.error} namespace="attendanceEligibility" />
      ) : overview.isPending ? (
        <LoadingState label={tc("loading")} rows={3} />
      ) : !data?.applies ? (
        <EmptyState icon="info" title={t("notAppliedTitle")} body={t("notAppliedBody")} />
      ) : (
        <section aria-labelledby="eligibility-summary" className="space-y-3">
          <h2 id="eligibility-summary" className="sr-only">
            {t("summaryTitle")}
          </h2>
          <p className="text-sm text-ink-muted">
            {t("window", {
              start: date(data.starts_on),
              end: date(data.ends_on),
              counted: date(data.counted_to),
              threshold: data.threshold_percent,
            })}
            {data.calendar_set_up ? null : ` ${t("noCalendar")}`}
          </p>
          <div className="grid gap-3 sm:grid-cols-3">
            <KpiCard
              label={t("status.short")}
              value={count(data.totals.short)}
              unavailableLabel={tc("notAvailable")}
              aside={<EligibilityBadge status="short" />}
            />
            <KpiCard
              label={t("status.at_risk")}
              value={count(data.totals.at_risk)}
              unavailableLabel={tc("notAvailable")}
              aside={<EligibilityBadge status="at_risk" />}
            />
            <KpiCard
              label={t("status.watch")}
              value={count(data.totals.watch)}
              unavailableLabel={tc("notAvailable")}
              aside={<EligibilityBadge status="watch" />}
            />
          </div>
          {data.sections.length === 0 ? (
            <EmptyState icon="users" title={t("noSectionsTitle")} body={t("noSectionsBody")} />
          ) : (
            <Block title={t("sectionsTitle")}>
              <DataTableV2
                id="eligibility-sections"
                stacked
                caption={t("sectionsTitle")}
                captionHidden
                columns={sectionColumns}
                state={{ status: "ready", data: data.sections }}
                rowKey={(row) => row.section.id}
                emptyTitle={t("noSectionsTitle")}
              />
            </Block>
          )}
        </section>
      )}

      {sectionId ? (
        <Block
          title={t("studentsTitle", { section: current?.section.label ?? t("section") })}
          hint={belowOnly ? t("belowHint") : t("allHint")}
          actions={
            current?.applies ? (
              <div className="flex flex-wrap items-center gap-3 print:hidden">
                <Link
                  href={`/attendance-eligibility?section=${sectionId}${belowOnly ? "" : "&below=1"}`}
                  className={linkClass}
                >
                  {belowOnly ? t("showAll") : t("showBelow")}
                </Link>
                <a
                  href={sheetHref(sectionId, belowOnly)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={printClass}
                >
                  <Icon name="printer" className="size-4" />
                  {belowOnly ? t("printBelow") : t("printAll")}
                </a>
              </div>
            ) : null
          }
        >
          {section.isError ? (
            <ApiErrorAlert error={section.error} namespace="attendanceEligibility" />
          ) : current && !current.applies ? (
            <Alert tone="info" title={t("sectionNotAppliedTitle")}>
              {t("sectionNotAppliedBody")}
            </Alert>
          ) : (
            <DataTableV2
              id="eligibility-students"
              stacked
              caption={t("studentsTitle", { section: current?.section.label ?? t("section") })}
              captionHidden
              columns={studentColumns}
              state={
                section.isPending
                  ? { status: "loading" }
                  : { status: "ready", data: current?.students ?? [] }
              }
              rowKey={(row) => row.student.student_id}
              emptyTitle={belowOnly ? t("noneBelow") : t("noStudents")}
              onRetry={() => void section.refetch()}
              {...(manage && current?.applies
                ? {
                    selection: {
                      rowLabel: (row: EligibilityStudent) =>
                        t("letters.selectStudent", {
                          name: row.student.full_name ?? row.student.admission_no ?? "",
                        }),
                      actions: (selected: readonly EligibilityStudent[]) => (
                        <Button size="sm" onClick={() => setIssuing(selected)}>
                          {t("letters.issue.open", { count: selected.length })}
                        </Button>
                      ),
                    },
                  }
                : {})}
            />
          )}
        </Block>
      ) : null}

      {editing && settings.data ? (
        <SettingsDialog settings={settings.data} onClose={() => setEditing(false)} />
      ) : null}
      {issuing && current ? (
        <IssueLettersDialog
          sectionId={current.section.id}
          sectionLabel={current.section.label}
          students={issuing}
          onClose={() => setIssuing(null)}
        />
      ) : null}
      {recording && settings.data ? (
        <RecordDialog
          student={recording}
          settings={settings.data}
          onClose={() => setRecording(null)}
        />
      ) : null}
    </div>
  );
}
