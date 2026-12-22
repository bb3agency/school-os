import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import PageError from "./[locale]/error";

describe("the crash screen's Try again (FR-SHW-063)", () => {
  afterEach(() => vi.unstubAllGlobals());

  it.each([
    ["a page whose script is missing is loaded afresh", "ChunkLoadError", 1, 0],
    ["any other failure is drawn again", "TypeError", 0, 1],
  ])("%s", async (_name, kind, reloads, resets) => {
    const reload = vi.fn();
    vi.stubGlobal("location", { ...window.location, reload });
    const reset = vi.fn();
    const error = Object.assign(new Error("x"), { name: kind });
    renderWithIntl(<PageError error={error} reset={reset} />);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(reload).toHaveBeenCalledTimes(reloads);
    expect(reset).toHaveBeenCalledTimes(resets);
    expect(screen.getByRole("link", { name: /home/i })).toHaveAttribute("href", "/");
  });
});
