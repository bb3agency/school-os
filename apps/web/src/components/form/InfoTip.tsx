"use client";

/*
 * Help behind an (i), and names for icon buttons. After the owner's Calevate `infoTip` and
 * Arc's `tooltip` (uiarc.dev, MIT, ./LICENSE-arc), rewritten for SchoolOS without Radix.
 */

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Icon } from "@/components/ui/Icon";
import { cn } from "@/lib/cn";
import { panelClasses, useDismiss, usePanelPlacement } from "./panel";

/**
 * A short explanation that most people need once: what "Regularised" counts, why a level is
 * chosen. Pressed, not hovered, so it works on a phone; Escape or a press elsewhere closes it.
 *
 * ```tsx
 * <InfoTip about={t("severity")}>{t("severityHelp")}</InfoTip>
 * ```
 *
 * Whatever a person needs to fill in a field, or to decide, stays on the page (a field's `hint`,
 * the dialog's consequence line). A sentence or two; more belongs in a guide.
 */
export function InfoTip({
  about,
  children,
  className,
}: {
  /** What it explains ("Severity"): the button is "About Severity". */
  about: string;
  children: ReactNode;
  className?: string;
}) {
  const t = useTranslations("formKit.info");
  const [open, setOpen] = useState(false);
  const id = useId();
  const root = useRef<HTMLSpanElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLSpanElement>(null);
  useDismiss(root, open, () => setOpen(false));
  usePanelPlacement(panel, open);
  return (
    <span
      ref={root}
      role="presentation"
      className={cn("relative inline-flex align-middle", className)}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !open) return;
        event.preventDefault();
        event.stopPropagation();
        setOpen(false);
        button.current?.focus();
      }}
    >
      <button
        ref={button}
        type="button"
        aria-label={t("about", { about })}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((value) => !value)}
        // 24px to look at, 44px to touch.
        className="relative inline-flex size-6 items-center justify-center rounded-full text-ink-muted hover:text-ink pointer-coarse:after:absolute pointer-coarse:after:-inset-2.5 pointer-coarse:after:content-['']"
      >
        <Icon name="info" className="size-4" />
      </button>
      {/* Always there, so what appears in it is read out. */}
      <span role="status">
        {open ? (
          <span
            ref={panel}
            id={id}
            className={cn(
              panelClasses,
              "block w-64 max-w-[calc(100vw-2rem)] p-3 text-start text-sm font-normal whitespace-normal text-ink",
            )}
          >
            {children}
          </span>
        ) : null}
      </span>
    </span>
  );
}

/** Long enough that crossing a row of icons opens nothing. */
const HOVER_PAUSE_MS = 400;

/**
 * The name of an icon-only button, for mouse and keyboard users who see no label. It repeats the
 * button's `aria-label` and nothing else (a phone has no hover), so it is hidden from screen
 * readers. Put one `IconButton` (or button) in it.
 *
 * ```tsx
 * <Tooltip label={t("rename")}><IconButton label={t("rename")} title={undefined}>…</IconButton></Tooltip>
 * ```
 *
 * WCAG 1.4.13: it stays while the pointer is on it, Escape takes it away, a press closes it.
 * Use it instead of `title`, which keyboard users never see. The compact sidebar keeps its own
 * (it must leave a clipped, scrolling column).
 */
export function Tooltip({
  label,
  children,
  className,
}: {
  label: string;
  children: ReactNode;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const panel = useRef<HTMLSpanElement>(null);
  usePanelPlacement(panel, open);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const hide = () => {
    window.clearTimeout(timer.current);
    setOpen(false);
  };
  return (
    <span
      role="presentation"
      className={cn("relative inline-flex", className)}
      onPointerEnter={(event) => {
        if (event.pointerType === "touch") return;
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setOpen(true), HOVER_PAUSE_MS);
      }}
      onPointerLeave={hide}
      onPointerDown={hide}
      onFocus={(event) => {
        // Only for keyboard focus: a click already knows what it pressed.
        if (event.target.matches(":focus-visible")) setOpen(true);
      }}
      onBlur={hide}
      onKeyDown={(event: KeyboardEvent) => {
        if (event.key !== "Escape" || !open) return;
        event.stopPropagation();
        event.preventDefault();
        hide();
      }}
    >
      {children}
      {open ? (
        <span
          ref={panel}
          aria-hidden="true"
          className={cn(
            panelClasses,
            "w-max max-w-56 border-ink bg-ink px-2 py-1 text-xs font-semibold text-white",
          )}
        >
          {label}
        </span>
      ) : null}
    </span>
  );
}
