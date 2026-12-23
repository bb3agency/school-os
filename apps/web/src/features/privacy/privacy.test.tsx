import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { notificationHref } from "@/features/notifications/data";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { setExportPollDelayForTesting } from "@/features/exports/data";
import { expectOneCall, fireTwice } from "@/test/double-submit";
import { expectPollStops, expectPollsThroughTransient, failSecondRead } from "@/test/poll";
import { NoticePdfButton, OutcomePill } from "./parts";
import { ID, NOW, fakeAadhaar, me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { NewRequestScreen, buildRequestSchema, toCreateBody } from "./NewRequestScreen";
import { NoticesScreen, buildNoticeSchema, recordNotice } from "./NoticesScreen";
import { PrivacyContactFooter } from "./PrivacyContactFooter";
import { PrivacySettingsScreen, privacyContactSchema } from "./PrivacySettingsScreen";
import { RequestDetailScreen, canWithdraw, workPatch } from "./RequestDetailScreen";
import { RequestsScreen } from "./RequestsScreen";
import {
  chosenCount,
  letterHref,
  parseTab,
  searchBody,
  type ErasurePlanRow,
  type PrivacyFile,
  type PrivacyNotice,
  type PrivacyRequest,
  type PrivacyRequestRow,
} from "./types";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/privacy/requests",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/** Privacy requests and complaints (R3-1A; FR-DPDP-001..018). Synthetic data only. */
const pm = messages.en.privacy;
const REQUEST = "0192f3a4-0000-7000-8000-00000000e001";
const READ = ["privacy.read"];
const MANAGE = ["privacy.read", "privacy.request.manage", "student.read_basic"];
const DECIDE = [...MANAGE, "privacy.request.decide"];
let stub: BffStub;

function row(extra: Partial<PrivacyRequestRow> = {}): PrivacyRequestRow {
  return {
    id: REQUEST,
    reference: "PR-2026-0001",
    kind: "access",
    subject_kind: "student",
    subject_label: "Synthetica Venkata Sai",
    status: "received",
    received_on: "2026-10-18",
    due_on: "2026-10-25",
    days_left: 4,
    overdue: false,
    ...extra,
  };
}

function detail(extra: Partial<PrivacyRequest> = {}): PrivacyRequest {
  return {
    id: REQUEST,
    reference: "PR-2026-0001",
    kind: "access",
    status: "in_progress",
    subject_kind: "student",
    subject_label: "Synthetica Venkata Sai",
    student_id: ID.student,
    guardian_id: null,
    membership_id: null,
    requester_relationship: "father",
    requester_name: "Synthetica Ramana",
    received_on: "2026-10-18",
    due_on: "2026-10-25",
    days_left: 4,
    overdue: false,
    request_text: "What do you hold about my son?",
    notes: null,
    response_text: null,
    responded_on: null,
    verification_method: "in_person_document",
    verified_at: NOW,
    events: [
      {
        seq: 1,
        event: "logged",
        at: NOW,
        actor_name: "Office Clerk",
        detail: {},
      },
    ],
    links: [],
    report: {
      export_id: "0192f3a4-0000-7000-8000-00000000e101",
      status: "ready",
      created_at: NOW,
      finished_at: NOW,
      expires_at: null,
      error_code: null,
    },
    report_released_at: null,
    nominee: null,
    can_decide: true,
    logged_by_me: false,
    logged_by_name: "Office Clerk",
    decided_at: null,
    decided_by_name: null,
    closed_at: null,
    version: 2,
    ...extra,
  };
}

function plan(): ErasurePlanRow[] {
  return [
    {
      class_key: "ask_history",
      label: "Ask questions and answers",
      outcome: "erasable",
      reason: "Working data the school may erase.",
      count: 12,
      manual_steps: [],
    },
    {
      class_key: "admission_register",
      label: "Admission register",
      outcome: "refused_official_record",
      reason: "The admission register is the school's official record.",
      count: 1,
      manual_steps: [],
    },
    {
      class_key: "fee_receipts",
      label: "Fee receipts",
      outcome: "retention_running",
      reason: "Accounts are kept for eight years.",
      until: "2035-03-31",
      count: 4,
      manual_steps: [],
    },
  ];
}

function staff(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
});

describe("FR-DPDP-005 helpers", () => {
  it("tabs map to statuses and only the tab goes in a URL", () => {
    expect(parseTab("overdue")).toBe("overdue");
    expect(parseTab(["closed"])).toBe("closed");
    expect(parseTab("anything")).toBe("open");
    expect(searchBody("closed", "")).toMatchObject({ status: ["closed", "withdrawn"] });
    expect(searchBody("overdue", "erasure")).toMatchObject({ overdue: true, kind: ["erasure"] });
    expect(letterHref(REQUEST, "acknowledgement")).toBe(
      `/bff/api/v1/privacy/requests/${REQUEST}/letters/acknowledgement`,
    );
  });

  it("counts only the ticked erasable records", () => {
    expect(chosenCount(plan(), ["ask_history", "admission_register"])).toBe(12);
  });

  it("sends only what changed on the notes form", () => {
    const current = { status: "in_progress" as const, verification_method: null, notes: "a" };
    expect(
      workPatch(current, { status: "in_progress", verification_method: "", notes: "a" }),
    ).toEqual({});
    expect(
      workPatch(current, {
        status: "waiting_for_requester",
        verification_method: "staff_sign_in",
        notes: "",
      }),
    ).toEqual({
      status: "waiting_for_requester",
      verification_method: "staff_sign_in",
      notes: null,
    });
  });

  it("the daily reminder opens the requests list", () => {
    expect(notificationHref({ resource_type: "privacy_request_list", resource_id: null })).toBe(
      "/privacy/requests",
    );
  });

  it("checks the privacy contact like the API (target 1-7 days)", () => {
    expect(
      privacyContactSchema.safeParse({
        name: "The Principal",
        phone: "",
        email: "",
        privacy_request_target_days: "8",
      }).success,
    ).toBe(false);
    expect(
      privacyContactSchema.parse({
        name: "The Principal",
        phone: "9876543210",
        email: "",
        privacy_request_target_days: "5",
      }),
    ).toEqual({
      name: "The Principal",
      phone: "9876543210",
      email: null,
      privacy_request_target_days: 5,
    });
  });
});

describe("US-2601 requests and complaints list", () => {
  it("lists requests with days left, overdue in words, and searches by POST", async () => {
    staff(MANAGE);
    stub.routes["POST /bff/api/v1/privacy/requests/search"] = () =>
      page([
        row(),
        row({
          id: "0192f3a4-0000-7000-8000-00000000e002",
          reference: "PR-2026-0002",
          kind: "grievance",
          days_left: -1,
          overdue: true,
        }),
      ]);
    renderWithIntl(<RequestsScreen tab="open" />);
    expect((await screen.findAllByText("PR-2026-0001")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("4 days left").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Overdue by 1 day").length).toBeGreaterThan(0);
    expect(screen.getAllByText(pm.kinds.grievance.label).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: new RegExp(pm.requests.logRequest) })).toHaveAttribute(
      "href",
      expect.stringContaining("/privacy/requests/new"),
    );
    const [call] = stub.callsTo("POST /bff/api/v1/privacy/requests/search");
    expect(call?.url.search).toBe("");
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({
      overdue: false,
      status: ["received", "in_progress", "waiting_for_requester", "decided"],
    });
  });

  it("shows the empty state and hides logging from readers", async () => {
    staff(READ);
    stub.routes["POST /bff/api/v1/privacy/requests/search"] = () => page([]);
    renderWithIntl(<RequestsScreen tab="open" />);
    expect(await screen.findByText(pm.requests.empty.open.title)).toBeInTheDocument();
    expect(screen.getByText(pm.requests.empty.open.body)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: new RegExp(pm.requests.logRequest) })).toBeNull();
  });
});

describe("US-2602 log a request", () => {
  it("says what is missing before sending anything", async () => {
    staff(MANAGE);
    const user = userEvent.setup();
    renderWithIntl(<NewRequestScreen />);
    await user.click(await screen.findByRole("button", { name: pm.new.submit }));
    expect((await screen.findAllByText(pm.validation.chooseKind)).length).toBeGreaterThan(0);
    expect(screen.getAllByText(pm.validation.chooseSubject).length).toBeGreaterThan(0);
    expect(screen.getAllByText(pm.validation.chooseRelationship).length).toBeGreaterThan(0);
    expect(stub.callsTo("POST /bff/api/v1/privacy/requests")).toEqual([]);
  });

  it("refuses an Aadhaar number in what they asked", () => {
    const parsed = buildRequestSchema("2026-10-21").safeParse({
      kind: "access",
      student_id: ID.student,
      requester_relationship: "father",
      received_on: "21/10/2026",
      request_text: `My Aadhaar is ${fakeAadhaar()}`,
    });
    expect(parsed.success).toBe(false);
  });

  it("FR-DPDP-005 refuses before sending what the API refuses (nomination, verification, old date)", () => {
    const base = {
      kind: "access",
      student_id: ID.student,
      membership_id: ID.student,
      requester_relationship: "father",
      received_on: "21/10/2026",
    };
    const issues = (values: Record<string, string>) => {
      const parsed = buildRequestSchema("2026-10-21").safeParse({ ...base, ...values });
      return parsed.success
        ? []
        : parsed.error.issues.map((i) => `${i.path.join(".")}:${i.message}`);
    };
    expect(issues({ kind: "nomination", nominee_name: "N" })).toContain(
      "kind:nominationAdultsOnly",
    );
    expect(issues({ verification_method: "staff_sign_in" })).toContain(
      "verification_method:staffSignInStaffOnly",
    );
    expect(
      issues({ subject_kind: "member", verification_method: "guardian_phone_on_record" }),
    ).toContain("verification_method:guardianPhoneGuardiansOnly");
    expect(issues({ received_on: "19/10/2025" })).toContain("received_on:dateTooOld");
    expect(issues({ received_on: "20/10/2025" })).toEqual([]);
    expect(issues({ subject_kind: "member", verification_method: "staff_sign_in" })).toEqual([]);
    for (const key of [
      "nominationAdultsOnly",
      "staffSignInStaffOnly",
      "guardianPhoneGuardiansOnly",
      "dateTooOld",
    ]) {
      expect(pm.validation).toHaveProperty(key);
    }
  });

  it("builds the body with the chosen subject only", () => {
    const data = buildRequestSchema("2026-10-21").parse({
      kind: "access",
      subject_kind: "student",
      student_id: ID.student,
      guardian_id: ID.guardian,
      requester_relationship: "mother",
      received_on: "20/10/2026",
      verification_method: "not_checked",
    });
    expect(toCreateBody(data)).toEqual({
      kind: "access",
      subject: { student_id: ID.student },
      requester_relationship: "mother",
      received_on: "2026-10-20",
    });
  });

  it("a person in the staff register is a subject of their own (FR-STF-041, FR-STF-046)", () => {
    const schema = buildRequestSchema("2026-10-21");
    const base = {
      kind: "access",
      subject_kind: "staff",
      staff_member_id: ID.student,
      requester_relationship: "self",
      received_on: "20/10/2026",
    };
    expect(toCreateBody(schema.parse({ ...base, verification_method: "not_checked" }))).toEqual({
      kind: "access",
      subject: { staff_member_id: ID.student },
      requester_relationship: "self",
      received_on: "2026-10-20",
    });
    for (const method of ["staff_sign_in", "guardian_phone_on_record"]) {
      expect(schema.safeParse({ ...base, verification_method: method }).success).toBe(false);
    }
    expect(schema.safeParse({ ...base, staff_member_id: "" }).success).toBe(false);
  });

  it("logs a request found by a student search and offers the acknowledgement", async () => {
    staff(MANAGE);
    stub.routes["POST /bff/api/v1/students/search"] = () =>
      page([
        {
          id: ID.student,
          display_name: "Synthetica Venkata Sai",
          admission_no: "A-1",
          class_section: "IX-A",
          section_id: ID.section,
          status: "active",
          match: { field: "name", score: 1 },
        },
      ]);
    stub.routes["POST /bff/api/v1/privacy/requests"] = () =>
      Response.json(detail({ status: "received" }), { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<NewRequestScreen />);
    await user.click(await screen.findByRole("radio", { name: new RegExp(pm.kinds.access.label) }));
    await user.type(screen.getByRole("combobox", { name: pm.new.subject.searchLabel }), "Synth");
    await user.click(await screen.findByRole("option", { name: /Synthetica Venkata Sai/ }));
    await user.selectOptions(screen.getByLabelText(pm.new.relationship), "father");
    await user.click(screen.getByRole("button", { name: pm.new.submit }));
    expect(
      await screen.findByText(pm.new.savedTitle.replace("{reference}", "PR-2026-0001")),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: pm.new.printAcknowledgement })).toHaveAttribute(
      "href",
      letterHref(REQUEST, "acknowledgement"),
    );
    const [search] = stub.callsTo("POST /bff/api/v1/students/search");
    expect(search?.url.search).toBe("");
    const [call] = stub.callsTo("POST /bff/api/v1/privacy/requests");
    expect(call?.headers.get("idempotency-key")).toBeTruthy();
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({
      kind: "access",
      subject: { student_id: ID.student },
      requester_relationship: "father",
    });
  });

  it("FR-DDA-513: leaving asks once a request is being taken down, and not after it is saved", async () => {
    const asks = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    staff(MANAGE);
    stub.routes["POST /bff/api/v1/students/search"] = () =>
      page([
        {
          id: ID.student,
          display_name: "Synthetica Venkata Sai",
          admission_no: "A-1",
          class_section: "IX-A",
          section_id: ID.section,
          status: "active",
          match: { field: "name", score: 1 },
        },
      ]);
    stub.routes["POST /bff/api/v1/privacy/requests"] = () =>
      Response.json(detail({ status: "received" }), { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<NewRequestScreen />);
    await screen.findByRole("button", { name: pm.new.submit });
    expect(asks()).toBe(false);
    await user.click(screen.getByRole("radio", { name: new RegExp(pm.kinds.access.label) }));
    await user.type(screen.getByRole("textbox", { name: pm.new.requestText }), "Synthetic ask");
    expect(asks()).toBe(true);
    await user.type(screen.getByRole("combobox", { name: pm.new.subject.searchLabel }), "Synth");
    await user.click(await screen.findByRole("option", { name: /Synthetica Venkata Sai/ }));
    await user.selectOptions(screen.getByLabelText(pm.new.relationship), "father");
    await user.click(screen.getByRole("button", { name: pm.new.submit }));
    await screen.findByText(pm.new.savedTitle.replace("{reference}", "PR-2026-0001"));
    expect(asks()).toBe(false);
  });
});

describe("US-2604 releasing an access report", () => {
  it("is disabled for the person who logged it, with the reason", async () => {
    staff(DECIDE);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ logged_by_me: true, can_decide: false }));
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    const release = await screen.findByRole("button", { name: pm.access.release });
    expect(release).toBeDisabled();
    expect(screen.getByText(pm.detail.someoneElse.release)).toBeInTheDocument();
  });

  it("another decider releases it after the consequence line", async () => {
    staff(DECIDE);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () => Response.json(detail());
    stub.routes[`POST /bff/api/v1/privacy/requests/${REQUEST}/report/release`] = () =>
      Response.json(detail({ report_released_at: NOW }));
    const user = userEvent.setup();
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    await user.click(await screen.findByRole("button", { name: pm.access.release }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(pm.access.releaseConsequence)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: pm.access.release }));
    await waitFor(() =>
      expect(
        stub.callsTo(`POST /bff/api/v1/privacy/requests/${REQUEST}/report/release`),
      ).toHaveLength(1),
    );
  });

  it("hides the release from people without the decide permission", async () => {
    staff(MANAGE);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ can_decide: false }));
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect((await screen.findAllByText(pm.detail.decideRole)).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: pm.access.release })).toBeNull();
  });
});

describe("US-2606 erasure plan", () => {
  it("offers checkboxes only on erasable rows and names the count", async () => {
    staff(DECIDE);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "erasure", report: null }));
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}/erasure-plan`] = () =>
      Response.json({ request_id: REQUEST, rows: plan() });
    const user = userEvent.setup();
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect((await screen.findAllByText("Admission register")).length).toBeGreaterThan(0);
    const boxes = screen.getAllByRole("checkbox", { name: /Erase / });
    expect(new Set(boxes.map((box) => box.getAttribute("aria-label")))).toEqual(
      new Set(["Erase Ask questions and answers"]),
    );
    expect(screen.getAllByText(pm.erasure.outcome.refused_official_record).length).toBeGreaterThan(
      0,
    );
    // The date is its own nowrap piece inside the chip (FR-QA5-162): match the chip's words.
    const chip = (_: string, el: Element | null) =>
      el?.classList.contains("num") === true && el.textContent === "Kept until 31/03/2035";
    expect(screen.getAllByText(chip).length).toBeGreaterThan(0);
    // On phones each tick says "Erase" beside it (the column header is not shown there).
    for (const box of screen.getAllByRole("checkbox")) {
      expect(box.closest("label")).toHaveTextContent(pm.erasure.colTick);
    }
    const erase = screen.getByRole("button", { name: pm.erasure.erase });
    expect(erase).toBeDisabled();
    await user.click(boxes[0] as HTMLElement);
    expect(erase).toBeEnabled();
    await user.click(erase);
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(/12 records in 1 kind of record will be erased for good/),
    ).toBeInTheDocument();
  });
});

describe("links a privacy reader is not offered (they would refuse)", () => {
  const AUDITOR = ["privacy.read"];

  it("FR-DDA-362: record classes link to the retention settings only for who may open them", async () => {
    stub.routes["GET /bff/api/v1/privacy/record-classes"] = () => Response.json({ data: [] });
    const retention = messages.en.privacy.recordClasses.retentionLink;
    staff(AUDITOR);
    const first = renderWithIntl(<PrivacySettingsScreen />);
    await screen.findByRole("heading", { name: messages.en.privacy.recordClasses.title });
    expect(screen.queryByRole("link", { name: retention })).toBeNull();
    first.unmount();

    staff([...AUDITOR, "tenant.settings.manage"]);
    renderWithIntl(<PrivacySettingsScreen />);
    expect(await screen.findByRole("link", { name: retention })).toHaveAttribute(
      "href",
      "/settings/retention",
    );
  });

  it("FR-DDA-363: a linked correction request opens only for who may read it", async () => {
    const links: PrivacyRequest["links"] = [
      { link_kind: "change_request", target_id: ID.doc, created_at: NOW, status: "pending" },
    ];
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "correction", report: null, links }));
    const name = messages.en.privacy.correction.changeRequest;
    staff(AUDITOR);
    const first = renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect(await screen.findByText(name)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name })).toBeNull();
    first.unmount();

    staff([...AUDITOR, "student.identity_change.request"]);
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect(await screen.findByRole("link", { name })).toHaveAttribute(
      "href",
      `/change-requests/${ID.doc}`,
    );
  });
});

describe("FR-DPDP-004 privacy contact in the footer", () => {
  it("shows the contact when set and nothing otherwise", () => {
    const first = renderWithIntl(
      <PrivacyContactFooter contact={{ name: "The Principal", phone: "9876543210" }} />,
    );
    expect(screen.getByText(pm.footer.label)).toBeInTheDocument();
    expect(screen.getByText("The Principal · 9876543210")).toBeInTheDocument();
    first.unmount();
    renderWithIntl(<PrivacyContactFooter contact={null} />);
    expect(screen.queryByText(pm.footer.label)).toBeNull();
  });
});

describe("FR-DPDP-026 a consent withdrawal request records the withdrawal (Q3)", () => {
  const PURPOSE = "0192f3a4-0000-7000-8000-0000000003c1";
  const withdrawCall = `POST /bff/api/v1/privacy/requests/${REQUEST}/consent-withdrawal`;
  const consentsCall = `GET /bff/api/v1/students/${ID.student}/consents`;
  const purposeState = (state: "given" | "not_given") => ({
    purpose_id: PURPOSE,
    key: "website_photos",
    label_en: "Photos on the school website",
    active: true,
    form_version: 1,
    answer: state === "given" ? ("given" as const) : ("withdrawn" as const),
    state,
    current: null,
  });

  it("records the withdrawal of an agreed purpose and shows the link", async () => {
    staff([...MANAGE, "consent.record"]);
    let links: PrivacyRequest["links"] = [];
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "consent_withdrawal", report: null, links }));
    stub.routes[consentsCall] = () =>
      Response.json({ student_id: ID.student, purposes: [purposeState("given")], version: 1 });
    stub.routes[withdrawCall] = () => {
      links = [{ link_kind: "consent", target_id: ID.doc, created_at: NOW, status: null }];
      return Response.json(detail({ kind: "consent_withdrawal", report: null, links }));
    };
    const user = userEvent.setup();
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect(await screen.findByText(pm.consentWithdrawal.none)).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: pm.consentWithdrawal.record }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: pm.consentWithdrawal.record }));
    await waitFor(() => expect(stub.callsTo(withdrawCall)).toHaveLength(1));
    expect(JSON.parse(stub.callsTo(withdrawCall)[0]?.body ?? "{}")).toEqual({
      purpose_id: PURPOSE,
      relationship: "father",
      decided_on: "2026-10-18",
    });
    await waitFor(() => expect(screen.queryByText(pm.consentWithdrawal.none)).toBeNull());
  });

  it("offers nothing without consent.record, before the check, or with nothing agreed", async () => {
    staff(MANAGE);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "consent_withdrawal", report: null }));
    const first = renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect(await screen.findByText(pm.consentWithdrawal.recordRole)).toBeInTheDocument();
    expect(stub.callsTo(consentsCall)).toHaveLength(0);
    first.unmount();

    staff([...MANAGE, "consent.record"]);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(
        detail({ kind: "consent_withdrawal", report: null, verification_method: null }),
      );
    const second = renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect(await screen.findByText(pm.consentWithdrawal.verifyFirst)).toBeInTheDocument();
    second.unmount();

    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "consent_withdrawal", report: null }));
    stub.routes[consentsCall] = () =>
      Response.json({ student_id: ID.student, purposes: [purposeState("not_given")], version: 1 });
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect(await screen.findByText(pm.consentWithdrawal.nothingGiven)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: pm.consentWithdrawal.record })).toBeNull();
  });
});

describe("D60 FR-DPDP-005 mark a request as withdrawn", () => {
  const withdrawCall = `PATCH /bff/api/v1/privacy/requests/${REQUEST}`;
  const can = (permissions: readonly string[]) => (permission: string) =>
    permissions.includes(permission);

  it("is offered only while open, not decided, and with privacy.request.manage", () => {
    for (const status of ["received", "in_progress", "waiting_for_requester"] as const) {
      expect(canWithdraw({ status }, can(MANAGE))).toBe(true);
      expect(canWithdraw({ status }, can(READ))).toBe(false);
    }
    for (const status of ["decided", "closed", "withdrawn"] as const) {
      expect(canWithdraw({ status }, can(DECIDE))).toBe(false);
    }
  });

  it("hides the button from readers and on decided or withdrawn requests", async () => {
    staff(READ);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "other", report: null }));
    const first = renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect(await screen.findByText(pm.detail.requestTitle)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: pm.withdraw.action })).toBeNull();
    first.unmount();

    staff(MANAGE);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "other", report: null, status: "decided" }));
    const second = renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect(await screen.findByText(pm.detail.requestTitle)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: pm.withdraw.action })).toBeNull();
    second.unmount();

    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "other", report: null, status: "withdrawn" }));
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect(await screen.findByText(pm.detail.requestTitle)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: pm.withdraw.action })).toBeNull();
  });

  it("confirms, sends status withdrawn with If-Match, and reloads the request", async () => {
    staff(MANAGE);
    let status: PrivacyRequest["status"] = "in_progress";
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "other", report: null, status }));
    stub.routes[withdrawCall] = () => {
      status = "withdrawn";
      return Response.json(detail({ kind: "other", report: null, status, version: 3 }));
    };
    const user = userEvent.setup();
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    await user.click(await screen.findByRole("button", { name: pm.withdraw.action }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(pm.withdraw.consequence)).toBeInTheDocument();
    expect(stub.callsTo(withdrawCall)).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: pm.withdraw.confirm }));
    await waitFor(() => expect(stub.callsTo(withdrawCall)).toHaveLength(1));
    const call = stub.callsTo(withdrawCall)[0];
    expect(call?.headers.get("If-Match")).toBe('W/"2"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ status: "withdrawn" });
    // Refreshed: the request now shows as withdrawn and the button is gone.
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: pm.withdraw.action })).toBeNull(),
    );
    expect(screen.getAllByText(pm.status.withdrawn).length).toBeGreaterThan(0);
  });

  it("explains a 409 request_decided and a 412 in the dialog", async () => {
    staff(MANAGE);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "other", report: null }));
    stub.routes[withdrawCall] = () => problem(409, "request_decided");
    const user = userEvent.setup();
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    await user.click(await screen.findByRole("button", { name: pm.withdraw.action }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: pm.withdraw.confirm }));
    expect(await within(dialog).findByText(pm.errors.request_decided.title)).toBeInTheDocument();

    stub.routes[withdrawCall] = () => problem(412, "precondition_failed");
    await user.click(within(dialog).getByRole("button", { name: pm.withdraw.confirm }));
    expect(
      await within(dialog).findByText(messages.en.errors.api.precondition_failed.title),
    ).toBeInTheDocument();
  });
});

describe("YP-03 FR-DPDP-016 withdrawing an access, erasure or complaint request", () => {
  const withdrawCall = `PATCH /bff/api/v1/privacy/requests/${REQUEST}`;
  const NOTE = "The father phoned on 9 Nov and asked us to stop; confirmed by callback.";

  it.each(["access", "erasure", "grievance"] as const)(
    "%s: says a fresh sign-in is needed, requires the note and sends it",
    async (kind) => {
      staff(MANAGE);
      stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
        Response.json(detail({ kind, report: null }));
      stub.routes[withdrawCall] = () =>
        Response.json(detail({ kind, report: null, status: "withdrawn", version: 3 }));
      const user = userEvent.setup();
      renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
      await user.click(await screen.findByRole("button", { name: pm.withdraw.action }));
      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).getByText(messages.en.common.stepUpNote)).toBeInTheDocument();
      expect(within(dialog).getByText(pm.withdrawNote.body)).toBeInTheDocument();
      await user.click(within(dialog).getByRole("button", { name: pm.withdraw.confirm }));
      expect(stub.callsTo(withdrawCall)).toHaveLength(0);
      await user.type(within(dialog).getByLabelText(pm.withdrawNote.label), NOTE);
      await user.click(within(dialog).getByRole("button", { name: pm.withdraw.confirm }));
      await waitFor(() => expect(stub.callsTo(withdrawCall)).toHaveLength(1));
      expect(JSON.parse(stub.callsTo(withdrawCall)[0]?.body ?? "{}")).toEqual({
        status: "withdrawn",
        withdrawal_note: NOTE,
      });
    },
  );

  it("does not offer it to the person who logged a complaint", async () => {
    staff(MANAGE);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ kind: "grievance", report: null, logged_by_me: true }));
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    expect(await screen.findByRole("button", { name: pm.withdraw.action })).toBeDisabled();
    expect(screen.getByText(pm.withdrawNote.someoneElse)).toBeInTheDocument();
  });
});

describe("D60 FR-DPDP-003 the notice-issue dialog's optional PDF", () => {
  const FILE = "0192f3a4-0000-7000-8000-00000000e201";
  const notice: PrivacyNotice = {
    id: "0192f3a4-0000-7000-8000-00000000e301",
    template_key: "notice_parents",
    template_version: "1.0",
    audience: "parents",
    language: "en",
    issued_on: "2026-10-20",
    channel: "paper",
    document_id: null,
    recorded_by_name: "Office Clerk",
    recorded_at: NOW,
  };
  const file = (status: PrivacyFile["status"]): PrivacyFile => ({
    export_id: FILE,
    status,
    error_code: null,
    created_at: NOW,
    finished_at: status === "ready" ? NOW : null,
    expires_at: null,
  });

  it("reads the tick as a boolean", () => {
    const base = {
      template_key: "notice_parents",
      template_version: "1.0",
      issued_on: "20/10/2026",
      channel: "paper",
    };
    const ticked = buildNoticeSchema("2026-10-21").safeParse({ ...base, make_pdf: "on" });
    expect(ticked.success && ticked.data.make_pdf).toBe(true);
    const plain = buildNoticeSchema("2026-10-21").safeParse(base);
    expect(plain.success && plain.data.make_pdf).toBe(false);
  });

  it("keeps the recorded notice when the PDF request fails", async () => {
    const plain = await recordNotice(() => Promise.resolve(notice), null);
    expect(plain).toEqual({ notice, pdfAsked: false, file: null, pdfError: undefined });
    const made = await recordNotice(
      () => Promise.resolve(notice),
      () => Promise.resolve(file("queued")),
    );
    expect(made.file?.export_id).toBe(FILE);
    const failure = new Error("offline");
    const failed = await recordNotice(
      () => Promise.resolve(notice),
      () => Promise.reject(failure),
    );
    expect(failed).toEqual({ notice, pdfAsked: true, file: null, pdfError: failure });
    // A notice that was not recorded asks for no PDF at all.
    const pdf = vi.fn(() => Promise.resolve(file("queued")));
    await expect(recordNotice(() => Promise.reject(failure), pdf)).rejects.toBe(failure);
    expect(pdf).not.toHaveBeenCalled();
  });

  function noticeRoutes() {
    stub.routes["GET /bff/api/v1/privacy/templates"] = () =>
      Response.json([
        {
          key: "notice_parents",
          template_version: "1.0",
          audience: "parents",
          languages: ["en"],
          placeholders: [],
          unfilled: [],
          last_issued_version: null,
          newer_version_available: false,
        },
      ]);
    stub.routes["GET /bff/api/v1/privacy/notices"] = () => Response.json([]);
    stub.routes["POST /bff/api/v1/privacy/notices"] = () => Response.json(notice, { status: 201 });
    stub.routes["POST /bff/api/v1/privacy/templates/notice_parents/pdf"] = () =>
      Response.json(file("queued"), { status: 202 });
    stub.routes[`GET /bff/api/v1/privacy/files/${FILE}`] = () => Response.json(file("ready"));
  }

  async function recordWith(tick: boolean) {
    const user = userEvent.setup();
    renderWithIntl(<NoticesScreen />);
    await user.click(await screen.findByRole("button", { name: pm.notices.record }));
    const dialog = await screen.findByRole("dialog");
    await user.selectOptions(within(dialog).getByLabelText(pm.notices.fieldChannel), "paper");
    if (tick) await user.click(within(dialog).getByRole("checkbox", { name: /PDF/ }));
    await user.click(within(dialog).getByRole("button", { name: pm.notices.recordConfirm }));
    return dialog;
  }

  it("records the notice, asks for its PDF and offers the download when ready", async () => {
    staff(MANAGE);
    noticeRoutes();
    const dialog = await recordWith(true);
    expect(await within(dialog).findByText(pm.notices.recordedTitle)).toBeInTheDocument();
    expect(stub.callsTo("POST /bff/api/v1/privacy/notices")).toHaveLength(1);
    expect(stub.callsTo("POST /bff/api/v1/privacy/templates/notice_parents/pdf")).toHaveLength(1);
    expect(
      await within(dialog).findByRole("button", { name: new RegExp(pm.pdf.download) }),
    ).toBeInTheDocument();
  });

  it("asks for no PDF when the box is not ticked", async () => {
    staff(MANAGE);
    noticeRoutes();
    const dialog = await recordWith(false);
    expect(await within(dialog).findByText(pm.notices.recordedBody)).toBeInTheDocument();
    expect(stub.callsTo("POST /bff/api/v1/privacy/notices")).toHaveLength(1);
    expect(stub.callsTo("POST /bff/api/v1/privacy/templates/notice_parents/pdf")).toHaveLength(0);
  });

  it("says when the PDF could not be asked for, and offers to make it", async () => {
    staff(MANAGE);
    noticeRoutes();
    stub.routes["POST /bff/api/v1/privacy/templates/notice_parents/pdf"] = () =>
      problem(409, "conflict");
    const dialog = await recordWith(true);
    expect(await within(dialog).findByText(pm.notices.recordedTitle)).toBeInTheDocument();
    expect(within(dialog).getByText(messages.en.errors.api.conflict.title)).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: new RegExp(pm.pdf.make) }),
    ).toBeInTheDocument();
  });
});

describe("the notes form saves once per submit (XP-02, FR-DPDP-006)", () => {
  it("two synchronous submits send one PATCH", async () => {
    staff(MANAGE);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () => Response.json(detail());
    stub.routes[`PATCH /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ notes: "Called the father.", version: 3 }));
    const user = userEvent.setup();
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    const notes = await screen.findByLabelText(pm.work.notes);
    await user.type(notes, "Called the father.");
    const form = notes.closest("form");
    expect(form).not.toBeNull();
    act(() => {
      fireEvent.submit(form!);
      fireEvent.submit(form!);
    });
    const key = `PATCH /bff/api/v1/privacy/requests/${REQUEST}`;
    await waitFor(() => expect(stub.callsTo(key)).toHaveLength(1));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(stub.callsTo(key)).toHaveLength(1);
  });
});

describe("after an erasure the requests list is read again (XP-04, FR-DPDP-012)", () => {
  it("the list on the same page shows the decided status", async () => {
    staff(DECIDE);
    let decided = false;
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(
        detail({ kind: "erasure", report: null, ...(decided ? { status: "decided" } : {}) }),
      );
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}/erasure-plan`] = () =>
      Response.json({ request_id: REQUEST, rows: plan() });
    stub.routes["POST /bff/api/v1/privacy/requests/search"] = () =>
      page([row({ kind: "erasure", ...(decided ? { status: "decided" } : {}) })]);
    stub.routes[`POST /bff/api/v1/privacy/requests/${REQUEST}/erasure`] = () => {
      decided = true;
      return Response.json({
        request_id: REQUEST,
        erased: [{ class_key: "ask_history", count: 12 }],
        manual_steps: [],
      });
    };
    const user = userEvent.setup();
    renderWithIntl(
      <>
        <RequestsScreen tab="open" />
        <RequestDetailScreen requestId={REQUEST} />
      </>,
    );
    const box = await screen.findByRole("checkbox", { name: "Erase Ask questions and answers" });
    await waitFor(() =>
      expect(stub.callsTo("POST /bff/api/v1/privacy/requests/search")).toHaveLength(1),
    );
    await user.click(box);
    await user.click(screen.getByRole("button", { name: pm.erasure.erase }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: pm.erasure.erase }));
    expect(await screen.findByText(pm.erasure.doneTitle)).toBeInTheDocument();
    await waitFor(() =>
      expect(stub.callsTo("POST /bff/api/v1/privacy/requests/search").length).toBeGreaterThan(1),
    );
  });
});

describe("the access report is built once per click (XP-02, FR-DPDP-008)", () => {
  it("two synchronous clicks send one POST", async () => {
    staff(MANAGE);
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ report: null }));
    stub.routes[`POST /bff/api/v1/privacy/requests/${REQUEST}/report`] = () =>
      Response.json(detail(), { status: 202 });
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    const build = await screen.findByRole("button", { name: pm.access.build });
    act(() => {
      fireEvent.click(build);
      fireEvent.click(build);
    });
    const key = `POST /bff/api/v1/privacy/requests/${REQUEST}/report`;
    await waitFor(() => expect(stub.callsTo(key)).toHaveLength(1));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(stub.callsTo(key)).toHaveLength(1);
  });
});

describe("a notice PDF is asked for once per click (XP-05, FR-DPDP-003)", () => {
  it("two synchronous clicks send one POST", async () => {
    staff(MANAGE);
    const queued: PrivacyFile = {
      export_id: "0192f3a4-0000-7000-8000-00000000e202",
      status: "queued",
      error_code: null,
      created_at: NOW,
      finished_at: null,
      expires_at: null,
    };
    stub.routes["POST /bff/api/v1/privacy/templates/notice_parents/pdf"] = () =>
      Response.json(queued, { status: 202 });
    stub.routes[`GET /bff/api/v1/privacy/files/${queued.export_id}`] = () => Response.json(queued);
    renderWithIntl(<NoticePdfButton templateKey="notice_parents" label="Notice to parents" />);
    fireTwice(screen.getByRole("button", { name: new RegExp(pm.pdf.make) }), "click");
    await expectOneCall(stub, "POST /bff/api/v1/privacy/templates/notice_parents/pdf");
  });
});

describe("privacy file and access report polls (XB-07, XO-08, FR-DPDP-003, FR-DPDP-006)", () => {
  const cases = [
    ["keep asking after a transient failure (503), passively", 503, false],
    ["stop asking after a failure asking again does not fix (404)", 404, true],
  ] as const;

  it.each(cases)("the access report on a request: %s", async (_name, status, stops) => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    setExportPollDelayForTesting(() => 1000);
    try {
      staff(READ);
      const route = `GET /bff/api/v1/privacy/requests/${REQUEST}`;
      const shown = detail();
      const report = { ...shown.report!, status: "running" as const, finished_at: null };
      failSecondRead(stub, route, () => Response.json({ ...shown, report }), status, stops);
      renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
      if (stops) await expectPollStops(stub, route, 1000);
      else await expectPollsThroughTransient(stub, route, 1000);
    } finally {
      setExportPollDelayForTesting(null);
      vi.useRealTimers();
    }
  });

  it.each(cases)("a notice PDF being made: %s", async (_name, status, stops) => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    setExportPollDelayForTesting(() => 1000);
    try {
      staff(MANAGE);
      const queued: PrivacyFile = {
        export_id: "0192f3a4-0000-7000-8000-00000000e203",
        status: "queued",
        error_code: null,
        created_at: NOW,
        finished_at: null,
        expires_at: null,
      };
      stub.routes["POST /bff/api/v1/privacy/templates/notice_parents/pdf"] = () =>
        Response.json(queued, { status: 202 });
      const route = `GET /bff/api/v1/privacy/files/${queued.export_id}`;
      failSecondRead(stub, route, () => Response.json(queued), status, stops);
      renderWithIntl(<NoticePdfButton templateKey="notice_parents" label="Notice to parents" />);
      fireEvent.click(screen.getByRole("button", { name: new RegExp(pm.pdf.make) }));
      if (stops) await expectPollStops(stub, route, 1000);
      else await expectPollsThroughTransient(stub, route, 1000);
    } finally {
      setExportPollDelayForTesting(null);
      vi.useRealTimers();
    }
  });
});

describe("someone else changed the request (web audit A2, FR-UX-AUD-018)", () => {
  it("Reload reads the stored version, so the next save is accepted", async () => {
    staff(MANAGE);
    let version = 2;
    stub.routes[`GET /bff/api/v1/privacy/requests/${REQUEST}`] = () =>
      Response.json(detail({ version }));
    const PATCH = `PATCH /bff/api/v1/privacy/requests/${REQUEST}`;
    stub.routes[PATCH] = () => {
      version = 5;
      return problem(412, "precondition_failed");
    };
    const user = userEvent.setup();
    renderWithIntl(<RequestDetailScreen requestId={REQUEST} />);
    await user.type(await screen.findByLabelText(pm.work.notes), "First note.");
    await user.click(screen.getByRole("button", { name: pm.work.save }));
    await user.click(await screen.findByRole("button", { name: pm.work.reload }));
    await waitFor(() => expect(screen.getByLabelText(pm.work.notes)).toHaveValue(""));
    stub.routes[PATCH] = () => Response.json(detail({ version: 6 }));
    await user.type(screen.getByLabelText(pm.work.notes), "Second note.");
    await user.click(screen.getByRole("button", { name: pm.work.save }));
    await waitFor(() => expect(stub.callsTo(PATCH)).toHaveLength(2));
    expect(stub.callsTo(PATCH)[1]?.headers.get("If-Match")).toBe('W/"5"');
  });
});

describe("erasure plan outcome (FR-QA5-162)", () => {
  it("keeps the retention date in one piece when the chip wraps", () => {
    renderWithIntl(
      <OutcomePill
        row={{
          class_key: "daily_attendance",
          label: "Daily attendance",
          outcome: "retention_running",
          count: 180,
          reason: "Kept until the end of the retention period.",
          until: "2029-04-30",
        }}
      />,
    );
    const date = screen.getByText("30/04/2029");
    expect(date).toHaveClass("whitespace-nowrap");
    expect(date.parentElement).toHaveTextContent("Kept until 30/04/2029");
  });
});
