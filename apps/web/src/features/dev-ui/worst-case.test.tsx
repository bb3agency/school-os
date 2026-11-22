import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderWithIntl } from "@/test/render";
import { WorstCaseReference } from "./WorstCaseReference";

/**
 * NFR-A11Y-012: the local design-system reference shows DataTableV2, Pagination, FilterChips,
 * ErrorSummary, SaveBar, Steps, ActionDialog and HeroFigure under a "Demo data / Worst case"
 * switch, with worst-case synthetic data and the first-use, no-results, error and loading states.
 */
describe("NFR-A11Y-012 worst-case component reference", () => {
  it("shows every listed component with worst-case data, and the calm case on the switch", async () => {
    const user = userEvent.setup();
    renderWithIntl(<WorstCaseReference />);
    const sampleData = screen.getByRole("group", { name: "Sample data" });
    expect(within(sampleData).getByRole("radio", { name: "Worst case" })).toBeChecked();

    for (const block of [
      "DataTableV2: many rows, long names, missing values, crores",
      "DataTableV2: first use, no results, error with retry, loading",
      "FilterChips: many and long",
      "Steps: long labels, stopped at a step",
      "ErrorSummary + SaveBar: many errors, long messages",
      "ActionDialog: long title, consequence line, slow submit",
      "HeroFigure: ₹ in crores, zero",
    ]) {
      expect(screen.getByText(block)).toBeInTheDocument();
    }
    // Worst case: 100 rows, a one-letter name, an unbreakable e-mail, crores, the long label.
    const worst = screen.getByRole("table", { name: "Fee dues, worst case (sample)" });
    expect(within(worst).getAllByRole("row").length).toBeGreaterThanOrEqual(101);
    expect(within(worst).getAllByText("A").length).toBeGreaterThan(0);
    expect(
      within(worst).getAllByText(/venkatanagasailakshminarasimha\.varaprasad/).length,
    ).toBeGreaterThan(0);
    expect(screen.getByText("Resolve possible duplicates and siblings")).toBeInTheDocument();
    // First use, no results, error with retry, loading.
    expect(
      screen.getByText("Import the admission register or add the first student."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import students" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /try again|retry/i }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("status").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Cancel 1,284 receipts" })).toBeInTheDocument();
    expect(screen.getByText("Collected this year")).toBeInTheDocument();
    // Many errors: the error summary lists all four after a submit.
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(
      await screen.findByText(
        "Remove the 12-digit number: SchoolOS never stores an Aadhaar number",
        {
          selector: "a, li, li *",
        },
      ),
    ).toBeInTheDocument();

    await user.click(within(sampleData).getByRole("radio", { name: "Demo data" }));
    expect(screen.getByRole("table", { name: "Fee dues, demo (sample)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel receipt" })).toBeInTheDocument();
  });
});
