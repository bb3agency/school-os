"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useMemo, useState, type FormEvent } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { useSectionOptions } from "@/features/findings/data";
import { useReportDirty, useSectionDraft } from "@/features/sheets/section-draft";
import { Link } from "@/i18n/navigation";
import { useApiMutation, useBffClient, isTransientError } from "@/lib/bff/query";
import { keepTyped } from "@/lib/keep-typed";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount } from "@/lib/format";
import { SheetDownload, SourcesCard, Windows } from "./BoardMarksScreen";
import {
  BOARD_MARKS_KEYS,
  DQ_READ,
  EXAM_MANAGE,
  EXPORT_BOARD,
  MARKS_READ,
  STUDENT_EDIT,
  STUDENT_READ,
  fetchBestOfTwo,
  fetchOverview,
  fetchSecondExam,
  markText,
  saveSecondExam,
  secondDraftOf,
  secondEntryFor,
  sheetPath,
  type SecondDraft,
  type SecondEntry,
  type SecondGrid,
} from "./data";

const PROFILE = "cbse-second-exam-2027";

function Grid({
  grid,
  canEdit,
  onDirty,
}: {
  grid: SecondGrid;
  canEdit: boolean;
  onDirty: (dirty: boolean) => void;
}) {
  const t = useTranslations("boardMarks.second");
  const locale = useLocale();
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const scheme = grid.scheme;
  const labels = useMemo(
    () => Object.fromEntries((scheme?.eligible ?? []).map((c) => [c.code, c.label])),
    [scheme],
  );
  const recorded = useMemo(
    () => Object.fromEntries(grid.rows.map((row) => [row.student_id, secondDraftOf(row)])),
    [grid],
  );
  const [drafts, setDrafts] = useState<Record<string, SecondDraft>>(recorded);
  // `read`: the answer the drafts follow; `was`: what a field must differ from to count as
  // typed here. After a save that is what was sent, so a field put back meanwhile stays
  // (FR-DDA-517).
  const [base, setBase] = useState({ read: recorded, was: recorded });
  const [source, setSource] = useState<"manual_entry" | "parent_form">("parent_form");
  const [saved, setSaved] = useState<number | null>(null);
  // What was chosen here stays when the list is read again (FR-DDA-268).
  if (base.read !== recorded) {
    setBase({ read: recorded, was: recorded });
    setDrafts(keepTyped(base.was, drafts, recorded));
  }
  const entries = grid.rows
    .map((row) => {
      const before = recorded[row.student_id];
      const after = drafts[row.student_id];
      return before && after ? secondEntryFor(row.student_id, before, after) : null;
    })
    .filter((e): e is SecondEntry => e !== null);
  const dirty = entries.length > 0;
  useReportDirty(canEdit && dirty, onDirty);
  const save = useApiMutation(
    async (sent: Record<string, SecondDraft>) => ({
      sent,
      out: await saveSecondExam(api, grid.section_id, { source, rows: entries }),
    }),
    {
      onSuccess: ({ out, sent }) => {
        // What was sent is stored now; what was changed while it was on its way stays.
        const stored = Object.fromEntries(
          out.grid.rows.map((r) => [r.student_id, secondDraftOf(r)]),
        );
        setDrafts((current) => keepTyped(sent, current, stored));
        setBase((b) => ({ ...b, was: sent }));
        setSaved(out.recorded);
        queryClient.setQueryData(BOARD_MARKS_KEYS.second(grid.section_id), out.grid);
      },
      invalidate: [BOARD_MARKS_KEYS.all],
    },
  );
  function set(studentId: string, change: Partial<SecondDraft>) {
    setSaved(null);
    setDrafts((current) => {
      const draft = current[studentId];
      return draft ? { ...current, [studentId]: { ...draft, ...change } } : current;
    });
  }
  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (dirty) save.mutate(drafts);
  }
  if (!scheme) {
    return <EmptyState title={t("noSchemeTitle")} body={t("noSchemeBody")} />;
  }
  return (
    <form onSubmit={onSubmit} aria-label={t("formLabel")}>
      <Card
        title={t("gridTitle", { section: grid.class_section ?? "" })}
        description={t("counts", {
          registered: formatCount(grid.registered_count, locale) ?? "",
          ready: formatCount(grid.ready_count, locale) ?? "",
        })}
      >
        <div className="space-y-4">
          <Alert tone="info" title={t("rulesTitle", { max: scheme.max_subjects })}>
            {scheme.source_note}
          </Alert>
          {grid.rows.length === 0 ? (
            <EmptyState title={t("noStudentsTitle")} body={t("noStudentsBody")} />
          ) : (
            <TableScroll label={t("tableLabel")}>
              <Table stickyFirstColumn density="compact">
                <caption className="sr-only">{t("tableLabel")}</caption>
                <THead>
                  <Tr>
                    <Th scope="col">{t("colStudent")}</Th>
                    <Th scope="col">{t("colRegistered")}</Th>
                    <Th scope="col">{t("colSubjects")}</Th>
                    <Th scope="col">{t("colStatus")}</Th>
                  </Tr>
                </THead>
                <TBody>
                  {grid.rows.map((row) => {
                    const draft = drafts[row.student_id];
                    if (!draft) return null;
                    const name = row.display_name ?? t("unnamed");
                    return (
                      <Tr key={row.student_id}>
                        <Th scope="row">
                          <span className="block">{name}</span>
                          <span className="block font-mono text-xs text-ink-muted">
                            {[
                              row.roll_no ? t("roll", { roll: row.roll_no }) : null,
                              row.admission_no,
                            ]
                              .filter(Boolean)
                              .join(" · ")}
                          </span>
                        </Th>
                        <Td>
                          <label className="inline-flex min-h-10 items-center gap-2 text-sm">
                            <input
                              type="checkbox"
                              className="size-4 accent-primary"
                              disabled={!canEdit}
                              checked={draft.registered === true}
                              onChange={(event) =>
                                set(row.student_id, { registered: event.target.checked })
                              }
                            />
                            <span>{t("registered")}</span>
                            <span className="sr-only">: {name}</span>
                          </label>
                        </Td>
                        <Td>
                          {row.offered.length === 0 ? (
                            <span className="text-sm text-ink-muted">{t("noOffered")}</span>
                          ) : (
                            <fieldset className="flex flex-wrap gap-x-4 gap-y-1">
                              <legend className="sr-only">{t("subjectsFor", { name })}</legend>
                              {row.offered.map((code) => (
                                <label
                                  key={code}
                                  className="inline-flex min-h-10 items-center gap-2 text-sm"
                                >
                                  <input
                                    type="checkbox"
                                    className="size-4 accent-primary"
                                    disabled={!canEdit || draft.registered !== true}
                                    checked={draft.subjects.includes(code)}
                                    onChange={(event) =>
                                      set(row.student_id, {
                                        subjects: event.target.checked
                                          ? [...draft.subjects, code]
                                          : draft.subjects.filter((c) => c !== code),
                                      })
                                    }
                                  />
                                  <span>
                                    {labels[code] ?? code}{" "}
                                    <span className="font-mono text-xs text-ink-muted">{code}</span>
                                  </span>
                                </label>
                              ))}
                            </fieldset>
                          )}
                        </Td>
                        <Td>
                          {row.ready ? (
                            <Badge tone="success">{t("ready")}</Badge>
                          ) : row.issues.length > 0 ? (
                            <ul className="space-y-1 text-sm">
                              {row.issues.map((issue) => (
                                <li key={`${issue.reason}:${issue.code ?? ""}`}>
                                  <Badge tone="warning">
                                    {t(`issue.${issue.reason}`, {
                                      code: issue.code ?? "",
                                      max: scheme.max_subjects,
                                    })}
                                  </Badge>
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <span className="text-sm text-ink-muted">{t("notRegistered")}</span>
                          )}
                        </Td>
                      </Tr>
                    );
                  })}
                </TBody>
              </Table>
            </TableScroll>
          )}
          {save.error ? <ApiErrorAlert error={save.error} /> : null}
          {saved !== null ? (
            <Alert tone="success" live>
              {t("saved", { count: saved })}
            </Alert>
          ) : null}
          {canEdit && grid.rows.length > 0 ? (
            <SaveBar dirty={dirty}>
              <div className="flex flex-wrap items-center gap-3">
                <SelectField
                  label={t("sourceLabel")}
                  className="w-56"
                  value={source}
                  options={[
                    { value: "parent_form", label: t("source.parent_form") },
                    { value: "manual_entry", label: t("source.manual_entry") },
                  ]}
                  onChange={(event) =>
                    setSource(
                      event.target.value === "manual_entry" ? "manual_entry" : "parent_form",
                    )
                  }
                />
                <Button
                  type="button"
                  variant="secondary"
                  disabled={!dirty || save.isPending}
                  onClick={() => setDrafts(recorded)}
                >
                  {t("discard")}
                </Button>
                <Button type="submit" disabled={!dirty || save.isPending}>
                  {t("save", { count: entries.length })}
                </Button>
              </div>
            </SaveBar>
          ) : null}
        </div>
      </Card>
    </form>
  );
}

function BestOfTwoCard({ sectionId }: { sectionId: string }) {
  const t = useTranslations("boardMarks.second");
  const api = useBffClient("staff");
  const best = useQuery({
    queryKey: BOARD_MARKS_KEYS.best(PROFILE, sectionId),
    queryFn: () => fetchBestOfTwo(api, PROFILE, sectionId),
    retry: false,
  });
  const data = best.data;
  return (
    <Card title={t("bestTitle")} description={t("bestBody")}>
      {best.error ? (
        <ApiErrorAlert error={best.error} />
      ) : !data ? (
        <LoadingState label={t("loading")} />
      ) : !data.applies || data.rows.length === 0 ? (
        <EmptyState title={t("bestEmptyTitle")} body={t("bestEmptyBody")} />
      ) : (
        <div className="space-y-3">
          <Alert tone="warning" title={t("bestUnconfirmedTitle")}>
            {t("bestUnconfirmedBody")}
          </Alert>
          {data.missing_attempts.length > 0 ? (
            <p className="text-sm text-ink-muted">{t("bestMissing")}</p>
          ) : null}
          <TableScroll label={t("bestTitle")}>
            <Table density="compact">
              <caption className="sr-only">{t("bestTitle")}</caption>
              <THead>
                <Tr>
                  <Th scope="col">{t("colStudent")}</Th>
                  <Th scope="col">{t("colSubject")}</Th>
                  <Th scope="col" className="text-right">
                    {t("colFirst")}
                  </Th>
                  <Th scope="col" className="text-right">
                    {t("colSecond")}
                  </Th>
                  <Th scope="col">{t("colBetter")}</Th>
                </Tr>
              </THead>
              <TBody>
                {data.rows.flatMap((row) =>
                  row.subjects.map((s) => (
                    <Tr key={`${row.student_id}:${s.code}`}>
                      <Th scope="row">{row.display_name ?? t("unnamed")}</Th>
                      <Td>
                        {s.label} <span className="font-mono text-xs text-ink-muted">{s.code}</span>
                      </Td>
                      <Td className="num text-right tabular-nums">
                        {s.first?.absent
                          ? t("absent")
                          : markText(s.first?.marks, s.first?.max_marks ?? "")}
                      </Td>
                      <Td className="num text-right tabular-nums">
                        {s.second?.absent
                          ? t("absent")
                          : markText(s.second?.marks, s.second?.max_marks ?? "")}
                      </Td>
                      <Td>{s.better ? t(`better.${s.better}`) : t("better.none")}</Td>
                    </Tr>
                  )),
                )}
              </TBody>
            </Table>
          </TableScroll>
        </div>
      )}
    </Card>
  );
}

/**
 * CBSE Class X second (May, optional) board exam (FT-10, FR-EXP-041..047): register students
 * and the subjects they take again, see what breaks the (unconfirmed) rules, download the list
 * for the LOC, and compare the two results as information only.
 */
export function SecondExamScreen() {
  const t = useTranslations("boardMarks.second");
  const tn = useTranslations("school.nav");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(STUDENT_READ);
  const { sections, loading } = useSectionOptions();
  const [sectionId, setSectionId] = useState("");
  const { onDirty, leave } = useSectionDraft();
  const grid = useQuery({
    queryKey: BOARD_MARKS_KEYS.second(sectionId),
    queryFn: () => fetchSecondExam(api, sectionId),
    enabled: allowed && sectionId !== "",
    retry: false,
  });
  const overview = useQuery({
    queryKey: BOARD_MARKS_KEYS.overview,
    queryFn: () => fetchOverview(api),
    enabled: can(DQ_READ),
    retry: false,
  });
  const profile = overview.data?.profiles.find((p) => p.key === PROFILE);
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[
        { label: tn("home"), href: "/" },
        { label: t("boardMarks"), href: "/marks/board-marks" },
        { label: t("title") },
      ]}
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <LoadingState label={t("loading")} />
      </div>
    );
  }
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }
  const data = grid.data;
  return (
    <div className="space-y-5">
      {header}
      {profile ? <Windows profile={profile} /> : null}
      <div className="flex flex-wrap items-end gap-3">
        <SelectField
          label={t("section")}
          className="w-64"
          value={sectionId}
          disabled={loading}
          placeholder={t("chooseSection")}
          options={sections.map((s) => ({ value: s.id, label: s.label }))}
          onChange={(event) => {
            const next = event.target.value;
            leave(() => setSectionId(next));
          }}
        />
        {can(DQ_READ) ? (
          <Link href="/findings" className="pb-2 text-sm text-primary underline">
            {t("findingsLink")}
          </Link>
        ) : null}
      </div>
      {sectionId === "" ? (
        <EmptyState title={t("pickTitle")} body={t("pickBody")} />
      ) : grid.error && (!data || !isTransientError(grid.error)) ? (
        <ApiErrorAlert error={grid.error} />
      ) : !data ? (
        <LoadingState label={t("loading")} />
      ) : (
        <>
          {/* A failed re-read says so above the form and leaves what was chosen (FR-DDA-268). */}
          {grid.error ? <ApiErrorAlert error={grid.error} /> : null}
          <Grid key={data.section_id} grid={data} canEdit={can(STUDENT_EDIT)} onDirty={onDirty} />
          {data.scheme && can(EXPORT_BOARD) ? (
            <Card title={t("sheetTitle")} description={t("sheetBody")}>
              <SheetDownload
                name={`${PROFILE}-list`}
                path={(format) => sheetPath("second-exam", PROFILE, sectionId, format)}
              />
            </Card>
          ) : null}
          {data.scheme && can(MARKS_READ) ? <BestOfTwoCard sectionId={sectionId} /> : null}
        </>
      )}
      {profile && overview.data && can(MARKS_READ) ? (
        <SourcesCard profile={profile} exams={overview.data.exams} canManage={can(EXAM_MANAGE)} />
      ) : null}
    </div>
  );
}
