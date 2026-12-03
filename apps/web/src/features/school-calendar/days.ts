"use client";

import { useTranslations } from "next-intl";
import { useCallback, useMemo, useState } from "react";
import type { DayMark } from "@/components/form/Calendar";
import { listAll, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { weekdayOf } from "@/lib/days";
import { useSchoolCalendar, type SchoolCalendar } from "./data";

/** GET /academic-years/{id}/calendar needs this (docs/09). */
const CALENDAR_READ = "student.read_basic";

/**
 * Which days the school does not work, from its own calendar (FT-06): the whole school's
 * holidays and vacations by name, its weekly holidays and Saturdays off quietly. A day marked as
 * an extra working day is not closed. Days outside the year, and a calendar that was never set
 * up, say nothing. A holiday of one class only is left out: the field is not about a class.
 */
export function dayMarks(
  calendar: SchoolCalendar,
  text: { weeklyOff: string; saturdayOff: string },
): (day: string) => DayMark | null {
  const entries = calendar.entries.filter((entry) => entry.class_id === null);
  return (day) => {
    if (!calendar.set_up || day < calendar.starts_on || day > calendar.ends_on) return null;
    const on = entries.filter((entry) => entry.starts_on <= day && day <= entry.ends_on);
    if (on.some((entry) => entry.kind === "working_day")) return null;
    const holiday = on[0];
    if (holiday) return { kind: "closed", label: holiday.name };
    const weekday = weekdayOf(day);
    if (calendar.weekly_off.includes(weekday)) {
      return { kind: "closed", label: text.weeklyOff, quiet: true };
    }
    const nth = Math.ceil(Number(day.slice(8)) / 7);
    if (weekday === 5 && calendar.saturdays_off.includes(nth)) {
      return { kind: "closed", label: text.saturdayOff, quiet: true };
    }
    return null;
  };
}

/**
 * Holidays and closed days for a `DateField`'s calendar: `<DateField {...useSchoolDays()} />`.
 * Nothing is asked of the API until a calendar is opened; without the right to read the school
 * calendar, or when it cannot be loaded, the calendar simply shows no marks.
 */
export function useSchoolDays() {
  const t = useTranslations("formKit.date");
  const [wanted, setWanted] = useState(false);
  const data = useCurrentCalendar(wanted);
  const dayMark = useMemo(
    () =>
      data
        ? dayMarks(data, { weeklyOff: t("weeklyOff"), saturdayOff: t("saturdayOff") })
        : undefined,
    [data, t],
  );
  const onCalendarOpen = useCallback(() => setWanted(true), []);
  return { dayMark, onCalendarOpen };
}

/** The current year's school calendar; null until it is here, or when it may not be read. */
export function useCurrentCalendar(wanted: boolean): SchoolCalendar | null {
  const api = useBffClient("staff");
  const can = useStaffCan();
  const allowed = can(CALENDAR_READ);
  const years = useApiQuery(
    ["staff", "academic-years"],
    () =>
      listAll((cursor) =>
        unwrap(
          api.GET("/api/v1/academic-years", {
            params: { query: { limit: 200, ...(cursor ? { cursor } : {}) } },
          }),
        ),
      ),
    { enabled: wanted && allowed },
  );
  const current =
    years.status === "ready" ? (years.data.find((year) => year.is_current)?.id ?? null) : null;
  const calendar = useSchoolCalendar(wanted ? current : null);
  return calendar.status === "ready" ? calendar.data : null;
}
