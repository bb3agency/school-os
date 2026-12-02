import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Menu } from "@/components/ui/Menu";
import { Popover } from "@/components/ui/Popover";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { TBody } from "@/components/ui/TBody";
import { Tabs } from "@/components/ui/Tabs";
import { DURATION } from "./motion";
import { MAX_ARRIVALS, useJustDone } from "./use-feel";

/**
 * The shared small motions (docs/17 §5.5, FR-UI-040..047). jsdom has no Web Animations API, so it
 * is stubbed; without the stub everything must work at once, which every other test relies on.
 */

interface Played {
  element: Element;
  frames: Keyframe[];
  options: KeyframeAnimationOptions;
  finish: () => void;
}

let played: Played[] = [];
let reduced = false;

beforeEach(() => {
  played = [];
  reduced = false;
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: reduced && query.includes("reduce"),
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
  Element.prototype.animate = function animate(this: Element, frames, options) {
    let finish: () => void = () => undefined;
    const finished = new Promise<Animation>((resolve) => {
      finish = () => resolve({} as Animation);
    });
    played.push({
      element: this,
      frames: frames as Keyframe[],
      options: options as KeyframeAnimationOptions,
      finish,
    });
    return { finished, cancel: () => undefined, effect: null } as unknown as Animation;
  };
});

afterEach(() => {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(Element.prototype, "animate");
});

const entries = [{ id: "a", label: "Rename", onSelect: () => undefined }] as const;

describe("every shared motion (FR-UI-040)", () => {
  it("uses transform and opacity only and stays under 250ms", async () => {
    const user = userEvent.setup();
    render(<Menu label="More" entries={entries} />);
    render(
      <Tabs
        label="Record"
        items={[
          { id: "one", label: "One", panel: "First" },
          { id: "two", label: "Two", panel: "Second" },
        ]}
      />,
    );
    await user.click(screen.getByRole("button", { name: "More" }));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    await user.click(screen.getByRole("tab", { name: "Two" }));
    expect(played.length).toBeGreaterThan(1);
    for (const { frames, options } of played) {
      for (const frame of frames) {
        for (const property of Object.keys(frame))
          expect(["opacity", "transform"]).toContain(property);
      }
      expect(Number(options.duration)).toBeLessThan(250);
    }
  });
});

describe("overlays leave towards the button they came from (FR-UI-042)", () => {
  it("menu: after a pointer press it stays 120ms, inert, then goes", async () => {
    const user = userEvent.setup();
    render(<Menu label="More" entries={entries} />);
    await user.click(screen.getByRole("button", { name: "More" }));
    const menu = screen.getByRole("menu");
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    expect(menu).toBeInTheDocument();
    expect(menu).toHaveAttribute("inert");
    expect(screen.getByRole("button", { name: "More" })).toHaveAttribute("aria-expanded", "false");
    expect(played[0]?.element).toBe(menu);
    expect(played[0]?.options.duration).toBe(DURATION.swap);
    await act(async () => {
      played[0]?.finish();
      await Promise.resolve();
    });
    expect(menu).not.toBeInTheDocument();
  });

  it("menu and popover: Escape closes at once, nothing moves", async () => {
    const user = userEvent.setup();
    render(<Menu label="More" entries={entries} />);
    render(
      <Popover trigger="Columns" title="Columns">
        Panel
      </Popover>,
    );
    await user.click(screen.getByRole("button", { name: "More" }));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Columns" }));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(played).toHaveLength(0);
  });

  it("opened again while it leaves: it is there and usable", async () => {
    const user = userEvent.setup();
    render(
      <Popover trigger="Columns" title="Columns">
        Panel
      </Popover>,
    );
    const button = screen.getByRole("button", { name: "Columns" });
    await user.click(button);
    await user.click(button);
    expect(screen.getByText("Panel")).toHaveAttribute("inert");
    await user.click(button);
    expect(screen.getByRole("dialog", { name: "Columns" })).not.toHaveAttribute("inert");
    await act(async () => {
      played[0]?.finish();
      await Promise.resolve();
    });
    expect(screen.getByRole("dialog", { name: "Columns" })).toBeInTheDocument();
  });

  it("reduced motion: it closes at once", async () => {
    reduced = true;
    const user = userEvent.setup();
    render(<Menu label="More" entries={entries} />);
    await user.click(screen.getByRole("button", { name: "More" }));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    expect(screen.queryByRole("menu")).toBeNull();
    expect(played).toHaveLength(0);
  });
});

describe("tabs and segments (FR-UI-041)", () => {
  const items = [
    { id: "one", label: "One", panel: "First" },
    { id: "two", label: "Two", panel: "Second" },
  ];

  it("a pointer press fades the panel in; the arrow keys change it at once", async () => {
    const user = userEvent.setup();
    render(<Tabs label="Record" items={items} />);
    await user.click(screen.getByRole("tab", { name: "Two" }));
    expect(played.filter((p) => p.frames.some((f) => "opacity" in f))).toHaveLength(1);
    played = [];
    await user.keyboard("{ArrowLeft}");
    expect(screen.getByRole("tab", { name: "One" })).toHaveAttribute("aria-selected", "true");
    expect(played).toHaveLength(0);
  });

  it("exactly one segment holds the white thumb, and it follows the choice", async () => {
    const user = userEvent.setup();
    const { container } = render(
      <SegmentedControl
        legend="Show"
        options={[
          { value: "day", label: "One day" },
          { value: "month", label: "Month register" },
        ]}
      />,
    );
    const holder = () => container.querySelector("[data-thumb]")?.closest("label");
    expect(container.querySelectorAll("[data-thumb]")).toHaveLength(1);
    expect(holder()).toHaveTextContent("One day");
    await user.click(screen.getByRole("radio", { name: "Month register" }));
    expect(container.querySelectorAll("[data-thumb]")).toHaveLength(1);
    expect(holder()).toHaveTextContent("Month register");
  });

  it("the thumb slides from where the last choice was, also when pressed again half way", () => {
    const left: Record<string, number> = { "One day": 0, "Month register": 100, Year: 260 };
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function box(
      this: Element,
    ) {
      const label = this.closest("label")?.textContent ?? "";
      return new DOMRect(left[label] ?? 0, 0, label ? 100 : 400, 36);
    });
    render(
      <SegmentedControl
        legend="Show"
        options={Object.keys(left).map((label) => ({ value: label, label }))}
      />,
    );
    fireEvent.pointerDown(document.body);
    fireEvent.click(screen.getByRole("radio", { name: "Month register" }));
    expect(played[0]?.frames[0]?.transform).toBe("translate(-100px, 0px) scale(1, 1)");
    fireEvent.click(screen.getByRole("radio", { name: "Year" }));
    expect(played[1]?.frames[0]?.transform).toBe("translate(-160px, 0px) scale(1, 1)");
    vi.restoreAllMocks();
  });
});

describe("rows that arrive (FR-UI-044)", () => {
  function List({ ids }: { ids: readonly string[] }) {
    return (
      <table>
        <TBody>
          {ids.map((id) => (
            <tr key={id}>
              <td>{id}</td>
            </tr>
          ))}
        </TBody>
      </table>
    );
  }
  const settle = () => act(async () => Promise.resolve());

  it("a row added to a list on screen settles in; the first load does not move", async () => {
    const { rerender } = render(<List ids={["a", "b"]} />);
    await settle();
    expect(played).toHaveLength(0);
    rerender(<List ids={["new", "a", "b"]} />);
    await settle();
    expect(played.map((p) => p.element.textContent)).toEqual(["new"]);
  });

  it("paging, sorting and a big batch replace rows without moving", async () => {
    const { rerender } = render(<List ids={["a", "b"]} />);
    rerender(<List ids={["c", "d"]} />);
    await settle();
    rerender(<List ids={["d", "c"]} />);
    await settle();
    rerender(
      <List
        ids={["d", "c", ...Array.from({ length: MAX_ARRIVALS + 1 }, (_, index) => `row ${index}`)]}
      />,
    );
    await settle();
    expect(played).toHaveLength(0);
  });
});

describe("useJustDone (FR-UI-047)", () => {
  function Day({ of, done }: { of: string; done: boolean | undefined }) {
    return <p>{useJustDone(of, done) ? "just done" : "quiet"}</p>;
  }

  it("is true only when it turned done while this person was here", () => {
    const { rerender, unmount } = render(<Day of="t-day-1" done={undefined} />);
    rerender(<Day of="t-day-1" done={false} />);
    expect(screen.getByText("quiet")).toBeInTheDocument();
    rerender(<Day of="t-day-1" done />);
    expect(screen.getByText("just done")).toBeInTheDocument();
    // Another day that was closed long ago stays quiet.
    rerender(<Day of="t-day-0" done />);
    expect(screen.getByText("quiet")).toBeInTheDocument();
    unmount();
    // Opened again later: seen already.
    render(<Day of="t-day-1" done />);
    expect(screen.getByText("quiet")).toBeInTheDocument();
  });

  it("finished on another screen and come back: it still says so once", () => {
    const { unmount } = render(<Day of="t-live" done={false} />);
    unmount();
    const { unmount: leave } = render(<Day of="t-live" done />);
    expect(screen.getByText("just done")).toBeInTheDocument();
    leave();
    render(<Day of="t-live" done />);
    expect(screen.getByText("quiet")).toBeInTheDocument();
  });
});

it("without the Web Animations API everything changes at once", async () => {
  Reflect.deleteProperty(Element.prototype, "animate");
  function Toggle() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button onClick={() => setOpen(!open)}>Press</button>
        <Menu label="More" entries={entries} />
      </>
    );
  }
  const user = userEvent.setup();
  render(<Toggle />);
  await user.click(screen.getByRole("button", { name: "More" }));
  await user.click(screen.getByRole("button", { name: "Press" }));
  expect(screen.queryByRole("menu")).toBeNull();
});
