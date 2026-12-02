import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Select, SelectField, type SelectOption } from "./Select";

/**
 * FR-UX-OFF-002: pickers whose options come from the API (classes, sections, profiles) render
 * before the options have loaded. The starting value must still be chosen once they arrive:
 * React applies `defaultValue` on mount only, so the box showed the first option ("All") and
 * the next submit silently dropped the filter or changed the record.
 */
function Picker({ options, start = "b" }: { options: readonly SelectOption[]; start?: string }) {
  return (
    <form aria-label="f">
      <SelectField
        label="Section"
        name="s"
        placeholder="All"
        defaultValue={start}
        options={options}
      />
    </form>
  );
}

const LOADED = [
  { value: "a", label: "Class 9 · A" },
  { value: "b", label: "Class 9 · B" },
];
const box = () => screen.getByRole<HTMLSelectElement>("combobox", { name: "Section" });

describe("SelectField with options that load later", () => {
  it("chooses its starting value once the option exists, also after a form reset", () => {
    const { rerender } = render(<Picker options={[]} />);
    expect(box().value).toBe("");
    rerender(<Picker options={LOADED} />);
    expect(box().value).toBe("b");
    box().value = "a";
    screen.getByRole<HTMLFormElement>("form").reset();
    expect(box().value).toBe("b");
  });

  it("never changes what the person chose, whatever loads later", async () => {
    const { rerender } = render(<Picker options={LOADED.slice(0, 1)} />);
    await userEvent.setup().selectOptions(box(), "a");
    rerender(<Picker options={LOADED} />);
    expect(box().value).toBe("a");
  });

  it("keeps the person's choice when the options are refreshed", async () => {
    const { rerender } = render(<Picker options={LOADED} />);
    await userEvent.setup().selectOptions(box(), "a");
    rerender(<Picker options={LOADED.map((option) => ({ ...option }))} />);
    expect(box().value).toBe("a");
  });
});

/** A choice made on the server's page before the scripts arrive (slow lines) is the person's. */
describe("a Select on a page that is not interactive yet", () => {
  it("keeps what was chosen before hydration (FR-UX-OFF-002)", async () => {
    const box = (
      <Select
        aria-label="Status"
        defaultValue="open"
        options={[
          { value: "open", label: "Open" },
          { value: "closed", label: "Closed" },
        ]}
      />
    );
    const container = document.createElement("div");
    document.body.append(container);
    container.innerHTML = renderToString(box);
    const select = container.querySelector("select") as HTMLSelectElement;
    select.value = "closed";
    const root = await act(async () => hydrateRoot(container, box));
    expect(select.value).toBe("closed");
    act(() => root.unmount());
    container.remove();
  });
});
