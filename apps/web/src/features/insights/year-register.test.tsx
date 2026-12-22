import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { AttendanceScreen } from "./AttendanceScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/attendance",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

// Synthetic fixtures only.
const STAMP = {
  version: 1,
  created_at: "2025-06-01T00:00:00Z",
  updated_at: "2025-06-01T00:00:00Z",
};
const year = (id: string, label: string, from: number, current: boolean) => ({
  id,
  label,
  starts_on: `${from}-06-01`,
  ends_on: `${from + 1}-03-31`,
  is_current: current,
  archived_at: null,
  ...STAMP,
});
const section = (id: string, yearId: string, name: string) => ({
  id,
  academic_year_id: yearId,
  class_id: "c9",
  name,
  class_teacher_membership_id: null,
  archived_at: null,
  ...STAMP,
});

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/academic-years"] = () =>
    page([year("y1", "2026-27", 2026, true), year("y0", "2025-26", 2025, false)]);
  stub.routes["GET /bff/api/v1/classes"] = () =>
    page([{ id: "c9", code: "IX", display_en: "Class IX", sort_order: 9, ...STAMP }]);
  stub.routes["GET /bff/api/v1/sections"] = () =>
    page([section("s-new", "y1", "A"), section("s-old", "y0", "B")]);
});
afterEach(() => uninstallBffStub());

it("FR-DDA-244 the month register of a finished year can be opened and printed", async () => {
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(["attendance.read", "tenant.structure.manage"]));
  const user = userEvent.setup();
  renderWithIntl(<AttendanceScreen />);
  await user.click(await screen.findByRole("radio", { name: /Month/ }));
  await user.selectOptions(await screen.findByRole("combobox", { name: "Academic year" }), "y0");
  await waitFor(() =>
    expect(screen.getByRole("combobox", { name: "Section" })).toHaveValue("s-old"),
  );
  // The months of that year, its last one first.
  expect(screen.getByRole("combobox", { name: "Month" })).toHaveValue("2026-03");
  await waitFor(() =>
    expect(stub.calls.some((c) => c.url.pathname.includes("/sections/s-old/attendance"))).toBe(
      true,
    ),
  );
});

it("FR-DDA-244 a teacher is offered no year", async () => {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["attendance.read"]));
  const user = userEvent.setup();
  renderWithIntl(<AttendanceScreen />);
  await user.click(await screen.findByRole("radio", { name: /Month/ }));
  await waitFor(() =>
    expect(screen.getByRole("combobox", { name: "Section" })).toHaveValue("s-new"),
  );
  expect(screen.queryByRole("combobox", { name: "Academic year" })).not.toBeInTheDocument();
});
