"use client";

import { useTranslations } from "next-intl";
import { useRef, useState } from "react";
import { FileField } from "@/components/form/FileField";
import { NumberField } from "@/components/form/NumberField";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";

import { PageHeader } from "@/components/ui/PageHeader";
import { Select, SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Toggle } from "@/components/ui/Toggle";
import { NoYearNote } from "@/features/academic-structure/NoYearNote";
import { useStructureLists } from "@/features/academic-structure/data";
import { extensionOf, uploadDocument, UploadError, useUploadKeys } from "@/features/imports/upload";
import { LoadGate } from "@/features/insights/parts";
import { existingDocumentId } from "@/lib/api-errors";
import { useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import {
  RC_KEYS,
  RC_PERM,
  saveCardSettings,
  setClassScheme,
  setExamAssessment,
  useCardSettings,
  useClassSchemes,
  useSchemes,
  useYearExams,
  weightProblem,
  weightsFor,
  type AssessmentScheme,
  type CardSettings,
  type ClassScheme,
  type Exam,
} from "./data";

/** The API's own limit (`report_cards.logo_max_bytes`), said before the upload. */
const LOGO_BYTES = 256 * 1024;

/**
 * FT-03 assessment scheme settings (FR-MRK-041..FR-MRK-043, FR-MRK-048) and the FT-04
 * report-card settings (FR-RC-004, FR-RC-005): each class's scheme and weights (only within the
 * scheme's bounds, together 100), what each exam counts for, and the rank and logo settings.
 * Scheme files are unverified starting points (D3): the screen says so.
 */
export function SchemesScreen() {
  const t = useTranslations("reportCards.schemes");
  const can = useStaffCan();
  const manage = can(RC_PERM.examManage);
  const { years } = useStructureLists();
  const yearList = years.status === "ready" ? years.data : [];
  const yearId = yearList.find((y) => y.is_current)?.id ?? yearList[0]?.id ?? null;
  const schemes = useSchemes(manage || can([RC_PERM.read, RC_PERM.approve]));
  const classes = useClassSchemes(manage ? yearId : null);
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <ButtonLink href="/report-cards" variant="secondary">
            {t("back")}
          </ButtonLink>
        }
      />
      <Alert tone="warning" title={t("unverifiedTitle")}>
        {t("unverifiedBody")}
      </Alert>
      {manage && years.status === "ready" && yearId === null ? (
        <NoYearNote />
      ) : manage ? (
        <LoadGate data={schemes}>
          {(catalog) => (
            <LoadGate data={classes}>
              {(data) =>
                data.classes.length === 0 ? (
                  <EmptyState icon="users" title={t("emptyTitle")} body={t("emptyBody")} />
                ) : (
                  <>
                    <Card title={t("classesTitle")} description={t("classesBody")}>
                      <ul className="space-y-6">
                        {data.classes.map((c) => (
                          <ClassRow
                            key={`${c.class_id}-${c.version}`}
                            yearId={data.academic_year_id}
                            row={c}
                            schemes={catalog.schemes}
                          />
                        ))}
                      </ul>
                    </Card>
                    <ExamTypes yearId={data.academic_year_id} schemes={catalog.schemes} />
                  </>
                )
              }
            </LoadGate>
          )}
        </LoadGate>
      ) : (
        <Alert tone="info" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      )}
      {can(RC_PERM.approve) ? <SettingsCard /> : null}
    </div>
  );
}

function ClassRow({
  yearId,
  row,
  schemes,
}: {
  yearId: string;
  row: ClassScheme;
  schemes: readonly AssessmentScheme[];
}) {
  const t = useTranslations("reportCards.schemes");
  const api = useBffClient("staff");
  const offered = schemes.filter((s) => row.suggested.includes(s.key));
  const [key, setKey] = useState(row.scheme_key ?? "");
  const scheme = offered.find((s) => s.key === key) ?? null;
  const [weights, setWeights] = useState<Record<string, number>>(() =>
    scheme ? weightsFor(scheme, row.weights) : {},
  );
  const problem = scheme ? weightProblem(scheme, weights) : null;
  const save = useApiMutation(
    () => setClassScheme(api, yearId, row.class_id, { scheme_key: key, weights }, row.version),
    { invalidate: [RC_KEYS.all] },
  );
  return (
    <li className="space-y-3 border-b border-line pb-6 last:border-b-0 last:pb-0">
      <div className="flex flex-wrap items-end gap-4">
        <h3 className="min-w-32 text-base font-semibold">{row.label}</h3>
        <div className="w-full max-w-sm">
          <SelectField
            label={t("schemeFor", { label: row.label })}
            value={key}
            placeholder={t("chooseScheme")}
            onChange={(event) => {
              const next = offered.find((s) => s.key === event.target.value) ?? null;
              setKey(event.target.value);
              setWeights(next ? weightsFor(next, {}) : {});
            }}
            options={offered.map((s) => ({ value: s.key, label: s.name }))}
          />
        </div>
        {row.scheme_key ? <Badge>{t("inUse")}</Badge> : null}
      </div>
      {offered.length === 0 ? <p className="text-sm text-ink-muted">{t("noneForClass")}</p> : null}
      {scheme ? (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-4">
            {scheme.components.map((c) => (
              <div key={c.key} className="w-40">
                <NumberField
                  label={c.name}
                  hint={t("bounds", { min: c.min_weight, max: c.max_weight })}
                  unit="%"
                  min={c.min_weight}
                  max={c.max_weight}
                  value={String(weights[c.key] ?? "")}
                  disabled={c.min_weight === c.max_weight}
                  onValueChange={(value) =>
                    setWeights((w) => ({ ...w, [c.key]: Number.parseInt(value || "0", 10) || 0 }))
                  }
                />
              </div>
            ))}
          </div>
          {problem ? <p className="text-sm text-danger">{t(`problems.${problem}`)}</p> : null}
          <p className="text-sm text-ink-muted">
            {t("grades", {
              grades: scheme.grades.map((g) => `${g.grade} ${g.min}-${g.max}`).join(", "),
            })}
          </p>
          <ApiErrorAlert error={save.error} />
          <Button
            onClick={() => save.mutate(undefined)}
            disabled={problem !== null || save.isPending}
            loading={save.isPending}
          >
            {t("save", { label: row.label })}
          </Button>
        </div>
      ) : null}
    </li>
  );
}

function ExamTypes({ yearId, schemes }: { yearId: string; schemes: readonly AssessmentScheme[] }) {
  const t = useTranslations("reportCards.schemes.exams");
  const exams = useYearExams(yearId, true);
  return (
    <Card title={t("title")} description={t("body")}>
      <LoadGate data={exams}>
        {(list) =>
          list.length === 0 ? (
            <p className="text-sm text-ink-muted">{t("none")}</p>
          ) : (
            <TableScroll label={t("title")}>
              <Table>
                <THead>
                  <Tr>
                    <Th>{t("exam")}</Th>
                    <Th>{t("type")}</Th>
                    <Th>{t("term")}</Th>
                  </Tr>
                </THead>
                <TBody>
                  {list.map((exam) => (
                    <ExamTypeRow key={`${exam.id}-${exam.version}`} exam={exam} schemes={schemes} />
                  ))}
                </TBody>
              </Table>
            </TableScroll>
          )
        }
      </LoadGate>
    </Card>
  );
}

function ExamTypeRow({ exam, schemes }: { exam: Exam; schemes: readonly AssessmentScheme[] }) {
  const t = useTranslations("reportCards.schemes.exams");
  const api = useBffClient("staff");
  const current = exam.scheme_key && exam.exam_type ? `${exam.scheme_key}:${exam.exam_type}` : "";
  const save = useApiMutation(
    (value: string) => {
      const [scheme, type] = value === "" ? [null, null] : value.split(":");
      return setExamAssessment(api, exam, scheme ?? null, type ?? null);
    },
    { invalidate: [RC_KEYS.all] },
  );
  const options = [
    { value: "", label: t("notCounted") },
    ...schemes.flatMap((s) =>
      s.exam_types.map((e) => ({ value: `${s.key}:${e.key}`, label: `${s.name}: ${e.name}` })),
    ),
  ];
  return (
    <Tr>
      <Td>
        <span className="block">{exam.name}</span>
        {exam.locked ? <span className="text-xs text-ink-muted">{t("locked")}</span> : null}
      </Td>
      <Td>
        <div className="min-w-64">
          <Select
            aria-label={t("typeFor", { name: exam.name })}
            value={current}
            disabled={exam.locked || save.isPending}
            onChange={(event) => save.mutate(event.target.value)}
            options={options}
          />
          <ApiErrorAlert error={save.error} />
        </div>
      </Td>
      <Td>{exam.term ?? "—"}</Td>
    </Tr>
  );
}

function SettingsCard() {
  const can = useStaffCan();
  const settings = useCardSettings(can(RC_PERM.approve));
  return (
    <LoadGate data={settings}>{(data) => <SettingsForm key={data.version} data={data} />}</LoadGate>
  );
}

function SettingsForm({ data }: { data: CardSettings }) {
  const t = useTranslations("reportCards.settings");
  const api = useBffClient("staff");
  const [rank, setRank] = useState(data.print_rank);
  const [file, setFile] = useState<File | null>(null);
  const [remove, setRemove] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const uploadKeys = useUploadKeys();
  const formRef = useRef<HTMLFormElement>(null);
  const check = (chosen: File | undefined): string | null =>
    !chosen
      ? null
      : !["png", "jpg", "jpeg"].includes(extensionOf(chosen.name))
        ? t("logoType")
        : chosen.size > LOGO_BYTES
          ? t("logoSize")
          : null;
  /** The picture goes to Documents (purpose "other"); the same picture again is used as it is. */
  async function logoId(): Promise<string | null> {
    if (!file) return remove ? null : (data.logo_document_id ?? null);
    try {
      const id = await uploadDocument(api, file, "other", { keys: uploadKeys.keys({ file }) });
      uploadKeys.succeeded();
      return id;
    } catch (failure) {
      const existing = existingDocumentId(failure);
      if (existing) return existing;
      uploadKeys.failed(failure);
      throw failure;
    }
  }
  const save = useApiMutation(
    async () =>
      saveCardSettings(api, { print_rank: rank, logo_document_id: await logoId() }, data.version),
    { invalidate: [RC_KEYS.settings] },
  );
  const dirty = rank !== data.print_rank || file !== null || remove;
  return (
    <Card title={t("title")} description={t("body")}>
      <form
        ref={formRef}
        noValidate
        className="max-w-xl space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          const wrong = check(file ?? undefined);
          setProblem(wrong);
          if (!wrong && !save.isPending) save.mutate(undefined);
        }}
      >
        <Toggle
          label={t("rank")}
          description={t("rankHint")}
          checked={rank}
          onCheckedChange={setRank}
        />
        {data.logo_document_id ? (
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <p className="text-ink">{remove ? t("logoGoes") : t("logoSet")}</p>
            <Button variant="ghost" size="sm" onClick={() => setRemove(!remove)}>
              {remove ? t("logoKeep") : t("logoRemove")}
            </Button>
          </div>
        ) : null}
        <FileField
          name="logo"
          label={data.logo_document_id ? t("logoReplace") : t("logo")}
          hint={t("logoHint")}
          title={t("logoDrop")}
          accept=".png,.jpg,.jpeg,image/png,image/jpeg"
          disabled={save.isPending}
          check={([chosen]) => check(chosen)}
          error={problem ?? undefined}
          onFiles={([chosen]) => {
            setFile(chosen ?? null);
            setProblem(null);
            if (chosen) setRemove(false);
          }}
        />
        {save.error instanceof UploadError ? (
          <Alert tone="danger" live>
            {t("logoUpload")}
          </Alert>
        ) : (
          <ApiErrorAlert error={save.error} />
        )}
        <Button type="submit" disabled={!dirty || save.isPending} loading={save.isPending}>
          {t("save")}
        </Button>
      </form>
    </Card>
  );
}
