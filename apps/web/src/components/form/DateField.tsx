"use client";

/*
 * A day typed or picked. Idea after Arc's `date-picker` (uiarc.dev, MIT, ./LICENSE-arc),
 * rewritten for SchoolOS: typing comes first, the school's date format, the phone's own picker
 * on phones, holidays marked.
 */

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { Field, Input } from "@/components/ui/Input";
import { cn } from "@/lib/cn";
import { typedDateToIso, useDateInput } from "@/lib/date-format";
import { todayInIndia } from "@/lib/days";
import { useMediaQuery } from "@/lib/use-media-query";
import { Calendar, type DayMark } from "./Calendar";
import { FormValue, setInputValue, useFormReset } from "./form-value";
import { panelClasses, useDismiss, usePanelPlacement } from "./panel";

/** A phone or tablet without a mouse: its own date picker is bigger, known and never ambiguous. */
export const TOUCH_ONLY = "(hover: none) and (pointer: coarse)";

const DIGITS_DMY = /^(\d{2})(\d{2})(\d{4})$/;

/**
 * What was typed → `YYYY-MM-DD`, or null. On top of `typedDateToIso`: spaces between the parts
 * (`3 12 2026`) and eight digits in a row (`03122026`, day first), which is how fast typists
 * enter dates on the number pad. Two-digit years stay refused: which century is a guess.
 */
export function readTypedDay(text: string): string | null {
  const clean = text.trim().replace(/\s+/g, "/").replace(/\/+/g, "/");
  return typedDateToIso(clean.replace(DIGITS_DMY, "$1/$2/$3"));
}

export interface DateFieldProps {
  label: string;
  hint?: ReactNode;
  error?: ReactNode;
  id?: string | undefined;
  /**
   * Form field name; submits `YYYY-MM-DD` like `<input type="date">`. Text that is not a date is
   * submitted as typed, so the form's own check refuses it: a typo never becomes "no date".
   */
  name?: string;
  /** `YYYY-MM-DD` or "". */
  value?: string;
  defaultValue?: string;
  /** The day, or "" while the box is empty or holds no real date (as the native input does). */
  onValueChange?: (day: string) => void;
  min?: string | undefined;
  max?: string | undefined;
  required?: boolean;
  disabled?: boolean;
  /** Holidays and closed days (`useSchoolDays`), shown in the calendar. */
  dayMark?: ((day: string) => DayMark | null) | undefined;
  /** The calendar opened: load what `dayMark` needs now, not on every page view. */
  onCalendarOpen?: (() => void) | undefined;
  className?: string | undefined;
}

/**
 * A date: type `03/12/2026` (or `3-12-2026`, `03122026`) or press Down, or the calendar button,
 * and pick. Use it wherever `<input type="date">` stands on an office screen: that input shows
 * and reads the month first on a PC whose browser is set to US English, so 3 December becomes
 * 12 March; this one always follows the school's date format.
 *
 * ```tsx
 * <DateField name="next_follow_up_on" label={t("followUp")} {...useSchoolDays()} />
 * <DateField label={t("from")} value={from} onValueChange={setFrom} max={today} />
 * ```
 *
 * On a phone or tablet (no mouse) it is the native input. Keep the native input for
 * `datetime-local`, `month` and `time`.
 */
export function DateField({
  label,
  hint,
  error,
  id,
  name,
  value: valueProp,
  defaultValue = "",
  onValueChange,
  min,
  max,
  required = false,
  disabled = false,
  dayMark,
  onCalendarOpen,
  className,
}: DateFieldProps) {
  const t = useTranslations("formKit.date");
  const dates = useDateInput();
  const native = useMediaQuery(TOUCH_ONLY);
  const generated = useId();
  const controlId = id ?? `date-${generated}`;
  const panelId = `${controlId}-calendar`;
  const carrier = useRef<HTMLInputElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const root = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  const [inner, setInner] = useState(defaultValue);
  const [reported, setReported] = useState(valueProp);
  const [seen, setSeen] = useState(valueProp);
  /** The text being typed; null while the box shows the chosen day. */
  const [typed, setTyped] = useState<string | null>(null);
  const [left, setLeft] = useState(false);
  const [open, setOpen] = useState(false);
  const value = valueProp ?? inner;

  // The caller set another day (a reset, a quick period): the typed text is out of date.
  if (valueProp !== seen) {
    setSeen(valueProp);
    if (valueProp !== reported) {
      setReported(valueProp);
      setTyped(null);
    }
  }
  useEffect(() => {
    if (valueProp !== undefined && carrier.current && typed === null) {
      carrier.current.value = valueProp;
    }
  }, [valueProp, typed]);

  useFormReset(carrier, (initial) => {
    setInner(initial);
    setTyped(null);
    setLeft(false);
  });
  usePanelPlacement(panel, open);
  useDismiss(root, open, () => setOpen(false));

  function report(day: string, text: string) {
    setInner(day);
    setInputValue(carrier.current, day || text);
    if (day === value) return;
    setReported(day);
    onValueChange?.(day);
  }

  function choose(day: string) {
    setTyped(null);
    setLeft(true);
    report(day, "");
    setOpen(false);
    input.current?.focus();
  }

  function show() {
    if (disabled) return;
    onCalendarOpen?.();
    setOpen(true);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      show();
    }
  }

  const problem =
    left && typed !== null && typed.trim() !== "" && readTypedDay(typed) === null
      ? t("unreadable", dates.hint("2026-12-03"))
      : left && value && min && value < min
        ? t("tooEarly", { date: dates.fromIso(min) })
        : left && value && max && value > max
          ? t("tooLate", { date: dates.fromIso(max) })
          : undefined;

  return (
    <Field label={label} hint={hint} error={error ?? problem} id={controlId} className={className}>
      {({ describedBy, invalid }) => (
        <div
          ref={root}
          role="presentation"
          // Never narrower than a date and its calendar button, nor wider than its place: two
          // date filters side by side on a phone stood out of their card (FR-QA5-243).
          className="relative min-w-[min(10.5rem,100%)]"
          onKeyDown={(event) => {
            if (event.key !== "Escape" || !open) return;
            // Only the calendar: the dialog around it stays open.
            event.preventDefault();
            event.stopPropagation();
            setOpen(false);
            input.current?.focus();
          }}
        >
          <FormValue
            ref={carrier}
            name={name}
            controlId={controlId}
            defaultValue={value}
            disabled={disabled}
          />
          {native ? (
            <Input
              id={controlId}
              type="date"
              className="num"
              value={value}
              min={min}
              max={max}
              disabled={disabled}
              required={required}
              aria-describedby={describedBy}
              aria-invalid={invalid || undefined}
              onChange={(event) => {
                setTyped(null);
                report(event.target.value, "");
              }}
              onBlur={() => setLeft(true)}
            />
          ) : (
            <>
              <Input
                ref={input}
                id={controlId}
                type="text"
                inputMode="numeric"
                autoComplete="off"
                maxLength={20}
                placeholder={dates.placeholder}
                className="num pe-11"
                value={typed ?? dates.fromIso(value)}
                disabled={disabled}
                required={required}
                aria-describedby={describedBy}
                aria-invalid={invalid || undefined}
                onChange={(event) => {
                  const text = event.target.value;
                  setTyped(text);
                  setLeft(false);
                  report(readTypedDay(text) ?? "", text);
                }}
                onBlur={() => {
                  setLeft(true);
                  // 3-12-2026 → 03/12/2026: what was understood is what is shown.
                  if (typed !== null && (typed.trim() === "" || readTypedDay(typed))) {
                    setTyped(null);
                  }
                }}
                onKeyDown={onKeyDown}
              />
              <button
                type="button"
                // One tab stop per date: Down opens it from the box.
                tabIndex={-1}
                aria-label={t("open")}
                aria-expanded={open}
                aria-controls={open ? panelId : undefined}
                disabled={disabled}
                onClick={() => (open ? setOpen(false) : show())}
                className="absolute end-1 top-1/2 inline-flex size-8 -translate-y-1/2 items-center justify-center rounded-md text-ink-muted hover:bg-surface-sunken hover:text-ink disabled:opacity-60 pointer-coarse:end-0 pointer-coarse:size-11"
              >
                <Icon name="calendar" className="size-4.5" />
              </button>
            </>
          )}
          {open && !native ? (
            <div
              ref={panel}
              id={panelId}
              role="dialog"
              aria-label={t("choose", { label })}
              className={cn(panelClasses, "w-72 max-w-[calc(100vw-2rem)] p-3")}
            >
              <Calendar
                label={label}
                value={value}
                onSelect={choose}
                min={min}
                max={max}
                dayMark={dayMark}
              />
              <div className="mt-2 flex justify-between gap-2 border-t border-border pt-2">
                <TodayButton min={min} max={max} onSelect={choose} />
                {required ? null : (
                  <Button size="sm" variant="ghost" onClick={() => choose("")}>
                    {t("clear")}
                  </Button>
                )}
              </div>
            </div>
          ) : null}
        </div>
      )}
    </Field>
  );
}

function TodayButton({
  min,
  max,
  onSelect,
}: {
  min: string | undefined;
  max: string | undefined;
  onSelect: (day: string) => void;
}) {
  const t = useTranslations("formKit.date");
  const today = todayInIndia();
  if ((min && today < min) || (max && today > max)) return <span />;
  return (
    <Button size="sm" variant="ghost" onClick={() => onSelect(today)}>
      {t("today")}
    </Button>
  );
}
