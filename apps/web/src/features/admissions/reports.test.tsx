import { screen } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { ReportsScreen } from "./ReportsScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/admissions/reports",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const year = (n: number, label: string) => ({
  id: `01920000-0000-7000-8000-00000000000${n}`,
  label,
  starts_on: `20${label.slice(0, 2)}-06-01`,
  ends_on: `20${label.slice(0, 2)}-05-31`,
  is_current: n === 1,
  version: 1,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
});

const REPORT = {
  academic_year_id: null,
  total: 0,
  admitted: 0,
  by_source: [],
  by_stage: [],
  by_class: [],
  by_week: [],
  lost_reasons: [],
  due_today: 0,
  overdue: 0,
  overdue_list: [],
  names_shown: false,
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["admissions.reports"]));
  stub.routes["GET /bff/api/v1/admissions/reports"] = () => Response.json(REPORT);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

describe("admissions reports year picker (FR-ENQ-032)", () => {
  it("lists every page of academic years, not only the first", async () => {
    stub.routes["GET /bff/api/v1/academic-years"] = (request) =>
      new URL(request.url).searchParams.get("cursor") === "p2"
        ? Response.json({ data: [year(2, "25-26")], next_cursor: null })
        : Response.json({ data: [year(1, "26-27")], next_cursor: "p2" });
    renderWithIntl(<ReportsScreen />);
    const picker = await screen.findByRole("combobox", { name: "Academic year" });
    expect(await screen.findByRole("option", { name: "25-26" })).toBeInTheDocument();
    expect(picker).toHaveTextContent("26-27");
  });
});
