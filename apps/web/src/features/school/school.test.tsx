import { KNOWN_API_CODES } from "@/lib/api-errors";
import { QueryClient } from "@tanstack/react-query";
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ChooseSchoolView } from "@/features/auth/ChooseSchoolView";
import { CheckInvitationsButton } from "@/features/auth/CheckInvitationsButton";
import { PendingInvitations } from "@/features/auth/PendingInvitations";
import {
  CSRF,
  installBffStub,
  page,
  problem,
  uninstallBffStub,
  type BffStub,
} from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { AnnouncementBanner, resetDismissedAnnouncements } from "./AnnouncementBanner";
import { BillingScreen } from "./BillingView";
import { HomeScreen } from "./HomeView";
import { AuditScreen } from "./screens";
import { SupportScreen, SupportTicketScreen } from "./SupportScreens";
import { duplicateLandmarks } from "@/test/landmarks";

/** School-side screens (US-1204, FR-PLT-026, FR-PLT-027, FR-IAM-013). Synthetic data only. */

const T = "0192f3a4-0000-7000-8000-000000000001";
const sm = messages.en.school;
let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  resetDismissedAnnouncements();
});
afterEach(uninstallBffStub);

describe("school home (dashboard)", () => {
  const IMPORT = {
    id: "0192f3a4-0000-7000-8000-00000000b001",
    status: "committed",
    source: "admission_register",
    row_count: 412,
    error_count: 0,
    created_at: "2026-09-20T05:00:00Z",
    created_by: "0192f3a4-0000-7000-8000-00000000c001",
    committed_at: "2026-09-20T05:10:00Z",
    reverted_at: null,
  };

  it("shows only numbers the API returns, with work waiting and clear actions", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(
        me(["dq.findings.read", "student.identity_change.approve", "import.run", "kb.ask"]),
      );
    stub.routes["GET /bff/api/v1/dq/summary"] = () =>
      Response.json({
        blockers: 12,
        warnings: 30,
        students_with_blockers: 9,
        by_rule: [],
        by_severity: {},
        last_run: null,
        profile_key: null,
      });
    stub.routes["GET /bff/api/v1/change-requests"] = () =>
      Response.json({ data: [{}, {}, {}], next_cursor: null });
    stub.routes["GET /bff/api/v1/imports"] = () => page([IMPORT]);
    renderWithIntl(<HomeScreen />);

    expect(
      await screen.findByText(/^Good (morning|afternoon|evening), Office Clerk$/),
    ).toBeVisible();
    const kpis = screen.getByRole("region", { name: sm.home.kpi.label });
    expect(
      await within(kpis).findByRole("group", { name: sm.home.kpi.blockers }),
    ).toHaveTextContent("12");
    expect(within(kpis).getByRole("group", { name: sm.home.kpi.warnings })).toHaveTextContent("30");
    expect(within(kpis).getByRole("group", { name: sm.home.changesWaiting })).toHaveTextContent(
      "3",
    );
    expect(await screen.findByText("3 changes are waiting for approval.")).toBeVisible();
    expect(screen.getByRole("link", { name: sm.home.work.checksAction })).toHaveAttribute(
      "href",
      "/findings",
    );
    expect(await screen.findByRole("link", { name: "Admission register" })).toHaveAttribute(
      "href",
      `/imports/${IMPORT.id}`,
    );
    // Only pending requests are counted, from one page.
    const call = stub.callsTo("GET /bff/api/v1/change-requests")[0];
    expect(call?.url.searchParams.get("status")).toBe("pending");
    // The school has imports: no getting-started steps.
    expect(screen.queryByRole("list", { name: sm.home.steps.label })).toBeNull();
    expect(intlErrors).toEqual([]);
  });

  it("without those permissions: no numbers, no API calls, and no steps they cannot do (FR-LIVE-006)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.read_basic"]));
    renderWithIntl(<HomeScreen />, "te");
    expect(await screen.findByText(messages.te.school.home.nothingTitle)).toBeVisible();
    expect(screen.queryByRole("list", { name: messages.te.school.home.steps.label })).toBeNull();
    expect(screen.queryByRole("region", { name: messages.te.school.home.kpi.label })).toBeNull();
    expect(stub.callsTo("GET /bff/api/v1/dq/summary")).toHaveLength(0);
    expect(stub.callsTo("GET /bff/api/v1/change-requests")).toHaveLength(0);
    expect(stub.callsTo("GET /bff/api/v1/imports")).toHaveLength(0);
    expect(intlErrors).toEqual([]);
  });

  it("office staff who can import get the two steps of a new school (FR-LIVE-006)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["import.run"]));
    stub.routes["GET /bff/api/v1/imports"] = () => page([]);
    renderWithIntl(<HomeScreen />);
    const steps = await screen.findByRole("list", { name: sm.home.steps.label });
    expect(within(steps).getAllByRole("listitem")).toHaveLength(2);
    expect(within(steps).getByRole("link", { name: sm.home.steps.import.title })).toHaveAttribute(
      "href",
      "/imports",
    );
  });

  it("FR-QA5-086: no first steps where the records are already there and checked", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["import.run", "dq.findings.read"]));
    stub.routes["GET /bff/api/v1/imports"] = () => page([]);
    stub.routes["GET /bff/api/v1/dq/summary"] = () =>
      Response.json({
        profile_key: null,
        blockers: 15,
        warnings: 125,
        students_with_blockers: 15,
        by_severity: { blocker: 15, high: 85, medium: 30, low: 6, note: 4 },
        by_rule: [],
        last_run: null,
      });
    renderWithIntl(<HomeScreen />);
    expect(await screen.findByText(/15 blocking problems/)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: sm.home.steps.label })).toBeNull();
  });

  it("office home: 'Add a student' is the one primary action", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["student.create", "dq.findings.read", "kb.ask"]));
    stub.routes["GET /bff/api/v1/dq/summary"] = () =>
      Response.json({
        blockers: 0,
        warnings: 0,
        students_with_blockers: 0,
        by_rule: [],
        by_severity: {},
        last_run: null,
        profile_key: null,
      });
    renderWithIntl(<HomeScreen />);
    expect(await screen.findByRole("link", { name: sm.home.primary.addStudent })).toHaveAttribute(
      "href",
      "/students/new",
    );
    expect(screen.getByRole("link", { name: sm.home.askAction })).toHaveAttribute("href", "/ask");
    // Office staff never load money or readiness on their home.
    expect(stub.callsTo("GET /bff/api/v1/fees/status")).toHaveLength(0);
    expect(stub.callsTo("GET /bff/api/v1/dq/profiles")).toHaveLength(0);
  });

  it("office home: certificate counts only, linking to the register (FR-COMP-045)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["compliance.read"]));
    stub.routes["GET /bff/api/v1/compliance/summary"] = () =>
      Response.json({ expired: 2, expiring: 1, missing: 3 });
    renderWithIntl(<HomeScreen />);
    expect(
      await screen.findByText(
        "2 certificates have expired, 1 expire soon and 3 are not recorded yet.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: new RegExp(sm.home.work.complianceAction) }),
    ).toHaveAttribute("href", "/compliance");
  });

  it("no certificate card without compliance.read (no call)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.create"]));
    renderWithIntl(<HomeScreen />);
    await screen.findByRole("link", { name: sm.home.primary.addStudent });
    expect(stub.callsTo("GET /bff/api/v1/compliance/summary")).toHaveLength(0);
    expect(screen.queryByText(sm.home.work.complianceTitle)).not.toBeInTheDocument();
  });

  it("teacher home: attendance and marks as large links, no setup steps, no fee calls", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json({
        ...me(["attendance.record", "marks.record", "kb.ask", "finance.read"]),
        roles: ["class_teacher"],
      });
    renderWithIntl(<HomeScreen />);
    const tasks = await screen.findByRole("region", { name: sm.home.teacher.title });
    expect(within(tasks).getByRole("link", { name: /Take attendance/ })).toHaveAttribute(
      "href",
      "/attendance",
    );
    expect(within(tasks).getByRole("link", { name: /Enter marks/ })).toHaveAttribute(
      "href",
      "/marks",
    );
    expect(screen.queryByRole("list", { name: sm.home.steps.label })).toBeNull();
    expect(stub.callsTo("GET /bff/api/v1/fees/status")).toHaveLength(0);
    expect(intlErrors).toEqual([]);
  });

  it("accountant home: today's fee totals from the day book, fee requests to decide", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json({
        ...me(["finance.read", "fee.collect", "fee.concession.approve"]),
        roles: ["accountant"],
      });
    stub.routes["GET /bff/api/v1/fees/status"] = () =>
      Response.json({
        enabled: true,
        today: "2026-10-18",
        day_closed: false,
        financial_year: "2026-27",
        paper_size: "A5",
      });
    stub.routes["GET /bff/api/v1/fees/reports/daily"] = () =>
      Response.json({
        date: "2026-10-18",
        by_collector: [],
        by_mode: [],
        cancellations: [],
        cancelled_total: "0.00",
        cash_to_hand_over: "1500.00",
        cheque_to_hand_over: "0.00",
        closed: null,
        net_total: "2500.00",
        receipts: [{}, {}],
        receipts_total: "2500.00",
        refunded_total: "0.00",
      });
    stub.routes["GET /bff/api/v1/fees/approvals"] = () =>
      Response.json([{ can_decide: true }, { can_decide: false }]);
    renderWithIntl(<HomeScreen />);
    expect(await screen.findByRole("link", { name: sm.home.primary.collectFees })).toHaveAttribute(
      "href",
      "/fees/collect",
    );
    const kpis = await screen.findByRole("region", { name: sm.home.kpi.label });
    await waitFor(() =>
      expect(within(kpis).getByRole("group", { name: sm.home.kpi.feesToday })).toHaveTextContent(
        "2,500",
      ),
    );
    expect(within(kpis).getByRole("group", { name: sm.home.kpi.feeApprovals })).toHaveTextContent(
      "1",
    );
    expect(
      stub.callsTo("GET /bff/api/v1/fees/reports/daily")[0]?.url.searchParams.get("date"),
    ).toBe("2026-10-18");
    expect(await screen.findByText(sm.home.work.dayOpen)).toBeVisible();
  });

  it("principal home: portal readiness first, approvals as the primary action", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json({
        ...me(["dq.findings.read", "student.identity_change.approve"]),
        roles: ["principal"],
      });
    stub.routes["GET /bff/api/v1/dq/summary"] = () =>
      Response.json({
        blockers: 4,
        warnings: 1,
        students_with_blockers: 3,
        by_rule: [],
        by_severity: {},
        last_run: null,
        profile_key: null,
      });
    stub.routes["GET /bff/api/v1/change-requests"] = () =>
      Response.json({ data: [{}], next_cursor: null });
    stub.routes["GET /bff/api/v1/dq/profiles"] = () =>
      Response.json([
        { key: "udise", readiness: false, label_en: "UDISE+", label_te: "UDISE+" },
        { key: "ap_ssc_2027", readiness: true, label_en: "AP SSC 2027", label_te: "AP SSC 2027" },
      ]);
    stub.routes["GET /bff/api/v1/dq/readiness/ap_ssc_2027"] = () =>
      Response.json({
        last_run: null,
        profile: { key: "ap_ssc_2027" },
        sections: [],
        totals: { ready: 30, students: 40, blocked: 5, needs_parent: 3, needs_school: 2 },
      });
    renderWithIntl(<HomeScreen />);
    expect(
      await screen.findByRole("link", { name: sm.home.primary.reviewApprovals }),
    ).toHaveAttribute("href", "/change-requests");
    const kpis = await screen.findByRole("region", { name: sm.home.kpi.label });
    await waitFor(() =>
      expect(within(kpis).getByRole("group", { name: sm.home.kpi.readiness })).toHaveTextContent(
        "75%",
      ),
    );
    // Readiness is the first card.
    expect(within(kpis).getAllByRole("group")[0]).toHaveAccessibleName(sm.home.kpi.readiness);
  });

  it("principal home: readiness rounds half up exactly (23 of 40 is 58%, not 57%)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json({ ...me(["dq.findings.read"]), roles: ["principal"] });
    stub.routes["GET /bff/api/v1/dq/profiles"] = () =>
      Response.json([
        { key: "ap_ssc_2027", readiness: true, label_en: "AP SSC 2027", label_te: "AP SSC 2027" },
      ]);
    stub.routes["GET /bff/api/v1/dq/readiness/ap_ssc_2027"] = () =>
      Response.json({
        last_run: null,
        profile: { key: "ap_ssc_2027" },
        sections: [],
        totals: { ready: 23, students: 40, blocked: 17, needs_parent: 0, needs_school: 17 },
      });
    renderWithIntl(<HomeScreen />);
    const kpis = await screen.findByRole("region", { name: sm.home.kpi.label });
    await waitFor(() =>
      expect(within(kpis).getByRole("group", { name: sm.home.kpi.readiness })).toHaveTextContent(
        "58%",
      ),
    );
  });

  it("FR-DDA-314: home never says 100% ready while one of 200 students still is not", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json({ ...me(["dq.findings.read"]), roles: ["principal"] });
    stub.routes["GET /bff/api/v1/dq/profiles"] = () =>
      Response.json([
        { key: "ap_ssc_2027", readiness: true, label_en: "AP SSC 2027", label_te: "AP SSC 2027" },
      ]);
    stub.routes["GET /bff/api/v1/dq/readiness/ap_ssc_2027"] = () =>
      Response.json({
        last_run: null,
        profile: { key: "ap_ssc_2027" },
        sections: [],
        totals: { ready: 199, students: 200, blocked: 1, needs_parent: 0, needs_school: 1 },
      });
    renderWithIntl(<HomeScreen />);
    const kpis = await screen.findByRole("region", { name: sm.home.kpi.label });
    await waitFor(() =>
      expect(within(kpis).getByRole("group", { name: sm.home.kpi.readiness })).toHaveTextContent(
        "99%",
      ),
    );
  });

  it("more pending requests than one page reads as '200+', and a failed load shows '—'", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["dq.findings.read", "student.identity_change.request"]));
    stub.routes["GET /bff/api/v1/dq/summary"] = () => problem(500, "internal_error");
    stub.routes["GET /bff/api/v1/change-requests"] = () =>
      Response.json({ data: Array.from({ length: 200 }, () => ({})), next_cursor: "next" });
    renderWithIntl(<HomeScreen />);
    const kpis = await screen.findByRole("region", { name: sm.home.kpi.label });
    await waitFor(() =>
      expect(within(kpis).getByRole("group", { name: sm.home.changesWaiting })).toHaveTextContent(
        "200+",
      ),
    );
    await waitFor(() =>
      expect(within(kpis).getByRole("group", { name: sm.home.kpi.blockers })).toHaveTextContent(
        "—",
      ),
    );
  });
});

describe("Plan and billing (FR-PLT-030)", () => {
  it("shows the plan, usage against limits and invoices", async () => {
    stub.routes["GET /bff/api/v1/tenant/billing"] = () =>
      Response.json({
        available: true,
        plan_code: "standard",
        plan_name: "Standard",
        tier: "shared",
        billing_period: "monthly",
        status: "past_due",
        current_period_start: "2026-09-01",
        current_period_end: "2026-09-30",
        trial_ends_at: null,
        past_due_since: "2026-09-16",
        grace_ends_on: "2026-09-30",
        cancel_at_period_end: false,
        usage_date: "2026-09-25",
        usage: [
          { metric: "students", used: "1210", limit: "1500", percent: 80 },
          { metric: "storage_gb", used: "3.25", limit: null, percent: null },
          { metric: "ai_budget_inr", used: "812.50", limit: "1000", percent: 81 },
        ],
        amount_due_inr: "5898.82",
      });
    stub.routes["GET /bff/api/v1/tenant/billing/invoices"] = () =>
      page([
        {
          invoice_id: "0192f3a4-0000-7000-8000-00000000c001",
          invoice_number: "SOS/2026-27/000123",
          period_start: "2026-09-01",
          period_end: "2026-09-30",
          issue_date: "2026-09-01",
          due_date: "2026-09-15",
          total_inr: "5898.82",
          amount_due_inr: "5898.82",
          status: "issued",
        },
      ]);
    renderWithIntl(<BillingScreen />);
    expect(await screen.findByText("Standard")).toBeInTheDocument();
    // The API lists the last 24 invoices (no paging): the card says so (WEB-05).
    expect(screen.getByText(sm.billing.invoicesNote)).toBeInTheDocument();
    expect(screen.getByText(sm.billing.pastDueTitle)).toBeInTheDocument();
    expect(screen.getByText("1,210 of 1,500", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText("3.25 GB (no limit)")).toBeInTheDocument();
    expect(screen.getByText("₹812.50 of ₹1,000.00", { selector: "span" })).toBeInTheDocument();
    expect(screen.getAllByRole("meter")).toHaveLength(2);
    expect(await screen.findByText("SOS/2026-27/000123")).toBeInTheDocument();
  });

  it.each([
    ["shared", sm.billing.pastDueBody],
    ["dedicated", sm.billing.pastDueBodyDedicated],
  ])(
    "FR-DDA-152, FR-DDA-153: ends each period on its last billed day and calls no amount overdue (%s)",
    async (tier, body) => {
      stub.routes["GET /bff/api/v1/tenant/billing"] = () =>
        Response.json({
          available: true,
          plan_name: "Standard",
          tier,
          status: "past_due",
          current_period_start: "2026-10-01",
          current_period_end: "2026-11-01",
          grace_ends_on: "2026-10-20",
          usage: [],
          // One overdue invoice and one not yet due.
          amount_due_inr: "11800.00",
        });
      stub.routes["GET /bff/api/v1/tenant/billing/invoices"] = () =>
        page([
          {
            invoice_id: "0192f3a4-0000-7000-8000-00000000c002",
            invoice_number: "SOS/26-27/000124",
            period_start: "2026-09-01",
            period_end: "2026-10-01",
            issue_date: "2026-09-01",
            due_date: "2026-09-15",
            total_inr: "5900.00",
            amount_due_inr: "5900.00",
            status: "issued",
          },
        ]);
      renderWithIntl(<BillingScreen />);
      expect(await screen.findByText("01/09/2026 – 30/09/2026")).toBeInTheDocument();
      expect(screen.getByText("01/10/2026 – 31/10/2026")).toBeInTheDocument();
      const banner = screen.getByText(sm.billing.pastDueTitle).parentElement!;
      expect(banner).toHaveTextContent(body!.replace("{date}", "20/10/2026"));
      expect(banner).not.toHaveTextContent("11,800");
    },
  );

  it("FR-DDA-157: shows no AI cost meter while the cost is not measured", async () => {
    stub.routes["GET /bff/api/v1/tenant/billing"] = () =>
      Response.json({
        available: true,
        plan_name: "Shared",
        tier: "shared",
        status: "active",
        usage: [
          { metric: "students", used: "640", limit: null, percent: null },
          { metric: "ai_budget_inr", used: "0", limit: null, percent: null },
        ],
      });
    stub.routes["GET /bff/api/v1/tenant/billing/invoices"] = () => page([]);
    renderWithIntl(<BillingScreen />);
    expect(await screen.findByText("640 (no limit)")).toBeInTheDocument();
    expect(screen.queryByText(sm.billing.usage.ai_budget_inr)).toBeNull();
  });

  it("never shows AI tokens to the school; the AI answers card replaces them (ADR-0038)", async () => {
    stub.routes["GET /bff/api/v1/tenant/billing"] = () =>
      Response.json({
        available: true,
        plan_code: "standard",
        plan_name: "Standard",
        tier: "shared",
        billing_period: "monthly",
        status: "active",
        current_period_start: "2026-09-01",
        current_period_end: "2026-09-30",
        trial_ends_at: null,
        past_due_since: null,
        grace_ends_on: null,
        cancel_at_period_end: false,
        usage_date: "2026-09-25",
        usage: [
          { metric: "students", used: "1210", limit: "1500", percent: 80 },
          { metric: "ai_tokens_month", used: "420000", limit: "1000000", percent: 42 },
        ],
        amount_due_inr: "0.00",
      });
    stub.routes["GET /bff/api/v1/tenant/billing/invoices"] = () => page([]);
    renderWithIntl(<BillingScreen />);
    expect(await screen.findByText("1,210 of 1,500", { selector: "span" })).toBeInTheDocument();
    expect(screen.queryByText(/AI tokens/)).toBeNull();
    expect(screen.queryByText(/420,000/)).toBeNull();
    expect(screen.getAllByRole("meter")).toHaveLength(1);
  });

  it("dedicated host: shows the control plane's summary with the next invoice (ADR-0058)", async () => {
    stub.routes["GET /bff/api/v1/tenant/billing"] = () =>
      Response.json({
        available: true,
        plan_code: "dedicated",
        plan_name: "Dedicated",
        tier: "dedicated",
        billing_period: "monthly",
        status: "active",
        current_period_start: "2026-11-01",
        current_period_end: "2026-12-01",
        trial_ends_at: null,
        past_due_since: null,
        grace_ends_on: null,
        cancel_at_period_end: false,
        usage_date: null,
        usage: [],
        amount_due_inr: "0.00",
        ai_bundle: null,
        next_invoice_on: "2026-12-01",
        next_invoice_amount_inr: "29500.00",
        summary_as_of: "2026-11-08T04:35:01Z",
      });
    stub.routes["GET /bff/api/v1/tenant/billing/invoices"] = () => page([]);
    renderWithIntl(<BillingScreen />);
    expect(await screen.findByText(sm.billing.nextInvoice)).toBeInTheDocument();
    expect(screen.getByText("₹29,500.00 on 01/12/2026")).toBeInTheDocument();
    expect(screen.getByText(/Plan details from SchoolOS, as of 08\/11\/2026/)).toBeInTheDocument();
  });

  describe("AI answers card (ADR-0038)", () => {
    const base = {
      available: true,
      plan_code: "shared",
      plan_name: "Shared",
      tier: "shared",
      billing_period: "monthly",
      status: "active",
      current_period_start: "2026-10-01",
      current_period_end: "2026-10-31",
      trial_ends_at: null,
      past_due_since: null,
      grace_ends_on: null,
      cancel_at_period_end: false,
      usage_date: null,
      usage: [],
      amount_due_inr: "0.00",
    };
    const bundle = {
      code: "ai-standard",
      name: "Standard",
      included_answers: 1000,
      price_inr: "1499.00",
      overage_rate_inr: "1.50",
      counts_from: "2026-10-01",
      month_start: "2026-10-01",
      answers_used: 412,
      answers_counted_to: "2026-10-03",
    };
    const ai = sm.billing.ai;

    function serve(body: unknown) {
      stub.routes["GET /bff/api/v1/tenant/billing"] = () => Response.json(body);
      stub.routes["GET /bff/api/v1/tenant/billing/invoices"] = () => page([]);
    }

    it("shows the bundle, included answers, this month's meter and the prices", async () => {
      serve({ ...base, ai_bundle: bundle });
      renderWithIntl(<BillingScreen />);
      const card = (await screen.findByRole("heading", { name: ai.title })).closest("section");
      expect(card).not.toBeNull();
      const scope = within(card as HTMLElement);
      expect(scope.getByText("Standard bundle")).toBeInTheDocument();
      expect(scope.getByText("1,000 a month")).toBeInTheDocument();
      expect(scope.getByText("₹1,499.00 a month plus GST")).toBeInTheDocument();
      expect(scope.getByText("₹1.50 plus GST")).toBeInTheDocument();
      const meter = scope.getByRole("meter", { name: ai.thisMonth });
      expect(meter).toHaveAttribute("value", "412");
      expect(meter).toHaveAttribute("max", "1000");
      expect(scope.getByText("412 of 1,000", { selector: "span" })).toBeInTheDocument();
      expect(scope.getByText(/^Counted up to/)).toBeInTheDocument();
      expect(scope.queryByText(ai.none)).toBeNull();
      // Within the quota: no extra-answers line.
      expect(scope.queryByText(/extra answers? so far this month/)).toBeNull();
    });

    it("above the quota: extra answers and the overage so far (docs/18 R4)", async () => {
      serve({
        ...base,
        ai_bundle: {
          ...bundle,
          answers_used: 1250,
          extra_answers: 250,
          overage_so_far_inr: "375.00",
        },
      });
      renderWithIntl(<BillingScreen />);
      const card = (await screen.findByRole("heading", { name: ai.title })).closest("section");
      expect(
        within(card as HTMLElement).getByText(
          "250 extra answers so far this month: ₹375.00 plus GST, billed on next month's invoice.",
        ),
      ).toBeInTheDocument();
    });

    it("FR-DDA-156: a school in trial is told trial answers are free, not when it will pay", async () => {
      serve({
        ...base,
        status: "trial",
        ai_bundle: { ...bundle, answers_used: null, answers_counted_to: null },
      });
      renderWithIntl(<BillingScreen />);
      const card = (await screen.findByRole("heading", { name: ai.title })).closest("section");
      const scope = within(card as HTMLElement);
      expect(scope.getByText(ai.trial)).toBeInTheDocument();
      expect(scope.queryByText(/Answers count against this bundle from 01/)).toBeNull();
      expect(scope.queryByText(ai.overageNote)).toBeNull();
    });

    it("quota alerts: 80% and all included answers used (ADR-0038 follow-up, Q16)", async () => {
      serve({ ...base, ai_bundle: { ...bundle, answers_used: 820, quota_alert: 80 } });
      const near = renderWithIntl(<BillingScreen />);
      let card = (await screen.findByRole("heading", { name: ai.title })).closest("section");
      expect(
        within(card as HTMLElement).getByText("80% of this month's answers used"),
      ).toBeInTheDocument();
      near.unmount();
      serve({
        ...base,
        ai_bundle: {
          ...bundle,
          answers_used: 1010,
          extra_answers: 10,
          overage_so_far_inr: "15.00",
          quota_alert: 100,
        },
      });
      renderWithIntl(<BillingScreen />);
      card = (await screen.findByRole("heading", { name: ai.title })).closest("section");
      const scope = within(card as HTMLElement);
      expect(
        scope.getByText("All included answers used; extra answers are ₹1.50 each"),
      ).toBeInTheDocument();
      expect(scope.queryByText("80% of this month's answers used")).toBeNull();
    });

    it("before the bundle counts: no meter, says when counting starts", async () => {
      serve({
        ...base,
        ai_bundle: {
          ...bundle,
          counts_from: "2026-11-01",
          answers_used: null,
          answers_counted_to: null,
        },
      });
      renderWithIntl(<BillingScreen />);
      const card = (await screen.findByRole("heading", { name: ai.title })).closest("section");
      const scope = within(card as HTMLElement);
      expect(scope.queryByRole("meter")).toBeNull();
      expect(scope.getByText(/^Answers count against this bundle from/)).toBeInTheDocument();
    });

    it("no bundle: plain text telling the school how to get one", async () => {
      serve({ ...base, ai_bundle: null });
      renderWithIntl(<BillingScreen />);
      expect(await screen.findByText(ai.none)).toBeInTheDocument();
      expect(ai.none).toBe("No AI answer bundle. Ask SchoolOS support to add one.");
      expect(screen.queryByRole("meter")).toBeNull();
    });

    it("dedicated hosts (no billing data): no AI answers card", async () => {
      serve({ available: false });
      renderWithIntl(<BillingScreen />);
      expect(await screen.findByText(sm.billing.planUnavailable)).toBeInTheDocument();
      expect(screen.queryByRole("heading", { name: ai.title })).toBeNull();
    });
  });

  it("dedicated hosts: says invoices come by email", async () => {
    stub.routes["GET /bff/api/v1/tenant/billing"] = () => Response.json({ available: false });
    stub.routes["GET /bff/api/v1/tenant/billing/invoices"] = () => page([]);
    renderWithIntl(<BillingScreen />, "te");
    expect(await screen.findByText(messages.te.school.billing.planUnavailable)).toBeInTheDocument();
  });

  it("explains a missing permission (403)", async () => {
    stub.routes["GET /bff/api/v1/tenant/billing"] = () => problem(403, "forbidden");
    stub.routes["GET /bff/api/v1/tenant/billing/invoices"] = () => problem(403, "forbidden");
    renderWithIntl(<BillingScreen />);
    expect((await screen.findAllByText(messages.en.errors.load.forbidden)).length).toBeGreaterThan(
      0,
    );
  });
});

describe("announcements banner (FR-PLT-026)", () => {
  const item = {
    id: "0192f3a4-0000-7000-8000-00000000a501",
    title_en: "Maintenance on Sunday",
    title_te: "ఆదివారం నిర్వహణ",
    body_en: "SchoolOS is unavailable from 06:00 to 07:00.",
    body_te: "06:00 నుండి 07:00 వరకు SchoolOS అందుబాటులో ఉండదు.",
    severity: "maintenance",
    starts_at: "2026-09-26T00:00:00Z",
    ends_at: "2026-09-27T01:30:00Z",
  };

  it("shows the Telugu text in Telugu and hides it for the session when dismissed", async () => {
    stub.routes["GET /bff/api/v1/announcements"] = () => Response.json([item]);
    const user = userEvent.setup();
    const { unmount } = renderWithIntl(<AnnouncementBanner />, "te");
    expect(await screen.findByText("ఆదివారం నిర్వహణ")).toBeInTheDocument();
    expect(screen.queryByText("Maintenance on Sunday")).toBeNull();
    await user.click(screen.getByRole("button", { name: /దాచండి/ }));
    expect(screen.queryByText("ఆదివారం నిర్వహణ")).toBeNull();
    unmount();

    renderWithIntl(<AnnouncementBanner />, "en");
    await waitFor(() =>
      expect(stub.callsTo("GET /bff/api/v1/announcements").length).toBeGreaterThan(0),
    );
    expect(screen.queryByText("Maintenance on Sunday")).toBeNull();
  });

  it("FR-UI-029: the most serious announcement comes first; each can be hidden by name", async () => {
    resetDismissedAnnouncements();
    stub.routes["GET /bff/api/v1/announcements"] = () =>
      Response.json([
        {
          ...item,
          id: "0192f3a4-0000-7000-8000-00000000a502",
          severity: "info",
          title_en: "New guide",
        },
        {
          ...item,
          id: "0192f3a4-0000-7000-8000-00000000a503",
          severity: "critical",
          title_en: "Exports are paused",
        },
      ]);
    renderWithIntl(<AnnouncementBanner />);
    await screen.findByText("Exports are paused");
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual([
      "Hide: Exports are paused",
      "Hide: New guide",
    ]);
  });

  it("stays silent when the API fails (banners never block work)", async () => {
    stub.routes["GET /bff/api/v1/announcements"] = () => problem(500, "internal_error");
    const { container } = renderWithIntl(<AnnouncementBanner />);
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/announcements")).toHaveLength(1));
    expect(container).toBeEmptyDOMElement();
  });
});

describe("support (FR-PLT-027)", () => {
  it("pages through more than 100 of the school's tickets (WEB-05)", async () => {
    const ticket = (id: string, subject: string) => ({
      id,
      number: subject,
      subject,
      category: "import",
      priority: "p3",
      status: "open",
      created_at: "2026-10-01T05:00:00Z",
      updated_at: "2026-10-01T05:00:00Z",
    });
    stub.routes["GET /bff/api/v1/support/tickets"] = (_request, url) =>
      url.searchParams.get("cursor") === "tickets-2"
        ? page([ticket("0192f3a4-0000-7000-8000-00000000f2a2", "SUP-000002")])
        : Response.json({
            data: [ticket("0192f3a4-0000-7000-8000-00000000f2a1", "SUP-000001")],
            next_cursor: "tickets-2",
          });
    const user = userEvent.setup();
    renderWithIntl(<SupportScreen />);
    expect((await screen.findAllByText(/SUP-000001/)).length).toBeGreaterThan(0);
    const pager = screen.getByRole("navigation", { name: sm.support.pagesLabel });
    await user.click(within(pager).getByRole("button", { name: /Next/ }));
    expect((await screen.findAllByText(/SUP-000002/)).length).toBeGreaterThan(0);
    expect(
      stub.callsTo("GET /bff/api/v1/support/tickets").at(-1)?.url.searchParams.get("cursor"),
    ).toBe("tickets-2");
    // WA-03 (axe landmark-unique): no two landmarks share a role and a name.
    expect(await duplicateLandmarks()).toEqual([]);
  });

  it("opens a ticket with an Idempotency-Key, with the student-data warning visible", async () => {
    stub.routes["GET /bff/api/v1/support/tickets"] = () => page([]);
    stub.routes["POST /bff/api/v1/support/tickets"] = () =>
      Response.json(
        { id: "0192f3a4-0000-7000-8000-00000000f201", number: "SUP-000042" },
        { status: 201 },
      );
    const user = userEvent.setup();
    renderWithIntl(<SupportScreen />);
    expect(screen.getByText(messages.en.support.piiWarningTitle)).toBeVisible();
    await user.click(screen.getByRole("button", { name: sm.support.send }));
    expect(screen.getByLabelText(sm.support.subject)).toHaveAttribute("aria-invalid", "true");
    await user.type(screen.getByLabelText(sm.support.subject), "Import stuck");
    await user.selectOptions(screen.getByLabelText(sm.support.category), "import");
    await user.type(screen.getByLabelText(sm.support.message), "Batch 3 does not finish.");
    await user.click(screen.getByRole("button", { name: sm.support.send }));
    expect(await screen.findByText("Ticket SUP-000042 is open")).toBeInTheDocument();
    const [call] = stub.callsTo("POST /bff/api/v1/support/tickets");
    expect(call?.headers.get("x-csrf-token")).toBe(CSRF);
    expect(call?.headers.get("idempotency-key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      subject: "Import stuck",
      category: "import",
      priority: "p3",
      body: "Batch 3 does not finish.",
    });
    expect(screen.getByLabelText(sm.support.subject)).toHaveValue("");
  });

  it("names the list after what the caller may read (R-17: own tickets, or every ticket with support.manage)", async () => {
    stub.routes["GET /bff/api/v1/support/tickets"] = () => page([]);
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["support.ticket.create"]));
    const { unmount } = renderWithIntl(<SupportScreen />);
    expect(
      await screen.findByRole("heading", { name: sm.support.listTitleOwn }),
    ).toBeInTheDocument();
    expect(screen.getByText(sm.support.ownOnlyNote)).toBeInTheDocument();
    unmount();

    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["support.ticket.create", "support.manage"]));
    renderWithIntl(<SupportScreen />);
    expect(await screen.findByRole("heading", { name: sm.support.listTitle })).toBeInTheDocument();
    expect(screen.queryByText(sm.support.ownOnlyNote)).not.toBeInTheDocument();
  });

  it("shows the thread and posts a reply", async () => {
    const id = "0192f3a4-0000-7000-8000-00000000f201";
    const ticket = {
      id,
      tenant_id: T,
      number: "SUP-000042",
      ticket_no: 42,
      subject: "Import stuck",
      category: "import",
      channel: "portal",
      priority: "p3",
      status: "waiting_on_school",
      assigned_to: null,
      personal_data_flagged: false,
      first_response_due_at: "2026-09-26T08:30:00Z",
      resolution_due_at: "2026-09-28T08:30:00Z",
      first_responded_at: "2026-09-26T05:00:00Z",
      resolved_at: null,
      closed_at: null,
      created_at: "2026-09-26T04:30:00Z",
      updated_at: "2026-09-26T05:00:00Z",
      version: 2,
      messages: [
        {
          id: "0192f3a4-0000-7000-8000-00000000f302",
          author_type: "operator",
          author_id: null,
          body: "Which batch number?",
          internal_note: false,
          created_at: "2026-09-26T05:00:00Z",
        },
      ],
    };
    stub.routes[`GET /bff/api/v1/support/tickets/${id}`] = () => Response.json(ticket);
    stub.routes[`POST /bff/api/v1/support/tickets/${id}/messages`] = () => Response.json(ticket);
    const user = userEvent.setup();
    renderWithIntl(<SupportTicketScreen ticketId={id} />);
    expect(await screen.findByText("Which batch number?")).toBeInTheDocument();
    expect(screen.getByText(messages.en.support.authorOperator)).toBeInTheDocument();
    await user.type(screen.getByLabelText(sm.support.reply), "Batch 3.");
    await user.click(screen.getByRole("button", { name: sm.support.send }));
    await waitFor(() =>
      expect(
        JSON.parse(
          stub.callsTo(`POST /bff/api/v1/support/tickets/${id}/messages`)[0]?.body ?? "{}",
        ),
      ).toEqual({
        body: "Batch 3.",
      }),
    );
    // FR-UX-AUD-012: a retry after a lost answer must be one reply.
    expect(
      stub
        .callsTo(`POST /bff/api/v1/support/tickets/${id}/messages`)[0]
        ?.headers.get("Idempotency-Key"),
    ).toBeTruthy();
    expect(screen.queryByText(sm.support.resolvedNote)).toBeNull();
    // FR-PLT-144: a solved ticket says it closes by itself, and that a reply opens it again.
    const solved = { ...ticket, status: "resolved", resolved_at: "2026-09-27T05:00:00Z" };
    stub.routes[`GET /bff/api/v1/support/tickets/${id}`] = () => Response.json(solved);
    cleanup();
    renderWithIntl(<SupportTicketScreen ticketId={id} />);
    expect(await screen.findByText(sm.support.resolvedNote)).toBeInTheDocument();
    expect(screen.getByLabelText(sm.support.reply)).toBeInTheDocument();
  });

  it("FR-DDA-373: the refusal of a ticket there has its own words, not the general ones", () => {
    expect(KNOWN_API_CODES).toContain("support_by_phone");
  });

  it("FR-DDA-373: on a school's own server it says to phone or e-mail, with no ticket form", async () => {
    stub.routes["GET /bff/api/v1/support/tickets"] = () => page([]);
    renderWithIntl(<SupportScreen byPhone />);
    expect(screen.getByText(sm.support.byPhoneTitle)).toBeInTheDocument();
    expect(await screen.findByText(sm.support.byPhoneEmptyBody)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: sm.support.send })).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByText(sm.support.description)).toBeNull();
  });

  it("another school's ticket answers 404: 'not found'", async () => {
    const id = "0192f3a4-0000-7000-8000-00000000f299";
    renderWithIntl(<SupportTicketScreen ticketId={id} />, "te");
    expect(await screen.findByText(messages.te.errors.load.not_found)).toBeInTheDocument();
  });
});

describe("school picker (FR-IAM-013)", () => {
  const schools = [
    { tenant_id: T, name: "Sri Saraswati High School", code: "sshs", status: "active" },
    {
      tenant_id: "0192f3a4-0000-7000-8000-000000000002",
      name: "Vidya Nilayam",
      code: "vn",
      status: "suspended",
    },
  ];

  it("chooses a school with CSRF, then continues to next (keyboard only)", async () => {
    stub.routes["POST /bff/auth/active-tenant"] = () => Response.json({ authenticated: true });
    const navigate = vi.fn();
    const user = userEvent.setup();
    renderWithIntl(
      <ChooseSchoolView schools={schools} next="/settings/users" navigate={navigate} />,
    );
    const list = screen.getByRole("list", { name: messages.en.chooseSchool.listLabel });
    const [open, suspended] = within(list).getAllByRole("button");
    expect(suspended).toBeDisabled();
    expect(within(list).getByText(messages.en.chooseSchool.suspendedHint)).toBeVisible();
    await user.tab();
    expect(open).toHaveFocus();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/settings/users"));
    const [call] = stub.callsTo("POST /bff/auth/active-tenant");
    expect(call?.headers.get("x-csrf-token")).toBe(CSRF);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ tenant_id: T });
  });

  it("explains when the school cannot be opened", async () => {
    stub.routes["POST /bff/auth/active-tenant"] = () => problem(403, "tenant_not_available");
    const navigate = vi.fn();
    const user = userEvent.setup();
    renderWithIntl(<ChooseSchoolView schools={schools} next="/" navigate={navigate} />, "te");
    await user.click(within(screen.getByRole("list")).getAllByRole("button")[0] as HTMLElement);
    expect(await screen.findByText(messages.te.chooseSchool.errorNotAvailable)).toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
  });

  it("XB-05 (FR-IAM-004): a session that has ended goes to sign-in, not 'can't open this school'", async () => {
    stub.routes["POST /bff/auth/active-tenant"] = () => problem(401, "unauthenticated");
    const navigate = vi.fn();
    const user = userEvent.setup();
    renderWithIntl(<ChooseSchoolView schools={schools} next="/" navigate={navigate} />);
    await user.click(within(screen.getByRole("list")).getAllByRole("button")[0] as HTMLElement);
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith(expect.stringMatching(/^\/bff\/auth\/login\?next=/)),
    );
    expect(screen.queryByText(messages.en.chooseSchool.errorNotAvailable)).not.toBeInTheDocument();
  });

  it("'no access yet': accepts a re-sent invitation, then goes to the picker", async () => {
    stub.routes["POST /bff/api/v1/me/accept-invitations"] = () => Response.json({ accepted: [T] });
    stub.routes["GET /bff/api/v1/me/schools"] = () => Response.json({ data: [schools[0]] });
    const navigate = vi.fn();
    const user = userEvent.setup();
    renderWithIntl(<CheckInvitationsButton navigate={navigate} />);
    await user.click(screen.getByRole("button", { name: messages.en.noAccess.checkAgain }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/choose-school"));
    expect(
      stub.callsTo("POST /bff/api/v1/me/accept-invitations")[0]?.headers.get("x-csrf-token"),
    ).toBe(CSRF);
  });

  it("invitations to an existing account: accept goes to the picker, decline removes it (DL-09)", async () => {
    const A = "0192f3a4-0000-7000-8000-00000000c001";
    const B = "0192f3a4-0000-7000-8000-00000000c002";
    stub.routes["GET /bff/api/v1/me/invitations"] = () =>
      Response.json({
        data: [
          {
            membership_id: A,
            tenant_id: T,
            school_name: "Synthetic Hill School",
            roles: ["teacher"],
            invited_at: "2026-10-01T04:30:00Z",
            expires_at: "2026-10-31T04:30:00Z",
          },
          {
            membership_id: B,
            tenant_id: T,
            school_name: "Synthetic Lake School",
            roles: ["teacher"],
            invited_at: "2026-10-01T04:30:00Z",
            expires_at: "2026-10-31T04:30:00Z",
          },
        ],
      });
    stub.routes[`POST /bff/api/v1/me/invitations/${B}/decline`] = () =>
      Response.json({ tenant_id: T, membership_id: B, status: "removed" });
    stub.routes[`POST /bff/api/v1/me/invitations/${A}/accept`] = () =>
      Response.json({ tenant_id: T, membership_id: A, status: "active" });
    const navigate = vi.fn();
    const user = userEvent.setup();
    renderWithIntl(<PendingInvitations navigate={navigate} />);
    await user.click(
      await screen.findByRole("button", {
        name: "Decline the invitation from Synthetic Lake School",
      }),
    );
    await waitFor(() => expect(screen.queryByText("Synthetic Lake School")).toBeNull());
    expect(navigate).not.toHaveBeenCalled();
    await user.click(
      screen.getByRole("button", { name: "Accept the invitation from Synthetic Hill School" }),
    );
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/choose-school"));
    expect(
      stub.callsTo(`POST /bff/api/v1/me/invitations/${A}/accept`)[0]?.headers.get("x-csrf-token"),
    ).toBe(CSRF);
  });

  it("no open invitations: nothing is shown (DL-09)", async () => {
    stub.routes["GET /bff/api/v1/me/invitations"] = () => Response.json({ data: [] });
    const { container } = renderWithIntl(<PendingInvitations navigate={vi.fn()} />);
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me/invitations")).toHaveLength(1));
    expect(container).toBeEmptyDOMElement();
  });

  it("'no access yet': still nothing", async () => {
    stub.routes["POST /bff/api/v1/me/accept-invitations"] = () => Response.json({ accepted: [] });
    stub.routes["GET /bff/api/v1/me/schools"] = () => Response.json({ data: [] });
    const user = userEvent.setup();
    renderWithIntl(<CheckInvitationsButton navigate={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: messages.en.noAccess.checkAgain }));
    expect(await screen.findByText(messages.en.noAccess.stillNone)).toBeInTheDocument();
  });
});

describe("home and support (web audit A2, FR-UX-AUD-010..FR-UX-AUD-012)", () => {
  it("a subject teacher's home offers the marks of their subjects", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json({ ...me(["marks.subject.record", "marks.subject.read"]), roles: ["teacher"] });
    renderWithIntl(<HomeScreen />);
    expect(await screen.findByRole("link", { name: /Enter marks/ })).toHaveAttribute(
      "href",
      "/marks",
    );
  });
});

describe("home counts (web audit A2, FR-UX-AUD-011)", () => {
  it("are read again each time the page opens, whatever the cache holds", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json({
        ...me(["student.identity_change.approve", "student.identity_change.request"]),
        roles: ["principal"],
      });
    stub.routes["GET /bff/api/v1/change-requests"] = () => page([]);
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000 } } });
    client.setQueryData(["staff", "home", "pending-changes"], { count: 1, more: false });
    renderWithIntl(<HomeScreen />, { queryClient: client });
    await waitFor(() =>
      expect(stub.callsTo("GET /bff/api/v1/change-requests").length).toBeGreaterThan(0),
    );
  });
});

describe("audit filters the API would refuse (web audit A2, FR-UX-AUD-026)", () => {
  it("says what to type and asks nothing", async () => {
    renderWithIntl(<AuditScreen filters={{ action: "login", actor: "Synthetic Clerk" }} />);
    expect(await screen.findByText(sm.audit.filterProblemTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/audit/events")).toHaveLength(0);
  });
});

describe("the audit filters follow the address (web audit A2, FR-UX-AUD-025)", () => {
  it("Back, a chip or a person's link leaves no old filter in the form", async () => {
    stub.routes["GET /bff/api/v1/audit/events"] = () => page([]);
    function Page() {
      const [action, setAction] = useState<string | undefined>("auth.login");
      return (
        <>
          <button type="button" onClick={() => setAction(undefined)}>
            Address without the filter
          </button>
          <AuditScreen filters={action ? { action } : {}} />
        </>
      );
    }
    renderWithIntl(<Page />);
    expect(await screen.findByLabelText(sm.audit.filterAction)).toHaveValue("auth.login");
    await userEvent.click(screen.getByRole("button", { name: "Address without the filter" }));
    await waitFor(() => expect(screen.getByLabelText(sm.audit.filterAction)).toHaveValue(""));
  });
});
