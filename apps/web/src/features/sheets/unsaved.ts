"use client";

import { useCallback, useEffect, useState } from "react";
import { SESSION_OVER_EVENT } from "@/lib/bff/session-client";

/**
 * Warn before unsaved sheet changes are lost (US-701 AC5; docs/17 §4.1 sheet grid).
 *
 * While `active`:
 * - closing, reloading or leaving the site asks the browser's own "Leave site?" question
 *   (`beforeunload`; the text is the browser's);
 * - a click on a link to another page of SchoolOS asks `message` first. The listener runs in
 *   the capture phase, before the router sees the click, and a "Cancel" stops it there;
 * - the browser's Back (and Forward) button inside SchoolOS asks `message` too, through a
 *   history guard entry (below).
 *
 * Nothing is asked when the session is over (Lock now, the idle timeout, somebody else signed in):
 * the changes can't be saved any more, and the page must not stay on a shared screen.
 *
 * Links that open elsewhere (`target`, modifier keys), downloads and links to this same page
 * pass through.
 */
/** Link clicks already asked about: several warnings on one page ask one question. */
const asked = new WeakSet<Event>();

export function useUnsavedChangesWarning(active: boolean, message: string): void {
  useEffect(() => {
    if (!active) return;
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (!leaving) event.preventDefault();
    };
    const onClick = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0 || asked.has(event)) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = event.target instanceof Element ? event.target.closest("a[href]") : null;
      if (!(link instanceof HTMLAnchorElement)) return;
      if ((link.target && link.target !== "_self") || link.hasAttribute("download")) return;
      const url = new URL(link.href, window.location.href);
      if (url.origin !== window.location.origin) return; // beforeunload asks
      if (url.pathname === window.location.pathname && url.search === window.location.search) {
        return;
      }
      asked.add(event);
      if (window.confirm(message)) {
        here = false; // the router is about to push a new entry above the guard entry
      } else {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    const over = () => {
      leaving = true;
    };
    const release = holdHistory(message);
    window.addEventListener(SESSION_OVER_EVENT, over);
    window.addEventListener("beforeunload", beforeUnload);
    document.addEventListener("click", onClick, true);
    return () => {
      release();
      window.removeEventListener(SESSION_OVER_EVENT, over);
      window.removeEventListener("beforeunload", beforeUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, [active, message]);
}

/**
 * A long form sent by its own button (FR-DDA-513): once something is typed or chosen in it,
 * leaving the page asks first. Give `onChange` to the `<form>`; call `sent` when the school has
 * what was typed.
 */
export function useTypedFormWarning(message: string): { onChange: () => void; sent: () => void } {
  const [typed, setTyped] = useState(false);
  useUnsavedChangesWarning(typed, message);
  return {
    onChange: useCallback(() => setTyped(true), []),
    sent: useCallback(() => setTyped(false), []),
  };
}

/* -------------------------------------------------------------- Back / Forward guard */

/*
 * Baseline Widely Available only (the Navigation API's cancelable `navigate` event is not): a
 * popstate cannot be cancelled, so the first active warning pushes a duplicate of the current
 * history entry (the guard entry: same URL, the router's own state plus a marker). Back then
 * lands on the original entry of the same page, and the `popstate` listener, registered in the
 * capture phase so it runs before the Next.js router's listener on `window`, holds the router
 * back and asks:
 * - Cancel: the guard entry is pushed again; the page never changed.
 * - OK: the guard is dropped and the navigation goes ahead (one more Back when the landing
 *   entry is this same page, otherwise the held popstate is handed to the router).
 *
 * When nothing is unsaved any more the guard entry stays in the history (an entry cannot be
 * removed without a traversal, which would race the next keystroke) but goes quiet: the next
 * Back that leaves it skips the duplicate, so Back still takes one press. One module-level
 * guard serves every hook on the page, so two active warnings never stack two entries.
 */

const KEY = "__sosUnsavedGuard";
const holders = new Map<symbol, string>();
let token: string | null = null; // marker of the guard entry we pushed (null: none)
let guardUrl = "";
let baseState: Record<string, unknown> = {};
let here = false; // the guard entry is the current entry
let leaving = false; // the person chose to leave: no second "Leave site?" question
let listening = false;
let serial = 0;

function isGuard(state: unknown): boolean {
  return (
    token !== null &&
    typeof state === "object" &&
    state !== null &&
    (state as Record<string, unknown>)[KEY] === token
  );
}

function pushGuard(): void {
  token = `${Date.now().toString(36)}-${++serial}`;
  // The router's state (`__NA` and its tree) is copied, so the Next.js router treats the
  // guard entry as its own and does not re-render on the push.
  window.history.pushState({ ...baseState, [KEY]: token }, "", guardUrl);
  here = true;
  if (!listening) {
    window.addEventListener("popstate", onPopState, true);
    listening = true;
  }
}

function dropGuard(): void {
  token = null;
  here = false;
  if (listening) {
    window.removeEventListener("popstate", onPopState, true);
    listening = false;
  }
}

function currentMessage(): string {
  return [...holders.values()].pop() ?? "";
}

/** An address without its "#part": the page it shows. */
function pageOf(href: string): string {
  return href.split("#", 1)[0] ?? href;
}

function onPopState(event: PopStateEvent): void {
  if (isGuard(event.state)) {
    here = true; // came back to the guard entry: the router restores this page as usual
    return;
  }
  if (!here) return;
  // FR-DDA-262: a link to another part of this page (the skip link, "Sessions" at the top of
  // the exam schedule) also fires popstate. Nothing is left, so nothing is asked.
  if (window.location.hash !== "" && pageOf(window.location.href) === pageOf(guardUrl)) return;
  here = false;
  const samePage = window.location.href === guardUrl;
  if (holders.size === 0) {
    // Quiet guard: skip the duplicate entry of this page.
    dropGuard();
    if (samePage) {
      event.stopImmediatePropagation();
      window.history.back();
    }
    return;
  }
  event.stopImmediatePropagation(); // the router stays on this page until the person answers
  if (!window.confirm(currentMessage())) {
    pushGuard();
    return;
  }
  dropGuard();
  leaving = true;
  if (samePage) {
    window.history.back();
    // Nowhere further back (a page opened in a new tab): stay guarded.
    window.setTimeout(() => {
      if (token === null && holders.size > 0 && window.location.href === guardUrl) {
        leaving = false;
        pushGuard();
      }
    }, 500);
  } else {
    window.dispatchEvent(new PopStateEvent("popstate", { state: event.state as unknown }));
  }
}

function holdHistory(message: string): () => void {
  const id = Symbol("unsaved");
  if (holders.size === 0) {
    leaving = false;
    // FR-DDA-261: a link followed while nothing was unsaved leaves the guard entry behind,
    // with no listener to say so. It is reused only while its own page is still on the screen;
    // on any other page Back would land on it and leave without asking.
    // FR-DDA-511: Back to a guard entry can draw its page, unsaved entries and all, before
    // `onPopState` has heard of that Back (the router's listener runs first): the entry on the
    // screen says it is the guard, so it is reused and nothing is asked on arrival.
    if (isGuard(window.history.state)) {
      here = true;
    } else if (!(token !== null && here && pageOf(window.location.href) === pageOf(guardUrl))) {
      guardUrl = window.location.href;
      const state: unknown = window.history.state;
      baseState = typeof state === "object" && state !== null ? { ...state } : {};
      delete baseState[KEY];
      pushGuard();
    }
  }
  holders.set(id, message);
  return () => {
    holders.delete(id);
  };
}

/**
 * FR-QA5-196: whether a screen open now holds changes not saved yet (any active warning). "Lock
 * now" asks first when it does, since locking drops them unasked.
 */
export function hasUnsavedChanges(): boolean {
  return holders.size > 0;
}

/**
 * Asked before a navigation this page makes by code (the Ctrl+K palette, the next and previous
 * record keys: a `router.push` that no click on a link and no `popstate` announces). True when
 * nothing is unsaved or the person chose to leave (FR-DDA-192, FR-DDA-103).
 */
export function mayLeavePage(): boolean {
  if (holders.size === 0 || leaving) return true;
  if (!window.confirm(currentMessage())) return false;
  here = false; // the router is about to push a new entry above the guard entry
  return true;
}

/** Tests only: forget the guard between test cases. */
export function resetUnsavedGuardForTesting(): void {
  holders.clear();
  dropGuard();
  leaving = false;
}
