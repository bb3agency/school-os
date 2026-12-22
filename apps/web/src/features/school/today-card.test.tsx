import { screen, within } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { HomeScreen } from "./HomeView";
import { TodayCard, type Today } from "./TodayCard";

/** FR-FIT-124..127, FR-FIT-130: the day at a glance. Synthetic numbers only. */

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof Navigation>()),
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({ locale: "en" }),
}));

const t = messages.en.school.home.today;

const TODAY: Today = {
  date: "2026-12-03",
  small_cell_min: 5,
  attendance: {
    students: 1240,
    marked: 1180,
    present: 1102,
    sections: 32,
    sections_not_marked: 2,
    not_marked: ["VI-B", "IX-A"],
  },
  fees: {
    receipts: 41,
    net_total: "184500.00",
    by_mode: [
      { mode: "cash", total: "102000.00" },
      { mode: "upi_qr", total: "80000.00" },
      { mode: "cheque", total: "2500.00" },
    ],
    taken_back: "0.00",
    day_closed: false,
    open_days: 0,
    overdue: "1240000.00",
    earlier_years_overdue: "0.00",
    students_owing: 312,
  },
  waiting: { corrections: 2, certificates: 1, fee_requests: null },
  tasks: { overdue: 2, due_today: 1, whole_school: true },
  next_deadline: null,
};

const anyone = () => true;
const row = (question: string) => {
  const item = screen.getByText(question).closest("li");
  if (!item) throw new Error(question);
  return item;
};

describe("the Today card", () => {
  it("answers the owner's questions without opening anything (FR-FIT-124, FR-FIT-125)", () => {
    renderWithIntl(<TodayCard today={{ status: "ready", data: TODAY }} can={anyone} />);
    expect(row(t.came)).toHaveTextContent("1,102 of 1,180");
    expect(row(t.came)).toHaveTextContent("2 classes not marked: VI\u2011B, IX\u2011A");
    expect(row(t.cameIn)).toHaveTextContent("₹1,84,500");
    expect(row(t.cameIn)).toHaveTextContent("41 receipts: Cash ₹1,02,000");
    expect(row(t.overdue)).toHaveTextContent("₹12,40,000");
    expect(row(t.overdue)).toHaveTextContent("312 students");
    expect(row(t.waiting)).toHaveTextContent("3");
    expect(row(t.waiting)).toHaveTextContent("2 corrections, 1 certificate");
    expect(row(t.late)).toHaveTextContent("2 tasks late");
    expect(screen.queryByText(t.dayBook)).toBeNull();
    expect(intlErrors).toEqual([]);
  });

  it("opens the whole school's tasks when the count is the whole school's (FR-DDA-164)", () => {
    const { unmount } = renderWithIntl(
      <TodayCard today={{ status: "ready", data: TODAY }} can={anyone} />,
    );
    // The page starts at "My tasks", which would hold none of the principal's "2 tasks late".
    expect(within(row(t.late)).getByRole("link")).toHaveAttribute("href", "/tasks?view=all");
    unmount();
    renderWithIntl(
      <TodayCard
        today={{
          status: "ready",
          data: { ...TODAY, tasks: { overdue: 2, due_today: 1, whole_school: false } },
        }}
        can={anyone}
      />,
    );
    expect(within(row(t.late)).getByRole("link")).toHaveAttribute("href", "/tasks");
  });

  it("FR-DDA-113 says why the day's total and the overdue figure differ from their parts", () => {
    const fees = { ...TODAY.fees!, taken_back: "1500.00", earlier_years_overdue: "240000.00" };
    renderWithIntl(
      <TodayCard today={{ status: "ready", data: { ...TODAY, fees } }} can={anyone} />,
    );
    expect(row(t.cameIn)).toHaveTextContent("Less ₹1,500 cancelled or refunded today");
    expect(row(t.overdue)).toHaveTextContent("₹2,40,000 of it is from earlier years");
    expect(intlErrors).toEqual([]);
  });

  it("a row opens the screen behind it only for those who may open it", () => {
    const { unmount } = renderWithIntl(
      <TodayCard today={{ status: "ready", data: TODAY }} can={() => false} />,
    );
    // The owner has no attendance screen: the count is there, no link to a refusal.
    expect(within(row(t.came)).queryByRole("link")).toBeNull();
    expect(within(row(t.cameIn)).getByRole("link")).toHaveAttribute("href", "/fees/daily");
    unmount();
    renderWithIntl(
      <TodayCard today={{ status: "ready", data: TODAY }} can={(p) => p === "completeness.read"} />,
    );
    expect(within(row(t.came)).getByRole("link")).toHaveAttribute("href", "/completeness");
  });

  it("says what is wrong, and only then: a day book left open, few children, no school", () => {
    const { unmount } = renderWithIntl(
      <TodayCard
        today={{
          status: "ready",
          data: { ...TODAY, fees: { ...TODAY.fees!, open_days: 2 } },
        }}
        can={anyone}
      />,
    );
    expect(row(t.dayBook)).toHaveTextContent("2 days not closed");
    unmount();
    const few = { ...TODAY.attendance!, students: null, marked: null, present: null };
    const { unmount: second } = renderWithIntl(
      <TodayCard today={{ status: "ready", data: { ...TODAY, attendance: few } }} can={anyone} />,
    );
    expect(row(t.came)).toHaveTextContent("Fewer than 5");
    second();
    const sunday = { ...TODAY.attendance!, sections: 0, sections_not_marked: 0, not_marked: [] };
    renderWithIntl(
      <TodayCard
        today={{ status: "ready", data: { ...TODAY, attendance: sunday, fees: null } }}
        can={anyone}
      />,
    );
    expect(row(t.came)).toHaveTextContent(t.noSchool);
    expect(screen.queryByText(t.cameIn)).toBeNull();
  });
});

describe("the home with it", () => {
  let stub: BffStub;
  beforeEach(() => {
    stub = installBffStub();
    stub.routes["GET /bff/session"] = () => Response.json({ authenticated: false, kind: "staff" });
  });
  afterEach(() => uninstallBffStub());
  const me = (roles: string[], permissions: string[]) => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json({
        display_name: "Sample Owner",
        permissions,
        roles,
        tenant_status: "active",
        settings: {},
      });
  };

  it("one call answers the owner's day: no second question for what it already says", async () => {
    me(["owner"], ["brief.read", "finance.read", "student.identity_change.approve", "kb.ask"]);
    stub.routes["GET /bff/api/v1/brief/today"] = () => Response.json(TODAY);
    renderWithIntl(<HomeScreen />);
    const card = await screen.findByRole("region", { name: t.title });
    expect(await within(card).findByText("₹1,84,500")).toBeVisible();
    for (const call of [
      "GET /bff/api/v1/change-requests",
      "GET /bff/api/v1/fees/approvals",
      "GET /bff/api/v1/fees/reports/daily",
      "GET /bff/api/v1/tasks",
    ]) {
      expect(stub.callsTo(call), call).toHaveLength(0);
    }
  });

  it("a day that cannot be loaded says so and leaves the rest of the page", async () => {
    me(["principal"], ["brief.read", "kb.ask"]);
    stub.routes["GET /bff/api/v1/brief/today"] = () => problem(500, "internal_error");
    renderWithIntl(<HomeScreen />);
    expect(await screen.findByText(t.loadError)).toBeVisible();
  });

  it("a clerk's own tasks are named on the home, the late one marked (FR-FIT-130)", async () => {
    me(["office_staff"], ["task.read", "student.read_basic"]);
    const task = (id: string, title: string, due_on: string) => ({
      id,
      title,
      due_on,
      status: "open",
      owner: { membership_id: "m", display_name: "Sample Clerk" },
    });
    stub.routes["GET /bff/api/v1/tasks"] = () =>
      page([
        task("t1", "Send the nominal rolls", "2020-01-02"),
        task("t2", "Collect bus forms", "2099-01-02"),
      ]);
    renderWithIntl(<HomeScreen />);
    const list = await screen.findByRole("list", { name: "Your tasks" });
    expect(within(list).getByText("Send the nominal rolls")).toBeVisible();
    expect(list).toHaveTextContent("late, was due 02/01/2020");
    expect(list).toHaveTextContent("by 02/01/2099");
    expect(stub.callsTo("GET /bff/api/v1/tasks")[0]?.url.searchParams.get("view")).toBe("mine");
  });
});
