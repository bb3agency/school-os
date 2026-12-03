"use client";

import type { AcademicYear, SchoolClass, Section } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState, type FormEvent } from "react";
import * as z from "@/lib/zod";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { FilterToolbar } from "@/components/form/FilterToolbar";
import { Avatar } from "@/components/ui/Avatar";
import { Pill } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import type { FilterChip } from "@/components/ui/FilterChips";
import { Icon } from "@/components/ui/Icon";
import { TextField } from "@/components/ui/Input";
import { Menu, type MenuEntry } from "@/components/ui/Menu";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField, type SelectOption } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { classLabel as classDisplay } from "@/lib/school-class";
import { Link } from "@/i18n/navigation";
import { formValues } from "@/lib/forms";
import { listAll, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { type Loadable } from "@/lib/loadable";
import { useUrlFilters } from "@/lib/use-url-filters";
import { UUID_PATTERN } from "@/lib/validation";
import { containsFullAadhaar } from "./aadhaar";
import { GuardedTextField } from "./fields";
import { PERM, useStaffPermissions, type Permissions } from "./me";
import { useCursorStack } from "./paging";
import { StudentStatusBadge, useAttributeIndex, useAttributes } from "./parts";
import {
  STUDENT_STATUSES,
  isStudentStatus,
  type StudentStatus,
  type StudentSummary,
} from "./types";

export const PAGE_SIZE = 50;
const SEARCH_FIELD_ID = "student-search";

export interface StudentFilters {
  q?: string | undefined;
  classId?: string | undefined;
  sectionId?: string | undefined;
  status?: string | undefined;
  /** Another academic year's class lists (the current year when unset). */
  yearId?: string | undefined;
  /** Exact APAAR ID as typed (FR-STU-016); sent only when it is 12 digits. */
  apaar?: string | undefined;
  /** Exact UDISE+ PEN as typed (FR-STU-019); sent only when it is 11 digits. */
  pen?: string | undefined;
}

interface CleanFilters {
  query?: string;
  class_id?: string;
  section_id?: string;
  status?: StudentStatus;
  academic_year_id?: string;
  apaar_id?: string;
  udise_pen?: string;
}

const filtersSchema = z.object({
  q: z.string().optional(),
  class_id: z.string().optional(),
  section_id: z.string().optional(),
  status: z.string().optional(),
  academic_year_id: z.string().optional(),
  apaar_id: z.string().optional(),
  udise_pen: z.string().optional(),
});

/** FR-STU-017: the 11 digits of a typed PEN (spaces and hyphens removed), or null. */
export function penDigits(text: string): string | null {
  const value = text.trim().replace(/[ -]/g, "");
  return /^\d{11}$/.test(value) ? value : null;
}

/** FR-STU-015/016: 12 digits, optionally grouped 4-4-4 by a space or hyphen (as the API). */
const DIGITS12 = /^\d{4}[ -]?\d{4}[ -]?\d{4}$/;

/** The 12 digits of a typed APAAR ID, or null when it is not one. */
export function apaarDigits(text: string): string | null {
  const value = text.trim();
  return DIGITS12.test(value) ? value.replace(/[ -]/g, "") : null;
}

/** Search form values → filters (the zod schema only shapes them; cleanFilters checks them). */
export function filtersFromForm(form: HTMLFormElement): StudentFilters {
  const parsed = filtersSchema.parse(formValues(form));
  return {
    q: parsed.q?.trim() || undefined,
    classId: parsed.class_id || undefined,
    sectionId: parsed.section_id || undefined,
    status: parsed.status || undefined,
    yearId: parsed.academic_year_id || undefined,
    apaar: parsed.apaar_id?.trim() || undefined,
    pen: parsed.udise_pen?.trim() || undefined,
  };
}

/** Filters → search body (ignores anything malformed rather than failing the page). */
export function cleanFilters(filters: StudentFilters): CleanFilters {
  const q = filters.q?.trim().slice(0, 200) ?? "";
  const apaar = filters.apaar ? apaarDigits(filters.apaar) : null;
  const pen = filters.pen ? penDigits(filters.pen) : null;
  return {
    ...(q ? { query: q } : {}),
    ...(apaar ? { apaar_id: apaar } : {}),
    ...(pen ? { udise_pen: pen } : {}),
    ...(filters.classId && UUID_PATTERN.test(filters.classId) ? { class_id: filters.classId } : {}),
    ...(filters.sectionId && UUID_PATTERN.test(filters.sectionId)
      ? { section_id: filters.sectionId }
      : {}),
    ...(filters.status && isStudentStatus(filters.status) ? { status: filters.status } : {}),
    ...(filters.yearId && UUID_PATTERN.test(filters.yearId)
      ? { academic_year_id: filters.yearId }
      : {}),
  };
}

interface StructureData {
  years: Loadable<readonly AcademicYear[]>;
  classes: Loadable<readonly SchoolClass[]>;
  sections: Loadable<readonly Section[]>;
}

/** Classes and sections for filters and forms (GET /academic-years, /classes, /sections). */
export function useSchoolStructure(): StructureData {
  const api = useBffClient("staff");
  // Every page (listAll): sections of all years pass one page of 200 in a large school.
  const query = (cursor: string | undefined) => ({ limit: 200, ...(cursor ? { cursor } : {}) });
  const years = useApiQuery(["staff", "academic-years"], () =>
    listAll((cursor) =>
      unwrap(api.GET("/api/v1/academic-years", { params: { query: query(cursor) } })),
    ),
  );
  const classes = useApiQuery(["staff", "classes"], () =>
    listAll((cursor) => unwrap(api.GET("/api/v1/classes", { params: { query: query(cursor) } }))),
  );
  const sections = useApiQuery(["staff", "sections"], () =>
    listAll((cursor) => unwrap(api.GET("/api/v1/sections", { params: { query: query(cursor) } }))),
  );
  return { years, classes, sections };
}

/**
 * "Class 9 · A" options for the current academic year (or `yearId`), optionally for one class.
 * Archived sections, and sections of archived classes, are never offered (FR-TEN-010: the API
 * refuses them with 409 `structure_archived`).
 */
export function useSectionOptions(
  structure: StructureData,
  classId?: string,
  yearId?: string,
): readonly SelectOption[] {
  const locale = useLocale();
  if (structure.sections.status !== "ready" || structure.classes.status !== "ready") return [];
  const year =
    yearId ??
    (structure.years.status === "ready"
      ? structure.years.data.find((row) => row.is_current)?.id
      : undefined);
  const classes = new Map(structure.classes.data.map((row) => [row.id, row] as const));
  return structure.sections.data
    .filter((section) => !year || section.academic_year_id === year)
    .filter((section) => !classId || section.class_id === classId)
    .filter((section) => {
      const parent = classes.get(section.class_id);
      return !section.archived_at && parent !== undefined && !parent.archived_at;
    })
    .map((section) => {
      const parent = classes.get(section.class_id);
      return {
        section,
        order: parent?.sort_order ?? 0,
        label: `${parent ? classDisplay(parent, locale) : ""} · ${section.name}`,
      };
    })
    .sort((a, b) => a.order - b.order || a.label.localeCompare(b.label))
    .map(({ section, label }) => ({ value: section.id, label }));
}

/**
 * The filters that may be in the page's address and in a saved view: ids and the status. The
 * search text, an APAAR ID and a PEN are about one child and stay in memory (SEC-008).
 */
const URL_KEYS = ["academic_year_id", "class_id", "section_id", "status"] as const;

function urlValues(filters: StudentFilters): Record<string, string> {
  const { academic_year_id, class_id, section_id, status } = cleanFilters({
    yearId: filters.yearId,
    classId: filters.classId,
    sectionId: filters.sectionId,
    status: filters.status,
  });
  return Object.fromEntries(
    Object.entries({ academic_year_id, class_id, section_id, status }).filter(
      (entry): entry is [string, string] => typeof entry[1] === "string",
    ),
  );
}

/** Anything in the address that is not an id or a status is left out. */
function fromUrl(values: Readonly<Record<string, string | undefined>>): StudentFilters {
  const clean = cleanFilters({
    yearId: values.academic_year_id,
    classId: values.class_id,
    sectionId: values.section_id,
    status: values.status,
  });
  return {
    yearId: clean.academic_year_id,
    classId: clean.class_id,
    sectionId: clean.section_id,
    status: clean.status,
  };
}

export interface StudentPage {
  data: readonly StudentSummary[];
  next_cursor: string | null;
}

export interface StudentListViewProps {
  filters: StudentFilters;
  results: Loadable<StudentPage> | null;
  structure: StructureData;
  permissions: Permissions;
  pageNumber: number;
  onNext?: (() => void) | undefined;
  onPrevious?: (() => void) | undefined;
  /** The search text looked like a full Aadhaar number: it was not sent. */
  aadhaarBlocked?: boolean;
  /** The APAAR ID was not 12 digits: it was not sent. */
  apaarInvalid?: boolean;
  /** The PEN was not 11 digits: it was not sent. */
  penInvalid?: boolean;
  /** New search (kept in memory only: names never go into the page URL or history). */
  onSearch: (filters: StudentFilters) => void;
  onClear: () => void;
}

/** US-302 / FR-STU-010: find students by name (EN/TE), admission number, class/section, parent. */
export function StudentListView({
  filters,
  results,
  structure,
  permissions,
  pageNumber,
  onNext,
  onPrevious,
  aadhaarBlocked = false,
  apaarInvalid = false,
  penInvalid = false,
  onSearch,
  onClear,
}: StudentListViewProps) {
  const t = useTranslations("students.list");
  const ts = useTranslations("students");
  const tc = useTranslations("common");
  const locale = useLocale();
  const [classId, setClassId] = useState(filters.classId ?? "");
  const [yearId, setYearId] = useState(filters.yearId ?? "");
  const attributes = useAttributes(results !== null);
  const index = useAttributeIndex(attributes);

  const classOptions: SelectOption[] =
    structure.classes.status === "ready"
      ? [...structure.classes.data]
          .sort((a, b) => a.sort_order - b.sort_order)
          .map((row) => ({ value: row.id, label: classDisplay(row, locale) }))
      : [];
  const sectionOptions = useSectionOptions(structure, classId || undefined, yearId || undefined);
  const yearOptions: SelectOption[] =
    structure.years.status === "ready"
      ? structure.years.data
          .filter((row) => !row.is_current)
          .map((row) => ({ value: row.id, label: row.label }))
      : [];

  const rows: Loadable<readonly StudentSummary[]> | null =
    results === null
      ? null
      : results.status === "ready"
        ? { status: "ready", data: results.data.data }
        : results;
  const hasFilters = Boolean(
    filters.q ||
    filters.classId ||
    filters.sectionId ||
    filters.status ||
    filters.yearId ||
    filters.apaar ||
    filters.pen,
  );

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSearch(filtersFromForm(event.currentTarget));
  }

  // Active filters as chips (docs/17 §4.3). They stay on this page only: the search text is
  // personal data and never goes into the URL (SEC-008).
  const classText = (id: string | undefined) =>
    classOptions.find((option) => option.value === id)?.label ?? id ?? "";
  const sectionText = (id: string | undefined) =>
    sectionOptions.find((option) => option.value === id)?.label ?? t("chipSectionChosen");
  const yearText = (id: string | undefined) =>
    yearOptions.find((option) => option.value === id)?.label ?? id ?? "";
  const chips: FilterChip[] =
    rows === null
      ? []
      : [
          ...(filters.q ? [{ id: "q", label: t("chipSearch"), value: filters.q }] : []),
          ...(filters.yearId
            ? [{ id: "yearId", label: t("filterYear"), value: yearText(filters.yearId) }]
            : []),
          ...(filters.classId
            ? [{ id: "classId", label: t("filterClass"), value: classText(filters.classId) }]
            : []),
          ...(filters.sectionId
            ? [
                {
                  id: "sectionId",
                  label: t("filterSection"),
                  value: sectionText(filters.sectionId),
                },
              ]
            : []),
          ...(filters.status && isStudentStatus(filters.status)
            ? [{ id: "status", label: t("filterStatus"), value: ts(`status.${filters.status}`) }]
            : []),
          ...(filters.apaar ? [{ id: "apaar", label: t("apaarLabel"), value: filters.apaar }] : []),
          ...(filters.pen ? [{ id: "pen", label: t("penLabel"), value: filters.pen }] : []),
        ];
  // The form keeps defaultValues; a new version remounts it with the filters that remain.
  const [formVersion, setFormVersion] = useState(0);
  const removeChip = (id: string) => {
    const next: StudentFilters = { ...filters, [id]: undefined };
    if (id === "classId" || id === "yearId") next.sectionId = undefined;
    if (id === "classId") setClassId("");
    if (id === "yearId") setYearId("");
    setFormVersion((value) => value + 1);
    onSearch(next);
  };
  const moreFiltersOpen = Boolean(filters.apaar || filters.pen || apaarInvalid || penInvalid);

  const columns: ColumnV2<StudentSummary>[] = [
    {
      key: "name",
      stack: "title",
      // The name is the row's one link and stretches over the whole row (DataTableV2 rows
      // are positioned): a click anywhere opens the profile; keyboard users Tab once per row.
      header: t("colName"),
      cell: (row) => {
        const found = matchedField(row, index.label);
        return (
          <div className="flex min-w-44 items-center gap-3">
            {row.display_name ? <Avatar name={row.display_name} size="sm" decorative /> : null}
            <div className="min-w-0">
              <Link
                href={`/students/${row.id}`}
                className="inline-block min-h-6 font-semibold break-anywhere text-primary underline-offset-4 after:absolute after:inset-0 hover:underline"
              >
                {row.display_name ?? t("unnamed")}
              </Link>
              {/* FR-FIT-004: which Lakshmi? The father and the village say it. */}
              {row.father_name || row.village ? (
                <p className="text-sm break-anywhere text-ink-muted">
                  {[row.father_name ? t("childOf", { father: row.father_name }) : null, row.village]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              ) : null}
              {found ? (
                <p className="text-xs text-ink-muted" data-print="hide">
                  {t("matchedOn", { field: found })}
                </p>
              ) : null}
            </div>
          </div>
        );
      },
    },
    {
      key: "admission",
      stack: "field",
      header: t("colAdmissionNo"),
      cell: (row) => (
        <span className="block max-w-56 font-mono text-sm break-all">
          <Value>{row.admission_no}</Value>
        </span>
      ),
    },
    {
      key: "class",
      stack: "field",
      header: t("colClassSection"),
      cell: (row) =>
        row.class_section ? (
          <span className="flex flex-wrap items-center gap-2">
            <Pill variant="tag">{row.class_section}</Pill>
            {row.roll_no ? (
              <span className="num text-sm text-ink-muted">
                {t("rollNo", { number: row.roll_no })}
              </span>
            ) : null}
          </span>
        ) : (
          <Value>{null}</Value>
        ),
    },
    {
      key: "status",
      stack: "field",
      header: t("colStatus"),
      cell: (row) => <StudentStatusBadge status={row.status} />,
    },
  ];

  const more: MenuEntry[] = [
    ...(permissions.has(PERM.importRun)
      ? [
          {
            kind: "link" as const,
            id: "import",
            label: t("import"),
            href: "/imports",
            icon: "upload" as const,
          },
        ]
      : []),
    { id: "print", label: t("print"), icon: "printer", onSelect: () => window.print() },
  ];

  const toolbar = (
    // The search stays in this page's memory: a student's or parent's name is personal data
    // and must never end up in the address bar, browser history or access logs.
    <FilterToolbar
      formKey={formVersion}
      label={t("searchTitle")}
      onSubmit={submit}
      search={
        <GuardedTextField
          id={SEARCH_FIELD_ID}
          name="q"
          type="search"
          label={t("searchLabel")}
          hint={t("searchHint")}
          defaultValue={filters.q ?? ""}
          maxLength={200}
          autoComplete="off"
          spellCheck={false}
          error={aadhaarBlocked ? ts("aadhaarNotAllowed") : undefined}
        />
      }
      filters={
        <>
          {yearOptions.length > 0 ? (
            <SelectField
              name="academic_year_id"
              label={t("filterYear")}
              placeholder={t("currentYear")}
              options={yearOptions}
              value={yearId}
              onChange={(event) => setYearId(event.currentTarget.value)}
            />
          ) : null}
          <SelectField
            name="class_id"
            label={t("filterClass")}
            placeholder={tc("all")}
            options={classOptions}
            value={classId}
            onChange={(event) => setClassId(event.currentTarget.value)}
          />
          <SelectField
            name="section_id"
            label={t("filterSection")}
            placeholder={tc("all")}
            options={sectionOptions}
            defaultValue={filters.sectionId ?? ""}
            key={`section-${yearId}-${classId}`}
          />
        </>
      }
      moreLabel={t("moreFilters")}
      moreOpen={moreFiltersOpen}
      more={
        <>
          <SegmentedControl
            name="status"
            legend={t("filterStatus")}
            legendVisible
            size="sm"
            defaultValue={filters.status ?? ""}
            options={[
              { value: "", label: tc("all") },
              ...STUDENT_STATUSES.map((value) => ({
                value,
                label: ts(`status.${value}`),
              })),
            ]}
          />
          {/*
            FR-STU-016 / ADR-0037: the one search field where 12 digits are expected, so
            no Aadhaar paste guard here; it matches only the typed APAAR ID, exactly.
          */}
          <div className="w-full sm:w-60">
            <TextField
              name="apaar_id"
              label={t("apaarLabel")}
              hint={t("apaarHint")}
              error={apaarInvalid ? t("apaarInvalid") : undefined}
              defaultValue={filters.apaar ?? ""}
              maxLength={14}
              inputMode="numeric"
              autoComplete="off"
              spellCheck={false}
            />
          </div>
          {/* FR-STU-019 / ADR-0039: exact UDISE+ PEN, 11 digits. */}
          <div className="w-full sm:w-52">
            <TextField
              name="udise_pen"
              label={t("penLabel")}
              hint={t("penHint")}
              error={penInvalid ? t("penInvalid") : undefined}
              defaultValue={filters.pen ?? ""}
              maxLength={15}
              inputMode="numeric"
              autoComplete="off"
              spellCheck={false}
            />
          </div>
        </>
      }
      actions={
        <>
          <Button type="submit">
            <Icon name="search" className="size-4" />
            {tc("search")}
          </Button>
          {hasFilters ? (
            <Button variant="ghost" onClick={onClear}>
              {t("clear")}
            </Button>
          ) : null}
        </>
      }
      activeCount={chips.filter((chip) => chip.id !== "q").length}
      views={{
        listId: "students",
        values: urlValues(filters),
        onApply: (values) => {
          const next = fromUrl(values);
          setClassId(next.classId ?? "");
          setYearId(next.yearId ?? "");
          setFormVersion((value) => value + 1);
          onSearch({ q: filters.q, ...next });
        },
      }}
    />
  );

  const pageRows = rows?.status === "ready" ? rows.data.length : 0;
  const from = (pageNumber - 1) * PAGE_SIZE + 1;

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: t("crumbHome"), href: "/" }, { label: t("title") }]}
        actions={
          <>
            {permissions.has(PERM.create) ? (
              <ButtonLink href="/students/new">
                <Icon name="plus" className="size-4" />
                {t("add")}
              </ButtonLink>
            ) : null}
            <Menu
              label={t("more")}
              variant="button"
              trigger={t("more")}
              entries={more}
              align="end"
            />
          </>
        }
      />
      <DataTableV2
        id="students"
        caption={t("resultsTitle")}
        captionHidden
        columns={columns}
        // Blocked (the search held a full Aadhaar number or a bad ID): nothing was sent.
        state={rows ?? { status: "ready", data: [] }}
        rowKey={(row) => row.id}
        toolbar={toolbar}
        chips={chips}
        onRemoveChip={removeChip}
        onClearFilters={onClear}
        emptyTitle={rows === null ? t("blockedTitle") : t("emptyTitle")}
        emptyBody={rows === null ? t("blockedBody") : t("emptyBody")}
        emptyAction={
          rows !== null && permissions.has(PERM.create) ? (
            <ButtonLink href="/students/new" variant="secondary" size="sm">
              <Icon name="plus" className="size-4" />
              {t("add")}
            </ButtonLink>
          ) : undefined
        }
        noResultsTitle={rows === null ? t("blockedTitle") : t("noMatchTitle")}
        footer={
          results?.status === "ready" && (pageNumber > 1 || onNext) ? (
            <Pagination
              from={pageRows === 0 ? 1 : from}
              to={pageRows === 0 ? 0 : from + pageRows - 1}
              hasPrevious={Boolean(onPrevious)}
              hasNext={Boolean(onNext)}
              onPrevious={() => onPrevious?.()}
              onNext={() => onNext?.()}
            />
          ) : undefined
        }
        stacked
      />
    </div>
  );
}

/** "Found by: Father's name" when the match was not on the name or admission number. */
function matchedField(row: StudentSummary, label: (key: string) => string): string | null {
  const field = row.match.field;
  if (!field || ["full_name", "admission_no", "apaar_id", "udise_pen"].includes(field)) {
    return null;
  }
  return label(field);
}

/**
 * POST /students/search with the filters held in memory, cursor paging (Next / Previous).
 * Names and admission numbers go in the JSON body, never in a URL: URLs end up in proxy and
 * load-balancer access logs (SEC-008).
 */
export function StudentsScreen() {
  const url = useUrlFilters(URL_KEYS);
  // The address changed from outside (Back, the menu's link to the plain list): start again.
  return <StudentsList key={url.version} urlFilters={url.values} onUrlFilters={url.set} />;
}

function StudentsList({
  urlFilters,
  onUrlFilters,
}: {
  urlFilters: Readonly<Record<string, string | undefined>>;
  onUrlFilters: (values: Record<string, string>) => void;
}) {
  const api = useBffClient("staff");
  const permissions = useStaffPermissions();
  const structure = useSchoolStructure();
  // Class, section, status and year are in the address (Back from a student keeps them); what is
  // typed about a person stays here.
  const [typed, setTyped] = useState<Pick<StudentFilters, "q" | "apaar" | "pen">>({});
  const filters: StudentFilters = { ...fromUrl(urlFilters), ...typed };
  // Clearing remounts the search form so every field starts empty again.
  const [formKey, setFormKey] = useState(0);
  const clean = cleanFilters(filters);
  const pages = useCursorStack();
  const cursor = pages.cursor;
  const aadhaarBlocked = Boolean(clean.query && containsFullAadhaar(clean.query));
  const apaarInvalid = Boolean(filters.apaar && !clean.apaar_id);
  const penInvalid = Boolean(filters.pen && !clean.udise_pen);
  const blocked = aadhaarBlocked || apaarInvalid || penInvalid;
  const body = {
    ...clean,
    limit: PAGE_SIZE,
    ...(cursor ? { cursor } : {}),
  };
  const results = useApiQuery(
    ["staff", "students", "search", body],
    () => unwrap(api.POST("/api/v1/students/search", { body })),
    { enabled: !blocked },
  );
  const next = results.status === "ready" ? results.data.next_cursor : null;
  // A parent at the counter: open Students and type. Not after Back from a student, whose filters
  // are still in the address, and not on a phone, where the keyboard would cover the list.
  const [openedPlain] = useState(() => Object.keys(urlFilters).length === 0);
  useEffect(() => {
    if (openedPlain && window.matchMedia?.("(pointer: fine)").matches) {
      document.getElementById(SEARCH_FIELD_ID)?.focus({ preventScroll: true });
    }
  }, [openedPlain]);
  const search = (value: StudentFilters) => {
    pages.reset();
    setTyped({ q: value.q, apaar: value.apaar, pen: value.pen });
    onUrlFilters(urlValues(value));
  };
  return (
    <StudentListView
      key={formKey}
      filters={filters}
      results={blocked ? null : results}
      structure={structure}
      permissions={permissions}
      pageNumber={pages.page}
      aadhaarBlocked={aadhaarBlocked}
      apaarInvalid={apaarInvalid}
      penInvalid={penInvalid}
      onNext={next ? () => pages.next(next) : undefined}
      onPrevious={pages.hasPrevious ? pages.previous : undefined}
      onSearch={search}
      onClear={() => {
        search({});
        setFormKey((value) => value + 1);
        // Keyboard users land back in the search box, not at the top of the page.
        requestAnimationFrame(() => document.getElementById(SEARCH_FIELD_ID)?.focus());
      }}
    />
  );
}
