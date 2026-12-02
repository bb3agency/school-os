import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStorageSendForTesting } from "@/features/change-requests/upload";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { SECTION, STUDENT, me, structureRoutes } from "@/test/school-fixtures";
import { CondonationsScreen } from "./CondonationsScreen";
import { EligibilityScreen } from "./EligibilityScreen";
import {
  condonationBody,
  nextStatuses,
  percentText,
  sheetHref,
  type Condonation,
  type EligibilityOverview,
  type EligibilitySection,
  type EligibilitySettings,
} from "./data";

/**
 * Board attendance eligibility (FT-07; FR-ATT-039..FR-ATT-060): the counts per section, the
 * below-threshold list, the print links, the information-only line and the condonation
 * register's actions per permission. Synthetic data only.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/attendance-eligibility",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const t = messages.en.attendanceEligibility;
const YEAR = "0192f3a4-0000-7000-8000-0000000000y1";
const CLASS = "0192f3a4-0000-7000-8000-0000000000c9";
const REQUEST = "0192f3a4-0000-7000-8000-0000000ft007";
const READ = ["attendance_eligibility.read", "student.read_basic"];
let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  Object.assign(stub.routes, structureRoutes());
});

afterEach(() => {
  uninstallBffStub();
});

function signIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

const counts = {
  students: 40,
  eligible: 30,
  watch: 4,
  at_risk: 3,
  short: 2,
  no_data: 1,
  condonations_open: 1,
};
const sectionRef = { id: SECTION, class_id: CLASS, academic_year_id: YEAR, label: "X-A" };

function overview(over: Partial<EligibilityOverview> = {}): EligibilityOverview {
  return {
    academic_year_id: YEAR,
    applies: true,
    starts_on: "2026-06-01",
    ends_on: "2027-01-01",
    counted_to: "2026-11-13",
    calendar_set_up: true,
    threshold_percent: 75,
    verified: false,
    sections: [{ section: sectionRef, class_code: "X", counts }],
    totals: counts,
    information_only: true,
    ...over,
  };
}

function settings(): EligibilitySettings {
  return {
    academic_year_id: YEAR,
    board: "CBSE",
    starts_on: "2026-06-01",
    ends_on: "2027-01-01",
    class_codes: ["X", "XII"],
    set_up: false,
    calendar_set_up: true,
    rule: {
      board: "CBSE",
      label: "CBSE",
      threshold_percent: 75,
      relaxation_points: 25,
      classes: ["X", "XII"],
      optional_classes: ["IX", "XI"],
      verified: false,
      sources: ["https://example.invalid/cbse"],
      source_note: "Synthetic source note for the test.",
      rule_version: 1,
      attended_statuses: ["present", "late"],
      watch_margin_points: 5,
    },
    reasons: [
      { code: "medical", label: "Medical (illness, hospitalisation)", sensitive: true },
      { code: "sports", label: "Sports at national or international level", sensitive: false },
    ],
    version: 0,
  };
}

function section(): EligibilitySection {
  return {
    section: sectionRef,
    class_code: "X",
    applies: true,
    starts_on: "2026-06-01",
    ends_on: "2027-01-01",
    counted_to: "2026-11-13",
    calendar_set_up: true,
    threshold_percent: 75,
    verified: false,
    counts,
    information_only: true,
    students: [
      {
        student: {
          student_id: STUDENT,
          full_name: "Synthetica Lakshmi Venkata Naga Sai Durga",
          admission_no: "SYN-12",
          roll_no: "12",
        },
        first_day: "2026-06-01",
        counted_days: 100,
        attended: 60,
        percent: 60,
        window_days: 130,
        remaining_days: 30,
        max_percent: 69.2,
        days_needed: 38,
        shortfall_points: 15,
        beyond_relaxation: false,
        status: "short",
        condonation: null,
      },
    ],
  };
}

function condonation(over: Partial<Condonation> = {}): Condonation {
  return {
    id: REQUEST,
    academic_year_id: YEAR,
    student: {
      student_id: STUDENT,
      full_name: "Synthetica Rao",
      admission_no: "SYN-13",
      roll_no: "3",
    },
    section: sectionRef,
    board: "CBSE",
    reason: "medical",
    reason_label: "Medical (illness, hospitalisation)",
    sensitive: true,
    document: { id: "0192f3a4-0000-7000-8000-00000000doc1", title: null },
    note: null,
    days_requested: 12,
    percent_shown: 62.5,
    attended_shown: 50,
    counted_shown: 80,
    recommendation: null,
    recommended_by_name: null,
    recommended_at: null,
    status: "draft",
    sent_on: null,
    decided_on: null,
    board_reference: null,
    created_at: "2026-11-10T05:00:00Z",
    version: 1,
    ...over,
  };
}

describe("FR-ATT-050 helpers", () => {
  it("offer sent only after the principal's recommendation and never a note for medical", () => {
    expect(nextStatuses(condonation())).toEqual(["withdrawn"]);
    expect(nextStatuses(condonation({ recommendation: "recommended" }))).toEqual([
      "sent",
      "withdrawn",
    ]);
    expect(nextStatuses(condonation({ status: "sent" }))).toEqual([
      "accepted",
      "rejected",
      "withdrawn",
    ]);
    expect(nextStatuses(condonation({ status: "accepted" }))).toEqual([]);
    const body = condonationBody(
      { student_id: STUDENT, reason: "medical", note: "Synthetic illness", days_requested: "12" },
      settings().reasons,
    );
    expect(body.note).toBeNull();
    expect(body.days_requested).toBe(12);
    expect(percentText(69.25)).toBe("69.3");
    expect(sheetHref(SECTION, true)).toBe(
      `/bff/api/v1/sections/${SECTION}/attendance-eligibility/print?below_only=true`,
    );
  });
});

describe("FR-UX-SEL-001: one reachable section opens by itself (T2-1)", () => {
  function routes(sections: EligibilityOverview["sections"]) {
    signIn(READ);
    stub.routes["GET /bff/api/v1/attendance-eligibility"] = () =>
      Response.json(overview({ sections }));
    stub.routes[`GET /bff/api/v1/academic-years/${YEAR}/attendance-eligibility/settings`] = () =>
      Response.json(settings());
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance-eligibility`] = () =>
      Response.json(section());
  }

  it("a class teacher with one section sees its students without choosing", async () => {
    routes([{ section: sectionRef, class_code: "X", counts }]);
    renderWithIntl(<EligibilityScreen sectionId={null} belowOnly={false} />);
    expect(await screen.findByRole("table", { name: "Students of X-A" })).toBeInTheDocument();
  });

  it("with several sections nothing opens until one is chosen", async () => {
    const other = { ...sectionRef, id: "0192f3a4-0000-7000-8000-00000000e0b2", label: "X-B" };
    routes([
      { section: sectionRef, class_code: "X", counts },
      { section: other, class_code: "X", counts },
    ]);
    renderWithIntl(<EligibilityScreen sectionId={null} belowOnly={false} />);
    expect(await screen.findByText("X-B")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Students of X-A" })).toBeNull();
    expect(stub.callsTo(`GET /bff/api/v1/sections/${SECTION}/attendance-eligibility`)).toHaveLength(
      0,
    );
  });
});

describe("FR-ATT-060 eligibility screen", () => {
  it("shows counts, the information-only line and the section's students with print links", async () => {
    signIn([...READ, "attendance_eligibility.manage"]);
    stub.routes["GET /bff/api/v1/attendance-eligibility"] = () => Response.json(overview());
    stub.routes[`GET /bff/api/v1/academic-years/${YEAR}/attendance-eligibility/settings`] = () =>
      Response.json(settings());
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance-eligibility`] = () =>
      Response.json(section());
    renderWithIntl(<EligibilityScreen sectionId={SECTION} belowOnly={false} />);
    expect(await screen.findByText(t.infoTitle)).toBeInTheDocument();
    expect(await screen.findByText(t.unverifiedTitle)).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Students of X-A" });
    const row = within(table).getByText("Synthetica Lakshmi Venkata Naga Sai Durga").closest("tr")!;
    expect(within(row).getByText(t.status.short)).toBeInTheDocument();
    expect(within(row).getByText("69.2%")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: /Record request/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t.printAll })).toHaveAttribute(
      "href",
      `/bff/api/v1/sections/${SECTION}/attendance-eligibility/print`,
    );
    expect(screen.getByRole("button", { name: t.settings.open })).toBeInTheDocument();
  });

  it("FR-ATT-061: a manager chooses students and issues letters of a fitting kind", async () => {
    signIn([...READ, "attendance_eligibility.manage"]);
    stub.routes["GET /bff/api/v1/attendance-eligibility"] = () => Response.json(overview());
    stub.routes[`GET /bff/api/v1/academic-years/${YEAR}/attendance-eligibility/settings`] = () =>
      Response.json(settings());
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance-eligibility`] = () =>
      Response.json(section());
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/attendance-letters`] = () =>
      Response.json(
        {
          batch_id: "0192f3a4-0000-7000-8000-0000000ft702",
          section: sectionRef,
          kind: "below_threshold",
          delivery: "posted",
          as_of: "2026-11-13",
          letters: [],
        },
        { status: 201 },
      );
    renderWithIntl(<EligibilityScreen sectionId={SECTION} belowOnly={false} />);
    const user = userEvent.setup();
    await screen.findByRole("table", { name: "Students of X-A" });
    await user.click(
      screen.getByRole("checkbox", {
        name: "Choose Synthetica Lakshmi Venkata Naga Sai Durga for a letter",
      }),
    );
    await user.click(screen.getByRole("button", { name: "Issue a letter" }));
    const dialog = await screen.findByRole("dialog");
    // A short student fits the below-threshold and final letters, never the watch letter.
    const kind = within(dialog).getByRole("combobox", { name: /Letter/ });
    expect(within(kind).queryByRole("option", { name: t.letters.kind.watch })).toBeNull();
    await user.selectOptions(
      within(dialog).getByRole("combobox", { name: /How the school delivers them/ }),
      "posted",
    );
    await user.click(within(dialog).getByRole("button", { name: "Issue the letter" }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance-letters`)).toHaveLength(
        1,
      ),
    );
    const [sent] = stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance-letters`);
    expect(JSON.parse(String(sent?.body))).toEqual({
      student_ids: [STUDENT],
      kind: "below_threshold",
      delivery: "posted",
    });
    expect(sent?.headers.get("idempotency-key")).toBeTruthy();
  });

  it("says when no class follows the rule and hides manager actions from readers", async () => {
    signIn(READ);
    stub.routes["GET /bff/api/v1/attendance-eligibility"] = () =>
      Response.json(overview({ applies: false, sections: [] }));
    stub.routes[`GET /bff/api/v1/academic-years/${YEAR}/attendance-eligibility/settings`] = () =>
      Response.json(settings());
    renderWithIntl(<EligibilityScreen sectionId={null} belowOnly={false} />);
    expect(await screen.findByText(t.notAppliedTitle)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t.settings.open })).not.toBeInTheDocument();
  });
});

describe("FR-ATT-047 condonation register", () => {
  it("lets the principal recommend and keeps the medical reason without a note", async () => {
    signIn([...READ, "attendance_eligibility.recommend"]);
    stub.routes["GET /bff/api/v1/attendance-condonations"] = () =>
      Response.json({
        academic_year_id: YEAR,
        items: [condonation()],
        total: 1,
        truncated: false,
        reasons: settings().reasons,
      });
    renderWithIntl(<CondonationsScreen />);
    const table = await screen.findByRole("table", { name: t.registerTitle });
    const row = within(table).getByText("Synthetica Rao").closest("tr")!;
    expect(within(row).getByText("Medical (illness, hospitalisation)")).toBeInTheDocument();
    expect(within(row).getByText(t.awaitingPrincipal)).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: /Recommend/ })).toBeInTheDocument();
    // No attendance_eligibility.manage: no status button.
    expect(within(row).queryByRole("button", { name: /Record status/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: t.printRegister })).toHaveAttribute(
      "href",
      "/bff/api/v1/attendance-condonations/print",
    );
  });
});

describe("evidence for a condonation request (web audit A2, FR-UX-AUD-016)", () => {
  it("offers every evidence document, not only the newest page", async () => {
    signIn([...READ, "attendance_eligibility.manage"]);
    stub.routes["GET /bff/api/v1/attendance-eligibility"] = () => Response.json(overview());
    stub.routes[`GET /bff/api/v1/academic-years/${YEAR}/attendance-eligibility/settings`] = () =>
      Response.json(settings());
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance-eligibility`] = () =>
      Response.json(section());
    stub.routes["GET /bff/api/v1/documents"] = (_request, url) =>
      url.searchParams.get("cursor") === "p2"
        ? Response.json({ data: [{ id: "d2", title: "Hospital letter" }], next_cursor: null })
        : Response.json({ data: [{ id: "d1", title: "Team sheet" }], next_cursor: "p2" });
    renderWithIntl(<EligibilityScreen sectionId={SECTION} belowOnly={false} />);
    await userEvent.click(await screen.findByRole("button", { name: /Record request/ }));
    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByRole("option", { name: "Hospital letter" }),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole("option", { name: "Team sheet" })).toBeInTheDocument();
    const calls = stub.callsTo("GET /bff/api/v1/documents");
    expect(calls[0]?.url.searchParams.get("purpose")).toBe("evidence");
  });
});

describe("the medical certificate of a condonation request (FR-PHN-009)", () => {
  it("uploads the photo as evidence, names it on the request and never the illness", async () => {
    signIn([...READ, "attendance_eligibility.manage"]);
    stub.routes["GET /bff/api/v1/attendance-eligibility"] = () => Response.json(overview());
    stub.routes[`GET /bff/api/v1/academic-years/${YEAR}/attendance-eligibility/settings`] = () =>
      Response.json(settings());
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance-eligibility`] = () =>
      Response.json(section());
    stub.routes["GET /bff/api/v1/documents"] = () => Response.json({ data: [], next_cursor: null });
    stub.routes["POST /bff/api/v1/documents/uploads"] = () =>
      Response.json({ upload_id: "up-1", url: "https://files.test/up", fields: { key: "k" } });
    stub.routes["POST /bff/api/v1/documents"] = () => Response.json({ id: "doc-9" });
    stub.routes["POST /bff/api/v1/attendance-condonations"] = () =>
      Response.json({}, { status: 201 });
    setStorageSendForTesting(() => Promise.resolve(new Response(null, { status: 204 })));
    try {
      renderWithIntl(<EligibilityScreen sectionId={SECTION} belowOnly={false} />);
      await userEvent.click(await screen.findByRole("button", { name: /Record request/ }));
      const dialog = await screen.findByRole("dialog");
      await userEvent.selectOptions(
        within(dialog).getByLabelText(new RegExp(`^${t.record.reason}`)),
        "medical",
      );
      const photo = new File(["x"], "certificate.jpg", { type: "image/jpeg" });
      await userEvent.upload(within(dialog).getByLabelText(t.record.document), photo);
      await userEvent.click(within(dialog).getByRole("button", { name: t.record.save }));
      await waitFor(() =>
        expect(stub.callsTo("POST /bff/api/v1/attendance-condonations")).toHaveLength(1),
      );
    } finally {
      setStorageSendForTesting(undefined);
    }
    const sent = (key: string) => JSON.parse(String(stub.callsTo(key)[0]?.body)) as unknown;
    expect(sent("POST /bff/api/v1/documents/uploads")).toMatchObject({ purpose: "evidence" });
    expect(sent("POST /bff/api/v1/documents")).toMatchObject({ title: t.record.documentTitle });
    expect(sent("POST /bff/api/v1/attendance-condonations")).toMatchObject({
      reason: "medical",
      document_id: "doc-9",
      note: null,
    });
  });
});
