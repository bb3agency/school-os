"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { FoldCard } from "@/components/ui/FoldCard";
import { Input } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Select } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { LoadGate, SectionPicker, YearPicker } from "@/features/insights/parts";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import {
  YEAR_END_KEYS,
  YEAR_END_PERM,
  YEAR_RESULTS,
  changedEntries,
  choiceProblem,
  confirmYearResults,
  figuresMoved,
  initialChoices,
  useYearResults,
  type Choice,
  type YearResults,
  type YearResultsWriteOut,
} from "./data";

/**
 * FT-08 year-end results (FR-YRE-002..FR-YRE-007, FR-YRE-019): for one section, SchoolOS's
 * proposal per student (from the year's marks and the register) next to the confirmed
 * result. The principal confirms them (all at once or one by one); "detained" needs a reason.
 * In a no-detention class a detained result is saved with a warning, never refused. Nothing
 * here moves a student: the promotion does, with the held-back list pre-filled.
 */
export function YearEndScreen() {
  const t = useTranslations("yearEnd");
  const can = useStaffCan();
  const [section, setSection] = useState("");
  // FR-DDA-239: "" is the current year. Results are confirmed and corrected after the new year
  // has become the current one too (a supplementary exam, the UDISE+ sheet in June).
  const [year, setYear] = useState("");
  // FR-DDA-240: decisions not confirmed yet belong to the class on the screen.
  const unsaved = useRef(false);
  const onUnsaved = useCallback((value: boolean) => {
    unsaved.current = value;
  }, []);
  const tr = useTranslations("entryRecovery");
  const leave = (change: () => void) => {
    if (unsaved.current && !window.confirm(tr("leaveWarning"))) return;
    change();
  };
  // Held here: the first confirmation remounts the form below, which would drop the message.
  const [saved, setSaved] = useState<{ section: string; out: YearResultsWriteOut } | null>(null);
  const allowed = can(YEAR_END_PERM.read);
  const results = useYearResults(section, allowed);
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          allowed ? (
            <div className="flex flex-wrap gap-2">
              <ButtonLink href="/year-end/progression" variant="secondary">
                {t("progressionLink")}
              </ButtonLink>
              {/* FR-YRE-008/009: confirmed results pre-fill the promotion screen's held-back list. */}
              {can(YEAR_END_PERM.promote) ? (
                <ButtonLink href="/settings/structure/promotions" variant="secondary">
                  {t("promotionsLink")}
                </ButtonLink>
              ) : null}
            </div>
          ) : null
        }
      />
      {allowed ? (
        <>
          <div className="flex max-w-xl flex-wrap items-end gap-4 [&>*]:min-w-56 [&>*]:flex-1">
            <YearPicker
              value={year}
              wholeSchool
              onChange={(id) =>
                leave(() => {
                  setYear(id);
                  setSection("");
                })
              }
            />
            {/* Keyed by year: a year with one section has it chosen, as on arrival. */}
            <SectionPicker
              key={year}
              value={section}
              yearId={year}
              onChange={(id) => leave(() => setSection(id))}
              label={t("section")}
            />
          </div>
          {section === "" ? (
            <EmptyState icon="users" title={t("pickTitle")} body={t("pickBody")} />
          ) : (
            <LoadGate data={results}>
              {(data) => (
                <ResultsForm
                  key={`${data.section.id}-${data.counts.confirmed}`}
                  data={data}
                  canConfirm={can(YEAR_END_PERM.confirm)}
                  saved={saved?.section === data.section.id ? saved.out : null}
                  onSaved={(out) => setSaved({ section: data.section.id, out })}
                  onUnsaved={onUnsaved}
                />
              )}
            </LoadGate>
          )}
        </>
      ) : (
        <Alert tone="info" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      )}
    </div>
  );
}

/** No marks, not passed, a rule to check, or a result someone gave against the proposal. */
export function needsLook(row: YearResults["students"][number]): boolean {
  const proposed = row.proposal.result;
  return (
    proposed === null ||
    proposed === "detained" ||
    proposed === "not_appeared" ||
    row.warnings.length > 0 ||
    (row.confirmed !== null && row.confirmed.result !== proposed)
  );
}

function RulesNote({ data }: { data: YearResults }) {
  const t = useTranslations("yearEnd");
  return (
    <FoldCard title={t("rules.title")} headingLevel={3} className="text-sm">
      <p>
        {t("rules.passMark", { percent: data.rules.pass_percent })}{" "}
        {data.rules.pass_percent_verified ? null : t("rules.unverified")}
      </p>
      {data.no_detention_class ? (
        <p className="mt-1">
          {t("rules.noDetention")} {data.rules.no_detention_verified ? null : t("rules.unverified")}
        </p>
      ) : null}
      <p className="mt-1">{t("rules.days")}</p>
    </FoldCard>
  );
}

function ResultsForm({
  data,
  canConfirm,
  saved,
  onSaved,
  onUnsaved,
}: {
  data: YearResults;
  canConfirm: boolean;
  /** The last confirmation of this section (from this screen), or null. */
  saved: YearResultsWriteOut | null;
  onSaved: (out: YearResultsWriteOut) => void;
  /** Whether this form holds decisions that are not confirmed. */
  onUnsaved: (value: boolean) => void;
}) {
  const t = useTranslations("yearEnd");
  const api = useBffClient("staff");
  const reasonHint = useId();
  const [choices, setChoices] = useState<Record<string, Choice>>(() =>
    initialChoices(data.students),
  );
  const entries = changedEntries(data.students, choices);
  const problems = data.students
    .map((row) => {
      const choice = choices[row.student.student_id];
      return choice ? choiceProblem(choice) : null;
    })
    .filter((p) => p !== null);
  // Forty of fifty pass: the principal reads the others. Settled when the choice is made, so a
  // row stays while its result is being changed.
  const [only, setOnly] = useState<ReadonlySet<string> | null>(null);
  const doubtful = data.students.filter(needsLook).map((row) => row.student.student_id);
  const listed = only
    ? data.students.filter((row) => only.has(row.student.student_id))
    : data.students;
  const tr = useTranslations("entryRecovery");
  const touched = JSON.stringify(choices) !== JSON.stringify(initialChoices(data.students));
  useUnsavedChangesWarning(canConfirm && touched, tr("leaveWarning"));
  useEffect(() => {
    onUnsaved(canConfirm && touched);
    return () => onUnsaved(false);
  }, [onUnsaved, canConfirm, touched]);
  const tally = YEAR_RESULTS.flatMap((code) => {
    const count = Object.values(choices).filter((choice) => choice.result === code).length;
    return count > 0 ? [t("tally", { count, result: t(`result.${code}`) })] : [];
  });
  const save = useApiMutation(() => confirmYearResults(api, data.section.id, entries), {
    invalidate: [YEAR_END_KEYS.all],
    onSuccess: onSaved,
  });

  if (data.students.length === 0) {
    return <EmptyState icon="users" title={t("emptyTitle")} body={t("emptyBody")} />;
  }

  const update = (id: string, patch: Partial<Choice>) =>
    setChoices((current) => ({
      ...current,
      [id]: { result: "", reason: "", ...current[id], ...patch },
    }));

  return (
    <Card
      title={t("cardTitle", { section: data.section.label, year: data.academic_year_label })}
      description={t("counts", {
        confirmed: data.counts.confirmed,
        students: data.counts.students,
        detained: data.counts.detained,
      })}
    >
      <div className="space-y-4">
        <RulesNote data={data} />
        {doubtful.length > 0 && doubtful.length < data.students.length ? (
          <SegmentedControl
            legend={t("show")}
            size="sm"
            value={only ? "look" : "all"}
            onValueChange={(value) => setOnly(value === "look" ? new Set(doubtful) : null)}
            options={[
              { value: "all", label: t("showAll", { count: data.students.length }) },
              { value: "look", label: t("showLook", { count: doubtful.length }) },
            ]}
          />
        ) : null}
        <TableScroll label={t("tableLabel", { section: data.section.label })}>
          <Table>
            <THead>
              <Tr>
                <Th>{t("columns.roll")}</Th>
                <Th>{t("columns.student")}</Th>
                <Th numeric>{t("columns.percent")}</Th>
                <Th numeric>{t("columns.days")}</Th>
                <Th>{t("columns.proposed")}</Th>
                <Th>{t("columns.decision")}</Th>
              </Tr>
            </THead>
            <TBody>
              {listed.map((row) => {
                const id = row.student.student_id;
                const choice = choices[id] ?? { result: "", reason: "" };
                const problem = choiceProblem(choice);
                const name = row.student.full_name ?? t("unnamed");
                return (
                  <Tr key={id}>
                    <Td>
                      <span className="num font-mono">{row.student.roll_no ?? "—"}</span>
                    </Td>
                    <Td>
                      <span className="block">{name}</span>
                      <span className="block text-xs text-ink-muted">
                        {row.student.admission_no ?? ""}
                      </span>
                    </Td>
                    <Td numeric>
                      {row.proposal.percent === null ? "—" : `${row.proposal.percent.toFixed(1)}%`}
                    </Td>
                    <Td numeric>
                      {row.proposal.working_days === null
                        ? "—"
                        : t("daysOf", {
                            days: row.proposal.days_attended ?? 0,
                            working: row.proposal.working_days,
                          })}
                    </Td>
                    <Td>
                      {row.proposal.result ? (
                        <Pill variant="review">{t(`result.${row.proposal.result}`)}</Pill>
                      ) : (
                        <span className="text-sm text-ink-muted">{t("noProposal")}</span>
                      )}
                    </Td>
                    <Td>
                      {canConfirm ? (
                        <div className="flex min-w-48 flex-col gap-2">
                          <Select
                            aria-label={t("decisionFor", { name })}
                            value={choice.result}
                            placeholder={t("choose")}
                            onChange={(event) =>
                              update(id, { result: event.target.value as Choice["result"] })
                            }
                            options={YEAR_RESULTS.map((code) => ({
                              value: code,
                              label: t(`result.${code}`),
                            }))}
                          />
                          {choice.result === "detained" ? (
                            <Input
                              aria-label={t("reasonFor", { name })}
                              aria-describedby={reasonHint}
                              aria-invalid={problem !== null || undefined}
                              value={choice.reason}
                              maxLength={500}
                              placeholder={t("reasonPlaceholder")}
                              onChange={(event) => update(id, { reason: event.target.value })}
                            />
                          ) : null}
                          {problem ? (
                            <span className="text-xs text-danger">{t(`problems.${problem}`)}</span>
                          ) : null}
                        </div>
                      ) : row.confirmed ? (
                        <Pill variant="done">{t(`result.${row.confirmed.result}`)}</Pill>
                      ) : (
                        <span className="text-sm text-ink-muted">{t("notConfirmed")}</span>
                      )}
                      {row.confirmed ? (
                        <span className="mt-1 block text-xs text-ink-muted">
                          {t("confirmedBy", {
                            name: row.confirmed.confirmed_by_name ?? t("someone"),
                            date: formatDate(row.confirmed.confirmed_at) ?? "",
                          })}
                        </span>
                      ) : null}
                      {figuresMoved(row) ? (
                        <span className="mt-1 block text-xs text-warning-ink">
                          {t("figuresMoved")}
                        </span>
                      ) : null}
                      {row.warnings.includes("no_detention_class") ||
                      (data.no_detention_class && choice.result === "detained") ? (
                        <span className="mt-1 block text-xs text-warning-ink">
                          {t("warnings.no_detention_class")}
                        </span>
                      ) : null}
                    </Td>
                  </Tr>
                );
              })}
            </TBody>
          </Table>
        </TableScroll>
        <p id={reasonHint} className="text-sm text-ink-muted">
          {t("reasonHint")}
        </p>
        {canConfirm ? (
          <p className="text-sm text-ink-muted">{t("saveHint")}</p>
        ) : (
          <p className="text-sm text-ink-muted">{t("readOnly")}</p>
        )}
        <ApiErrorAlert error={save.error} />
        {saved ? (
          <Alert
            tone={saved.warnings.length > 0 ? "warning" : "success"}
            live
            title={t("savedTitle")}
          >
            {t("saved", { written: saved.written, unchanged: saved.unchanged })}
            {saved.warnings.length > 0
              ? ` ${t("savedWarnings", { count: saved.warnings.length })}`
              : ""}
          </Alert>
        ) : null}
        <p className="text-sm text-ink-muted">{t("promotionNote")}</p>
        {canConfirm ? (
          <SaveBar
            dirty={entries.length > 0}
            summary={<span className="num font-semibold text-ink">{tally.join(", ")}</span>}
          >
            <Button
              onClick={() => save.mutate(undefined)}
              disabled={entries.length === 0 || problems.length > 0 || save.isPending}
              loading={save.isPending}
            >
              {t("save", { count: entries.length })}
            </Button>
          </SaveBar>
        ) : null}
      </div>
    </Card>
  );
}
