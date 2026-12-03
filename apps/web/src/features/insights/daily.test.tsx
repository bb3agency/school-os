import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { me, structureRoutes } from "@/test/school-fixtures";
import en from "../../../messages/en.json";
import { AttendanceScreen } from "./AttendanceScreen";
import { registerDays, type AttendanceMonth, type DayAcross } from "./data";
import { dayTotals, daysAway, daysOff, daysPresent } from "./MonthRegister";

/** Wave N1-5: the register's totals and the day across classes (docs/03 §3.130). Synthetic data. */

const student = (n: number, name: string) => ({
  student_id: `0192f3a4-0000-7000-8000-0000000fa10${n}`,
  full_name: name,
  admission_no: `SYN-${n}`,
  roll_no: String(n),
});
const t = en.attendance.across;

const DAY: DayAcross = {
  on_date: "2026-12-03",
  school_name: "Sample Model School",
  sections: [
    {
      section_id: "s1",
      label: "IX-A",
      students: 40,
      present: 35,
      late: 1,
      half_day: 1,
      absent: 2,
      leave: 1,
      not_marked: 0,
      working: true,
    },
    {
      section_id: "s2",
      label: "IX-B",
      students: 38,
      present: 0,
      late: 0,
      half_day: 0,
      absent: 0,
      leave: 0,
      not_marked: 38,
      working: true,
    },
    {
      section_id: "s3",
      label: "LKG-A",
      students: 20,
      present: 0,
      late: 0,
      half_day: 0,
      absent: 0,
      leave: 0,
      not_marked: 20,
      working: false,
    },
  ],
  away: [
    {
      student: student(7, "Synthetica Ravi"),
      section_id: "s1",
      section_label: "IX-A",
      status: "absent",
      days_in_a_row: 3,
    },
    {
      student: student(9, "Synthetica Kiran"),
      section_id: "s1",
      section_label: "IX-A",
      status: "leave",
      days_in_a_row: 0,
    },
    {
      student: student(12, "Synthetica Lakshmi"),
      section_id: "s1",
      section_label: "IX-A",
      status: "half_day",
      days_in_a_row: 0,
    },
  ],
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  Object.assign(stub.routes, structureRoutes());
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(["attendance.read", "student.read_basic"]));
  stub.routes["GET /bff/api/v1/attendance/day"] = () => Response.json(DAY);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

describe("FR-FIT-083: what the teacher adds up at the end of the month", () => {
  const row = (days: Record<string, string>, counts: Record<string, number>) =>
    ({
      student: student(1, "x"),
      days,
      counts,
      left_on: null,
    }) as unknown as AttendanceMonth["students"][number];

  it("late is present, leave is absent and a half day is half of each", () => {
    const child = row({}, { present: 18, late: 2, half_day: 3, absent: 1, leave: 1 });
    expect(registerDays(daysPresent(child))).toBe("21½");
    expect(registerDays(daysAway(child))).toBe("3½");
    expect([registerDays(0), registerDays(0.5), registerDays(20)]).toEqual(["0", "½", "20"]);
  });

  it("FR-QA5-060: a marked day that became a holiday is shown as one", () => {
    const month = { calendar_set: true, working_days: ["2026-08-03"] };
    const days = ["2026-08-03", "2026-08-04"];
    expect([...daysOff({ ...month, school_days: days })]).toEqual(["2026-08-04"]);
    expect(daysOff({ calendar_set: false, working_days: [], school_days: days }).size).toBe(0);
  });

  it("counts the children who came and did not come each day", () => {
    const rows = [
      row({ d1: "present", d2: "absent" }, {}),
      row({ d1: "half_day", d2: "leave" }, {}),
      row({ d1: "late" }, {}),
    ];
    expect(dayTotals(rows, "d1")).toEqual({ came: 3, away: 0 });
    expect(dayTotals(rows, "d2")).toEqual({ came: 0, away: 2 });
  });
});

describe("FR-FIT-084: the day across classes", () => {
  async function open() {
    renderWithIntl(<AttendanceScreen />);
    await userEvent.click(await screen.findByRole("radio", { name: en.attendance.view.across }));
    return screen.findByRole("list", { name: t.awayTitle });
  }

  it("says how many came of the classes marked, which are missing and who to ask after", async () => {
    const list = await open();
    expect(screen.getByText(/children came/)).toHaveTextContent("37 of 40 children came.");
    expect(screen.getByText(/Not marked yet: IX-B/)).toBeVisible();
    const people = within(list).getAllByRole("listitem");
    expect(people.map((item) => item.textContent)).toEqual([
      expect.stringMatching(/IX-A · 7.*Synthetica Ravi.*3 days in a row.*Absent/),
      expect.stringMatching(/IX-A · 9.*Synthetica Kiran.*Leave/),
    ]);
    expect(within(list).getByRole("link", { name: "Synthetica Ravi" })).toHaveAttribute(
      "href",
      expect.stringContaining(`/students/${DAY.away[0]?.student.student_id}`),
    );
    await userEvent.click(screen.getByRole("radio", { name: "Late, half day (1)" }));
    expect(within(list).getByText("Synthetica Lakshmi")).toBeVisible();
    // No section to choose here, and no import of a sheet.
    expect(screen.queryByLabelText(en.attendance.section)).toBeNull();
    expect(screen.getByRole("button", { name: t.print })).toBeVisible();
  });

  it("gives each class's strength; a class without school is not missing", async () => {
    await open();
    const table = screen.getByRole("table");
    const line = (name: string) =>
      within(within(table).getByRole("rowheader", { name }).closest("tr")!)
        .getAllByRole("cell")
        .map((cell) => cell.textContent);
    expect(line("IX-A")).toEqual(["40", "35", "1", "1", "2", "1"]);
    expect(line("IX-B")).toEqual(["38", t.notTaken]);
    expect(line("LKG-A")).toEqual(["20", t.dayOff]);
    expect(line(t.total)).toEqual(["98", "35", "1", "1", "2", "1"]);
  });
});
