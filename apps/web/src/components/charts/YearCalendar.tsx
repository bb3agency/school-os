"use client";

/**
 * A year at a glance, laid out like the paper attendance register: one row a month, one box a
 * day. For a child's attendance, or a class's share present each day.
 * The idea is Arc's activity heatmap (uiarc.dev, MIT; see ./LICENSE-arc); the register layout,
 * the shapes and the table are SchoolOS's own.
 *
 *   <YearCalendar title="Attendance day by day" summary="142 of 150 days attended."
 *     months={["2026-06", …]} keys={KEYS} days={{ "2026-06-12": "absent" }} />
 *
 * Each key has a look that differs in shape and in lightness, not only in colour, so it reads
 * for a colour-blind teacher and on a black-and-white printer. Days without an entry (Sundays,
 * holidays, not marked) stay an empty outline: nothing is guessed.
 */

import { useLocale, useTranslations } from "next-intl";
import type { Locale } from "@/i18n/routing";
import { formatCount, formatDate } from "@/lib/format";
import { ChartFrame, ChartLegend, type ChartFrameProps } from "./ChartFrame";
import { Readout, usePlotPointer, usePlotWidth } from "./plot";

/**
 * `quiet`: the usual day, pale (present). `strong`: what the eye must find, solid with a cross
 * (absent). `half`: half filled (late). `ring`: an outline with a dot (leave). `step1` to
 * `step4`: from pale to dark for one amount (share present, number of absentees).
 */
export type DayLook =
  "quiet" | "strong" | "half" | "corner" | "ring" | "step1" | "step2" | "step3" | "step4";

export interface DayKey {
  id: string;
  label: string;
  look: DayLook;
  /** List this key's dates in the table, not only how many (the days someone asks about). */
  listDates?: boolean;
}

export interface YearCalendarProps extends Omit<
  ChartFrameProps,
  "table" | "legend" | "children" | "isEmpty"
> {
  /** `YYYY-MM`, in the order shown (an Indian school year starts in June). */
  months: readonly string[];
  keys: readonly DayKey[];
  /** `YYYY-MM-DD` → the id of a key. */
  days: Readonly<Record<string, string>>;
}

const DAYS = 31;
const HEAD = 18;
const LABEL = 44;
const GAP = 2;
const MARKED_DAYS = new Set([1, 5, 10, 15, 20, 25, 30]);

/** Days in `YYYY-MM`. */
export function daysIn(month: string): number {
  const [year, number] = month.split("-").map(Number);
  return new Date(Date.UTC(year ?? 1970, number ?? 1, 0)).getUTCDate();
}

function iso(month: string, day: number): string {
  return `${month}-${String(day).padStart(2, "0")}`;
}

/** One box, drawn the same in the grid and in the key. */
export function DayMark({
  x = 0,
  y = 0,
  size,
  look,
}: {
  x?: number;
  y?: number;
  size: number;
  look: DayLook | null;
}) {
  const r = Math.min(3, size / 4);
  const box = { x, y, width: size, height: size, rx: r };
  if (look === null) {
    return (
      <rect
        x={x + 0.5}
        y={y + 0.5}
        width={size - 1}
        height={size - 1}
        rx={r}
        fill="none"
        className="stroke-border"
      />
    );
  }
  if (look === "quiet") return <rect {...box} className="fill-chart-1" fillOpacity={0.22} />;
  if (look === "strong") {
    const p = size * 0.28;
    return (
      <>
        <rect {...box} className="fill-danger" />
        <path
          d={`M${x + p},${y + p}L${x + size - p},${y + size - p}M${x + size - p},${y + p}L${x + p},${y + size - p}`}
          className="stroke-white"
          strokeWidth={Math.max(1, size / 9)}
          strokeLinecap="round"
        />
      </>
    );
  }
  if (look === "half") {
    return (
      <>
        <rect {...box} className="fill-chart-2" fillOpacity={0.25} />
        <path
          d={`M${x + size},${y + r}V${y + size - r}Q${x + size},${y + size} ${x + size - r},${y + size}H${x + r}Z`}
          className="fill-chart-2"
        />
      </>
    );
  }
  if (look === "corner") {
    return (
      <>
        <rect {...box} className="fill-chart-1" fillOpacity={0.22} />
        <path
          d={`M${x},${y + r}V${y + size - r}Q${x},${y + size} ${x + r},${y + size}H${x + size - r}Z`}
          className="fill-chart-1"
        />
      </>
    );
  }
  if (look === "ring") {
    return (
      <>
        <rect
          x={x + 0.75}
          y={y + 0.75}
          width={size - 1.5}
          height={size - 1.5}
          rx={r}
          strokeWidth={1.5}
          className="fill-surface stroke-chart-4"
        />
        <circle cx={x + size / 2} cy={y + size / 2} r={size / 6} className="fill-chart-4" />
      </>
    );
  }
  const step = { step1: 0.15, step2: 0.4, step3: 0.7, step4: 1 }[look];
  return <rect {...box} className="fill-chart-1" fillOpacity={step} />;
}

export function YearCalendar({ months, keys, days, ...frame }: YearCalendarProps) {
  const t = useTranslations("ui.chart");
  const locale = useLocale() as Locale;
  const [ref, width] = usePlotWidth();
  const cell = Math.max(7, Math.min(22, (width - LABEL) / DAYS));
  const gridWidth = cell * DAYS;
  const height = HEAD + cell * months.length;
  const looks = new Map(keys.map((key) => [key.id, key]));
  const pointer = usePlotPointer((x, y) => {
    const month = months[Math.floor(y * months.length)];
    const day = Math.floor(x * DAYS) + 1;
    if (!month || day > daysIn(month)) return null;
    return { month, day };
  });
  const active = pointer.active;
  const activeDate = active ? iso(active.month, active.day) : null;
  const monthName = (month: string, style: "short" | "long") =>
    new Intl.DateTimeFormat(locale === "te" ? "te-IN" : "en-IN", {
      month: style,
      ...(style === "long" ? { year: "numeric" as const } : {}),
      numberingSystem: "latn",
      timeZone: "UTC",
    }).format(new Date(`${month}-01T00:00:00Z`));
  const datesOf = (month: string, key: string) =>
    Array.from({ length: daysIn(month) }, (_, index) => index + 1).filter(
      (day) => days[iso(month, day)] === key,
    );

  return (
    <ChartFrame
      {...frame}
      isEmpty={!months.some((month) => keys.some((key) => datesOf(month, key.id).length > 0))}
      table={{
        columns: [t("month"), ...keys.map((key) => key.label)],
        rows: months.map((month) => ({
          id: month,
          cells: [
            monthName(month, "long"),
            ...keys.map((key) => {
              const found = datesOf(month, key.id);
              const count = formatCount(found.length, locale) ?? "0";
              return key.listDates && found.length > 0
                ? t("countWithDates", { count, dates: found.join(", ") })
                : count;
            }),
          ],
        })),
      }}
      legend={
        <ChartLegend
          items={[
            ...keys.map((key) => ({
              id: key.id,
              label: key.label,
              mark: (
                <svg viewBox="0 0 14 14" className="size-3.5 shrink-0" fill="none">
                  <DayMark size={14} look={key.look} />
                </svg>
              ),
            })),
            {
              id: "none",
              label: t("notMarked"),
              mark: (
                <svg viewBox="0 0 14 14" className="size-3.5 shrink-0" fill="none">
                  <DayMark size={14} look={null} />
                </svg>
              ),
            },
          ]}
        />
      }
    >
      <div ref={ref} className="w-full">
        <svg
          viewBox={`0 0 ${Math.max(width, LABEL + gridWidth)} ${height}`}
          width="100%"
          preserveAspectRatio="xMinYMin meet"
          fill="none"
          className="block h-auto"
        >
          {Array.from({ length: DAYS }, (_, index) => index + 1)
            .filter((day) => MARKED_DAYS.has(day))
            .map((day) => (
              <text
                key={day}
                x={LABEL + cell * (day - 0.5) - GAP / 2}
                y={HEAD - 6}
                textAnchor="middle"
                className="num fill-ink-muted text-[11px]"
              >
                {day}
              </text>
            ))}
          {months.map((month, row) => (
            <g key={month}>
              <text
                x={0}
                y={HEAD + cell * (row + 0.5) - GAP / 2}
                dy="0.34em"
                className={cell < 11 ? "fill-ink-muted text-[10px]" : "fill-ink-muted text-[11px]"}
              >
                {monthName(month, "short")}
              </text>
              {Array.from({ length: daysIn(month) }, (_, index) => {
                const key = looks.get(days[iso(month, index + 1)] ?? "");
                return (
                  <g key={index} data-day={key ? key.id : "none"}>
                    <DayMark
                      x={LABEL + cell * index}
                      y={HEAD + cell * row}
                      size={cell - GAP}
                      look={key?.look ?? null}
                    />
                  </g>
                );
              })}
            </g>
          ))}
          {active ? (
            <rect
              x={LABEL + cell * (active.day - 1) - GAP / 2}
              y={HEAD + cell * months.indexOf(active.month) - GAP / 2}
              width={cell}
              height={cell}
              rx={3}
              strokeWidth={2}
              className="stroke-ink"
            />
          ) : null}
          <rect
            x={LABEL}
            y={HEAD}
            width={gridWidth}
            height={cell * months.length}
            fill="transparent"
            data-plot=""
            {...pointer.handlers}
          />
        </svg>
        {active && activeDate ? (
          <Readout
            x={LABEL + cell * (active.day - 0.5)}
            y={HEAD + cell * (months.indexOf(active.month) + 1) + 2}
            width={width}
          >
            <p className="num text-ink-muted">{formatDate(activeDate)}</p>
            <p className="text-sm font-semibold">
              {looks.get(days[activeDate] ?? "")?.label ?? t("notMarked")}
            </p>
          </Readout>
        ) : null}
      </div>
    </ChartFrame>
  );
}
