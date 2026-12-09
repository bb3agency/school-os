"use client";

import { useId, useRef, useState, type ChangeEvent, type ReactNode } from "react";
import { cn } from "@/lib/cn";
import { useSlidingThumb } from "@/lib/use-feel";
import { SegmentThumb } from "./SegmentThumb";

export interface SegmentOption {
  value: string;
  label: ReactNode;
  disabled?: boolean;
}

export interface SegmentedControlProps {
  /** Group name read by screen readers ("Show messages from"); visually hidden by default. */
  legend: ReactNode;
  legendVisible?: boolean;
  options: readonly SegmentOption[];
  /** Controlled value. */
  value?: string;
  /** Uncontrolled starting value (defaults to the first option). */
  defaultValue?: string;
  onValueChange?: (value: string) => void;
  /** Form field name; generated when omitted. The checked value submits with a form. */
  name?: string;
  size?: "sm" | "md";
  /**
   * Stretch the segments to fill the width: `true` always, `"phone"` (default) below 640px
   * only, so thumbs get wide targets (docs/17 §5.7), `false` never.
   */
  block?: boolean | "phone";
  className?: string;
}

/**
 * One choice among 2–5 options shown side by side ("Both speakers | Customer | Agent"):
 * a `<fieldset>` of native radio buttons, so arrow keys, Tab order, form submission and
 * screen-reader announcements work without custom code. The checked segment is the
 * white raised one (`SegmentThumb`: it slides over after a pointer press, never after a key). For switching panels
 * of content use `Tabs`; for switching pages use `TabNav`.
 */
export function SegmentedControl({
  legend,
  legendVisible = false,
  options,
  value,
  defaultValue,
  onValueChange,
  name,
  size = "md",
  block = "phone",
  className,
}: SegmentedControlProps) {
  const generated = useId();
  const groupName = name ?? `segment-${generated}`;
  const [internal, setInternal] = useState(defaultValue ?? options[0]?.value ?? "");
  const current = value ?? internal;
  const trackRef = useRef<HTMLDivElement>(null);
  useSlidingThumb(trackRef, current);

  function onChange(event: ChangeEvent<HTMLInputElement>) {
    if (value === undefined) setInternal(event.target.value);
    onValueChange?.(event.target.value);
  }

  return (
    <fieldset className={cn("min-w-0", block === "phone" && "max-sm:w-full", className)}>
      <legend className={legendVisible ? "mb-1 text-sm font-semibold text-ink" : "sr-only"}>
        {legend}
      </legend>
      <div
        ref={trackRef}
        className={cn(
          "isolate max-w-full flex-wrap gap-1 rounded-lg bg-surface-sunken p-1",
          block === true
            ? "flex w-full"
            : block === "phone"
              ? "inline-flex max-sm:flex max-sm:w-full"
              : "inline-flex",
        )}
      >
        {options.map((option) => (
          <label
            key={option.value}
            className={cn(
              "relative inline-flex cursor-pointer items-center justify-center rounded-md border border-transparent text-center font-semibold text-ink-muted transition-colors",
              "hover:text-ink",
              "has-checked:text-ink",
              "has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-focus",
              "has-disabled:cursor-not-allowed has-disabled:opacity-60",
              size === "sm" ? "min-h-8 px-3 text-xs" : "min-h-9 px-4 text-sm",
              "pointer-coarse:min-h-11 pointer-coarse:min-w-11",
              block === true && "flex-1",
              // By their words, not in equal parts: a long one gets its line instead of five.
              block === "phone" && "max-sm:flex-auto",
            )}
          >
            <input
              type="radio"
              name={groupName}
              value={option.value}
              checked={current === option.value}
              disabled={option.disabled}
              onChange={onChange}
              className="sr-only"
            />
            {current === option.value ? <SegmentThumb /> : null}
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
