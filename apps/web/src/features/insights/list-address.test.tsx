import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TasksScreen } from "@/features/circulars/TasksScreen";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { FlagsScreen } from "./FlagsScreen";

const en = messages.en;
const address = vi.hoisted(() => ({ search: "" }));

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/flags",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(address.search),
    useParams: () => ({ locale: "en" }),
  };
});

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/insights/flags"] = () => page([]);
  stub.routes["GET /bff/api/v1/insights/summary"] = () =>
    Response.json({ since: "2026-11-03", raised: 0, actioned_on_time: 0, overdue: 0, open: 0 });
  stub.routes["GET /bff/api/v1/insights/settings"] = () =>
    Response.json({ version: 0, due_days: 7, rules: [] });
  stub.routes["GET /bff/api/v1/tasks"] = () => page([]);
});
afterEach(() => {
  uninstallBffStub();
  window.history.replaceState(null, "", "/");
  address.search = "";
  expect(intlErrors).toEqual([]);
});

describe("FR-UI-099: the lists of flags and tasks keep their filters in the address", () => {
  it("flags: the address is read, a word it does not know is left, a choice is written back", async () => {
    address.search = "view=all&status=closed&due=Synthetica+Ravi";
    window.history.replaceState(null, "", `/flags?${address.search}`);
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["insights.read"]));
    renderWithIntl(<FlagsScreen />);
    await waitFor(() =>
      expect(stub.callsTo("GET /bff/api/v1/insights/flags").length).toBeGreaterThan(0),
    );
    const asked = stub.callsTo("GET /bff/api/v1/insights/flags")[0]?.url.searchParams;
    expect(asked?.get("view")).toBe("all");
    expect(asked?.get("status")).toBe("closed");
    expect(asked?.get("due")).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText(en.insights.dueLabel), "overdue");
    expect(new URLSearchParams(window.location.search).get("due")).toBe("overdue");
    await userEvent.selectOptions(screen.getByLabelText(en.insights.statusLabel), "active");
    // The usual choice is no filter: the plain address is the plain list.
    expect(new URLSearchParams(window.location.search).has("status")).toBe(false);
  });

  it("tasks: the same", async () => {
    address.search = "view=all&due=overdue";
    window.history.replaceState(null, "", `/tasks?${address.search}`);
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["task.read", "task.read_all"]));
    renderWithIntl(<TasksScreen />);
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/tasks").length).toBeGreaterThan(0));
    const asked = stub.callsTo("GET /bff/api/v1/tasks")[0]?.url.searchParams;
    expect(asked?.get("view")).toBe("all");
    expect(asked?.get("due")).toBe("overdue");
    await userEvent.selectOptions(screen.getByLabelText(en.tasks.dueLabel), "week");
    expect(new URLSearchParams(window.location.search).get("due")).toBe("week");
  });
});
