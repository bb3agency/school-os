import type { components, operations } from "@schoolos/api-client";

/** Import types from the generated OpenAPI schema (never hand-written). */
type Schemas = components["schemas"];

export type ImportBatch = Schemas["ImportOut"];
export type ImportSummary = Schemas["ImportSummary"];
export type ImportColumn = Schemas["ColumnOut"];
export type ImportRow = Schemas["ImportRowOut"];
export type RowIssue = Schemas["Issue"];
export type RowParent = Schemas["RowParentOut"];
export type ImportTemplate = Schemas["TemplateOut"];
export type ImportStatus = ImportBatch["status"];
export type ImportSource = Schemas["ImportCreate"]["source"];
type RowQuery = NonNullable<
  operations["list_rows_api_v1_imports__import_id__rows_get"]["parameters"]["query"]
>;
export type RowStatusFilter = NonNullable<RowQuery["status"]>;

type Exhaustive<T extends string, L extends readonly T[]> = [T] extends [L[number]] ? L : never;

const importStatuses = [
  "uploaded",
  "parsing",
  "parsed",
  "validating",
  "validated",
  "committing",
  "committed",
  "reverting",
  "reverted",
  "failed",
] as const satisfies readonly ImportStatus[];
export const IMPORT_STATUSES: Exhaustive<ImportStatus, typeof importStatuses> = importStatuses;

/** A worker is busy with the batch: poll until it settles. */
export const IMPORT_BUSY: ReadonlySet<ImportStatus> = new Set([
  "uploaded",
  "parsing",
  "validating",
  "committing",
  "reverting",
]);

/** The mapping may be changed (API: EDITABLE statuses). */
export const MAPPING_EDITABLE: ReadonlySet<ImportStatus> = new Set(["parsed", "validated"]);

/** Mapping targets that are not student attributes (imports/mapping.py SPECIAL_TARGETS). */
export const SPECIAL_TARGETS = ["class", "section", "class_section", "roll_no", "surname"] as const;
export type SpecialTarget = (typeof SPECIAL_TARGETS)[number];

/**
 * Columns of their own for parents (imports/parents.py PARENT_TARGETS, FR-IMP-043). The father's
 * and mother's names are ordinary fields of the register and need none.
 */
export const PARENT_TARGETS = [
  "father_phone",
  "mother_phone",
  "guardian_name",
  "guardian_phone",
  "contact_phone",
  "primary_contact",
  "father_address",
  "mother_address",
  "guardian_address",
] as const;
export const isParentTarget = (key: string | null): boolean =>
  (PARENT_TARGETS as readonly (string | null)[]).includes(key);

/**
 * Sources whose admission number is another school's (imports/config.yaml
 * other_school_number_sources): this school's number has a column of its own, and only that
 * number or the PEN finds the student (FR-IMP-040).
 */
export const OTHER_SCHOOL_NUMBER_SOURCES: readonly string[] = ["tc_incoming"];
export const OWN_ADMISSION_NO = "own_admission_no";

/** Sources whose rows may match by PEN or name (imports/config.yaml pen_match_sources). */
const PEN_MATCH_SOURCES: readonly string[] = ["udise_plus"];

/**
 * The `imports.issues` key to show when no chosen column can find the students, as the API
 * decides it (`_has_match_key`); null when the rows can be checked.
 */
export function matchProblem(
  source: string,
  targets: readonly string[],
): "admission_no_not_mapped" | "tc_match_not_mapped" | null {
  const has = (...keys: string[]) => keys.some((key) => targets.includes(key));
  if (OTHER_SCHOOL_NUMBER_SOURCES.includes(source)) {
    return has(OWN_ADMISSION_NO, "udise_pen") ? null : "tc_match_not_mapped";
  }
  if (has("admission_no")) return null;
  if (PEN_MATCH_SOURCES.includes(source) && has("udise_pen", "full_name")) return null;
  return "admission_no_not_mapped";
}

/** Sources whose rows may create students (imports/config.yaml creating_sources). */
export const CREATING_SOURCES: readonly ImportSource[] = ["admission_register", "manual_entry"];
