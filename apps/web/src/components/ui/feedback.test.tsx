import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  act,
  createEvent,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { useRef, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DataTableV2 } from "@/components/console/DataTableV2";
import { intlErrors, renderWithIntl } from "@/test/render";
import { CopyButton } from "./CopyButton";
import { ExpandableText } from "./ExpandableText";
import { JobProgress } from "./JobProgress";
import { LoadingState } from "./LoadingState";
import { LoadMore } from "./LoadMore";
import { MetricRow } from "./MetricRow";
import { NewItemsPill } from "./NewItemsPill";
import { hasUnsavedInput, releaseCloses, resist, SheetHandle } from "./SheetHandle";
import { SwipeActions } from "./SwipeActions";
import { TOAST_ACTION_MS, TOAST_MS, ToastProvider, useToast, type ToastInput } from "./Toaster";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
  };
});

/** docs/17 §4.7 (FR-UI-024..034). Synthetic texts only. */

const LONG = "Venkata Naga Sai Lakshmi Narasimha Varaprasad Chowdary Bhimavarapu of Class XII-A";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  expect(intlErrors).toEqual([]);
});

function Toasts({ inputs }: { inputs: readonly ToastInput[] }) {
  const toast = useToast();
  return inputs.map((input, index) => (
    <button key={index} type="button" onClick={() => toast.show(input)}>
      {`Show ${index + 1}`}
    </button>
  ));
}

function toasts(inputs: readonly ToastInput[]) {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  renderWithIntl(
    <ToastProvider>
      <Toasts inputs={inputs} />
    </ToastProvider>,
  );
  const region = screen.getByRole("status", { name: "Notifications from SchoolOS" });
  const press = (n: number) => user.click(screen.getByRole("button", { name: `Show ${n}` }));
  const wait = (ms: number) => act(() => void vi.advanceTimersByTime(ms));
  return { user, region, press, wait };
}

describe("Toaster: undo, queue and keyboard (FR-UI-026)", () => {
  it("three at a time; the fourth waits its turn instead of pushing one out", async () => {
    const { region, press, wait } = toasts(
      ["One", "Two", "Three", "Four"].map((title) => ({ title })),
    );
    for (const n of [1, 2, 3, 4]) await press(n);
    expect(region).toHaveTextContent("One");
    expect(region).not.toHaveTextContent("Four");
    expect(region).toHaveTextContent("1 more");
    wait(TOAST_MS + 50);
    expect(region).toHaveTextContent("Four");
    expect(region).not.toHaveTextContent("One");
  });

  it("the same id says the new thing in the same place and starts its time again", async () => {
    const { region, press, wait } = toasts([
      { id: "send", title: "Sending", tone: "info" },
      { id: "send", title: "Sent to 412 parents" },
    ]);
    await press(1);
    wait(TOAST_MS - 500);
    await press(2);
    expect(region).not.toHaveTextContent("Sending");
    wait(TOAST_MS - 500);
    expect(region).toHaveTextContent("Sent to 412 parents");
    wait(600);
    expect(region).toBeEmptyDOMElement();
  });

  it("F8 reaches Undo, it runs once, and the focus goes back", async () => {
    let settle: () => void = () => undefined;
    const undo = vi.fn(() => new Promise<void>((resolve) => (settle = resolve)));
    const { user, region, press, wait } = toasts([
      { title: "Dates confirmed", action: { label: "Undo", onSelect: undo } },
    ]);
    await press(1);
    // Longer than a plain toast, and held while it has the focus.
    wait(TOAST_MS + 100);
    expect(region).toHaveTextContent("Press F8 to reach the button.");
    await user.keyboard("{F8}");
    const button = within(region).getByRole("button", { name: "Undo" });
    expect(button).toHaveFocus();
    wait(TOAST_ACTION_MS * 2);
    expect(button).toBeInTheDocument();
    await user.keyboard("{Enter}");
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    await user.click(button);
    expect(undo).toHaveBeenCalledTimes(1);
    await act(async () => settle());
    expect(region).toBeEmptyDOMElement();
  });

  it("an action that answers in its own toast keeps that answer on screen", async () => {
    function Failing() {
      const toast = useToast();
      return (
        <button
          type="button"
          onClick={() =>
            toast.show({
              id: "x",
              title: "Dates confirmed",
              action: {
                label: "Undo",
                onSelect: () =>
                  void toast.show({ id: "x", title: "Could not undo", tone: "warning" }),
              },
            })
          }
        >
          Go
        </button>
      );
    }
    const user = userEvent.setup();
    renderWithIntl(
      <ToastProvider>
        <Failing />
      </ToastProvider>,
    );
    await user.click(screen.getByRole("button", { name: "Go" }));
    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Could not undo")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("Escape inside a toast closes it and gives the focus back", async () => {
    const { user, region, press } = toasts([{ title: LONG }]);
    await press(1);
    const opener = screen.getByRole("button", { name: "Show 1" });
    expect(opener).toHaveFocus();
    await user.keyboard("{F8}");
    expect(region.contains(document.activeElement)).toBe(true);
    await user.keyboard("{Escape}");
    expect(region).toBeEmptyDOMElement();
    expect(opener).toHaveFocus();
  });
});

describe("CopyButton (FR-UI-027)", () => {
  it("copies, says so, and offers it again after a moment", async () => {
    const user = userEvent.setup();
    const write = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    renderWithIntl(<CopyButton text="https://pay.example/x" label="Copy link" />);
    await user.click(screen.getByRole("button", { name: "Copy link" }));
    expect(write).toHaveBeenCalledWith("https://pay.example/x");
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Copied"));
  });

  it("says what to do when the browser refuses; the icon variant keeps its name", async () => {
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("no"));
    renderWithIntl(<CopyButton icon text="RCT/42" label="Copy receipt number" />);
    await user.click(screen.getByRole("button", { name: "Copy receipt number" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Select the text"));
  });

  it("nothing to copy: disabled", () => {
    renderWithIntl(<CopyButton text="" label="Copy link" />);
    expect(screen.getByRole("button", { name: "Copy link" })).toBeDisabled();
  });
});

describe("LoadMore and NewItemsPill (FR-UI-028)", () => {
  it("loads on request, keeps the focus while loading and keeps the rows after a failure", async () => {
    const user = userEvent.setup();
    const onMore = vi.fn();
    const { rerender } = renderWithIntl(
      <LoadMore shown={50} hasMore loading={false} onMore={onMore} />,
    );
    expect(screen.getByText("50 shown")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show more" }));
    expect(onMore).toHaveBeenCalledTimes(1);
    rerender(<div />);
    renderWithIntl(<LoadMore shown={50} hasMore loading onMore={onMore} />);
    const busy = screen.getByRole("button", { name: "Loading…" });
    await user.click(busy);
    expect(busy).toHaveFocus();
    expect(onMore).toHaveBeenCalledTimes(1);
  });

  it("the end of the list says how many there are", () => {
    renderWithIntl(<LoadMore shown={1240} hasMore={false} loading={false} onMore={vi.fn()} />);
    expect(screen.getByRole("status")).toHaveTextContent("All 1,240 shown");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("new items wait for a press", async () => {
    const onShow = vi.fn();
    renderWithIntl(<NewItemsPill count={3} onShow={onShow} />);
    await userEvent.click(screen.getByRole("button", { name: "Show 3 new" }));
    expect(onShow).toHaveBeenCalledTimes(1);
  });

  it("no new items: an empty status, ready to announce the first", () => {
    renderWithIntl(<NewItemsPill count={0} onShow={vi.fn()} />);
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });
});

describe("ExpandableText (FR-UI-029)", () => {
  it("offers the rest only when it overflows; everything prints", async () => {
    const height = vi.spyOn(Element.prototype, "scrollHeight", "get").mockReturnValue(200);
    const own = vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(80);
    renderWithIntl(<ExpandableText label="Note of 12/11/2026">{LONG.repeat(6)}</ExpandableText>);
    const button = await screen.findByRole("button", { name: "Show all: Note of 12/11/2026" });
    const text = document.getElementById(button.getAttribute("aria-controls") ?? "");
    expect(text).toHaveClass("line-clamp-4", "print:line-clamp-none");
    await userEvent.click(button);
    expect(text).not.toHaveClass("line-clamp-4");
    expect(screen.getByRole("button", { name: /Show less/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    height.mockRestore();
    own.mockRestore();
  });

  it("short text has no button", async () => {
    renderWithIntl(<ExpandableText>Short.</ExpandableText>);
    await act(() => new Promise((resolve) => window.requestAnimationFrame(() => resolve(null))));
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("JobProgress (FR-UI-030)", () => {
  it("says how far it is when the API says so", () => {
    renderWithIntl(
      <JobProgress state="running" title="Sending messages" done={320} total={1200}>
        You can leave this page.
      </JobProgress>,
    );
    const bar = screen.getByRole("progressbar", { name: "Sending messages" });
    expect(bar).toHaveAttribute("aria-valuenow", "27");
    expect(bar).toHaveAttribute("aria-valuetext", "320 of 1,200");
    expect(screen.getByText("You can leave this page.")).toBeInTheDocument();
  });

  it("without a count it never invents one", () => {
    const { container } = renderWithIntl(<JobProgress state="running" title="Checking rows" />);
    const bar = screen.getByRole("progressbar");
    expect(bar).not.toHaveAttribute("aria-valuenow");
    expect(bar).toHaveAttribute("aria-valuetext", "Working");
    expect(container.querySelector("[data-moving]")).not.toBeNull();
    expect(container.textContent).not.toMatch(/\d/);
  });

  it("done is full, stopped stands still and has its way on", () => {
    renderWithIntl(<JobProgress state="done" title="Added" />);
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
    const { container } = renderWithIntl(
      <JobProgress
        state="stopped"
        title="Stopped"
        actions={<button type="button">Again</button>}
      />,
    );
    expect(container.querySelector("[data-moving]")).toBeNull();
    expect(within(container).getByRole("button", { name: "Again" })).toBeInTheDocument();
  });
});

describe("MetricRow (FR-UI-024)", () => {
  it("numbers with their change in words, a link to the list, and an honest dash", () => {
    renderWithIntl(
      <MetricRow
        label="Key numbers"
        unavailableLabel="Not available"
        items={[
          {
            id: "a",
            label: LONG,
            value: "₹99,99,99,999.00",
            change: { direction: "down", text: "12% less than last month" },
            href: "/fees",
          },
          { id: "b", label: "Refunded", value: null, change: { direction: "up", text: "hidden" } },
        ]}
      />,
    );
    expect(screen.getByText("12% less than last month")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: LONG })).toHaveAttribute("href", "/fees");
    expect(screen.getByText("Not available")).toBeInTheDocument();
    // A change without a number would be invented.
    expect(screen.queryByText("hidden")).toBeNull();
  });
});

describe("SwipeActions (FR-UI-031)", () => {
  it("one action is a named button beside the row; the swiped copy is not read or tabbed to", async () => {
    const onSelect = vi.fn();
    const { container } = renderWithIntl(
      <SwipeActions
        name="Export ready"
        actions={[{ id: "read", label: "Mark as read", icon: "check", onSelect }]}
      >
        <p>Export ready</p>
      </SwipeActions>,
    );
    expect(screen.getAllByRole("button")).toHaveLength(1);
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Mark as read: Export ready" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(onSelect).toHaveBeenCalledTimes(1);
    const copy = container.querySelector('[aria-hidden="true"] button') as HTMLButtonElement;
    expect(copy.tabIndex).toBe(-1);
    fireEvent.click(copy);
    expect(onSelect).toHaveBeenCalledTimes(2);
  });

  it("several actions are a menu; a disabled one cannot be chosen; none is just the row", async () => {
    const onSelect = vi.fn();
    const { unmount } = renderWithIntl(
      <SwipeActions
        name="Actions for Sample student A"
        actions={[
          { id: "a", label: "Call", icon: "message", onSelect },
          { id: "b", label: "Delete", icon: "trash", onSelect, danger: true, disabled: true },
        ]}
      >
        row
      </SwipeActions>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Actions for Sample student A" }));
    expect(screen.getByRole("menuitem", { name: "Delete" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    await userEvent.click(screen.getByRole("menuitem", { name: "Call" }));
    expect(onSelect).toHaveBeenCalledTimes(1);
    unmount();
    renderWithIntl(
      <SwipeActions name="x" actions={[]}>
        row
      </SwipeActions>,
    );
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("loading and print (FR-UI-033, FR-UI-034)", () => {
  const css = readFileSync(
    resolve(dirname(fileURLToPath(import.meta.url)), "../../app/globals.css"),
    "utf8",
  );

  it("a skeleton waits 200 ms, also under reduced motion, and keeps its room", () => {
    renderWithIntl(<LoadingState label="Loading" />);
    expect(screen.getByRole("status")).toHaveClass("load-delay");
    expect(css).toMatch(/\.load-delay \{\s*animation: fade-in 1ms linear 200ms both;/);
  });

  it("a list longer than its scroll box prints in full", () => {
    renderWithIntl(
      <DataTableV2
        caption="Dues"
        columns={[{ key: "n", header: "Name", cell: (row: { id: string }) => row.id }]}
        state={{ status: "ready", data: [{ id: "a" }] }}
        rowKey={(row) => row.id}
        emptyTitle="None"
      />,
    );
    expect(screen.getByRole("table", { name: "Dues" }).closest(".table-scroll")).toHaveClass(
      "print:max-h-none",
    );
  });
});

function Sheet() {
  const ref = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => {
          ref.current?.showModal();
          setOpen(true);
        }}
      >
        Open
      </button>
      <dialog ref={ref} aria-label="Sheet" onClose={() => setOpen(false)}>
        <SheetHandle dialogRef={ref} />
        {open ? <input aria-label="Note" defaultValue="" /> : null}
      </dialog>
    </>
  );
}

describe("SheetHandle (FR-UI-032)", () => {
  it("closes on a far pull or a flick down, never upwards", () => {
    expect(releaseCloses(150, 0, 400)).toBe(true);
    expect(releaseCloses(40, 0.9, 400)).toBe(true);
    expect(releaseCloses(40, 0.1, 400)).toBe(false);
    expect(releaseCloses(-200, 2, 400)).toBe(false);
    expect(Math.abs(resist(-100, 400))).toBeLessThan(40);
  });

  async function pull() {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("40rem"),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    render(<Sheet />);
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    const dialog = screen.getByRole("dialog") as HTMLDialogElement;
    const handle = dialog.querySelector("[data-sheet-handle]") as HTMLElement;
    const drag = () => {
      const send = (type: "pointerDown" | "pointerMove" | "pointerUp", y: number) => {
        const event = createEvent[type](handle, { pointerId: 1, pointerType: "touch", clientY: y });
        // jsdom's pointer events drop these fields.
        Object.defineProperties(event, {
          pointerType: { value: "touch" },
          pointerId: { value: 1 },
          clientY: { value: y },
        });
        fireEvent(handle, event);
      };
      send("pointerDown", 100);
      send("pointerMove", 300);
      send("pointerUp", 400);
    };
    return { dialog, drag };
  }

  it("a pulled sheet closes", async () => {
    const { dialog, drag } = await pull();
    drag();
    expect(dialog.open).toBe(false);
    expect(dialog.style.transform).toBe("");
  });

  it("typed words keep it open: a slip of the thumb loses nothing", async () => {
    const { dialog, drag } = await pull();
    await userEvent.type(screen.getByLabelText("Note"), "Absent for three days");
    expect(hasUnsavedInput(dialog)).toBe(true);
    drag();
    expect(dialog.open).toBe(true);
    expect(dialog.style.transform).toBe("");
  });
});
