"use client";

import { useEffect, useRef, useState, type RefObject } from "react";

/*
 * Form plumbing shared by the choosers in this folder (docs/17 §4.6). A control that shows one
 * thing and submits another ("03/12/2026" and 2026-12-03, a person's name and their id) keeps
 * the submitted value in a hidden text input of its own. A text input, not `type="hidden"`:
 * `form.reset()` puts its starting value back, and React reports its changes to the form, so
 * `useFormDirty`, `SaveBar` and an ActionDialog's "Changes not saved" see them.
 */

/** Set an input's value as typing would, so React and the form hear about it. */
export function setInputValue(input: HTMLInputElement | null, value: string): void {
  if (!input || input.value === value) return;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

/**
 * The hidden input that carries the submitted value under `name`. `data-control` is the id of
 * the visible control, which an `ErrorSummary` links to (`fieldIdsByName`).
 */
export function FormValue({
  ref,
  name,
  controlId,
  defaultValue,
  disabled,
}: {
  ref: RefObject<HTMLInputElement | null>;
  name: string | undefined;
  controlId: string;
  defaultValue: string;
  disabled?: boolean | undefined;
}) {
  // Only the starting value is React's; afterwards the owner sets it.
  const [initial] = useState(defaultValue);
  if (!name) return null;
  return (
    <input
      ref={ref}
      type="text"
      hidden
      aria-hidden="true"
      tabIndex={-1}
      name={name}
      data-control={controlId}
      defaultValue={initial}
      disabled={disabled}
      autoComplete="off"
    />
  );
}

/** Calls `onReset` with the starting value when the form around `ref` is reset. */
export function useFormReset(
  ref: RefObject<HTMLInputElement | null>,
  onReset: (initial: string) => void,
): void {
  const latest = useRef(onReset);
  useEffect(() => {
    latest.current = onReset;
  });
  useEffect(() => {
    const input = ref.current;
    const form = input?.form;
    if (!input || !form) return;
    const reset = () => latest.current(input.defaultValue);
    form.addEventListener("reset", reset);
    return () => form.removeEventListener("reset", reset);
  }, [ref]);
}
