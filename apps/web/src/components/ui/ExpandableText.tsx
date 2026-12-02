"use client";

// Adapted from Arc (uiarc.dev, MIT; see ../charts/LICENSE-arc).

import { useTranslations } from "next-intl";
import { useEffect, useId, useState, type ReactNode } from "react";
import { cn } from "@/lib/cn";

const CLAMP = {
  2: "line-clamp-2",
  3: "line-clamp-3",
  4: "line-clamp-4",
  6: "line-clamp-6",
} as const;

/**
 * Long words someone wrote (a note, an announcement), cut to a few lines with "Show all" only
 * when they really overflow.
 *
 *   <ExpandableText label="Note of 12/11/2026">{note.text}</ExpandableText>
 *
 * The whole text stays in the page: a screen reader reads it, the browser's find reaches it and
 * paper prints it in full. It opens at once, without a height animation. Text only: a link or a
 * button inside could take focus while hidden. Never for a record's fields or an error.
 */
export function ExpandableText({
  children,
  label,
  lines = 4,
  className,
}: {
  children: ReactNode;
  /** What the text is, read after the button's words when several are on a page. */
  label?: string;
  lines?: keyof typeof CLAMP;
  className?: string;
}) {
  const t = useTranslations("ui.expandable");
  const id = useId();
  const [node, setNode] = useState<HTMLDivElement | null>(null);
  const [open, setOpen] = useState(false);
  const [overflows, setOverflows] = useState(false);
  useEffect(() => {
    if (!node || open) return;
    const measure = () => setOverflows(node.scrollHeight > node.clientHeight + 1);
    const frame = window.requestAnimationFrame(measure);
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(node);
    return () => {
      window.cancelAnimationFrame(frame);
      observer?.disconnect();
    };
  }, [node, open, children, lines]);
  return (
    <div className={className}>
      <div
        ref={setNode}
        id={id}
        className={cn(
          "break-anywhere whitespace-pre-line",
          !open && `${CLAMP[lines]} print:line-clamp-none`,
        )}
      >
        {children}
      </div>
      {overflows ? (
        <button
          type="button"
          data-print="hide"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen((value) => !value)}
          className="inline-flex min-h-7 items-center rounded-sm text-sm font-semibold text-accent underline-offset-4 hover:underline pointer-coarse:min-h-11"
        >
          {open ? t("less") : t("more")}
          {label ? <span className="sr-only">: {label}</span> : null}
        </button>
      ) : null}
    </div>
  );
}
