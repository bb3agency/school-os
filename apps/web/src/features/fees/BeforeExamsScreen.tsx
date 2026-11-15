"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { StatCard } from "@/components/ui/StatCard";
import { useCanSendFeeReminders } from "@/features/messaging/FeeReminders";
import { ExamWaveDialog } from "@/features/messaging/ExamWave";
import type { Locale } from "@/i18n/routing";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount, formatDate, formatInr } from "@/lib/format";
import {
  BEFORE_EXAMS_KEYS,
  BEFORE_EXAMS_LIST_PRINT,
  BEFORE_EXAMS_SUMMARY_PRINT,
  printPath,
  useExamChoices,
  useExamDues,
  type ExamChoice,
  type ExamDuesSection,
} from "./before-exams";
import { FINANCE_READ, isFeesOff } from "./data";
import { Amount, FeesGate, NoAccess, PrintLink } from "./parts";
import { mapLoadable } from "./ReportsScreens";

type Band = { from_days: number; to_days?: number | null };

/** "0–30 days" or "Over 90 days" (the FM-04 ageing bands). */
function useBandLabel() {
  const t = useTranslations("fees.beforeExams");
  return (band: Band) =>
    band.to_days === null || band.to_days === undefined
      ? t("bandOver", { days: band.from_days - 1 })
      : t("band", { from: band.from_days, to: band.to_days });
}

function useChoiceLabel() {
  const t = useTranslations("fees.beforeExams");
  return (choice: ExamChoice) =>
    t(choice.confirmed ? "choice" : "choiceExpected", {
      label: choice.label,
      date: formatDate(choice.starts_on) ?? "",
    });
}

/**
 * "Before exams" (FR-FEE-143..159; lead decision D89; docs/17 §5.8): choose a school exam or a
 * board window from the portal calendar and see, per section of its classes, the students and
 * families with fees overdue this year by days overdue, what falls due before the exam and the
 * earlier-year dues apart. `finance.read` only (class teachers hold no fee permission). Two A4
 * prints: the accountant's list with names and amounts and a count-only summary for the
 * principal. A holder of `message.send` can send the polite reminder wave. Information only,
 * said up front: dues never stop a child from sitting the exam (D16). Sections are in class
 * order, never ranked by amount (invariant 14).
 */
export function BeforeExamsScreen() {
  const t = useTranslations("fees.beforeExams");
  const tn = useTranslations("school.nav");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = can(FINANCE_READ);
  const canSend = useCanSendFeeReminders();
  const queryClient = useQueryClient();
  const choices = useExamChoices(me !== undefined && allowed);
  const [picked, setPicked] = useState<string>("");
  const [waveOpen, setWaveOpen] = useState(false);
  const items = useMemo(() => (choices.status === "ready" ? choices.data.items : []), [choices]);
  // The soonest exam that has not started yet is the default choice.
  const fallback = items.find((x) => !x.past)?.key ?? items[0]?.key ?? "";
  const exam = items.some((x) => x.key === picked) ? picked : fallback;
  const chosen = items.find((x) => x.key === exam) ?? null;
  const dues = useExamDues(exam, me !== undefined && allowed);
  const bandLabel = useBandLabel();
  const choiceLabel = useChoiceLabel();
  const bands = useMemo(() => (dues.status === "ready" ? dues.data.bands : []), [dues]);

  const columns = useMemo<ColumnV2<ExamDuesSection>[]>(
    () => [
      {
        key: "class",
        name: t("columns.class"),
        header: t("columns.class"),
        hideable: false,
        cell: (row) => <span className="font-semibold">{row.class_section}</span>,
      },
      {
        key: "withDues",
        name: t("columns.withDues"),
        header: t("columns.withDues"),
        numeric: true,
        cell: (row) => (
          <span className="num whitespace-nowrap">
            {t("ofStudents", {
              count: formatCount(row.students_with_dues, locale) ?? "0",
              total: formatCount(row.students, locale) ?? "0",
            })}
          </span>
        ),
      },
      {
        key: "families",
        name: t("columns.families"),
        header: t("columns.families"),
        numeric: true,
        cell: (row) => <span className="num">{formatCount(row.families_with_dues, locale)}</span>,
      },
      ...bands.map((band, i): ColumnV2<ExamDuesSection> => ({
        key: `band${i}`,
        name: bandLabel(band),
        header: t("columns.bandInr", { band: bandLabel(band) }),
        numeric: true,
        cell: (row) => (
          <>
            <Amount value={row.bands[i]} />
            <span className="block text-xs text-ink-muted">
              {t("students", { count: row.band_students[i] ?? 0 })}
            </span>
          </>
        ),
      })),
      {
        key: "beforeExam",
        name: t("columns.beforeExam"),
        header: t("columns.beforeExamInr"),
        numeric: true,
        cell: (row) => <Amount value={row.due_before_exam} />,
      },
      {
        key: "earlier",
        name: t("columns.earlier"),
        header: t("columns.earlierInr"),
        numeric: true,
        cell: (row) => <Amount value={row.earlier_years} />,
      },
      {
        key: "overdue",
        name: t("columns.overdue"),
        header: t("columns.overdueInr"),
        numeric: true,
        cell: (row) => (
          <Amount value={row.overdue} className="num font-semibold whitespace-nowrap" />
        ),
      },
    ],
    [t, locale, bands, bandLabel],
  );

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
      actions={
        allowed && exam && dues.status === "ready" ? (
          <div className="flex flex-wrap gap-2">
            <PrintLink path={printPath(BEFORE_EXAMS_LIST_PRINT, exam)} label={t("printList")} />
            <PrintLink
              path={printPath(BEFORE_EXAMS_SUMMARY_PRINT, exam)}
              label={t("printSummary")}
            />
            {canSend ? <Button onClick={() => setWaveOpen(true)}>{t("sendWave")}</Button> : null}
          </div>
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
      <Alert tone="info" title={t("infoTitle")}>
        {t("infoBody")}
      </Alert>
      {isFeesOff(choices) ? (
        <FeesGate data={choices}>{() => null}</FeesGate>
      ) : (
        <FeesGate data={choices}>
          {(list) =>
            list.items.length === 0 ? (
              <Alert tone="info" title={t("noExamsTitle")}>
                {t("noExamsBody")}
              </Alert>
            ) : (
              <div className="space-y-5">
                <SelectField
                  name="exam"
                  label={t("exam")}
                  hint={chosen && !chosen.confirmed ? t("expectedHint") : undefined}
                  value={exam}
                  onChange={(e) => setPicked(e.target.value)}
                  options={list.items.map((x) => ({ value: x.key, label: choiceLabel(x) }))}
                  className="max-w-xl"
                />
                {dues.status === "ready" ? (
                  <dl
                    aria-label={t("totalsLabel")}
                    className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4"
                  >
                    <StatCard
                      label={t("studentsWithDues")}
                      value={t("ofStudents", {
                        count: formatCount(dues.data.students_with_dues, locale) ?? "0",
                        total: formatCount(dues.data.students, locale) ?? "0",
                      })}
                      unavailableLabel={tc("notAvailable")}
                    />
                    <StatCard
                      label={t("familiesWithDues")}
                      value={formatCount(dues.data.families_with_dues, locale)}
                      unavailableLabel={tc("notAvailable")}
                      hint={t("familyHint")}
                    />
                    <StatCard
                      label={t("overdueTotal")}
                      value={formatInr(dues.data.overdue_total, locale)}
                      unavailableLabel={tc("notAvailable")}
                    />
                    <StatCard
                      label={t("beforeExamTotal")}
                      value={formatInr(dues.data.due_before_exam_total, locale)}
                      unavailableLabel={tc("notAvailable")}
                      hint={t("earlierHint", {
                        amount: formatInr(dues.data.earlier_years_total, locale) ?? "₹0.00",
                      })}
                    />
                  </dl>
                ) : null}
                <DataTableV2
                  id="fees-before-exams"
                  caption={t("listTitle")}
                  columns={columns}
                  state={mapLoadable(dues, (d) => d.sections)}
                  rowKey={(row) => row.section_id}
                  emptyTitle={t("emptyTitle")}
                  emptyBody={t("emptyBody")}
                  onRetry={() =>
                    void queryClient.invalidateQueries({ queryKey: BEFORE_EXAMS_KEYS.all })
                  }
                  stacked
                />
              </div>
            )
          }
        </FeesGate>
      )}
      <ExamWaveDialog
        exam={chosen ? { key: chosen.key, label: choiceLabel(chosen) } : null}
        open={waveOpen}
        onOpenChange={setWaveOpen}
      />
    </div>
  );
}
