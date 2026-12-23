"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useId, type ReactNode } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { FilterToolbar } from "@/components/form/FilterToolbar";
import { Alert } from "@/components/ui/Alert";
import { Button, ButtonLink } from "@/components/ui/Button";
import { FilterChips, type FilterChip } from "@/components/ui/FilterChips";
import { Icon } from "@/components/ui/Icon";
import { LoadMore } from "@/components/ui/LoadMore";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { Link, useRouter } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { toLoadable, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatCount, formatDateTime } from "@/lib/format";
import { useInstantFilters } from "@/lib/use-instant-filters";
import {
  attributeLabel,
  DQ_KEYS,
  profileLabel,
  ruleText,
  useAttributes,
  useProfiles,
  useRules,
  useSectionOptions,
} from "./data";
import { useFindingPages } from "./finding-pages";
import { DecideTogether } from "./DecideTogether";
import {
  findingHref,
  findingsHref,
  hasCustomStatus,
  parseFindingFilters,
  type FindingFilterKey,
  type FindingFilters,
} from "./filters";
import { FindingStatusBadge, FindingValues, SeverityBadge } from "./parts";
import { RunChecksDialog } from "./RunChecks";
import {
  FINDING_STATUSES,
  isMatchClass,
  isUnresolved,
  MATCH_CLASSES,
  pick,
  RULE_IDS,
  SEVERITIES,
  type Finding,
  type Severity,
} from "./types";

function Checkbox({
  name,
  value,
  label,
  defaultChecked,
}: {
  name: string;
  value: string;
  label: string;
  defaultChecked: boolean;
}) {
  return (
    <label className="inline-flex min-h-8 items-center gap-2 text-sm">
      <input
        type="checkbox"
        name={name}
        value={value}
        defaultChecked={defaultChecked}
        className="size-4 accent-action"
      />
      {label}
    </label>
  );
}

/** One group of the list (blockers, warnings): an h2 that names the region around the table. */
function FindingGroup({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children: (heading: ReactNode) => ReactNode;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId}>
      {children(
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h2 id={headingId} className="text-lg font-semibold text-ink">
            {title}
          </h2>
          {hint ? <p className="text-sm text-ink-muted">{hint}</p> : null}
        </div>,
      )}
    </section>
  );
}

/** What the filter form holds, as the list reads it from the address. */
function filtersFromForm(form: HTMLFormElement, now: FindingFilters): FindingFilters {
  const data = new FormData(form);
  const text = (name: string) =>
    data.getAll(name).filter((v): v is string => typeof v === "string");
  return {
    ...parseFindingFilters({
      status: text("status"),
      rule_id: text("rule_id"),
      profile_key: text("profile_key"),
      section_id: text("section_id"),
      match_class: text("match_class"),
    }),
    severity: now.severity,
    studentId: now.studentId,
    byStudent: now.byStudent,
  };
}

/** A saved view: fixed words and ids of classes and checks, never a student (SEC-008). */
function viewValues(filters: FindingFilters): Record<string, string> {
  return {
    ...(hasCustomStatus(filters) ? { status: filters.status.join(",") } : {}),
    ...(filters.severity.length > 0 ? { severity: filters.severity.join(",") } : {}),
    ...(filters.ruleId ? { rule_id: filters.ruleId } : {}),
    ...(filters.profileKey ? { profile_key: filters.profileKey } : {}),
    ...(filters.sectionId ? { section_id: filters.sectionId } : {}),
    ...(filters.matchClass ? { match_class: filters.matchClass } : {}),
    ...(filters.byStudent ? { order: "student" } : {}),
  };
}

/**
 * Findings list (US-501, US-502; FR-DQ-006): summary counts, filters in the URL (the active
 * ones as removable chips), blockers separated from and shown before warnings, the
 * conflicting values (masked where sensitive) with their sources, the explanation in the
 * reader's language and the suggested correction. Prints on A4.
 */
export function FindingsScreen({ filters }: { filters: FindingFilters }) {
  const t = useTranslations("findings");
  const tc = useTranslations("common");
  const ttable = useTranslations("ui.table");
  const tsev = useTranslations("findings.severity");
  const tstatus = useTranslations("findings.status");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const can = useStaffCan();
  const router = useRouter();
  const rules = useRules();
  const profiles = useProfiles();
  const attributes = useAttributes();
  const { sections } = useSectionOptions();

  const summary = useQuery({
    queryKey: [...DQ_KEYS.summary, filters.profileKey, filters.sectionId],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/dq/summary", {
          params: {
            query: {
              ...(filters.profileKey ? { profile_key: filters.profileKey } : {}),
              ...(filters.sectionId ? { section_ids: [filters.sectionId] } : {}),
            },
          },
        }),
      ),
    retry: false,
  });

  const findings = useFindingPages(filters);

  const rows = findings.data?.pages.flatMap((one) => one.data) ?? [];
  const state = toLoadable({
    isPending: findings.isPending,
    // A failed next page keeps the rows shown; its error sits by Show more (as XO-05).
    isError: findings.isError && !findings.isFetchNextPageError,
    isLoadingError: findings.isLoadingError,
    error: findings.error,
    data: rows,
  });
  const blockers = rows.filter((row) => row.blocker);
  const others = rows.filter((row) => !row.blocker);
  const count = (value: number | null | undefined) => formatCount(value, locale);

  const severityColumn: ColumnV2<Finding> = {
    key: "severity",
    stack: "field",
    header: t("colSeverity"),
    cell: (row) => <SeverityBadge severity={row.severity} />,
  };
  const columns: ColumnV2<Finding>[] = [
    {
      key: "student",
      stack: "title",
      header: t("colStudent"),
      hideable: false,
      // The row's one link, stretched over the row (as in the student list).
      cell: (row) => (
        <span className="block min-w-40">
          <Link
            href={findingHref(row.id, filters)}
            className="inline-block min-h-6 font-semibold break-anywhere text-primary underline-offset-4 after:absolute after:inset-0 hover:underline"
          >
            {row.student.display_name ?? t("unnamedStudent")}
            <span className="sr-only">: {row.rule_id}</span>
          </Link>
          {row.student.class_section ? (
            <span className="block text-xs font-semibold text-ink">
              {t("classSection", { section: row.student.class_section })}
            </span>
          ) : null}
          {row.student.admission_no ? (
            <span className="block max-w-56 font-mono text-xs break-all text-ink-muted">
              {t("admissionNo", { number: row.student.admission_no })}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "explanation",
      stack: "wide",
      header: t("colExplanation"),
      className: "min-w-72",
      cell: (row) => (
        <span className="block space-y-0.5" lang={locale}>
          <span className="block font-semibold text-ink">
            <Value>{attributeLabel(attributes.data, row.attribute_key, locale)}</Value>
            <span className="ms-2 font-mono text-xs font-normal text-ink-muted">{row.rule_id}</span>
          </span>
          <span className="block">{pick(row.explanation, locale)}</span>
          {/* The kind in a few words, so sixty rows can be scanned; the page says it in full. */}
          {isMatchClass(row.match_class) ? (
            <span className="block text-ink-muted">{t(`nameKind.${row.match_class}`)}</span>
          ) : null}
          {row.routes[0] ? (
            <span className="block text-ink-muted">
              {t("suggestedFix", { route: pick(row.routes[0], locale) })}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "values",
      stack: "wide",
      header: t("colValues"),
      className: "min-w-64",
      cell: (row) => <FindingValues values={row.values} attributes={attributes.data} />,
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => <FindingStatusBadge status={row.status} />,
    },
  ];

  const activeRule = filters.ruleId ? ruleText(rules.data, filters.ruleId, locale) : null;
  const ruleValue = filters.ruleId
    ? `${filters.ruleId}${activeRule ? ` · ${activeRule}` : ""}`
    : null;
  const profileValue = profileLabel(profiles.data, filters.profileKey, locale);
  const sectionValue = filters.sectionId
    ? (sections.find((s) => s.id === filters.sectionId)?.label ?? null)
    : null;
  const kindValue = filters.matchClass ? t(`nameKind.${filters.matchClass}`) : null;
  const filterSummary = [
    filters.status.map((status) => tstatus(status)).join(", "),
    filters.severity.length > 0 ? filters.severity.map((s) => tsev(s)).join(", ") : null,
    ruleValue,
    profileValue,
    sectionValue,
    kindValue,
  ]
    .filter(Boolean)
    .join(" · ");

  // The filters in the URL as chips; removing one opens the list without it (docs/17 §4.3).
  const chips: FilterChip[] = [
    ...(hasCustomStatus(filters)
      ? [
          {
            id: "status",
            label: t("filterStatus"),
            value: filters.status.map((status) => tstatus(status)).join(", "),
          },
        ]
      : []),
    ...(filters.severity.length > 0
      ? [
          {
            id: "severity",
            label: t("filterSeverity"),
            value: filters.severity.map((s) => tsev(s)).join(", "),
          },
        ]
      : []),
    ...(ruleValue ? [{ id: "rule_id", label: t("filterRule"), value: ruleValue }] : []),
    ...(filters.profileKey
      ? [
          {
            id: "profile_key",
            label: t("filterProfile"),
            value: profileValue ?? filters.profileKey,
          },
        ]
      : []),
    ...(filters.sectionId
      ? [{ id: "section_id", label: t("filterSection"), value: sectionValue ?? t("chipSection") }]
      : []),
    ...(kindValue ? [{ id: "match_class", label: t("filterNameKind"), value: kindValue }] : []),
    ...(filters.studentId
      ? [{ id: "student_id", label: t("colStudent"), value: t("chipOneStudent") }]
      : []),
  ];
  const removeChip = (id: string) => router.push(findingsHref(filters, id as FindingFilterKey));
  const clearFilters = () => router.push("/findings");

  // One severity at a time (a link with several severity= parameters shows "All" here).
  const { shown, apply } = useInstantFilters(filters, (next) => findingsHref(next));
  const severityValue = shown.severity.length === 1 ? (shown.severity[0] ?? "") : "";
  // The summary counts the unresolved problems of the chosen submission and section; beside any
  // other filter its numbers would not be those of this list.
  const countsMatch =
    summary.data !== undefined &&
    !filters.studentId &&
    !filters.ruleId &&
    !filters.matchClass &&
    !hasCustomStatus(filters);
  const severityCount = (severity: Severity) =>
    countsMatch ? (summary.data?.by_severity[severity] ?? null) : null;
  const lastRun = formatDateTime(summary.data?.last_run?.finished_at ?? null);
  // FR-DDA-350: with more pages than are shown, the rows are not the list. A heading then says
  // the summary's number where it counts this list, else no number.
  const partial = findings.hasNextPage;
  const inFilter = (severity: Severity) =>
    filters.severity.length === 0 || filters.severity.includes(severity);
  const total = (severities: readonly Severity[]) =>
    countsMatch && summary.data
      ? severities.filter(inFilter).reduce((sum, s) => sum + (summary.data.by_severity[s] ?? 0), 0)
      : null;
  const otherSeverities = SEVERITIES.filter((severity) => severity !== "blocker");
  const blockerCount = partial ? total(["blocker"]) : blockers.length;
  const warningCount = partial ? total(otherSeverities) : others.length;
  const allCount = partial ? total(SEVERITIES) : rows.length;
  // Blockers are listed first, so no warning among the rows shown does not mean there is none.
  const warningsLater = partial && warningCount !== 0 && otherSeverities.some(inFilter);

  const groupTable = (
    id: string,
    caption: string,
    data: readonly Finding[],
    empty: string,
    heading: ReactNode,
    withSeverity: boolean,
    together = false,
  ) => (
    <DataTableV2
      id={id}
      stacked
      toolbar={heading}
      caption={caption}
      captionHidden
      columns={withSeverity ? [severityColumn, ...columns] : columns}
      state={{ status: "ready", data }}
      rowKey={(row) => row.id}
      emptyTitle={empty}
      {...(together && mayDecide
        ? {
            selection: {
              rowLabel: (row: Finding) =>
                t("together.select", {
                  student: row.student.display_name ?? t("unnamedStudent"),
                  rule: row.rule_id,
                }),
              actions: (selected: readonly Finding[], clear: () => void) => (
                <DecideTogether selected={selected} onDone={clear} />
              ),
            },
          }
        : {})}
    />
  );
  const open = (next: FindingFilters) => router.push(findingsHref(next));
  // FR-FIT-065: warnings may be decided together; each blocker needs its own look.
  const mayDecide = can("dq.findings.resolve") || can("dq.findings.waive");
  const togetherHere = others.some((row) => isUnresolved(row.status));

  const loadMore = (
    <LoadMore
      shown={rows.length}
      hasMore={findings.hasNextPage}
      loading={findings.isFetchingNextPage}
      error={findings.isFetchNextPageError ? findings.error : null}
      errorNamespace="findings"
      onMore={() => void findings.fetchNextPage()}
    />
  );

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: t("crumbHome"), href: "/" }, { label: t("title") }]}
        actions={
          <>
            {can("dq.findings.resolve") ? (
              <RunChecksDialog defaultProfile={filters.profileKey} />
            ) : null}
            <ButtonLink href="/findings/rules" variant="secondary">
              {t("rulesLink")}
            </ButtonLink>
            <Button variant="secondary" onClick={() => window.print()}>
              <Icon name="printer" className="size-4" />
              {t("print")}
            </Button>
          </>
        }
      />
      <p className="hidden text-sm print:block" suppressHydrationWarning>
        {t("printedAt", { time: formatDateTime(new Date().toISOString()) ?? "" })} · {filterSummary}
      </p>

      {summary.isError ? (
        <Alert tone="warning">{t("summaryUnavailable")}</Alert>
      ) : (
        <MetricRow
          label={t("summaryTitle")}
          unavailableLabel={tc("notAvailable")}
          items={[
            { id: "blockers", label: t("summaryBlockers"), value: count(summary.data?.blockers) },
            {
              id: "students",
              label: t("summaryStudents"),
              value: count(summary.data?.students_with_blockers),
            },
            { id: "warnings", label: t("summaryWarnings"), value: count(summary.data?.warnings) },
            {
              id: "last",
              label: t("summaryLastRun"),
              value: summary.data ? (lastRun ?? t("neverRun")) : null,
            },
          ]}
        />
      )}

      <div
        className="min-w-0 rounded-xl border border-border bg-surface print:hidden"
        data-print="hide"
      >
        <div className="space-y-3 px-3 py-3 sm:px-4">
          {/* One press shows one severity: the filter people use most needs no "Apply". */}
          <SegmentedControl
            name="severity"
            legend={t("filterSeverity")}
            size="sm"
            value={severityValue}
            onValueChange={(value) =>
              apply({ ...filters, severity: value ? [value as Severity] : [] })
            }
            options={[
              { value: "", label: tc("all") },
              ...SEVERITIES.map((severity) => {
                const found = severityCount(severity);
                return {
                  value: severity,
                  label:
                    found === null ? (
                      tsev(severity)
                    ) : (
                      <span>
                        {tsev(severity)} <span className="num ms-0.5">{count(found)}</span>
                      </span>
                    ),
                };
              }),
            ]}
          />
          <SegmentedControl
            name="order"
            legend={t("order.legend")}
            size="sm"
            value={shown.byStudent ? "student" : "severity"}
            onValueChange={(value) => apply({ ...filters, byStudent: value === "student" })}
            options={[
              { value: "severity", label: t("order.severity") },
              { value: "student", label: t("order.student") },
            ]}
          />
          <FilterToolbar
            label={t("filtersTitle")}
            // The boxes keep their starting values: new URL filters (a removed chip) start them
            // again, so "Apply" never brings back a filter that was removed (FR-UX-OFF-004).
            formKey={findingsHref(filters, "severity")}
            onSubmit={(event) => {
              event.preventDefault();
              open(filtersFromForm(event.currentTarget, filters));
            }}
            activeCount={chips.filter((chip) => chip.id !== "severity").length}
            filters={
              <>
                <SelectField
                  name="section_id"
                  label={t("filterSection")}
                  defaultValue={filters.sectionId ?? ""}
                  options={[
                    { value: "", label: tc("all") },
                    ...sections.map((section) => ({ value: section.id, label: section.label })),
                  ]}
                />
                <SelectField
                  name="profile_key"
                  label={t("filterProfile")}
                  defaultValue={filters.profileKey ?? ""}
                  options={[
                    { value: "", label: t("noProfile") },
                    ...(profiles.data ?? []).map((profile) => ({
                      value: profile.key,
                      label: profileLabel(profiles.data, profile.key, locale) ?? profile.key,
                    })),
                  ]}
                />
                <SelectField
                  name="rule_id"
                  label={t("filterRule")}
                  defaultValue={filters.ruleId ?? ""}
                  options={[
                    { value: "", label: tc("all") },
                    ...RULE_IDS.map((id) => {
                      const text = ruleText(rules.data, id, locale);
                      return { value: id, label: text ? `${id} · ${text}` : id };
                    }),
                  ]}
                />
                <SelectField
                  name="match_class"
                  label={t("filterNameKind")}
                  defaultValue={filters.matchClass ?? ""}
                  options={[
                    { value: "", label: t("nameKind.any") },
                    ...MATCH_CLASSES.map((kind) => ({
                      value: kind,
                      label: t(`nameKind.${kind}`),
                    })),
                  ]}
                />
              </>
            }
            moreLabel={t("moreFilters")}
            moreOpen={hasCustomStatus(filters)}
            more={
              <fieldset className="space-y-1">
                <legend className="mb-1 text-sm font-semibold text-ink">{t("filterStatus")}</legend>
                <div className="flex min-h-10 flex-wrap items-center gap-x-4">
                  {FINDING_STATUSES.map((status) => (
                    <Checkbox
                      key={status}
                      name="status"
                      value={status}
                      label={tstatus(status)}
                      defaultChecked={filters.status.includes(status)}
                    />
                  ))}
                </div>
              </fieldset>
            }
            actions={
              <Button type="submit" variant="secondary">
                <Icon name="filter" className="size-4" />
                {tc("applyFilters")}
              </Button>
            }
            views={{
              listId: "findings",
              values: viewValues(filters),
              onApply: (values) =>
                open(
                  parseFindingFilters({
                    ...values,
                    status: values.status?.split(","),
                    severity: values.severity?.split(","),
                  }),
                ),
            }}
          />
        </div>
        <FilterChips
          chips={chips}
          onRemove={removeChip}
          onClear={clearFilters}
          className="border-t border-border px-3 py-2 sm:px-4"
        />
      </div>

      {state.status !== "ready" || rows.length === 0 ? (
        <DataTableV2
          id="findings"
          stacked
          caption={t("title")}
          captionHidden
          columns={columns}
          state={state}
          rowKey={(row) => row.id}
          onRetry={() => void findings.refetch()}
          emptyTitle={t("emptyTitle")}
          emptyBody={t("emptyBody")}
          emptyAction={
            chips.length > 0 ? (
              <ButtonLink href="/findings" variant="secondary" size="sm">
                {ttable("clearFilters")}
              </ButtonLink>
            ) : undefined
          }
        />
      ) : filters.byStudent ? (
        <>
          <FindingGroup title={t("byStudentTitle", { count: allCount ?? 0 })}>
            {(heading) =>
              groupTable("findings-by-student", t("title"), rows, t("emptyTitle"), heading, true)
            }
          </FindingGroup>
          {loadMore}
        </>
      ) : (
        <>
          {/* A list of one kind of name difference has nothing to say about missing blockers. */}
          {blockers.length > 0 || !filters.matchClass ? (
            <FindingGroup
              title={t("blockersTitle", { count: blockerCount ?? 0 })}
              hint={t("blockersHint")}
            >
              {(heading) =>
                groupTable(
                  "findings-blockers",
                  t("blockersCaption"),
                  blockers,
                  t("noBlockers"),
                  heading,
                  false,
                )
              }
            </FindingGroup>
          ) : null}
          <FindingGroup title={t("warningsTitle", { count: warningCount ?? 0 })}>
            {(heading) =>
              groupTable(
                "findings-warnings",
                t("warningsCaption"),
                others,
                warningsLater ? t("warningsLater") : t("noWarnings"),
                heading,
                true,
                togetherHere,
              )
            }
          </FindingGroup>
          {loadMore}
        </>
      )}
    </div>
  );
}
