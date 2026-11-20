import type { SupportTicket } from "@schoolos/api-client";
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderWithIntl } from "@/test/render";
import { TicketThread } from "./TicketThread";

/** Worst case (F13, FR-UX-NAV-007): one unbroken 600-character URL in a message. */
const LONG_URL = `https://example.test/import/${"a1b2c3d4".repeat(72)}?batch=${"9".repeat(40)}`;

function ticket(body: string, internalNote = false): SupportTicket {
  return {
    id: "0192f3a4-0000-7000-8000-00000000f201",
    tenant_id: "0192f3a4-0000-7000-8000-00000000a001",
    number: "SUP-000042",
    ticket_no: 42,
    subject: "Import stuck",
    category: "import",
    channel: "portal",
    priority: "p3",
    status: "open",
    assigned_to: null,
    personal_data_flagged: false,
    first_response_due_at: "2026-09-26T08:30:00Z",
    resolution_due_at: "2026-09-28T08:30:00Z",
    first_responded_at: null,
    resolved_at: null,
    closed_at: null,
    created_at: "2026-09-26T04:30:00Z",
    updated_at: "2026-09-26T05:00:00Z",
    version: 1,
    messages: [
      {
        id: "0192f3a4-0000-7000-8000-00000000f302",
        author_type: "school",
        author_id: null,
        body,
        internal_note: internalNote,
        created_at: "2026-09-26T05:00:00Z",
      },
    ],
  } as SupportTicket;
}

describe("TicketThread worst-case text (FR-UX-NAV-007)", () => {
  it.each([
    ["operator view", false],
    ["school view", true],
  ])(
    "a long unbroken URL wraps inside its bubble instead of widening the page (%s)",
    (_, schoolSide) => {
      renderWithIntl(<TicketThread ticket={ticket(LONG_URL)} schoolSide={schoolSide} />);
      const body = screen.getByText(LONG_URL);
      // overflow-wrap: anywhere (the break-anywhere utility) also lowers the min-content width,
      // so the 2fr grid column of the operator ticket page cannot grow past the screen.
      expect(body).toHaveClass("break-anywhere");
      expect(body).toHaveClass("whitespace-pre-wrap");
      // The bubble is a flex item: min-w-0 lets it shrink below its content.
      expect(body.parentElement).toHaveClass("min-w-0");
    },
  );

  it("internal notes wrap the same way", () => {
    renderWithIntl(<TicketThread ticket={ticket(`${LONG_URL}\n${"x".repeat(300)}`, true)} />);
    const body = screen.getByText(
      (_, el) => el?.tagName === "P" && el.textContent?.startsWith(LONG_URL) === true,
    );
    expect(body).toHaveClass("break-anywhere");
  });
});
