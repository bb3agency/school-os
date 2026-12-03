import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { resetUnsavedGuardForTesting } from "@/features/sheets/unsaved";
import { clearDeviceDrafts } from "@/lib/device-drafts";
import { writePref } from "@/lib/ui-prefs";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { SECTION, me, structureRoutes } from "@/test/school-fixtures";
import en from "../../../messages/en.json";
import { AttendanceScreen } from "./AttendanceScreen";
import { readRolls } from "./day-entry";
import type { AttendanceDay } from "./data";
import { isFinishedMark, MarksScreen } from "./MarksScreen";

/**
 * Attendance and marks entry are done every day by every teacher: the quick ways in (docs/03
 * §3.125) and what they must never do. Synthetic data only.
 */

const YEAR = "0192f3a4-0000-7000-8000-00000000d001";
const CLASS = "0192f3a4-0000-7000-8000-00000000d002";
const EXAM = "0192f3a4-0000-7000-8000-00000000d004";
const ids = ["a1", "a2", "a3", "a4"].map((n) => `0192f3a4-0000-7000-8000-00000000d0${n}`);
const names = ["Synthetica Ravi", "Synthetica Anjali", "Synthetica Kiran", "Synthetica Lakshmi"];

const people = ids.map((id, i) => ({
  student_id: id,
  full_name: names[i] ?? "",
  admission_no: `SYN-${i + 1}`,
  // A register number with a zero in front, as some registers write them.
  roll_no: i === 0 ? "01" : String(i + 1),
}));

const section = { id: SECTION, class_id: CLASS, academic_year_id: YEAR, label: "IX-A" };
const day = {
  section,
  on_date: "2026-12-03",
  marked: false,
  draft_keep_hours: 24,
  students: people.map((student) => ({ student, status: null, version: 0, left_on: null })),
} as unknown as AttendanceDay;

const exam = {
  id: EXAM,
  academic_year_id: YEAR,
  name: "Formative assessment 1",
  held_on: "2026-07-01",
  locked: false,
  locked_at: null,
  unlock_reason: null,
};

let stub: BffStub;
const SAVE_DAY = `POST /bff/api/v1/sections/${SECTION}/attendance`;

beforeEach(() => {
  stub = installBffStub("staff");
  Object.assign(stub.routes, structureRoutes());
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(["attendance.read", "attendance.record", "marks.read", "marks.record"]));
  stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () => Response.json(day);
  stub.routes[SAVE_DAY] = () => Response.json({ written: 4, unchanged: 0, dates: ["2026-12-03"] });
  stub.routes["GET /bff/api/v1/exams"] = () => Response.json([exam]);
  stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
    Response.json({
      section,
      exam,
      subjects: ["Mathematics"],
      columns: [
        {
          subject: "Mathematics",
          subject_id: "0192f3a4-0000-7000-8000-00000000d0b1",
          code: "MAT",
          max_marks: "50.00",
        },
      ],
      subject_scope: "all",
      students: people.map((student, i) => ({
        student,
        percent: null,
        marks:
          i === 1
            ? [
                {
                  subject: "Mathematics",
                  subject_id: "0192f3a4-0000-7000-8000-00000000d0b1",
                  marks: "31.00",
                  max_marks: "50.00",
                  absent: false,
                  version: 1,
                  changed_after_lock: false,
                },
              ]
            : [],
      })),
    });
});

afterEach(() => {
  uninstallBffStub();
  resetUnsavedGuardForTesting();
  clearDeviceDrafts();
  writePref("marks.advance", null);
  expect(intlErrors).toEqual([]);
});

const status = (name: string) => screen.getByRole("group", { name: `Attendance of ${name}` });

describe("attendance entry (FR-UI-090, FR-UI-091)", () => {
  it("FR-UI-090: every mark is one radio with its full word as name, whatever is drawn", async () => {
    renderWithIntl(<AttendanceScreen />);
    await screen.findByText(en.attendance.notMarkedYet);
    const ravi = status("Synthetica Ravi");
    expect(
      within(ravi)
        .getAllByRole("radio")
        .map((radio) => radio.getAttribute("aria-label")),
    ).toEqual(["Present", "Absent", "Late", "Half day", "Leave"]);
    expect(within(ravi).getByRole("radio", { name: "Present" })).toBeChecked();
    // Native radios: the arrow keys move between them.
    within(ravi).getByRole("radio", { name: "Present" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(within(ravi).getByRole("radio", { name: "Absent" })).toBeChecked();
    // Beside Save: how many, and who, by roll number.
    expect(screen.getByText("Absent: 01")).toBeVisible();
  });

  it("FR-UI-091: roll numbers typed and Enter mark absent, save nothing, and keep what nobody has", async () => {
    renderWithIntl(<AttendanceScreen />);
    const box = await screen.findByLabelText(en.attendance.rolls.label);
    await userEvent.type(box, "1, 3 99{Enter}");
    for (const [name, mark] of [
      ["Synthetica Ravi", "Absent"],
      ["Synthetica Anjali", "Present"],
      ["Synthetica Kiran", "Absent"],
    ] as const) {
      expect(within(status(name)).getByRole("radio", { name: mark })).toBeChecked();
    }
    expect(screen.getByText("Marked absent: 01 Synthetica Ravi, 3 Synthetica Kiran")).toBeVisible();
    expect(screen.getByText("Nobody here has roll number 99.")).toBeVisible();
    expect(box).toHaveValue("99");
    expect(stub.callsTo(SAVE_DAY)).toHaveLength(0);

    await userEvent.click(screen.getByRole("button", { name: en.attendance.save }));
    await waitFor(() => expect(stub.callsTo(SAVE_DAY)).toHaveLength(1));
    const sent = JSON.parse(stub.callsTo(SAVE_DAY)[0]?.body ?? "{}") as {
      entries: { student_id: string; status: string }[];
    };
    expect(sent.entries.map((entry) => entry.status)).toEqual([
      "absent",
      "present",
      "absent",
      "present",
    ]);
  });

  it("FR-UI-091: a roll number two students share marks neither", () => {
    const rows = day.students.map((row, i) =>
      i === 3 ? { ...row, student: { ...row.student, roll_no: "3" } } : row,
    );
    const read = readRolls("2 3 003", rows);
    expect([...read.found]).toEqual([ids[1]]);
    expect(read.shared).toEqual(["3", "003"]);
    expect(read.unknown).toEqual([]);
  });
});

describe("marks entry (FR-UI-092)", () => {
  it("a mark is finished only when no further digit could belong to it", () => {
    expect(isFinishedMark("72", "100")).toBe(true);
    expect(isFinishedMark("7", "100")).toBe(false);
    expect(isFinishedMark("10", "100")).toBe(false);
    expect(isFinishedMark("100", "100")).toBe(true);
    expect(isFinishedMark("9", "50")).toBe(true);
    expect(isFinishedMark("5", "50")).toBe(false);
    expect(isFinishedMark("0", "50")).toBe(false);
    expect(isFinishedMark("51", "50")).toBe(false);
    expect(isFinishedMark("42.", "50")).toBe(false);
    expect(isFinishedMark("42", "")).toBe(false);
    expect(isFinishedMark("42", "42.5")).toBe(false);
  });

  it("the only exam and subject are chosen, the boxes come before the table, saved marks show", async () => {
    renderWithIntl(<MarksScreen />);
    const box = await screen.findByLabelText("Marks of Synthetica Ravi");
    expect(screen.getByLabelText(en.marks.exam)).toHaveValue(EXAM);
    expect(screen.getByLabelText(en.marks.entry.subject)).toHaveValue("Mathematics");
    expect(screen.getByLabelText(en.marks.entry.max)).toHaveValue("50");
    const results = screen.getByRole("heading", { name: "Marks for Formative assessment 1" });
    expect(box.compareDocumentPosition(results)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    const anjali = screen.getByLabelText("Marks of Synthetica Anjali").closest("tr");
    expect(within(anjali as HTMLElement).getByText("31/50")).toBeVisible();
    expect(screen.getByLabelText("Marks of Synthetica Anjali")).toHaveValue("");
  });

  it("goes on by itself only when switched on, and remembers the choice on this computer", async () => {
    const first = renderWithIntl(<MarksScreen />);
    const ravi = await screen.findByLabelText("Marks of Synthetica Ravi");
    await userEvent.type(ravi, "42");
    expect(ravi).toHaveFocus();
    await userEvent.clear(ravi);
    await userEvent.click(screen.getByRole("switch", { name: en.marks.entry.advance }));
    await userEvent.click(ravi);
    // 42 of 50 is finished, 5 may become 50 and waits for Enter, 50 is finished.
    await userEvent.keyboard("425{Enter}50");
    expect(ravi).toHaveValue("42");
    expect(screen.getByLabelText("Marks of Synthetica Anjali")).toHaveValue("5");
    expect(screen.getByLabelText("Marks of Synthetica Kiran")).toHaveValue("50");
    expect(screen.getByLabelText("Marks of Synthetica Lakshmi")).toHaveFocus();
    expect(screen.getByText("3 of 4 typed")).toBeVisible();
    // Deleting never moves on.
    await userEvent.click(screen.getByLabelText("Marks of Synthetica Kiran"));
    await userEvent.keyboard("{End}{Backspace}");
    expect(screen.getByLabelText("Marks of Synthetica Kiran")).toHaveFocus();
    first.unmount();
    resetUnsavedGuardForTesting();
    renderWithIntl(<MarksScreen />);
    expect(await screen.findByRole("switch", { name: en.marks.entry.advance })).toBeChecked();
  });
});
