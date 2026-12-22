import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { lazyPart } from "./LazyPart";

function notLoaded(): Error {
  const error = new Error("Failed to load chunk /_next/static/chunks/x.js");
  error.name = "ChunkLoadError";
  return error;
}

const Part = ({ name }: { name: string }) => <p>Import for {name}</p>;

describe("lazyPart (FR-SHW-063)", () => {
  it("a part that does not arrive says how to go on, and what is typed beside it stays", async () => {
    const load = vi
      .fn<() => Promise<typeof Part>>()
      .mockRejectedValueOnce(notLoaded())
      .mockResolvedValue(Part);
    const Lazy = lazyPart(load);
    renderWithIntl(
      <>
        <input aria-label="Mark" />
        <Lazy name="9A" />
      </>,
    );
    await userEvent.type(screen.getByLabelText("Mark"), "45");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /This part of the page did not load.*Check your internet connection, then try again/,
    );
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Import for 9A")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByLabelText("Mark")).toHaveValue("45");
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("shows at once the second time, without asking again", async () => {
    const load = vi.fn(async () => Part);
    const Lazy = lazyPart(load);
    const first = renderWithIntl(<Lazy name="9A" />);
    await screen.findByText("Import for 9A");
    first.unmount();
    renderWithIntl(<Lazy name="9B" />);
    expect(screen.getByText("Import for 9B")).toBeInTheDocument();
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("a quiet part keeps its plain form when it does not arrive", async () => {
    const load = vi.fn<() => Promise<typeof Part>>().mockRejectedValue(notLoaded());
    const Lazy = lazyPart(load, { Waiting: ({ name }) => <p>Plain {name}</p>, quiet: true });
    renderWithIntl(<Lazy name="answer" />);
    await vi.waitFor(() => expect(load).toHaveBeenCalled());
    await Promise.resolve();
    expect(screen.getByText("Plain answer")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
