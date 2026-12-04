"use client";

import { useLocale, useTranslations } from "next-intl";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { cn } from "@/lib/cn";
import { formatDate } from "@/lib/format";
import { registerDays, REGISTER_CODE, useAttendanceMonth, type AttendanceMonth } from "./data";
import { LoadGate } from "./parts";

type Row = AttendanceMonth["students"][number];

/** The current month and the 11 before it, as `YYYY-MM` (a select: `<input type="month">` is not Baseline). */
export function recentMonths(today: string, count = 12): string[] {
  const year = Number(today.slice(0, 4));
  const month = Number(today.slice(5, 7));
  return Array.from({ length: count }, (_, back) => {
    const index = year * 12 + (month - 1) - back;
    return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
  });
}

export function monthLabel(value: string, locale: string): string {
  const date = new Date(`${value}-01T00:00:00Z`);
  return new Intl.DateTimeFormat(locale, {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

/** Days present this month as the paper register totals them: late is present, a half day is ½. */
export function daysPresent(row: Row): number {
  const c = row.counts;
  return (c.present ?? 0) + (c.late ?? 0) + (c.half_day ?? 0) / 2;
}

/** Days absent this month: absent, on leave and the missed half of a half day. */
export function daysAway(row: Row): number {
  const c = row.counts;
  return (c.absent ?? 0) + (c.leave ?? 0) + (c.half_day ?? 0) / 2;
}

/** Children in class that day (a late or half-day child came) and the ones who did not. */
export function dayTotals(rows: readonly Row[], day: string): { came: number; away: number } {
  let came = 0;
  let away = 0;
  for (const row of rows) {
    const status = row.days[day];
    if (status === "absent" || status === "leave") away += 1;
    else if (status) came += 1;
  }
  return { came, away };
}

/**
 * Days that were marked and are a day off in the school calendar now: the marks stay on the sheet
 * and count in no total (FR-QA5-060).
 */
export function daysOff(
  register: Pick<AttendanceMonth, "calendar_set" | "working_days" | "school_days">,
): Set<string> {
  if (!register.calendar_set) return new Set();
  const working = new Set(register.working_days);
  return new Set(register.school_days.filter((day) => !working.has(day)));
}

/**
 * The month register (students × school days), printable on A4 landscape (FR-ATT-003), with what
 * the teacher adds up by hand at the end of every month (FR-FIT-083): days present and absent per
 * child, the year's total up to this month with its percentage, and the children present and
 * absent per day at the foot. The card title names the section and the month in words (XA-02);
 * the school's name and the signature lines are on the paper only.
 */
export function MonthRegister({ section, month }: { section: string; month: string }) {
  const t = useTranslations("attendance");
  const locale = useLocale();
  const data = useAttendanceMonth(section, month, true);
  const monthName = monthLabel(month, locale);
  return (
    <Card
      title={
        data.status === "ready"
          ? t("monthTable", { section: data.data.section.label, month: monthName })
          : t("monthTitle", { month: monthName })
      }
    >
      <LoadGate data={data}>
        {(register) =>
          register.students.length === 0 ? (
            <EmptyState icon="users" title={t("emptyTitle")} body={t("emptyBody")} />
          ) : (
            <div className="space-y-3 print:space-y-1.5">
              <p className="flex flex-wrap justify-between gap-x-6 text-sm text-ink-muted">
                <span className="hidden font-semibold text-ink print:inline">
                  {register.school_name}
                </span>
                <span>
                  {t("schoolDays", {
                    count: register.school_days.length - daysOff(register).size,
                  })}
                </span>
              </p>
              <Register register={register} monthName={monthName} />
              <p className="text-xs text-ink-subtle">
                {t("legend")}
                {daysOff(register).size > 0 ? ` ${t("dayOffLegend")}` : null}
              </p>
              <div className="hidden justify-between gap-8 break-inside-avoid pt-8 text-sm print:flex">
                <span>{t("signTeacher")}</span>
                <span>{t("signHead")}</span>
              </div>
            </div>
          )
        }
      </LoadGate>
    </Card>
  );
}

function Register({ register, monthName }: { register: AttendanceMonth; monthName: string }) {
  const t = useTranslations("attendance");
  const days = register.school_days;
  const off = daysOff(register);
  // Without a school calendar nobody knows the year's working days: the total is days present.
  const toDate = register.students.some((row) => row.to_date);
  const withCalendar = register.students.some((row) => row.to_date?.working_days);
  const totals = days.map((day) => dayTotals(register.students, day));
  return (
    <TableScroll label={t("monthTable", { section: register.section.label, month: monthName })}>
      <Table density="compact" data-print="register">
        <THead>
          <Tr>
            <Th>{t("columns.roll")}</Th>
            <Th className="register-name">{t("columns.student")}</Th>
            {days.map((day) => (
              <Th key={day}>
                <span className="font-mono text-xs">{day.slice(8, 10)}</span>
                {off.has(day) ? (
                  <span className="block font-mono text-xs">
                    <span aria-hidden="true">H</span>
                    <span className="sr-only">{t("dayOff")}</span>
                  </span>
                ) : null}
              </Th>
            ))}
            <Th numeric>{t("columns.present")}</Th>
            <Th numeric>{t("columns.absent")}</Th>
            {toDate ? <Th numeric>{t("columns.toDate")}</Th> : null}
            {withCalendar ? <Th numeric>{t("columns.percent")}</Th> : null}
          </Tr>
        </THead>
        <TBody>
          {register.students.map((row) => {
            const year = row.to_date;
            return (
              <Tr key={row.student.student_id}>
                <Td>
                  <span className="font-mono">{row.student.roll_no ?? "—"}</span>
                </Td>
                <Td className="register-name">
                  {row.student.full_name ?? t("unnamed")}
                  {row.left_on ? (
                    // FR-ATT-095: printed too, so the paper register says why the row stops.
                    <span className="block text-xs text-ink-muted">
                      {t("leftOn", { date: formatDate(row.left_on) ?? row.left_on })}
                    </span>
                  ) : null}
                </Td>
                {days.map((day) => {
                  const status = row.days[day];
                  return (
                    <Td key={day}>
                      <span
                        className={cn("font-mono text-xs", off.has(day) && "line-through")}
                        aria-hidden="true"
                      >
                        {status ? REGISTER_CODE[status] : ""}
                      </span>
                      {status ? <span className="sr-only">{t(`status.${status}`)}</span> : null}
                    </Td>
                  );
                })}
                <Td numeric>{registerDays(daysPresent(row))}</Td>
                <Td numeric>{registerDays(daysAway(row))}</Td>
                {toDate ? (
                  <Td numeric>
                    {year
                      ? year.working_days
                        ? t("ofDays", {
                            present: registerDays(year.days_present),
                            days: year.working_days,
                          })
                        : registerDays(year.days_present)
                      : "—"}
                  </Td>
                ) : null}
                {withCalendar ? (
                  <Td numeric>
                    {year?.working_days
                      ? `${Math.round((year.days_present * 1000) / year.working_days) / 10}%`
                      : "—"}
                  </Td>
                ) : null}
              </Tr>
            );
          })}
        </TBody>
        <tfoot className="border-t border-border">
          {(["came", "away"] as const).map((key) => (
            <Tr key={key}>
              <Th scope="row" colSpan={2} className="text-ink">
                {t(`footer.${key}`)}
              </Th>
              {totals.map((total, index) => (
                <Td key={days[index]}>
                  <span className="num text-xs">
                    {total.came + total.away === 0 || off.has(days[index] ?? "") ? "" : total[key]}
                  </span>
                </Td>
              ))}
              <Td colSpan={2 + (toDate ? 1 : 0) + (withCalendar ? 1 : 0)} />
            </Tr>
          ))}
        </tfoot>
      </Table>
    </TableScroll>
  );
}
