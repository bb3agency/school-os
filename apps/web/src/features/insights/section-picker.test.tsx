import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { SectionPicker } from "./parts";

const STAMP = {
  version: 1,
  created_at: "2026-06-01T00:00:00Z",
  updated_at: "2026-06-01T00:00:00Z",
};
const list = (row: object) => () =>
  Response.json({ data: [{ ...STAMP, ...row }], next_cursor: null });

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.read"]));
  stub.routes["GET /bff/api/v1/classes"] = list({ id: "c9", code: "IX", sort_order: 9 });
  stub.routes["GET /bff/api/v1/sections"] = list({
    id: "s9a",
    academic_year_id: "y1",
    class_id: "c9",
    name: "A",
  });
});
afterEach(() => uninstallBffStub());

function Picker() {
  const [value, setValue] = useState("");
  return <SectionPicker label="Section" value={value} onChange={setValue} />;
}

it("FR-SHW-065: a teacher's only section is chosen also when the list came at the second try", async () => {
  let line = false;
  stub.routes["GET /bff/api/v1/academic-years"] = () => {
    if (!line) throw new TypeError("Failed to fetch");
    return list({
      id: "y1",
      label: "2026-27",
      starts_on: "2026-06-12",
      ends_on: "2027-04-23",
      is_current: true,
    })();
  };
  renderWithIntl(<Picker />);
  const again = await screen.findByRole("button", { name: "Try again" });
  // GET /me is there by now: the list that failed must not count as "nothing to choose".
  await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
  line = true;
  await userEvent.click(again);
  await waitFor(() => expect(screen.getByLabelText("Section")).toHaveValue("s9a"));
});
