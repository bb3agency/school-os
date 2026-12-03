"use client";

import type { AcademicYear, SchoolClass, Section } from "@schoolos/api-client";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useLocale } from "next-intl";
import { useMemo } from "react";
import { listAll, unwrap, useBffClient } from "@/lib/bff/query";
import { findingsQuery, type FindingFilters } from "./filters";
import type { AttributeDef, DqProfile, DqRule } from "./types";

/** Query-key roots; mutations invalidate by these prefixes. */
export const DQ_KEYS = {
  findings: ["staff", "dq", "findings"],
  finding: (id: string) => ["staff", "dq", "findings", "one", id] as const,
  summary: ["staff", "dq", "summary"],
  rules: ["staff", "dq", "rules"],
  profiles: ["staff", "dq", "profiles"],
  run: (id: string) => ["staff", "dq", "runs", id] as const,
  attributes: ["staff", "attributes"],
  /**
   * The section pickers' structure (attendance, marks, readiness, findings, documents...).
   * Under the sections prefix (STRUCTURE_KEYS.sections), which every structure write and a
   * promotion invalidate, so a new current year or section shows without a reload (XA-04).
   */
  structure: ["staff", "sections", "pickers"],
} as const;

/**
 * What a decided finding, a finished check run or an approved correction changes: the findings,
 * their counts, the readiness figures and what a certificate would print or be blocked by.
 */
export const DQ_WRITE_INVALIDATES = [
  DQ_KEYS.findings,
  DQ_KEYS.summary,
  ["staff", "dq", "readiness"],
  ["staff", "certificates", "preview"],
] as const;

const PAGE_SIZE = 100;

/**
 * The findings of these filters, page by page. The list and the problem opened from it read the
 * same cache, so "next problem" needs no second request (FR-FIT-066). `null`: not asked for.
 */
export function useFindingPages(filters: FindingFilters | null) {
  const api = useBffClient("staff");
  const query = filters ? findingsQuery(filters) : null;
  return useInfiniteQuery({
    queryKey: [...DQ_KEYS.findings, "list", query],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/dq/findings", {
          params: {
            query: { ...query, limit: PAGE_SIZE, ...(pageParam ? { cursor: pageParam } : {}) },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: query !== null,
    retry: false,
  });
}

const CATALOG_STALE_MS = 10 * 60_000;

/** Rule catalog DQ-001..DQ-012, DQ-021, DQ-022, DQ-030..DQ-034 (texts from the API). */
export function useRules() {
  const api = useBffClient("staff");
  return useQuery({
    queryKey: DQ_KEYS.rules,
    queryFn: () => unwrap(api.GET("/api/v1/dq/rules")),
    staleTime: CATALOG_STALE_MS,
    retry: false,
  });
}

/** Export pre-check profiles (CISCE registration, UDISE+ …). */
export function useProfiles() {
  const api = useBffClient("staff");
  return useQuery({
    queryKey: DQ_KEYS.profiles,
    queryFn: () => unwrap(api.GET("/api/v1/dq/profiles")),
    staleTime: CATALOG_STALE_MS,
    retry: false,
  });
}

/** Student attributes (labels, identity flag, data type). Needs `student.read_basic`. */
export function useAttributes() {
  const api = useBffClient("staff");
  return useQuery({
    queryKey: DQ_KEYS.attributes,
    queryFn: () => unwrap(api.GET("/api/v1/attributes")),
    staleTime: CATALOG_STALE_MS,
    retry: false,
  });
}

export function attributeLabel(
  attributes: readonly AttributeDef[] | undefined,
  key: string | null,
  locale: string,
): string | null {
  if (!key) return null;
  const found = attributes?.find((item) => item.key === key);
  if (!found) return key;
  return locale === "te" && found.label_te ? found.label_te : found.label_en;
}

export function ruleText(rules: readonly DqRule[] | undefined, id: string, locale: string) {
  const rule = rules?.find((item) => item.id === id);
  if (!rule) return null;
  return locale === "te" && rule.explanation.te ? rule.explanation.te : rule.explanation.en;
}

export function profileLabel(
  profiles: readonly DqProfile[] | undefined,
  key: string | null,
  locale: string,
): string | null {
  if (!key) return null;
  const found = profiles?.find((item) => item.key === key);
  if (!found) return key;
  return locale === "te" && found.label_te ? found.label_te : found.label_en;
}

export interface SectionOption {
  id: string;
  classId: string;
  /** "Class 9 · A" in the reader's language. */
  label: string;
  classLabel: string;
  classOrder: number;
}

const PAGE = { limit: 200 } as const;
/** One page of a structure list, from `cursor` (all pages are read: listAll). */
const page = (cursor: string | undefined) => (cursor ? { ...PAGE, cursor } : PAGE);

/**
 * Sections of the current academic year with their class names, for filters and the "run
 * checks" scope. Scoped staff (class teachers) get only their own sections from the API.
 */
export function useSectionOptions(yearId = ""): {
  sections: readonly SectionOption[];
  /** The current year and the ones before it, newest first (last year's records). */
  years: readonly AcademicYear[];
  loading: boolean;
  /** The lists could not be read (no connection, server trouble): not "no sections". */
  failed: boolean;
} {
  const api = useBffClient("staff");
  const locale = useLocale();
  const query = useQuery({
    queryKey: DQ_KEYS.structure,
    queryFn: async () => {
      const [years, classes, sections] = await Promise.all([
        listAll((cursor) =>
          unwrap(api.GET("/api/v1/academic-years", { params: { query: page(cursor) } })),
        ),
        listAll((cursor) =>
          unwrap(api.GET("/api/v1/classes", { params: { query: page(cursor) } })),
        ),
        listAll((cursor) =>
          unwrap(api.GET("/api/v1/sections", { params: { query: page(cursor) } })),
        ),
      ]);
      return { years, classes, sections };
    },
    staleTime: CATALOG_STALE_MS,
    retry: false,
  });
  const sections = useMemo(
    () => (query.data ? sectionOptions(query.data, locale, yearId) : []),
    [query.data, locale, yearId],
  );
  const years = useMemo(() => yearsSoFar(query.data?.years ?? []), [query.data]);
  return {
    sections,
    years,
    loading: query.isPending,
    failed: query.isError && !query.data,
  };
}

export function yearsSoFar(years: readonly AcademicYear[]): AcademicYear[] {
  const current = years.find((year) => year.is_current);
  if (!current) return [];
  return years
    .filter((year) => year.starts_on <= current.starts_on)
    .sort((a, b) => b.starts_on.localeCompare(a.starts_on));
}

export function sectionOptions(
  data: {
    years: readonly AcademicYear[];
    classes: readonly SchoolClass[];
    sections: readonly Section[];
  },
  locale: string,
  yearId = "",
): SectionOption[] {
  const current = yearId || data.years.find((year) => year.is_current)?.id;
  const classes = new Map(data.classes.map((item) => [item.id, item]));
  return data.sections
    .filter((section) => !current || section.academic_year_id === current)
    .map((section) => {
      const schoolClass = classes.get(section.class_id);
      const classLabel = schoolClass
        ? locale === "te" && schoolClass.display_te
          ? schoolClass.display_te
          : schoolClass.display_en
        : "";
      return {
        id: section.id,
        classId: section.class_id,
        label: classLabel ? `${classLabel} · ${section.name}` : section.name,
        classLabel,
        classOrder: schoolClass?.sort_order ?? Number.MAX_SAFE_INTEGER,
      };
    })
    .sort(
      (a, b) =>
        a.classOrder - b.classOrder || a.label.localeCompare(b.label, "en", { numeric: true }),
    );
}
