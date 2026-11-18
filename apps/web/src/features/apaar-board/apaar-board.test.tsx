import { screen, within } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { SECTION, STUDENT, me, structureRoutes } from "@/test/school-fixtures";
import { ApaarBoardLine, ApaarBoardScreen } from "./ApaarBoardScreen";
import {
  actionLink,
  coverageShare,
  printHref,
  type ApaarBoardReason,
  type ApaarBoardSectionStudents,
  type ApaarBoardSummary,
} from "./data";

/**
 * APAAR on board forms (FR-APC-008..FR-APC-020): coverage, the per-student reasons with their
 * fix links, refusals shown as refusals, and the readiness entry line. Synthetic data only.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/findings/readiness/apaar-board",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const t = messages.en.apaarBoard;
const REFUSED = "0192f3a4-0000-7000-8000-00000000d0f2";
const READER = ["dq.readiness.read", "student.read_basic"];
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

const counts = { students: 40, with_apaar_id: 31, ready: 30, blocked: 6, check: 1, refused: 3 };

function summary(over: Partial<ApaarBoardSummary> = {}): ApaarBoardSummary {
  return {
    version: 1,
    verified: false,
    source: ["https://example.invalid/cbse", "docs/research/note.md"],
    forms: [
      {
        board: "CBSE",
        code: "cbse-registration",
        label: "CBSE registration",
        classes: ["IX", "XI"],
        profile: "cbse-registration-2027",
      },
    ],
    not_applicable: [],
    totals: counts,
    reasons: [
      { code: "consent_pending", students: 4 },
      { code: "consent_refused", students: 3 },
    ],
    sections: [
      {
        section_id: SECTION,
        class_id: "0192f3a4-0000-7000-8000-0000000000c9",
        class_code: "IX",
        board: "CBSE",
        form_code: "cbse-registration",
        ...counts,
      },
    ],
    ...over,
  };
}

const pending: ApaarBoardReason = {
  code: "consent_pending",
  owner: "school_office",
  actions: ["print_consent_form", "record_consent"],
  blocking: true,
  attributes: [],
  sources: [],
};
const mismatch: ApaarBoardReason = {
  code: "generation_mismatch",
  owner: "parent_aadhaar",
  actions: ["parent_letter"],
  blocking: true,
  attributes: ["full_name"],
  sources: ["aadhaar_as_printed"],
};

function section(): ApaarBoardSectionStudents {
  return {
    section_id: SECTION,
    class_code: "IX",
    required: true,
    board: "CBSE",
    form_code: "cbse-registration",
    refusal_code: "REFUSED",
    note: null,
    counts,
    students: [
      {
        student: { id: STUDENT, display_name: "Synthetica Kumari", admission_no: "SYN-12" },
        status: "blocked",
        has_apaar_id: false,
        consent: "pending",
        reasons: [pending, mismatch],
      },
      {
        student: { id: REFUSED, display_name: "Synthetica Rao", admission_no: "SYN-13" },
        status: "refused",
        has_apaar_id: false,
        consent: "refused",
        reasons: [
          {
            code: "consent_refused",
            owner: "school_office",
            actions: ["board_refusal_code"],
            blocking: false,
            attributes: [],
            sources: [],
          },
        ],
      },
    ],
  };
}

describe("FR-APC-016 fix links", () => {
  it("point at the existing flows and never carry a value", () => {
    expect(actionLink("print_consent_form", STUDENT, pending)?.href).toBe(
      `/bff/api/v1/students/${STUDENT}/apaar-consent/form`,
    );
    expect(actionLink("parent_letter", STUDENT, mismatch)).toEqual({
      href: `/bff/api/v1/dq/readiness/apaar/parent-letters?student_id=${STUDENT}`,
      external: true,
    });
    expect(actionLink("change_request", STUDENT, mismatch)?.href).toBe(
      `/change-requests/new?student_id=${STUDENT}&attribute_key=full_name`,
    );
    expect(actionLink("board_refusal_code", STUDENT, pending)).toBeNull();
    expect(printHref(null)).toBe("/bff/api/v1/dq/apaar-board/print");
    expect(printHref(SECTION)).toBe(`/bff/api/v1/dq/apaar-board/print?section_id=${SECTION}`);
    // Rounded down: 39 of 40 is 97%, never 98%; nothing to count is 0.
    expect(coverageShare({ students: 40, with_apaar_id: 39 })).toBe(0.97);
    expect(coverageShare({ students: 0, with_apaar_id: 0 })).toBe(0);
    // 29 / 100 * 100 is 28.999… in floating point: 29 of 100 still reads 29%, not 28%.
    expect(coverageShare({ students: 100, with_apaar_id: 29 })).toBe(0.29);
    expect(coverageShare({ students: 200, with_apaar_id: 114 })).toBe(0.57);
  });
});

describe("FR-APC-017 APAAR board screen", () => {
  it("shows coverage, reasons with permitted links, and refusals as refusals", async () => {
    signIn([...READER, "apaar.consent.read"]);
    stub.routes["GET /bff/api/v1/dq/apaar-board"] = () => Response.json(summary());
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/apaar-board`] = () => Response.json(section());
    renderWithIntl(<ApaarBoardScreen sectionId={SECTION} />);
    expect(await screen.findByText(t.unverifiedTitle)).toBeInTheDocument();
    expect(screen.getByText("77%")).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: /Students of/ });
    const kumari = within(table).getByText("Synthetica Kumari").closest("tr")!;
    expect(within(kumari).getByText(t.reason.consent_pending.label)).toBeInTheDocument();
    expect(
      within(kumari).getByRole("link", {
        name: `${t.action.print_consent_form}: Synthetica Kumari`,
      }),
    ).toHaveAttribute("href", `/bff/api/v1/students/${STUDENT}/apaar-consent/form`);
    // No dq.readiness.manage: no parent letter link; no apaar.consent.record: no record link.
    expect(within(kumari).queryByText(t.action.parent_letter)).not.toBeInTheDocument();
    expect(within(kumari).queryByText(t.action.record_consent)).not.toBeInTheDocument();
    const rao = within(table).getByText("Synthetica Rao").closest("tr")!;
    expect(within(rao).getByText(t.status.refused)).toBeInTheDocument();
    expect(within(rao).queryByText(t.action.print_consent_form)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: t.printSection })).toHaveAttribute(
      "href",
      `/bff/api/v1/dq/apaar-board/print?section_id=${SECTION}`,
    );
  });

  it("says when a class is not applicable", async () => {
    signIn(READER);
    stub.routes["GET /bff/api/v1/dq/apaar-board"] = () =>
      Response.json(
        summary({
          sections: [],
          forms: [],
          not_applicable: [{ board: "BSEAP", classes: ["IX", "X"], note: "No source found." }],
        }),
      );
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/apaar-board`] = () =>
      Response.json({ ...section(), required: false, students: [], note: "No source found." });
    renderWithIntl(<ApaarBoardScreen sectionId={SECTION} />);
    expect(await screen.findByText(t.noSectionsTitle)).toBeInTheDocument();
    expect(await screen.findByText(t.notRequiredTitle)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t.printAll })).not.toBeInTheDocument();
  });
});

describe("FR-APC-018 readiness entry line", () => {
  it("links to the list only when a board class is in reach", async () => {
    signIn(READER);
    stub.routes["GET /bff/api/v1/dq/apaar-board"] = () => Response.json(summary());
    const { unmount } = renderWithIntl(<ApaarBoardLine />);
    expect(
      await screen.findByText("APAAR on board forms: 6 would block the form, 3 refused."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t.openList })).toHaveAttribute(
      "href",
      "/findings/readiness/apaar-board",
    );
    unmount();
  });
});
