"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useId, useMemo, useState, type FormEvent } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Input } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { Select, SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { IssueList } from "@/features/board-candidates/IssueList";
import type { BoardScheme } from "@/features/board-candidates/data";
import { useSectionOptions } from "@/features/findings/data";
import { useReportDirty, useSectionDraft } from "@/features/sheets/section-draft";
import type { Locale } from "@/i18n/routing";
import { useApiMutation, useBffClient, isTransientError } from "@/lib/bff/query";
import { keepTyped } from "@/lib/keep-typed";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount } from "@/lib/format";
import { StreamIssueList } from "./StreamIssueList";
import {
  READ,
  SENIOR_KEYS,
  SUBJECTS_EDIT,
  draftOf,
  entryFor,
  fetchSectionGrid,
  parseCodes,
  saveSectionGrid,
  unknownCodes,
  withRequired,
  type Draft,
  type SeniorEntry,
  type SeniorGrid,
} from "./data";

/** The section's Class XI or XII students: stream, ordered subjects, photo tick, what to fix. */
function Grid({
  grid,
  canEdit,
  onDirty,
}: {
  grid: SeniorGrid;
  canEdit: boolean;
  onDirty: (dirty: boolean) => void;
}) {
  const t = useTranslations("seniorSecondary");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const hintId = useId();
  const scheme = grid.scheme as BoardScheme;
  const names = useMemo(
    () =>
      new Map(
        [
          ...scheme.languages.flatMap((s) => s.options),
          ...scheme.subjects.flatMap((g) => g.options),
        ].map((o) => [o.code, o.label]),
      ),
    [scheme],
  );
  const known = useMemo(() => new Set(names.keys()), [names]);
  const streams = useMemo(() => new Map(grid.streams.map((s) => [s.id, s])), [grid.streams]);
  const recorded = useMemo(
    () => Object.fromEntries(grid.rows.map((row) => [row.student_id, draftOf(row)])),
    [grid],
  );
  const [drafts, setDrafts] = useState<Record<string, Draft>>(recorded);
  const [source, setSource] = useState<"manual_entry" | "parent_form">("parent_form");
  const [fillStream, setFillStream] = useState("");
  const [saved, setSaved] = useState<{ recorded: number; streams: number } | null>(null);
  // `read`: the answer the drafts follow; `was`: what a field must differ from to count as
  // typed here. After a save that is what was sent, so a field put back meanwhile stays
  // (FR-DDA-517).
  const [base, setBase] = useState({ read: recorded, was: recorded });
  // What was typed here stays when the list is read again (FR-DDA-268).
  if (base.read !== recorded) {
    setBase({ read: recorded, was: recorded });
    setDrafts(keepTyped(base.was, drafts, recorded, ["stream"]));
  }

  const typos = Object.fromEntries(
    Object.entries(drafts).map(([id, d]) => [id, unknownCodes(parseCodes(d.subjects), known)]),
  );
  const blocked = Object.values(typos).some((list) => list.length > 0);
  const entries = grid.rows
    .map((row) => {
      const before = recorded[row.student_id];
      const after = drafts[row.student_id];
      return before && after ? entryFor(row.student_id, before, after) : null;
    })
    .filter((entry): entry is SeniorEntry => entry !== null);
  const dirty = entries.length > 0;
  useReportDirty(canEdit && dirty, onDirty);
  const save = useApiMutation(
    async (sent: Record<string, Draft>) => ({
      sent,
      out: await saveSectionGrid(api, grid.section_id, { source, rows: entries }),
    }),
    {
      onSuccess: ({ out, sent }) => {
        // What was sent is stored now; what was typed while it was on its way stays.
        const stored = Object.fromEntries(out.grid.rows.map((r) => [r.student_id, draftOf(r)]));
        setDrafts((current) => keepTyped(sent, current, stored));
        setBase((b) => ({ ...b, was: sent }));
        setSaved({ recorded: out.recorded, streams: out.streams_recorded });
        queryClient.setQueryData(SENIOR_KEYS.section(grid.section_id), out.grid);
      },
      invalidate: [SENIOR_KEYS.all],
    },
  );

  function set(studentId: string, change: Partial<Draft>) {
    setSaved(null);
    setDrafts((current) => {
      const draft = current[studentId];
      return draft ? { ...current, [studentId]: { ...draft, ...change } } : current;
    });
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (dirty && !blocked) save.mutate(drafts);
  }

  const streamOptions = grid.streams.map((s) => ({ value: s.id, label: s.name }));

  return (
    <form onSubmit={onSubmit} aria-label={t("grid.formLabel")}>
      <Card
        title={t("grid.title", { section: grid.class_section ?? "" })}
        description={t("grid.readyCount", {
          ready: formatCount(grid.ready_count, locale) ?? "",
          total: formatCount(grid.rows.length, locale) ?? "",
        })}
      >
        <div className="space-y-4">
          {!scheme.verified ? (
            <Alert tone="info" title={t("unverifiedTitle")}>
              {t("unverifiedBody")}
            </Alert>
          ) : null}
          {grid.streams.length === 0 ? (
            <Alert tone="warning" title={t("grid.noStreamsTitle")}>
              {t("grid.noStreamsBody")}
            </Alert>
          ) : null}
          {canEdit && grid.streams.length > 0 ? (
            <fieldset className="flex flex-wrap items-end gap-3 rounded-lg border border-border p-3">
              <legend className="px-1 text-sm font-semibold text-ink">{t("grid.fillTitle")}</legend>
              <SelectField
                label={t("grid.colStream")}
                className="w-64"
                value={fillStream}
                placeholder={t("choose")}
                options={streamOptions}
                onChange={(event) => setFillStream(event.target.value)}
              />
              <Button
                type="button"
                variant="secondary"
                disabled={!fillStream}
                onClick={() => {
                  setSaved(null);
                  setDrafts((current) =>
                    Object.fromEntries(
                      Object.entries(current).map(([id, d]) => [
                        id,
                        d.stream ? d : { ...d, stream: fillStream },
                      ]),
                    ),
                  );
                }}
              >
                {t("grid.fillButton")}
              </Button>
              <p className="basis-full text-sm text-ink-muted">{t("grid.fillHint")}</p>
            </fieldset>
          ) : null}
          <p id={hintId} className="text-sm text-ink-muted">
            {t("grid.subjectsHint")}
          </p>
          {grid.rows.length === 0 ? (
            <EmptyState title={t("grid.noStudentsTitle")} body={t("grid.noStudentsBody")} />
          ) : (
            <TableScroll label={t("grid.tableLabel")}>
              <Table stickyFirstColumn density="compact">
                <caption className="sr-only">{t("grid.tableLabel")}</caption>
                <THead>
                  <Tr>
                    <Th scope="col">{t("colStudent")}</Th>
                    <Th scope="col">{t("grid.colStream")}</Th>
                    <Th scope="col">{t("grid.colSubjects")}</Th>
                    <Th scope="col">{t("grid.colPhoto")}</Th>
                    <Th scope="col">{t("colStatus")}</Th>
                  </Tr>
                </THead>
                <TBody>
                  {grid.rows.map((row) => {
                    const draft = drafts[row.student_id];
                    if (!draft) return null;
                    const name = row.display_name ?? t("unnamed");
                    const who = (field: string) => `${field}: ${name}`;
                    const codes = parseCodes(draft.subjects);
                    const typo = typos[row.student_id] ?? [];
                    const stream = streams.get(draft.stream);
                    const missingRequired = withRequired(codes, stream).length > codes.length;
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
                          <Select
                            aria-label={who(t("grid.colStream"))}
                            className="w-52"
                            disabled={!canEdit || grid.streams.length === 0}
                            value={draft.stream}
                            placeholder={t("choose")}
                            // The student's own stream is named even when it is retired: it is
                            // still recorded, and "Choose" read as no stream at all.
                            options={
                              draft.stream && !streams.has(draft.stream)
                                ? [
                                    { value: draft.stream, label: t("grid.retiredStream") },
                                    ...streamOptions,
                                  ]
                                : streamOptions
                            }
                            onChange={(event) =>
                              set(row.student_id, { stream: event.target.value })
                            }
                          />
                        </Td>
                        <Td>
                          <div className="min-w-72 space-y-1">
                            <Input
                              aria-label={who(t("grid.colSubjects"))}
                              aria-describedby={hintId}
                              aria-invalid={typo.length > 0 || undefined}
                              inputMode="numeric"
                              autoComplete="off"
                              spellCheck={false}
                              className="font-mono"
                              disabled={!canEdit}
                              value={draft.subjects}
                              placeholder="301 042 043 041 044"
                              onChange={(event) =>
                                set(row.student_id, { subjects: event.target.value })
                              }
                            />
                            {typo.length > 0 ? (
                              <p className="text-sm text-danger" role="alert">
                                {t("grid.unknownCodes", { codes: typo.join(", ") })}
                              </p>
                            ) : (
                              <ol className="flex flex-wrap gap-x-2 gap-y-0.5 text-xs text-ink-muted">
                                {codes.map((code, index) => (
                                  <li key={code}>
                                    <span className="font-mono">{index + 1}.</span>{" "}
                                    {names.get(code) ?? code}
                                    {index === 5 ? ` (${t("additional")})` : ""}
                                  </li>
                                ))}
                              </ol>
                            )}
                            {canEdit && missingRequired ? (
                              <Button
                                type="button"
                                size="sm"
                                variant="ghost"
                                onClick={() =>
                                  set(row.student_id, {
                                    subjects: withRequired(codes, stream).join(" "),
                                  })
                                }
                              >
                                {t("grid.addRequired")}
                                <span className="sr-only">: {name}</span>
                              </Button>
                            ) : null}
                          </div>
                        </Td>
                        <Td>
                          <label className="inline-flex min-h-10 items-center gap-2 text-sm">
                            <input
                              type="checkbox"
                              className="size-4 accent-primary"
                              disabled={!canEdit}
                              checked={draft.photo}
                              onChange={(event) =>
                                set(row.student_id, { photo: event.target.checked })
                              }
                            />
                            <span>{t("grid.photoCollected")}</span>
                            <span className="sr-only">: {name}</span>
                          </label>
                        </Td>
                        <Td>
                          {row.ready ? (
                            <Badge tone="success">{t("ready")}</Badge>
                          ) : (
                            <div className="space-y-1">
                              <IssueList issues={row.issues} scheme={scheme} />
                              <StreamIssueList issues={row.stream_issues} names={names} />
                            </div>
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
          {saved ? (
            <Alert tone="success" live>
              {t("grid.saved", { count: saved.recorded, streams: saved.streams })}
            </Alert>
          ) : null}
          {canEdit && grid.rows.length > 0 ? (
            <SaveBar dirty={dirty}>
              <div className="flex flex-wrap items-center gap-3">
                <SelectField
                  label={t("grid.sourceLabel")}
                  className="w-56"
                  value={source}
                  options={[
                    { value: "parent_form", label: t("grid.source.parent_form") },
                    { value: "manual_entry", label: t("grid.source.manual_entry") },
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
                <Button type="submit" disabled={!dirty || blocked || save.isPending}>
                  {t("grid.save", { count: entries.length })}
                </Button>
              </div>
            </SaveBar>
          ) : null}
        </div>
      </Card>
    </form>
  );
}

/**
 * Class XI and XII subjects (ADR-0071, FR-SNR-018..023): per section, each student's stream
 * and subjects in the order the board's form takes them (the first five are the main
 * subjects), typed as CBSE codes. Nothing is corrected: what breaks a CBSE rule or the
 * stream is listed beside the student.
 */
export function SeniorSubjectsScreen() {
  const t = useTranslations("seniorSecondary");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(READ);
  const canEdit = can(SUBJECTS_EDIT);
  const { sections, loading } = useSectionOptions();
  const [sectionId, setSectionId] = useState("");
  const { onDirty, leave } = useSectionDraft();
  const grid = useQuery({
    queryKey: SENIOR_KEYS.section(sectionId),
    queryFn: () => fetchSectionGrid(api, sectionId),
    enabled: allowed && sectionId !== "",
    retry: false,
  });
  const header = (
    <PageHeader
      title={t("grid.pageTitle")}
      description={t("grid.description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("grid.pageTitle") }]}
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <LoadingState label={tc("loading")} />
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
      {sectionId === "" ? (
        <EmptyState title={t("grid.pickTitle")} body={t("grid.pickBody")} />
      ) : grid.error && (!data || !isTransientError(grid.error)) ? (
        <ApiErrorAlert error={grid.error} />
      ) : !data ? (
        <LoadingState label={tc("loading")} />
      ) : !data.applies || data.scheme === null ? (
        <EmptyState title={t("grid.notSeniorTitle")} body={t("grid.notSeniorBody")} />
      ) : (
        <>
          {/* A failed re-read says so above the form and leaves what was typed (FR-DDA-268). */}
          {grid.error ? <ApiErrorAlert error={grid.error} /> : null}
          <Grid key={data.section_id} grid={data} canEdit={canEdit} onDirty={onDirty} />
        </>
      )}
    </div>
  );
}
