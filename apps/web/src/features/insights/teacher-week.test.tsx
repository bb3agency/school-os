import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { resetUnsavedGuardForTesting } from "@/features/sheets/unsaved";
import { clearDeviceDrafts } from "@/lib/device-drafts";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { SECTION, me, structureRoutes } from "@/test/school-fixtures";
import en from "../../../messages/en.json";
import { MarksScreen, readPastedMarks } from "./MarksScreen";

/**
 * Wave Q5-14 (docs/03 §3.146): a teacher's week, the marks a teacher pastes from a sheet.
 * Synthetic data only.
 */

const YEAR = "0192f3a4-0000-7000-8000-00000000e001";
const CLASS = "0192f3a4-0000-7000-8000-00000000e002";
const EXAM = "0192f3a4-0000-7000-8000-00000000e004";
const SUBJECT = "0192f3a4-0000-7000-8000-00000000e0b1";
const ids = ["a1", "a2", "a3", "a4"].map((n) => `0192f3a4-0000-7000-8000-00000000e0${n}`);
const names = ["Synthetica Ravi", "Synthetica Anjali", "Synthetica Kiran", "Synthetica Lakshmi"];
const people = ids.map((id, i) => ({
  student_id: id,
  full_name: names[i] ?? "",
  admission_no: `SYN-${i + 1}`,
  roll_no: String(i + 1),
}));
const section = { id: SECTION, class_id: CLASS, academic_year_id: YEAR, label: "IX-A" };
const exam = {
  id: EXAM,
  academic_year_id: YEAR,
  name: "Unit test 2",
  held_on: "2026-11-20",
  locked: false,
  locked_at: null,
  unlock_reason: null,
};
const SAVE = `POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`;

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  Object.assign(stub.routes, structureRoutes());
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["marks.read", "marks.record"]));
  stub.routes["GET /bff/api/v1/exams"] = () => Response.json([exam]);
  stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
    Response.json({
      section,
      exam,
      subjects: ["Mathematics"],
      columns: [{ subject: "Mathematics", subject_id: SUBJECT, code: "MAT", max_marks: "25.00" }],
      subject_scope: "all",
      students: people.map((student) => ({ student, percent: null, marks: [] })),
    });
  stub.routes[SAVE] = () => Response.json({ written: 3, unchanged: 0 });
});

afterEach(() => {
  uninstallBffStub();
  resetUnsavedGuardForTesting();
  clearDeviceDrafts();
  expect(intlErrors).toEqual([]);
});

const box = (name: string) => screen.getByLabelText(`Marks of ${name}`);

describe("marks pasted from a sheet (FR-QA5-195)", () => {
  it("FR-QA5-195: reads one mark a line, refuses cells side by side, leaves one value alone", () => {
    expect(readPastedMarks("8\r\n9\r\nAB\r\n")).toEqual({ values: ["8", "9", "AB"] });
    expect(readPastedMarks("8\n\n9")).toEqual({ values: ["8", "", "9"] });
    expect(readPastedMarks("12\t\n13\t\n")).toEqual({ values: ["12", "13"] });
    expect(readPastedMarks("1\tSynthetica Ravi\t12\n2\tSynthetica Anjali\t13")).toBe("columns");
    expect(readPastedMarks("12\t13")).toBe("columns");
    expect(readPastedMarks("12")).toBeNull();
    expect(readPastedMarks("12\n")).toBeNull();
  });

  it("FR-QA5-195: a column pasted fills the boxes down, never one number for one child", async () => {
    renderWithIntl(<MarksScreen />);
    await userEvent.click(await screen.findByLabelText("Marks of Synthetica Anjali"));
    // Copied from a sheet: three cells of one column (the box used to join them as 89AB).
    await userEvent.paste("8\r\n9\r\nAB\r\n");
    expect(box("Synthetica Ravi")).toHaveValue("");
    expect(box("Synthetica Anjali")).toHaveValue("8");
    expect(box("Synthetica Kiran")).toHaveValue("9");
    expect(box("Synthetica Lakshmi")).toHaveValue("AB");
    expect(
      screen.getByText(
        "Pasted 3 marks: from 2 Synthetica Anjali to 4 Synthetica Lakshmi. Check them against the sheet, then save.",
      ),
    ).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    await waitFor(() => expect(stub.callsTo(SAVE)).toHaveLength(1));
    const sent = JSON.parse(stub.callsTo(SAVE)[0]?.body ?? "{}") as {
      entries: { student_id: string; marks: string | null; absent: boolean }[];
    };
    expect(sent.entries.map((e) => [e.student_id, e.marks, e.absent])).toEqual([
      [ids[1], "8", false],
      [ids[2], "9", false],
      [ids[3], null, true],
    ]);
  });

  it("FR-QA5-195: more marks than students below, or names beside the marks, paste nothing", async () => {
    renderWithIntl(<MarksScreen />);
    await userEvent.click(await screen.findByLabelText("Marks of Synthetica Kiran"));
    await userEvent.paste("10\n11\n12");
    expect(box("Synthetica Kiran")).toHaveValue("");
    expect(box("Synthetica Lakshmi")).toHaveValue("");
    expect(
      screen.getByText(
        "Nothing was pasted: the sheet has 3 marks but only 2 students are left from this box down. Copy fewer rows, or paste into a box higher up.",
      ),
    ).toBeVisible();
    await userEvent.paste("3\tSynthetica Kiran\t12\n4\tSynthetica Lakshmi\t13");
    expect(box("Synthetica Kiran")).toHaveValue("");
    expect(screen.getByText(en.marks.entry.paste.columns)).toBeVisible();
    // One value is typed as usual.
    await userEvent.paste("21");
    expect(box("Synthetica Kiran")).toHaveValue("21");
  });
});
