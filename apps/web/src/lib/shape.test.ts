import { describe, expect, it } from "vitest";
import * as z from "@/lib/zod";
import { ATTENDANCE_STATUSES } from "@/features/insights/data";
import type { AttendanceStatus } from "@/features/insights/data";
import { draftShape } from "@/features/insights/attendance-draft";
import { envelopeShape } from "./entry-drafts";
import { UUID_PATTERN } from "./patterns";
import { positive, record, shape, text } from "./shape";

/**
 * FR-SHW-061: the checks on what a screen keeps on this device are as strict as the zod schemas
 * they replaced. Both read the same good record and the same broken ones.
 */

const ID = "0192f3a4-0000-7000-8000-000000000001";
const id = z.string().regex(UUID_PATTERN);
const draftSchema = z.object({
  v: z.literal(1),
  owner: id,
  section: id,
  section_label: z.string().max(80),
  date: z.string().regex(/^\d{4}-\d{2}-\d{2}$/),
  id: z.string().min(8).max(64),
  rev: z.number().int().min(0),
  queued: z.boolean(),
  updated_at: z.number(),
  keep_until: z.number(),
  entries: z
    .array(
      z.object({
        student_id: id,
        status: z.enum(ATTENDANCE_STATUSES as [AttendanceStatus, ...AttendanceStatus[]]),
        expected_version: z.number().int().min(0),
      }),
    )
    .min(1)
    .max(2500),
});
const segment = z.string().regex(/^[A-Za-z0-9-]{1,64}$/);
const envelopeSchema = z.object({
  v: z.literal(1),
  screen: segment,
  tenant: segment,
  member: segment,
  scope: z.string().max(200),
  saved_at: z.number(),
  keep_until: z.number(),
  data: z.unknown(),
});

const draft = {
  v: 1,
  owner: ID,
  section: ID,
  section_label: "9A",
  date: "2026-12-22",
  id: "draft-0001",
  rev: 0,
  queued: false,
  updated_at: 1,
  keep_until: 2.5,
  entries: [{ student_id: ID, status: ATTENDANCE_STATUSES[0], expected_version: 0 }],
};
const envelope = {
  v: 1,
  screen: "marks",
  tenant: ID,
  member: ID,
  scope: "x",
  saved_at: 1,
  keep_until: 2,
  data: { any: [1] },
};

const ODD: unknown[] = [
  undefined,
  null,
  "",
  "x",
  "x".repeat(81),
  "x".repeat(201),
  "2026-12-22\n",
  `${ID}\n`,
  0,
  1,
  -1,
  1.5,
  NaN,
  Infinity,
  2 ** 60,
  true,
  [],
  [null],
  {},
  { student_id: ID },
];

function same(
  now: { safeParse: (value: unknown) => { success: boolean; data?: unknown } },
  before: { safeParse: (value: unknown) => { success: boolean; data?: unknown } },
  value: unknown,
  why: string,
) {
  const [a, b] = [now.safeParse(value), before.safeParse(value)];
  expect(a.success, why).toBe(b.success);
  if (a.success) expect(a.data, why).toEqual(b.data);
}

describe("shape (FR-SHW-061, ADR-0078)", () => {
  it.each([
    ["the attendance draft", draftShape, draftSchema, draft],
    ["the kept entries", envelopeShape, envelopeSchema, envelope],
  ])("reads %s exactly as the zod schema did", (_name, now, before, good) => {
    expect(now.safeParse(good).success).toBe(true);
    same(now, before, { ...good, student_name: "never kept" }, "an extra key");
    for (const odd of ODD) {
      same(now, before, odd, `the whole record ${String(odd)}`);
      for (const key of Object.keys(good)) {
        same(now, before, { ...good, [key]: odd }, `${key} = ${String(odd)}`);
      }
    }
  });

  it("reads a student's row in the attendance draft exactly as before", () => {
    for (const key of ["student_id", "status", "expected_version"]) {
      for (const odd of ODD) {
        const entries = [{ ...draft.entries[0], [key]: odd }];
        same(draftShape, draftSchema, { ...draft, entries }, `${key} = ${String(odd)}`);
      }
    }
    const row = { ...draft.entries[0], note: "x" };
    same(draftShape, draftSchema, { ...draft, entries: [row] }, "an extra key");
    const many = { ...draft, entries: Array.from({ length: 2501 }, () => draft.entries[0]) };
    expect(draftShape.safeParse(many).success).toBe(false);
  });

  it("keeps typed marks only under ids and only as short values", () => {
    const marks = shape(record(UUID_PATTERN, text(/^[0-9.]{0,6}$/)));
    expect(marks.safeParse({ [ID]: "45" })).toEqual({ success: true, data: { [ID]: "45" } });
    expect(marks.safeParse({ name: "45" })).toEqual({ success: false });
    expect(marks.safeParse({ [ID]: "absent today" })).toEqual({ success: false });
    expect(marks.safeParse([])).toEqual({ success: false });
    expect(shape(positive).safeParse(0).success).toBe(false);
    expect(shape(positive).safeParse(1).success).toBe(true);
  });
});
