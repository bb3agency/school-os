"use client";

import { useSyncExternalStore } from "react";

/**
 * Which groups of a long menu are open (FR-FIT-132). Opened and closed groups last for the tab;
 * "Show the whole menu" is a preference of this computer, like the compact sidebar: no personal
 * data, and every storage access may fail (then the choice lasts for the tab).
 */
export const MENU_STORAGE_KEY = "sos.menu";
export const MENU_WHOLE = "whole";

interface Folds {
  whole: boolean;
  chosen: Readonly<Record<string, boolean>>;
}

const START: Folds = { whole: false, chosen: {} };
let folds: Folds | null = null;
const listeners = new Set<() => void>();

function storage(): Storage | null {
  try {
    // A UI preference only (see above); never tokens or personal data.
    // eslint-disable-next-line no-restricted-properties
    return window.localStorage;
  } catch {
    return null;
  }
}

function read(): Folds {
  if (folds === null) {
    let whole = false;
    try {
      whole = storage()?.getItem(MENU_STORAGE_KEY) === MENU_WHOLE;
    } catch {
      // Blocked site data: the folded menu.
    }
    folds = { ...START, whole };
  }
  return folds;
}

function write(next: Folds): void {
  folds = next;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Forget what was opened (tests). */
export function resetMenuFolds(): void {
  folds = null;
}

export function useMenuFolds() {
  const state = useSyncExternalStore(subscribe, read, () => START);
  return {
    whole: state.whole,
    /** Open when the person opened it, or by itself while it holds the current page. */
    isOpen: (id: string, current: boolean) => state.chosen[id] ?? (state.whole || current),
    set: (id: string, open: boolean) =>
      write({ ...read(), chosen: { ...read().chosen, [id]: open } }),
    toggleWhole: () => {
      const whole = !read().whole;
      write({ whole, chosen: {} });
      try {
        if (whole) storage()?.setItem(MENU_STORAGE_KEY, MENU_WHOLE);
        else storage()?.removeItem(MENU_STORAGE_KEY);
      } catch {
        // Storage full or blocked: the choice lasts for this tab only.
      }
    },
  };
}
