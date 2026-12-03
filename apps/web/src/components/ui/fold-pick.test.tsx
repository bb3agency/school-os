import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DataTableV2 } from "@/components/console";
import { PickField } from "@/components/form/PickField";
import { renderWithIntl } from "@/test/render";
import { FoldCard } from "./FoldCard";
import { SaveBar } from "./SaveBar";

/** Wave U2-3's additions to the kit (docs/17 §4.6, §4.7): when each is right is said there. */

const people = (count: number) =>
  Array.from({ length: count }, (_, i) => ({
    value: `m-${i}`,
    label: `Synthetica Teacher ${i + 1}`,
  }));

describe("FoldCard", () => {
  it("is a heading and one press; typed text stays when it is closed; it never closes by itself", async () => {
    const view = render(
      <FoldCard title="New exam" description="Once a term" defaultOpen>
        <input aria-label="Name" />
      </FoldCard>,
    );
    expect(screen.getByRole("heading", { level: 2, name: "New exam" })).toBeVisible();
    await userEvent.type(screen.getByLabelText("Name"), "FA1");
    // The page's data changed and it would start closed now: what is open stays open.
    view.rerender(
      <FoldCard title="New exam" description="Once a term">
        <input aria-label="Name" />
      </FoldCard>,
    );
    expect(screen.getByLabelText("Name")).toBeVisible();
    await userEvent.click(screen.getByText("New exam"));
    expect(screen.getByLabelText("Name")).not.toBeVisible();
    await userEvent.click(screen.getByText("New exam"));
    expect(screen.getByLabelText("Name")).toHaveValue("FA1");
  });
});

describe("PickField", () => {
  it("is the native list for a short list and a box to type in for a long one, with the same value", async () => {
    const change = vi.fn();
    const { unmount } = renderWithIntl(
      <form aria-label="short">
        <PickField name="owner" label="Owner" empty="Nobody" options={people(12)} />
      </form>,
    );
    const select = screen.getByLabelText("Owner");
    expect(select.tagName).toBe("SELECT");
    await userEvent.selectOptions(select, "m-3");
    expect(new FormData(screen.getByRole("form")).get("owner")).toBe("m-3");
    unmount();
    renderWithIntl(
      <form aria-label="long">
        <PickField
          name="owner"
          label="Owner"
          empty="Nobody"
          options={people(60)}
          onValueChange={change}
        />
      </form>,
    );
    const box = screen.getByRole("combobox", { name: "Owner" });
    expect(box.tagName).toBe("INPUT");
    expect(box).toHaveAttribute("placeholder", "Nobody");
    expect(new FormData(screen.getByRole("form")).get("owner")).toBe("");
    await userEvent.type(box, "teacher 47{Enter}");
    expect(new FormData(screen.getByRole("form")).get("owner")).toBe("m-46");
    expect(change).toHaveBeenLastCalledWith("m-46");
  });
});

describe("SaveBar summary", () => {
  it("says what is about to be saved in the same status as whether it is saved", () => {
    renderWithIntl(
      <SaveBar dirty summary="47 present, 3 absent">
        <button type="submit">Save</button>
      </SaveBar>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("47 present, 3 absent");
    expect(screen.getByRole("status")).toHaveTextContent("Changes not saved");
  });
});

describe("DataTableV2 without filters", () => {
  const table = (rows: { id: string }[], captionHidden = false) => (
    <DataTableV2
      caption="Exam rooms"
      captionHidden={captionHidden}
      columns={[{ key: "id", header: "Room", cell: (row: { id: string }) => row.id }]}
      state={{ status: "ready", data: rows }}
      rowKey={(row) => row.id}
      emptyTitle="No rooms yet"
      footer={null}
    />
  );
  it("an empty list is its first-use words, without an empty band above them", () => {
    const { container } = renderWithIntl(table([]));
    const frame = container.querySelector("[data-table-v2]");
    expect(frame?.textContent).toBe("No rooms yet");
    expect(screen.queryByRole("button", { name: "Columns" })).toBeNull();
  });
  it("the caption shares the line with the column chooser and still names the table", () => {
    renderWithIntl(table([{ id: "Room 12" }]));
    expect(screen.getByRole("table", { name: "Exam rooms" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Columns" })).toBeVisible();
    expect(screen.getAllByText("Exam rooms")).toHaveLength(2);
  });
});
