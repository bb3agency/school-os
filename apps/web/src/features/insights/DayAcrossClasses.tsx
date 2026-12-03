"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Link } from "@/i18n/navigation";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { useDayAcross, type DayAcross } from "./data";
import { LoadGate } from "./parts";

type Section = DayAcross["sections"][number];
type Away = DayAcross["away"][number];
type Show = "absent" | "other" | "all";

const SHOWN: Record<Show, readonly Away["status"][]> = {
  absent: ["absent", "leave"],
  other: ["late", "half_day"],
  all: ["absent", "leave", "late", "half_day"],
};
const COUNTS = ["students", "present", "late", "half_day", "absent", "leave"] as const;

/** In school today: late children and the ones here for half the day are counted as come. */
function came(rows: readonly Section[]): number {
  return rows.reduce((sum, row) => sum + row.present + row.late + row.half_day, 0);
}

/** A class with nobody marked: a holiday when the calendar says so, else still to be taken. */
function notTaken(row: Section): boolean {
  return row.students > 0 && row.not_marked === row.students;
}

function AwayList({ away, show }: { away: readonly Away[]; show: Show }) {
  const t = useTranslations("attendance.across");
  const ts = useTranslations("attendance.status");
  const ta = useTranslations("attendance");
  const canOpen = useStaffCan()("student.read_basic");
  const rows = away.filter((row) => SHOWN[show].includes(row.status));
  if (rows.length === 0) return <p className="text-sm text-ink-muted">{t("nobody")}</p>;
  return (
    <ul
      aria-label={t("awayTitle")}
      className="divide-y divide-border border-y border-border max-sm:-mx-4 sm:rounded-xl sm:border-x print:rounded-none"
    >
      {rows.map((row) => (
        <li
          key={row.student.student_id}
          className="flex break-inside-avoid items-center justify-between gap-4 px-4 py-2 print:px-2 print:py-1"
        >
          <span className="flex min-w-0 items-baseline gap-x-3 max-sm:flex-col">
            <span className="num w-20 shrink-0 text-sm text-ink-muted max-sm:order-last max-sm:w-auto">
              {t("classRoll", { section: row.section_label, roll: row.student.roll_no ?? "—" })}
              {row.days_in_a_row > 1 ? (
                <span className="text-ink sm:hidden print:hidden">
                  {" · "}
                  {t("inARow", { count: row.days_in_a_row })}
                </span>
              ) : null}
            </span>
            <span className="min-w-0 font-semibold break-words text-ink">
              {canOpen ? (
                <Link
                  href={`/students/${row.student.student_id}`}
                  className="underline-offset-4 hover:underline pointer-coarse:inline-block pointer-coarse:py-3 pointer-coarse:-my-3"
                >
                  {row.student.full_name ?? ta("unnamed")}
                </Link>
              ) : (
                (row.student.full_name ?? ta("unnamed"))
              )}
            </span>
          </span>
          <span className="flex shrink-0 items-center gap-2 text-sm">
            {row.days_in_a_row > 1 ? (
              <span className="num text-ink max-sm:hidden print:inline">
                {t("inARow", { count: row.days_in_a_row })}
              </span>
            ) : null}
            <Pill variant={row.status === "absent" ? "negative" : "tag"}>{ts(row.status)}</Pill>
          </span>
        </li>
      ))}
    </ul>
  );
}

function Strength({ rows }: { rows: readonly Section[] }) {
  const t = useTranslations("attendance.across");
  const total = (key: (typeof COUNTS)[number]) => rows.reduce((sum, row) => sum + row[key], 0);
  return (
    <TableScroll label={t("strengthTitle")}>
      <Table density="compact" stickyFirstColumn>
        <THead>
          <Tr>
            <Th>{t("class")}</Th>
            {COUNTS.map((key) => (
              <Th key={key} numeric>
                {t(`counts.${key}`)}
              </Th>
            ))}
          </Tr>
        </THead>
        <TBody>
          {rows.map((row) => (
            <Tr key={row.section_id}>
              <Th scope="row" className="text-ink">
                {row.label}
              </Th>
              <Td numeric>{row.students}</Td>
              {notTaken(row) ? (
                <Td colSpan={COUNTS.length - 1} className="text-ink-muted">
                  {row.working === false ? t("dayOff") : t("notTaken")}
                </Td>
              ) : (
                COUNTS.slice(1).map((key) => (
                  <Td key={key} numeric>
                    {row[key]}
                  </Td>
                ))
              )}
            </Tr>
          ))}
        </TBody>
        <tfoot className="border-t border-border font-semibold">
          <Tr>
            <Th scope="row" className="text-ink">
              {t("total")}
            </Th>
            {COUNTS.map((key) => (
              <Td key={key} numeric>
                {total(key)}
              </Td>
            ))}
          </Tr>
        </tfoot>
      </Table>
    </TableScroll>
  );
}

/**
 * The day across classes (FR-FIT-084): what the office writes every morning. How many of the roll
 * came, which classes have not been marked, who to ask after (with the days absent in a row) and
 * the strength of each class. Prints on one A4 for the principal's table or the board outside.
 */
export function DayAcrossClasses({ date }: { date: string }) {
  const t = useTranslations("attendance.across");
  const data = useDayAcross(date, true);
  const [show, setShow] = useState<Show>("absent");
  return (
    <LoadGate data={data}>
      {(day) => {
        const rows = day.sections.filter((row) => row.students > 0);
        const taken = rows.filter((row) => !notTaken(row));
        const missing = rows.filter((row) => notTaken(row) && row.working !== false);
        const count = (show: Show) =>
          day.away.filter((row) => SHOWN[show].includes(row.status)).length;
        return (
          <div className="space-y-5">
            <Card title={t("title", { date: formatDate(day.on_date) ?? day.on_date })}>
              <div className="space-y-4">
                <p className="hidden font-semibold print:block">{day.school_name}</p>
                {taken.length > 0 ? (
                  <p className="text-base text-ink">
                    {t.rich("came", {
                      came: came(taken),
                      roll: taken.reduce((sum, row) => sum + row.students, 0),
                      b: (chunks) => <b className="num font-semibold">{chunks}</b>,
                    })}
                  </p>
                ) : null}
                {missing.length > 0 ? (
                  <Alert tone="warning">
                    {t("missing", {
                      count: missing.length,
                      classes: missing.map((row) => row.label).join(", "),
                    })}
                  </Alert>
                ) : rows.length > 0 && taken.length === 0 ? (
                  <p className="text-sm text-ink-muted">{t("allOff")}</p>
                ) : null}
                <div data-print="hide">
                  <SegmentedControl
                    legend={t("show")}
                    value={show}
                    onValueChange={(value) => setShow(value as Show)}
                    options={(["absent", "other", "all"] as const).map((value) => ({
                      value,
                      label: t(`shows.${value}`, { count: count(value) }),
                    }))}
                  />
                </div>
                <AwayList away={day.away} show={show} />
              </div>
            </Card>
            <Card title={t("strengthTitle")}>
              <Strength rows={rows} />
            </Card>
          </div>
        );
      }}
    </LoadGate>
  );
}
