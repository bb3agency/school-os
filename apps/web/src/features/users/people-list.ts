/**
 * The list of people a school adds in one go (FR-ACC-064): what was pasted from a sheet, as rows.
 * Plain functions, no React.
 */
import type { SectionOption } from "@/features/findings/data";
import type { StaffRole } from "./types";

export interface PersonRow {
  key: string;
  name: string;
  /** Role key, "" while nobody chose one. */
  role: string;
  sections: string[];
  staffId: string | null;
  /** What was typed for the class but matched none of this year's: said beside the row. */
  unknownClass: string;
  /** The API's code when this person was not added last time. */
  refused: string | null;
}

/** The most people on one list: a whole school's teachers. */
export const LIST_MAX = 200;
/** People per request (`BATCH_MAX` in apps/api/app/identity/schemas.py). */
export const BATCH_SIZE = 10;

let counter = 0;
export function newRow(values: Partial<PersonRow> = {}): PersonRow {
  counter += 1;
  return {
    key: `row-${counter}`,
    name: "",
    role: "",
    sections: [],
    staffId: null,
    unknownClass: "",
    refused: null,
    ...values,
  };
}

const plain = (value: string) =>
  value
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "");

const ROMAN: Readonly<Record<string, string>> = {
  i: "1",
  ii: "2",
  iii: "3",
  iv: "4",
  v: "5",
  vi: "6",
  vii: "7",
  viii: "8",
  ix: "9",
  x: "10",
  xi: "11",
  xii: "12",
};

/** "Class IX · A", "9-A", "IXA", "9 a": all "9a". */
export function classKey(value: string): string {
  const text = value
    .normalize("NFKC")
    .toLowerCase()
    .replace(/\b(class|grade|std|standard|section|sec)\b\.?/g, " ")
    .trim();
  const joined = /^(x{0,1}(?:ix|iv|v?i{0,3}))([a-z])$/.exec(text.replace(/[^a-z0-9]+/g, ""));
  const words = text.split(/[^a-z0-9]+/).filter(Boolean);
  if (words.length === 1 && joined?.[1] && ROMAN[joined[1]] && !ROMAN[words[0] ?? ""]) {
    return `${ROMAN[joined[1]]}${joined[2]}`;
  }
  return words.map((word, index) => (index === 0 ? (ROMAN[word] ?? word) : word)).join("");
}

/** Words offices use for a role, besides its own name. */
const ROLE_WORDS: Readonly<Record<string, string>> = {
  ct: "class_teacher",
  classincharge: "class_teacher",
  subjectteacher: "teacher",
  clerk: "office_staff",
  office: "office_staff",
  accounts: "accountant",
  exam: "exam_coordinator",
  examincharge: "exam_coordinator",
  admin: "office_admin",
};

export function roleFor(text: string, roles: readonly StaffRole[]): string {
  const wanted = plain(text);
  if (!wanted) return "";
  const key = ROLE_WORDS[wanted] ?? wanted;
  const found = roles.find(
    (role) => role.grantable && (plain(role.name_en) === wanted || plain(role.key) === plain(key)),
  );
  return found?.key ?? "";
}

const HEADINGS = new Set([
  "name",
  "fullname",
  "teacher",
  "teachername",
  "staffname",
  "nameofstaff",
]);

/**
 * Rows from text copied out of a sheet: one person a line; name, role, classes, separated by tabs
 * (Excel, Google Sheets) or commas. A heading line and empty lines are left out. Several classes:
 * "9A / 9B" or "9A; 9B".
 */
export function rowsFromText(
  text: string,
  roles: readonly StaffRole[],
  sections: readonly SectionOption[],
): PersonRow[] {
  const known = new Map(sections.map((section) => [classKey(section.label), section.id]));
  return text
    .split(/\r?\n/)
    .map((line) => line.split(line.includes("\t") ? "\t" : ",").map((cell) => cell.trim()))
    .filter((cells) => cells[0] && !HEADINGS.has(plain(cells[0])))
    .map(([name = "", role = "", ...classes]) => {
      const asked = classes
        .join(";")
        .split(/[;/&+]|\band\b/)
        .map((item) => item.trim())
        .filter(Boolean);
      const found = asked.map((item) => known.get(classKey(item)));
      return newRow({
        name: name.normalize("NFC").replace(/\s+/g, " "),
        role: roleFor(role, roles),
        sections: [...new Set(found.filter((id): id is string => id !== undefined))],
        unknownClass: asked.filter((_, index) => found[index] === undefined).join(", "),
      });
    });
}

/** Two people with one name on the list, or a row that is not finished. */
export function problemOf(
  row: PersonRow,
  rows: readonly PersonRow[],
): "nameMissing" | "nameTwice" | "roleMissing" | null {
  const name = row.name.trim().toLowerCase();
  if (!name) return "nameMissing";
  if (rows.some((other) => other !== row && other.name.trim().toLowerCase() === name)) {
    return "nameTwice";
  }
  return row.role ? null : "roleMissing";
}

export function batchesOf<T>(items: readonly T[], size = BATCH_SIZE): T[][] {
  return Array.from({ length: Math.ceil(items.length / size) }, (_, index) =>
    items.slice(index * size, (index + 1) * size),
  );
}
