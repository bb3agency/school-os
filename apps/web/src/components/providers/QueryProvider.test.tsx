import { onlineManager } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useApiMutation, useApiQuery } from "@/lib/bff/query";
import { QueryProvider } from "./QueryProvider";

/** The connection drops: a page says so and a save is refused, nothing waits in silence. */

afterEach(() => onlineManager.setOnline(true));

const offline = () => Promise.reject(new TypeError("Failed to fetch"));

function Rows({ load }: { load: () => Promise<string> }) {
  const state = useApiQuery(["rows"], load);
  return <p>{state.status === "ready" ? state.data : state.status}</p>;
}

function Save({ run }: { run: () => Promise<string> }) {
  const save = useApiMutation(run);
  return (
    <button type="button" onClick={() => save.mutate(undefined)}>
      {save.status}
    </button>
  );
}

describe("QueryProvider while the computer is offline (FR-SHW-065)", () => {
  it("a page opened offline says it could not load, and loads by itself when the line is back", async () => {
    onlineManager.setOnline(false);
    const load = vi.fn<() => Promise<string>>(offline);
    render(
      <QueryProvider>
        <Rows load={load} />
      </QueryProvider>,
    );
    expect(await screen.findByText("error", {}, { timeout: 4000 })).toBeInTheDocument();
    load.mockResolvedValue("Class 9");
    act(() => onlineManager.setOnline(true));
    expect(await screen.findByText("Class 9")).toBeInTheDocument();
  });

  it("a save pressed offline fails at once and is not sent later by itself", async () => {
    onlineManager.setOnline(false);
    const run = vi.fn<() => Promise<string>>(offline);
    render(
      <QueryProvider>
        <Save run={run} />
      </QueryProvider>,
    );
    act(() => screen.getByRole("button").click());
    expect(await screen.findByText("error")).toBeInTheDocument();
    expect(run).toHaveBeenCalledTimes(1);
    act(() => onlineManager.setOnline(true));
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("FR-DDA-425: a line that drops and returns does not read the screen again by itself", async () => {
    // Every read that is not a marked poll keeps the session alive (FR-IAM-003): an unattended
    // office PC on patchy Wi-Fi must not stay signed in because its connection flaps.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const load = vi.fn<() => Promise<string>>(() => Promise.resolve("Class 9"));
      render(
        <QueryProvider>
          <Rows load={load} />
        </QueryProvider>,
      );
      expect(await screen.findByText("Class 9")).toBeInTheDocument();
      // Long past the time the answer counts as fresh.
      await act(() => vi.advanceTimersByTimeAsync(5 * 60_000));
      act(() => onlineManager.setOnline(false));
      act(() => onlineManager.setOnline(true));
      await act(() => vi.advanceTimersByTimeAsync(100));
      expect(load).toHaveBeenCalledTimes(1);
      expect(screen.getByText("Class 9")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});
