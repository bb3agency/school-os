import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export type AlertTone = "info" | "success" | "warning" | "danger";

const tones: Record<AlertTone, string> = {
  info: "border-info-border border-l-info-ink bg-info-soft text-info-ink",
  success: "border-success-ink/25 border-l-success-ink bg-success-soft text-success-ink",
  warning: "border-warning-border/40 border-l-warning-border bg-warning-soft text-warning-ink",
  danger: "border-danger/30 border-l-danger bg-danger-soft text-danger",
};

const icons: Record<AlertTone, ReactNode> = {
  info: <path d="M12 8h.01M11 12h1v5h1" />,
  success: <path d="m8 12.5 2.5 2.5L16 9.5" />,
  warning: <path d="M12 8v5m0 3h.01" />,
  danger: <path d="M12 8v5m0 3h.01" />,
};

export interface AlertProps {
  tone?: AlertTone;
  title?: ReactNode;
  children?: ReactNode;
  className?: string | undefined;
  /**
   * Announce to screen readers when the alert appears after an action
   * (e.g. a form result). Leave false for alerts present on page load.
   */
  live?: boolean;
  /**
   * Take focus when the alert appears: for a save whose form starts again (the pressed button
   * is gone, and focus would fall back to the top of the page).
   */
  focusOnMount?: boolean;
  /** A small control beside the title ("Hide" on an announcement). */
  aside?: ReactNode;
}

/** Only when nothing has focus: never takes it from a field the person went on to. */
function takeFocus(element: HTMLDivElement | null): void {
  const active = document.activeElement;
  if (element && (active === null || active === document.body)) element.focus();
}

export function Alert({
  tone = "info",
  title,
  children,
  className,
  live = false,
  focusOnMount = false,
  aside,
}: AlertProps) {
  const role = live ? (tone === "danger" ? "alert" : "status") : undefined;
  return (
    <div
      role={role}
      {...(focusOnMount ? { ref: takeFocus, tabIndex: -1 } : {})}
      className={cn(
        "flex gap-3 rounded-lg border border-l-4 p-4 print:border-black print:bg-white print:text-black",
        // A result that appears after an action rises in (200ms; still under reduced motion).
        live && "alert-in",
        tones[tone],
        className,
      )}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 24 24"
        className="mt-0.5 size-5 shrink-0"
        fill="none"
        stroke="currentColor"
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <circle cx="12" cy="12" r="9" />
        {icons[tone]}
      </svg>
      <div className="min-w-0 flex-1 space-y-1 text-sm">
        {title ? <p className="font-semibold">{title}</p> : null}
        {children ? <div>{children}</div> : null}
      </div>
      {aside ? (
        <div className="-my-1 shrink-0" data-print="hide">
          {aside}
        </div>
      ) : null}
    </div>
  );
}
