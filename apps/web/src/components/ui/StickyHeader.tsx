"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { cn } from "@/lib/cn";

/** Room kept between the sticky bars and a focused element (the `--sticky-offset` token). */
const FOCUS_ROOM = 16;

/**
 * The `<header>` of a record page that stays in view while the page scrolls (docs/17 §5,
 * "Sticky record header"): from md up it is `position: sticky` (Baseline widely available)
 * right under the console's top bar, on the canvas, so the record's name, its key facts and
 * the primary actions stay one glance away on a long record at 1366×768.
 *
 * - No layout shift: the header stays in flow; only its bottom hairline changes colour once it
 *   is stuck (an IntersectionObserver sets `data-stuck`; nothing moves, so nothing animates and
 *   reduced motion needs no extra rule).
 * - Its offset follows the top bar's real height (it wraps on narrow screens), measured with a
 *   ResizeObserver and set through the CSSOM (never a `style` attribute in markup, SEC-010).
 * - WCAG 2.4.11 (Focus not obscured): while it is sticky the page's `scroll-padding-top` grows by
 *   its height, so Tab never lands a field under it; the padding is given back on unmount.
 * - Phones (below md) and print: a plain header that scrolls away (`print:static`).
 */
export function StickyHeader({ className, children }: { className?: string; children: ReactNode }) {
  const ref = useRef<HTMLElement>(null);
  const [stuck, setStuck] = useState(false);

  useEffect(() => {
    const node = ref.current;
    if (!node || typeof IntersectionObserver === "undefined") return;
    const root = document.documentElement;
    const topbar = document.querySelector<HTMLElement>(".shell-topbar");
    let observer: IntersectionObserver | null = null;
    let offset = -1;

    const sync = () => {
      const sticky = getComputedStyle(node).position === "sticky";
      const next = topbar ? Math.round(topbar.getBoundingClientRect().height) : 0;
      node.style.top = sticky ? `${next}px` : "";
      root.style.scrollPaddingTop = sticky ? `${next + node.offsetHeight + FOCUS_ROOM}px` : "";
      if (!sticky) setStuck(false);
      if (next === offset && observer) return;
      offset = next;
      observer?.disconnect();
      // Stuck = its top edge sits on the top bar's bottom edge: the root is shrunk by one pixel
      // more than the offset, so a stuck header is never wholly inside it.
      observer = new IntersectionObserver(
        ([entry]) => {
          if (!entry) return;
          const atTop = entry.boundingClientRect.top <= offset + 1;
          setStuck(
            getComputedStyle(node).position === "sticky" && atTop && entry.intersectionRatio < 1,
          );
        },
        { threshold: [1], rootMargin: `-${offset + 1}px 0px 0px 0px` },
      );
      observer.observe(node);
    };

    sync();
    const resize = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(sync);
    resize?.observe(node);
    if (topbar) resize?.observe(topbar);
    return () => {
      resize?.disconnect();
      observer?.disconnect();
      root.style.scrollPaddingTop = "";
      node.style.top = "";
    };
  }, []);

  return (
    <header
      ref={ref}
      data-sticky-record=""
      data-stuck={stuck ? "" : undefined}
      className={cn(
        // Full bleed over the console gutter so rows never show beside it while it is stuck.
        "md:sticky md:top-12 md:z-20 md:-mx-[var(--shell-gutter)] md:px-[var(--shell-gutter)]",
        "border-b border-transparent bg-canvas data-stuck:border-border print:static print:border-0",
        className,
      )}
    >
      {children}
    </header>
  );
}
