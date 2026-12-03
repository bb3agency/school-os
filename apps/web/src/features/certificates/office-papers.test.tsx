/**
 * Certificates as a school office prints and hands them over (wave N1-2, FR-FIT-021..030): the
 * counter's path, what the other office wants, class by class, paper and numbers.
 */
import type { components } from "@schoolos/api-client";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl } from "@/test/render";
import { me, OTHER_MEMBERSHIP, STUDENT } from "@/test/school-fixtures";
import { CertificateDetailScreen } from "./CertificateDetailScreen";
import { CertificatePaperCard, SerialNumbersCard } from "./CertificatePaperCard";
import { CertificatesScreen } from "./CertificatesScreen";
import { IssueCertificateScreen } from "./IssueCertificateScreen";
import { registerQuery } from "./RegistersScreen";
import { printHref, printParts } from "./types";

type Schemas = components["schemas"];

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/certificates",
    useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const CERT = "0192f3a4-0000-7000-8000-0000000ce001";
const ISSUE = "certificate.issue";

const choice = (value: string, label: string, more = {}) => ({
  value,
  label_en: label,
  label_te: "",
  ...more,
});
const text = (key: string, label: string, required = false) => ({
  key,
  label_en: label,
  kind: "text" as const,
  required,
  max_length: 120,
  choices: [],
});
const type = (
  key: "bonafide" | "study" | "transfer",
  inputs: Schemas["InputOut"][],
): Schemas["CertificateTypeOut"] => ({
  key,
  label_en: key,
  label_te: "",
  requires_approval: key === "transfer",
  ends_enrolment: key === "transfer",
  printed: ["full_name"],
  inputs,
});
const TYPES = [
  type("bonafide", [
    {
      key: "purpose",
      kind: "choice",
      required: true,
      max_length: null,
      choices: [
        choice("bank_account", "Bank account"),
        choice("aadhaar_update", "Aadhaar update", {
          office_note: { text: "UIDAI's own form is needed.", verified: true },
        }),
        choice("bus_pass", "Bus pass", {
          office_note: { text: "APSRTC has its own form.", verified: false },
        }),
        choice("other", "Other", { note_required: true }),
      ],
    },
    text("purpose_note", "Purpose (details)"),
  ]),
  type("study", [text("purpose_note", "Purpose (details)")]),
  type("transfer", [
    text("subjects_studied", "Subjects studied", true),
    { key: "application_date", kind: "date", required: true, max_length: null, choices: [] },
  ]),
];

function preview(over: Partial<Schemas["CertificatePreview"]> = {}): Schemas["CertificatePreview"] {
  return {
    student_id: STUDENT,
    certificate_type: "bonafide",
    requires_approval: false,
    fields: [
      {
        key: "full_name",
        label_en: "Full name",
        label_te: "",
        value: "Synthetica Asha Tset",
        source: "admission_register",
        verified: true,
        provisional: false,
      },
    ],
    class_label: "Class IX A",
    academic_year_label: "2026-27",
    blockers: [],
    warnings: [],
    can_issue: true,
    ...over,
  };
}

function certificate(over: Partial<Schemas["CertificateOut"]> = {}): Schemas["CertificateOut"] {
  return {
    id: CERT,
    student_id: STUDENT,
    certificate_type: "transfer",
    status: "pending",
    requires_approval: true,
    inputs: {},
    original_certificate_id: null,
    duplicate_no: null,
    duplicate_reason: null,
    academic_year_id: null,
    serial: null,
    student_name: "Synthetica Asha Tset",
    admission_no: "A-101",
    content: null,
    requested_by: OTHER_MEMBERSHIP,
    requested_at: "2026-09-29T04:30:00Z",
    decided_by: null,
    decided_at: null,
    decision_note: null,
    issued_by: null,
    issued_at: null,
    cancelled_by: null,
    cancelled_at: null,
    cancel_reason: null,
    document_id: null,
    pdf_status: "none",
    version: 1,
    can_approve: false,
    can_withdraw: false,
    can_cancel: false,
    can_duplicate: false,
    ...over,
  };
}

let stub: BffStub;
const asOffice = (...permissions: string[]) => {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
};
const previewed = (over: Partial<Schemas["CertificatePreview"]> = {}) => {
  stub.routes[`GET /bff/api/v1/students/${STUDENT}/certificates/preview`] = () =>
    Response.json(preview(over));
};

beforeEach(() => {
  push.mockReset();
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/certificates/types"] = () => Response.json(TYPES);
  stub.routes[`GET /bff/api/v1/students/${STUDENT}`] = () =>
    Response.json({ id: STUDENT, status: "active", canonical: {}, values: {} });
  stub.routes[`POST /bff/api/v1/students/${STUDENT}/certificates`] = () =>
    Response.json(certificate(), { status: 201 });
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

const sent = () =>
  JSON.parse(stub.callsTo(`POST /bff/api/v1/students/${STUDENT}/certificates`)[0]?.body ?? "{}");

describe("issuing at the counter", () => {
  it("FR-FIT-023: says what the other office wants besides, and when the words are needed", async () => {
    asOffice(ISSUE);
    previewed();
    renderWithIntl(<IssueCertificateScreen studentId={STUDENT} initialType="bonafide" />);
    const purpose = await screen.findByLabelText("Purpose");
    await userEvent.selectOptions(purpose, "aadhaar_update");
    expect(screen.getByText("UIDAI's own form is needed.")).toBeVisible();
    expect(screen.queryByText(/Reported by others/)).not.toBeInTheDocument();
    await userEvent.selectOptions(purpose, "bus_pass");
    expect(screen.getByText(/Reported by others/)).toBeVisible();
    await userEvent.selectOptions(purpose, "other");
    expect(screen.getByText("Needed: only these words are printed")).toBeVisible();
    await userEvent.selectOptions(purpose, "bank_account");
    expect(screen.queryByText("What that office asks for")).not.toBeInTheDocument();
  });

  it("FR-FIT-022: the earlier years are typed, or counted back once and checked", async () => {
    asOffice(ISSUE);
    previewed({
      certificate_type: "study",
      study_years: [
        {
          academic_year_label: "2024-25",
          class_label: null,
          input_name: "class_in_2024",
          suggested: "Class VII",
        },
        {
          academic_year_label: "2025-26",
          class_label: null,
          input_name: "class_in_2025",
          suggested: "Class VIII",
        },
        { academic_year_label: "2026-27", class_label: "Class IX A" },
      ],
    });
    renderWithIntl(<IssueCertificateScreen studentId={STUDENT} initialType="study" />);
    const first = await screen.findByLabelText("Class in 2024-25");
    expect(first).toHaveValue("");
    await userEvent.click(screen.getByRole("button", { name: /Fill 2 years, counting back/ }));
    expect(first).toHaveValue("Class VII");
    await userEvent.clear(first);
    await userEvent.type(first, "Class VI");
    await userEvent.click(screen.getByRole("button", { name: "Issue certificate" }));
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(sent().inputs).toEqual({ class_in_2024: "Class VI", class_in_2025: "Class VIII" });
  });

  it("FR-FIT-027: one press fills in everything SchoolOS knows for a TC", async () => {
    asOffice(ISSUE);
    previewed({
      certificate_type: "transfer",
      requires_approval: true,
      ask_admission_class: true,
      input_suggestions: [
        { key: "subjects_studied", value: "Telugu, English", source: "same_class" },
        { key: "application_date", value: "2026-12-03", source: "today" },
      ],
    });
    renderWithIntl(<IssueCertificateScreen studentId={STUDENT} initialType="transfer" />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Fill in all 2 values from SchoolOS" }),
    );
    expect(screen.getByLabelText("Subjects studied")).toHaveValue("Telugu, English");
    await userEvent.type(screen.getByLabelText(/Class to which admitted/), "Class II");
    await userEvent.click(screen.getByRole("button", { name: "Send for approval" }));
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(sent().inputs).toEqual({
      subjects_studied: "Telugu, English",
      application_date: "2026-12-03",
      admission_class: "Class II",
    });
  });
});

describe("the list at the counter", () => {
  it("FR-FIT-029: finds a child without leaving the page, and prints a class together", async () => {
    asOffice("certificate.read", ISSUE);
    const other = "0192f3a4-0000-7000-8000-0000000ce002";
    stub.routes["GET /bff/api/v1/certificates"] = () =>
      page([
        certificate({
          status: "issued",
          serial: "BC/2026-27/0001",
          certificate_type: "bonafide",
        }),
        certificate({
          id: other,
          status: "issued",
          serial: "BC/2026-27/0002",
          certificate_type: "bonafide",
        }),
      ]);
    stub.routes["POST /bff/api/v1/students/search"] = () =>
      Response.json({
        data: [{ id: STUDENT, display_name: "Synthetica Asha Tset", admission_no: "A-101" }],
        next_cursor: null,
      });
    renderWithIntl(
      <CertificatesScreen filters={{ status: null, certificateType: null, studentId: null }} />,
    );
    const boxes = await screen.findAllByRole("checkbox", { name: /Select Bonafide certificate/ });
    for (const box of boxes.slice(0, 2)) await userEvent.click(box);
    const print = await screen.findByRole("link", { name: "Print 2 certificates together" });
    expect(print).toHaveAttribute("href", `/bff/api/v1/certificates/print?id=${CERT}&id=${other}`);
    await userEvent.type(screen.getByRole("combobox", { name: "Find the student" }), "asha");
    await userEvent.click(await screen.findByRole("option", { name: /Synthetica Asha/ }));
    expect(push).toHaveBeenCalledWith(`/certificates?student_id=${STUDENT}`);
    expect(
      JSON.parse(stub.callsTo("POST /bff/api/v1/students/search")[0]?.body ?? "{}").query,
    ).toBe("asha");
  });
});

describe("the certificate page", () => {
  it("FR-FIT-026: the approver reads every line without opening the print view", async () => {
    asOffice("certificate.approve");
    const line = (key: string, label: string, value: string | null) => ({
      key,
      label_en: label,
      label_te: "",
      value,
    });
    stub.routes[`GET /bff/api/v1/certificates/${CERT}`] = () =>
      Response.json(
        certificate({
          can_approve: true,
          draft_sha256: "ab".repeat(32),
          draft: {
            certificate_type: "transfer",
            title_en: "Transfer certificate",
            title_te: "",
            serial: "—",
            academic_year_label: "2026-27",
            issued_on: "2026-12-03",
            school_name_en: "Synthetic Model School",
            school_name_te: "",
            school_address_en: "",
            school_address_te: "",
            school_affiliation: "",
            school_place: "",
            student_name: "Synthetica Asha Tset",
            admission_no: "A-101",
            class_label_en: null,
            class_label_te: null,
            fields: [line("dob", "Date of birth", "14/03/2012")],
            details: [line("conduct", "Conduct and character", "Good")],
            blanks: [],
            study_years: [{ academic_year_label: "2025-26", class_label: "Class VIII A" }],
          },
        }),
      );
    renderWithIntl(<CertificateDetailScreen certificateId={CERT} />);
    expect(await screen.findByText("What it will print")).toBeVisible();
    expect(screen.getByText("14/03/2012")).toBeVisible();
    expect(screen.getByText("Good")).toBeVisible();
    expect(screen.getByText("Class VIII A")).toBeVisible();
  });

  it("FR-FIT-021: another paper for one print, without changing the school's setting", async () => {
    asOffice("certificate.read", ISSUE);
    stub.routes[`GET /bff/api/v1/certificates/${CERT}`] = () =>
      Response.json(
        certificate({
          certificate_type: "bonafide",
          requires_approval: false,
          status: "issued",
          serial: "BC/2026-27/0007",
          pdf_status: "ready",
        }),
      );
    renderWithIntl(<CertificateDetailScreen certificateId={CERT} />);
    const link = await screen.findByRole("link", { name: /Print it this way/ });
    expect(link).toHaveAttribute("href", `/bff/api/v1/certificates/${CERT}/print`);
    await userEvent.selectOptions(screen.getByLabelText("Paper"), "half");
    await userEvent.selectOptions(screen.getByLabelText("Top of the page"), "plain");
    await userEvent.click(screen.getByRole("switch", { name: "Copy for the office file" }));
    expect(link).toHaveAttribute(
      "href",
      `/bff/api/v1/certificates/${CERT}/print?paper=half&letterhead=plain&office_copy=true`,
    );
    expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(0);
  });

  it("FR-FIT-020: one issued in an earlier layout offers no paper to choose", async () => {
    asOffice("certificate.read");
    stub.routes[`GET /bff/api/v1/certificates/${CERT}`] = () =>
      Response.json(
        certificate({ status: "issued", serial: "TC/2025-26/0001", paper_choice: false }),
      );
    renderWithIntl(<CertificateDetailScreen certificateId={CERT} />);
    expect(await screen.findByText(/Issued in an earlier layout/)).toBeVisible();
    expect(screen.queryByLabelText("Paper")).not.toBeInTheDocument();
  });

  it("print links carry ids and codes only", () => {
    expect(printHref(["a"])).toBe("/bff/api/v1/certificates/a/print");
    // FR-QA5-067: a class of 75 is two pages of certificates, not one that is refused.
    const seventyFive = Array.from({ length: 75 }, (_, n) => `c${n}`);
    expect(printParts(seventyFive).map((ids) => ids.length)).toEqual([60, 15]);
    expect(printParts(seventyFive)[1]?.[0]).toBe("c60");
    expect(printParts([])).toEqual([]);
    expect(printHref(["a"], { photo: true, countersign: true })).toBe(
      "/bff/api/v1/certificates/a/print?photo=true&countersign=true",
    );
    expect(registerQuery("transfer", "y", "", "a3")).toBe("?academic_year_id=y&paper=a3");
    expect(registerQuery("transfer", "y", "")).toBe("?academic_year_id=y");
  });
});

describe("school settings for certificates", () => {
  const tenant = {
    id: "t",
    name: "Synthetic Model School",
    version: 4,
    settings: {},
  } as unknown as Parameters<typeof CertificatePaperCard>[0]["tenant"];

  it("FR-FIT-021: saves the printed letterhead with the space it needs", async () => {
    stub.routes["PATCH /bff/api/v1/tenant"] = () => Response.json(tenant);
    renderWithIntl(<CertificatePaperCard tenant={tenant} manage tenantKey={["staff", "tenant"]} />);
    await userEvent.click(screen.getByRole("radio", { name: "Our printed letterhead" }));
    await userEvent.selectOptions(screen.getByLabelText("Empty space at the top"), "50");
    await userEvent.selectOptions(screen.getByLabelText("Bonafide, study and conduct"), "half");
    await userEvent.click(screen.getByRole("button", { name: "Save paper" }));
    await waitFor(() => expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(1));
    const call = stub.callsTo("PATCH /bff/api/v1/tenant")[0];
    expect(call?.headers.get("if-match")).toBe('W/"4"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      certificate_paper: {
        letterhead: "preprinted",
        top_mm: 50,
        bottom_mm: 10,
        small_paper: "half",
      },
    });
  });

  it("FR-FIT-028: carries on from the certificate book until the first one is issued", async () => {
    const number = (certificate_type: "transfer" | "bonafide", can_set_start: boolean) => ({
      certificate_type,
      next_number: 1,
      next_serial: `${certificate_type === "transfer" ? "TC" : "BC"}/2026-27/0001`,
      can_set_start,
    });
    stub.routes["GET /bff/api/v1/certificates/serial-numbers"] = () =>
      Response.json([number("transfer", true), number("bonafide", false)]);
    stub.routes["PUT /bff/api/v1/certificates/serial-numbers"] = () => Response.json([]);
    renderWithIntl(<SerialNumbersCard manage />);
    expect(await screen.findByText("Already in use this year")).toBeVisible();
    const open = screen.getAllByRole("button", { name: "Carry on from our book" });
    expect(open).toHaveLength(1);
    await userEvent.click(open[0] as HTMLElement);
    await userEvent.type(await screen.findByLabelText("First number to use here"), "413");
    await userEvent.click(screen.getByRole("button", { name: "Set this number" }));
    const path = "PUT /bff/api/v1/certificates/serial-numbers";
    await waitFor(() => expect(stub.callsTo(path)).toHaveLength(1));
    expect(JSON.parse(stub.callsTo(path)[0]?.body ?? "{}")).toEqual({
      certificate_type: "transfer",
      next_number: 413,
    });
  });
});
