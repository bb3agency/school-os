import type { ComponentProps, ReactNode } from "react";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/cn";
import { buttonClasses, type ButtonSize, type ButtonVariant } from "./button-classes";

export { buttonClasses, type ButtonSize, type ButtonVariant };

export interface ButtonProps extends ComponentProps<"button"> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /**
   * Work in progress: a small spinner before the label and `aria-busy`. Pair it with
   * `disabled` and a label that says so ("Working…"); the spinner is decorative and stands
   * still under reduced motion.
   */
  loading?: boolean;
}

/** Decorative spinner for `loading` buttons (a quarter arc turning; CSS only). */
export function Spinner({ className }: { className?: string }) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 24 24"
      fill="none"
      className={cn("size-4 shrink-0 motion-safe:animate-spin", className)}
    >
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.3" strokeWidth={3} />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth={3} strokeLinecap="round" />
    </svg>
  );
}

/** Defaults to type="button" so a button never submits a form by accident. */
export function Button({
  variant = "primary",
  size = "md",
  type = "button",
  loading = false,
  className,
  children,
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      aria-busy={loading || undefined}
      className={cn(buttonClasses(variant, size), className)}
      {...props}
    >
      {loading ? <Spinner /> : null}
      {children}
    </button>
  );
}

export interface ButtonLinkProps {
  href: string;
  children: ReactNode;
  variant?: ButtonVariant;
  size?: ButtonSize;
  className?: string;
}

/** A link styled as a button, for navigation actions ("Provision school"). */
export function ButtonLink({
  href,
  children,
  variant = "primary",
  size = "md",
  className,
}: ButtonLinkProps) {
  return (
    <Link href={href} className={cn(buttonClasses(variant, size), className)}>
      {children}
    </Link>
  );
}

export type IconButtonVariant = "secondary" | "ghost" | "primary" | "danger";
export type IconButtonSize = "sm" | "md" | "lg";

const iconVariants: Record<IconButtonVariant, string> = {
  secondary: "border-border-soft bg-surface text-ink hover:bg-surface-muted",
  ghost: "border-transparent bg-transparent text-ink-muted hover:bg-surface-muted hover:text-ink",
  primary: "border-action bg-action text-on-action hover:bg-action-hover",
  danger: "border-danger bg-danger text-white hover:bg-danger-hover",
};

const iconSizes: Record<IconButtonSize, string> = {
  sm: "size-8 pointer-coarse:size-11",
  md: "size-10 pointer-coarse:size-11",
  lg: "size-12",
};

/** Classes of a round icon button (for links that look like one). */
export function iconButtonClasses(
  variant: IconButtonVariant = "secondary",
  size: IconButtonSize = "md",
): string {
  return cn(
    "pressable relative inline-flex shrink-0 items-center justify-center rounded-full border",
    "disabled:cursor-not-allowed disabled:opacity-60",
    iconVariants[variant],
    iconSizes[size],
  );
}

export interface IconButtonProps extends Omit<ComponentProps<"button">, "aria-label" | "children"> {
  /** Accessible name; required because the button shows only an icon. */
  label: string;
  /** The icon (usually `<Icon name="plus" />`). */
  children: ReactNode;
  variant?: IconButtonVariant;
  size?: IconButtonSize;
  /** Show a small dot (e.g. unread). Decorative: say it in `label` too. */
  dot?: boolean;
}

/** Round icon-only button (36–48px, hairline border). Defaults to type="button". */
export function IconButton({
  label,
  children,
  variant = "secondary",
  size = "md",
  dot = false,
  type = "button",
  className,
  ...props
}: IconButtonProps) {
  return (
    <button
      type={type}
      aria-label={label}
      title={label}
      className={cn(iconButtonClasses(variant, size), className)}
      {...props}
    >
      {children}
      {dot ? (
        <span
          aria-hidden="true"
          className="absolute top-1 right-1 size-2.5 rounded-full border-2 border-surface bg-danger"
        />
      ) : null}
    </button>
  );
}
