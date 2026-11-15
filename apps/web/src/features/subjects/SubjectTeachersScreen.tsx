"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useMemo, useState, type FormEvent } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Select, SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { useStructureLists, useYearSections } from "@/features/academic-structure/data";
import { LoadGate } from "./LoadGate";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import {
  SUBJECT_KEYS,
  SUBJECT_PERM,
  saveAllocations,
  teachersBySubject,
  useSectionAllocations,
  useTeachers,
  type SectionAllocations,
  type Teachers,
} from "./data";

/**
 * One section's subjects with one teacher each (FR-MRK-030, FR-MRK-031). The screen assigns one
 * teacher per subject; other teachers already stored for a subject (shared teaching) are kept.
 */
function AllocationForm({ value, teachers }: { value: SectionAllocations; teachers: Teachers }) {
  const t = useTranslations("subjects.teachers");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const stored = useMemo(() => teachersBySubject(value.allocations), [value.allocations]);
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const names = new Map(teachers.teachers.map((m) => [m.membership_id, m.display_name]));
  for (const a of value.allocations) {
    if (a.display_name && !names.has(a.membership_id)) names.set(a.membership_id, a.display_name);
  }
  const active = value.subjects.filter((s) => !s.retired);
  const selected = (subjectId: string) => choice[subjectId] ?? stored.get(subjectId)?.[0] ?? "";
  const dirty = active.some((s) => selected(s.id) !== (stored.get(s.id)?.[0] ?? ""));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setSaved(false);
    setError(undefined);
    const pairs: { subject_id: string; membership_id: string }[] = [];
    for (const subject of value.subjects) {
      const kept = stored.get(subject.id) ?? [];
      if (subject.retired) {
        pairs.push(...kept.map((m) => ({ subject_id: subject.id, membership_id: m })));
        continue;
      }
      const main = selected(subject.id);
      if (main) pairs.push({ subject_id: subject.id, membership_id: main });
      // Shared teaching stored earlier stays as it was.
      for (const other of kept.slice(1)) {
        if (other !== main) pairs.push({ subject_id: subject.id, membership_id: other });
      }
    }
    try {
      await saveAllocations(api, value.section.id, pairs);
      setChoice({});
      setSaved(true);
      await queryClient.invalidateQueries({ queryKey: SUBJECT_KEYS.section(value.section.id) });
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  if (active.length === 0) {
    return (
      <EmptyState
        icon="layers"
        title={t("noSubjectsTitle")}
        body={t("noSubjectsBody")}
        action={
          <ButtonLink href="/settings/structure/subjects" variant="secondary">
            {t("toSubjects")}
          </ButtonLink>
        }
      />
    );
  }
  const options = [
    { value: "", label: t("nobody") },
    ...teachers.teachers.map((m) => ({ value: m.membership_id, label: m.display_name })),
  ];
  return (
    <form onSubmit={(event) => void save(event)} className="space-y-4" noValidate>
      <TableScroll label={t("tableLabel", { section: value.section.label })}>
        <Table density="compact">
          <THead>
            <Tr>
              <Th>{t("subject")}</Th>
              <Th>{t("teacher")}</Th>
            </Tr>
          </THead>
          <TBody>
            {active.map((subject) => {
              const others = (stored.get(subject.id) ?? []).slice(1);
              return (
                <Tr key={subject.id}>
                  <Td>
                    <span className="font-mono">{subject.code}</span> {subject.name}
                  </Td>
                  <Td>
                    <Select
                      aria-label={t("teacherFor", { subject: subject.name })}
                      value={selected(subject.id)}
                      onChange={(event) =>
                        setChoice({ ...choice, [subject.id]: event.target.value })
                      }
                      options={options}
                    />
                    {others.length > 0 ? (
                      <p className="mt-1 text-xs text-ink-muted">
                        {t("alsoTaughtBy", {
                          names: others.map((m) => names.get(m) ?? t("formerMember")).join(", "),
                        })}
                      </p>
                    ) : null}
                  </Td>
                </Tr>
              );
            })}
          </TBody>
        </Table>
      </TableScroll>
      {teachers.teachers.length === 0 ? <Alert tone="info">{t("noTeachers")}</Alert> : null}
      {saved ? (
        <Alert tone="success" live>
          {t("saved")}
        </Alert>
      ) : null}
      <ApiErrorAlert error={error} namespace="subjects" />
      <div className="flex flex-wrap gap-2">
        <Button
          type="submit"
          disabled={pending || !dirty}
          aria-disabled={pending || !dirty || undefined}
        >
          {t("save")}
        </Button>
        <Button
          variant="secondary"
          disabled={pending || !dirty}
          onClick={() => {
            setChoice({});
            setSaved(false);
          }}
        >
          {t("discard")}
        </Button>
      </div>
    </form>
  );
}

/**
 * Subject teachers (FT-02; ADR-0060; FR-MRK-030, 031, 040): for each section, which teacher
 * enters the marks of each subject. Not a timetable.
 */
export function SubjectTeachersScreen() {
  const t = useTranslations("subjects.teachers");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(SUBJECT_PERM.allocate);
  const { years, classes } = useStructureLists();
  const yearList = years.status === "ready" ? years.data : [];
  const [yearChoice, setYearChoice] = useState<string | null>(null);
  const yearId = yearChoice ?? yearList.find((y) => y.is_current)?.id ?? yearList[0]?.id ?? null;
  const sections = useYearSections(yearId);
  const [section, setSection] = useState("");
  const classList = classes.status === "ready" ? classes.data : [];
  const sectionOptions =
    sections.status === "ready"
      ? sections.data.map((s) => {
          const klass = classList.find((c) => c.id === s.class_id);
          return { value: s.id, label: `${klass?.display_en ?? ""} ${s.name}`.trim() };
        })
      : [];
  const teachers = useTeachers(allowed);
  const allocations = useSectionAllocations(allowed ? section : "");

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
          <ButtonLink href="/settings/structure/subjects" variant="secondary">
            {tn("subjects")}
          </ButtonLink>
        }
      />
      {meLoaded && !allowed ? (
        <Alert tone="info" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      ) : (
        <>
          <div className="flex flex-wrap items-end gap-4">
            <SelectField
              name="year"
              label={t("year")}
              value={yearId ?? ""}
              onChange={(event) => {
                setYearChoice(event.target.value);
                setSection("");
              }}
              options={yearList.map((y) => ({ value: y.id, label: y.label }))}
            />
            <SelectField
              name="section"
              label={t("section")}
              value={section}
              placeholder={t("chooseSection")}
              onChange={(event) => setSection(event.target.value)}
              options={sectionOptions}
            />
          </div>
          {!section ? (
            <EmptyState icon="users" title={t("pickTitle")} body={t("pickBody")} />
          ) : (
            <Card title={t("sectionTitle")} description={t("sectionDescription")}>
              <LoadGate data={teachers}>
                {(teacherList) => (
                  <LoadGate data={allocations}>
                    {(value) => (
                      <AllocationForm key={value.section.id} value={value} teachers={teacherList} />
                    )}
                  </LoadGate>
                )}
              </LoadGate>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
