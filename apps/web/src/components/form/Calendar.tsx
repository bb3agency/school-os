"use client";

/*
 * The month grid behind `DateField`. Idea and keyboard after Arc's `calendar` (uiarc.dev, MIT,
 * ./LICENSE-arc), rewritten for SchoolOS: Indian days, school holidays and closed days, month
 * and year boxes (a birth date is 40 years back), no sliding months.
 */

import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Icon } from "@/components/ui/Icon";
import type { Locale } from "@/i18n/routing";
import { cn } from "@/lib/cn";
import { addDays, addMonths, monthOf, monthWeeks, todayInIndia, weekdayOf } from "@/lib/days";
import { formatMonth } from "@/lib/format";

/** Why a day stands out: shown as a mark, said with the day, and written under the grid. */
export interface DayMark {
  /** `closed`: the school does not work (Sunday, holiday, vacation). `note`: something is on. */
  kind: "closed" | "note";
  /** "Independence Day", "Weekly holiday". */
  label: string;
  /** Not worth a line under the grid (every Sunday). */
  quiet?: boolean;
}

export interface CalendarProps {
  /** The chosen day, or "". */
  value: string;
  onSelect: (day: string) => void;
  min?: string | undefined;
  max?: string | undefined;
  /** Holidays and closed days (`useSchoolDays`). A marked day can still be chosen. */
  dayMark?: ((day: string) => DayMark | null) | undefined;
  /** Names the grid ("Next follow-up"). */
  label: string;
}

const navButton =
  "inline-flex size-8 items-center justify-center rounded-md text-ink-muted hover:bg-surface-muted hover:text-ink disabled:opacity-40 pointer-coarse:size-11";
const pickBox =
  "min-h-8 cursor-pointer rounded-md border border-transparent bg-transparent px-1 text-sm font-semibold text-ink hover:bg-surface-muted pointer-coarse:min-h-11";

/**
 * One month, Monday first. Arrows move a day or a week, Home and End to the ends of the week,
 * Page Up and Page Down a month (with Shift a year), Enter or Space chooses. Days outside
 * `min`/`max` are read out as not available and cannot be chosen. Focus starts on the chosen
 * day, or today.
 */
export function Calendar({ value, onSelect, min, max, dayMark, label }: CalendarProps) {
  const t = useTranslations("formKit.date");
  const locale = useLocale() as Locale;
  const today = todayInIndia();
  const hold = (day: string) => (min && day < min ? min : max && day > max ? max : day);
  const [focus, setFocus] = useState(() => hold(value || today));
  const moved = useRef(true);
  const grid = useRef<HTMLDivElement>(null);
  const month = monthOf(focus);
  const weeks = useMemo(() => monthWeeks(month), [month]);

  const names = useMemo(() => {
    const format = (width: "short" | "long", day: string) =>
      new Intl.DateTimeFormat(locale === "te" ? "te-IN" : "en-IN", {
        weekday: width,
        timeZone: "UTC",
      }).format(new Date(`${day}T00:00:00Z`));
    // 2024-01-01 was a Monday.
    return Array.from({ length: 7 }, (_, index) => {
      const day = addDays("2024-01-01", index);
      return { short: format("short", day), long: format("long", day) };
    });
  }, [locale]);
  const longDay = useMemo(
    () =>
      new Intl.DateTimeFormat(locale === "te" ? "te-IN" : "en-IN", {
        weekday: "long",
        day: "numeric",
        month: "long",
        year: "numeric",
        numberingSystem: "latn",
        timeZone: "UTC",
      }),
    [locale],
  );

  // The keyboard (and opening) moves focus to the day; the month boxes keep their own.
  useEffect(() => {
    if (!moved.current) return;
    moved.current = false;
    grid.current?.querySelector<HTMLElement>(`[data-day="${focus}"]`)?.focus();
  }, [focus]);

  const go = (day: string) => {
    moved.current = true;
    setFocus(hold(day));
  };
  const show = (by: number) => setFocus(hold(addMonths(focus, by)));

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, day: string) => {
    const moves: Record<string, () => string> = {
      ArrowLeft: () => addDays(day, -1),
      ArrowRight: () => addDays(day, 1),
      ArrowUp: () => addDays(day, -7),
      ArrowDown: () => addDays(day, 7),
      Home: () => addDays(day, -weekdayOf(day)),
      End: () => addDays(day, 6 - weekdayOf(day)),
      PageUp: () => addMonths(day, event.shiftKey ? -12 : -1),
      PageDown: () => addMonths(day, event.shiftKey ? 12 : 1),
    };
    const next = moves[event.key];
    if (!next) return;
    event.preventDefault();
    go(next());
  };

  const year = Number(focus.slice(0, 4));
  const thisYear = Number(today.slice(0, 4));
  const firstYear = Math.min(year, min ? Number(min.slice(0, 4)) : thisYear - 80);
  const lastYear = Math.max(year, max ? Number(max.slice(0, 4)) : thisYear + 10);
  const notes = weeks
    .flat()
    .filter((day) => monthOf(day) === month)
    .flatMap((day) => {
      const mark = dayMark?.(day);
      return mark && !mark.quiet ? [{ day, label: mark.label }] : [];
    })
    // A vacation is one line, not thirty.
    .reduce<{ from: string; to: string; label: string }[]>((lines, { day, label: text }) => {
      const last = lines.at(-1);
      if (last && last.label === text && addDays(last.to, 1) === day) last.to = day;
      else lines.push({ from: day, to: day, label: text });
      return lines;
    }, []);

  return (
    <div className="select-none">
      <div className="mb-2 flex items-center justify-between gap-1">
        <button
          type="button"
          className={navButton}
          aria-label={t("previousMonth")}
          disabled={min !== undefined && `${month}-01` <= min}
          onClick={() => show(-1)}
        >
          <Icon name="chevronLeft" className="size-4" />
        </button>
        <div className="flex items-center gap-1">
          <select
            aria-label={t("month")}
            className={pickBox}
            value={month.slice(5)}
            onChange={(event) =>
              setFocus(hold(addMonths(focus, Number(event.target.value) - Number(month.slice(5)))))
            }
          >
            {Array.from({ length: 12 }, (_, index) => {
              const number = String(index + 1).padStart(2, "0");
              return (
                <option
                  key={number}
                  value={number}
                  disabled={
                    (min !== undefined && `${year}-${number}-31` < min) ||
                    (max !== undefined && `${year}-${number}-01` > max)
                  }
                >
                  {formatMonth(`2024-${number}`, locale).replace(/\s*2024\s*/, "")}
                </option>
              );
            })}
          </select>
          <select
            aria-label={t("year")}
            className={cn(pickBox, "num")}
            value={year}
            onChange={(event) =>
              setFocus(hold(addMonths(focus, (Number(event.target.value) - year) * 12)))
            }
          >
            {Array.from({ length: lastYear - firstYear + 1 }, (_, index) => (
              <option key={index} value={lastYear - index}>
                {lastYear - index}
              </option>
            ))}
          </select>
        </div>
        <button
          type="button"
          className={navButton}
          aria-label={t("nextMonth")}
          disabled={max !== undefined && addMonths(`${month}-01`, 1) > max}
          onClick={() => show(1)}
        >
          <Icon name="chevronRight" className="size-4" />
        </button>
      </div>
      <div
        ref={grid}
        role="grid"
        aria-label={`${label}, ${formatMonth(month, locale)}`}
        className="space-y-px"
      >
        <div role="row" className="grid grid-cols-7 gap-px">
          {names.map((name) => (
            <span
              key={name.long}
              role="columnheader"
              aria-label={name.long}
              className="pb-1 text-center text-xs font-normal text-ink-muted"
            >
              {name.short}
            </span>
          ))}
        </div>
        {weeks.map((week) => (
          <div key={week[0]} role="row" className="grid grid-cols-7 gap-px">
            {week.map((day) => {
              if (monthOf(day) !== month) return <span key={day} role="gridcell" />;
              const off = (min !== undefined && day < min) || (max !== undefined && day > max);
              const chosen = day === value;
              const mark = dayMark?.(day) ?? null;
              return (
                <span key={day} role="gridcell" aria-selected={chosen}>
                  <button
                    type="button"
                    data-day={day}
                    tabIndex={day === focus ? 0 : -1}
                    aria-label={[
                      longDay.format(new Date(`${day}T00:00:00Z`)),
                      day === today ? t("todayMark") : null,
                      mark?.label,
                    ]
                      .filter(Boolean)
                      .join(", ")}
                    aria-current={day === today ? "date" : undefined}
                    aria-disabled={off || undefined}
                    onClick={() => {
                      if (off) return;
                      setFocus(day);
                      onSelect(day);
                    }}
                    onKeyDown={(event) => onKeyDown(event, day)}
                    className={cn(
                      "num relative flex h-8 w-full items-center justify-center rounded-md text-sm pointer-coarse:h-11",
                      "aria-disabled:cursor-not-allowed aria-disabled:line-through aria-disabled:opacity-60",
                      chosen
                        ? "bg-accent font-semibold text-on-accent"
                        : mark?.kind === "closed"
                          ? "bg-surface-sunken text-ink-muted hover:bg-surface-hover"
                          : "text-ink hover:bg-surface-muted",
                      day === today && !chosen && "border border-accent font-semibold",
                    )}
                  >
                    {Number(day.slice(8))}
                    {mark && !mark.quiet ? (
                      <span
                        aria-hidden="true"
                        className="absolute bottom-1 size-1 rounded-full bg-current"
                      />
                    ) : null}
                  </button>
                </span>
              );
            })}
          </div>
        ))}
      </div>
      {notes.length > 0 ? (
        <ul className="mt-2 max-h-24 space-y-0.5 overflow-y-auto border-t border-border pt-2 text-xs text-ink-muted">
          {notes.map((note) => (
            <li key={note.from} className="flex gap-2">
              <span className="num shrink-0 font-semibold text-ink">
                {Number(note.from.slice(8))}
                {note.to === note.from ? "" : `–${Number(note.to.slice(8))}`}
              </span>
              <span className="min-w-0 break-anywhere">{note.label}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
