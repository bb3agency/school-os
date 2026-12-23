"use client";

/*
 * A rupee amount. Idea after Arc's `money-input` (uiarc.dev, MIT, ./LICENSE-arc), rewritten for
 * SchoolOS: the value is text from end to end, never a floating-point number.
 */

import { useTranslations } from "next-intl";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type Ref,
} from "react";
import { Field, Input } from "@/components/ui/Input";
import { cn } from "@/lib/cn";
import { FormValue, setInputValue, useFormReset } from "./form-value";

/** `1,25,000.5`, `₹ 500`, `Rs. 500` → `125000.5`, `500`; text that is not an amount unchanged. */
export function cleanAmount(text: string): string {
  const bare = text
    .trim()
    .replace(/^(?:₹|rs\.?|inr)\s*/i, "")
    .replace(/\s+/g, "");
  // Commas as a person writes them, between digits (the fees module ignores them too).
  // A point with no paise after it ("500.") is the whole rupees, as the box shows it.
  const digits = bare.replace(/(\d),(?=\d)/g, "$1").replace(/(\d)\.$/, "$1");
  return isAmount(digits) ? digits : text.trim();
}

/** Whether `cleanAmount` gave an amount the API takes (two decimals at most). */
export function isAmount(clean: string): boolean {
  return /^\d{1,12}(?:\.\d{0,2})?$/.test(clean);
}

/** `125000.5` → `1,25,000.50`; whole rupees stay whole unless paise were typed. */
export function groupAmount(clean: string): string {
  if (!isAmount(clean)) return clean;
  const [whole = "", paise] = clean.split(".");
  const digits = whole.replace(/^0+(?=\d)/, "") || "0";
  const head = digits.slice(0, -3).replace(/\B(?=(\d{2})+$)/g, ",");
  const grouped = head ? `${head},${digits.slice(-3)}` : digits;
  return paise ? `${grouped}.${paise.padEnd(2, "0")}` : grouped;
}

export interface MoneyFieldProps {
  label: string;
  /** In a table whose column already says it: the label is read, not shown. */
  labelHidden?: boolean;
  hint?: ReactNode;
  error?: ReactNode;
  id?: string | undefined;
  /** Form field name; submits the plain amount (`125000.50`). */
  name?: string;
  /** Plain decimal text (`125000.50`), as the API gives and takes it, or "". */
  value?: string;
  defaultValue?: string;
  /**
   * The amount typed, without commas or ₹. Text that is not an amount comes as typed, so the
   * form's check (`toPaise`) refuses it; nothing is corrected behind the clerk's back.
   */
  onValueChange?: (value: string) => void;
  /** Whole rupees only (a cap, a target). */
  wholeRupees?: boolean;
  required?: boolean;
  disabled?: boolean;
  placeholder?: string;
  inputRef?: Ref<HTMLInputElement>;
  /** The one amount of the screen (the fee counter): larger figures. */
  large?: boolean;
  className?: string | undefined;
}

/**
 * Rupees as people write them: `1,25,000.50` in lakh grouping when the field is left, plain
 * digits while it is being typed in (the caret never jumps), everything selected on focus so
 * the next amount replaces it. Pasting `₹ 1,25,000` works. No spinner and no wheel: an amount
 * changes only by typing.
 *
 * ```tsx
 * <MoneyField label={t("amount")} value={amount} onValueChange={setAmount} error={errors.amount} />
 * ```
 *
 * Adding up and comparing stay with the fees module (`toPaise`, whole paise); limits too, since
 * "more than is due" depends on the account. Counts and marks use `NumberField`.
 */
export function MoneyField({
  label,
  labelHidden = false,
  hint,
  error,
  id,
  name,
  value: valueProp,
  defaultValue = "",
  onValueChange,
  wholeRupees = false,
  required = false,
  disabled = false,
  placeholder,
  inputRef,
  large = false,
  className,
}: MoneyFieldProps) {
  const t = useTranslations("formKit.money");
  const generated = useId();
  const controlId = id ?? `money-${generated}`;
  const carrier = useRef<HTMLInputElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [inner, setInner] = useState(defaultValue);
  const value = valueProp ?? inner;
  /** Exactly what is being typed; null while the box shows the grouped amount. */
  const [typed, setTyped] = useState<string | null>(null);
  const [left, setLeft] = useState(false);
  const editing = typed !== null;
  const [seen, setSeen] = useState(value);
  // Set from outside while the keyboard is in the box (a "pay all" button): show that amount.
  if (value !== seen) {
    setSeen(value);
    if (typed !== null && cleanAmount(typed) !== value) setTyped(value);
  }

  // Leaving grouped text for plain digits moves the caret: select after the box has changed.
  useLayoutEffect(() => {
    if (editing) input.current?.select();
  }, [editing]);
  useEffect(() => {
    if (valueProp !== undefined && carrier.current) carrier.current.value = valueProp;
  }, [valueProp]);
  useFormReset(carrier, (initial) => {
    setInner(initial);
    setTyped(null);
    setLeft(false);
  });

  const problem =
    !left || editing || value === ""
      ? undefined
      : !isAmount(value)
        ? t("unreadable")
        : wholeRupees && /\.(?!0*$)/.test(value)
          ? t("wholeRupees")
          : undefined;

  return (
    <Field
      label={labelHidden ? <span className="sr-only">{label}</span> : label}
      hint={hint}
      error={error ?? problem}
      id={controlId}
      className={className}
    >
      {({ describedBy, invalid }) => (
        <div className="relative">
          <FormValue
            ref={carrier}
            name={name}
            controlId={controlId}
            defaultValue={value}
            disabled={disabled}
          />
          <span
            aria-hidden="true"
            className="num pointer-events-none absolute start-3 top-1/2 -translate-y-1/2 text-ink-muted"
          >
            ₹
          </span>
          <Input
            ref={(node) => {
              input.current = node;
              if (typeof inputRef === "function") inputRef(node);
              else if (inputRef) inputRef.current = node;
            }}
            id={controlId}
            type="text"
            inputMode={wholeRupees ? "numeric" : "decimal"}
            autoComplete="off"
            maxLength={24}
            placeholder={placeholder}
            required={required}
            disabled={disabled}
            aria-describedby={describedBy}
            aria-invalid={invalid || undefined}
            className={cn("num ps-8", large && "text-lg font-semibold")}
            value={typed ?? groupAmount(value)}
            onFocus={() => {
              setTyped(value);
              setLeft(false);
            }}
            onChange={(event) => {
              const next = cleanAmount(event.target.value);
              setTyped(event.target.value);
              setInner(next);
              setInputValue(carrier.current, next);
              if (next !== value) onValueChange?.(next);
            }}
            onBlur={() => {
              setTyped(null);
              setLeft(true);
            }}
          />
        </div>
      )}
    </Field>
  );
}
