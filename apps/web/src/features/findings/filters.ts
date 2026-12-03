import { UUID_PATTERN } from "@/lib/validation";
import {
  FINDING_STATUSES,
  MATCH_CLASSES,
  RULE_IDS,
  SEVERITIES,
  UNRESOLVED,
  type FindingStatus,
  type MatchClass,
  type RuleId,
  type Severity,
} from "./types";

/**
 * Findings list filters, read from the URL (GET form: bookmarkable, works without JavaScript).
 * Unknown values are dropped rather than sent to the API. Plain module (no "use client"), so
 * server pages can call it.
 */
export interface FindingFilters {
  status: FindingStatus[];
  severity: Severity[];
  ruleId: RuleId | null;
  profileKey: string | null;
  sectionId: string | null;
  studentId: string | null;
  /** The kind of name difference (FR-FIT-064): "the surname is left out" and so on. */
  matchClass: MatchClass | null;
  /** One student at a time: a child's problems together, instead of one check at a time. */
  byStudent: boolean;
}

export type SearchParams = Record<string, string | string[] | undefined>;

/** Same pattern as the API's export-profile keys (e.g. `cisce-registration-2026`). */
const PROFILE_KEY = /^[a-z0-9][a-z0-9-]{1,63}$/;

function all(value: string | string[] | undefined): string[] {
  if (value === undefined) return [];
  return (Array.isArray(value) ? value : [value]).map((item) => item.trim());
}

function first(value: string | string[] | undefined): string | null {
  const [head] = all(value);
  return head ? head : null;
}

function allowed<T extends string>(values: string[], list: readonly T[]): T[] {
  return list.filter((item) => values.includes(item));
}

export function parseFindingFilters(params: SearchParams): FindingFilters {
  const status = allowed(all(params.status), FINDING_STATUSES);
  const rule = first(params.rule_id);
  const profile = first(params.profile_key);
  const section = first(params.section_id);
  const student = first(params.student_id);
  const kind = first(params.match_class);
  return {
    status: status.length > 0 ? status : [...UNRESOLVED],
    severity: allowed(all(params.severity), [...(SEVERITIES as readonly Severity[])]),
    ruleId: rule && (RULE_IDS as readonly string[]).includes(rule) ? (rule as RuleId) : null,
    profileKey: profile && PROFILE_KEY.test(profile) ? profile : null,
    sectionId: section && UUID_PATTERN.test(section) ? section : null,
    studentId: student && UUID_PATTERN.test(student) ? student : null,
    matchClass:
      kind && (MATCH_CLASSES as readonly string[]).includes(kind) ? (kind as MatchClass) : null,
    byStudent: first(params.order) === "student",
  };
}

/** Query parameters for GET /dq/findings. */
export function findingsQuery(filters: FindingFilters) {
  return {
    status: filters.status,
    ...(filters.severity.length > 0 ? { severity: filters.severity } : {}),
    ...(filters.ruleId ? { rule_id: [filters.ruleId] } : {}),
    ...(filters.profileKey ? { profile_key: filters.profileKey } : {}),
    ...(filters.sectionId ? { section_id: filters.sectionId } : {}),
    ...(filters.studentId ? { student_id: filters.studentId } : {}),
    ...(filters.matchClass ? { match_class: [filters.matchClass] } : {}),
    ...(filters.byStudent ? { order: "student" as const } : {}),
  };
}

/** A filter that a chip can remove (the URL parameter it stands for). */
export type FindingFilterKey =
  "status" | "severity" | "rule_id" | "profile_key" | "section_id" | "student_id" | "match_class";

/** The status filter differs from the default (unresolved findings). */
export function hasCustomStatus(filters: FindingFilters): boolean {
  return (
    filters.status.length !== UNRESOLVED.length ||
    filters.status.some((status) => !UNRESOLVED.includes(status))
  );
}

/**
 * `/findings?…` for these filters without the one named (the URL the GET form builds), so
 * removing a filter chip lands on the list the form gives without that filter.
 */
export function findingsHref(filters: FindingFilters, without?: FindingFilterKey): string {
  const query = findingsParams(filters, without);
  return query ? `/findings?${query}` : "/findings";
}

/** One problem, opened from this list: its page knows the next one (FR-FIT-066). */
export function findingHref(id: string, filters: FindingFilters | null): string {
  const query = filters ? findingsParams(filters) : "";
  return filters ? `/findings/${id}?${query ? `${query}&` : ""}from=list` : `/findings/${id}`;
}

function findingsParams(filters: FindingFilters, without?: FindingFilterKey): string {
  const params = new URLSearchParams();
  if (without !== "status" && hasCustomStatus(filters)) {
    for (const status of filters.status) params.append("status", status);
  }
  if (without !== "severity") {
    for (const severity of filters.severity) params.append("severity", severity);
  }
  if (without !== "rule_id" && filters.ruleId) params.set("rule_id", filters.ruleId);
  if (without !== "profile_key" && filters.profileKey) {
    params.set("profile_key", filters.profileKey);
  }
  if (without !== "section_id" && filters.sectionId) params.set("section_id", filters.sectionId);
  if (without !== "student_id" && filters.studentId) params.set("student_id", filters.studentId);
  if (without !== "match_class" && filters.matchClass) {
    params.set("match_class", filters.matchClass);
  }
  if (filters.byStudent) params.set("order", "student");
  return params.toString();
}
