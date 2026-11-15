import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderWithIntl } from "@/test/render";
import { ReplyChip } from "./AbsenceReplies";
import { replyRange } from "./FlagDetailScreen";

// FP-09 (FR-MSG-071, FR-MSG-072): parents' tapped answers to absence messages.
describe("absence replies", () => {
  it("shows the parent's answer, never as leave permission", () => {
    renderWithIntl(<ReplyChip reply={{ reply_code: "on_leave" }} />);
    expect(screen.getByText("Parent: on leave, school knows")).toBeInTheDocument();
  });

  it("shows a request for a call", () => {
    renderWithIntl(<ReplyChip reply={{ reply_code: "call_me" }} />);
    expect(screen.getByText("Parent asked for a call")).toBeInTheDocument();
  });

  it("takes the absence dates from an attendance flag's evidence only", () => {
    expect(
      replyRange({ indicator: "attendance", evidence: { from: "2026-11-10", to: "2026-11-12" } }),
    ).toEqual({ from: "2026-11-10", to: "2026-11-12" });
    expect(
      replyRange({ indicator: "course", evidence: { from: "2026-11-10", to: "2026-11-12" } }),
    ).toBeNull();
    expect(replyRange({ indicator: "attendance", evidence: { rate: 60 } })).toBeNull();
    expect(
      replyRange({ indicator: "attendance", evidence: { from: "2026-11-12", to: "2026-11-10" } }),
    ).toBeNull();
  });
});
