import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DateField } from "@/components/form/DateField";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me, YEAR } from "@/test/records-fixtures";
import { renderWithIntl } from "@/test/render";
import type { SchoolCalendar } from "./data";
import { dayMarks, useSchoolDays } from "./days";

/** FR-UI-017: the school's holidays and closed days in a date's calendar. Synthetic data only. */

const entry = (
  kind: "holiday" | "vacation" | "working_day",
  name: string,
  starts_on: string,
  ends_on = starts_on,
  class_id: string | null = null,
) => ({ id: name, kind, name, starts_on, ends_on, class_id, days: 1 });

const CALENDAR = {
  academic_year_id: YEAR.id,
  starts_on: "2026-06-01",
  ends_on: "2027-04-30",
  set_up: true,
  version: 1,
  weekly_off: [6],
  saturdays_off: [2],
  entries: [
    entry("holiday", "Christmas", "2026-12-25"),
    entry("vacation", "Winter vacation", "2026-12-28", "2026-12-31"),
    entry("working_day", "Sports day", "2026-12-06"),
    entry("holiday", "Excursion", "2026-12-10", "2026-12-10", "class-7"),
  ],
} as unknown as SchoolCalendar;

const TEXT = { weeklyOff: "Weekly holiday", saturdayOff: "Saturday off" };

let stub: BffStub;
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-03T06:00:00Z") });
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([{ ...YEAR, is_current: true }]);
  stub.routes[`GET /bff/api/v1/academic-years/${YEAR.id}/calendar`] = () => Response.json(CALENDAR);
});
afterEach(() => {
  uninstallBffStub();
  vi.useRealTimers();
});

describe("FR-UI-017 closed days in the calendar", () => {
  it("names holidays, marks the weekly pattern quietly, and knows the exceptions", () => {
    const mark = dayMarks(CALENDAR, TEXT);
    expect(mark("2026-12-25")).toEqual({ kind: "closed", label: "Christmas" });
    expect(mark("2026-12-29")?.label).toBe("Winter vacation");
    expect(mark("2026-12-13")).toEqual({ kind: "closed", label: "Weekly holiday", quiet: true });
    expect(mark("2026-12-12")?.label).toBe("Saturday off");
    expect(mark("2026-12-05")).toBeNull();
    // An extra working Sunday, one class's holiday, and days outside the year.
    expect(mark("2026-12-06")).toBeNull();
    expect(mark("2026-12-10")).toBeNull();
    expect(mark("2027-05-02")).toBeNull();
    expect(dayMarks({ ...CALENDAR, set_up: false }, TEXT)("2026-12-25")).toBeNull();
  });

  function Field() {
    return <DateField label="Next follow-up" {...useSchoolDays()} />;
  }

  it("asks for the school calendar only when a calendar is opened", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.read_basic"]));
    const user = userEvent.setup();
    renderWithIntl(<Field />);
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
    expect(stub.callsTo("GET /bff/api/v1/academic-years")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Open the calendar" }));
    const panel = screen.getByRole("dialog");
    expect(
      await within(panel).findByRole("button", { name: /25 December.*Christmas/ }),
    ).toBeVisible();
  });

  it("shows a plain calendar to someone who may not read the school calendar", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me([]));
    const user = userEvent.setup();
    renderWithIntl(<Field />);
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
    await user.click(screen.getByRole("button", { name: "Open the calendar" }));
    expect(screen.getByRole("button", { name: /25 December/ })).toBeVisible();
    expect(stub.callsTo("GET /bff/api/v1/academic-years")).toHaveLength(0);
  });
});
