import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { renderWithIntl } from "@/test/render";
import { SchoolField } from "./SchoolField";

const SCHOOLS = Array.from({ length: 150 }, (_, i) => ({
  tenant_id: `t-${i}`,
  school_name: `Synthetica School ${i}`,
  code: `syn-${i}`,
}));

describe("choosing a school (FR-UI-076)", () => {
  it("is found by its short code and submits its id under the same name as before", async () => {
    const user = userEvent.setup();
    renderWithIntl(
      <form data-testid="form" method="get">
        <SchoolField name="school" label="School" schools={SCHOOLS} placeholder="All" />
      </form>,
    );
    const form = screen.getByTestId<HTMLFormElement>("form");
    expect(new FormData(form).get("school")).toBe("");
    await user.type(screen.getByRole("combobox", { name: "School" }), "syn-142");
    expect(within(screen.getByRole("listbox")).getAllByRole("option")).toHaveLength(1);
    await user.keyboard("{Enter}");
    expect(new FormData(form).get("school")).toBe("t-142");
  });

  it("opens on the school of the address, also when the list of schools comes later", async () => {
    const user = userEvent.setup();
    function Late() {
      const [schools, setSchools] = useState<typeof SCHOOLS>([]);
      return (
        <>
          <SchoolField name="school" label="School" schools={schools} defaultValue="t-7" />
          <button type="button" onClick={() => setSchools(SCHOOLS)}>
            load
          </button>
        </>
      );
    }
    renderWithIntl(<Late />);
    await user.click(screen.getByRole("button", { name: "load" }));
    expect(screen.getByRole("combobox", { name: "School" })).toHaveValue("Synthetica School 7");
  });
});
