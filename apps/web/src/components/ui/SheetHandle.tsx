"use client";

// The gesture is adapted from Arc's bottom sheet (uiarc.dev, MIT; see ../charts/LICENSE-arc).

import { useRef, type PointerEvent, type RefObject } from "react";
import { closeSheetFrom } from "@/lib/dialog-motion";
import { prefersReducedMotion } from "@/lib/motion";
import { NARROW_QUERY } from "@/lib/use-media-query";

/** A release faster than this (pixels per millisecond, downwards) closes the sheet. */
const FLICK = 0.5;
/** A release past this share of the sheet's height closes it. */
const FAR = 0.3;

/** Whether letting go closes the sheet: pulled far enough, or flicked down. */
export function releaseCloses(offset: number, velocity: number, height: number): boolean {
  if (offset <= 0) return false;
  return velocity > FLICK || offset > height * FAR;
}

/** Pulling up past the top gives a little and then resists. */
export function resist(over: number, height: number): number {
  return (over * height * 0.4) / (height + 0.4 * Math.abs(over));
}

/**
 * Something was typed or chosen in the dialog since it opened (or it is being sent): a slip of
 * the thumb must not throw it away, so the sheet springs back. Cancel and Escape still close it.
 */
export function hasUnsavedInput(dialog: HTMLElement): boolean {
  if (dialog.querySelector('[aria-busy="true"]')) return true;
  return [...dialog.querySelectorAll("input, textarea, select")].some((field) => {
    if (field instanceof HTMLInputElement) {
      if (field.type === "hidden") return false;
      if (field.type === "checkbox" || field.type === "radio") {
        return field.checked !== field.defaultChecked;
      }
      if (field.type === "file") return (field.files?.length ?? 0) > 0;
      return field.value !== field.defaultValue;
    }
    if (field instanceof HTMLTextAreaElement) return field.value !== field.defaultValue;
    if (!(field instanceof HTMLSelectElement)) return false;
    const usual = Math.max(
      0,
      [...field.options].findIndex((option) => option.defaultSelected),
    );
    return field.selectedIndex !== usual;
  });
}

interface Drag {
  id: number;
  from: number;
  /** The last few places, for the speed at the moment of letting go. */
  trail: { at: number; y: number }[];
}

/**
 * The grab strip at the top of a dialog on a phone, where every dialog is a bottom sheet
 * (docs/17 §5.7): pull it down, or flick it, and the sheet goes. First child of the `<dialog>`.
 *
 * Only the strip drags, so a list inside still scrolls. It is for touch on a narrow screen and
 * off under reduced motion; the close button, Cancel, Escape and the backdrop do the same, so it
 * is hidden from assistive technology.
 */
export function SheetHandle({ dialogRef }: { dialogRef: RefObject<HTMLDialogElement | null> }) {
  const drag = useRef<Drag | null>(null);

  function start(event: PointerEvent<HTMLDivElement>) {
    if (event.pointerType === "mouse" || drag.current || !dialogRef.current) return;
    if (prefersReducedMotion() || !window.matchMedia?.(NARROW_QUERY).matches) return;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    drag.current = {
      id: event.pointerId,
      from: event.clientY,
      trail: [{ at: event.timeStamp, y: event.clientY }],
    };
  }

  function move(event: PointerEvent<HTMLDivElement>) {
    const current = drag.current;
    const dialog = dialogRef.current;
    if (!current || !dialog || event.pointerId !== current.id) return;
    const pulled = event.clientY - current.from;
    const offset = pulled >= 0 ? pulled : resist(pulled, dialog.offsetHeight || 1);
    dialog.style.transform = `translateY(${offset}px)`;
    current.trail = [...current.trail.slice(-4), { at: event.timeStamp, y: event.clientY }];
  }

  function end(event: PointerEvent<HTMLDivElement>) {
    const current = drag.current;
    const dialog = dialogRef.current;
    if (!current || event.pointerId !== current.id) return;
    drag.current = null;
    if (!dialog) return;
    const first = current.trail[0] ?? { at: 0, y: current.from };
    const last = current.trail.at(-1) ?? first;
    const speed = (last.y - first.y) / Math.max(1, last.at - first.at);
    const offset = event.clientY - current.from;
    const closes =
      event.type !== "pointercancel" &&
      releaseCloses(offset, speed, dialog.offsetHeight || 1) &&
      !hasUnsavedInput(dialog);
    closeSheetFrom(dialog, Math.max(0, offset), closes);
  }

  return (
    <div
      aria-hidden="true"
      data-sheet-handle=""
      onPointerDown={start}
      onPointerMove={move}
      onPointerUp={end}
      onPointerCancel={end}
      className="hidden h-6 touch-none items-center justify-center max-sm:pointer-coarse:flex"
    >
      <span className="h-1 w-10 rounded-full bg-border-control" />
    </div>
  );
}
