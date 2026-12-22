import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { messages, renderWithIntl } from "@/test/render";
import routeMap from "@/components/shell/route-permissions.json";
import { AuditView } from "./AuditView";
import {
  COMMON_ACTIONS,
  RECORD_PATHS,
  actionKey,
  formatSummary,
  plainAction,
  plainRecord,
  recordHref,
} from "./audit-words";

const ID = "0192f3a4-0000-7000-8000-0000000000d1";

describe("the audit log in words (FR-FIT-112)", () => {
  it("has a text for every everyday action", () => {
    const texts = messages.en.school.audit.actions as Record<string, string>;
    expect(Object.keys(texts).sort()).toEqual(COMMON_ACTIONS.map(actionKey).sort());
  });

  it("turns every other code into plain words", () => {
    expect(plainAction("compliance.policy.reviewed")).toBe("Compliance policy reviewed");
    expect(plainAction("kb.memory.deleted")).toBe("Ask memory deleted");
    expect(plainRecord("fee_receipt")).toBe("Fee receipt");
    expect(plainRecord("kb_memory")).toBe("Ask memory");
    expect(plainRecord("dq_run")).toBe("Record check run");
  });

  it("writes the details without codes, empty values and long ids", () => {
    expect(
      formatSummary({
        valid_until: "2027-03-31",
        document_id: ID,
        renews_id: null,
        manual: true,
        fields: ["notes", "owner_membership_id"],
      }),
    ).toBe(
      "Valid until: 2027-03-31; Document id: 0192f3a4; Manual: yes; Fields: notes, owner membership id",
    );
  });

  it("says a detail inside a detail and the action of a run in words (FR-SHW-012)", () => {
    expect(formatSummary({ rows: 3651, filters: { to: null, action: null, actor_id: null } })).toBe(
      "Rows: 3651",
    );
    expect(
      formatSummary({ format: "csv", filters: { action: "dq.run.completed", to: null } }),
    ).toBe("Format: csv; Filters: (Action: Record check run completed)");
    expect(formatSummary({ warnings: 0, event_type: "change_request.approved" })).toBe(
      "Warnings: 0; Event type: Change request approved",
    );
    // A name with a dot is not an action.
    expect(formatSummary({ file: "register.pdf" })).toBe("File: register.pdf");
  });

  it("does not link a record the person cannot open (FR-SHW-012)", () => {
    expect(recordHref("change_request", ID, ["audit.read"])).toBeNull();
    expect(recordHref("change_request", ID, ["student.identity_change.approve"])).toBe(
      `/change-requests/${ID}`,
    );
    const reads: Record<string, string> = {
      certificate: "certificates/{certificate_id}",
      change_request: "change-requests/{change_request_id}",
      document: "documents/{document_id}",
      export: "exports/{export_id}",
      fee_receipt: "fees/receipts/{receipt_id}",
      import_batch: "imports/{import_id}",
      parent_notice: "notices/{notice_id}",
      student: "students/{student_id}",
    };
    const routes = routeMap.routes as Record<string, { any_of: string[] }>;
    expect(Object.fromEntries(Object.entries(RECORD_PATHS).map(([k, v]) => [k, v.anyOf]))).toEqual(
      Object.fromEntries(
        Object.entries(reads).map(([k, path]) => [k, routes[`GET /api/v1/${path}`]?.any_of]),
      ),
    );
  });

  it("links a record that has a screen", () => {
    expect(recordHref("student", ID)).toBe(`/students/${ID}`);
    expect(recordHref("membership", ID)).toBeNull();
    renderWithIntl(
      <AuditView
        events={{
          status: "ready",
          data: [
            {
              id: "0192f3a4-0000-7000-8000-0000000000e1",
              seq: 1,
              occurred_at: "2026-11-09T05:30:00Z",
              actor_type: "user",
              actor_id: ID,
              actor_name: "Synthetica Clerk",
              action: "fee.receipt.issued",
              resource_type: "fee_receipt",
              resource_id: ID,
              summary: {},
              request_id: null,
            },
          ],
        }}
        filters={{ action: "dq.run.completed", actor: ID }}
      />,
    );
    expect(screen.getByRole("link", { name: "Fee receipt" })).toHaveAttribute(
      "href",
      `/fees/receipts/${ID}`,
    );
    expect(screen.queryByText("fee.receipt.issued")).toBeNull();
    // The chip of the person filter says who, not the ID (FR-SHW-012).
    expect(screen.getByRole("button", { name: /Synthetica Clerk/ })).toBeInTheDocument();
    // A filter from a link that is not in the everyday list stays chosen.
    expect(screen.getByRole("combobox", { name: "Action" })).toHaveValue("dq.run.completed");
  });
});
