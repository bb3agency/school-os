import { useId, type ComponentProps, type KeyboardEvent, type ReactNode } from "react";
import { cn } from "@/lib/cn";
import { Icon, type IconName } from "./Icon";
import { Label } from "./Label";

/**
 * Filled control: soft grey fill, 10px radius, and a 1px boundary that still meets 3:1
 * (WCAG 1.4.11) against the card and the fill. Focus shows the global 3px ring.
 */
export const controlClasses =
  "block w-full rounded-md border border-border-control bg-surface-muted px-3 py-2 text-base text-ink " +
  "transition-colors placeholder:text-ink-subtle hover:bg-surface-sunken focus:bg-surface " +
  "aria-invalid:border-danger aria-invalid:border-2 " +
  "disabled:cursor-not-allowed disabled:opacity-70 disabled:hover:bg-surface-muted";

export function Input({ className, ...props }: ComponentProps<"input">) {
  return (
    <input
      className={cn(controlClasses, "min-h-10 pointer-coarse:min-h-11", className)}
      {...props}
    />
  );
}

export interface SearchInputProps extends Omit<ComponentProps<"input">, "type"> {
  /** Accessible name (visually hidden unless `labelVisible`). */
  label: string;
  labelVisible?: boolean;
  /** Leading icon; a magnifier by default. */
  icon?: IconName;
  /** Class of the wrapper (width, margins). */
  wrapperClassName?: string;
  /**
   * For a controlled box that filters as you type: empties it. Shows a clear button while there
   * is text (the browser's own is small, and missing on phones); Escape does the same.
   */
  onClear?: () => void;
  /** Names the clear button ("Show all chats"); needed with `onClear`. */
  clearLabel?: string;
}

/**
 * `type="search"` input with a leading icon. Put it in a `<form role="search">` with a
 * submit button (or a "Filter" `Button` beside it) so it works without JavaScript.
 */
export function SearchInput({
  label,
  labelVisible = false,
  icon = "search",
  id,
  className,
  wrapperClassName,
  onClear,
  clearLabel,
  onKeyDown,
  ...props
}: SearchInputProps) {
  const generated = useId();
  const filled = onClear !== undefined && Boolean(props.value);
  const inputId = id ?? `search-${generated}`;
  return (
    <div className={cn("space-y-1", wrapperClassName)}>
      <Label htmlFor={inputId} className={labelVisible ? undefined : "sr-only"}>
        {label}
      </Label>
      <div className="relative">
        <Icon
          name={icon}
          className="pointer-events-none absolute top-1/2 left-3 size-4.5 -translate-y-1/2 text-ink-muted"
        />
        <input
          id={inputId}
          type="search"
          // Phones label the keyboard's Enter key "Search" (docs/17 §5.7); a caller may override.
          enterKeyHint="search"
          className={cn(
            controlClasses,
            "min-h-10 pl-10 pointer-coarse:min-h-11",
            onClear && "pe-11 [&::-webkit-search-cancel-button]:hidden",
            className,
          )}
          {...props}
          {...(onClear || onKeyDown
            ? {
                onKeyDown: (event: KeyboardEvent<HTMLInputElement>) => {
                  onKeyDown?.(event);
                  if (event.key !== "Escape" || !filled || event.defaultPrevented) return;
                  event.preventDefault();
                  event.stopPropagation();
                  onClear?.();
                },
              }
            : {})}
        />
        {filled ? (
          <button
            type="button"
            aria-label={clearLabel}
            onClick={(event) => {
              onClear?.();
              // Back to the box, where the next word is typed.
              event.currentTarget.parentElement?.querySelector("input")?.focus();
            }}
            className="absolute end-1 top-1/2 inline-flex size-8 -translate-y-1/2 items-center justify-center rounded-md text-ink-muted hover:bg-surface-sunken hover:text-ink pointer-coarse:end-0 pointer-coarse:size-11"
          >
            <Icon name="close" className="size-4" />
          </button>
        ) : null}
      </div>
    </div>
  );
}

export function Textarea({ className, ...props }: ComponentProps<"textarea">) {
  return <textarea className={cn(controlClasses, "min-h-24", className)} {...props} />;
}

export interface FieldIds {
  id: string;
  describedBy: string | undefined;
  invalid: boolean;
}

export interface FieldProps {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  /** Fixed id (e.g. for tests or error-summary links); generated when omitted. */
  id?: string | undefined;
  className?: string | undefined;
  children: (ids: FieldIds) => ReactNode;
}

/**
 * Label + control + hint + error, with the ids wired for assistive tech:
 * `<label for>`, `aria-describedby` (hint, error) and `aria-invalid`.
 */
export function Field({ label, hint, error, id, className, children }: FieldProps) {
  const generated = useId();
  const controlId = id ?? `field-${generated}`;
  const hintId = hint ? `${controlId}-hint` : undefined;
  const errorId = error ? `${controlId}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  return (
    <div className={cn("field space-y-1", className)}>
      <Label htmlFor={controlId}>{label}</Label>
      {hint ? (
        <p id={hintId} className="text-sm text-ink-muted">
          {hint}
        </p>
      ) : null}
      {children({ id: controlId, describedBy, invalid: Boolean(error) })}
      {error ? (
        <p id={errorId} className="text-sm font-semibold text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export interface TextFieldProps extends Omit<ComponentProps<"input">, "id" | "children"> {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  id?: string | undefined;
}

export function TextField({ label, hint, error, id, className, ...inputProps }: TextFieldProps) {
  return (
    <Field label={label} hint={hint} error={error} id={id} className={className}>
      {({ id: controlId, describedBy, invalid }) => (
        <Input
          id={controlId}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          {...inputProps}
        />
      )}
    </Field>
  );
}

export interface TextAreaFieldProps extends Omit<ComponentProps<"textarea">, "id" | "children"> {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  id?: string | undefined;
}

export function TextAreaField({ label, hint, error, id, className, ...props }: TextAreaFieldProps) {
  return (
    <Field label={label} hint={hint} error={error} id={id} className={className}>
      {({ id: controlId, describedBy, invalid }) => (
        <Textarea
          id={controlId}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          {...props}
        />
      )}
    </Field>
  );
}
