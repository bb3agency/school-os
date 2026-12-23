"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button, ButtonLink, buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Icon } from "@/components/ui/Icon";
import { JobProgress } from "@/components/ui/JobProgress";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { BarList } from "@/components/charts/BarList";
import { Textarea } from "@/components/ui/Input";
import { Milestone } from "@/components/ui/Milestone";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { KEYS as INSIGHT_KEYS } from "@/features/insights/data";
import { LoadGate, SectionPicker, YearPicker } from "@/features/insights/parts";
import { isUnreachedSave, OfflineNotice, SaveFailedAlert } from "@/features/sheets/EntryRecovery";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { ApiError, newIdempotencyKey, useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { openFileUrl } from "@/lib/open-file-url";
import { useJustDone } from "@/lib/use-feel";
import { NARROW_QUERY, useMediaQuery } from "@/lib/use-media-query";
import {
  RC_KEYS,
  RC_PERM,
  approveBatch,
  batchPrintHref,
  cardPrintHref,
  changedRemarks,
  downloadUrl,
  draftRemarks,
  generateCards,
  lockExam,
  resultPercent,
  retryPdf,
  saveRemarks,
  useBatch,
  useReadiness,
  useRemarks,
  useResults,
  type Batch,
  type Card as ReportCard,
  type DraftSource,
  type Readiness,
  type RemarkDraft,
  type RemarkDrafts,
  type Remarks,
  type RemarksWriteOut,
  type SectionResults,
} from "./data";
import { CardLinkButton, ParentSharePanel } from "./ShareWithParents";

/**
 * FT-03 / FT-04 report cards (FR-MRK-047, FR-RC-008..FR-RC-022): pick a section and a term (or
 * the year), then see the computed results (never typed), type the class teacher's remarks, and
 * generate, approve and print the section's cards. Generating needs every exam of the period
 * locked: the screen lists the unlocked ones with a Lock button for exam managers.
 */
export function ReportCardsScreen() {
  const t = useTranslations("reportCards");
  const can = useStaffCan();
  const [year, setYear] = useState("");
  const [section, setSection] = useState("");
  const [period, setPeriod] = useState("");
  const allowed = can([RC_PERM.read, RC_PERM.remark, RC_PERM.generate, RC_PERM.marksRead]);
  const results = useResults(allowed ? section : "", period);
  // FR-PHN-002: remarks are only on this screen (ADR-0078: never text about a child on the
  // device), so another section or term asks first; the pickers are not links or Back.
  const tr = useTranslations("entryRecovery");
  const [unsaved, setUnsaved] = useState(false);
  const onUnsaved = useCallback((value: boolean) => setUnsaved(value), []);
  const leave = (change: () => void) => {
    if (!unsaved || window.confirm(tr("switchWarning"))) change();
  };
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          can(RC_PERM.examManage) ? (
            <ButtonLink href="/report-cards/schemes" variant="secondary">
              {t("schemesLink")}
            </ButtonLink>
          ) : null
        }
      />
      {!allowed ? (
        <Alert tone="info" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      ) : (
        <>
          <div className="grid max-w-2xl items-end gap-3 sm:grid-cols-2 sm:gap-4">
            <YearPicker
              value={year}
              wholeSchool={can([RC_PERM.generate, RC_PERM.structure])}
              onChange={(id) =>
                leave(() => {
                  setYear(id);
                  setSection("");
                  setPeriod("");
                })
              }
            />
            <SectionPicker
              yearId={year}
              permission="report_card.read"
              value={section}
              onChange={(id) =>
                leave(() => {
                  setSection(id);
                  setPeriod("");
                })
              }
              label={t("section")}
            />
            {section !== "" && results.status === "ready" && results.data.periods.length > 0 ? (
              <SelectField
                label={t("period")}
                value={period || results.data.period}
                onChange={(event) => {
                  const next = event.target.value;
                  leave(() => setPeriod(next));
                }}
                options={results.data.periods.map((p) => ({ value: p.key, label: p.name }))}
              />
            ) : null}
          </div>
          {section === "" ? (
            <EmptyState
              illustration="records-almirah"
              title={t("pickTitle")}
              body={t("pickBody")}
            />
          ) : (
            <LoadGate data={results}>
              {(data) =>
                data.scheme_key === null ? (
                  <Alert tone="info" title={t("noSchemeTitle")}>
                    {t("noSchemeBody")}
                  </Alert>
                ) : (
                  <Tabs
                    label={t("tabsLabel")}
                    items={[
                      {
                        id: "results",
                        label: t("tabs.results"),
                        panel: <ResultsTable data={data} />,
                      },
                      {
                        id: "remarks",
                        label: t("tabs.remarks"),
                        panel: (
                          <RemarksPanel
                            key={`${data.section.id}:${data.period}`}
                            sectionId={data.section.id}
                            period={data.period}
                            onUnsaved={onUnsaved}
                          />
                        ),
                      },
                      {
                        id: "cards",
                        label: t("tabs.cards"),
                        panel: (
                          // Keyed: the batch just generated belongs to one section and term.
                          <CardsPanel
                            key={`${data.section.id}:${data.period}`}
                            sectionId={data.section.id}
                            period={data.period}
                          />
                        ),
                      },
                    ]}
                  />
                )
              }
            </LoadGate>
          )}
        </>
      )}
    </div>
  );
}

function ResultsTable({ data }: { data: SectionResults }) {
  const t = useTranslations("reportCards.results");
  const narrow = useMediaQuery(NARROW_QUERY);
  const grades = gradeCounts(data.students);
  if (data.students.length === 0) {
    return <EmptyState icon="users" title={t("emptyTitle")} body={t("emptyBody")} />;
  }
  const unlocked = data.exams.filter((e) => !e.locked).length;
  return (
    <div className="space-y-5">
      <Card
        title={t("title", { section: data.section.label })}
        description={t("description", { scheme: data.scheme_name ?? "" })}
      >
        <div className="space-y-4">
          {unlocked > 0 ? (
            <Alert tone="warning" title={t("unlockedTitle", { count: unlocked })}>
              {t("unlockedBody")}
            </Alert>
          ) : null}
          {data.unlinked_papers > 0 ? (
            <Alert tone="info" title={t("unlinkedTitle", { count: data.unlinked_papers })}>
              {t("unlinkedBody")}
            </Alert>
          ) : null}
          {narrow ? (
            // A phone shows each child's result in one line; the subjects open under it.
            <ul
              aria-label={t("tableLabel", { section: data.section.label })}
              className="-mx-4 divide-y divide-border border-y border-border"
            >
              {data.students.map((row) => (
                <li key={row.student.student_id}>
                  <details className="group/row">
                    <summary className="flex min-h-12 cursor-pointer list-none items-center gap-3 px-4 py-2 [&::-webkit-details-marker]:hidden">
                      <span className="num w-6 shrink-0 text-end font-mono text-sm text-ink-muted">
                        {row.student.roll_no ?? "—"}
                      </span>
                      <span className="min-w-0 flex-1 text-sm font-semibold break-words text-ink">
                        {row.student.full_name ?? t("unnamed")}
                      </span>
                      <span className="num text-sm font-semibold text-ink">
                        {resultPercent(row.overall_percent)}
                        {row.overall_grade ? (
                          <span className="ms-2 font-normal text-ink-muted">
                            {row.overall_grade}
                          </span>
                        ) : null}
                      </span>
                      <Icon
                        name="chevronDown"
                        className="size-4 shrink-0 text-ink-muted group-open/row:rotate-180"
                      />
                    </summary>
                    <dl className="grid grid-cols-[1fr_auto_2.5rem] gap-x-3 gap-y-1 px-4 pb-3 ps-13 text-sm">
                      {data.subjects.map((s) => {
                        const r = row.results.find((result) => result.subject_id === s.id);
                        return (
                          <div key={s.id} className="contents">
                            <dt className="text-ink-muted">{s.name}</dt>
                            <dd className="num text-end">{r ? resultPercent(r.percent) : "—"}</dd>
                            <dd className="text-ink-muted">{r?.grade ?? ""}</dd>
                          </div>
                        );
                      })}
                    </dl>
                  </details>
                </li>
              ))}
            </ul>
          ) : (
            <TableScroll label={t("tableLabel", { section: data.section.label })}>
              <Table density="compact">
                <THead>
                  <Tr>
                    <Th>{t("roll")}</Th>
                    <Th>{t("student")}</Th>
                    {data.subjects.map((s) => (
                      <Th key={s.id} numeric>
                        <abbr title={s.name} className="no-underline">
                          {s.code}
                        </abbr>
                      </Th>
                    ))}
                    <Th numeric>{t("overall")}</Th>
                  </Tr>
                </THead>
                <TBody>
                  {data.students.map((row) => {
                    const bySubject = new Map(row.results.map((r) => [r.subject_id, r]));
                    return (
                      <Tr key={row.student.student_id}>
                        <Td>
                          <span className="num font-mono">{row.student.roll_no ?? "—"}</span>
                        </Td>
                        <Td>{row.student.full_name ?? t("unnamed")}</Td>
                        {data.subjects.map((s) => {
                          const r = bySubject.get(s.id);
                          return (
                            <Td key={s.id} numeric>
                              {r ? (
                                <>
                                  <span className="num block">{resultPercent(r.percent)}</span>
                                  <span className="block text-xs text-ink-muted">
                                    {r.grade ?? ""}
                                  </span>
                                </>
                              ) : (
                                "—"
                              )}
                            </Td>
                          );
                        })}
                        <Td numeric>
                          <span className="num block font-semibold">
                            {resultPercent(row.overall_percent)}
                          </span>
                          <span className="block text-xs text-ink-muted">
                            {row.overall_grade ?? ""}
                          </span>
                        </Td>
                      </Tr>
                    );
                  })}
                </TBody>
              </Table>
            </TableScroll>
          )}
          <p className="text-sm text-ink-muted">{t("derivedNote")}</p>
        </div>
      </Card>
      {grades.length > 1 ? (
        <Card title={t("gradesTitle")}>
          <BarList
            caption={t("gradesTitle")}
            nameHeader={t("grade")}
            valueHeader={t("students")}
            share
            rows={grades.map(([grade, count]) => ({
              id: grade,
              name: grade,
              value: count,
              text: String(count),
            }))}
          />
        </Card>
      ) : null}
    </div>
  );
}

/** How many children have each overall grade, best first (the order of their percentages). */
export function gradeCounts(students: SectionResults["students"]): [string, number][] {
  const best = new Map<string, { count: number; top: number }>();
  for (const row of students) {
    if (!row.overall_grade) continue;
    const now = best.get(row.overall_grade) ?? { count: 0, top: 0 };
    best.set(row.overall_grade, {
      count: now.count + 1,
      top: Math.max(now.top, Number(row.overall_percent ?? 0)),
    });
  }
  return [...best]
    .sort(([, a], [, b]) => b.top - a.top)
    .map(([grade, { count }]): [string, number] => [grade, count]);
}

function RemarksPanel({
  sectionId,
  period,
  onUnsaved,
}: {
  sectionId: string;
  period: string;
  onUnsaved: (unsaved: boolean) => void;
}) {
  const can = useStaffCan();
  const remarks = useRemarks(sectionId, period, can([RC_PERM.remark, RC_PERM.read]));
  return (
    <LoadGate data={remarks}>
      {(data) => (
        // One section and term per panel (keyed above): a save keeps the form, so the remaining
        // draft suggestions and "Remarks saved" stay on screen.
        <RemarksForm data={data} canWrite={can(RC_PERM.remark)} onUnsaved={onUnsaved} />
      )}
    </LoadGate>
  );
}

function RemarksForm({
  data,
  canWrite,
  onUnsaved,
}: {
  data: Remarks;
  canWrite: boolean;
  /** Whether typed remarks are not saved yet (false once saved or unmounted). */
  onUnsaved: (unsaved: boolean) => void;
}) {
  const t = useTranslations("reportCards.remarks");
  const tr = useTranslations("entryRecovery");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const narrow = useMediaQuery(NARROW_QUERY);
  const formRef = useRef<HTMLFormElement>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState<RemarksWriteOut | null>(null);
  // ADR-0065: suggestions from "Draft remarks", and which boxes started from one.
  const [suggested, setSuggested] = useState<RemarkDrafts | null>(null);
  const [origins, setOrigins] = useState<Record<string, DraftSource>>({});
  // The remark each box was typed over: the form outlives a refetch, so a remark someone else
  // saved meanwhile must be refused (412), not overwritten unseen.
  const [bases, setBases] = useState<Record<string, number>>({});
  // Children whose stored remark someone else changed under the typed one (412): what is
  // saved now is shown under the box, and the next save is this person's decision.
  const [conflicts, setConflicts] = useState<ReadonlySet<string>>(new Set());
  // Remarks are written over several evenings: show only the children still without one. Who is
  // listed is settled when the choice is made, so a box never disappears while it is typed in.
  const [only, setOnly] = useState<ReadonlySet<string> | null>(null);
  const entries = changedRemarks(
    {
      ...data,
      students: data.students.map((row) => ({
        ...row,
        version: bases[row.student.student_id] ?? row.version,
      })),
    },
    drafts,
    origins,
  );
  useEffect(() => {
    onUnsaved(canWrite && entries.length > 0);
  }, [canWrite, entries.length, onUnsaved]);
  useEffect(() => () => onUnsaved(false), [onUnsaved]);
  // FR-PHN-002: Back, a link, a reload or a closed tab asks first.
  useUnsavedChangesWarning(canWrite && entries.length > 0, tr("leaveWarning"));
  const write = (id: string, text: string) => {
    setSaved(null);
    if (!save.isPending) save.reset();
    setDrafts((d) => ({ ...d, [id]: text }));
    const stored = data.students.find((row) => row.student.student_id === id);
    if (stored) setBases((b) => (id in b ? b : { ...b, [id]: stored.version }));
  };
  const canDraft = canWrite && data.drafting !== "off";
  const draft = useApiMutation(
    () => draftRemarks(api, data.section.id, data.period, data.drafting === "ai"),
    { onSuccess: setSuggested },
  );
  const suggestions = new Map<string, RemarkDraft>(
    (suggested?.drafts ?? []).map((d) => [d.student_id, d]),
  );
  const acceptDraft = (id: string, suggestion: RemarkDraft) => {
    write(id, suggestion.text ?? "");
    setOrigins((o) => ({ ...o, [id]: suggestion.source ?? "phrase_bank" }));
  };
  const tooLong = data.students.some(
    (row) => (drafts[row.student.student_id] ?? "").trim().length > data.max_chars,
  );
  const save = useApiMutation(() => saveRemarks(api, data.section.id, data.period, entries), {
    invalidate: [RC_KEYS.all],
    onSuccess: setSaved,
  });
  const changed = save.error instanceof ApiError && save.error.code === "remarks_changed";
  // FR-PHN-004: the save did reach the school although its answer was lost: read again, every
  // typed remark is what is stored, so there is nothing left to save and nothing went wrong.
  const arrived = save.isError && entries.length === 0 && Object.keys(drafts).length > 0;
  /** Someone else saved meanwhile: show their remarks, keep the typed ones for a second look. */
  const takeTheirs = async () => {
    const key = RC_KEYS.remarks(data.section.id, data.period);
    await queryClient.invalidateQueries({ queryKey: key });
    const now = queryClient.getQueryData<Remarks>(key);
    if (!now || queryClient.getQueryState(key)?.status === "error") return;
    const theirs = now.students.filter((row) => {
      const id = row.student.student_id;
      const typed = drafts[id]?.trim();
      return typed !== undefined && bases[id] !== row.version && typed !== (row.remark ?? "");
    });
    setConflicts(new Set(theirs.map((row) => row.student.student_id)));
    setBases({});
  };
  /** One child's remark box (or the stored text), used by the table and the phone list. */
  const remarkCell = (row: Remarks["students"][number]) => {
    const id = row.student.student_id;
    const name = row.student.full_name ?? t("unnamed");
    const value = drafts[id] ?? row.remark ?? "";
    const length = value.trim().length;
    const counter = `remark-count-${id}`;
    const suggestion = suggestions.get(id);
    return canWrite ? (
      <div className="sm:min-w-72">
        <Textarea
          aria-label={t("remarkFor", { name })}
          aria-describedby={counter}
          aria-invalid={length > data.max_chars || undefined}
          rows={2}
          value={value}
          maxLength={data.max_chars + 50}
          onChange={(event) => write(id, event.target.value)}
          onKeyDown={(event) => {
            if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
              event.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <span
          id={counter}
          className={length > data.max_chars ? "text-xs text-danger" : "text-xs text-ink-muted"}
        >
          {t("count", { length, max: data.max_chars })}
        </span>
        {conflicts.has(id) ? (
          <p className="mt-1 text-sm text-ink">
            {row.remark ? t("savedNow", { remark: row.remark }) : t("savedNowNone")}
          </p>
        ) : null}
        {suggestion?.text && suggestion.text !== value.trim() ? (
          <div className="mt-2 space-y-1 rounded-md border border-border-soft bg-surface-muted p-2">
            <p className="text-xs font-semibold text-ink-muted">
              {t(suggestion.source === "ai" ? "drafts.fromAi" : "drafts.fromPhraseBank")}
            </p>
            <p id={`remark-draft-${id}`} className="text-sm">
              {suggestion.text}
            </p>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-describedby={`remark-draft-${id}`}
              onClick={() => acceptDraft(id, suggestion)}
            >
              {t("drafts.use", { name })}
            </Button>
          </div>
        ) : null}
      </div>
    ) : (
      <span className="text-sm">{row.remark ?? t("none")}</span>
    );
  };

  if (data.students.length === 0) {
    return <EmptyState icon="users" title={t("emptyTitle")} body={t("emptyBody")} />;
  }
  const textOf = (row: Remarks["students"][number]) =>
    (drafts[row.student.student_id] ?? row.remark ?? "").trim();
  const written = data.students.filter((row) => textOf(row) !== "").length;
  const listed = only
    ? data.students.filter((row) => only.has(row.student.student_id))
    : data.students;
  return (
    <Card title={t("title", { section: data.section.label })} description={t("description")}>
      <form
        ref={formRef}
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (entries.length === 0 || tooLong || save.isPending) return;
          const sent = drafts;
          setConflicts(new Set());
          save.mutate(undefined, {
            onError: (failure) => {
              if (failure instanceof ApiError && failure.code === "remarks_changed")
                void takeTheirs();
            },
            // Once the saved remarks are read again: forget what was sent, keep later typing.
            onSuccess: () => {
              const written = new Set(entries.map((entry) => entry.student_id));
              const drop = <T,>(now: Record<string, T>) =>
                Object.fromEntries(Object.entries(now).filter(([id]) => !written.has(id)));
              setDrafts((now) =>
                Object.fromEntries(Object.entries(now).filter(([id, text]) => sent[id] !== text)),
              );
              // The stored remark is this form's own now; a later rewrite is not a draft's.
              setBases(drop);
              setOrigins(drop);
            },
          });
        }}
      >
        {canWrite ? <OfflineNotice /> : null}
        {canDraft ? (
          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="button"
              variant="secondary"
              onClick={() => draft.mutate(undefined)}
              disabled={draft.isPending}
              loading={draft.isPending}
            >
              {t("drafts.action")}
            </Button>
            <p className="text-sm text-ink-muted">
              {t(data.drafting === "ai" ? "drafts.introAi" : "drafts.introPhraseBank")}
            </p>
          </div>
        ) : null}
        <ApiErrorAlert error={draft.error} />
        {suggested ? (
          <Alert
            tone="info"
            live
            title={t("drafts.readyTitle", {
              count: suggested.drafts.filter((d) => d.text !== null).length,
            })}
          >
            {suggested.fallback_reason && suggested.fallback_reason !== "ai_not_requested"
              ? t("drafts.fallback")
              : t("drafts.readyBody")}
          </Alert>
        ) : null}
        {canWrite && (only !== null || (written > 0 && written < data.students.length)) ? (
          <SegmentedControl
            legend={t("show")}
            size="sm"
            value={only ? "missing" : "all"}
            onValueChange={(value) =>
              setOnly(
                value === "missing"
                  ? new Set(
                      data.students
                        .filter((row) => textOf(row) === "")
                        .map((row) => row.student.student_id),
                    )
                  : null,
              )
            }
            options={[
              { value: "all", label: t("showAll", { count: data.students.length }) },
              {
                value: "missing",
                label: t("showMissing", { count: only?.size ?? data.students.length - written }),
              },
            ]}
          />
        ) : null}
        {narrow ? (
          // FR-PHN-003: on a phone the child's name stands above the box (the table put it beside,
          // out of sight once the box was in view).
          <ul
            aria-label={t("tableLabel", { section: data.section.label })}
            className="-mx-4 divide-y divide-border border-y border-border"
          >
            {listed.map((row) => (
              <li key={row.student.student_id} className="space-y-1.5 px-4 py-3">
                <p className="flex min-w-0 items-baseline gap-3">
                  <span className="num font-mono text-sm text-ink-muted">
                    {row.student.roll_no ?? "—"}
                  </span>
                  <span className="min-w-0 font-semibold break-words">
                    {row.student.full_name ?? t("unnamed")}
                  </span>
                </p>
                {remarkCell(row)}
              </li>
            ))}
          </ul>
        ) : (
          <TableScroll label={t("tableLabel", { section: data.section.label })}>
            <Table>
              <THead>
                <Tr>
                  <Th>{t("roll")}</Th>
                  <Th>{t("student")}</Th>
                  <Th>{t("remark")}</Th>
                </Tr>
              </THead>
              <TBody>
                {listed.map((row) => (
                  <Tr key={row.student.student_id}>
                    <Td>
                      <span className="num font-mono">{row.student.roll_no ?? "—"}</span>
                    </Td>
                    <Td>{row.student.full_name ?? t("unnamed")}</Td>
                    <Td>{remarkCell(row)}</Td>
                  </Tr>
                ))}
              </TBody>
            </Table>
          </TableScroll>
        )}
        <p className="text-sm text-ink-muted">{t("hint")}</p>
        {arrived ? (
          <Alert tone="success" live title={t("savedTitle")}>
            {t("arrived")}
          </Alert>
        ) : changed ? (
          <Alert tone="warning" live title={t("changedTitle")}>
            {t("changedBody")}
          </Alert>
        ) : isUnreachedSave(save.error) ? (
          <SaveFailedAlert
            pending={save.isPending}
            kept={false}
            onRetry={() => formRef.current?.requestSubmit()}
          />
        ) : (
          <ApiErrorAlert error={save.error} />
        )}
        {saved ? (
          <Alert tone="success" live title={t("savedTitle")}>
            {t("saved", { saved: saved.saved, removed: saved.removed })}
          </Alert>
        ) : null}
        {canWrite ? (
          <SaveBar
            dirty={entries.length > 0}
            summary={
              <span className="num font-semibold text-ink">
                {t("written", { written, total: data.students.length })}
              </span>
            }
          >
            <Button
              type="submit"
              disabled={entries.length === 0 || tooLong || save.isPending}
              loading={save.isPending}
            >
              {t("save", { count: entries.length })}
            </Button>
          </SaveBar>
        ) : null}
      </form>
    </Card>
  );
}

const PDF_PILL: Record<ReportCard["pdf_status"], PillVariant> = {
  none: "tag",
  queued: "progress",
  ready: "done",
  failed: "negative",
};

function CardsPanel({ sectionId, period }: { sectionId: string; period: string }) {
  const can = useStaffCan();
  const readiness = useReadiness(
    sectionId,
    period,
    can([RC_PERM.read, RC_PERM.generate, RC_PERM.approve]),
  );
  return <LoadGate data={readiness}>{(data) => <CardsWork readiness={data} />}</LoadGate>;
}

function CardsWork({ readiness }: { readiness: Readiness }) {
  const t = useTranslations("reportCards.cards");
  const can = useStaffCan();
  const api = useBffClient("staff");
  const [generated, setGenerated] = useState<Batch | null>(null);
  const batch = useBatch(generated?.id ?? readiness.batch_id ?? null);
  const lock = useApiMutation((examId: string) => lockExam(api, examId), {
    // The marks screen shows the same lock (its grid turns read-only), so its keys go stale too.
    invalidate: [RC_KEYS.all, INSIGHT_KEYS.exams, INSIGHT_KEYS.marksAll],
  });
  const generate = useApiMutation(
    () => generateCards(api, readiness.section.id, readiness.period, newIdempotencyKey()),
    { invalidate: [RC_KEYS.all], onSuccess: setGenerated },
  );
  const canGenerate = can(RC_PERM.generate);
  const canLock = can(RC_PERM.examManage);
  return (
    <div className="space-y-6">
      <Card title={t("readyTitle")} description={t("readyBody")}>
        <div className="space-y-4">
          {readiness.exams.length === 0 ? (
            <Alert tone="info" title={t("noExamsTitle")}>
              {t("noExamsBody")}
            </Alert>
          ) : (
            <ul className="divide-y divide-line rounded-md border border-line">
              {readiness.exams.map((exam) => (
                <li key={exam.exam_id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                  <span className="font-mono text-sm">{exam.exam_type}</span>
                  <span className="flex-1">{exam.name}</span>
                  <span className="num text-sm text-ink-muted">
                    {t("papers", { count: exam.papers })}
                  </span>
                  {exam.locked ? (
                    <Pill variant="done">{t("locked")}</Pill>
                  ) : canLock ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => lock.mutate(exam.exam_id)}
                      disabled={lock.isPending}
                    >
                      <Icon name="lock" className="size-4" />
                      {t("lock", { name: exam.exam_type })}
                    </Button>
                  ) : (
                    <Pill variant="review">{t("notLocked")}</Pill>
                  )}
                </li>
              ))}
            </ul>
          )}
          {readiness.unlocked_exam_ids.length > 0 ? (
            <Alert tone="warning" title={t("lockFirstTitle")}>
              {canLock ? t("lockFirstBody") : t("lockFirstAsk")}
            </Alert>
          ) : null}
          {readiness.missing_exam_types.length > 0 ? (
            <p className="text-sm text-ink-muted">
              {t("missing", { types: readiness.missing_exam_types.join(", ") })}
            </p>
          ) : null}
          <p className="text-sm text-ink-muted">
            {t("remarksWritten", {
              written: readiness.remarks_written,
              students: readiness.students,
            })}
          </p>
          <ApiErrorAlert error={lock.error} />
          <ApiErrorAlert error={generate.error} />
          {canGenerate ? (
            <div className="flex flex-wrap items-center gap-3">
              <Button
                onClick={() => generate.mutate(undefined)}
                disabled={!readiness.ready || generate.isPending}
                loading={generate.isPending}
              >
                {readiness.batch_id ? t("regenerate") : t("generate")}
              </Button>
              <span className="text-sm text-ink-muted">
                {readiness.batch_id ? t("regenerateHint") : t("generateHint")}
              </span>
            </div>
          ) : null}
        </div>
      </Card>
      {readiness.batch_id || generated ? (
        <LoadGate data={batch}>{(data) => <BatchCard batch={data} />}</LoadGate>
      ) : null}
    </div>
  );
}

function BatchCard({ batch }: { batch: Batch }) {
  const t = useTranslations("reportCards.cards");
  const can = useStaffCan();
  const api = useBffClient("staff");
  const approve = useApiMutation(() => approveBatch(api, batch), { invalidate: [RC_KEYS.all] });
  const retry = useApiMutation((cardId: string) => retryPdf(api, cardId), {
    invalidate: [RC_KEYS.all],
  });
  const [downloadError, setDownloadError] = useState<unknown>(undefined);
  const approved = batch.status === "approved";
  const justApproved = useJustDone(`report-cards:${batch.id}`, approved);
  async function download(cardId: string) {
    setDownloadError(undefined);
    try {
      openFileUrl((await downloadUrl(api, cardId)).url);
    } catch (failure) {
      setDownloadError(failure);
    }
  }
  return (
    <Card
      title={t("batchTitle", { section: batch.section.label, period: batch.period_name })}
      description={
        approved
          ? t("approvedOn", { date: formatDate(batch.approved_at) ?? "" })
          : t("waiting", { generation: batch.generation })
      }
      actions={
        <a
          href={batchPrintHref(batch.id)}
          target="_blank"
          rel="noopener noreferrer"
          className={buttonClasses(approved ? "primary" : "secondary", "md")}
        >
          <Icon name="file" className="size-4" />
          {t("printAll")}
          <span className="sr-only"> ({t("newTab")})</span>
        </a>
      }
    >
      <div className="space-y-4">
        {approved && justApproved ? (
          <Milestone
            celebrate
            title={t("approvedOn", { date: formatDate(batch.approved_at) ?? "" })}
          />
        ) : null}
        {batch.outdated ? (
          <Alert tone="warning" title={t("outdatedTitle")}>
            {approved ? t("outdatedApproved") : t("outdatedDraft")}
          </Alert>
        ) : null}
        {!approved ? (
          <Alert tone="info" title={t("draftTitle")}>
            {t("draftBody")}
          </Alert>
        ) : batch.pdfs_ready < batch.cards ? (
          <JobProgress
            state={batch.items.some((card) => card.pdf_status === "queued") ? "running" : "stopped"}
            title={t("pdfsMaking")}
            done={batch.pdfs_ready}
            total={batch.cards}
          >
            {t("pdfsLeave")}
          </JobProgress>
        ) : (
          <p className="text-sm text-ink-muted">
            {t("pdfs", { ready: batch.pdfs_ready, cards: batch.cards })}
          </p>
        )}
        {batch.print_rank ? <p className="text-sm text-ink-muted">{t("rankOn")}</p> : null}
        {!approved && can(RC_PERM.approve) ? (
          <div className="flex flex-wrap items-center gap-3">
            <Button
              onClick={() => approve.mutate(undefined)}
              disabled={approve.isPending || batch.outdated}
              loading={approve.isPending}
            >
              {t("approve", { count: batch.cards })}
            </Button>
            <span className="text-sm text-ink-muted">{t("approveHint")}</span>
          </div>
        ) : null}
        {approved ? <ParentSharePanel batch={batch} /> : null}
        <ApiErrorAlert error={approve.error} />
        <ApiErrorAlert error={retry.error} />
        <ApiErrorAlert error={downloadError} />
        <TableScroll label={t("tableLabel", { section: batch.section.label })}>
          <Table>
            <THead>
              <Tr>
                <Th>{t("roll")}</Th>
                <Th>{t("student")}</Th>
                <Th>{t("pdf")}</Th>
                <Th>{t("actions")}</Th>
              </Tr>
            </THead>
            <TBody>
              {batch.items.map((card) => (
                <Tr key={card.id}>
                  <Td>
                    <span className="num font-mono">{card.student.roll_no ?? "—"}</span>
                  </Td>
                  <Td>{card.student.full_name ?? t("unnamed")}</Td>
                  <Td>
                    <Pill variant={PDF_PILL[card.pdf_status]}>
                      {t(`pdfStatus.${card.pdf_status}`)}
                    </Pill>
                  </Td>
                  <Td>
                    <div className="flex flex-wrap gap-2">
                      <a
                        href={cardPrintHref(card.id)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className={buttonClasses("ghost", "sm")}
                      >
                        {t("preview")}
                        <span className="sr-only">
                          {" "}
                          {card.student.full_name ?? ""} ({t("newTab")})
                        </span>
                      </a>
                      {card.pdf_status === "ready" && can(RC_PERM.read) ? (
                        <Button variant="ghost" size="sm" onClick={() => void download(card.id)}>
                          {t("download")}
                        </Button>
                      ) : null}
                      {approved ? (
                        <CardLinkButton
                          cardId={card.id}
                          studentName={card.student.full_name ?? t("unnamed")}
                        />
                      ) : null}
                      {card.pdf_status === "failed" && can(RC_PERM.generate) ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => retry.mutate(card.id)}
                          disabled={retry.isPending}
                        >
                          {t("retry")}
                        </Button>
                      ) : null}
                    </div>
                  </Td>
                </Tr>
              ))}
            </TBody>
          </Table>
        </TableScroll>
      </div>
    </Card>
  );
}
