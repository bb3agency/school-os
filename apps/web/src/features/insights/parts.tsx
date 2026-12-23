"use client";

import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Icon } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/LoadingState";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { useSectionOptions } from "@/features/findings/data";
import { problemsToSay } from "@/lib/api-errors";
import { ApiError } from "@/lib/bff/query";
import { RetryFailed } from "@/lib/bff/retry-failed";
import { useStaffMeQuery } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { translateOr } from "@/lib/i18n-dynamic";
import { useSoleOption } from "@/lib/use-sole-option";
import type { Loadable } from "@/lib/loadable";
import { columnLetter, evidenceValues, type Flag, type FlagStatus, type SheetIssue } from "./data";

/** "We couldn't load this" with Try again, where a picker's own list did not arrive. */
export function LoadFailed() {
  const tc = useTranslations("common");
  return (
    <Alert tone="danger" title={tc("loadErrorTitle")}>
      <p>{tc("loadErrorBody")}</p>
      <RetryFailed />
    </Alert>
  );
}

/** Loading, not available, error or the content of one query. */
export function LoadGate<T>({
  data,
  children,
}: {
  data: Loadable<T>;
  children: (value: T) => ReactNode;
}) {
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  if (data.status === "loading") return <LoadingState label={tc("loading")} />;
  if (data.status === "unavailable") {
    return (
      <Alert tone="info" title={tc("notAvailableYetTitle")}>
        {tc("notAvailableYetBody")}
      </Alert>
    );
  }
  if (data.status === "error") {
    return (
      <Alert tone="danger" title={tc("loadErrorTitle")}>
        <p>{data.reason ? te(`load.${data.reason}`) : tc("loadErrorBody")}</p>
        {data.reason ? null : <RetryFailed />}
      </Alert>
    );
  }
  return <>{children(data.data)}</>;
}

const statusPill: Record<FlagStatus, PillVariant> = {
  open: "review",
  in_progress: "progress",
  closed: "done",
};

export function FlagStatusPill({ status }: { status: FlagStatus }) {
  const t = useTranslations("insights.status");
  return <Pill variant={statusPill[status]}>{t(status)}</Pill>;
}

/** "Overdue" in words (colour is never the only signal). */
export function OverduePill({ overdue }: { overdue: boolean }) {
  const t = useTranslations("insights");
  return overdue ? <Pill variant="negative">{t("overdue")}</Pill> : null;
}

/** Why the rule raised the flag, from the numbers it saw (FR-EW-001: explainable). */
export function FlagReason({ flag }: { flag: Pick<Flag, "rule" | "evidence"> }) {
  const t = useTranslations("insights.why");
  const values = evidenceValues(flag);
  for (const key of ["from", "to"]) {
    const raw = values[key];
    if (typeof raw === "string") values[key] = formatDate(raw) ?? raw;
  }
  return <>{t(flag.rule, values)}</>;
}

type LooseText = ((key: string) => string) & { has: (key: string) => boolean };

/** What to fix, per problem the API listed (422), in plain words. */
export function ProblemList({ error }: { error: unknown }) {
  const t = useTranslations("insights.problems") as unknown as LooseText;
  const tf = useTranslations("errors.field") as unknown as LooseText;
  if (!(error instanceof ApiError) || error.status !== 422) return null;
  // The screen's own words for a code; the shared ones for the rest (FR-UX-ERR-002).
  const own = (error.problem.errors ?? []).map((e) => e.code).filter((code) => t.has(code));
  const shared = problemsToSay(error).filter((p) => !t.has(p.code) && tf.has(p.key));
  const texts = [...new Set([...own.map((code) => t(code)), ...shared.map((p) => tf(p.key))])];
  if (texts.length === 0) return null;
  return (
    <ul className="list-disc space-y-1 pl-5 text-sm text-ink">
      {texts.map((text) => (
        <li key={text}>{text}</li>
      ))}
    </ul>
  );
}

/**
 * The academic year whose marks or report cards are shown (FR-YEAR-010): after the promotion a
 * late correction or last year's report card is still needed. Only for people who see the whole
 * school; a teacher reaches the students of the current year only, and so sees no choice. "" is
 * the current year.
 */
export function YearPicker({
  value,
  onChange,
  wholeSchool,
}: {
  value: string;
  onChange: (id: string) => void;
  wholeSchool: boolean;
}) {
  const t = useTranslations("insights");
  const { years } = useSectionOptions();
  if (!wholeSchool || years.length < 2) return null;
  return (
    <SelectField
      label={t("year")}
      value={value || (years[0]?.id ?? "")}
      onChange={(event) => onChange(event.target.value === years[0]?.id ? "" : event.target.value)}
      options={years.map((year, i) => ({
        value: year.id,
        label: i === 0 ? t("yearCurrent", { label: year.label }) : year.label,
      }))}
    />
  );
}

/**
 * Sections of the current year (or `yearId`) the user can see (class teachers: their own). One
 * section is chosen by itself once loaded; several are left to pick (FR-UX-SEL-001). With
 * `permission`, a person whose other role lists every section is offered only those the screen's
 * permission reaches (GET /me `scoped_permissions`, FR-IAM-040).
 */
export function SectionPicker({
  value,
  onChange,
  label,
  yearId = "",
  permission,
}: {
  value: string;
  onChange: (id: string) => void;
  label: string;
  yearId?: string;
  permission?: string;
}) {
  const t = useTranslations("insights");
  const { sections, loading, failed } = useSectionOptions(yearId);
  // Wait for GET /me too: a screen may swap this picker for another once it knows the role
  // (marks: a subject teacher's allocated sections), and nothing is chosen before that.
  const me = useStaffMeQuery();
  const meLoaded = me.data !== undefined;
  const scopes =
    permission && me.data?.scoped_permissions?.includes(permission) ? me.data.scopes : null;
  const offered = scopes
    ? sections.filter((s) => scopes.some((scope) => scope.ref === s.id || scope.ref === s.classId))
    : sections;
  useSoleOption(
    offered.map((s) => s.id),
    // A list that did not arrive is no list: after "Try again" the one section is chosen (FR-SHW-065).
    !loading && !failed && meLoaded,
    value,
    onChange,
  );
  // FR-PHN-006: an empty list with nothing to press was all a dropped connection left here.
  if (failed || (me.isError && !meLoaded)) return <LoadFailed />;
  return (
    <SelectField
      label={label}
      value={value}
      disabled={loading}
      placeholder={t("chooseSection")}
      onChange={(event) => onChange(event.target.value)}
      options={offered.map((s) => ({ value: s.id, label: s.label }))}
    />
  );
}

const SKIPPED_SHOWN = 10;

/** Cells left out because they hold a full Aadhaar number: not a problem to fix, but said, with
 * the first cells named, so nobody takes one for a mark that was entered. */
export function SkippedCells({ cells, total }: { cells: readonly SheetIssue[]; total: number }) {
  const t = useTranslations("insights.sheet");
  if (total === 0) return null;
  const shown = cells
    .slice(0, SKIPPED_SHOWN)
    .map((c) => (c.column ? `${columnLetter(c.column)}${c.row}` : t("row", { row: c.row })));
  return (
    <Alert tone="warning">
      {t("aadhaarSkipped", { count: total })}{" "}
      <span className="font-mono">
        {shown.join(", ")}
        {total > shown.length ? " …" : ""}
      </span>
    </Alert>
  );
}

/** Problems a sheet preview found, with the cell to look at (A1-style). */
export function SheetIssues({ issues, total }: { issues: readonly SheetIssue[]; total: number }) {
  const t = useTranslations("insights.sheet");
  if (issues.length === 0) return null;
  return (
    <div className="space-y-2">
      <Alert tone="warning" title={t("issuesTitle", { count: total })}>
        {t("issuesBody")}
      </Alert>
      <TableScroll label={t("issuesTitle", { count: total })}>
        <Table>
          <THead>
            <Tr>
              <Th>{t("cell")}</Th>
              <Th>{t("problem")}</Th>
            </Tr>
          </THead>
          <TBody>
            {issues.map((issue) => (
              <Tr key={`${issue.row}-${issue.column ?? 0}-${issue.code}`}>
                <Td>
                  <span className="font-mono">
                    {issue.column
                      ? `${columnLetter(issue.column)}${issue.row}`
                      : t("row", { row: issue.row })}
                  </span>
                </Td>
                <Td>
                  {translateOr(t, `codes.${issue.code}`, "codes.other")}
                  {issue.hint ? ` ${t("closest", { subject: issue.hint })}` : null}
                </Td>
              </Tr>
            ))}
          </TBody>
        </Table>
      </TableScroll>
    </div>
  );
}

/** The purpose limit, said where insights are shown (08 §4 PRV-003..005). */
export function PurposeNote() {
  const t = useTranslations("insights");
  return (
    <p className="flex items-start gap-2 text-sm text-ink-muted">
      <Icon name="shieldCheck" className="mt-0.5 size-4 shrink-0" />
      <span>{t("purpose")}</span>
    </p>
  );
}
