import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { fieldIdsByName } from "@/components/ui/ErrorSummary";
import { formList, formValues } from "@/lib/forms";
import { intlErrors, renderWithIntl } from "@/test/render";
import { ChoiceCards } from "./ChoiceCards";
import { Combobox } from "./Combobox";
import { MultiSelect } from "./MultiSelect";
import { MAX_SHOWN, matchOptions, type ChoiceOption } from "./options";

/** Choosers (docs/17 §4.6): keyboard, names, form value, limits, worst-case lists. */

const STAFF: readonly ChoiceOption[] = [
  { value: "1", label: "Synthetica Anjali", description: "Class teacher, 7-B" },
  { value: "2", label: "Synthetica Ravi", keywords: "maths" },
  { value: "3", label: "Left Colleague", disabled: true },
  { value: "4", label: "Ravindra Synthetic" },
];
const MANY: readonly ChoiceOption[] = Array.from({ length: 5000 }, (_, index) => ({
  value: `p${index}`,
  label: `Sample student ${index}`,
}));

const form = () => screen.getByRole<HTMLFormElement>("form", { name: "Test" });

describe("FR-UI-001 Combobox: one choice from a long list", () => {
  it("finds by words, best match first, and never by scattered letters", () => {
    const labels = (query: string) => matchOptions(STAFF, query).map((option) => option.value);
    expect(labels("ravi")).toEqual(["4", "2"]);
    expect(labels("maths")).toEqual(["2"]);
    expect(labels("7-b anjali")).toEqual(["1"]);
    expect(labels("sra")).toEqual([]);
    expect(labels("  ")).toHaveLength(4);
  });

  it("types, moves with the arrows past a disabled row, picks with Enter and submits the value", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn((event: React.FormEvent) => event.preventDefault());
    renderWithIntl(
      <form aria-label="Test" onSubmit={onSubmit}>
        <Combobox name="assigned" label="Follow-up by" options={STAFF} />
        <button type="submit">Save</button>
      </form>,
    );
    const box = screen.getByRole("combobox", { name: "Follow-up by" });
    // Passing through a form opens nothing.
    await user.tab();
    expect(box).toHaveFocus();
    expect(box).toHaveAttribute("aria-expanded", "false");
    await user.keyboard("{ArrowDown}");
    const list = screen.getByRole("listbox", { name: "Follow-up by" });
    expect(within(list).getAllByRole("option")).toHaveLength(4);
    await user.keyboard("{ArrowDown}{ArrowDown}");
    const active = within(list).getByRole("option", { selected: true });
    expect(active).toHaveTextContent("Ravindra Synthetic");
    expect(box).toHaveAttribute("aria-activedescendant", active.id);
    await user.keyboard("{Enter}");
    expect(onSubmit).not.toHaveBeenCalled();
    expect(box).toHaveValue("Ravindra Synthetic");
    expect(formValues(form())).toEqual({ assigned: "4" });
    // Closed, Enter belongs to the form again.
    await user.keyboard("{Enter}");
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(intlErrors).toEqual([]);
  });

  it("never keeps text nobody picked: Escape and leaving put the choice back, an exact name counts", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const onPageKey = vi.fn();
    renderWithIntl(
      <div role="presentation" onKeyDown={(event) => event.key === "Escape" && onPageKey()}>
        <form aria-label="Test">
          <Combobox
            name="assigned"
            label="Follow-up by"
            options={STAFF}
            defaultValue="1"
            onValueChange={onChange}
          />
          <button type="button">After</button>
        </form>
      </div>,
    );
    const box = screen.getByRole("combobox", { name: "Follow-up by" });
    await user.click(box);
    await user.keyboard("zzz");
    expect(screen.getByText(/Nothing matches/)).toBeVisible();
    await user.keyboard("{Escape}");
    expect(onPageKey).not.toHaveBeenCalled();
    expect(box).toHaveValue("Synthetica Anjali");
    await user.clear(box);
    await user.type(box, "synthetica ravi");
    await user.tab();
    expect(box).toHaveValue("Synthetica Ravi");
    expect(formValues(form())).toEqual({ assigned: "2" });
    // Emptying the box takes the choice away; so does the clear button.
    await user.clear(box);
    await user.tab();
    expect(formValues(form())).toEqual({ assigned: "" });
    expect(onChange.mock.calls.map((call) => String(call[0]))).toEqual(["2", ""]);
    // form.reset() brings the first choice back.
    act(() => form().reset());
    expect(box).toHaveValue("Synthetica Anjali");
    expect(formValues(form())).toEqual({ assigned: "1" });
    await user.click(screen.getByRole("button", { name: "Clear the choice" }));
    expect(box).toHaveValue("");
  });

  it("is required: an emptied box puts the last choice back", async () => {
    const user = userEvent.setup();
    renderWithIntl(<Combobox label="Head" options={STAFF} defaultValue="1" required />);
    const box = screen.getByRole("combobox", { name: "Head" });
    await user.clear(box);
    await user.tab();
    expect(box).toHaveValue("Synthetica Anjali");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("draws at most 100 of 5,000 and says so", async () => {
    const user = userEvent.setup();
    renderWithIntl(<Combobox label="Student" options={MANY} />);
    await user.click(screen.getByRole("combobox", { name: "Student" }));
    expect(screen.getAllByRole("option")).toHaveLength(MAX_SHOWN);
    expect(screen.getByText("First 100 of 5,000. Type more to narrow the list.")).toBeVisible();
    await user.keyboard("4999");
    expect(screen.getAllByRole("option")).toHaveLength(1);
  });

  it("searches the server after a pause, drops a late answer and shows a failure", async () => {
    const user = userEvent.setup();
    const answers = new Map<string, (rows: ChoiceOption[]) => void>();
    const search = vi.fn(
      (query: string) =>
        new Promise<ChoiceOption[]>((resolve, reject) => {
          if (query === "broken") reject(new Error("offline"));
          answers.set(query, resolve);
        }),
    );
    const onPick = vi.fn();
    renderWithIntl(
      <Combobox
        label="Find the student"
        listLabel="Matching students"
        search={search}
        onPick={onPick}
        renderError={() => <p role="alert">Could not search.</p>}
      />,
    );
    const box = screen.getByRole("combobox", { name: "Find the student" });
    await user.type(box, "a");
    expect(search).not.toHaveBeenCalled();
    await user.type(box, "nu");
    await waitFor(() => expect(search).toHaveBeenCalledWith("anu"));
    expect(search).toHaveBeenCalledTimes(1);
    await user.type(box, "s");
    await waitFor(() => expect(search).toHaveBeenCalledWith("anus"));
    await act(async () => answers.get("anus")?.([{ value: "2", label: "Anusha" }]));
    await act(async () => answers.get("anu")?.([{ value: "1", label: "Anu" }]));
    expect(screen.getAllByRole("option").map((row) => row.textContent)).toEqual(["Anusha"]);
    await user.keyboard("{Enter}");
    expect(onPick).toHaveBeenCalledWith({ value: "2", label: "Anusha" });
    expect(box).toHaveValue("");
    await user.type(box, "broken");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not search.");
  });

  it("FR-DDA-352: a server search that was cut short says so, a whole answer does not", async () => {
    const user = userEvent.setup();
    const search = vi.fn(async (query: string) => ({
      rows: [{ value: "1", label: "Sai Kumar" }],
      more: query === "sai",
    }));
    renderWithIntl(<Combobox label="Find" search={search} onPick={vi.fn()} />);
    const box = screen.getByRole("combobox", { name: "Find" });
    const note = "Only the first 1 are shown. Type more to narrow the list.";
    await user.type(box, "sai");
    expect(await screen.findByText(note)).toBeVisible();
    await user.type(box, " k");
    await waitFor(() => expect(search).toHaveBeenCalledWith("sai k"));
    await waitFor(() => expect(screen.queryByText(note)).not.toBeInTheDocument());
  });

  it("links an error summary to the box, and says its hint and error", () => {
    renderWithIntl(
      <form aria-label="Test">
        <Combobox
          id="who"
          name="assigned"
          label="Who"
          hint="Staff"
          error="Choose one."
          options={[]}
        />
        <Combobox label="Off" options={STAFF} disabled />
      </form>,
    );
    expect(fieldIdsByName(form(), ["assigned"])).toEqual({ assigned: "who" });
    const box = screen.getByRole("combobox", { name: "Who" });
    expect(box).toHaveAccessibleDescription("Staff Choose one.");
    expect(box).toBeInvalid();
    expect(screen.getByRole("combobox", { name: "Off" })).toBeDisabled();
  });
});

describe("FR-UI-002 MultiSelect: several choices from a long list", () => {
  it("ticks with the keyboard, says what is chosen and submits every value", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const people = [...STAFF, ...MANY.slice(0, 20)];
    renderWithIntl(
      <form aria-label="Test" onChange={() => onChange(formList(form(), "who"))}>
        <MultiSelect id="who" name="who" label="Who attended" options={people} />
      </form>,
    );
    const button = screen.getByRole("button", { name: "Who attended" });
    expect(button).toHaveAccessibleDescription("None chosen");
    button.focus();
    await user.keyboard("{ArrowDown}");
    const find = screen.getByRole("searchbox", { name: "Find in Who attended" });
    expect(find).toHaveFocus();
    await user.keyboard("anjali{Enter}");
    expect(screen.getByRole("checkbox", { name: /Synthetica Anjali/ })).toBeChecked();
    await user.clear(find);
    await user.click(screen.getByRole("checkbox", { name: "Synthetica Ravi" }));
    // The form hears about it with the new values already in place.
    expect(onChange).toHaveBeenLastCalledWith(["1", "2"]);
    expect(screen.getByRole("checkbox", { name: "Left Colleague" })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(button).toHaveFocus();
    expect(button).toHaveAccessibleDescription("Synthetica Anjali and Synthetica Ravi");
    expect(formList(form(), "who")).toEqual(["1", "2"]);
    expect(fieldIdsByName(form(), ["who"])).toEqual({ who: "who" });
    act(() => form().reset());
    expect(formList(form(), "who")).toEqual([]);
    expect(intlErrors).toEqual([]);
  });

  it("chooses all that is found, clears, and stops at the limit", async () => {
    const user = userEvent.setup();
    function Host() {
      const [value, setValue] = useState<string[]>([]);
      return <MultiSelect label="Who" options={MANY} value={value} onValueChange={setValue} />;
    }
    const view = renderWithIntl(<Host />);
    await user.click(screen.getByRole("button", { name: "Who" }));
    await user.type(screen.getByRole("searchbox"), "499");
    await user.click(screen.getByRole("button", { name: "Choose the 15 found" }));
    expect(screen.getByText("15 chosen", { selector: "p" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Clear all" }));
    expect(screen.getByText("None chosen", { selector: "p" })).toBeVisible();
    view.unmount();

    renderWithIntl(<MultiSelect label="Two" options={STAFF} limit={2} defaultValue={["1", "2"]} />);
    await user.click(screen.getByRole("button", { name: "Two" }));
    expect(screen.getByRole("checkbox", { name: "Ravindra Synthetic" })).toBeDisabled();
    expect(screen.getByText(/2 at most/)).toBeVisible();
    // A press outside closes it.
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
});

describe("FR-UI-007 ChoiceCards: a few options that need a sentence", () => {
  it("is a named group of radios with their sentences, a form value and an error", async () => {
    const user = userEvent.setup();
    renderWithIntl(
      <form aria-label="Test">
        <ChoiceCards
          id="level"
          name="level"
          legend="How sensitive is it?"
          hint="Ask if unsure."
          error="Choose one."
          defaultValue="C1"
          options={[
            { value: "C1", label: "Open", description: "Anyone in the school." },
            { value: "C2", label: "Office only", description: "Not for teachers." },
            { value: "C3", label: "Closed", disabled: true },
          ]}
        />
      </form>,
    );
    const group = screen.getByRole("group", { name: "How sensitive is it?" });
    expect(group).toHaveAccessibleDescription("Ask if unsure. Choose one.");
    const open = screen.getByRole("radio", { name: "Open" });
    expect(open).toBeChecked();
    expect(open).toHaveAccessibleDescription("Anyone in the school.");
    expect(open.id).toBe("level");
    // The whole card is the target.
    await user.click(screen.getByText("Not for teachers."));
    expect(screen.getByRole("radio", { name: "Office only" })).toBeChecked();
    expect(formValues(form())).toEqual({ level: "C2" });
    expect(screen.getByRole("radio", { name: "Closed" })).toBeDisabled();
  });
});
