import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { me } from "@/test/school-fixtures";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { AutopayScreen } from "./AutopayScreen";
import type { AutopayMandate } from "./autopay";

/** FR-DDA-353: the mandate list is paged; what does not fit on a page can still be reached. */

const mandate = (n: number, student: string): AutopayMandate => ({
  id: `01930000-0000-7000-8000-00000000000${n}`,
  account_id: "01930000-0000-7000-8000-000000000002",
  student_id: "01930000-0000-7000-8000-000000000003",
  student_name: student,
  class_section: "IX-A",
  admission_no: `SYN-000${n}`,
  mandate_code: `CODE${n}`,
  status: "active",
  max_amount: "15000.00",
  pause_source: null,
  cancel_source: null,
  cancel_reason: null,
  failure_code: null,
  created_at: "2026-11-15T06:00:00Z",
  activated_at: "2026-11-15T06:10:00Z",
  paused_at: null,
  cancelled_at: null,
  next_debit: null,
  failed_debits: 0,
  paid_debits: 0,
  last_failure_code: null,
  version: 1,
});

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

describe("Autopay mandates", () => {
  it("FR-DDA-353: the mandates past the first page can be opened", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["finance.read"], { roles: ["accountant"] }));
    stub.routes["GET /bff/api/v1/fees/autopay/settings"] = () =>
      Response.json({
        enabled: true,
        payments_connected: true,
        limit: "15000.00",
        min_notice_hours: 24,
        notify_days_before_due: 3,
        max_attempts: 3,
        plans: [],
        version: 1,
      });
    stub.routes["GET /bff/api/v1/fees/autopay/mandates"] = (_request, url) =>
      url.searchParams.get("cursor") === "page-2"
        ? Response.json({ items: [mandate(2, "Synthetica Second")], next_cursor: null })
        : Response.json({ items: [mandate(1, "Synthetica First")], next_cursor: "page-2" });
    renderWithIntl(<AutopayScreen />);
    expect((await screen.findAllByText("Synthetica First"))[0]).toBeInTheDocument();
    const pager = screen.getByRole("navigation", { name: "Autopay mandates pages" });
    await userEvent.click(within(pager).getByRole("button", { name: /Next/ }));
    expect((await screen.findAllByText("Synthetica Second"))[0]).toBeInTheDocument();
  });
});
