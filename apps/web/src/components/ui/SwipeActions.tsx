"use client";

// Adapted from Arc (uiarc.dev, MIT; see ../charts/LICENSE-arc): the browser's own scrolling
// does the swipe, as a scroll-snap track; there is no gesture script.

import { useRef, type ReactNode } from "react";
import { cn } from "@/lib/cn";
import { IconButton } from "./Button";
import { Icon, type IconName } from "./Icon";
import { Menu } from "./Menu";

export interface SwipeAction {
  id: string;
  /** A verb ("Mark as read"). */
  label: string;
  icon: IconName;
  onSelect: () => void;
  danger?: boolean;
  disabled?: boolean;
}

/**
 * A list row whose actions also come out when a thumb swipes it left (phones and tablets).
 *
 *   <SwipeActions name="Certificate ready" actions={[{ id: "read", label: "Mark as read",
 *     icon: "check", onSelect }]}>…the row…</SwipeActions>
 *
 * Swiping is never the only way: the same actions are always in view at the end of the row, as
 * one icon button or a "⋯" menu, and those are what the keyboard and a screen reader use. A
 * swipe only shows the actions; nothing happens until one is pressed, so a slip costs nothing.
 * With no actions it is just the row. Anything that cannot be undone asks first, in a dialog
 * the action opens.
 */
export function SwipeActions({
  name,
  actions,
  children,
  className,
}: {
  /** The row's name, for the buttons ("Mark as read: Certificate ready"). */
  name: string;
  actions: readonly SwipeAction[];
  children: ReactNode;
  className?: string;
}) {
  const track = useRef<HTMLDivElement>(null);
  const only = actions.length === 1 ? actions[0] : undefined;

  function choose(action: SwipeAction) {
    track.current?.scrollTo?.({ left: 0 });
    action.onSelect();
  }

  return (
    <div className={cn("flex min-w-0 items-start gap-1", className)} data-swipe="">
      <div
        ref={track}
        className={cn(
          "min-w-0 flex-1",
          actions.length > 0 &&
            "pointer-coarse:flex pointer-coarse:snap-x pointer-coarse:snap-mandatory pointer-coarse:overflow-x-auto pointer-coarse:overscroll-x-contain pointer-coarse:[scrollbar-width:none]",
        )}
      >
        <div className="min-w-0 pointer-coarse:w-full pointer-coarse:shrink-0 pointer-coarse:snap-start">
          {children}
        </div>
        {actions.length > 0 ? (
          <div
            aria-hidden="true"
            data-print="hide"
            className="hidden shrink-0 snap-end items-stretch gap-px ps-2 pointer-coarse:flex"
          >
            {actions.map((action) => (
              <button
                key={action.id}
                type="button"
                // The button or menu beside the row is the one for the keyboard.
                tabIndex={-1}
                disabled={action.disabled}
                onClick={() => choose(action)}
                className={cn(
                  "flex min-h-11 w-20 flex-col items-center justify-center gap-1 rounded-md px-1 text-center text-xs font-semibold disabled:opacity-60",
                  action.danger ? "bg-danger text-white" : "bg-accent text-on-accent",
                )}
              >
                <Icon name={action.icon} className="size-5" />
                {action.label}
              </button>
            ))}
          </div>
        ) : null}
      </div>
      {only ? (
        <IconButton
          label={`${only.label}: ${name}`}
          variant="ghost"
          size="sm"
          disabled={only.disabled}
          onClick={() => choose(only)}
          data-print="hide"
        >
          <Icon name={only.icon} className="size-4" />
        </IconButton>
      ) : actions.length > 1 ? (
        <Menu
          label={name}
          entries={actions.map((action) => ({
            id: action.id,
            label: action.label,
            icon: action.icon,
            onSelect: () => choose(action),
            ...(action.danger ? { danger: true } : {}),
            ...(action.disabled ? { disabled: true } : {}),
          }))}
        />
      ) : null}
    </div>
  );
}
