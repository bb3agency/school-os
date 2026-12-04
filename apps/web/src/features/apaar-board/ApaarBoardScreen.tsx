"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useId, type ReactNode } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { cardClasses } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { HeroFigure } from "@/components/ui/HeroFigure";
import { Icon, type IconName } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { KpiCard } from "@/components/ui/StatCard";
import { Value } from "@/components/ui/Value";
import { useSectionOptions } from "@/features/findings/data";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatCount } from "@/lib/format";
import {
  ACTION_PERMISSIONS,
  APAAR_BOARD_KEYS,
  actionLink,
  apaarBoardApi,
  coverageShare,
  printHref,
  type ApaarBoardReason,
  type ApaarBoardSection,
  type ApaarBoardStatus,
  type ApaarBoardStudent,
} from "./data";

const STATUS_TONE: Record<ApaarBoardStatus, BadgeTone> = {
  blocked: "danger",
  check: "warning",
  refused: "neutral",
  ready: "success",
};
const STATUS_ICON: Record<ApaarBoardStatus, IconName> = {
  blocked: "alert",
  check: "clipboard",
  refused: "users",
  ready: "checkCircle",
};

/** Whether the form would take the student; an icon per status, never colour alone. */
export function BoardStatusBadge({ status }: { status: ApaarBoardStatus }) {
  const t = useTranslations("apaarBoard.status");
  return (
    <Badge tone={STATUS_TONE[status]}>
      <Icon name={STATUS_ICON[status]} className="size-3.5" />
      {t(status)}
    </Badge>
  );
}

const linkClass =
  "inline-flex min-h-6 items-center font-semibold text-primary underline-offset-4 hover:underline";

type Translate = ReturnType<typeof useTranslations<"apaarBoard">>;
const ATTRIBUTES = ["full_name", "dob", "gender", "apaar_id"] as const;
const FORMS = ["cbse-registration", "cbse-loc"] as const;

/** A known attribute's plain name; other keys as they are (the API names attributes only). */
function attributeLabel(t: Translate, key: string): string {
  const known = ATTRIBUTES.find((a) => a === key);
  return known ? t(`attribute.${known}`) : key;
}

function formLabel(t: Translate, key: string): string {
  const known = FORMS.find((f) => f === key);
  return known ? t(`form.${known}`) : key;
}

/** One reason with who acts, the next action and the links to the existing fix flows. */
function ReasonItem({ reason, student }: { reason: ApaarBoardReason; student: ApaarBoardStudent }) {
  const t = useTranslations("apaarBoard");
  const can = useStaffCan();
  const name = student.student.display_name ?? "";
  const links = reason.actions.flatMap((action) => {
    const needed = ACTION_PERMISSIONS[action];
    if (needed.length > 0 && !can(needed)) return [];
    const link = actionLink(action, student.student.id, reason);
    if (!link) return [];
    const label = (
      <>
        {t(`action.${action}`)}
        <span className="sr-only">: {name}</span>
      </>
    );
    return [
      link.external ? (
        <a
          key={action}
          href={link.href}
          target="_blank"
          rel="noopener noreferrer"
          className={linkClass}
        >
          {label}
        </a>
      ) : (
        <Link key={action} href={link.href} className={linkClass}>
          {label}
        </Link>
      ),
    ];
  });
  return (
    <li className="space-y-0.5">
      <span className="block font-semibold text-ink">{t(`reason.${reason.code}.label`)}</span>
      <span className="block text-sm text-ink-muted">
        {t(`reason.${reason.code}.next`)}{" "}
        <span className="whitespace-nowrap">{t("who", { owner: t(`owner.${reason.owner}`) })}</span>
      </span>
      {reason.attributes.length > 0 && reason.code !== "apaar_id_unverified" ? (
        <span className="block text-sm text-ink-muted">
          {t("fields", {
            fields: reason.attributes.map((a) => attributeLabel(t, a)).join(", "),
          })}
        </span>
      ) : null}
      {links.length > 0 ? (
        <span className="flex flex-wrap gap-x-4 gap-y-1 text-sm print:hidden">{links}</span>
      ) : null}
    </li>
  );
}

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

/**
 * APAAR on board forms (FR-APC-008..FR-APC-020): per section of Classes IX-XII whose board form
 * asks for the APAAR ID, how many students have one and which students the form would reject
 * today, each with the reason, who acts and the existing fix flow. Refusals are shown as
 * refusals, never as a gap to chase. Read only; the A4 list prints from the API.
 */
export function ApaarBoardScreen({ sectionId }: { sectionId: string | null }) {
  const t = useTranslations("apaarBoard");
  const tr = useTranslations("readiness");
  const tf = useTranslations("findings");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const { sections } = useSectionOptions();
  const summary = useQuery({
    queryKey: APAAR_BOARD_KEYS.summary,
    queryFn: () => apaarBoardApi.summary(api),
    retry: false,
  });
  const section = useQuery({
    queryKey: APAAR_BOARD_KEYS.section(sectionId ?? ""),
    queryFn: () => apaarBoardApi.section(api, sectionId ?? ""),
    enabled: sectionId !== null,
    retry: false,
  });
  const count = (value: number | null | undefined) => formatCount(value, locale) ?? "0";
  const sectionLabel = (id: string) => sections.find((s) => s.id === id)?.label ?? tr("section");
  const data = summary.data;
  const totals = data?.totals;
  const share =
    totals && totals.students > 0
      ? new Intl.NumberFormat("en-IN", { style: "percent", maximumFractionDigits: 0 }).format(
          coverageShare(totals),
        )
      : null;

  const sectionColumns: ColumnV2<ApaarBoardSection>[] = [
    {
      key: "section",
      stack: "title",
      header: tr("colSection"),
      cell: (row) => (
        <span className="block">
          <span className="block font-semibold">{sectionLabel(row.section_id)}</span>
          <span className="block text-xs text-ink-muted">{formLabel(t, row.form_code)}</span>
        </span>
      ),
    },
    {
      key: "students",
      numeric: true,
      header: t("colStudents"),
      cell: (row) => count(row.students),
    },
    {
      key: "with",
      numeric: true,
      header: t("colWithId"),
      cell: (row) => count(row.with_apaar_id),
    },
    {
      key: "blocked",
      numeric: true,
      header: t("status.blocked"),
      cell: (row) => count(row.blocked),
    },
    { key: "check", numeric: true, header: t("status.check"), cell: (row) => count(row.check) },
    {
      key: "refused",
      numeric: true,
      header: t("status.refused"),
      cell: (row) => count(row.refused),
    },
    {
      key: "open",
      stack: "actions",
      header: tc("actions"),
      className: "print:hidden",
      cell: (row) => (
        <Link
          href={`/findings/readiness/apaar-board?section=${row.section_id}`}
          className={`${linkClass} whitespace-nowrap`}
          aria-current={row.section_id === sectionId ? "true" : undefined}
        >
          {t("openSection")}
          <span className="sr-only">: {sectionLabel(row.section_id)}</span>
        </Link>
      ),
    },
  ];

  const studentColumns: ColumnV2<ApaarBoardStudent>[] = [
    {
      key: "student",
      stack: "title",
      header: tf("colStudent"),
      cell: (row) => (
        <span className="block min-w-36">
          <span className="block font-semibold">
            <Value>{row.student.display_name}</Value>
          </span>
          {row.student.admission_no ? (
            <span className="block font-mono text-xs text-ink-muted">
              {tf("admissionNo", { number: row.student.admission_no })}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => <BoardStatusBadge status={row.status} />,
    },
    {
      key: "reasons",
      header: t("colReasons"),
      className: "min-w-72",
      cell: (row) =>
        row.reasons.length > 0 ? (
          <ul className="space-y-2">
            {row.reasons.map((reason) => (
              <ReasonItem key={`${reason.code}:${reason.owner}`} reason={reason} student={row} />
            ))}
          </ul>
        ) : (
          <span className="text-ink-muted">{t("nothingToDo")}</span>
        ),
    },
  ];

  const current = section.data;

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[
          { label: tf("crumbHome"), href: "/" },
          { label: tr("title"), href: "/findings/readiness?profile=apaar" },
          { label: t("title") },
        ]}
        actions={
          data && data.sections.length > 0 ? (
            <a
              href={printHref(null)}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-2 text-sm font-semibold text-ink hover:bg-surface-muted"
            >
              <Icon name="printer" className="size-4" />
              {t("printAll")}
            </a>
          ) : null
        }
      />

      {data && !data.verified ? (
        <Alert tone="warning" title={t("unverifiedTitle")}>
          <p>{t("unverifiedBody")}</p>
          <details className="mt-2 print:hidden">
            <summary className="cursor-pointer font-semibold">{tr("sources")}</summary>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-sm break-all">
              {data.source.map((url) =>
                url.startsWith("https://") ? (
                  <li key={url}>
                    <a href={url} target="_blank" rel="noopener noreferrer" className="underline">
                      {url}
                    </a>
                  </li>
                ) : (
                  <li key={url}>{url}</li>
                ),
              )}
            </ul>
          </details>
        </Alert>
      ) : null}

      <Alert tone="info" title={t("refusalTitle")}>
        {t("refusalBody")}
      </Alert>

      {summary.isError ? (
        <ApiErrorAlert error={summary.error} />
      ) : summary.isPending ? (
        <LoadingState label={tc("loading")} rows={3} />
      ) : (
        <section aria-labelledby="apaar-board-summary" className="space-y-3">
          <h2 id="apaar-board-summary" className="sr-only">
            {t("summaryTitle")}
          </h2>
          <div className="grid gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
            <div
              role="group"
              aria-labelledby="apaar-board-share"
              className={cardClasses({ padding: "md" })}
            >
              <HeroFigure
                labelId="apaar-board-share"
                label={t("shareLabel")}
                value={
                  share ?? (
                    <>
                      <span aria-hidden="true">—</span>
                      <span className="sr-only">{tc("notAvailable")}</span>
                    </>
                  )
                }
              />
              {totals ? (
                <p className="mt-2 text-sm text-ink-muted">
                  {t("withIdOf", {
                    with: count(totals.with_apaar_id),
                    students: count(totals.students),
                  })}
                </p>
              ) : null}
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <KpiCard
                label={t("status.blocked")}
                value={count(totals?.blocked)}
                unavailableLabel={tc("notAvailable")}
                aside={<BoardStatusBadge status="blocked" />}
              />
              <KpiCard
                label={t("status.check")}
                value={count(totals?.check)}
                unavailableLabel={tc("notAvailable")}
                aside={<BoardStatusBadge status="check" />}
              />
              <KpiCard
                label={t("status.refused")}
                value={count(totals?.refused)}
                unavailableLabel={tc("notAvailable")}
                aside={<BoardStatusBadge status="refused" />}
              />
            </div>
          </div>
          {data && data.reasons.length > 0 ? (
            <Block title={t("reasonsTitle")}>
              <ul className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
                {data.reasons.map((reason) => (
                  <li key={reason.code} className="flex justify-between gap-3">
                    <span>{t(`reason.${reason.code}.label`)}</span>
                    <span className="num font-semibold">{count(reason.students)}</span>
                  </li>
                ))}
              </ul>
            </Block>
          ) : null}
          {data && data.not_applicable.length > 0 ? (
            <ul className="space-y-1 text-sm text-ink-muted">
              {data.not_applicable.map((item) => (
                <li key={item.board}>
                  {t("notApplicable", {
                    board: item.board,
                    classes: item.classes.join(", "),
                  })}{" "}
                  {item.note}
                </li>
              ))}
            </ul>
          ) : null}
          {data && data.sections.length === 0 ? (
            <EmptyState
              icon="checkCircle"
              title={t("noSectionsTitle")}
              body={t("noSectionsBody")}
            />
          ) : (
            <Block title={t("sectionsTitle")} hint={t("sectionsHint")}>
              <DataTableV2
                id="apaar-board-sections"
                stacked
                caption={t("sectionsTitle")}
                captionHidden
                columns={sectionColumns}
                state={{ status: "ready", data: data?.sections ?? [] }}
                rowKey={(row) => row.section_id}
                emptyTitle={t("noSectionsTitle")}
              />
            </Block>
          )}
        </section>
      )}

      {sectionId ? (
        <Block
          title={t("studentsTitle", { section: sectionLabel(sectionId) })}
          hint={current?.required === false ? undefined : t("studentsHint")}
          actions={
            current?.required ? (
              <a
                href={printHref(sectionId)}
                target="_blank"
                rel="noopener noreferrer"
                className="text-sm font-semibold text-primary underline print:hidden"
              >
                {t("printSection")}
              </a>
            ) : null
          }
        >
          {section.isError ? (
            <ApiErrorAlert error={section.error} />
          ) : current && !current.required ? (
            <Alert tone="info" title={t("notRequiredTitle")}>
              {current.note}
            </Alert>
          ) : (
            <DataTableV2
              id="apaar-board-students"
              stacked
              caption={t("studentsTitle", { section: sectionLabel(sectionId) })}
              captionHidden
              columns={studentColumns}
              state={
                section.isPending
                  ? { status: "loading" }
                  : { status: "ready", data: current?.students ?? [] }
              }
              rowKey={(row) => row.student.id}
              emptyTitle={t("noStudents")}
              onRetry={() => void section.refetch()}
            />
          )}
        </Block>
      ) : null}
    </div>
  );
}

/**
 * The readiness page's entry line (FR-APC-018): "APAAR on board forms: 12 students would block
 * the form" with a link to the list. Shown only when the school has a board class that asks for
 * the APAAR ID in the reader's reach.
 */
export function ApaarBoardLine() {
  const t = useTranslations("apaarBoard");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const summary = useQuery({
    queryKey: APAAR_BOARD_KEYS.summary,
    queryFn: () => apaarBoardApi.summary(api),
    retry: false,
  });
  const data = summary.data;
  if (!data?.sections?.length) return null;
  const count = (value: number) => formatCount(value, locale) ?? "0";
  return (
    <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-ink print:hidden">
      <span>
        {t("line", {
          blocked: count(data.totals.blocked),
          refused: count(data.totals.refused),
        })}
      </span>
      <Link href="/findings/readiness/apaar-board" className={linkClass}>
        {t("openList")}
      </Link>
    </p>
  );
}
