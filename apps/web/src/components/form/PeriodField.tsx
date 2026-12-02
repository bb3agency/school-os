"use client";

import { useTranslations } from "next-intl";
import { useId, type ReactNode } from "react";
import { Select } from "@/components/ui/Select";
import { Label } from "@/components/ui/Label";
import { cn } from "@/lib/cn";
import { addDays, monthEnd, monthOf, shiftMonth, weekdayOf } from "@/lib/days";
import { DateField } from "./DateField";

export interface Period {
  from: string;
  to: string;
}

/** The periods an office asks for, all from the school's "today" (from the API where it gives one). */
export const QUICK_PERIODS = [
  "today",
  "yesterday",
  "week",
  "month",
  "lastMonth",
  "financialYear",
] as const;
export type QuickPeriod = (typeof QUICK_PERIODS)[number];

/** The days of a quick period. Weeks start on Monday, the financial year on 1 April. */
export function quickPeriod(id: QuickPeriod, today: string): Period {
  switch (id) {
    case "today":
      return { from: today, to: today };
    case "yesterday":
      return { from: addDays(today, -1), to: addDays(today, -1) };
    case "week":
      return { from: addDays(today, -weekdayOf(today)), to: today };
    case "month":
      return { from: `${monthOf(today)}-01`, to: today };
    case "lastMonth": {
      const month = shiftMonth(monthOf(today), -1);
      return { from: `${month}-01`, to: monthEnd(month) };
    }
    case "financialYear": {
      const year = Number(today.slice(0, 4)) - (today.slice(5, 7) < "04" ? 1 : 0);
      return { from: `${year}-04-01`, to: today };
    }
  }
}

/**
 * From one day to another, for reports and lists: the usual periods in one box, or two dates.
 * Idea after Arc's `date-range-picker` (uiarc.dev, MIT, ./LICENSE-arc); two typed dates and a
 * select instead of a two-click calendar, because typing both is faster and works everywhere.
 *
 * ```tsx
 * <PeriodField legend={t("period")} today={info.today} value={period} onValueChange={setPeriod} />
 * ```
 *
 * Says so when the first day is after the last one; the caller still asks the API only for a
 * complete period (`from && to && from <= to`).
 */
export function PeriodField({
  legend,
  today,
  value,
  onValueChange,
  quick = QUICK_PERIODS,
  max,
  min,
  fromLabel,
  toLabel,
  note,
  className,
}: {
  /** Names the group ("Report period"); read by screen readers. */
  legend: string;
  /** Today in India, from the API when the screen has it. */
  today: string;
  value: Period;
  onValueChange: (period: Period) => void;
  /** Which quick periods to offer. */
  quick?: readonly QuickPeriod[];
  min?: string;
  /** Last day that can be chosen; today when omitted. */
  max?: string;
  fromLabel?: string;
  toLabel?: string;
  note?: ReactNode;
  className?: string;
}) {
  const t = useTranslations("formKit.period");
  const id = useId();
  const last = max ?? today;
  const current = quick.find((item) => {
    const period = quickPeriod(item, today);
    return period.from === value.from && period.to === value.to;
  });
  const reversed = value.from !== "" && value.to !== "" && value.from > value.to;
  return (
    <fieldset className={cn("min-w-0", className)}>
      <legend className="sr-only">{legend}</legend>
      <div className="flex flex-wrap items-start gap-x-4 gap-y-3">
        <div className="w-44 space-y-1 max-sm:w-full">
          <Label htmlFor={`${id}-quick`}>{t("quick")}</Label>
          <Select
            id={`${id}-quick`}
            value={current ?? ""}
            onChange={(event) => {
              const next = quick.find((item) => item === event.target.value);
              if (next) onValueChange(quickPeriod(next, today));
            }}
            options={[
              // Only a description of the two dates; there is nothing to choose in it.
              { value: "", label: t("own"), disabled: current !== undefined },
              ...quick.map((item) => ({ value: item, label: t(`quickPeriods.${item}`) })),
            ]}
          />
        </div>
        <DateField
          label={fromLabel ?? t("from")}
          value={value.from}
          onValueChange={(from) => onValueChange({ ...value, from })}
          min={min}
          max={last}
          className="w-40 max-sm:w-full"
        />
        <DateField
          label={toLabel ?? t("to")}
          value={value.to}
          onValueChange={(to) => onValueChange({ ...value, to })}
          min={min}
          max={last}
          error={reversed ? t("reversed") : undefined}
          className="w-40 max-sm:w-full"
        />
      </div>
      {note ? <p className="mt-2 text-sm text-ink-muted">{note}</p> : null}
    </fieldset>
  );
}
