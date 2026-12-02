"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { NumberField } from "@/components/form/NumberField";
import { Card } from "@/components/ui/Card";
import { FoldCard } from "@/components/ui/FoldCard";
import { EmptyState } from "@/components/ui/EmptyState";
import { TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { NoYearNote } from "@/features/academic-structure/NoYearNote";
import { useStructureLists } from "@/features/academic-structure/data";
import { KEYS as INSIGHT_KEYS } from "@/features/insights/data";
import { RC_KEYS } from "@/features/report-cards/data";
import { LoadGate } from "./LoadGate";
import { newIdempotencyKey, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import * as z from "@/lib/zod";
import {
  BOARDS,
  LANGUAGE_GROUPS,
  SUBJECT_KEYS,
  SUBJECT_PERM,
  addDefaults,
  addSubject,
  applyMapping,
  previewMapping,
  updateSubject,
  useCatalogue,
  useMapping,
  type Board,
  type ClassSubjects,
  type FreeTextSubject,
  type LanguageGroup,
  type MappingPreview,
  type Subject,
  type SubjectCatalogue,
  type SubjectDefaults,
} from "./data";

const MARKS = /^(?:\d{1,4}(?:\.\d{0,2})?|\.\d{1,2})$/;

const checked = (form: HTMLFormElement, name: string) =>
  (form.elements.namedItem(name) as HTMLInputElement | null)?.checked ?? false;

const maxMarks = z
  .string()
  .trim()
  .refine((v) => MARKS.test(v) && Number(v) > 0 && Number(v) <= 1000, { error: "invalid" });

const subjectSchema = z.object({
  class_id: z.string().trim().min(1, { error: "required" }),
  code: z
    .string()
    .trim()
    .regex(/^[A-Za-z0-9][A-Za-z0-9-]{0,11}$/, { error: "invalid" }),
  name: z.string().trim().min(1, { error: "required" }).max(60, { error: "tooLong" }),
  max_marks: maxMarks,
  language_group: z.string().trim(),
  optional: z.boolean(),
});

const editSchema = z.object({
  code: z
    .string()
    .trim()
    .regex(/^[A-Za-z0-9][A-Za-z0-9-]{0,11}$/, { error: "invalid" }),
  name: z.string().trim().min(1, { error: "required" }).max(60, { error: "tooLong" }),
  max_marks: maxMarks,
  language_group: z.string().trim(),
  optional: z.boolean(),
  retired: z.boolean(),
});

/** "Not a language" and the three language groups, for a select. */
function useLanguageOptions() {
  const t = useTranslations("subjects.language");
  return [
    { value: "", label: t("none") },
    ...LANGUAGE_GROUPS.map((g) => ({ value: g, label: t(g) })),
  ];
}

/** Add a subject to one class (tenant.structure.manage; FR-MRK-028). */
function AddSubjectDialog({
  yearId,
  classes,
}: {
  yearId: string;
  classes: readonly ClassSubjects[];
}) {
  const t = useTranslations("subjects");
  const api = useBffClient("staff");
  const languages = useLanguageOptions();
  return (
    <ActionDialog
      triggerLabel={t("add.trigger")}
      title={t("add.title")}
      description={t("add.description")}
      confirmLabel={t("add.save")}
      schema={subjectSchema}
      errorNamespace="subjects"
      invalidate={[SUBJECT_KEYS.all]}
      extra={(form) => ({ optional: checked(form, "optional") })}
      submit={(data, key) =>
        addSubject(
          api,
          yearId,
          {
            class_id: data.class_id,
            code: data.code,
            name: data.name,
            max_marks: data.max_marks,
            optional: data.optional,
            language_group: (data.language_group || null) as LanguageGroup | null,
          },
          key,
        )
      }
    >
      {(errors) => (
        <>
          <SelectField
            name="class_id"
            label={t("add.class")}
            defaultValue=""
            placeholder={t("add.chooseClass")}
            error={errors.class_id}
            options={classes.map((c) => ({ value: c.class_id, label: c.label }))}
          />
          <div className="grid gap-4 sm:grid-cols-[10rem_1fr]">
            <TextField
              name="code"
              label={t("fields.code")}
              hint={t("fields.codeHint")}
              maxLength={12}
              autoComplete="off"
              error={errors.code}
            />
            <TextField
              name="name"
              label={t("fields.name")}
              maxLength={60}
              autoComplete="off"
              error={errors.name}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <NumberField
              name="max_marks"
              label={t("fields.maxMarks")}
              min={1}
              max={1000}
              decimals={2}
              defaultValue="100"
              error={errors.max_marks}
            />
            <SelectField
              name="language_group"
              label={t("fields.language")}
              defaultValue=""
              options={languages}
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" name="optional" className="size-4 accent-primary" />
            {t("fields.optional")}
          </label>
        </>
      )}
    </ActionDialog>
  );
}

/** Change a subject (FR-MRK-029): code and name only while no marks use it. */
function EditSubjectDialog({ subject }: { subject: Subject }) {
  const t = useTranslations("subjects");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const languages = useLanguageOptions();
  return (
    <ActionDialog
      triggerLabel={t("edit.trigger")}
      triggerVariant="secondary"
      triggerSize="sm"
      triggerDescription={t("edit.triggerFor", { name: subject.name })}
      title={t("edit.title", { name: subject.name })}
      description={subject.in_use ? t("edit.inUse") : t("edit.description")}
      confirmLabel={t("edit.save")}
      schema={editSchema}
      errorNamespace="subjects"
      invalidate={[SUBJECT_KEYS.all]}
      extra={(form) => ({
        optional: checked(form, "optional"),
        retired: checked(form, "retired"),
      })}
      submit={async (data) => {
        try {
          return await updateSubject(api, subject, {
            ...(subject.in_use ? {} : { code: data.code, name: data.name }),
            max_marks: data.max_marks,
            optional: data.optional,
            language_group: (data.language_group || "") as LanguageGroup | "",
            retired: data.retired,
          });
        } catch (failure) {
          void queryClient.invalidateQueries({ queryKey: SUBJECT_KEYS.all });
          throw failure;
        }
      }}
    >
      {(errors) => (
        <>
          <div className="grid gap-4 sm:grid-cols-[10rem_1fr]">
            <TextField
              name="code"
              label={t("fields.code")}
              maxLength={12}
              defaultValue={subject.code}
              readOnly={subject.in_use}
              error={errors.code}
            />
            <TextField
              name="name"
              label={t("fields.name")}
              maxLength={60}
              defaultValue={subject.name}
              readOnly={subject.in_use}
              error={errors.name}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <NumberField
              name="max_marks"
              label={t("fields.maxMarks")}
              min={1}
              max={1000}
              decimals={2}
              defaultValue={String(Number(subject.max_marks))}
              error={errors.max_marks}
            />
            <SelectField
              name="language_group"
              label={t("fields.language")}
              defaultValue={subject.language_group ?? ""}
              options={languages}
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              name="optional"
              defaultChecked={subject.optional}
              className="size-4 accent-primary"
            />
            {t("fields.optional")}
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              name="retired"
              defaultChecked={subject.retired}
              className="size-4 accent-primary"
            />
            {t("fields.retired")}
          </label>
        </>
      )}
    </ActionDialog>
  );
}

/** Add the board's unverified default subjects (FR-MRK-027). Never overwrites. */
function DefaultsCard({ yearId, open }: { yearId: string; open: boolean }) {
  const t = useTranslations("subjects.defaults");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const [board, setBoard] = useState("");
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<SubjectDefaults | null>(null);
  const [error, setError] = useState<unknown>(undefined);

  async function run() {
    setPending(true);
    setError(undefined);
    setResult(null);
    try {
      const out = await addDefaults(api, yearId, board ? { board: board as Board } : {});
      setResult(out);
      await queryClient.invalidateQueries({ queryKey: SUBJECT_KEYS.all });
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  return (
    // Done once a year: in the way only while a class still has no subjects.
    <FoldCard title={t("title")} description={t("description")} defaultOpen={open}>
      <div className="flex flex-wrap items-end gap-3">
        <SelectField
          label={t("board")}
          value={board}
          onChange={(event) => setBoard(event.target.value)}
          options={[
            { value: "", label: t("schoolBoard") },
            ...BOARDS.map((b) => ({ value: b, label: t(`boards.${b}`) })),
          ]}
        />
        <Button
          variant="secondary"
          disabled={pending}
          aria-disabled={pending || undefined}
          onClick={() => void run()}
        >
          {t("add")}
        </Button>
      </div>
      <p className="mt-3 text-sm text-ink-muted">{t("unverified")}</p>
      {result ? (
        <Alert tone={result.added > 0 ? "success" : "info"} live className="mt-3">
          {t("result", { added: result.added, classes: result.classes })}
          {result.skipped_no_board > 0
            ? ` ${t("skipped", { count: result.skipped_no_board })}`
            : null}
        </Alert>
      ) : null}
      <ApiErrorAlert error={error} namespace="subjects" className="mt-3" />
    </FoldCard>
  );
}

function ClassCard({
  klass,
  manage,
  open,
}: {
  klass: ClassSubjects;
  manage: boolean;
  open: boolean;
}) {
  const t = useTranslations("subjects");
  const tl = useTranslations("subjects.language");
  const toCheck = klass.subjects.filter((s) => s.source === "default" && !s.retired).length;
  return (
    <FoldCard
      title={klass.label}
      defaultOpen={open}
      description={[
        t("countOf", { count: klass.subjects.filter((s) => !s.retired).length }),
        ...(toCheck > 0 ? [t("toCheck", { count: toCheck })] : []),
        ...(klass.board ? [t("boardOf", { board: t(`defaults.boards.${klass.board}`) })] : []),
      ].join(" · ")}
    >
      {klass.subjects.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("noSubjects")}</p>
      ) : (
        <TableScroll label={t("tableLabel", { class: klass.label })}>
          <Table density="compact">
            <THead>
              <Tr>
                <Th>{t("fields.code")}</Th>
                <Th>{t("fields.name")}</Th>
                <Th numeric>{t("fields.maxMarks")}</Th>
                <Th>{t("fields.language")}</Th>
                <Th>{t("columns.state")}</Th>
                {manage ? <Th>{t("columns.actions")}</Th> : null}
              </Tr>
            </THead>
            <TBody>
              {klass.subjects.map((s) => (
                <Tr key={s.id}>
                  <Td>
                    <span className="font-mono">{s.code}</span>
                  </Td>
                  <Td>{s.name}</Td>
                  <Td numeric>{Number(s.max_marks)}</Td>
                  <Td>{s.language_group ? tl(s.language_group) : "—"}</Td>
                  <Td>
                    <span className="flex flex-wrap gap-1">
                      {s.retired ? <Badge tone="neutral">{t("state.retired")}</Badge> : null}
                      {s.optional ? <Badge tone="info">{t("state.optional")}</Badge> : null}
                      {s.in_use ? <Badge tone="success">{t("state.inUse")}</Badge> : null}
                      {s.source === "default" ? (
                        <Badge tone="warning">{t("state.default")}</Badge>
                      ) : null}
                    </span>
                  </Td>
                  {manage ? (
                    <Td>
                      <EditSubjectDialog subject={s} />
                    </Td>
                  ) : null}
                </Tr>
              ))}
            </TBody>
          </Table>
        </TableScroll>
      )}
    </FoldCard>
  );
}

/** One free-text subject: choose the catalogue subject, preview, confirm (FR-MRK-036, 037). */
function MappingRow({
  item,
  yearId,
  catalogue,
  onDone,
}: {
  item: FreeTextSubject;
  yearId: string;
  catalogue: SubjectCatalogue | undefined;
  /** The papers now carry a catalogue subject: this row leaves the list, the card says so. */
  onDone: (count: number) => void;
}) {
  const t = useTranslations("subjects.mapping");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const [target, setTarget] = useState(item.suggestion?.id ?? "");
  const [preview, setPreview] = useState<MappingPreview | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const subjects =
    catalogue?.classes
      .find((c) => c.class_id === item.class_id)
      ?.subjects.filter((s) => !s.retired) ?? [];
  const body = { class_id: item.class_id, subject_text: item.subject_text, subject_id: target };

  async function runPreview() {
    setPending(true);
    setError(undefined);
    setPreview(null);
    try {
      setPreview(await previewMapping(api, yearId, body));
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  async function confirm() {
    if (!preview) return;
    setPending(true);
    setError(undefined);
    try {
      const out = await applyMapping(
        api,
        yearId,
        { ...body, expected_papers: preview.papers },
        newIdempotencyKey(),
      );
      onDone(out.mapped);
      // The mapped papers now carry a catalogue subject: the marks grid, the exam list and the
      // report card results read them, so they refetch too.
      await Promise.all(
        [SUBJECT_KEYS.all, INSIGHT_KEYS.exams, INSIGHT_KEYS.marksAll, RC_KEYS.all].map((queryKey) =>
          queryClient.invalidateQueries({ queryKey }),
        ),
      );
    } catch (failure) {
      setError(failure);
      setPreview(null);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-3 rounded-xl border border-border p-4">
      <p className="text-sm text-ink">
        {t("item", {
          text: item.subject_text,
          class: item.class_label,
          papers: item.papers,
          exams: item.exams,
        })}
      </p>
      {subjects.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("noCatalogue")}</p>
      ) : (
        <div className="flex flex-wrap items-end gap-3">
          <SelectField
            label={t("target", { text: item.subject_text })}
            value={target}
            placeholder={t("chooseSubject")}
            onChange={(event) => {
              setTarget(event.target.value);
              setPreview(null);
            }}
            options={subjects.map((s) => ({ value: s.id, label: `${s.name} (${s.code})` }))}
          />
          <Button
            variant="secondary"
            disabled={!target || pending}
            aria-disabled={!target || pending || undefined}
            onClick={() => void runPreview()}
          >
            {t("preview")}
          </Button>
        </div>
      )}
      {preview ? (
        <div className="space-y-2">
          <Alert tone={preview.conflicts > 0 ? "warning" : "info"} live>
            {t("previewText", {
              papers: preview.papers,
              exams: preview.exams,
              locked: preview.locked_exams,
              subject: preview.subject.name,
            })}
            {preview.conflicts > 0 ? ` ${t("conflicts", { count: preview.conflicts })}` : null}
          </Alert>
          <Button
            disabled={pending || preview.conflicts > 0 || preview.papers === 0}
            aria-disabled={pending || preview.conflicts > 0 || preview.papers === 0 || undefined}
            onClick={() => void confirm()}
          >
            {t("confirm", { count: preview.papers })}
          </Button>
        </div>
      ) : null}
      <ApiErrorAlert error={error} namespace="subjects" />
    </div>
  );
}

function MappingCard({
  yearId,
  catalogue,
}: {
  yearId: string;
  catalogue: SubjectCatalogue | undefined;
}) {
  const t = useTranslations("subjects.mapping");
  const mapping = useMapping(yearId, true);
  const [done, setDone] = useState<{ count: number; text: string } | null>(null);
  return (
    <Card title={t("title")} description={t("description")}>
      {done ? (
        <Alert tone="success" live className="mb-3">
          {t("done", done)}
        </Alert>
      ) : null}
      <LoadGate data={mapping}>
        {(value) =>
          value.items.length === 0 ? (
            <p className="text-sm text-ink-muted">{t("none")}</p>
          ) : (
            <div className="space-y-3">
              {value.items.map((item) => (
                <MappingRow
                  key={`${item.class_id}:${item.subject_text}`}
                  item={item}
                  yearId={yearId}
                  catalogue={catalogue}
                  onDone={(count) => setDone({ count, text: item.subject_text })}
                />
              ))}
              {value.truncated ? <p className="text-sm text-ink-muted">{t("truncated")}</p> : null}
            </div>
          )
        }
      </LoadGate>
    </Card>
  );
}

/**
 * Subjects (FT-02; FR-MRK-026..029, 036, 037, 040): each class's subjects for a year, the
 * board defaults, adding and editing subjects, and mapping old free-text subjects of marks.
 */
export function SubjectsScreen() {
  const t = useTranslations("subjects");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const manage = can(SUBJECT_PERM.manage);
  const map = can(SUBJECT_PERM.map);
  const { years } = useStructureLists();
  const yearList = years.status === "ready" ? years.data : [];
  const [yearChoice, setYearChoice] = useState<string | null>(null);
  const yearId = yearChoice ?? yearList.find((y) => y.is_current)?.id ?? yearList[0]?.id ?? null;
  const catalogue = useCatalogue(yearId);
  const data = catalogue.status === "ready" ? catalogue.data : undefined;
  const noYear = years.status === "ready" && yearId === null;

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[
          { label: tn("home"), href: "/" },
          { label: tn("structure"), href: "/settings/structure" },
          { label: t("title") },
        ]}
        actions={
          <span className="flex flex-wrap gap-2">
            {can(SUBJECT_PERM.allocate) ? (
              <ButtonLink href="/settings/structure/subject-teachers" variant="secondary">
                {tn("subjectTeachers")}
              </ButtonLink>
            ) : null}
            {manage && data && yearId ? (
              <AddSubjectDialog yearId={yearId} classes={data.classes} />
            ) : null}
          </span>
        }
      />
      <SelectField
        name="year"
        label={t("year")}
        className="max-w-xs"
        value={yearId ?? ""}
        onChange={(event) => setYearChoice(event.target.value)}
        options={yearList.map((y) => ({ value: y.id, label: y.label }))}
      />
      {manage && yearId && data ? (
        <DefaultsCard yearId={yearId} open={data.classes.some((c) => c.subjects.length === 0)} />
      ) : null}
      {meLoaded && !manage ? <Alert tone="info">{t("readOnlyNote")}</Alert> : null}
      {noYear ? (
        <NoYearNote />
      ) : (
        <LoadGate data={catalogue}>
          {(value) =>
            value.classes.length === 0 ? (
              <EmptyState icon="layers" title={t("noClassesTitle")} body={t("noClassesBody")} />
            ) : (
              <div className="space-y-2">
                {value.classes.map((klass) => (
                  <ClassCard
                    key={klass.class_id}
                    klass={klass}
                    manage={manage}
                    open={value.classes.length <= 2}
                  />
                ))}
              </div>
            )
          }
        </LoadGate>
      )}
      {map && yearId ? <MappingCard key={yearId} yearId={yearId} catalogue={data} /> : null}
    </div>
  );
}
