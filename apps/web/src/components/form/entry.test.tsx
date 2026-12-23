import { act, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { addMonths, monthEnd, monthWeeks, todayInIndia } from "@/lib/days";
import { setSchoolDateFormat } from "@/lib/date-format";
import { formValues } from "@/lib/forms";
import { intlErrors, renderWithIntl } from "@/test/render";
import { DateField, TOUCH_ONLY, readTypedDay } from "./DateField";
import { FileField } from "./FileField";
import { MoneyField, cleanAmount, groupAmount } from "./MoneyField";
import { NumberField } from "./NumberField";
import { PeriodField, quickPeriod, type Period } from "./PeriodField";

/** Typed fields (docs/17 §4.6): dates, periods, money, numbers, files. */

const form = () => screen.getByRole<HTMLFormElement>("form", { name: "Test" });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-03T06:00:00Z") });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  setSchoolDateFormat(null);
});

describe("FR-UI-003 DateField: typed day first, in the school's format", () => {
  it("reads what clerks type and refuses what is not a date", () => {
    for (const text of [
      "03/12/2026",
      "3-12-2026",
      "3.12.2026",
      "3 12 2026",
      "03122026",
      "2026-12-03",
    ])
      expect(readTypedDay(text), text).toBe("2026-12-03");
    for (const text of ["", "31/02/2026", "3/12/26", "3/12", "12/2026", "soon"])
      expect(readTypedDay(text), text).toBeNull();
  });

  it("submits the ISO day, shows what it understood, and never turns a typo into no date", async () => {
    const user = userEvent.setup();
    renderWithIntl(
      <form aria-label="Test">
        <DateField name="on" label="Follow-up" />
        <button type="button">After</button>
      </form>,
    );
    const box = screen.getByRole("textbox", { name: "Follow-up" });
    await user.type(box, "3-12-2026");
    expect(formValues(form())).toEqual({ on: "2026-12-03" });
    await user.tab();
    expect(box).toHaveValue("03/12/2026");
    expect(box).toBeValid();

    await user.clear(box);
    await user.type(box, "31/02/2026");
    // Not while it is being typed, only after leaving it.
    expect(box).not.toHaveAttribute("aria-invalid");
    await user.tab();
    expect(box).toHaveAttribute("aria-invalid", "true");
    expect(box).toHaveAccessibleDescription(
      "This is not a date. Type it as DD/MM/YYYY, for example 03/12/2026.",
    );
    expect(box).toHaveValue("31/02/2026");
    expect(formValues(form())).toEqual({ on: "31/02/2026" });
    act(() => form().reset());
    expect(box).toHaveValue("");
    expect(formValues(form())).toEqual({ on: "" });
    expect(intlErrors).toEqual([]);
  });

  it("follows the school's date format", () => {
    renderWithIntl(<DateField label="Day" defaultValue="2026-12-03" />);
    act(() => setSchoolDateFormat("YYYY-MM-DD"));
    expect(screen.getByRole("textbox", { name: "Day" })).toHaveValue("2026-12-03");
  });

  it("opens the calendar with Down, moves by day, week, month and year, and picks", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const opened = vi.fn();
    const pageKey = vi.fn();
    renderWithIntl(
      <div role="presentation" onKeyDown={(event) => event.key === "Escape" && pageKey()}>
        <DateField
          label="Follow-up"
          value="2026-12-03"
          onValueChange={onChange}
          onCalendarOpen={opened}
          dayMark={(day) =>
            day === "2026-12-25"
              ? { kind: "closed", label: "Christmas" }
              : day.endsWith("-06")
                ? { kind: "closed", label: "Weekly holiday", quiet: true }
                : null
          }
        />
      </div>,
    );
    const box = screen.getByRole("textbox", { name: "Follow-up" });
    box.focus();
    await user.keyboard("{ArrowDown}");
    expect(opened).toHaveBeenCalledTimes(1);
    const panel = screen.getByRole("dialog", { name: "Choose a date: Follow-up" });
    const grid = within(panel).getByRole("grid", { name: "Follow-up, December 2026" });
    const focused = () => document.activeElement?.getAttribute("data-day");
    expect(focused()).toBe("2026-12-03");
    expect(document.activeElement).toHaveAccessibleName(/^Thursday,? 3 December,? 2026, today$/);
    expect(within(grid).getByRole("button", { name: /25 December.*Christmas/ })).toBeVisible();
    // Holidays are also written out; the weekly ones are not.
    expect(within(panel).getByText("Christmas")).toBeVisible();
    expect(within(panel).queryByText("Weekly holiday")).toBeNull();
    await user.keyboard("{ArrowRight}{ArrowDown}");
    expect(focused()).toBe("2026-12-11");
    await user.keyboard("{Home}");
    expect(focused()).toBe("2026-12-07");
    await user.keyboard("{End}{PageDown}");
    expect(focused()).toBe("2027-01-13");
    await user.keyboard("{Shift>}{PageUp}{/Shift}");
    expect(focused()).toBe("2026-01-13");
    await user.keyboard("{Escape}");
    expect(pageKey).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(box).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Open the calendar" }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Year" }), "2012");
    await user.selectOptions(screen.getByRole("combobox", { name: "Month" }), "February");
    await user.click(screen.getByRole("button", { name: /29 February/ }));
    expect(onChange).toHaveBeenCalledWith("2012-02-29");
    expect(box).toHaveFocus();
  });

  it("keeps to the limits, in words and in the calendar", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderWithIntl(
      <DateField
        label="Held on"
        defaultValue="2026-12-02"
        min="2026-12-01"
        max="2026-12-03"
        onValueChange={onChange}
      />,
    );
    const box = screen.getByRole("textbox", { name: "Held on" });
    await user.clear(box);
    await user.type(box, "04/12/2026");
    await user.tab();
    expect(box).toHaveAccessibleDescription("Choose 03/12/2026 or an earlier day.");
    onChange.mockClear();
    await user.click(screen.getByRole("button", { name: /Open the calendar/ }));
    const off = screen.getByRole("button", { name: /^Friday,? 4 December/ });
    expect(off).toHaveAttribute("aria-disabled", "true");
    await user.click(off);
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Next month" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Today" }));
    expect(onChange).toHaveBeenLastCalledWith("2026-12-03");
  });

  it("is the phone's own picker on a phone", () => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn((query: string) => ({
        matches: query === TOUCH_ONLY,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      })),
    );
    renderWithIntl(
      <form aria-label="Test">
        <DateField name="on" label="Follow-up" min="2026-12-01" />
      </form>,
    );
    const box = screen.getByLabelText("Follow-up");
    expect(box).toHaveAttribute("type", "date");
    expect(box).toHaveAttribute("min", "2026-12-01");
    fireEvent.change(box, { target: { value: "2026-12-05" } });
    expect(formValues(form())).toEqual({ on: "2026-12-05" });
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("works out months and Indian days without the PC's clock", () => {
    expect(todayInIndia(new Date("2026-12-02T18:31:00Z"))).toBe("2026-12-03");
    expect(addMonths("2026-01-31", 1)).toBe("2026-02-28");
    expect(monthEnd("2028-02")).toBe("2028-02-29");
    expect(monthWeeks("2026-12")).toHaveLength(5);
    expect(monthWeeks("2026-12")[0]?.[0]).toBe("2026-11-30");
  });
});

describe("FR-UI-004 PeriodField: from one day to another", () => {
  it("knows the office's periods", () => {
    const today = "2026-01-15";
    expect(quickPeriod("week", today)).toEqual({ from: "2026-01-12", to: today });
    expect(quickPeriod("lastMonth", today)).toEqual({ from: "2025-12-01", to: "2025-12-31" });
    expect(quickPeriod("financialYear", today)).toEqual({ from: "2025-04-01", to: today });
    expect(quickPeriod("financialYear", "2026-04-01").from).toBe("2026-04-01");
  });

  it("sets both days at once, names the period the days make, and says when they are reversed", async () => {
    const user = userEvent.setup();
    const seen: Period[] = [];
    function Host() {
      const [value, setValue] = useState<Period>({ from: "2026-12-01", to: "2026-12-03" });
      return (
        <PeriodField
          legend="Report period"
          today="2026-12-03"
          value={value}
          onValueChange={(next) => {
            seen.push(next);
            setValue(next);
          }}
        />
      );
    }
    renderWithIntl(<Host />);
    expect(screen.getByRole("group", { name: "Report period" })).toBeVisible();
    const quick = screen.getByRole("combobox", { name: "Period" });
    expect(quick).toHaveDisplayValue("This month");
    await user.selectOptions(quick, "Last month");
    expect(seen.at(-1)).toEqual({ from: "2026-11-01", to: "2026-11-30" });
    const to = screen.getByRole("textbox", { name: "To" });
    await user.clear(to);
    await user.type(to, "30/10/2026");
    expect(quick).toHaveDisplayValue("Dates below");
    expect(to).toHaveAccessibleDescription(
      "The last day is before the first day. Change one of them.",
    );
    expect(intlErrors).toEqual([]);
  });
});

describe("FR-UI-005 MoneyField: rupees as text, Indian grouping", () => {
  it("reads pasted amounts and groups in lakhs and crores", () => {
    expect(cleanAmount("₹ 1,25,000.5")).toBe("125000.5");
    expect(cleanAmount("Rs. 500")).toBe("500");
    // Not an amount: left as typed, for the form's check.
    expect(cleanAmount("1250 and 40")).toBe("1250 and 40");
    expect(cleanAmount("10.505")).toBe("10.505");
    expect(cleanAmount("-100")).toBe("-100");
    expect(groupAmount("999999999")).toBe("99,99,99,999");
    expect(groupAmount("125000.5")).toBe("1,25,000.50");
    expect(groupAmount("4800.00")).toBe("4,800.00");
    expect(groupAmount("999")).toBe("999");
    expect(groupAmount("0")).toBe("0");
  });

  it("FR-DDA-318: a stray decimal point after the rupees is not an unreadable amount", () => {
    // The box shows "500" for it once left, so the form must hold "500" too.
    expect(cleanAmount("500.")).toBe("500");
    expect(cleanAmount("1,25,000.")).toBe("125000");
    expect(cleanAmount("abc.")).toBe("abc.");
  });

  it("shows plain digits while typing, all selected, and the grouped amount afterwards", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderWithIntl(
      <form aria-label="Test">
        <MoneyField
          name="amount"
          label="Amount (₹)"
          defaultValue="19600.00"
          onValueChange={onChange}
        />
      </form>,
    );
    const box = screen.getByRole<HTMLInputElement>("textbox", { name: "Amount (₹)" });
    expect(box).toHaveValue("19,600.00");
    await user.tab();
    expect(box).toHaveValue("19600.00");
    expect([box.selectionStart, box.selectionEnd]).toEqual([0, 8]);
    await user.keyboard("125000");
    expect(box).toHaveValue("125000");
    await user.tab();
    expect(box).toHaveValue("1,25,000");
    expect(onChange).toHaveBeenLastCalledWith("125000");
    expect(formValues(form())).toEqual({ amount: "125000" });
    // No wheel, no spinner: an amount changes only by typing.
    expect(box.type).toBe("text");
  });

  it("shows an amount set from outside while the keyboard is in it", async () => {
    const user = userEvent.setup();
    function Host() {
      const [value, setValue] = useState("100");
      return (
        <div role="presentation" onKeyDown={(event) => event.key === "F8" && setValue("4800.00")}>
          <MoneyField label="Amount" value={value} onValueChange={setValue} />
        </div>
      );
    }
    renderWithIntl(<Host />);
    const box = screen.getByRole("textbox", { name: "Amount" });
    await user.click(box);
    await user.keyboard("250");
    expect(box).toHaveValue("250");
    await user.keyboard("{F8}");
    expect(box).toHaveValue("4800.00");
  });

  it("says what is wrong after the field is left, and keeps the text", async () => {
    const user = userEvent.setup();
    renderWithIntl(<MoneyField label="Cap" wholeRupees />);
    const box = screen.getByRole("textbox", { name: "Cap" });
    await user.type(box, "12abc");
    await user.tab();
    expect(box).toHaveAccessibleDescription(/not an amount/);
    expect(box).toHaveValue("12abc");
    await user.clear(box);
    await user.type(box, "12.50");
    await user.tab();
    expect(box).toHaveAccessibleDescription("Type whole rupees, without paise.");
  });
});

describe("FR-UI-006 NumberField: counts and marks", () => {
  it("steps with the arrows inside the limits, ignores the wheel, and refuses in words", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderWithIntl(
      <form aria-label="Test">
        <NumberField
          name="rows"
          label="Rows"
          min={1}
          max={40}
          defaultValue="39"
          unit="benches"
          onValueChange={onChange}
        />
      </form>,
    );
    const box = screen.getByRole("textbox", { name: "Rows" });
    expect(box).toHaveAccessibleDescription("benches");
    await user.click(box);
    await user.keyboard("{ArrowUp}{ArrowUp}");
    expect(box).toHaveValue("40");
    expect(onChange).toHaveBeenLastCalledWith("40");
    fireEvent.wheel(box, { deltaY: 100 });
    expect(box).toHaveValue("40");
    await user.clear(box);
    await user.type(box, "400");
    await user.tab();
    // Refused, never pulled to the limit.
    expect(box).toHaveValue("400");
    expect(box).toHaveAccessibleDescription("Type a number from 1 to 40. benches");
    expect(formValues(form())).toEqual({ rows: "400" });
    await user.clear(box);
    await user.type(box, "4.5");
    await user.tab();
    expect(box).toHaveAccessibleDescription("Type a whole number. benches");
  });

  it("takes half marks where they exist", async () => {
    const user = userEvent.setup();
    renderWithIntl(<NumberField label="Marks" decimals={1} step={0.5} defaultValue="4" min={0} />);
    const box = screen.getByRole("textbox", { name: "Marks" });
    await user.click(box);
    await user.keyboard("{ArrowUp}");
    expect(box).toHaveValue("4.5");
    await user.clear(box);
    await user.type(box, "4.25");
    await user.tab();
    expect(box).toHaveAccessibleDescription("Use at most 1 digit after the point.");
  });
});

describe("FR-UI-008 FileField: choose or drop", () => {
  it("lists what was chosen with its size, checks at once, and empties with the form", async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderWithIntl(
      <form aria-label="Test">
        <FileField
          name="file"
          label="Spreadsheet"
          hint="Excel or CSV"
          title="Choose the file"
          accept=".csv"
          check={([file]) => (file?.name.endsWith(".csv") ? null : "Choose a CSV file.")}
        />
      </form>,
    );
    const input = screen.getByLabelText<HTMLInputElement>("Spreadsheet");
    expect(input).toHaveAccessibleDescription("Excel or CSV");
    await user.upload(input, new File(["x"], "marks.exe"));
    expect(input).toHaveAccessibleDescription("Excel or CSV Choose a CSV file.");
    await user.upload(input, new File(["a,b"], `${"very-long-name-".repeat(8)}.csv`));
    expect(input).toHaveAccessibleDescription("Excel or CSV");
    expect(screen.getByRole("list", { name: "Files chosen" })).toHaveTextContent("0.1 kB");
    act(() => form().reset());
    expect(screen.queryByRole("listitem")).toBeNull();
    expect(intlErrors).toEqual([]);
  });
});
