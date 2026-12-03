"use client";

/**
 * Plot helpers shared by the SVG charts: measured width, the pointed-at place and its readout
 * (docs/17 §4.6a). Adapted from Arc (uiarc.dev, MIT; see ./LICENSE-arc).
 *
 * CSP: nothing here renders a `style` attribute. Geometry is SVG presentation attributes; the
 * readout, which exists only after a pointer action, is placed through the CSSOM.
 */

import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent,
  type ReactNode,
} from "react";

/** The width the server draws for; the browser measures and redraws at true size. */
const FIRST_WIDTH = 560;

/** A ref for the plot's box and its width in pixels, so axis text is never scaled. */
export function usePlotWidth(): [(node: HTMLDivElement | null) => void, number] {
  const [node, setNode] = useState<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(FIRST_WIDTH);
  useEffect(() => {
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => {
      const measured = Math.round(entries[0]?.contentRect.width ?? 0);
      if (measured > 0) setWidth(measured);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [node]);
  return [setNode, width];
}

export interface PlotPointer<T> {
  active: T | null;
  /** Spread on the element that catches the pointer. */
  handlers: {
    onPointerMove: (event: PointerEvent<Element>) => void;
    onPointerDown: (event: PointerEvent<Element>) => void;
    onPointerLeave: (event: PointerEvent<Element>) => void;
  };
}

/**
 * Which place the pointer is at. A mouse shows it while over the plot; a tap shows it until the
 * next tap elsewhere, so a teacher's finger never hides the answer. Escape clears it
 * (WCAG 1.4.13). `find` turns plot coordinates (0 to 1 on each axis) into a place.
 */
export function usePlotPointer<T>(find: (x: number, y: number) => T | null): PlotPointer<T> {
  const [active, setActive] = useState<T | null>(null);
  const plot = useRef<Element | null>(null);
  const shown = active !== null;
  useEffect(() => {
    if (!shown) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setActive(null);
    };
    const onDown = (event: globalThis.PointerEvent) => {
      if (!plot.current?.contains(event.target as Node)) setActive(null);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onDown);
    };
  }, [shown]);

  const place = (event: PointerEvent<Element>) => {
    plot.current = event.currentTarget;
    const box = event.currentTarget.getBoundingClientRect();
    if (box.width === 0 || box.height === 0) return;
    const x = Math.min(0.9999, Math.max(0, (event.clientX - box.left) / box.width));
    const y = Math.min(0.9999, Math.max(0, (event.clientY - box.top) / box.height));
    setActive(find(x, y));
  };
  return {
    active,
    handlers: {
      onPointerMove: place,
      onPointerDown: place,
      onPointerLeave: (event) => {
        if (event.pointerType === "mouse") setActive(null);
      },
    },
  };
}

/**
 * The small readout beside the place pointed at, kept inside the plot (it changes side past the
 * middle). It only repeats what the table says, so it is hidden from assistive technology with
 * the rest of the drawing.
 */
export function Readout({
  x,
  y,
  width,
  children,
}: {
  x: number;
  y: number;
  width: number;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    const own = node.offsetWidth;
    const wanted = x > width / 2 ? x - own - 12 : x + 12;
    node.style.left = `${Math.max(0, Math.min(width - own, wanted))}px`;
    node.style.top = `${Math.max(0, y)}px`;
  });
  return (
    <div
      ref={ref}
      data-print="hide"
      data-readout=""
      className="pointer-events-none absolute top-0 left-0 z-10 w-max max-w-[min(16rem,90%)] rounded-md border border-border bg-surface px-2.5 py-1.5 text-xs text-ink shadow-popover"
    >
      {children}
    </div>
  );
}
