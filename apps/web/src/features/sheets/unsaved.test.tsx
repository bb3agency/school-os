import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { leaveSession } from "@/lib/bff/session-client";
import { resetUnsavedGuardForTesting, useUnsavedChangesWarning } from "./unsaved";

/**
 * Browser Back/Forward with unsaved sheet changes (US-701 AC5; docs/17 §4.1). A stand-in for
 * the Next.js router listens to `popstate` on `window` (bubble phase, registered first, like
 * the App Router) and records every history change it would render.
 */

const MESSAGE = "You have changes that are not saved. Leave this page?";
let routed: string[];
const router = () => routed.push(window.location.pathname);

beforeEach(() => {
  routed = [];
  window.history.replaceState({ __NA: true, page: "previous" }, "", "/previous");
  window.history.pushState({ __NA: true, page: "sheet" }, "", "/documents/d1/sheet");
  window.addEventListener("popstate", router);
});

afterEach(() => {
  window.removeEventListener("popstate", router);
  resetUnsavedGuardForTesting();
  vi.restoreAllMocks();
});

function back(): Promise<void> {
  return new Promise((resolve) => {
    window.addEventListener("popstate", () => setTimeout(resolve, 0), { once: true });
    window.history.back();
  });
}

describe("useUnsavedChangesWarning and the Back button", () => {
  it("leaves history alone while nothing is unsaved", async () => {
    const length = window.history.length;
    const confirm = vi.spyOn(window, "confirm");
    renderHook(() => useUnsavedChangesWarning(false, MESSAGE));
    expect(window.history.length).toBe(length);
    await back();
    expect(confirm).not.toHaveBeenCalled();
    expect(window.location.pathname).toBe("/previous");
    expect(routed).toEqual(["/previous"]);
  });

  it("asks on Back and stays on the page on Cancel, the router never sees it", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderHook(() => useUnsavedChangesWarning(true, MESSAGE));
    // One guard entry: same URL, the router's state kept.
    expect(window.history.state).toMatchObject({ __NA: true, page: "sheet" });
    window.history.back();
    await waitFor(() => expect(confirm).toHaveBeenCalledWith(MESSAGE));
    expect(window.location.pathname).toBe("/documents/d1/sheet");
    expect(window.history.state).toMatchObject({ __NA: true, page: "sheet" });
    expect(routed).toEqual([]);
    // Still guarded: a second Back asks again.
    window.history.back();
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(2));
    expect(window.location.pathname).toBe("/documents/d1/sheet");
  });

  it("goes back on OK, with no second question from beforeunload", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderHook(() => useUnsavedChangesWarning(true, MESSAGE));
    window.history.back();
    await waitFor(() => expect(window.location.pathname).toBe("/previous"));
    expect(routed).toContain("/previous");
    const unload = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(unload);
    expect(unload.defaultPrevented).toBe(false);
  });

  it("FR-ACC-049: asks nothing when the session is over, so a locked page never stays on the screen", () => {
    renderHook(() => useUnsavedChangesWarning(true, MESSAGE));
    const unload = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(unload()).toBe(true);
    const navigate = vi.fn(() => expect(unload()).toBe(false));
    leaveSession("/signed-out", navigate);
    expect(navigate).toHaveBeenCalledWith("/signed-out");
  });

  it("a jump of several entries asks too; OK hands the move to the router", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderHook(() => useUnsavedChangesWarning(true, MESSAGE));
    window.history.go(-2); // e.g. from the Back button's long-press list
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(window.location.pathname).toBe("/documents/d1/sheet");
    expect(routed).toEqual([]);
    confirm.mockReturnValue(true);
    window.history.go(-2);
    await waitFor(() => expect(routed).toEqual(["/previous"]));
    expect(confirm).toHaveBeenCalledTimes(2);
  });

  it("two warnings on one page share one guard entry", () => {
    const length = window.history.length;
    renderHook(() => {
      useUnsavedChangesWarning(true, MESSAGE);
      useUnsavedChangesWarning(true, "Your open cell has a change. Leave?");
    });
    expect(window.history.length).toBe(length + 1);
  });

  it("after saving, one Back still leaves the page without asking", async () => {
    const confirm = vi.spyOn(window, "confirm");
    const { rerender, unmount } = renderHook(
      ({ active }) => useUnsavedChangesWarning(active, MESSAGE),
      { initialProps: { active: true } },
    );
    const length = window.history.length;
    rerender({ active: false });
    rerender({ active: true }); // typing again re-uses the guard entry
    expect(window.history.length).toBe(length);
    rerender({ active: false });
    window.history.back();
    await waitFor(() => expect(window.location.pathname).toBe("/previous"));
    expect(confirm).not.toHaveBeenCalled();
    unmount();
  });

  it("cleans up on unmount: no warning on close and no question on Back", async () => {
    const confirm = vi.spyOn(window, "confirm");
    const { unmount } = renderHook(() => useUnsavedChangesWarning(true, MESSAGE));
    unmount();
    const unload = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(unload);
    expect(unload.defaultPrevented).toBe(false);
    window.history.back();
    await waitFor(() => expect(window.location.pathname).toBe("/previous"));
    expect(confirm).not.toHaveBeenCalled();
  });
});

describe("the guard after a move made while nothing was unsaved, and in-page links", () => {
  const settled = () => new Promise((resolve) => setTimeout(resolve, 30));

  it("FR-DDA-261: Back still asks on the next page after a saved form was left by a link", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const first = renderHook(({ active }) => useUnsavedChangesWarning(active, MESSAGE), {
      initialProps: { active: true },
    });
    first.rerender({ active: false }); // saved
    // A menu link: no warning is active, so the router simply pushes the next page.
    window.history.pushState({ __NA: true, page: "next" }, "", "/attendance");
    first.unmount();
    renderHook(() => useUnsavedChangesWarning(true, MESSAGE)); // something typed there
    window.history.back();
    await waitFor(() => expect(confirm).toHaveBeenCalledWith(MESSAGE));
    await settled();
    expect(window.location.pathname).toBe("/attendance");
    expect(routed).toEqual([]);
  });

  it("FR-DDA-262: a link to another part of the same page asks nothing and keeps the warning", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderHook(() => useUnsavedChangesWarning(true, MESSAGE));
    const link = document.createElement("a");
    link.href = "#sessions";
    document.body.appendChild(link);
    link.click();
    await settled();
    link.remove();
    expect(confirm).not.toHaveBeenCalled();
    expect(window.location.hash).toBe("#sessions");
    // Still guarded: Back to where the page was before the in-page link, then out of the page.
    window.history.back();
    await settled();
    expect(confirm).not.toHaveBeenCalled();
    window.history.back();
    await waitFor(() => expect(confirm).toHaveBeenCalledWith(MESSAGE));
    await settled();
    expect(window.location.pathname).toBe("/documents/d1/sheet");
  });
});

describe("the guard entry reached again, and several warnings at once", () => {
  const settled = () => new Promise((resolve) => setTimeout(resolve, 30));

  it("FR-DDA-511: Back to a page whose entries come back at once asks nothing on arrival", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    let restored = false;
    // Chromium ran the router's popstate listener before the guard's: the router draws the page
    // (kept marks are put back, so it is unsaved at once) while the same Back is still being
    // delivered. Registered before the guard's listener, this one stands for it.
    const restores = (event: PopStateEvent) => {
      if ((event.state as { page?: string } | null)?.page !== "sheet") return;
      window.removeEventListener("popstate", restores, true);
      restored = true;
      renderHook(() => useUnsavedChangesWarning(true, MESSAGE));
    };
    window.addEventListener("popstate", restores, true);
    const first = renderHook(() => useUnsavedChangesWarning(true, MESSAGE));
    // Left by a link: asked, then the router pushes the next page.
    const link = document.createElement("a");
    link.href = "/students";
    link.addEventListener("click", (event) => event.preventDefault()); // jsdom cannot navigate
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.history.pushState({ __NA: true, page: "next" }, "", "/students");
    first.unmount();
    confirm.mockClear();

    await back();
    await settled();
    expect(restored).toBe(true);
    expect(confirm).not.toHaveBeenCalled();
    expect(window.location.pathname).toBe("/documents/d1/sheet");
    // And one Back, with its question, still leaves it.
    window.history.back();
    await waitFor(() => expect(window.location.pathname).toBe("/previous"));
    expect(confirm).toHaveBeenCalledTimes(1);
  });

  it("FR-DDA-512: a link clicked with two warnings open asks once", () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    renderHook(() => {
      useUnsavedChangesWarning(true, MESSAGE);
      useUnsavedChangesWarning(true, "Your open cell has a change. Leave?");
    });
    const link = document.createElement("a");
    link.href = "/students";
    link.addEventListener("click", (event) => event.preventDefault()); // jsdom cannot navigate
    document.body.appendChild(link);
    link.click();
    link.remove();
    expect(confirm).toHaveBeenCalledTimes(1);
  });
});
