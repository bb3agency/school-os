import type { MouseEvent } from "react";

/** The pages the API prints: our own origin only, so the opener may print the window it opened. */
const PRINT_PAGE = /^\/bff\/api\/v1\//;

function coarsePointer(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;
}

/**
 * Open an API print page and its print dialog in one press (FR-FIT-054). The pages carry no
 * scripts (their policy forbids them), so the window that opened them asks for the dialog.
 * `close`: the tab goes away after printing, as at the counter, where the next parent is waiting;
 * a page somebody may want to read stays. A phone has its own print flow: the page just opens.
 * Anything that is not a print page (an error, a sign-in) is shown and not printed.
 */
export function printPage(href: string, { close = false }: { close?: boolean } = {}): void {
  if (!PRINT_PAGE.test(href)) return;
  const view = window.open(href, "_blank");
  if (!view || coarsePointer()) return;
  const print = () => {
    if (view.closed || !view.document.querySelector("style")) return;
    if (close) view.addEventListener("afterprint", () => view.close(), { once: true });
    view.focus();
    view.print();
  };
  view.addEventListener("load", print, { once: true });
}

/**
 * `onClick` of a link to a print page: a plain press prints at once; Ctrl, Shift or the middle
 * button open the page as any link does.
 */
export function onPrintClick(options?: { close?: boolean }) {
  return (event: MouseEvent<HTMLAnchorElement>): void => {
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    printPage(event.currentTarget.getAttribute("href") ?? "", options);
  };
}
