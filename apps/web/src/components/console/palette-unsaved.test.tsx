import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetUnsavedGuardForTesting, useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { renderWithIntl } from "@/test/render";
import { CommandPalette, clearPaletteRecents, type CommandItem } from "./CommandPalette";

const router = { push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() };
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return { ...actual, usePathname: () => "/attendance", useRouter: () => router };
});

const ITEMS: CommandItem[] = [
  { id: "go:/imports", label: "Imports", group: "Go to", href: "/imports" },
];

function Entering() {
  useUnsavedChangesWarning(true, "You have entries that are not saved. Leave?");
  return <CommandPalette open onClose={() => undefined} items={ITEMS} groups={["Go to"]} />;
}

beforeEach(() => {
  router.push.mockClear();
  clearPaletteRecents();
});

afterEach(() => {
  vi.restoreAllMocks();
  resetUnsavedGuardForTesting();
});

describe("Ctrl+K while something typed is not saved (FR-DDA-192)", () => {
  it("FR-DDA-192: asks before leaving, and stays when the person says no", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup();
    renderWithIntl(<Entering />);
    await user.keyboard("{Enter}");
    expect(confirm).toHaveBeenCalledWith("You have entries that are not saved. Leave?");
    expect(router.push).not.toHaveBeenCalled();
  });

  it("FR-DDA-192: goes on when the person says yes", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const user = userEvent.setup();
    renderWithIntl(<Entering />);
    await user.click(screen.getByRole("option", { name: "Imports" }));
    expect(router.push).toHaveBeenCalledOnce();
  });
});
