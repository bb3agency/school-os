import { cn } from "@/lib/cn";

/** Uneven line ends, so a placeholder reads as text or names, not as a solid block. */
const LINE_WIDTHS = ["w-2/5", "w-1/3", "w-1/2", "w-1/4"] as const;

/**
 * Placeholder rows while data loads. Announced once via role="status". The shimmer is a
 * flat block when the user prefers reduced motion (globals.css `.skeleton`).
 */
export function LoadingState({
  label,
  rows = 3,
  variant = "rows",
  framed = true,
  className,
}: {
  label: string;
  rows?: number;
  /**
   * `rows`: list lines. `cards`: a grid of card-sized blocks (dashboards). `text`: lines of the
   * height of small text. `table`: a header strip and rows of the table's own row height, so the
   * rows arrive where the placeholders were and nothing jumps.
   */
  variant?: "rows" | "cards" | "text" | "table";
  /** `table` only: draw the card frame around it (off inside a frame that already has one). */
  framed?: boolean;
  className?: string;
}) {
  if (variant === "table") {
    return (
      <div
        role="status"
        aria-live="polite"
        className={cn(
          "load-delay overflow-hidden",
          framed && "rounded-xl border border-border bg-surface shadow-card",
          className,
        )}
      >
        <span className="sr-only">{label}</span>
        <div aria-hidden="true" className="h-9 border-b border-border bg-surface-muted" />
        {Array.from({ length: rows }, (_, index) => (
          <div
            key={index}
            aria-hidden="true"
            className="flex h-[var(--row-height)] items-center gap-6 border-b border-border px-4 last:border-b-0"
          >
            <Skeleton className={cn("h-3.5 rounded-sm", LINE_WIDTHS[index % LINE_WIDTHS.length])} />
            <Skeleton className="h-3.5 w-1/6 rounded-sm" />
            <Skeleton className="ms-auto h-3.5 w-1/12 rounded-sm" />
          </div>
        ))}
      </div>
    );
  }
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        // Shows after 200ms: a quick answer never flashes a skeleton (docs/17 §5.5).
        "load-delay",
        variant === "cards"
          ? "grid gap-4 sm:grid-cols-2 lg:grid-cols-3"
          : variant === "text"
            ? "space-y-1.5"
            : "space-y-2",
        className,
      )}
    >
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, index) => (
        <Skeleton
          key={index}
          className={
            variant === "cards"
              ? "h-32 rounded-xl"
              : variant === "text"
                ? // 20px lines: the height of `text-sm`, with the bar in the middle of the line.
                  cn("my-0.5 h-4 rounded-sm", LINE_WIDTHS[index % LINE_WIDTHS.length])
                : "h-6 rounded-sm"
          }
        />
      ))}
    </div>
  );
}

/** One decorative placeholder block (size and round it with `className`). */
export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={cn("skeleton motion-safe:animate-shimmer", className ?? "h-6 rounded-sm")}
    />
  );
}
