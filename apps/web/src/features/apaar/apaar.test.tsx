import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { expectOneCall, fireTwice } from "@/test/double-submit";
import { ID, NOW, me, student } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { ApaarScreen } from "./ApaarScreen";
import { buildConsentSchema, StudentConsentScreen } from "./StudentConsentScreen";
import {
  nextStatuses,
  sectionFormsHref,
  studentFormHref,
  type ConsentRow,
  type StudentConsent,
} from "./types";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/apaar",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * APAAR consent register screens (ADR-0039; US-1901..US-1903, FR-APC-001..006). Synthetic data
 * only.
 */
const am = messages.en.apaar;
const SECTION = "0192f3a4-0000-7000-8000-00000000a9a1";
const DOC = "0192f3a4-0000-7000-8000-00000000d0c1";
let stub: BffStub;

function row(extra: Partial<ConsentRow>): ConsentRow {
  return {
    student_id: ID.student,
    display_name: "Synthetica Venkata Sai",
    admission_no: "A-1",
    class_section: "IX-A",
    section_id: SECTION,
    status: "pending",
    decided_on: null,
    has_form: false,
    recorded_at: null,
    version: 0,
    has_apaar_id: false,
    ...extra,
  };
}

function consent(extra: Partial<StudentConsent> = {}): StudentConsent {
  return {
    student_id: ID.student,
    status: "pending",
    current: null,
    history: [],
    version: 0,
    ...extra,
  };
}

function staffRoutes(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([]);
  stub.routes["GET /bff/api/v1/classes"] = () => page([]);
  stub.routes["GET /bff/api/v1/sections"] = () => page([]);
  stub.routes["GET /bff/api/v1/apaar/settings"] = () =>
    Response.json({ form_language: "en", version: 0 });
}

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
});

describe("FR-APC-002 transitions offered", () => {
  it("withdrawal only after consent; never back to pending after a decision", () => {
    expect(nextStatuses("pending")).toEqual(["pending", "given", "refused"]);
    expect(nextStatuses("given")).toEqual(["given", "refused", "withdrawn"]);
    expect(nextStatuses("refused")).toEqual(["given", "refused"]);
    expect(nextStatuses("withdrawn")).toEqual(["given", "refused"]);
  });

  it("print views go through the BFF with ids and codes only", () => {
    expect(studentFormHref(ID.student, "te")).toBe(
      `/bff/api/v1/students/${ID.student}/apaar-consent/form?language=te`,
    );
    expect(sectionFormsHref(SECTION, "pending")).toBe(
      `/bff/api/v1/sections/${SECTION}/apaar-consent-forms?status=pending`,
    );
  });
});

describe("US-1903 summary and follow-up list", () => {
  it("shows counts per section, refused as a decision and print links", async () => {
    staffRoutes(["apaar.consent.read", "apaar.consent.record", "student.read_basic"]);
    stub.routes["GET /bff/api/v1/apaar/consents/summary"] = () =>
      Response.json({
        totals: { total: 3, given: 1, refused: 1, pending: 1, withdrawn: 0 },
        sections: [
          {
            section_id: SECTION,
            class_section: "IX-A",
            counts: { total: 3, given: 1, refused: 1, pending: 1, withdrawn: 0 },
          },
        ],
      });
    stub.routes["GET /bff/api/v1/apaar/consents"] = () =>
      page([
        row({ status: "refused", decided_on: "2026-07-15", version: 1 }),
        row({
          student_id: "0192f3a4-0000-7000-8000-00000000a002",
          display_name: "Synthetica Lakshmi",
          status: "given",
          has_form: true,
          version: 1,
        }),
      ]);
    renderWithIntl(<ApaarScreen />);
    expect(await screen.findByRole("heading", { name: am.summaryTitle })).toBeInTheDocument();
    const pending = await screen.findAllByRole("link", { name: new RegExp(am.printPending) });
    expect(pending[0]).toHaveAttribute("href", sectionFormsHref(SECTION, "pending"));
    expect(pending[0]).toHaveAttribute("target", "_blank");
    expect((await screen.findAllByText(am.status.refused)).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: "Synthetica Lakshmi" })).toHaveAttribute(
      "href",
      expect.stringContaining("/apaar/students/0192f3a4-0000-7000-8000-00000000a002"),
    );
  });

  it("asks the API for the pending list when Pending is chosen", async () => {
    staffRoutes(["apaar.consent.read"]);
    stub.routes["GET /bff/api/v1/apaar/consents/summary"] = () =>
      Response.json({
        totals: { total: 0, given: 0, refused: 0, pending: 0, withdrawn: 0 },
        sections: [],
      });
    stub.routes["GET /bff/api/v1/apaar/consents"] = () => page([]);
    const user = userEvent.setup();
    renderWithIntl(<ApaarScreen />);
    await user.click(await screen.findByRole("radio", { name: am.status.pending }));
    await waitFor(() =>
      expect(
        stub
          .callsTo("GET /bff/api/v1/apaar/consents")
          .some((call) => call.url.searchParams.get("status") === "pending"),
      ).toBe(true),
    );
    expect(await screen.findByRole("heading", { name: am.followUpTitle })).toBeInTheDocument();
  });

  it("explains when the person has no APAAR permission", async () => {
    staffRoutes(["student.read_basic"]);
    renderWithIntl(<ApaarScreen />);
    expect(await screen.findByText(am.noPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/apaar/consents")).toEqual([]);
  });
});

describe("US-1901 recording a decision", () => {
  function studentRoutes(current: StudentConsent) {
    stub.routes[`GET /bff/api/v1/students/${ID.student}/apaar-consent`] = () =>
      Response.json(current);
    stub.routes[`GET /bff/api/v1/students/${ID.student}`] = () => Response.json(student());
    stub.routes[`GET /bff/api/v1/students/${ID.student}/guardians`] = () => Response.json([]);
  }

  it("records a refusal without a form or a parent check, with If-Match and an idempotency key (FR-DPDP-072)", async () => {
    staffRoutes(["apaar.consent.read", "apaar.consent.record", "student.read_basic"]);
    studentRoutes(consent());
    stub.routes[`POST /bff/api/v1/students/${ID.student}/apaar-consent`] = () =>
      Response.json(
        consent({
          status: "refused",
          version: 1,
          current: {
            id: DOC,
            seq: 1,
            status: "refused",
            relationship: "father",
            guardian_id: null,
            decided_on: "2026-07-15",
            form_language: null,
            evidence_document_id: null,
            note: null,
            recorded_by: ID.user,
            recorded_by_name: "Test User",
            recorded_at: NOW,
          },
        }),
        { status: 201 },
      );
    const user = userEvent.setup();
    renderWithIntl(<StudentConsentScreen studentId={ID.student} />);
    await user.click(await screen.findByRole("radio", { name: am.record.decisions.refused }));
    expect(screen.queryByLabelText(am.parentCheck.label)).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(am.record.relationship), "father");
    await user.type(screen.getByLabelText(am.record.decidedOn), "15/07/2026");
    await user.click(screen.getByRole("button", { name: am.record.submit }));
    await screen.findByText(am.record.savedTitle);
    const [call] = stub.callsTo(`POST /bff/api/v1/students/${ID.student}/apaar-consent`);
    expect(call?.headers.get("if-match")).toBe('W/"0"');
    expect(call?.headers.get("idempotency-key")).toBeTruthy();
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({
      status: "refused",
      relationship: "father",
      decided_on: "2026-07-15",
      evidence_document_id: null,
      parent_check: null,
    });
  });

  it("FR-DDA-513: leaving asks once the answer is being typed, and not after it is saved", async () => {
    staffRoutes(["apaar.consent.read", "apaar.consent.record", "student.read_basic"]);
    studentRoutes(consent());
    stub.routes[`POST /bff/api/v1/students/${ID.student}/apaar-consent`] = () =>
      Response.json(consent({ status: "refused", version: 1 }), { status: 201 });
    const asks = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    const user = userEvent.setup();
    renderWithIntl(<StudentConsentScreen studentId={ID.student} />);
    await user.click(await screen.findByRole("radio", { name: am.record.decisions.refused }));
    await user.selectOptions(screen.getByLabelText(am.record.relationship), "father");
    await user.type(screen.getByLabelText(am.record.decidedOn), "15/07/2026");
    expect(asks()).toBe(true);
    await user.click(screen.getByRole("button", { name: am.record.submit }));
    await screen.findByText(am.record.savedTitle);
    await waitFor(() => expect(asks()).toBe(false));
  });

  it("refuses consent without the signed form before sending anything", async () => {
    staffRoutes(["apaar.consent.read", "apaar.consent.record", "student.read_basic"]);
    studentRoutes(consent());
    const user = userEvent.setup();
    renderWithIntl(<StudentConsentScreen studentId={ID.student} />);
    await user.click(await screen.findByRole("radio", { name: am.record.decisions.given }));
    await user.selectOptions(screen.getByLabelText(am.record.relationship), "mother");
    await user.type(screen.getByLabelText(am.record.decidedOn), "15/07/2026");
    await user.click(screen.getByRole("button", { name: am.record.submit }));
    // Under the field and in the error summary at the top of the form.
    expect(await screen.findAllByText(am.validation.formRequired)).toHaveLength(2);
    expect(stub.callsTo(`POST /bff/api/v1/students/${ID.student}/apaar-consent`)).toEqual([]);
  });

  it("asks how the parent was checked before recording a consent, without any ID number (DPDP Rule 10, FR-DPDP-072)", async () => {
    staffRoutes(["apaar.consent.read", "apaar.consent.record", "student.read_basic"]);
    studentRoutes(consent());
    const user = userEvent.setup();
    renderWithIntl(<StudentConsentScreen studentId={ID.student} />);
    await user.click(await screen.findByRole("radio", { name: am.record.decisions.given }));
    expect(screen.getByLabelText(am.parentCheck.label)).toBeInTheDocument();
    expect(screen.getByText(am.parentCheck.hint)).toBeInTheDocument();
    expect(am.parentCheck.hint).toContain("Do not write down any ID number");
    await user.selectOptions(screen.getByLabelText(am.record.relationship), "mother");
    await user.type(screen.getByLabelText(am.record.decidedOn), "15/07/2026");
    await user.click(screen.getByRole("button", { name: am.record.submit }));
    expect(await screen.findAllByText(am.validation.chooseParentCheck)).toHaveLength(2);
    expect(stub.callsTo(`POST /bff/api/v1/students/${ID.student}/apaar-consent`)).toEqual([]);
  });

  it("offers withdrawal only after consent, and only readers see no form", async () => {
    staffRoutes(["apaar.consent.read", "student.read_basic"]);
    studentRoutes(consent({ status: "given", version: 1 }));
    renderWithIntl(<StudentConsentScreen studentId={ID.student} />);
    expect(await screen.findByText(am.status.given)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: am.record.submit })).not.toBeInTheDocument();
    const print = screen.getByRole("link", { name: am.student.printForm });
    expect(print).toHaveAttribute("href", studentFormHref(ID.student));
  });

  it("explains a refused transition from the API", async () => {
    staffRoutes(["apaar.consent.read", "apaar.consent.record", "student.read_basic"]);
    studentRoutes(consent({ status: "given", version: 1 }));
    stub.routes[`POST /bff/api/v1/students/${ID.student}/apaar-consent`] = () =>
      problem(409, "consent_not_given");
    const user = userEvent.setup();
    renderWithIntl(<StudentConsentScreen studentId={ID.student} />);
    const decision = await screen.findByRole("group", { name: am.record.decision });
    await user.click(within(decision).getByRole("radio", { name: am.record.decisions.withdrawn }));
    await user.selectOptions(screen.getByLabelText(am.record.relationship), "mother");
    await user.type(screen.getByLabelText(am.record.decidedOn), "15/07/2026");
    await user.click(screen.getByRole("button", { name: am.record.submit }));
    expect(await screen.findByText(am.errors.consent_not_given.title)).toBeInTheDocument();
  });
});

describe("FR-DPDP-068, FR-DPDP-072 parent check", () => {
  const base = { relationship: "mother", decided_on: "15/07/2026" };
  it("is required for a consent and needs the guardian when on the record", () => {
    const schema = buildConsentSchema("2026-11-15");
    expect(schema.safeParse({ ...base, status: "refused" }).success).toBe(true);
    const missing = schema.safeParse({ ...base, status: "given" });
    expect(missing.success).toBe(false);
    expect(missing.error?.issues.map((i) => i.message)).toContain("chooseParentCheck");
    const noGuardian = schema.safeParse({
      ...base,
      status: "given",
      parent_check: "guardian_on_record",
    });
    expect(noGuardian.error?.issues.map((i) => i.message)).toContain("chooseGuardianForCheck");
    expect(
      schema.safeParse({ ...base, status: "given", parent_check: "identity_document_seen" })
        .success,
    ).toBe(true);
  });
});

describe("one request per click or submit (XP-05, FR-APC-001, FR-APC-004)", () => {
  it("the form language card sends one PUT for two synchronous clicks", async () => {
    staffRoutes(["apaar.consent.read", "tenant.settings.manage"]);
    stub.routes["GET /bff/api/v1/apaar/consents/summary"] = () =>
      Response.json({
        totals: { total: 0, given: 0, refused: 0, pending: 0, withdrawn: 0 },
        sections: [],
      });
    stub.routes["GET /bff/api/v1/apaar/consents"] = () => page([]);
    stub.routes["PUT /bff/api/v1/apaar/settings"] = () =>
      Response.json({ form_language: null, version: 1 });
    renderWithIntl(<ApaarScreen />);
    const follow = await screen.findByRole("button", {
      name: new RegExp(am.settings.followSchool),
    });
    fireTwice(follow, "click");
    await expectOneCall(stub, "PUT /bff/api/v1/apaar/settings");
  });

  it("recording a decision sends one POST for two synchronous submits", async () => {
    staffRoutes(["apaar.consent.read", "apaar.consent.record", "student.read_basic"]);
    stub.routes[`GET /bff/api/v1/students/${ID.student}/apaar-consent`] = () =>
      Response.json(consent());
    stub.routes[`GET /bff/api/v1/students/${ID.student}`] = () => Response.json(student());
    stub.routes[`GET /bff/api/v1/students/${ID.student}/guardians`] = () => Response.json([]);
    stub.routes[`POST /bff/api/v1/students/${ID.student}/apaar-consent`] = () =>
      Response.json(consent({ status: "refused", version: 1 }), { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<StudentConsentScreen studentId={ID.student} />);
    await user.click(await screen.findByRole("radio", { name: am.record.decisions.refused }));
    await user.selectOptions(screen.getByLabelText(am.record.relationship), "father");
    await user.type(screen.getByLabelText(am.record.decidedOn), "15/07/2026");
    fireTwice(screen.getByLabelText(am.record.relationship).closest("form")!, "submit");
    await expectOneCall(stub, `POST /bff/api/v1/students/${ID.student}/apaar-consent`);
  });
});
