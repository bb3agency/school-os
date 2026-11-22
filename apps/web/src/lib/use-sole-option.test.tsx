import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useSoleOption } from "./use-sole-option";

/** FR-UX-SEL-001 (T2-1): one reachable option is chosen by itself; several never are. */
describe("useSoleOption", () => {
  it("chooses the only option once the options are ready", () => {
    const choose = vi.fn();
    const { rerender } = renderHook(
      ({ ids, ready }: { ids: string[]; ready: boolean }) => useSoleOption(ids, ready, "", choose),
      { initialProps: { ids: [] as string[], ready: false } },
    );
    expect(choose).not.toHaveBeenCalled();
    rerender({ ids: ["a"], ready: true });
    expect(choose).toHaveBeenCalledExactlyOnceWith("a");
  });

  it("never chooses among several options", () => {
    const choose = vi.fn();
    renderHook(() => useSoleOption(["a", "b"], true, "", choose));
    expect(choose).not.toHaveBeenCalled();
  });

  it("keeps a choice already made and does not choose again after the first load", () => {
    const choose = vi.fn();
    renderHook(() => useSoleOption(["a"], true, "a", choose));
    expect(choose).not.toHaveBeenCalled();

    const later = vi.fn();
    const { rerender } = renderHook(
      ({ ids }: { ids: string[] }) => useSoleOption(ids, true, "", later),
      { initialProps: { ids: ["a", "b"] } },
    );
    rerender({ ids: ["a"] });
    expect(later).not.toHaveBeenCalled();
  });
});
