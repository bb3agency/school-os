import { describe, expect, it } from "vitest";
import { officeActions, STATUS_PILL, type AutopayMandate } from "./autopay";

/** ADR-0064 (FR-FEE-192): which office actions a mandate offers. */

function mandate(partial: Partial<AutopayMandate>): AutopayMandate {
  return {
    id: "01930000-0000-7000-8000-000000000001",
    account_id: "01930000-0000-7000-8000-000000000002",
    student_id: "01930000-0000-7000-8000-000000000003",
    student_name: "Venkata Naga Sai Lakshmi Prasanna Kumari Bhimavarapu",
    class_section: "IX-A",
    admission_no: "SYN-0042",
    mandate_code: "ABCD1234",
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
    version: 2,
    ...partial,
  };
}

describe("officeActions", () => {
  it("an active mandate can be paused or stopped", () => {
    expect(officeActions(mandate({}))).toEqual({ pause: true, resume: false, cancel: true });
  });

  it("only the school's own pause can be resumed by the office", () => {
    expect(officeActions(mandate({ status: "paused", pause_source: "school" })).resume).toBe(true);
    expect(officeActions(mandate({ status: "paused", pause_source: "payer" })).resume).toBe(false);
  });

  it("a stopped, rejected or unused mandate offers nothing", () => {
    for (const status of ["cancelled", "rejected", "expired"] as const) {
      expect(officeActions(mandate({ status }))).toEqual({
        pause: false,
        resume: false,
        cancel: false,
      });
    }
  });

  it("every status has a pill", () => {
    expect(Object.keys(STATUS_PILL).sort()).toEqual(
      ["active", "cancelled", "created", "expired", "paused", "rejected"].sort(),
    );
  });
});
