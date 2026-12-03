import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { writePref } from "@/lib/ui-prefs";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { ATTRIBUTES, CLASS, SECTION, YEAR, me, summary } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { StudentsScreen } from "./StudentList";

const address = { search: "" };
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/students",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(address.search),
    useParams: () => ({ locale: "en" }),
  };
});

/** FR-UI-015: class, section, year and status in the address; never what is typed about a child. */

const sm = messages.en.students.list;
let stub: BffStub;
const bodies = () =>
  stub
    .callsTo("POST /bff/api/v1/students/search")
    .map((call) => JSON.parse(call.body) as Record<string, unknown>);

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.read_basic"]));
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([YEAR]);
  stub.routes["GET /bff/api/v1/classes"] = () => page([CLASS]);
  stub.routes["GET /bff/api/v1/sections"] = () => page([SECTION]);
  stub.routes["GET /bff/api/v1/attributes"] = () => Response.json(ATTRIBUTES);
  stub.routes["POST /bff/api/v1/students/search"] = () => page([summary()]);
});
afterEach(() => {
  uninstallBffStub();
  address.search = "";
  window.history.replaceState(null, "", "/");
  writePref("views.students", null);
});

describe("FR-UI-015 the students list keeps its filters in the address", () => {
  it("opens with the address's filters and ignores what is not an id or a status", async () => {
    address.search = `?class_id=${CLASS.id}&status=active&section_id=drop&q=venkat`;
    renderWithIntl(<StudentsScreen />);
    await waitFor(() => expect(bodies()).toHaveLength(1));
    expect(bodies()[0]).toMatchObject({ class_id: CLASS.id, status: "active" });
    expect(bodies()[0]).not.toHaveProperty("query");
    expect(bodies()[0]).not.toHaveProperty("section_id");
  });

  it("writes the class to the address, never the name", async () => {
    const user = userEvent.setup();
    renderWithIntl(<StudentsScreen />);
    await waitFor(() => expect(screen.getByLabelText(sm.filterClass)).toContainHTML(CLASS.id));
    await user.type(screen.getByLabelText(sm.searchLabel), "venkat");
    await user.selectOptions(screen.getByLabelText(sm.filterClass), CLASS.id);
    await user.click(screen.getByRole("button", { name: messages.en.common.search }));
    await waitFor(() =>
      expect(bodies().at(-1)).toMatchObject({ query: "venkat", class_id: CLASS.id }),
    );
    expect(window.location.search).toBe(`?class_id=${CLASS.id}`);
    // Clearing takes it out again.
    await user.click(screen.getByRole("button", { name: sm.clear }));
    expect(window.location.search).toBe("");
  });

  it("starts again when the address changes from outside, e.g. the menu's link to the list", async () => {
    address.search = `?class_id=${CLASS.id}`;
    const view = renderWithIntl(<StudentsScreen />);
    await waitFor(() => expect(bodies()[0]).toMatchObject({ class_id: CLASS.id }));
    view.unmount();
    address.search = "";
    renderWithIntl(<StudentsScreen />);
    await waitFor(() => expect(bodies().at(-1)).not.toHaveProperty("class_id"));
  });

  it("saves a view of the filters and applies it, keeping the name that was typed", async () => {
    writePref(
      "views.students",
      JSON.stringify([{ name: "Class 9", values: { class_id: CLASS.id } }]),
    );
    const user = userEvent.setup();
    renderWithIntl(<StudentsScreen />);
    await user.type(await screen.findByLabelText(sm.searchLabel), "venkat");
    await user.click(screen.getByRole("button", { name: messages.en.common.search }));
    await user.click(screen.getByRole("button", { name: messages.en.formKit.views.title }));
    await act(async () => screen.getByRole("button", { name: "Class 9" }).click());
    await waitFor(() =>
      expect(bodies().at(-1)).toMatchObject({ query: "venkat", class_id: CLASS.id }),
    );
    await waitFor(() => expect(screen.getByLabelText(sm.filterClass)).toHaveValue(CLASS.id));
    expect(screen.getByLabelText(sm.searchLabel)).toHaveValue("venkat");
  });
});
