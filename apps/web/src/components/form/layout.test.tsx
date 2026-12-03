import { act, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Badge } from "@/components/ui/Badge";
import { SearchInput } from "@/components/ui/Input";
import { Steps } from "@/components/ui/Steps";
import { writePref } from "@/lib/ui-prefs";
import { fakeAadhaar } from "@/test/records-fixtures";
import { intlErrors, renderWithIntl } from "@/test/render";
import { Checklist, type ChecklistItem } from "./Checklist";
import { FilterToolbar } from "./FilterToolbar";
import { InfoTip, Tooltip } from "./InfoTip";
import { InlineEdit } from "./InlineEdit";
import { readViews } from "./SavedViews";
import { SettingRow, SettingRows, SettingsLayout } from "./SettingRow";

/** List toolbar, saved views, inline edit, tips, settings rows, checklist (docs/17 §4.6). */

afterEach(() => {
  vi.useRealTimers();
  writePref("views.test", null);
});

describe("FR-UI-009 FilterToolbar and saved views", () => {
  const CLASS_7 = { class_id: "c7" };

  function toolbar(values: Record<string, string>, onApply = vi.fn(), onSubmit = vi.fn()) {
    return (
      <FilterToolbar
        label="Find students"
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit(new FormData(event.currentTarget).get("class"));
        }}
        search={<input aria-label="Name" name="q" />}
        filters={<input aria-label="Class" name="class" defaultValue="7" />}
        more={<input aria-label="PEN" name="pen" />}
        actions={<button type="submit">Search</button>}
        activeCount={Object.keys(values).length}
        views={{ listId: "test", values, onApply }}
      />
    );
  }

  it("is a search form whose folded filters still count", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    renderWithIntl(toolbar(CLASS_7, vi.fn(), onSubmit));
    const fold = screen.getByRole("button", { name: "Filters (1)" });
    expect(fold).toHaveAttribute("aria-expanded", "false");
    await user.click(screen.getByRole("button", { name: "Search" }));
    expect(onSubmit).toHaveBeenCalledWith("7");
    await user.click(fold);
    expect(fold).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById(fold.getAttribute("aria-controls") ?? "")).toContainElement(
      screen.getByRole("textbox", { name: "Class" }),
    );
  });

  it("saves the filters set now, applies, renames and removes them", async () => {
    const user = userEvent.setup();
    const onApply = vi.fn();
    const view = renderWithIntl(toolbar(CLASS_7, onApply));
    const open = () => user.click(screen.getByRole("button", { name: "Saved views" }));
    await open();
    expect(screen.getByText(/No views saved yet/)).toBeVisible();
    await user.type(
      screen.getByRole("textbox", { name: "Save these filters as" }),
      "My class{Enter}",
    );
    expect(readViews("test")).toEqual([{ name: "My class", values: CLASS_7 }]);
    // Saved and in use: marked, and nothing more to save.
    expect(screen.getByRole("button", { name: "My class", current: true })).toBeVisible();
    expect(screen.queryByRole("textbox", { name: "Save these filters as" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "Rename My class" }));
    const name = screen.getByRole("textbox", { name: "Name of the view" });
    expect(name).toHaveFocus();
    await user.keyboard("Class VII{Enter}");
    expect(readViews("test")[0]?.name).toBe("Class VII");
    await user.click(screen.getByRole("button", { name: "Class VII" }));
    expect(onApply).toHaveBeenCalledWith(CLASS_7);
    // Choosing ends the panel and gives focus back.
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Saved views" })).toHaveFocus();
    await open();
    await user.click(screen.getByRole("button", { name: "Remove the view Class VII" }));
    expect(readViews("test")).toEqual([]);
    view.unmount();

    renderWithIntl(toolbar({}));
    await open();
    expect(screen.getByText(/Set some filters first/)).toBeVisible();
    expect(intlErrors).toEqual([]);
  });

  it("refuses an empty or taken name and anything like an Aadhaar number", async () => {
    const user = userEvent.setup();
    writePref("views.test", JSON.stringify([{ name: "Old", values: { class_id: "c1" } }]));
    renderWithIntl(toolbar(CLASS_7));
    await user.click(screen.getByRole("button", { name: "Saved views" }));
    const save = screen.getByRole("button", { name: "Save" });
    await user.click(save);
    expect(screen.getByRole("alert")).toHaveTextContent("Give the view a name.");
    const box = screen.getByRole("textbox", { name: "Save these filters as" });
    await user.type(box, "old{Enter}");
    expect(screen.getByRole("alert")).toHaveTextContent("already a view with this name");
    await user.clear(box);
    await user.type(box, `${fakeAadhaar()}{Enter}`);
    expect(screen.getByRole("alert")).toHaveTextContent("never stores one");
    expect(readViews("test")).toHaveLength(1);
  });

  it("ignores stored text it does not understand", () => {
    for (const text of ["{", "5", '[1,null,{"name":3},{"name":"x"}]']) {
      writePref("views.test", text);
      expect(readViews("test")).toEqual([]);
    }
  });
});

describe("FR-UI-010 SearchInput: clear", () => {
  it("empties a controlled box with the button or Escape, and keeps the keyboard in it", async () => {
    const user = userEvent.setup();
    const onClear = vi.fn();
    const view = renderWithIntl(
      <SearchInput
        label="Find a chat"
        value="fees"
        onChange={() => undefined}
        onClear={onClear}
        clearLabel="Clear the search"
      />,
    );
    const box = screen.getByRole("searchbox", { name: "Find a chat" });
    await user.click(screen.getByRole("button", { name: "Clear the search" }));
    expect(onClear).toHaveBeenCalledTimes(1);
    expect(box).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(onClear).toHaveBeenCalledTimes(2);
    view.unmount();
    renderWithIntl(
      <SearchInput
        label="Find"
        value=""
        onChange={() => undefined}
        onClear={onClear}
        clearLabel="Clear the search"
      />,
    );
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("FR-UI-011 InlineEdit: rename in place", () => {
  it("saves only on Enter or the tick, and Escape keeps the old name", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn();
    renderWithIntl(
      <>
        <InlineEdit label="View name" value="My class" onSave={onSave} />
        <button type="button">Elsewhere</button>
      </>,
    );
    await user.click(screen.getByRole("button", { name: "Rename My class" }));
    await user.keyboard("Other");
    await user.click(screen.getByRole("button", { name: "Elsewhere" }));
    expect(onSave).not.toHaveBeenCalled();
    const box = screen.getByRole("textbox", { name: "View name" });
    expect(box).toHaveValue("Other");
    await user.click(box);
    await user.keyboard("{Escape}");
    expect(screen.getByText("My class")).toBeVisible();
    expect(screen.getByRole("button", { name: "Rename My class" })).toHaveFocus();
    await user.keyboard("{Enter}");
    await user.clear(screen.getByRole("textbox"));
    await user.keyboard("{Enter}");
    expect(screen.getByRole("alert")).toHaveTextContent("Type a name");
    await user.keyboard("New name");
    await user.click(screen.getByRole("button", { name: "Save the name" }));
    expect(onSave).toHaveBeenCalledExactlyOnceWith("New name");
  });

  it("stays open with the text when saving fails", async () => {
    const user = userEvent.setup();
    renderWithIntl(
      <InlineEdit label="Name" value="Old" onSave={() => Promise.reject(new Error("offline"))} />,
    );
    await user.click(screen.getByRole("button", { name: "Rename Old" }));
    await user.keyboard("New{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("This was not saved");
    expect(screen.getByRole("textbox")).toHaveValue("New");
  });
});

describe("FR-UI-012 InfoTip and Tooltip", () => {
  it("explains on a press, reads it out, and closes on Escape or a press elsewhere", async () => {
    const user = userEvent.setup();
    renderWithIntl(<InfoTip about="Severity">Blockers stop a submission.</InfoTip>);
    const button = screen.getByRole("button", { name: "About Severity" });
    await user.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("status")).toHaveTextContent("Blockers stop a submission.");
    await user.keyboard("{Escape}");
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    expect(button).toHaveFocus();
    await user.click(button);
    fireEvent.pointerDown(document.body);
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  it("names an icon button after a pause, never on touch, and goes on Escape", () => {
    vi.useFakeTimers();
    renderWithIntl(
      <Tooltip label="Rename">
        <button type="button" aria-label="Rename" />
      </Tooltip>,
    );
    const button = screen.getByRole("button", { name: "Rename" });
    const area = button.parentElement!;
    fireEvent.pointerEnter(area, { pointerType: "touch" });
    act(() => vi.advanceTimersByTime(1000));
    expect(screen.queryByText("Rename")).toBeNull();
    fireEvent.pointerEnter(area, { pointerType: "mouse" });
    act(() => vi.advanceTimersByTime(200));
    expect(screen.queryByText("Rename")).toBeNull();
    act(() => vi.advanceTimersByTime(300));
    expect(screen.getByText("Rename")).toHaveAttribute("aria-hidden", "true");
    fireEvent.keyDown(button, { key: "Escape" });
    expect(screen.queryByText("Rename")).toBeNull();
  });
});

describe("FR-UI-013 settings rows and page contents", () => {
  it("lists settings with their reason behind an (i), and links to each section", () => {
    renderWithIntl(
      <SettingsLayout
        label="On this page"
        sections={[
          {
            id: "fees",
            label: "Fees",
            content: (
              <SettingRows label="Fee settings">
                <SettingRow
                  title="Late fee"
                  details="Added by itself."
                  info={{ about: "late fees", text: "Why" }}
                >
                  <span>₹50</span>
                </SettingRow>
                <SettingRow title="Nothing to set" />
              </SettingRows>
            ),
          },
        ]}
      />,
    );
    const nav = screen.getByRole("navigation", { name: "On this page" });
    const link = within(nav).getByRole("link", { name: "Fees" });
    expect(link).toHaveAttribute("href", "#fees");
    const rows = within(screen.getByRole("list", { name: "Fee settings" })).getAllByRole(
      "listitem",
    );
    expect(rows).toHaveLength(2);
    expect(document.getElementById("fees")).toContainElement(rows[0]!);
    expect(within(rows[0]!).getByRole("button", { name: "About late fees" })).toBeVisible();
  });
});

describe("FR-UI-014 Checklist and Steps", () => {
  const item = (id: string, state: ChecklistItem["state"]): ChecklistItem => ({
    id,
    title: `Step ${id}`,
    state,
    status: <Badge tone="neutral">{state}</Badge>,
  });

  it("picks out the first open step and only that one", () => {
    const view = renderWithIntl(
      <Checklist
        label="Go live"
        items={[item("a", "done"), item("b", "todo"), item("c", "todo")]}
      />,
    );
    const rows = within(screen.getByRole("list", { name: "Go live" })).getAllByRole("listitem");
    expect(rows.map((row) => row.getAttribute("aria-current"))).toEqual([null, "step", null]);
    expect(within(rows[1]!).getByText("Next step")).toBeVisible();
    expect(within(rows[1]!).getByRole("heading", { level: 3, name: "Step b" })).toBeVisible();
    view.unmount();
    renderWithIntl(<Checklist label="Go live" items={[item("a", "done"), item("b", "off")]} />);
    expect(screen.queryByText("Next step")).toBeNull();
  });

  it("Steps keeps every label readable, and shows only the current one on a phone", () => {
    renderWithIntl(
      <Steps
        label="Import steps"
        current={1}
        steps={[
          { id: "a", label: "Upload", href: "/imports" },
          { id: "b", label: "Match columns" },
          { id: "c", label: "Check rows" },
        ]}
      />,
    );
    const rows = within(screen.getByRole("list", { name: "Import steps" })).getAllByRole(
      "listitem",
    );
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining("Upload"),
      expect.stringContaining("Match columns"),
      expect.stringContaining("Check rows"),
    ]);
    expect(screen.getByText("Match columns")).not.toHaveClass("max-sm:sr-only");
    expect(screen.getByText("Upload")).toHaveClass("max-sm:sr-only");
    expect(screen.getByRole("link", { name: /Upload/ })).toBeVisible();
  });
});
