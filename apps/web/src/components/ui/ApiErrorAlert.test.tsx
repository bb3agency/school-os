import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { describeApiError, existingDocumentId } from "@/lib/api-errors";
import { ApiError } from "@/lib/bff/query";
import { messages, renderWithIntl } from "@/test/render";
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

/** FR-UX-ERR-001, FR-UX-ERR-002: what people read when something goes wrong (wave P1-5). */
describe("ApiErrorAlert says what happened and what to do", () => {
  const refused = (errors: Array<{ field: string; code: string; message_key?: string }>) =>
    new ApiError(422, "validation_error", {
      status: 422,
      errors: errors.map((e) => ({ message_key: `errors.${e.code}`, ...e })),
    } as never);

  it.each([
    ["exams_not_locked", 409, "Lock the exams first"],
    ["marks_read_required", 403, "You can't see these marks"],
    ["name_taken", 409, "This already exists"],
    ["no_membership", 403, "You can't open this school"],
    ["ai_invalid_output", 503, "AI is not available right now"],
    ["breakglass_read_only", 403, "Support access is read-only"],
  ])("a %s without a feature text has a shared one", (code, status, title) => {
    renderWithIntl(<ApiErrorAlert error={new ApiError(status, code, { status, code } as never)} />);
    expect(screen.getByText(title)).toBeTruthy();
  });

  it("the feature's own text comes before the shared one (FR-UX-ERR-003)", () => {
    const error = new ApiError(404, "module_hidden", { status: 404 } as never);
    renderWithIntl(<ApiErrorAlert error={error} namespace="admissions" />);
    expect(screen.getByText("The admissions desk is switched off")).toBeTruthy();
  });

  it("a 422 with no field on the screen says the problem, not 'check the highlighted fields'", () => {
    renderWithIntl(
      <ApiErrorAlert error={refused([{ field: "document_id", code: "formula_cell" }])} />,
    );
    expect(screen.getByText(/The file has formulas/)).toBeTruthy();
    expect(screen.queryByText(/highlighted fields/)).toBeNull();
  });

  it("texts that send someone to another page use that page's own name", () => {
    const { en } = messages;
    const to = en.errors.api;
    expect(to.no_scheme.body).toContain(en.reportCards.nav);
    expect(to.no_scheme.body).toContain(en.reportCards.schemesLink);
    expect(to.remark_drafts_off.body).toContain(en.schoolSettings.title);
    expect(to.remark_drafts_off.body).toContain(en.reportCards.draftSetting.title);
    expect(to.no_class_teacher.body).toContain(en.school.users.title);
    expect(en.common.noYearBody).toContain(en.school.structure.title);
    expect(en.disclosure.errors.certificate_expired.body).toContain(en.compliance.title);
    expect(en.tally.errors.days_not_closed.body).toContain(en.fees.nav.daily);
    expect(en.messaging.scopedBody).toContain(en.students.detail.goTo);
    expect(en.messaging.scopedBody).toContain(en.students.detail.messagesLink);
  });

  it("two problems of one field are both said in the feature's words", () => {
    const error = refused([
      { field: "ends_at", code: "invalid_window" },
      { field: "ends_at", code: "window_too_short" },
    ]);
    renderWithIntl(<ApiErrorAlert error={error} namespace="ptm" />);
    expect(screen.getByText(/last slot must end after/)).toBeTruthy();
    expect(screen.getByText(/shorter than one slot/)).toBeTruthy();
  });

  it("names the rows of a file, each problem once, at most five", () => {
    const rows = [4, 4, 7, 8, 9, 10, 11].map((n) => ({ field: `row ${n} date`, code: "bad_date" }));
    renderWithIntl(<ApiErrorAlert error={refused(rows)} />);
    expect(screen.getByText("Row 4: Enter a valid date.")).toBeTruthy();
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
  });

  it("a message that needs its field is not shown alone", () => {
    renderWithIntl(<ApiErrorAlert error={refused([{ field: "name", code: "missing" }])} />);
    expect(screen.getByText("Check the highlighted fields and try again.")).toBeTruthy();
    expect(screen.queryByText("Fill in this field.")).toBeNull();
  });

  it("uses the feature's text for a 422 code it knows", () => {
    const error = refused([
      { field: "lines", code: "nothing_to_request", message_key: "errors.dq.udise_nothing" },
    ]);
    renderWithIntl(<ApiErrorAlert error={error} namespace="udise" />);
    expect(screen.queryByText(/highlighted fields/)).toBeNull();
  });
});
