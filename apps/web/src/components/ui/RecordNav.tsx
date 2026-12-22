"use client";

import { useEffect, useId } from "react";
import { Icon } from "@/components/ui/Icon";
import { Link, useRouter } from "@/i18n/navigation";
import { confirmLeave } from "@/features/sheets/unsaved";

/** Where a record sits in the list it was opened from. */
export interface RecordNeighbours {
  position: number;
  total: number;
  previous: string | null;
  next: string | null;
}

export function recordNeighbours(ids: readonly string[], id: string): RecordNeighbours | null {
  const index = ids.indexOf(id);
  if (index < 0) return null;
  return {
    position: index + 1,
    total: ids.length,
    previous: index > 0 ? (ids[index - 1] ?? null) : null,
    next: index < ids.length - 1 ? (ids[index + 1] ?? null) : null,
  };
}

/**
 * Previous / next record of a list someone works through, as links with P and N as keyboard
 * shortcuts while focus is not in a field or a dialog, so typing a value never moves on.
 */
export function RecordNav({
  neighbours,
  href,
  labels,
}: {
  neighbours: RecordNeighbours;
  href: (id: string) => string;
  labels: { nav: string; previous: string; next: string; position: string; keys: string };
}) {
  const router = useRouter();
  const hintId = useId();
  const previous = neighbours.previous ? href(neighbours.previous) : null;
  const next = neighbours.next ? href(neighbours.next) : null;
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target;
      if (
        target instanceof HTMLInputElement ||
        target instanceof HTMLTextAreaElement ||
        target instanceof HTMLSelectElement ||
        (target instanceof HTMLElement && target.isContentEditable) ||
        document.querySelector("dialog[open]")
      )
        return;
      const key = event.key.toLowerCase();
      const to = key === "p" ? previous : key === "n" ? next : null;
      if (!to) return;
      event.preventDefault();
      if (!confirmLeave()) return;
      router.push(to);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [previous, next, router]);
  const linkClass =
    "inline-flex min-h-6 items-center gap-1 font-semibold text-primary underline-offset-4 hover:underline pointer-coarse:min-h-11";
  return (
    <nav
      aria-label={labels.nav}
      aria-describedby={hintId}
      className="space-y-1 text-sm"
      data-print="hide"
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {previous ? (
          <Link href={previous} aria-keyshortcuts="P" className={linkClass}>
            <Icon name="chevronLeft" className="size-4" />
            {labels.previous}
          </Link>
        ) : null}
        <span className="num text-ink-muted">{labels.position}</span>
        {next ? (
          <Link href={next} aria-keyshortcuts="N" className={linkClass}>
            {labels.next}
            <Icon name="chevronRight" className="size-4" />
          </Link>
        ) : null}
      </div>
      <p id={hintId} className="text-xs text-ink-muted pointer-coarse:sr-only">
        {labels.keys}
      </p>
    </nav>
  );
}
