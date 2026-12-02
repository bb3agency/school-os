import { QueryClient } from "@tanstack/react-query";
import { screen, waitFor } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CR_KEYS } from "@/features/change-requests/ChangeRequestsScreen";
import { DQ_KEYS } from "@/features/findings/data";
import { IMPORTS_LIST_KEY } from "@/features/imports/ImportsScreen";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { HomeScreen } from "./HomeView";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(uninstallBffStub);

describe("FR-WALK-009 the home of a paused school", () => {
  const permissions = ["dq.findings.read", "student.identity_change.approve", "import.run"];

  it.each(["suspended", "offboarding"])(
    "asks for nothing and shows no failed cards (%s)",
    async (status) => {
      stub.routes["GET /bff/api/v1/me"] = () =>
        Response.json({ ...me(permissions), roles: ["owner"], tenant_status: status });
      renderWithIntl(<HomeScreen />);
      await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
      await waitFor(() => expect(screen.queryByText(/Waiting for you/)).not.toBeInTheDocument());
      expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
      expect(screen.queryByText(/could not be loaded|couldn't load/i)).not.toBeInTheDocument();
      expect(stub.callsTo("GET /bff/api/v1/dq/summary")).toHaveLength(0);
      expect(stub.callsTo("GET /bff/api/v1/change-requests")).toHaveLength(0);
    },
  );
});

/**
 * FR-UX-OFF-011: the home's numbers have the keys of the screens behind them, so deciding a
 * correction, running the checks or starting an import refreshes them. They had keys of their
 * own that no write refreshed: back on the home within 30 s the old counts were still there.
 */
describe("the home's counts after work done on other screens", () => {
  it.each([
    ["a decided correction", CR_KEYS.all, "GET /bff/api/v1/change-requests"],
    ["finished checks", DQ_KEYS.summary, "GET /bff/api/v1/dq/summary"],
    ["a new or settled import", IMPORTS_LIST_KEY, "GET /bff/api/v1/imports"],
  ])("are read again after %s", async (_name, key, route) => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["dq.findings.read", "student.identity_change.approve", "import.run"]));
    stub.routes["GET /bff/api/v1/dq/summary"] = () =>
      Response.json({
        blockers: 1,
        warnings: 0,
        students_with_blockers: 1,
        by_rule: [],
        by_severity: {},
        last_run: null,
        profile_key: null,
      });
    stub.routes["GET /bff/api/v1/change-requests"] = () => page([]);
    stub.routes["GET /bff/api/v1/imports"] = () => page([]);
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    });
    renderWithIntl(<HomeScreen />, "en", client);
    await screen.findByText(/^Good (morning|afternoon|evening)/);
    await waitFor(() => expect(stub.callsTo(route)).toHaveLength(1));
    await client.invalidateQueries({ queryKey: key });
    await waitFor(() => expect(stub.callsTo(route)).toHaveLength(2));
  });
});
