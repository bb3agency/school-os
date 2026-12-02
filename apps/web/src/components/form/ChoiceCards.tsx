import { useId, type ReactNode } from "react";
import { Icon, type IconName } from "@/components/ui/Icon";
import { cn } from "@/lib/cn";

export interface ChoiceCard {
  value: string;
  label: ReactNode;
  /** What choosing it means, in a sentence. */
  description?: ReactNode;
  icon?: IconName;
  disabled?: boolean;
}

/**
 * One choice among 2 to 6 that each need a sentence to be chosen well: how sensitive a document
 * is, what a request asks for. Native radios in a `fieldset`, so arrow keys, one tab stop, form
 * value and "1 of 4" come from the browser; the whole card is the target.
 *
 * ```tsx
 * <ChoiceCards name="sensitivity" legend={t("sensitivity")} defaultValue="C1" options={levels} />
 * ```
 *
 * A word is enough for each: `SegmentedControl`. More than six: `SelectField` or `Combobox`.
 * After the owner's Calevate `choiceCards`, rewritten for SchoolOS.
 */
export function ChoiceCards({
  name,
  legend,
  hint,
  error,
  options,
  value,
  defaultValue,
  onValueChange,
  columns = 1,
  id,
  disabled = false,
  className,
}: {
  name: string;
  legend: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  options: readonly ChoiceCard[];
  value?: string;
  defaultValue?: string;
  onValueChange?: (value: string) => void;
  /** Cards side by side from md up. */
  columns?: 1 | 2 | 3;
  /** Id of the first radio (an `ErrorSummary` links to it); the others add their value. */
  id?: string | undefined;
  disabled?: boolean;
  className?: string | undefined;
}) {
  const generated = useId();
  const base = id ?? `choice-${generated}`;
  const describedBy =
    [hint ? `${base}-hint` : null, error ? `${base}-error` : null].filter(Boolean).join(" ") ||
    undefined;
  return (
    <fieldset
      className={cn("min-w-0 space-y-2", className)}
      aria-describedby={describedBy}
      disabled={disabled}
    >
      <legend className="text-sm font-semibold text-ink">{legend}</legend>
      {hint ? (
        <p id={`${base}-hint`} className="text-sm text-ink-muted">
          {hint}
        </p>
      ) : null}
      <div
        className={cn(
          "grid gap-2",
          columns === 2 && "md:grid-cols-2",
          columns === 3 && "md:grid-cols-3",
        )}
      >
        {options.map((option, index) => {
          const inputId = index === 0 ? base : `${base}-${option.value}`;
          return (
            <label
              key={option.value}
              className={cn(
                "flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border border-border-soft bg-surface p-3 text-sm",
                "hover:bg-surface-muted has-checked:border-accent has-checked:bg-accent-soft",
                "has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-focus",
                "has-disabled:cursor-not-allowed has-disabled:opacity-60",
                error ? "border-danger" : undefined,
              )}
            >
              <input
                id={inputId}
                type="radio"
                name={name}
                value={option.value}
                disabled={option.disabled}
                aria-labelledby={`${inputId}-label`}
                aria-describedby={option.description ? `${inputId}-text` : undefined}
                aria-invalid={(error && index === 0) || undefined ? true : undefined}
                {...(value === undefined
                  ? { defaultChecked: option.value === defaultValue }
                  : { checked: option.value === value })}
                onChange={(event) => onValueChange?.(event.target.value)}
                className="mt-0.5 size-4 shrink-0 accent-accent focus-visible:outline-none"
              />
              {option.icon ? (
                <Icon name={option.icon} className="mt-0.5 size-4.5 shrink-0 text-ink-muted" />
              ) : null}
              <span className="min-w-0">
                <span
                  id={`${inputId}-label`}
                  className="block font-semibold break-anywhere text-ink"
                >
                  {option.label}
                </span>
                {option.description ? (
                  <span id={`${inputId}-text`} className="block break-anywhere text-ink-muted">
                    {option.description}
                  </span>
                ) : null}
              </span>
            </label>
          );
        })}
      </div>
      {error ? (
        <p id={`${base}-error`} className="text-sm font-semibold text-danger">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
