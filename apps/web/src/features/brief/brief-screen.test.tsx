import { screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { renderWithIntl } from "@/test/render";
import { BriefScreen } from "./BriefScreen";
import { BRIEF_READ } from "./data";

/** FR-BRF-016: hidden blockers and receipts read as what they are, never as a wrong number. */

let stub: BffStub;

const brief = (blockers: number | null, receipts: number | null, cancelled?: number | null) => ({
  id: null,
  stored: false,
  week_start: "2026-11-02",
  week_end: "2026-11-08",
  as_of: "2026-11-09",
  built_at: null,
  previous_week_start: null,
  small_cell_min: 5,
  readiness: null,
  findings: { blockers, warnings: 12, students_with_blockers: blockers },
  changes_waiting: null,
  certificates_issued: null,
  deadlines: null,
  deadline_days: 14,
  fees: {
    receipts,
    cancelled,
    collected: "12500.00",
    balance: "90000.00",
    overdue: "15000.00",
    students_owing: 20,
    followups: null,
  },
  ask: null,
});

function open(body: unknown) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me([BRIEF_READ]));
  stub.routes["GET /bff/api/v1/brief/weekly"] = () => Response.json(body);
  stub.routes["GET /bff/api/v1/brief/weekly/history"] = () => Response.json({ items: [] });
  stub.routes["GET /bff/api/v1/brief/preferences"] = () =>
    Response.json({ in_app: true, email: false, email_available: false, version: 0 });
  renderWithIntl(<BriefScreen initialWeek={null} />);
}

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(uninstallBffStub);

describe("FR-BRF-016 hidden blockers and receipts", () => {
  it("says fewer than five students and fewer than five receipts", async () => {
    open(brief(null, null));
    expect(await screen.findByText("Fewer than 5 students")).toBeInTheDocument();
    expect(screen.getByText("Fewer than 5 receipts")).toBeInTheDocument();
  });

  it("shows the counts when they are not small", async () => {
    open(brief(41, 18));
    expect(await screen.findByText("41")).toBeInTheDocument();
    expect(screen.getByText("18 receipts")).toBeInTheDocument();
  });

  it("FR-DDA-114 says that the overdue figure is this year's, and what it leaves out", async () => {
    const base = brief(41, 18);
    open({
      ...base,
      fees: { ...base.fees, earlier_years_due: "240000.00", earlier_years_students: 12 },
    });
    expect(await screen.findByText("This year’s fees overdue")).toBeInTheDocument();
    expect(
      screen.getByText(/₹2,40,000\.00 more is overdue from earlier years/),
    ).toBeInTheDocument();
  });

  it("FR-WALK-007 says how many were cancelled only when there are some it may show", async () => {
    open(brief(41, 18, 6));
    expect(await screen.findByText("18 receipts (6 cancelled)")).toBeInTheDocument();
  });

  it.each([0, null])(
    "FR-QA5-170 says plainly that the plan includes no AI answers (included %s)",
    async (included) => {
      open({ ...brief(41, 18), ask: { answers: 0, included } });
      expect(
        await screen.findByText("0 answers used. Your plan includes no AI answers."),
      ).toBeInTheDocument();
      expect(screen.queryByText(/of 0 answers/)).not.toBeInTheDocument();
    },
  );

  it("FR-QA5-170 counts against the bundle when the plan includes answers", async () => {
    open({ ...brief(41, 18), ask: { answers: 40, included: 300 } });
    expect(await screen.findByText("40 of 300 answers in your bundle used")).toBeInTheDocument();
  });

  it.each([0, null])("FR-WALK-007 says nothing about cancelled receipts for %s", async (n) => {
    open(brief(41, 18, n));
    await screen.findByText("18 receipts");
    expect(screen.queryByText(/cancelled/)).not.toBeInTheDocument();
  });
});
