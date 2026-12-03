import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

/**
 * A calm moment for the few big things a school finishes (docs/17 §5.5, FR-UI-047): the day's
 * collection closed, a section's report cards approved, the go-live checklist complete. A tick
 * lands and one ring spreads from it, once; the words are there from the first frame, and nothing
 * waits for the picture. Still under reduced motion.
 *
 * Not for saves (the SaveBar and `Alert live` say "Saved"), not for anything done every few
 * minutes, and never for a child's result.
 *
 *   <Milestone title="Day closed" celebrate={justClosed}>₹48,250.00 from 31 receipts.</Milestone>
 */
export function Milestone({
  title,
  children,
  actions,
  celebrate = false,
  className,
}: {
  title: ReactNode;
  children?: ReactNode;
  /** What comes next (one or two buttons). */
  actions?: ReactNode;
  /**
   * It happened just now, on this screen: the tick plays and the words are announced. Leave it
   * off when the page opens on something finished earlier.
   */
  celebrate?: boolean;
  className?: string;
}) {
  return (
    <div
      role={celebrate ? "status" : undefined}
      data-celebrate={celebrate ? "" : undefined}
      className={cn(
        "flex flex-wrap items-center gap-x-5 gap-y-3 rounded-xl border border-positive-border bg-success-soft p-4 sm:p-5",
        "print:border-black print:bg-white",
        className,
      )}
    >
      <span aria-hidden="true" className="relative flex size-12 shrink-0 text-success">
        <span className="milestone-ring absolute inset-0 rounded-full border-2 border-current opacity-0 print:hidden" />
        <svg viewBox="0 0 48 48" focusable="false" className="milestone-mark size-12">
          <circle cx="24" cy="24" r="22" fill="currentColor" />
          <path
            d="m15.5 24.8 6 6L33 18.6"
            fill="none"
            stroke="white"
            strokeWidth={3.5}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </span>
      <div className="min-w-0 flex-[1_1_16rem] space-y-1 text-sm text-ink">
        <p className="text-lg font-semibold text-success-ink print:text-black">{title}</p>
        {children ? <div>{children}</div> : null}
      </div>
      {actions ? (
        <div className="flex flex-wrap items-center gap-2" data-print="hide">
          {actions}
        </div>
      ) : null}
    </div>
  );
}
