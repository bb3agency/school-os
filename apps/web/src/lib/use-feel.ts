"use client";

import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { usedPointer, watchInput } from "./input-modality";
import { play, prefersReducedMotion, type DurationName } from "./motion";

/*
 * The small motions every screen shares (docs/17 §5.5, FR-UI-040..054). Each hook runs on
 * elements that are already in their final state, uses transform and opacity only, and does
 * nothing under reduced motion, without the Web Animations API, or (where the docstring says so)
 * after a key press. Ideas from Calevate's kit (popover-enter, live-enter, the segmented
 * control); written for SchoolOS.
 */

/** Back towards the corner it came from (the `.menu-in` entrance in reverse). */
const LEAVE_FRAMES: Keyframe[] = [
  { opacity: 1, transform: "none" },
  { opacity: 0, transform: "scale(0.97)" },
];

function canLeave(): boolean {
  return (
    usedPointer() &&
    typeof Element !== "undefined" &&
    typeof Element.prototype.animate === "function" &&
    !prefersReducedMotion()
  );
}

/**
 * Keeps a panel on screen while it leaves (120ms unless `duration` says otherwise, only after a pointer press; a key press closes
 * it at once). Render the panel while the result is true, and `inert` while `!open`, so a leaving
 * panel takes no focus, no click and no screen reader's attention:
 *
 *   const present = useLeave(open, panelRef);
 *   {present ? <div ref={panelRef} inert={!open} className="menu-in origin-top-right">…</div> : null}
 */
export function useLeave(
  open: boolean,
  ref: RefObject<HTMLElement | null>,
  duration: DurationName = "swap",
): boolean {
  const [present, setPresent] = useState(open);
  // Derived while rendering (React's documented pattern), so nothing renders twice.
  if (open && !present) setPresent(true);
  if (!open && present && !canLeave()) setPresent(false);

  useEffect(watchInput, []);

  useLayoutEffect(() => {
    if (open || !present) return;
    let live = true;
    const gone = () => {
      if (live) setPresent(false);
    };
    const animation = play(ref.current, LEAVE_FRAMES, duration, { fill: "forwards" });
    (animation ? animation.finished : Promise.resolve()).then(gone, gone);
    return () => {
      // Opened again half way: the panel is simply there.
      live = false;
      animation?.cancel();
    };
  }, [open, present, ref, duration]);

  return open || present;
}

/**
 * Fades `ref` in (120ms) when `key` changes after a pointer press: the next page, the next tab
 * panel. Opacity only, starting half visible, so reading can start at once and nothing shifts.
 * Never on the first render.
 */
export function useSwapFade(ref: RefObject<HTMLElement | null>, key: string): void {
  const last = useRef(key);
  useEffect(watchInput, []);
  useLayoutEffect(() => {
    if (last.current === key) return;
    last.current = key;
    if (!usedPointer()) return;
    const animation = play(ref.current, [{ opacity: 0.4 }, { opacity: 1 }], "swap");
    return () => animation?.cancel();
  }, [ref, key]);
}

interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

const between = (from: Box, to: Box, at: number): Box => ({
  x: from.x + (to.x - from.x) * at,
  y: from.y + (to.y - from.y) * at,
  width: from.width + (to.width - from.width) * at,
  height: from.height + (to.height - from.height) * at,
});

/**
 * The white thumb of a segmented control or tab list slides from the old choice to the new one
 * (150ms) after a pointer press. The selected item holds one `[data-thumb]` element; `track` is
 * the element around all items. Pressed again half way, it goes on from where it is.
 */
export function useSlidingThumb(track: RefObject<HTMLElement | null>, selected: string): void {
  const rest = useRef<{ key: string; box: Box } | null>(null);
  const run = useRef<{ animation: Animation; from: Box; to: Box } | null>(null);

  useEffect(watchInput, []);

  useLayoutEffect(() => {
    const root = track.current;
    const thumb = root?.querySelector<HTMLElement>("[data-thumb]");
    if (!root || !thumb) {
      rest.current = null;
      return;
    }
    const before = rest.current;
    if (before?.key === selected) return;
    const base = root.getBoundingClientRect();
    const rect = thumb.getBoundingClientRect();
    const to: Box = {
      x: rect.left - base.left,
      y: rect.top - base.top,
      width: rect.width,
      height: rect.height,
    };
    rest.current = { key: selected, box: to };
    if (!before || !usedPointer() || to.width === 0 || to.height === 0) return;

    const moving = run.current;
    const progress = moving?.animation.effect?.getComputedTiming().progress;
    const from =
      moving && typeof progress === "number"
        ? between(moving.from, moving.to, progress)
        : before.box;
    const animation = play(
      thumb,
      [
        {
          transform: `translate(${from.x - to.x}px, ${from.y - to.y}px) scale(${from.width / to.width}, ${from.height / to.height})`,
        },
        { transform: "none" },
      ],
      "quick",
    );
    run.current = animation ? { animation, from, to } : null;
  }, [track, selected]);
}

/** What each thing was when this browser session last saw it (ids only, gone on a reload). */
const lastSeen = new Map<string, boolean>();

/**
 * True when `done` turned true since this person last saw it on this computer in this session:
 * the day was closed here, or the last go-live step was finished on another screen and they came
 * back. A page opened on something finished long ago stays quiet. Pass `undefined` while loading.
 * Drives `Milestone celebrate`.
 */
export function useJustDone(key: string, done: boolean | undefined): boolean {
  const [seen, setSeen] = useState<{ key: string; done: boolean | undefined; just: boolean }>({
    key,
    done: undefined,
    just: false,
  });
  if (done !== undefined && (seen.key !== key || seen.done !== done)) {
    const before = seen.key === key && seen.done !== undefined ? seen.done : lastSeen.get(key);
    setSeen({ key, done, just: done && before === false });
  }
  useEffect(() => {
    if (done !== undefined) lastSeen.set(key, done);
  }, [key, done]);
  return seen.key === key && seen.just;
}

/** More than this many new rows at once is another page or filter, not something arriving. */
export const MAX_ARRIVALS = 3;

const ARRIVE_FRAMES: Keyframe[] = [
  { opacity: 0, transform: "translateY(-4px)" },
  { opacity: 1, transform: "none" },
];

/**
 * A row or list item that is added to a list already on screen (a saved entry, a new import, an
 * opened detail row) settles in over 200ms, so the eye finds it. Told from the list itself: up to
 * three new elements and nothing taken away. The first load, sorting, paging and filtering
 * replace rows and never move.
 */
export function useArrivals(ref: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    const list = ref.current;
    if (!list || typeof MutationObserver === "undefined") return;
    const observer = new MutationObserver((records) => {
      const added = new Set<Node>();
      let removed = 0;
      for (const record of records) {
        record.addedNodes.forEach((node) => added.add(node));
        removed += record.removedNodes.length;
      }
      if (removed > 0 || added.size === 0 || added.size > MAX_ARRIVALS) return;
      if (list.childElementCount <= added.size) return;
      for (const node of added) {
        if (node instanceof HTMLElement) play(node, ARRIVE_FRAMES, "enter");
      }
    });
    observer.observe(list, { childList: true });
    return () => observer.disconnect();
  }, [ref]);
}
