import { screen, waitFor, within } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { forgetSessionInfo } from "@/lib/bff/session-client";
import { setNavigateForTesting } from "@/lib/bff/query";
import { messages, renderWithIntl } from "@/test/render";
import { DashboardScreen, SchoolsScreen } from "./platform/screens";
import { AcademicStructureScreen } from "./academic-structure/AcademicStructureScreen";
import { auditQuery } from "./school/audit-filters";
import { AuditScreen, toIsoDate } from "./school/screens";
import { UsersScreen } from "./users/UsersScreen";

// The operator schools list shows URL filters as chips (D75); a chip's remove button navigates.
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/platform/schools",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

type Route = (url: URL, request: Request) => Response | Promise<Response>;
let routes: Record<string, Route>;
let seen: URL[];
const navigate = vi.fn();

const page = (data: unknown[]) => Response.json({ data, next_cursor: null });

// Fixtures in the generated API shapes (apps/api/openapi.json). Synthetic data only.
const STAMP = {
  version: 1,
  created_at: "2026-06-01T04:30:00Z",
  updated_at: "2026-06-01T04:30:00Z",
};
const YEAR = {
  id: "0192f3a4-0000-7000-8000-0000000000a1",
  label: "2026-27",
  starts_on: "2026-06-01",
  ends_on: "2027-04-30",
  is_current: true,
  ...STAMP,
};
const CLASS_6 = {
  id: "0192f3a4-0000-7000-8000-0000000000c6",
  code: "6",
  display_en: "Class 6",
  display_te: "6వ తరగతి",
  sort_order: 6,
  ...STAMP,
};
const section = (name: string) => ({
  id: `0192f3a4-0000-7000-8000-0000000000${name.toLowerCase()}${name.toLowerCase()}`.slice(0, 36),
  academic_year_id: YEAR.id,
  class_id: CLASS_6.id,
  name,
  class_teacher_membership_id: null,
  ...STAMP,
});

beforeEach(() => {
  forgetSessionInfo();
  seen = [];
  routes = {};
  navigate.mockReset();
  setNavigateForTesting(navigate);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: Request) => {
      const url = new URL(input.url);
      seen.push(url);
      const route = routes[url.pathname];
      return route ? route(url, input) : Response.json({ code: "not_found" }, { status: 404 });
    }),
  );
});

afterEach(() => {
  setNavigateForTesting(undefined);
  vi.unstubAllGlobals();
});

describe("school screens wired to the BFF (US-202, US-102, FR-AUD-005)", () => {
  it("structure: classes in Telugu, sections with their class, section counts", async () => {
    routes["/bff/api/v1/academic-years"] = () => page([YEAR]);
    routes["/bff/api/v1/classes"] = () => page([CLASS_6]);
    routes["/bff/api/v1/sections"] = () => page([section("A"), section("B")]);
    renderWithIntl(<AcademicStructureScreen />, "te");

    expect(await screen.findByText("2026-27")).toBeInTheDocument();
    // DataTableV2 names its scroll region by the caption (NFR-A11Y-013).
    const classes = await screen.findByRole("region", {
      name: new RegExp(`^${messages.te.school.structure.classes.title}(\\.|$)`),
    });
    expect(within(classes).getByText("6వ తరగతి")).toBeInTheDocument();
    expect(within(classes).getByText("2")).toBeInTheDocument();
    const sections = await screen.findByRole("region", {
      name: new RegExp(`^${messages.te.school.structure.sections.title}(\\.|$)`),
    });
    expect(within(sections).getAllByText("6వ తరగతి")).toHaveLength(2);
  });

  it("structure: 'not found' for 404, 'not available' for 501 and a plain error for 500", async () => {
    routes["/bff/api/v1/academic-years"] = () => page([YEAR]);
    routes["/bff/api/v1/classes"] = () =>
      Response.json({ code: "not_implemented" }, { status: 501 });
    routes["/bff/api/v1/sections"] = () =>
      Response.json({ code: "internal_error" }, { status: 500 });
    renderWithIntl(<AcademicStructureScreen />, "te");

    expect(await screen.findByText("2026-27")).toBeInTheDocument();
    expect(await screen.findByText(messages.te.common.notAvailableYetTitle)).toBeInTheDocument();
    // Sections load once the year is known, and a 5xx is retried once first (no back-off in
    // tests: test/render.tsx).
    expect(await screen.findByText(messages.te.common.loadErrorTitle)).toBeInTheDocument();
    expect(seen.map((u) => u.pathname).sort()).toEqual(
      expect.arrayContaining([
        "/bff/api/v1/academic-years",
        "/bff/api/v1/classes",
        "/bff/api/v1/sections",
      ]),
    );
  });

  it("users: renders the list", async () => {
    routes["/bff/api/v1/users"] = () =>
      page([
        {
          id: "0192f3a4-0000-7000-8000-0000000000d1",
          membership_id: "0192f3a4-0000-7000-8000-0000000000e1",
          display_name: "Lakshmi K",
          email: null,
          preferred_language: "te",
          status: "suspended",
          expires_at: null,
          roles: ["office_staff", "custom_librarian"],
          scopes: [
            { type: "class", ref: CLASS_6.id },
            { type: "section", ref: "s1" },
            { type: "section", ref: "s2" },
          ],
          last_login_at: null,
          created_at: "2026-06-01T04:30:00Z",
          version: 3,
        },
      ]);
    renderWithIntl(<UsersScreen />);
    expect(await screen.findByText("Lakshmi K")).toBeInTheDocument();
    // Role tags: the built-in name, and the key of a role /roles could not name.
    expect(screen.getByText("Office staff")).toBeInTheDocument();
    expect(screen.getByText("custom_librarian")).toBeInTheDocument();
    expect(screen.getByText("1 class and 2 sections")).toBeInTheDocument();
    expect(screen.getByText(messages.en.status.member.suspended)).toBeInTheDocument();
    expect(seen.find((u) => u.pathname === "/bff/api/v1/users")?.searchParams.get("limit")).toBe(
      "200",
    );
  });

  it("users: step-up required sends the user to re-authenticate", async () => {
    routes["/bff/api/v1/users"] = () =>
      Response.json(
        {
          code: "step_up_required",
          step_up_url: "/bff/auth/step-up?next=%2Fsettings%2Fusers",
        },
        { status: 428 },
      );
    renderWithIntl(<UsersScreen />);
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith("/bff/auth/step-up?next=%2Fsettings%2Fusers"),
    );
    expect(screen.getByRole("status")).toBeInTheDocument();
  });

  it("explains 'choose a school first' (409 active_tenant_required) and no access (403)", async () => {
    routes["/bff/api/v1/users"] = () =>
      Response.json({ code: "active_tenant_required" }, { status: 409 });
    renderWithIntl(<UsersScreen />);
    expect(
      await screen.findByText(messages.en.errors.load.active_tenant_required),
    ).toBeInTheDocument();
  });

  it("explains a missing permission (403)", async () => {
    routes["/bff/api/v1/users"] = () => Response.json({ code: "forbidden" }, { status: 403 });
    renderWithIntl(<UsersScreen />, "te");
    expect(await screen.findByText(messages.te.errors.load.forbidden)).toBeInTheDocument();
  });

  it("session ended: sends the user to sign in", async () => {
    routes["/bff/api/v1/users"] = () => Response.json({ code: "unauthenticated" }, { status: 401 });
    renderWithIntl(<UsersScreen />);
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith(expect.stringMatching(/^\/bff\/auth\/login\?next=/)),
    );
  });

  it("audit: passes filters, converting DD/MM/YYYY dates", async () => {
    routes["/bff/api/v1/audit/events"] = () =>
      page([
        {
          id: "0192f3a4-0000-7000-8000-0000000000f1",
          seq: 7,
          occurred_at: "2026-09-26T04:30:00Z",
          actor_type: "user",
          actor_id: "0192f3a4-0000-7000-8000-0000000000d1",
          action: "tenant.class.created",
          resource_type: "class",
          resource_id: CLASS_6.id,
          summary: { fields: ["code", "display_en"], count: 1 },
          request_id: "req_1",
        },
      ]);
    renderWithIntl(
      <AuditScreen
        filters={{
          actor: " 0192f3a4-0000-7000-8000-0000000000d1 ",
          action: "",
          from: "01/06/2026",
          to: "31/02/2026",
        }}
      />,
    );
    expect(await screen.findByText("Fields: code, display en; Count: 1")).toBeInTheDocument();
    expect(screen.getByText("Staff user · 0192f3a4")).toBeInTheDocument();
    // FR-AUD-005: the table shows 8 characters, so the row links to the full-ID filter.
    const who = screen.getByRole("link", { name: /Show only events by Staff user · 0192f3a4/ });
    const href = new URL(who.getAttribute("href") ?? "", "http://x");
    expect(href.pathname).toMatch(/\/audit$/);
    expect(href.searchParams.get("actor")).toBe("0192f3a4-0000-7000-8000-0000000000d1");
    expect(href.searchParams.get("from")).toBe("01/06/2026");
    const url = seen.find((u) => u.pathname === "/bff/api/v1/audit/events");
    expect(url?.searchParams.get("actor")).toBe("0192f3a4-0000-7000-8000-0000000000d1");
    // The day starts at midnight India time; the API refuses a time without an offset.
    expect(url?.searchParams.get("from")).toBe("2026-06-01T00:00:00+05:30");
    expect(url?.searchParams.has("to")).toBe(false);
    expect(url?.searchParams.has("action")).toBe(false);
  });

  it("audit: pages past 100 events; new filters start at the first page (docs/09 §2)", async () => {
    const event = (seq: number, action: string) => ({
      id: `0192f3a4-0000-7000-8000-0000000000${seq.toString(16).padStart(2, "0")}`,
      seq,
      occurred_at: "2026-09-26T04:30:00Z",
      actor_type: "user",
      actor_id: "0192f3a4-0000-7000-8000-0000000000d1",
      action,
      resource_type: "class",
      resource_id: CLASS_6.id,
      summary: { count: seq },
      request_id: `req_${seq}`,
    });
    routes["/bff/api/v1/audit/events"] = (url) =>
      url.searchParams.get("cursor") === "audit-2"
        ? page([event(1, "tenant.class.created")])
        : Response.json({ data: [event(2, "tenant.class.updated")], next_cursor: "audit-2" });
    function Harness() {
      const [actor, setActor] = useState<string | undefined>(undefined);
      return (
        <>
          <button type="button" onClick={() => setActor("0192f3a4-0000-7000-8000-0000000000d1")}>
            Filter by clerk
          </button>
          <AuditScreen filters={actor ? { actor } : {}} />
        </>
      );
    }
    renderWithIntl(<Harness />);
    expect(await screen.findByText("Count: 2")).toBeInTheDocument();
    const pager = screen.getByRole("navigation", { name: messages.en.school.audit.pagesLabel });
    within(pager).getByRole("button", { name: /Next/ }).click();
    expect(await screen.findByText("Count: 1")).toBeInTheDocument();
    const audit = () => seen.filter((u) => u.pathname === "/bff/api/v1/audit/events");
    expect(audit().at(-1)?.searchParams.get("cursor")).toBe("audit-2");
    screen.getByRole("button", { name: "Filter by clerk" }).click();
    await waitFor(() =>
      expect(audit().at(-1)?.searchParams.get("actor")).toBe(
        "0192f3a4-0000-7000-8000-0000000000d1",
      ),
    );
    expect(audit().at(-1)?.searchParams.has("cursor")).toBe(false);
  });

  it("toIsoDate only accepts real dates", () => {
    expect(toIsoDate("29/02/2028")).toBe("2028-02-29");
    expect(toIsoDate("29/02/2027")).toBeUndefined();
    expect(toIsoDate(undefined)).toBeUndefined();
  });

  it("FR-AUD-005, D56: toIsoDate takes ISO YYYY-MM-DD as well as DD/MM/YYYY", () => {
    expect(toIsoDate("2026-06-01")).toBe("2026-06-01");
    expect(toIsoDate(" 2028-02-29 ")).toBe("2028-02-29");
    expect(toIsoDate("01/06/2026")).toBe("2026-06-01");
    // Invalid: days that do not exist, other shapes and mixed separators.
    expect(toIsoDate("2027-02-29")).toBeUndefined();
    expect(toIsoDate("2026-13-01")).toBeUndefined();
    expect(toIsoDate("2026-6-1")).toBeUndefined();
    expect(toIsoDate("2026/06/01")).toBeUndefined();
    expect(toIsoDate("01-06-2026")).toBeUndefined();
    expect(toIsoDate("yesterday")).toBeUndefined();
  });

  it("FR-AUD-005, D56: an ISO 'To date' also ends at the next day's midnight in IST", () => {
    expect(auditQuery({ from: "2026-11-03", to: "2026-11-03" })).toEqual({
      from: "2026-11-03T00:00:00+05:30",
      to: "2026-11-04T00:00:00+05:30",
    });
    expect(auditQuery({ from: "03/11/2026", to: "2026-12-31" })).toEqual({
      from: "2026-11-03T00:00:00+05:30",
      to: "2027-01-01T00:00:00+05:30",
    });
    expect(auditQuery({ from: "2026-02-30", to: "nonsense" })).toEqual({});
  });

  it("FR-DDA-139: the audit filter reads a date as the school writes it", () => {
    // The school's format may be DD-MM-YYYY (the table above the filter shows it so).
    expect(auditQuery({ from: "01-06-2026", to: "1/6/2026" })).toEqual({
      from: "2026-06-01T00:00:00+05:30",
      to: "2026-06-02T00:00:00+05:30",
    });
    expect(auditQuery({ from: "31-02-2026" })).toEqual({});
  });

  it("FR-AUD-005: the 'To date' day is included (the API's range is [from, to))", () => {
    expect(auditQuery({ from: "03/11/2026", to: "03/11/2026" })).toEqual({
      from: "2026-11-03T00:00:00+05:30",
      to: "2026-11-04T00:00:00+05:30",
    });
    // Month and year ends roll over.
    expect(auditQuery({ to: "31/12/2026" }).to).toBe("2027-01-01T00:00:00+05:30");
    expect(auditQuery({ to: "28/02/2027" }).to).toBe("2027-03-01T00:00:00+05:30");
  });
});

describe("platform screens wired to the BFF (FR-PLT-001)", () => {
  it("dashboard: shows the tiles the API returns and hides the ones it leaves out", async () => {
    routes["/bff/api/v1/platform/dashboard"] = () =>
      Response.json({
        mrr_inr: "125000.00",
        arr_inr: "1500000.00",
        schools_by_status: { active: 12, suspended: 1 },
        schools_by_tier: { shared: 11, dedicated: 2 },
        trials_running: 3,
        trials_ending_14d: 1,
        fleet_by_status: { healthy: 4, degraded: 1 },
        fleet_versions: { "2026.09.1": 5 },
        // A support-only operator would get these; billing tiles are null (no permission).
        past_due_count: null,
        ai_spend_mtd_inr: null,
        open_tickets_by_priority: null,
      });
    renderWithIntl(<DashboardScreen />);
    const kpis = screen.getByRole("region", { name: messages.en.platform.dashboard.kpisLabel });
    await waitFor(() => expect(within(kpis).getByText("12")).toBeInTheDocument());
    expect(within(kpis).getByText("4 of 5 healthy")).toBeInTheDocument();
    expect(within(kpis).getByText("1 suspended · 0 offboarding")).toBeInTheDocument();
    expect(within(kpis).queryByText(messages.en.platform.dashboard.pastDue)).toBeNull();
    expect(within(kpis).queryByText(messages.en.platform.dashboard.openTickets)).toBeNull();
  });

  it("dashboard: explains a missing permission in Telugu", async () => {
    routes["/bff/api/v1/platform/dashboard"] = () =>
      Response.json({ code: "forbidden" }, { status: 403 });
    renderWithIntl(<DashboardScreen />, "te");
    expect(await screen.findByText(messages.te.errors.load.forbidden)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      messages.te.platform.dashboard.title,
    );
  });

  it("schools: passes the URL's filters and lists tenant metadata", async () => {
    routes["/bff/api/v1/platform/tenants"] = () =>
      page([
        {
          tenant_id: "0192f3a4-0000-7000-8000-000000000001",
          school_name: "Sri Saraswati High School",
          code: "sshs",
          tier: "dedicated",
          tenant_status: "active",
          subscription_status: "past_due",
          plan_code: "standard",
          deployment_status: "unreachable",
          app_version: "2026.09.1",
          last_heartbeat_at: "2026-09-26T04:30:00Z",
          created_at: "2026-06-01T04:30:00Z",
        },
      ]);
    renderWithIntl(
      <SchoolsScreen filters={{ q: " saraswati ", status: "active", pastDue: true }} />,
    );
    const link = await screen.findByRole("link", { name: "Sri Saraswati High School" });
    expect(link).toHaveAttribute("href", "/platform/schools/0192f3a4-0000-7000-8000-000000000001");
    expect(
      within(screen.getByRole("table")).getByText(messages.en.status.subscription.past_due),
    ).toBeInTheDocument();
    expect(screen.getByText(messages.en.status.deployment.unreachable)).toBeInTheDocument();
    const url = seen.find(
      (u) => u.pathname === "/bff/api/v1/platform/tenants" && u.searchParams.has("q"),
    );
    expect(url?.searchParams.get("q")).toBe("saraswati");
    expect(url?.searchParams.get("status")).toBe("active");
    expect(url?.searchParams.get("past_due")).toBe("true");
    expect(url?.searchParams.has("trial_ending")).toBe(false);
  });
});
