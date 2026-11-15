"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";

/**
 * Subject catalogue, subject teachers and the free-text subject mapping (FT-02; ADR-0060;
 * FR-MRK-026..FR-MRK-040) through the BFF. The catalogue reads need `student.read_basic`;
 * changes need `tenant.structure.manage`; allocations `subject.allocate`; the mapping
 * `exam.manage`. These values only decide what the screens offer; the API checks every call.
 */

type S = components["schemas"];
export type SubjectCatalogue = S["SubjectCatalogueOut"];
export type ClassSubjects = S["ClassSubjectsOut"];
export type Subject = S["SubjectOut"];
export type SubjectCreate = S["SubjectCreate"];
export type SubjectUpdate = S["SubjectUpdate"];
export type SubjectDefaults = S["SubjectDefaultsOut"];
export type LanguageGroup = NonNullable<Subject["language_group"]>;
export type Board = NonNullable<ClassSubjects["board"]>;
export type SectionAllocations = S["SectionAllocationsOut"];
export type Allocation = S["AllocationOut"];
export type Teachers = S["TeachersOut"];
export type SubjectMapping = S["SubjectMappingOut"];
export type FreeTextSubject = S["FreeTextSubjectOut"];
export type MappingPreview = S["SubjectMappingPreviewOut"];
export type MappingResult = S["SubjectMappingResultOut"];

export const SUBJECT_PERM = {
  manage: "tenant.structure.manage",
  allocate: "subject.allocate",
  map: "exam.manage",
} as const;

export const LANGUAGE_GROUPS: readonly LanguageGroup[] = [
  "first_language",
  "second_language",
  "third_language",
];
export const BOARDS: readonly Board[] = ["BSEAP", "CBSE", "CISCE"];

export const SUBJECT_KEYS = {
  all: ["staff", "subjects"] as const,
  catalogue: (yearId: string) => ["staff", "subjects", "catalogue", yearId] as const,
  teachers: ["staff", "subjects", "teachers"] as const,
  section: (sectionId: string) => ["staff", "subjects", "section", sectionId] as const,
  mapping: (yearId: string) => ["staff", "subjects", "mapping", yearId] as const,
};

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

export function useCatalogue(yearId: string | null): Loadable<SubjectCatalogue> {
  const api = useBffClient("staff");
  return useApiQuery(
    SUBJECT_KEYS.catalogue(yearId ?? ""),
    () =>
      unwrap(
        api.GET("/api/v1/academic-years/{year_id}/subjects", {
          params: { path: { year_id: yearId ?? "" } },
        }),
      ),
    { enabled: yearId !== null },
  );
}

export function useTeachers(enabled: boolean): Loadable<Teachers> {
  const api = useBffClient("staff");
  return useApiQuery(
    SUBJECT_KEYS.teachers,
    () => unwrap(api.GET("/api/v1/subject-allocations/teachers")),
    { enabled },
  );
}

export function useSectionAllocations(sectionId: string): Loadable<SectionAllocations> {
  const api = useBffClient("staff");
  return useApiQuery(
    SUBJECT_KEYS.section(sectionId),
    () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/subject-allocations", {
          params: { path: { section_id: sectionId } },
        }),
      ),
    { enabled: sectionId !== "" },
  );
}

export function useMapping(yearId: string | null, enabled: boolean): Loadable<SubjectMapping> {
  const api = useBffClient("staff");
  return useApiQuery(
    SUBJECT_KEYS.mapping(yearId ?? ""),
    () =>
      unwrap(
        api.GET("/api/v1/academic-years/{year_id}/subject-mapping", {
          params: { path: { year_id: yearId ?? "" } },
        }),
      ),
    { enabled: enabled && yearId !== null },
  );
}

export function addSubject(
  api: ApiClient,
  yearId: string,
  body: SubjectCreate,
  idempotencyKey: string,
): Promise<Subject> {
  return unwrap(
    api.POST("/api/v1/academic-years/{year_id}/subjects", {
      params: { path: { year_id: yearId } },
      headers: { "Idempotency-Key": idempotencyKey },
      body,
    }),
  );
}

export function addDefaults(
  api: ApiClient,
  yearId: string,
  body: S["SubjectDefaultsIn"],
): Promise<SubjectDefaults> {
  return unwrap(
    api.POST("/api/v1/academic-years/{year_id}/subjects/defaults", {
      params: { path: { year_id: yearId } },
      body,
    }),
  );
}

export function updateSubject(
  api: ApiClient,
  subject: Pick<Subject, "id" | "version">,
  body: SubjectUpdate,
): Promise<Subject> {
  return unwrap(
    api.PATCH("/api/v1/subjects/{subject_id}", {
      params: { path: { subject_id: subject.id } },
      headers: { "If-Match": ifMatch(subject.version) },
      body,
    }),
  );
}

export function saveAllocations(
  api: ApiClient,
  sectionId: string,
  allocations: S["app__academics__subject_schemas__AllocationIn"][],
): Promise<SectionAllocations> {
  return unwrap(
    api.PUT("/api/v1/sections/{section_id}/subject-allocations", {
      params: { path: { section_id: sectionId } },
      body: { allocations },
    }),
  );
}

export function previewMapping(
  api: ApiClient,
  yearId: string,
  body: S["SubjectMappingIn"],
): Promise<MappingPreview> {
  return unwrap(
    api.POST("/api/v1/academic-years/{year_id}/subject-mapping/preview", {
      params: { path: { year_id: yearId } },
      body,
    }),
  );
}

export function applyMapping(
  api: ApiClient,
  yearId: string,
  body: S["SubjectMappingConfirm"],
  idempotencyKey: string,
): Promise<MappingResult> {
  return unwrap(
    api.POST("/api/v1/academic-years/{year_id}/subject-mapping", {
      params: { path: { year_id: yearId } },
      headers: { "Idempotency-Key": idempotencyKey },
      body,
    }),
  );
}

/** Teacher ids allocated to each subject of a section. */
export function teachersBySubject(
  allocations: readonly Pick<Allocation, "subject_id" | "membership_id">[],
): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const a of allocations) {
    out.set(a.subject_id, [...(out.get(a.subject_id) ?? []), a.membership_id]);
  }
  return out;
}
