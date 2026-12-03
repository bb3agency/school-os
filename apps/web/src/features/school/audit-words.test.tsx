import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { messages, renderWithIntl } from "@/test/render";
import { AuditView } from "./AuditView";
import {
  COMMON_ACTIONS,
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
        filters={{ action: "dq.run.completed" }}
      />,
    );
    expect(screen.getByRole("link", { name: "Fee receipt" })).toHaveAttribute(
      "href",
      `/fees/receipts/${ID}`,
    );
    expect(screen.queryByText("fee.receipt.issued")).toBeNull();
    // A filter from a link that is not in the everyday list stays chosen.
    expect(screen.getByRole("combobox", { name: "Action" })).toHaveValue("dq.run.completed");
  });
});
