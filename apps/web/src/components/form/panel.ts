"use client";

import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";
import { inlineShift } from "@/components/ui/keep-in-view";

/** A panel under its control; `usePanelPlacement` sets `data-side="top"` when it opens upwards. */
export const panelClasses =
  "overlay-panel menu-in absolute start-0 top-full z-40 mt-1 " +
  "data-[side=top]:top-auto data-[side=top]:bottom-full data-[side=top]:mt-0 data-[side=top]:mb-1";

interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** The part of the screen a panel inside `node` can use: a scrolling dialog body clips it. */
function visibleBox(node: HTMLElement): Box {
  const box: Box = {
    left: 0,
    top: 0,
    right: document.documentElement.clientWidth || window.innerWidth,
    bottom: window.innerHeight,
  };
  for (let parent = node.parentElement; parent; parent = parent.parentElement) {
    if (parent === document.body || parent === document.documentElement) break;
    const { overflowX, overflowY } = getComputedStyle(parent);
    if (!/auto|scroll|hidden|clip/.test(`${overflowX} ${overflowY}`)) continue;
    const rect = parent.getBoundingClientRect();
    box.left = Math.max(box.left, rect.left);
    box.top = Math.max(box.top, rect.top);
    box.right = Math.min(box.right, rect.right);
    box.bottom = Math.min(box.bottom, rect.bottom);
  }
  return box;
}

/**
 * Keeps an open panel usable where it opens, in a page or in a dialog whose body scrolls:
 * sideways it is nudged into view; when there is no room below but enough above it opens
 * upwards; otherwise the page or dialog scrolls just enough. CSSOM and a data attribute only
 * (no style attribute is ever rendered, SEC-010); anchor positioning is not Baseline widely
 * available. Pass `size` (the number of rows) to place it again when its height changes.
 */
export function usePanelPlacement(
  ref: RefObject<HTMLElement | null>,
  open: boolean,
  size = 0,
): void {
  useLayoutEffect(() => {
    const panel = ref.current;
    const anchor = panel?.parentElement;
    if (!open || !panel || !anchor) return;
    const place = () => {
      panel.style.translate = "";
      delete panel.dataset.side;
      const box = visibleBox(panel);
      const rect = panel.getBoundingClientRect();
      const shift = inlineShift(rect.left - box.left, rect.right - box.left, box.right - box.left);
      if (shift !== 0) panel.style.translate = `${Math.round(shift)}px 0`;
      if (rect.bottom <= box.bottom) return;
      const above = anchor.getBoundingClientRect().top - box.top;
      if (above >= rect.height + 8) panel.dataset.side = "top";
      else panel.scrollIntoView?.({ block: "nearest" });
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [ref, open, size]);
}

/** Closes an open panel on a press outside `root` or when focus leaves it. */
export function useDismiss(
  root: RefObject<HTMLElement | null>,
  open: boolean,
  close: () => void,
): void {
  const latest = useRef(close);
  useEffect(() => {
    latest.current = close;
  });
  useEffect(() => {
    const node = root.current;
    if (!open || !node) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!node.contains(event.target as Node)) latest.current();
    };
    const onFocusOut = (event: FocusEvent) => {
      const next = event.relatedTarget as Node | null;
      if (next && !node.contains(next)) latest.current();
    };
    document.addEventListener("pointerdown", onPointerDown);
    node.addEventListener("focusout", onFocusOut);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      node.removeEventListener("focusout", onFocusOut);
    };
  }, [root, open]);
}
