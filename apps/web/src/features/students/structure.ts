"use client";

import type { AcademicYear, SchoolClass, Section } from "@schoolos/api-client";
import { useLocale } from "next-intl";
import type { SelectOption } from "@/components/ui/Select";
import { listAll, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";
import { classLabel as classDisplay } from "@/lib/school-class";

/**
 * The school's years, classes and sections, and the student ids typed into filters and forms.
 * Apart from the student list: fourteen screens use them, and each carried the whole list
 * (FR-SHW-062).
 */

export interface StructureData {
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
