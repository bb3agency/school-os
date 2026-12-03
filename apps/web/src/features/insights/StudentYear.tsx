"use client";

import { useLocale, useTranslations } from "next-intl";
import { LineChart } from "@/components/charts/LineChart";
import { YearCalendar, type DayKey } from "@/components/charts/YearCalendar";
import { Card } from "@/components/ui/Card";
import type { Locale } from "@/i18n/routing";
import { formatCount, formatDate } from "@/lib/format";
import type { Timeline } from "./data";

/**
 * The student's year drawn from the timeline the viewer already has (FR-UI-022, FR-UI-023): the
 * attendance register day by day and the overall marks exam by exam. No request of its own, so
 * it can show nothing the timeline API withheld: without `attendance.read` or `marks.read` there
 * are no such entries and no drawing (AA-17). Facts only, never a score (docs/02 M5).
 */

const LOOKS = {
  present: "quiet",
  late: "half",
  half_day: "corner",
  absent: "strong",
  leave: "ring",
} as const;
type Status = keyof typeof LOOKS;
const STATUSES = Object.keys(LOOKS) as Status[];

/** Every month from the first to the last with attendance, also the ones without any. */
export function monthsBetween(months: readonly string[]): string[] {
  const sorted = [...months].sort();
  const first = sorted[0];
  const last = sorted.at(-1);
  if (!first || !last) return [];
  const out: string[] = [];
  let [year = 0, month = 1] = first.split("-").map(Number);
  // A year and a half at most: the API sends twelve months.
  while (out.length < 18) {
    const id = `${year}-${String(month).padStart(2, "0")}`;
    out.push(id);
    if (id === last) break;
    month += 1;
    if (month > 12) {
      month = 1;
      year += 1;
    }
  }
  return out;
}

function AttendanceYear({ data }: { data: Timeline }) {
  const t = useTranslations("insights.yearView");
  const locale = useLocale() as Locale;
  const months = data.items.flatMap((item) => (item.attendance ? [item.attendance] : []));
  if (months.length === 0) return null;
  const days: Record<string, string> = {};
  for (const month of months) {
    // Absent from an API older than this page (a release updates one before the other).
    for (const mark of (month.marks as typeof month.marks | undefined) ?? []) {
      days[mark.on] = mark.status;
    }
  }
  if (Object.keys(days).length === 0) return null;
  const total = (key: "days" | "present" | "late" | "half_day" | "absent" | "leave") =>
    formatCount(
      months.reduce((sum, month) => sum + (month[key] ?? 0), 0),
      locale,
    ) ?? "0";
  const keys: DayKey[] = STATUSES.map((status) => ({
    id: status,
    label: t(`status.${status}`),
    look: LOOKS[status],
    listDates: status !== "present",
  }));
  return (
    <Card title={t("attendanceTitle")} className="min-w-0">
      <YearCalendar
        title={t("attendanceTitle")}
        titleHidden
        summary={t("attendanceSummary", {
          days: total("days"),
          present: total("present"),
          late: total("late"),
          absent: total("absent"),
          leave: total("leave"),
          halfDays: months.reduce((sum, month) => sum + (month.half_day ?? 0), 0),
        })}
        months={monthsBetween(months.map((month) => month.month))}
        keys={keys}
        days={days}
      />
    </Card>
  );
}

function MarksOverExams({ data }: { data: Timeline }) {
  const t = useTranslations("insights.yearView");
  const exams = data.items
    .flatMap((item) => (item.exam ? [{ ...item.exam, on: item.on }] : []))
    .sort((a, b) => a.on.localeCompare(b.on));
  const read = exams.filter((exam) => exam.percent !== null);
  const first = read[0];
  const last = read.at(-1);
  // One exam is a number, not a line; the indicator above already shows it.
  if (!first || !last || read.length < 2) return null;
  return (
    <Card title={t("marksTitle")} className="min-w-0">
      <LineChart
        title={t("marksTitle")}
        titleHidden
        summary={t("marksSummary", {
          first: first.name,
          firstPercent: String(first.percent),
          last: last.name,
          lastPercent: String(last.percent),
        })}
        pointHeader={t("exam")}
        range={[0, 100]}
        points={exams.map((exam) => ({
          id: exam.exam_id,
          label: exam.name,
          name: `${exam.name} · ${formatDate(exam.on) ?? exam.on}`,
        }))}
        series={[
          {
            id: "percent",
            label: t("overall"),
            values: exams.map((exam) => exam.percent),
            texts: exams.map((exam) => (exam.percent === null ? t("noMarks") : `${exam.percent}%`)),
          },
        ]}
      />
    </Card>
  );
}

export function StudentYear({ data }: { data: Timeline }) {
  return (
    <div className="grid gap-4 empty:hidden">
      <AttendanceYear data={data} />
      <MarksOverExams data={data} />
    </div>
  );
}
