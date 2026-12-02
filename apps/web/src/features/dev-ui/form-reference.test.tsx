import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { intlErrors, renderWithIntl } from "@/test/render";
import { FormReference } from "./FormReference";

/** FR-UI-016: every form and chooser component under calm and worst-case data on /dev/ui. */
describe("FR-UI-016 form and chooser reference", () => {
  it("shows 5,000 options, names of 80 characters, crores, nothing to choose and errors", async () => {
    const user = userEvent.setup();
    const { container } = renderWithIntl(<FormReference />);
    await user.click(screen.getByRole("combobox", { name: "Follow-up by (optional)" }));
    expect(screen.getByText("First 100 of 5,000. Type more to narrow the list.")).toBeVisible();
    expect(
      screen.getByRole("option", { name: /Venkata Naga Sai .* Satyanarayana Rao/ }).textContent
        ?.length,
    ).toBeGreaterThan(80);
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("combobox", { name: "Fee head" }));
    expect(screen.getByText(/Nothing matches/)).toBeVisible();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("textbox", { name: "Amount" })).toHaveValue("99,99,99,999.50");
    expect(screen.getByRole("textbox", { name: "Receipt date" })).toBeDisabled();
    expect(screen.getByText("Choose who may see it.")).toBeVisible();
    // No style attribute is ever rendered (SEC-010), and ids are unique.
    expect(container.innerHTML).not.toContain("style=");
    const ids = [...container.querySelectorAll("[id]")].map((element) => element.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(intlErrors).toEqual([]);
  });
});
