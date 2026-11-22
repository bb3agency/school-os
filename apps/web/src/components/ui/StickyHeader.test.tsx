import { act, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { PageHeader } from "./PageHeader";

/**
 * Sticky record headers (docs/17 §5, NFR-A11Y-002): from md up the record's header stays under
 * the top bar; the breadcrumb scrolls away; print and phones get a plain header; the stuck
 * state only changes a hairline (no layout shift, nothing animates); Tab never lands under it
 * (WCAG 2.4.11: the page's scroll padding grows by its height).
 */

type Callback = (entries: Partial<IntersectionObserverEntry>[]) => void;
let observers: { callback: Callback; options: IntersectionObserverInit | undefined }[] = [];

class FakeIntersectionObserver {
  constructor(callback: Callback, options?: IntersectionObserverInit) {
    observers.push({ callback, options });
  }
  observe() {}
  disconnect() {}
  unobserve() {}
  takeRecords() {
    return [];
  }
}

const CRUMBS = [
  { label: "Home", href: "/" },
  { label: "Students", href: "/students" },
  { label: "Sample student A" },
];

beforeEach(() => {
  observers = [];
  vi.stubGlobal("IntersectionObserver", FakeIntersectionObserver);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.documentElement.style.scrollPaddingTop = "";
  document.body.innerHTML = "";
});

function stickyHeader(): HTMLElement {
  const header = document.querySelector<HTMLElement>("[data-sticky-record]");
  if (!header) throw new Error("no sticky header");
  return header;
}

describe("NFR-A11Y-011 PageHeader sticky (record pages)", () => {
  it("a plain header is not sticky", () => {
    renderWithIntl(<PageHeader title="Students" breadcrumb={CRUMBS} />);
    expect(document.querySelector("[data-sticky-record]")).toBeNull();
    expect(screen.getByRole("banner")).not.toHaveClass("md:sticky");
  });

  it("sticks from md up, under the top bar, and is plain in print", () => {
    renderWithIntl(
      <PageHeader
        sticky
        title="Sample student A"
        breadcrumb={CRUMBS}
        description="Class 7-B · ADM/2019/0412"
        actions={<button type="button">Change status</button>}
      />,
    );
    const header = stickyHeader();
    expect(header.tagName).toBe("HEADER");
    expect(header).toHaveClass("md:sticky", "md:top-12", "bg-canvas", "print:static");
    // Phones: no sticky class without the md prefix.
    expect(header.className.split(/\s+/)).not.toContain("sticky");
    // The one h1, the key facts and the actions are inside the sticky bar.
    expect(header).toContainElement(screen.getByRole("heading", { level: 1 }));
    expect(header).toHaveTextContent("ADM/2019/0412");
    expect(header).toContainElement(screen.getByRole("button", { name: "Change status" }));
    // The breadcrumb scrolls away: outside the sticky bar, hidden in print.
    const trail = screen.getByRole("navigation");
    expect(header).not.toContainElement(trail);
    expect(trail.closest("[data-print='hide']")).not.toBeNull();
    // No motion: nothing transitions or animates on the bar.
    expect(header.className).not.toMatch(/transition|animate/);
  });

  it("marks itself stuck only at the top bar's edge, and grows the scroll padding", () => {
    const topbar = document.createElement("header");
    topbar.className = "shell-topbar";
    vi.spyOn(topbar, "getBoundingClientRect").mockReturnValue({ height: 49 } as DOMRect);
    document.body.append(topbar);
    const real = window.getComputedStyle;
    vi.spyOn(window, "getComputedStyle").mockImplementation((element, pseudo) => {
      const style = real(element, pseudo);
      return (element as HTMLElement).dataset.stickyRecord !== undefined
        ? ({ ...style, position: "sticky" } as CSSStyleDeclaration)
        : style;
    });
    renderWithIntl(<PageHeader sticky title="Sample student A" breadcrumb={CRUMBS} />);
    const header = stickyHeader();
    expect(header.style.top).toBe("49px");
    expect(document.documentElement.style.scrollPaddingTop).toMatch(/px$/);
    expect(observers.at(-1)?.options?.rootMargin).toBe("-50px 0px 0px 0px");

    const report = (top: number, ratio: number) =>
      act(() => {
        observers
          .at(-1)
          ?.callback([
            { intersectionRatio: ratio, boundingClientRect: { top } as DOMRectReadOnly },
          ]);
      });
    expect(header).not.toHaveAttribute("data-stuck");
    report(49, 0.98);
    expect(header).toHaveAttribute("data-stuck");
    report(120, 1);
    expect(header).not.toHaveAttribute("data-stuck");
  });

  it("gives the scroll padding back when the record page closes", () => {
    const real = window.getComputedStyle;
    vi.spyOn(window, "getComputedStyle").mockImplementation((element, pseudo) => {
      const style = real(element, pseudo);
      return (element as HTMLElement).dataset.stickyRecord !== undefined
        ? ({ ...style, position: "sticky" } as CSSStyleDeclaration)
        : style;
    });
    const view = renderWithIntl(<PageHeader sticky title="Sample student A" />);
    expect(document.documentElement.style.scrollPaddingTop).not.toBe("");
    view.unmount();
    expect(document.documentElement.style.scrollPaddingTop).toBe("");
  });
});
