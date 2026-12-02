"use client";

/*
 * A count or a mark. Idea after Arc's `number-field` (uiarc.dev, MIT, ./LICENSE-arc): keyboard
 * steps and limits in words; its buttons, rolling digits and silent clamping were left out.
 */

import { useTranslations } from "next-intl";
import { useId, useState, type KeyboardEvent, type ReactNode, type Ref } from "react";
import { Field, Input } from "@/components/ui/Input";
import { cn } from "@/lib/cn";
import { setInputValue } from "./form-value";

/** The number typed, or null when it is empty or not a plain number. */
export function readNumber(text: string): number | null {
  const clean = text.trim();
  return /^-?\d+(?:\.\d+)?$|^\.\d+$/.test(clean) ? Number(clean) : null;
}

export interface NumberFieldProps {
  label: string;
  hint?: ReactNode;
  error?: ReactNode;
  id?: string | undefined;
  name?: string;
  /** Text, as typed ("40"), so an unfinished number is never turned into another one. */
  value?: string;
  defaultValue?: string;
  onValueChange?: (value: string) => void;
  min?: number;
  max?: number;
  /** Up and Down change the number by this much. */
  step?: number;
  /** Digits after the point allowed (half marks: 1). */
  decimals?: number;
  /** After the box: "benches", "%", "/ 80". Also read out. */
  unit?: string;
  required?: boolean;
  disabled?: boolean;
  inputRef?: Ref<HTMLInputElement>;
  className?: string | undefined;
}

/**
 * A number typed at speed: benches, periods, maximum marks, percentages. Use it instead of
 * `type="number"`, which changes when the wheel turns over it, accepts "1e3" and gives the form
 * an empty value for a typo. A number outside the limits is refused in words when the box is
 * left, never pulled to the limit. Up and Down step it.
 *
 * ```tsx
 * <NumberField name="bench_rows" label={t("rows")} min={1} max={40} defaultValue="5" />
 * ```
 *
 * Money is `MoneyField`; a whole sheet of marks is `SheetGrid` (docs/17 §4.1).
 */
export function NumberField({
  label,
  hint,
  error,
  id,
  name,
  value,
  defaultValue,
  onValueChange,
  min,
  max,
  step = 1,
  decimals = 0,
  unit,
  required = false,
  disabled = false,
  inputRef,
  className,
}: NumberFieldProps) {
  const t = useTranslations("formKit.number");
  const generated = useId();
  const controlId = id ?? `number-${generated}`;
  const [problem, setProblem] = useState<string | undefined>(undefined);

  function check(text: string): string | undefined {
    if (text.trim() === "") return undefined;
    const number = readNumber(text);
    if (number === null) return t("unreadable");
    if ((text.split(".")[1] ?? "").trim().length > decimals) {
      return decimals === 0 ? t("whole") : t("decimals", { count: decimals });
    }
    if (min !== undefined && max !== undefined && (number < min || number > max)) {
      return t("between", { min, max });
    }
    if (min !== undefined && number < min) return t("atLeast", { min });
    if (max !== undefined && number > max) return t("atMost", { max });
    return undefined;
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    if (event.altKey || event.ctrlKey || event.metaKey || event.currentTarget.readOnly) return;
    const now = readNumber(event.currentTarget.value);
    if (now === null && event.currentTarget.value.trim() !== "") return;
    event.preventDefault();
    const by = event.key === "ArrowUp" ? step : -step;
    const next = now === null ? (min ?? 0) : now + by;
    if ((min !== undefined && next < min) || (max !== undefined && next > max)) return;
    setInputValue(event.currentTarget, String(Number(next.toFixed(decimals))));
  }

  return (
    <Field label={label} hint={hint} error={error ?? problem} id={controlId} className={className}>
      {({ describedBy, invalid }) => (
        <div className="relative flex items-center gap-2">
          <Input
            ref={inputRef}
            id={controlId}
            name={name}
            type="text"
            inputMode={decimals > 0 ? "decimal" : "numeric"}
            autoComplete="off"
            maxLength={16}
            required={required}
            disabled={disabled}
            aria-describedby={
              [describedBy, unit ? `${controlId}-unit` : null].filter(Boolean).join(" ") ||
              undefined
            }
            aria-invalid={invalid || undefined}
            className={cn("num", unit && "min-w-0 flex-1")}
            {...(value === undefined ? { defaultValue } : { value })}
            onChange={(event) => {
              setProblem(undefined);
              onValueChange?.(event.target.value);
            }}
            onBlur={(event) => setProblem(check(event.target.value))}
            onKeyDown={onKeyDown}
          />
          {unit ? (
            <span id={`${controlId}-unit`} className="shrink-0 text-sm text-ink-muted">
              {unit}
            </span>
          ) : null}
        </div>
      )}
    </Field>
  );
}
