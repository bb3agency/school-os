import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderWithIntl } from "@/test/render";
import { SignedOutView } from "./SignedOutView";

describe("signed-out page after too many sign-in attempts (FR-IAM-015)", () => {
  it("says how many minutes to wait", () => {
    renderWithIntl(
      <SignedOutView operator={false} idle={false} error="too_many_attempts" retryMinutes={15} />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Try again in 15 minutes.");
  });

  it("uses the singular for one minute and the general message without a wait", () => {
    const { unmount } = renderWithIntl(
      <SignedOutView operator={false} idle={false} error="too_many_attempts" retryMinutes={1} />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Try again in 1 minute.");
    unmount();
    renderWithIntl(<SignedOutView operator={false} idle={false} error="too_many_attempts" />);
    expect(screen.getByRole("alert")).toHaveTextContent("Wait a few minutes");
  });
});
