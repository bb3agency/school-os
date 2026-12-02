/**
 * Canned API for the wave F12 unsaved entry recovery journey (e2e/f12.spec.ts; ADR-0078, lead
 * decision D95): a teacher's marks grid (one section, one exam, three students) and the
 * repeat-safe marks save (`Idempotency-Key`: a repeat with the same key answers the first
 * result and stores nothing again).
 *
 * Answered only for the stand-in sign-in name below, so the other journeys and their /me stay as
 * they were; everything else this subject asks for is answered by the R1 office stand-in and
 * the shared stand-in (see `isF12Subject` in stand-in.ts). `resetF12()` (POST /__e2e/reset)
 * starts again; GET /__e2e/f12/last-write reads the saves back. Synthetic data only.
 */
import type { components } from "@schoolos/api-client";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;

/** A teacher who enters marks (marks.read, marks.record). */
export const F12_TEACHER = "f12-teacher";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const YEAR_ID = "0192f3a4-0000-7000-8000-0000000000a1";
const STAMP = {
  version: 1,
  created_at: "2026-06-01T04:30:00Z",
  updated_at: "2026-06-01T04:30:00Z",
};
const id = (n: number) => `0192f3a4-0000-7000-8000-0000000f6${n.toString(16).padStart(3, "0")}`;

export const F12_IDS = {
  class9: id(0x010),
  section9A: id(0x020),
  exam: id(0x030),
  ravi: id(0x101),
  anusha: id(0x102),
  kiran: id(0x103),
  membership: id(0x501),
} as const;

export const F12_TEXT = {
  ravi: "Synthetica Ravi Teja",
  anusha: "Synthetica Anusha Rani",
  kiran: "Synthetica Kiran Kumar",
  exam: "Synthetica Unit Test 1",
} as const;

export function isF12Subject(subject: string): boolean {
  return subject === F12_TEACHER;
}

const page = <T>(data: T[]) => ({ data, next_cursor: null });
const problem = (status: number, code: string): [number, unknown] => [
  status,
  { type: "about:blank", title: code, status, code },
];

function me(): Schemas["app__identity__schemas__MeOut"] {
  return {
    user_id: id(0x511),
    membership_id: F12_IDS.membership,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: "Synthetica Teacher",
    preferred_language: "en",
    roles: ["class_teacher"],
    permissions: ["marks.read", "marks.record", "student.read_basic"],
    scopes: [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en"] },
  };
}

const CLASSES: Schemas["ClassOut"][] = [
  { id: F12_IDS.class9, code: "9", display_en: "Class 9", display_te: "", sort_order: 9, ...STAMP },
];
const SECTIONS: Schemas["SectionOut"][] = [
  {
    id: F12_IDS.section9A,
    academic_year_id: YEAR_ID,
    class_id: F12_IDS.class9,
    name: "A",
    class_teacher_membership_id: F12_IDS.membership,
    ...STAMP,
  },
];
const EXAM: Schemas["ExamOut"] = {
  id: F12_IDS.exam,
  academic_year_id: YEAR_ID,
  name: F12_TEXT.exam,
  held_on: "2026-08-10",
  locked: false,
  ...STAMP,
};
const STUDENTS: Schemas["RosterStudentOut"][] = [
  { student_id: F12_IDS.ravi, full_name: F12_TEXT.ravi, admission_no: "SYN-1201", roll_no: "1" },
  {
    student_id: F12_IDS.anusha,
    full_name: F12_TEXT.anusha,
    admission_no: "SYN-1202",
    roll_no: "2",
  },
  { student_id: F12_IDS.kiran, full_name: F12_TEXT.kiran, admission_no: "SYN-1203", roll_no: "3" },
];
const SECTION_OUT: Schemas["RecordSectionOut"] = {
  id: F12_IDS.section9A,
  class_id: F12_IDS.class9,
  academic_year_id: YEAR_ID,
  label: "9A",
};

interface Mark {
  subject: string;
  marks: string | null;
  max_marks: string;
  absent: boolean;
  version: number;
}

export interface F12MarksWrite {
  idempotency_key: string | null;
  entries: unknown[];
  /** How many saves reached the stand-in with this key (a repeat answers the first result). */
  seen: number;
}

interface F12State {
  marks: Map<string, Mark[]>;
  idempotent: Map<string, Schemas["WriteResultOut"]>;
  lastMarks: F12MarksWrite | null;
  stored: number;
}

function fresh(): F12State {
  return { marks: new Map(), idempotent: new Map(), lastMarks: null, stored: 0 };
}

let state = fresh();

export function resetF12(): void {
  state = fresh();
}

/** GET /__e2e/f12/last-write: the last marks save as received and how many were stored. */
export function lastF12Write() {
  return { marks: state.lastMarks, stored: state.stored };
}

function grid(): Schemas["MarksGridOut"] {
  return {
    section: SECTION_OUT,
    exam: EXAM,
    subjects: [...new Set([...state.marks.values()].flat().map((m) => m.subject))],
    subject_scope: "all",
    students: STUDENTS.map((student) => ({
      student,
      marks: (state.marks.get(student.student_id) ?? []).map((m) => ({
        ...m,
        changed_after_lock: false,
      })),
      percent: null,
    })),
  };
}

function recordMarks(body: Body, key: string | null): [number, unknown] {
  const entries = Array.isArray(body.entries) ? (body.entries as Body[]) : [];
  if (key && state.idempotent.has(key)) {
    state.lastMarks = { idempotency_key: key, entries, seen: (state.lastMarks?.seen ?? 1) + 1 };
    return [200, state.idempotent.get(key)];
  }
  for (const entry of entries) {
    const studentId = typeof entry.student_id === "string" ? entry.student_id : "";
    const subject = typeof entry.subject === "string" ? entry.subject : "";
    const list = state.marks.get(studentId) ?? [];
    const before = list.find((m) => m.subject.toLowerCase() === subject.toLowerCase());
    if ((before?.version ?? 0) !== entry.expected_version) return problem(412, "marks_changed");
    const next: Mark = {
      subject,
      marks: typeof entry.marks === "string" ? entry.marks : null,
      max_marks: typeof entry.max_marks === "string" ? entry.max_marks : "100",
      absent: entry.absent === true,
      version: (before?.version ?? 0) + 1,
    };
    state.marks.set(studentId, [...list.filter((m) => m !== before), next]);
  }
  state.stored += 1;
  const result: Schemas["WriteResultOut"] = { written: entries.length, unchanged: 0, dates: [] };
  if (key) state.idempotent.set(key, result);
  state.lastMarks = { idempotency_key: key, entries, seen: 1 };
  return [200, result];
}

/** The F12 answer to a request, or undefined when this module does not own the path. */
export function f12Answer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
  idempotencyKey: string | null,
): [number, unknown] | undefined {
  if (!isF12Subject(subject)) return undefined;
  const path = url.pathname;
  const get = method === "GET";
  if (path === "/api/v1/me" && get) return [200, me()];
  if (path === "/api/v1/classes" && get) return [200, page(CLASSES)];
  if (path === "/api/v1/sections" && get) return [200, page(SECTIONS)];
  if (path === "/api/v1/exams" && get) return [200, [EXAM]];
  const marks = `/api/v1/sections/${F12_IDS.section9A}/exams/${F12_IDS.exam}/marks`;
  if (path === marks && get) return [200, grid()];
  if (path === marks && method === "POST") return recordMarks(body, idempotencyKey);
  if (path === `${marks}/history` && get) {
    return [
      200,
      { section: SECTION_OUT, exam: EXAM, changes: [] } satisfies Schemas["MarksHistoryOut"],
    ];
  }
  return undefined;
}
