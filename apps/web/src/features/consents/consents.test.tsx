import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { registerStepUpHandler } from "@/lib/bff/step-up";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { expectOneCall, fireTwice } from "@/test/double-submit";
import { buildDecisionSchema, StudentConsentsPanel } from "./StudentConsentsPanel";
import { ID, me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { ConsentsScreen } from "./ConsentsScreen";
import { PurposesScreen, purposeKey, versionWarning } from "./PurposesScreen";
import { formsHref, nextDecisions, type Purpose, type PurposeList } from "./types";
import { duplicateLandmarks } from "@/test/landmarks";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/settings/consent-purposes",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * Consent purposes and the consent register (ADR-0049; US-2601, US-2603; FR-DPDP-020..026).
 * Synthetic data only.
 */
const cm = messages.en.consents;
const PURPOSE = "0192f3a4-0000-7000-8000-00000000c0a1";
const SECTION = "0192f3a4-0000-7000-8000-00000000a9a1";
let stub: BffStub;
let unregister: (() => void) | undefined;

function purpose(extra: Partial<Purpose> = {}): Purpose {
  return {
    id: PURPOSE,
    key: "website_photos",
    label_en: "Photos on the school website",
    label_te: null,
    description: "Class photos on the school's public website, kept for one academic year.",
    active: true,
    answered: 12,
    current_version_answered: true,
    form_version: 2,
    suggested_key: "website_photos",
    version: 4,
    ...extra,
  };
}

function list(extra: Partial<PurposeList> = {}): PurposeList {
  return {
    data: [purpose()],
    suggestions: [
      {
        key: "website_photos",
        label_en: "Photos on the school website",
        label_te: null,
        description: "Class photos on the website.",
        enabled: true,
      },
      {
        key: "whatsapp_group",
        label_en: "The class WhatsApp group",
        label_te: null,
        description: "Adding a parent's number to the class group.",
        enabled: false,
      },
    ],
    ...extra,
  };
}

function setMe(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([]);
  stub.routes["GET /bff/api/v1/classes"] = () => page([]);
  stub.routes["GET /bff/api/v1/sections"] = () => page([]);
});
afterEach(() => {
  unregister?.();
  unregister = undefined;
  uninstallBffStub();
});

describe("FR-DPDP-021 decisions offered and print links", () => {
  it("withdrawal only after agreement; never back to the form after a decision", () => {
    expect(nextDecisions("not_answered")).toEqual(["pending", "given", "refused"]);
    expect(nextDecisions("pending")).toEqual(["pending", "given", "refused"]);
    expect(nextDecisions("given")).toEqual(["given", "refused", "withdrawn"]);
    expect(nextDecisions("refused")).toEqual(["given", "refused"]);
  });

  it("print views carry ids and codes only", () => {
    expect(formsHref({ sectionId: SECTION }, { onlyUnanswered: true })).toBe(
      `/bff/api/v1/consents/forms?section_id=${SECTION}&only_unanswered=true`,
    );
    expect(formsHref({ studentId: ID.student }, { language: "te" })).toBe(
      `/bff/api/v1/consents/forms?student_id=${ID.student}&language=te`,
    );
  });

  it("warns about a new form version only when the current one was answered", () => {
    expect(versionWarning(purpose())).toEqual({ next: 3, current: 2 });
    expect(versionWarning(purpose({ current_version_answered: false }))).toBeNull();
  });
});

describe("US-2601 consent purposes", () => {
  it("editing an answered purpose says it makes the next version of the form", async () => {
    setMe(["tenant.settings.manage", "consent.read"]);
    stub.routes["GET /bff/api/v1/consent-purposes"] = () => Response.json(list());
    const user = userEvent.setup();
    renderWithIntl(<PurposesScreen />);
    await user.click(await screen.findByRole("button", { name: cm.purposes.edit }));
    const dialog = screen.getByRole("dialog", { name: cm.purposes.editTitle });
    expect(
      within(dialog).getAllByText(
        "This makes version 3 of the form; earlier answers stay with version 2.",
      ).length,
    ).toBeGreaterThan(0);
  });

  it("a purpose nobody answered yet carries no version warning", async () => {
    setMe(["tenant.settings.manage"]);
    stub.routes["GET /bff/api/v1/consent-purposes"] = () =>
      Response.json(list({ data: [purpose({ current_version_answered: false, answered: 0 })] }));
    const user = userEvent.setup();
    renderWithIntl(<PurposesScreen />);
    await user.click(await screen.findByRole("button", { name: cm.purposes.edit }));
    const dialog = screen.getByRole("dialog", { name: cm.purposes.editTitle });
    expect(within(dialog).queryByText(cm.purposes.versionWarningTitle)).toBeNull();
  });

  it("staff who record answers see purposes read-only", async () => {
    setMe(["consent.record"]);
    stub.routes["GET /bff/api/v1/consent-purposes"] = () => Response.json(list());
    renderWithIntl(<PurposesScreen />);
    expect(await screen.findByText(cm.purposes.readOnlyTitle)).toBeInTheDocument();
    expect(await screen.findAllByText("Photos on the school website")).not.toHaveLength(0);
    expect(screen.queryByRole("button", { name: cm.purposes.add })).toBeNull();
    expect(screen.queryByRole("button", { name: cm.purposes.edit })).toBeNull();
    // WA-03 (axe landmark-unique): no two landmarks share a role and a name.
    expect(await duplicateLandmarks()).toEqual([]);
  });

  it("without a consent permission nothing is loaded", async () => {
    setMe(["student.read_basic"]);
    renderWithIntl(<PurposesScreen />);
    expect(await screen.findByText(cm.purposes.noPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/consent-purposes")).toEqual([]);
  });

  it("428: using a suggestion asks to confirm it's you and sends the same request again", async () => {
    setMe(["tenant.settings.manage"]);
    stub.routes["GET /bff/api/v1/consent-purposes"] = () => Response.json(list());
    let attempts = 0;
    stub.routes["POST /bff/api/v1/consent-purposes"] = () => {
      attempts += 1;
      return attempts === 1
        ? problem(428, "step_up_required", { step_up_url: "/bff/auth/step-up?next=%2F" })
        : Response.json(purpose({ id: "0192f3a4-0000-7000-8000-00000000c0a2" }), { status: 201 });
    };
    const prompt = vi.fn(async () => true);
    unregister = registerStepUpHandler("staff", prompt);
    const user = userEvent.setup();
    renderWithIntl(<PurposesScreen />);
    await user.click(
      await screen.findByRole("button", {
        name: `${cm.purposes.enable}: The class WhatsApp group`,
      }),
    );
    await waitFor(() => expect(stub.callsTo("POST /bff/api/v1/consent-purposes")).toHaveLength(2));
    expect(prompt).toHaveBeenCalledTimes(1);
    const [first, second] = stub.callsTo("POST /bff/api/v1/consent-purposes");
    expect(second?.headers.get("idempotency-key")).toBe(first?.headers.get("idempotency-key"));
    expect(JSON.parse(second?.body ?? "{}")).toEqual({ suggested_key: "whatsapp_group" });
  });
});

describe("US-2603 consent register summary", () => {
  it("shows agreed counts per purpose and asks for a section before printing", async () => {
    setMe(["consent.read"]);
    stub.routes["GET /bff/api/v1/consent-purposes"] = () => Response.json(list());
    stub.routes["GET /bff/api/v1/consents/summary"] = () =>
      Response.json({
        purposes: [
          {
            purpose_id: PURPOSE,
            key: "website_photos",
            label_en: "Photos on the school website",
            totals: {
              total: 1284,
              given: 642,
              refused: 300,
              pending: 100,
              withdrawn: 2,
              not_answered: 240,
            },
            sections: [
              {
                section_id: SECTION,
                class_section: "9-A (Telugu medium)",
                counts: {
                  total: 40,
                  given: 20,
                  refused: 10,
                  pending: 5,
                  withdrawn: 0,
                  not_answered: 5,
                },
              },
            ],
          },
        ],
      });
    renderWithIntl(<ConsentsScreen />);
    expect(await screen.findAllByText("642 of 1,284 agreed")).not.toHaveLength(0);
    expect(screen.getByText(cm.chooseSectionToPrint)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: new RegExp(cm.printForms) })).toBeNull();
  });

  it("explains when there are no purposes yet", async () => {
    setMe(["consent.read", "tenant.settings.manage"]);
    stub.routes["GET /bff/api/v1/consent-purposes"] = () =>
      Response.json(list({ data: [], suggestions: [] }));
    stub.routes["GET /bff/api/v1/consents/summary"] = () => Response.json({ purposes: [] });
    renderWithIntl(<ConsentsScreen />);
    expect(await screen.findByText(cm.noPurposesTitle)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: cm.setUpPurposes })).toHaveAttribute(
      "href",
      expect.stringContaining("/settings/consent-purposes"),
    );
  });

  it("explains when the person has no consent permission", async () => {
    setMe(["student.read_basic"]);
    renderWithIntl(<ConsentsScreen />);
    expect(await screen.findByText(cm.noPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/consents/summary")).toEqual([]);
  });
});

describe("FR-DPDP-068, FR-DPDP-072 parent check", () => {
  it("a family's agreement needs how the parent was checked; a refusal does not", () => {
    const schema = buildDecisionSchema("2026-11-15");
    const base = { purpose_id: "p", relationship: "father", decided_on: "15/07/2026" };
    expect(schema.safeParse({ ...base, status: "refused" }).success).toBe(true);
    const missing = schema.safeParse({ ...base, status: "given" });
    expect(missing.error?.issues.map((i) => i.message)).toContain("chooseParentCheck");
    const noGuardian = schema.safeParse({
      ...base,
      status: "given",
      parent_check: "guardian_on_record",
    });
    expect(noGuardian.error?.issues.map((i) => i.message)).toContain("chooseGuardianForCheck");
    const ok = schema.safeParse({
      ...base,
      status: "given",
      guardian_id: "g",
      parent_check: "guardian_on_record",
    });
    expect(ok.success).toBe(true);
  });
});

describe("one request per click or submit (XP-05, FR-DPDP-020, FR-DPDP-021)", () => {
  it("using a suggestion sends one POST for two synchronous clicks", async () => {
    setMe(["tenant.settings.manage"]);
    stub.routes["GET /bff/api/v1/consent-purposes"] = () => Response.json(list());
    stub.routes["POST /bff/api/v1/consent-purposes"] = () =>
      Response.json(purpose({ id: "0192f3a4-0000-7000-8000-00000000c0a2" }), { status: 201 });
    renderWithIntl(<PurposesScreen />);
    const enable = await screen.findByRole("button", {
      name: `${cm.purposes.enable}: The class WhatsApp group`,
    });
    fireTwice(enable, "click");
    await expectOneCall(stub, "POST /bff/api/v1/consent-purposes");
  });

  it("FR-SHW-004: the school's own purpose needs no code: it is made from the name", async () => {
    setMe(["tenant.settings.manage"]);
    stub.routes["GET /bff/api/v1/consent-purposes"] = () => Response.json(list());
    stub.routes["POST /bff/api/v1/consent-purposes"] = () =>
      Response.json(purpose(), { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<PurposesScreen />);
    await user.click(await screen.findByRole("button", { name: cm.purposes.add }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getAllByRole("textbox")).toHaveLength(2);
    await user.type(dialog.getByLabelText(cm.purposes.labelEn), "Website photos");
    await user.type(
      dialog.getByLabelText(cm.purposes.descriptionLabel),
      "Photos of the class on the website, for one year.",
    );
    await user.click(dialog.getByRole("button", { name: cm.purposes.addConfirm }));
    await waitFor(() => expect(stub.callsTo("POST /bff/api/v1/consent-purposes")).toHaveLength(1));
    const [call] = stub.callsTo("POST /bff/api/v1/consent-purposes");
    // "website_photos" is taken in this school.
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({
      key: "website_photos_2",
      label_en: "Website photos",
    });
    // The list names a purpose by its words, never by the key.
    expect(screen.queryByText("website_photos")).toBeNull();
  });

  it("FR-SHW-004: every name gives a key the API takes", () => {
    const none = new Set<string>();
    expect(purposeKey("Photos on the school website", none)).toBe("photos_on_the_school_website");
    for (const name of [
      "AI",
      "3D printing club",
      "ఫోటోలు",
      "É",
      "x".repeat(120),
      "a ".repeat(60),
    ]) {
      expect(purposeKey(name, none)).toMatch(/^[a-z][a-z0-9_]{2,40}$/);
      expect(purposeKey(name, new Set([purposeKey(name, none)]))).toMatch(/^[a-z][a-z0-9_]{2,40}$/);
    }
  });

  it("recording a family's decision sends one POST for two synchronous submits", async () => {
    setMe(["consent.read", "consent.record", "student.read_basic"]);
    stub.routes[`GET /bff/api/v1/students/${ID.student}/consent-view`] = () =>
      problem(404, "not_found");
    stub.routes[`GET /bff/api/v1/students/${ID.student}/consents`] = () =>
      Response.json({
        student_id: ID.student,
        version: 0,
        purposes: [
          {
            purpose_id: PURPOSE,
            key: "website_photos",
            label_en: "Photos on the school website",
            active: true,
            answer: "not_answered",
            current: null,
            form_version: 1,
            history: [],
          },
        ],
      });
    stub.routes[`GET /bff/api/v1/students/${ID.student}/guardians`] = () => Response.json([]);
    stub.routes[`POST /bff/api/v1/students/${ID.student}/consents`] = () =>
      Response.json({}, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<StudentConsentsPanel studentId={ID.student} />);
    await user.click(await screen.findByRole("radio", { name: cm.record.decisions.refused }));
    await user.selectOptions(screen.getByLabelText(cm.record.relationship), "father");
    await user.type(screen.getByLabelText(cm.record.decidedOn), "15/07/2026");
    fireTwice(screen.getByLabelText(cm.record.relationship).closest("form")!, "submit");
    await expectOneCall(stub, `POST /bff/api/v1/students/${ID.student}/consents`);
    // FR-DPDP-072: parent_check is sent only with a consent, never with a refusal.
    const [call] = stub.callsTo(`POST /bff/api/v1/students/${ID.student}/consents`);
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({ status: "refused", parent_check: null });
  });
});
