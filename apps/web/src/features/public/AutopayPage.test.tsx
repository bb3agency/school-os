import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { LinkFrame, type LinkEnvelope } from "./PublicPages";

/**
 * The UPI Autopay parent page (ADR-0064 amends ADR-0046; FR-FEE-182..184, FR-FEE-191, FR-FEE-196).
 * Synthetic school and child; worst-case values (a long school name, crores are not possible:
 * each debit is at most ₹15,000).
 */

const CSRF = "c".repeat(43);
const SCHOOL = "Sri Venkateswara Vidya Niketan English Medium High School, Kakinada";
const frame = {
  expires_at: "2026-11-22T10:00:00+00:00",
  language: "en" as const,
  school_name: SCHOOL,
  notice: null,
  receipt: null,
  dues: null,
  optin: null,
};

function page(
  status: "none" | "created" | "active" | "paused" | "cancelled" | "rejected" | "expired",
  extra: Partial<NonNullable<LinkEnvelope["autopay"]>> = {},
): LinkEnvelope {
  return {
    ...frame,
    kind: "parent_autopay",
    autopay: {
      child_first_name: "Lakshmi",
      class_name: "Class IX",
      status,
      limit: "15000.00",
      notice_hours: 24,
      notify_days_before_due: 2,
      upcoming: [
        { instalment_no: 1, label: "Month 1", due_on: "2026-11-16", amount: "3500.00" },
        { instalment_no: 2, label: "Month 2", due_on: "2026-12-16", amount: "12500.50" },
      ],
      can_start: status === "none",
      can_stop: status === "active",
      office_phone: null,
      ...extra,
    },
  };
}

describe("UPI Autopay page", () => {
  it("shows the amounts, the limit and the notice, and one start form", () => {
    const { container } = render(<LinkFrame envelope={page("none")} csrf={CSRF} />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("UPI Autopay for Lakshmi");
    expect(container.textContent).toContain("at least 24 hours");
    expect(container.textContent).toContain("₹15,000.00");
    expect(container.textContent).toContain("₹12,500.50");
    expect(container.textContent).toContain("Late fees are not taken by Autopay");
    const forms = container.querySelectorAll("form");
    expect(forms).toHaveLength(1);
    expect(forms[0]?.getAttribute("action")).toBe("/p/autopay");
    expect(forms[0]?.querySelector('input[name="csrf"]')).not.toBeNull();
    expect(screen.getByRole("button", { name: "Start UPI Autopay" })).toBeInTheDocument();
  });

  it("offers Stop while active and says it is on", () => {
    const { container } = render(<LinkFrame envelope={page("active")} csrf={CSRF} />);
    expect(screen.getByRole("status")).toHaveTextContent("UPI Autopay is on");
    const forms = container.querySelectorAll("form");
    expect(forms).toHaveLength(1);
    expect(forms[0]?.getAttribute("action")).toBe("/p/autopay-stop");
    expect(screen.getByRole("button", { name: "Stop UPI Autopay" })).toBeInTheDocument();
  });

  it("after stopping shows only the confirmation", () => {
    const { container } = render(
      <LinkFrame envelope={page("active")} csrf={CSRF} notice={{ kind: "autopayStopped" }} />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("UPI Autopay is stopped");
    expect(container.querySelector("form")).toBeNull();
  });

  it("explains a refused start in plain words", () => {
    render(
      <LinkFrame
        envelope={page("none")}
        csrf={CSRF}
        notice={{ kind: "autopay", error: "exists" }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("already set up");
  });

  it("with nothing upcoming says so and offers no start", () => {
    const { container } = render(
      <LinkFrame envelope={page("none", { upcoming: [], can_start: false })} csrf="x" />,
    );
    expect(container.textContent).toContain("Nothing more is due this year.");
    expect(container.querySelector("form")).toBeNull();
  });
});

describe("receipt page", () => {
  it("says Paid by UPI Autopay", () => {
    const { container } = render(
      <LinkFrame
        envelope={{
          ...frame,
          kind: "parent_receipt",
          receipt: {
            receipt_number: "RCT/2026-27/000413",
            receipt_date: "2026-11-16",
            student_name: "Lakshmi",
            class_section: "IX-A",
            admission_no: "SYN-0042",
            lines: [{ label: "Month 1", head_name: "Tuition fee", amount: "3500.00" }],
            amount: "3500.00",
            amount_in_words: "Three thousand five hundred rupees only",
            mode: "upi_autopay",
            cancelled_on: null,
            has_pdf: false,
            tax_certificate: null,
          },
        }}
      />,
    );
    expect(container.textContent).toContain("UPI Autopay");
  });
});
