"use client";

import { useLayoutEffect, useRef, type ComponentProps, type ReactNode } from "react";
import { cn } from "@/lib/cn";
import { Field, controlClasses } from "./Input";

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps extends Omit<ComponentProps<"select">, "children"> {
  options: readonly SelectOption[];
  /** Shown as a first, empty option ("Choose a plan"). */
  placeholder?: string;
}

/**
 * Native <select> (keyboard, screen-reader and mobile friendly without extra code), styled
 * as a filled control with a chevron drawn by CSS (`.select-chevron`, no extra markup).
 *
 * `defaultValue` also works when the options load later (classes, sections, profiles from the
 * API): the browser cannot choose an option that does not exist yet and React sets the starting
 * value on mount only, so it is chosen here once its option arrives, unless the person has
 * already chosen something (FR-UX-OFF-002).
 */
export function Select({
  options,
  placeholder,
  className,
  defaultValue,
  onChange,
  ...props
}: SelectProps) {
  const element = useRef<HTMLSelectElement>(null);
  const settled = useRef(false);
  const mounted = useRef(false);
  const start =
    props.value === undefined && typeof defaultValue === "string" && defaultValue !== ""
      ? defaultValue
      : null;
  useLayoutEffect(() => {
    const late = mounted.current;
    mounted.current = true;
    const select = element.current;
    if (settled.current || start === null || !select) return;
    const option = [...select.options].find((item) => item.value === start);
    if (!option) return;
    settled.current = true;
    // There from the start: React chose it, or the person has changed the box since on the
    // server's page (before it was interactive).
    if (!late) return;
    // `selected` first: changing `defaultSelected` alone would not move a box already shown.
    option.selected = true;
    option.defaultSelected = true;
  }, [options, start]);
  return (
    <select
      ref={element}
      {...(defaultValue === undefined ? {} : { defaultValue })}
      onChange={(event) => {
        settled.current = true;
        onChange?.(event);
      }}
      className={cn(
        controlClasses,
        "select-chevron min-h-10 pr-10 pointer-coarse:min-h-11",
        className,
      )}
      {...props}
    >
      {placeholder !== undefined ? <option value="">{placeholder}</option> : null}
      {options.map((option) => (
        <option key={option.value} value={option.value} disabled={option.disabled}>
          {option.label}
        </option>
      ))}
    </select>
  );
}

export interface SelectFieldProps extends Omit<SelectProps, "id"> {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  id?: string | undefined;
}

export function SelectField({ label, hint, error, id, className, ...props }: SelectFieldProps) {
  return (
    <Field label={label} hint={hint} error={error} id={id} className={className}>
      {({ id: controlId, describedBy, invalid }) => (
        <Select
          id={controlId}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          {...props}
        />
      )}
    </Field>
  );
}
