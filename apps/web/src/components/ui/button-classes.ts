import { cn } from "@/lib/cn";

/*
 * The looks of a button, apart from `Button.tsx`: the crash and "page not found" screens come with
 * every page, and `ButtonLink` there brought a second copy of the router's link (13 KB, FR-SHW-062).
 */

/**
 * - `primary` (default) and its alias `primary-dark`: near-black fill, white text ("Save changes").
 * - `brand`: blue fill for the one brand-coloured call to action on a page.
 * - `secondary`: white with a hairline border. `ghost`: text only (blue).
 * - `danger`: red fill for destructive actions ("End", "Revoke").
 * - `inverse`: white fill with dark text, for dark surfaces (dark cards, the operator chrome).
 *
 * `cn` joins classes without merging them, so `className` can add spacing or width but
 * cannot reliably override colours or padding: pick a variant or size instead.
 */
export type ButtonVariant =
  "primary" | "primary-dark" | "brand" | "secondary" | "danger" | "ghost" | "inverse";
export type ButtonSize = "lg" | "md" | "sm";

/*
 * `.pressable` (globals.css, docs/17 §5.5): the button shrinks to 0.97 while pressed
 * (140ms, strong ease-out), and its colour fades only while a fine pointer hovers it, only
 * without reduced motion. A variant change (e.g. "Preview" becoming secondary when "Promote"
 * takes over) or a keyboard press repaints at once, so there is never a half-faded,
 * low-contrast frame (WCAG 1.4.3; axe used to catch one mid-fade).
 * Labels stay on one line from sm; on phones a long (Telugu) label wraps inside the button
 * instead of pushing it past the screen edge.
 */
const base =
  "pressable inline-flex max-w-full items-center justify-center gap-2 rounded-md border text-center font-semibold " +
  "whitespace-normal select-none sm:whitespace-nowrap " +
  "disabled:cursor-not-allowed disabled:opacity-60 aria-disabled:cursor-not-allowed aria-disabled:opacity-60 " +
  "aria-busy:cursor-progress";

const dark =
  "border-action bg-action text-on-action shadow-raised hover:bg-action-hover hover:border-action-hover";

const variants: Record<ButtonVariant, string> = {
  primary: dark,
  "primary-dark": dark,
  brand:
    "border-brand bg-brand text-white shadow-raised hover:bg-brand-strong hover:border-brand-strong",
  secondary: "border-border-soft bg-surface text-ink hover:bg-surface-muted",
  danger: "border-danger bg-danger text-white hover:bg-danger-hover hover:border-danger-hover",
  ghost: "border-transparent bg-transparent text-primary hover:bg-primary-soft",
  inverse: "border-white bg-white text-ink shadow-raised hover:bg-primary-soft",
};

const sizes: Record<ButtonSize, string> = {
  lg: "min-h-12 px-6 py-2.5 text-base",
  md: "min-h-10 px-4 py-2 text-sm pointer-coarse:min-h-11",
  sm: "min-h-8 px-3 py-1 text-sm pointer-coarse:min-h-11",
};

/** Classes of a button, for links and summaries that must look like one. */
export function buttonClasses(variant: ButtonVariant = "primary", size: ButtonSize = "md"): string {
  return cn(base, variants[variant], sizes[size]);
}
