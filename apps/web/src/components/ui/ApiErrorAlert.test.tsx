import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { describeApiError, existingDocumentId } from "@/lib/api-errors";
import { ApiError } from "@/lib/bff/query";
import { renderWithIntl } from "@/test/render";
import { ApiErrorAlert } from "./ApiErrorAlert";

/** 429 problems (P2-07, docs/09 §2.7): the UI says how long to wait, from `retry_after`. */
describe("ApiErrorAlert on 429", () => {
  it("tells the person how many seconds to wait", () => {
    const error = new ApiError(429, "rate_limited", {
      status: 429,
      code: "rate_limited",
      request_id: "req_synthetic429",
      retry_after: 17,
    } as never);
    renderWithIntl(<ApiErrorAlert error={error} />);
    expect(screen.getByText("Too many requests. Wait 17 seconds and try again.")).toBeTruthy();
  });

  it("falls back to the plain message without a usable retry_after", () => {
    const error = new ApiError(429, "rate_limited", { status: 429, retry_after: "soon" } as never);
    expect(describeApiError(error)).toMatchObject({ key: "rate_limited", status: 429 });
    expect(describeApiError(error)).not.toHaveProperty("retryAfter");
    renderWithIntl(<ApiErrorAlert error={error} />);
    expect(screen.getByText("Wait a minute, then try again.")).toBeTruthy();
  });
});

/** Owner decisions on the 2026-10-06 route audit: each refusal says what to do next. */
describe("ApiErrorAlert for the 2026-10-06 decisions", () => {
  it.each([
    ["rotation_pending", 409, "A key rotation is already in progress"],
    ["already_on_hold", 409, "This school is already on a security hold"],
  ])("%s has its own plain-language message", (code, status, title) => {
    const error = new ApiError(status, code, { status, code, request_id: "req_synth" } as never);
    expect(describeApiError(error)).toMatchObject({ key: code, status });
    renderWithIntl(<ApiErrorAlert error={error} />);
    expect(screen.getByText(title)).toBeTruthy();
  });

  it("value_out_of_range (422, R-13) says the number or date is too large, in en and te", () => {
    const error = new ApiError(422, "value_out_of_range", {
      status: 422,
      code: "value_out_of_range",
      request_id: "req_synth",
    } as never);
    expect(describeApiError(error)).toMatchObject({ key: "value_out_of_range", status: 422 });
    const body = "This number or date is too large. Check it and try again.";
    const { unmount } = renderWithIntl(<ApiErrorAlert error={error} />);
    expect(screen.getByText(body)).toBeTruthy();
    unmount();
    renderWithIntl(<ApiErrorAlert error={error} />, "te");
    expect(
      screen.getByText("ఈ సంఖ్య లేదా తేదీ చాలా పెద్దది. దాన్ని చూసి మళ్లీ ప్రయత్నించండి."),
    ).toBeTruthy();
  });

  it("invalid_value (422, D55) says a value isn't allowed and to check the form", () => {
    const error = new ApiError(422, "invalid_value", {
      status: 422,
      code: "invalid_value",
      request_id: "req_synth",
    } as never);
    expect(describeApiError(error)).toMatchObject({ key: "invalid_value", status: 422 });
    renderWithIntl(<ApiErrorAlert error={error} />);
    expect(
      screen.getByText("One of the values isn't allowed. Check the form and try again."),
    ).toBeTruthy();
  });
});

/** FR-DOC-012 (wave F15): a duplicate upload offers the file already in SchoolOS. */
describe("ApiErrorAlert on duplicate_document", () => {
  const id = "0190a6b2-1111-7222-8333-944455566677";

  it.each([undefined, "documents"] as const)(
    "links to the existing document when the API gives its id (namespace %s)",
    (namespace) => {
      const error = new ApiError(409, "duplicate_document", {
        status: 409,
        code: "duplicate_document",
        existing_document_id: id,
      } as never);
      renderWithIntl(<ApiErrorAlert error={error} namespace={namespace} />);
      const link = screen.getByRole("link", { name: "Open the existing file" });
      expect(link.getAttribute("href")).toContain(`/documents/${id}`);
    },
  );

  it("shows no link when the id is missing or not an id", () => {
    for (const problem of [{}, { existing_document_id: "../admin" }]) {
      const error = new ApiError(409, "duplicate_document", { status: 409, ...problem } as never);
      expect(existingDocumentId(error)).toBeNull();
      const { unmount } = renderWithIntl(<ApiErrorAlert error={error} />);
      expect(screen.queryByRole("link", { name: "Open the existing file" })).toBeNull();
      unmount();
    }
    const other = new ApiError(409, "conflict", { existing_document_id: id } as never);
    expect(existingDocumentId(other)).toBeNull();
  });
});
