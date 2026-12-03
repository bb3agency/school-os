"use client";

import { useState, type ReactNode } from "react";
import { cn } from "@/lib/cn";
import { cardClasses } from "./Card";
import { Icon } from "./Icon";

/**
 * A card that starts closed: work done once a month or once a term (reading a register sheet,
 * adding an exam, the thresholds of the rules) on a page people open every day for something
 * else.
 *
 *   <FoldCard title={t("title")} description={t("description")}>…</FoldCard>
 *
 * A native `<details>`: one press, the keyboard and the browser's find work, and what is typed
 * inside stays when it is closed again. The title is a heading, so the page's outline still has
 * it. Not for anything that must be seen before a decision, nor for the page's main job.
 */
export function FoldCard({
  title,
  description,
  defaultOpen = false,
  headingLevel = 2,
  id,
  className,
  children,
}: {
  title: ReactNode;
  /** What it is for, readable while it is closed. One line. */
  description?: ReactNode;
  defaultOpen?: boolean;
  headingLevel?: 2 | 3;
  id?: string;
  className?: string;
  children: ReactNode;
}) {
  // Read once: what the person opened or closed stays so when the page's data changes.
  const [open] = useState(defaultOpen);
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return (
    <details
      id={id}
      open={open || undefined}
      className={cn(cardClasses({ padding: "none" }), "group/fold", className)}
    >
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-3 rounded-xl px-4 py-3 hover:bg-surface-hover sm:px-5 [&::-webkit-details-marker]:hidden">
        <span className="min-w-0 flex-1">
          <Heading className="font-semibold text-ink">{title}</Heading>
          {description ? <span className="block text-sm text-ink-muted">{description}</span> : null}
        </span>
        <Icon
          name="chevronDown"
          className="size-4.5 shrink-0 text-ink-muted group-open/fold:rotate-180"
        />
      </summary>
      <div className="border-t border-border p-4 sm:p-5">{children}</div>
    </details>
  );
}
