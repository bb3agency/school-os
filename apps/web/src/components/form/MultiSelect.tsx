"use client";

/*
 * Several choices from a long list. Idea after Arc's `multi-select` (uiarc.dev, MIT,
 * ./LICENSE-arc): native checkboxes in a panel; search, form value and limits are SchoolOS's.
 */

import { useLocale, useTranslations } from "next-intl";
import { useId, useMemo, useRef, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { Icon } from "@/components/ui/Icon";
import { Field, Input, controlClasses } from "@/components/ui/Input";
import type { Locale } from "@/i18n/routing";
import { cn } from "@/lib/cn";
import { formatList } from "@/lib/format";
import { setInputValue, useFormReset } from "./form-value";
import { MAX_SHOWN, matchOptions, type ChoiceOption } from "./options";
import { panelClasses, useDismiss, usePanelPlacement } from "./panel";

/** From this many options on, the panel has a box to find one. */
const FIND_FROM = 9;

export interface MultiSelectProps {
  label: string;
  hint?: ReactNode;
  error?: ReactNode;
  id?: string | undefined;
  /** Form field name, repeated for each choice (`formList(form, name)`). */
  name?: string;
  options: readonly ChoiceOption[];
  value?: readonly string[];
  defaultValue?: readonly string[];
  onValueChange?: (values: string[]) => void;
  /** Shown while nothing is chosen ("Nobody yet", "All classes"). */
  placeholder?: string;
  /** The most that may be chosen (the API's limit). */
  limit?: number;
  disabled?: boolean;
  className?: string | undefined;
}

/**
 * Several choices from a list of people, classes or sections that is too long to leave on the
 * page. Up to about eight: show the checkboxes themselves, nobody should open a panel to see
 * four boxes.
 *
 * ```tsx
 * <MultiSelect name="attendee_membership_ids" label={t("attendees")} options={staff} />
 * ```
 *
 * A button that says what is chosen, then native checkboxes: Tab and Space work, "checked" is
 * announced, and Escape closes and goes back to the button. Typing in the box finds people;
 * Enter ticks the only match. "Choose all" takes what is found now, not the whole list.
 */
export function MultiSelect({
  label,
  hint,
  error,
  id,
  name,
  options,
  value: valueProp,
  defaultValue = [],
  onValueChange,
  placeholder,
  limit,
  disabled = false,
  className,
}: MultiSelectProps) {
  const t = useTranslations("formKit.choose");
  const locale = useLocale() as Locale;
  const generated = useId();
  const controlId = id ?? `multi-${generated}`;
  const [inner, setInner] = useState<readonly string[]>(defaultValue);
  const values = valueProp ?? inner;
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  /** Tells the form about a change; the values themselves are the hidden inputs below. */
  const signal = useRef<HTMLInputElement>(null);
  const [initialSignal] = useState(() => JSON.stringify(values));

  const rows = useMemo(() => matchOptions(options, query), [options, query]);
  const shown = rows.slice(0, MAX_SHOWN);
  const chosen = new Set(values);
  const full = limit !== undefined && values.length >= limit;

  const close = (focus: boolean) => {
    setOpen(false);
    setQuery("");
    if (focus) button.current?.focus();
  };
  useDismiss(root, open, () => close(false));
  usePanelPlacement(panel, open, shown.length);
  useFormReset(signal, (initial) => {
    const parsed: unknown = JSON.parse(initial);
    if (Array.isArray(parsed)) setInner(parsed.map(String));
  });

  function set(next: string[]) {
    // At once, so a form that looks at its values on this very event sees the new ones.
    flushSync(() => {
      setInner(next);
      onValueChange?.(next);
    });
    setInputValue(signal.current, JSON.stringify(next));
  }
  const toggle = (value: string) =>
    set(chosen.has(value) ? values.filter((item) => item !== value) : [...values, value]);
  const addable = rows.filter((option) => !option.disabled && !chosen.has(option.value));

  const labels = values.map(
    (value) => options.find((option) => option.value === value)?.label ?? value,
  );
  const summary =
    values.length === 0
      ? (placeholder ?? t("none"))
      : values.length <= 2
        ? formatList(labels, locale)
        : t("count", { count: values.length });

  return (
    <Field
      label={label}
      hint={hint}
      error={error}
      id={controlId}
      // A long name is cut inside the box, never widens the form.
      className={cn("min-w-0", className)}
    >
      {({ describedBy, invalid }) => (
        <div
          ref={root}
          className="relative"
          role="presentation"
          onKeyDown={(event) => {
            if (event.key !== "Escape" || !open) return;
            event.preventDefault();
            event.stopPropagation();
            close(true);
          }}
        >
          <input
            ref={signal}
            type="text"
            hidden
            aria-hidden="true"
            tabIndex={-1}
            defaultValue={initialSignal}
          />
          {name
            ? values.map((value) => (
                <input
                  key={value}
                  type="hidden"
                  name={name}
                  value={value}
                  data-control={controlId}
                  disabled={disabled}
                />
              ))
            : null}
          <button
            ref={button}
            id={controlId}
            type="button"
            disabled={disabled}
            aria-expanded={open}
            aria-controls={open ? `${controlId}-panel` : undefined}
            aria-describedby={[`${controlId}-value`, describedBy].filter(Boolean).join(" ")}
            data-invalid={invalid || undefined}
            onClick={() => (open ? close(false) : setOpen(true))}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown" && !open) {
                event.preventDefault();
                setOpen(true);
              }
            }}
            className={cn(
              controlClasses,
              "flex min-h-10 items-center justify-between gap-2 text-start data-invalid:border-2 data-invalid:border-danger pointer-coarse:min-h-11",
            )}
          >
            <span
              id={`${controlId}-value`}
              className={cn("min-w-0 truncate", values.length === 0 && "text-ink-muted")}
            >
              {summary}
            </span>
            <Icon name="chevronDown" className="size-4 shrink-0 text-ink-muted" />
          </button>
          {open ? (
            <div
              ref={panel}
              id={`${controlId}-panel`}
              role="dialog"
              aria-label={label}
              className={cn(panelClasses, "w-full min-w-64 p-2")}
            >
              {options.length >= FIND_FROM ? (
                <Input
                  type="search"
                  // Opened by a press or a key: typing can start at once.
                  ref={(node) => {
                    if (node && !panel.current?.contains(document.activeElement)) node.focus();
                  }}
                  aria-label={t("find", { label })}
                  placeholder={t("findPlaceholder")}
                  autoComplete="off"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key !== "Enter" || event.ctrlKey || event.metaKey) return;
                    event.preventDefault();
                    const only = rows.length === 1 ? rows[0] : undefined;
                    if (only && !only.disabled && (chosen.has(only.value) || !full)) {
                      toggle(only.value);
                      event.currentTarget.select();
                    }
                  }}
                />
              ) : null}
              <div className="flex flex-wrap items-center justify-between gap-x-3 py-1 text-sm">
                <p role="status" className="num text-ink-muted">
                  {t("count", { count: values.length })}
                  {full ? ` · ${t("limit", { limit })}` : null}
                </p>
                <span className="flex gap-1">
                  <PlainButton
                    disabled={
                      addable.length === 0 ||
                      (limit !== undefined && values.length + addable.length > limit)
                    }
                    onClick={() => set([...values, ...addable.map((option) => option.value)])}
                  >
                    {query.trim() ? t("allFound", { count: addable.length }) : t("all")}
                  </PlainButton>
                  <PlainButton disabled={values.length === 0} onClick={() => set([])}>
                    {t("clearAll")}
                  </PlainButton>
                </span>
              </div>
              <ul
                aria-label={label}
                className="max-h-60 overflow-y-auto overscroll-contain border-t border-border pt-1"
              >
                {shown.map((option) => (
                  <li key={option.value}>
                    <label className="flex min-h-9 cursor-pointer items-center gap-2.5 rounded-md px-2 py-1 text-sm hover:bg-surface-muted has-disabled:cursor-not-allowed has-disabled:opacity-60 pointer-coarse:min-h-11">
                      <input
                        type="checkbox"
                        checked={chosen.has(option.value)}
                        disabled={option.disabled || (full && !chosen.has(option.value))}
                        onChange={() => toggle(option.value)}
                        className="size-4 shrink-0 accent-accent"
                      />
                      <span className="min-w-0 break-anywhere text-ink">
                        {option.label}
                        {option.description ? (
                          <span className="text-ink-muted"> {option.description}</span>
                        ) : null}
                      </span>
                      {option.meta ? <span className="ms-auto">{option.meta}</span> : null}
                    </label>
                  </li>
                ))}
              </ul>
              {shown.length === 0 ? (
                <p role="status" className="px-2 py-2 text-sm text-ink-muted">
                  {t("nothing")}
                </p>
              ) : null}
              {rows.length > shown.length ? (
                <p className="num border-t border-border px-2 pt-2 text-xs text-ink-muted">
                  {t("more", { shown: shown.length, total: rows.length })}
                </p>
              ) : null}
            </div>
          ) : null}
        </div>
      )}
    </Field>
  );
}

function PlainButton({
  disabled,
  onClick,
  children,
}: {
  disabled: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      // Focus must not fall out of the panel when the button it is on stops working.
      aria-disabled={disabled || undefined}
      onClick={() => {
        if (!disabled) onClick();
      }}
      className="min-h-8 rounded-md px-2 font-semibold text-accent hover:bg-surface-muted aria-disabled:cursor-not-allowed aria-disabled:opacity-60 pointer-coarse:min-h-11"
    >
      {children}
    </button>
  );
}
