import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { createBffClient } from "@/lib/bff/fetch";
import { me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { BoardMarksScreen } from "./BoardMarksScreen";
import {
  fetchFindings,
  markText,
  secondDraftOf,
  secondEntryFor,
  sheetPath,
  type Overview,
  type SecondGrid,
  type SectionMarks,
} from "./data";
import { SecondExamScreen } from "./SecondExamScreen";

/** Board marks pre-check and the CBSE Class X second exam list (FT-10). Synthetic data only. */

const bm = messages.en.boardMarks;
const SECTION = "0192f3a4-0000-7000-8000-00000000b010";
const STUDENT = "0192f3a4-0000-7000-8000-00000000b011";
const EXAM = "0192f3a4-0000-7000-8000-00000000b012";

const IA = {
  key: "cbse-ia-x-2027",
  profile_version: 1,
  kind: "marks",
  label_en: "CBSE Class X internal assessment marks 2027",
  board: "CBSE",
  classes: ["X"],
  applies_to_classes: ["X"],
  verified: false,
  source: ["https://example.org/cbse"],
  subjects_from: "candidate",
  components: [
    { key: "internal_assessment", label_en: "Internal assessment" },
    { key: "practical", label_en: "Practical" },
  ],
  subjects: [
    { code: "041", label_en: "Mathematics Standard", components: { internal_assessment: "20" } },
  ],
  sources: [],
  missing_components: ["internal_assessment", "practical"],
  unlocked_exams: [],
  final: false,
  windows: [
    {
      event_key: "cbse_internal_marks_2027",
      label_en: "CBSE internal marks upload 2027",
      opens_on: "2027-01-01",
      closes_on: "2027-02-14",
      confirmed: false,
      verified: false,
    },
  ],
} satisfies Overview["profiles"][number];

const OVERVIEW: Overview = {
  academic_year_id: "y1",
  exams: [{ id: EXAM, name: "Synthetic IA", held_on: "2026-11-10", locked: false }],
  profiles: [
    IA,
    { ...IA, key: "cbse-second-exam-2027", kind: "second_exam", components: [], windows: [] },
  ],
};

const LINES: SectionMarks = {
  profile_key: IA.key,
  section_id: SECTION,
  class_section: "X-A",
  applies: true,
  final: false,
  ready_count: 0,
  candidates: [
    {
      student_id: STUDENT,
      admission_no: "SYN-1",
      display_name: "Synthetica Candidate",
      roll_no: "1",
      no_subjects: false,
      ready: false,
      lines: [
        {
          code: "041",
          label: "Mathematics Standard",
          listed: true,
          components: [
            {
              key: "internal_assessment",
              max_marks: "20",
              state: "max_differs",
              marks: "80.00",
              paper_max: "100.00",
            },
          ],
        },
      ],
    },
  ],
};

const SECOND: SecondGrid = {
  section_id: SECTION,
  class_section: "X-A",
  class_code: "X",
  registered_count: 0,
  ready_count: 0,
  scheme: {
    key: "cbse-second-exam-x",
    version: 1,
    label_en: "CBSE Class X second board exam",
    board: "CBSE",
    classes: ["X"],
    verified: false,
    source: ["https://example.org/cbse"],
    source_note: "Public reports only.",
    max_subjects: 3,
    eligible: [
      { code: "041", label: "Mathematics Standard" },
      { code: "086", label: "Science" },
    ],
    absent_limit: 3,
    best_of_two: true,
  },
  rows: [
    {
      student_id: STUDENT,
      admission_no: "SYN-1",
      display_name: "Synthetica Candidate",
      roll_no: "1",
      registered: null,
      subjects: [],
      offered: ["041", "086"],
      issues: [],
      ready: false,
    },
  ],
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/academic-years"] = () =>
    page([{ id: "y1", label: "2026-27", is_current: true }]);
  stub.routes["GET /bff/api/v1/classes"] = () =>
    page([{ id: "c10", code: "X", display_en: "Class X", display_te: null, sort_order: 130 }]);
  stub.routes["GET /bff/api/v1/sections"] = () =>
    page([{ id: SECTION, academic_year_id: "y1", class_id: "c10", name: "A" }]);
  stub.routes["GET /bff/api/v1/board-marks"] = () => Response.json(OVERVIEW);
  stub.routes[`GET /bff/api/v1/board-marks/${IA.key}/sections/${SECTION}`] = () =>
    Response.json(LINES);
  stub.routes["GET /bff/api/v1/dq/findings"] = () => page([]);
  stub.routes[`GET /bff/api/v1/sections/${SECTION}/second-exam`] = () => Response.json(SECOND);
});
afterEach(uninstallBffStub);

describe("board marks helpers", () => {
  it("formats marks and sheet paths", () => {
    expect(markText("18.00", "20.00")).toBe("18 / 20");
    expect(markText(null, "20")).toBe("");
    expect(sheetPath("board-marks", IA.key, SECTION, "csv")).toBe(
      `/api/v1/exports/board-marks/${IA.key}/sheet?section_id=${SECTION}&format=csv`,
    );
  });

  it("sends only the changed second exam values", () => {
    const row = SECOND.rows[0];
    if (!row) throw new Error("fixture");
    const before = secondDraftOf(row);
    expect(secondEntryFor(STUDENT, before, before)).toBeNull();
    expect(secondEntryFor(STUDENT, before, { registered: true, subjects: ["041"] })).toEqual({
      student_id: STUDENT,
      registered: true,
      subjects: ["041"],
    });
    // The last subject unticked clears the choice (FR-STU-037).
    const chosen = { registered: true, subjects: ["041"] };
    expect(secondEntryFor(STUDENT, chosen, { registered: true, subjects: [] })).toEqual({
      student_id: STUDENT,
      subjects: [],
    });
  });
});

describe("board marks screen", () => {
  it("chooses an exam per component and shows each mark's state", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["dq.findings.read", "exam.manage", "marks.read", "export.board"]));
    stub.routes[`PUT /bff/api/v1/board-marks/${IA.key}/sources`] = () => Response.json(IA);
    const user = userEvent.setup();
    renderWithIntl(<BoardMarksScreen />);
    expect(await screen.findByText(bm.unverifiedTitle)).toBeInTheDocument();
    expect(screen.getByText(/CBSE internal marks upload 2027/)).toBeInTheDocument();
    await user.selectOptions(screen.getByRole("combobox", { name: "Internal assessment" }), EXAM);
    await user.click(screen.getByRole("button", { name: bm.saveSources }));
    await waitFor(() =>
      expect(stub.callsTo(`PUT /bff/api/v1/board-marks/${IA.key}/sources`)).toHaveLength(1),
    );
    const [call] = stub.callsTo(`PUT /bff/api/v1/board-marks/${IA.key}/sources`);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      sources: [{ component_key: "internal_assessment", exam_id: EXAM }],
    });
    await user.selectOptions(
      screen.getByRole("combobox", { name: bm.section }),
      await screen.findByRole("option", { name: "Class X · A" }),
    );
    const table = await screen.findByRole("table", { name: bm.linesLabel });
    expect(within(table).getByText("Not out of 20")).toBeInTheDocument();
    expect(within(table).getByText("80 / 100")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: bm.downloadXlsx })).toBeInTheDocument();
    expect(screen.getByText(bm.sheetDraft)).toBeInTheDocument();
  });

  it("hides set-up editing and the sheet without the permissions", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["dq.findings.read"]));
    const user = userEvent.setup();
    renderWithIntl(<BoardMarksScreen />);
    expect(await screen.findByRole("combobox", { name: "Internal assessment" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: bm.saveSources })).not.toBeInTheDocument();
    await user.selectOptions(
      screen.getByRole("combobox", { name: bm.section }),
      await screen.findByRole("option", { name: "Class X · A" }),
    );
    expect(await screen.findByText(bm.marksHidden)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: bm.downloadXlsx })).not.toBeInTheDocument();
  });

  it("explains a missing permission", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["fee.collect"]));
    renderWithIntl(<BoardMarksScreen />);
    expect(await screen.findByText(bm.noPermissionTitle)).toBeInTheDocument();
  });
});

describe("second exam screen", () => {
  it("registers a student with subjects", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["student.read_basic", "student.update_nonidentity"]));
    stub.routes[`PUT /bff/api/v1/sections/${SECTION}/second-exam`] = () =>
      Response.json({ recorded: 2, unchanged: 0, grid: SECOND });
    const user = userEvent.setup();
    renderWithIntl(<SecondExamScreen />);
    await user.selectOptions(
      await screen.findByRole("combobox", { name: bm.second.section }),
      await screen.findByRole("option", { name: "Class X · A" }),
    );
    const table = await screen.findByRole("table", { name: bm.second.tableLabel });
    const [registered, maths] = within(table).getAllByRole("checkbox");
    expect(maths).toBeDisabled();
    await user.click(registered as HTMLElement);
    await user.click(within(table).getByRole("checkbox", { name: /Mathematics Standard/ }));
    await user.click(screen.getByRole("button", { name: "Save 1 student" }));
    await waitFor(() =>
      expect(stub.callsTo(`PUT /bff/api/v1/sections/${SECTION}/second-exam`)).toHaveLength(1),
    );
    const [call] = stub.callsTo(`PUT /bff/api/v1/sections/${SECTION}/second-exam`);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      source: "parent_form",
      rows: [{ student_id: STUDENT, registered: true, subjects: ["041"] }],
    });
    expect(await screen.findByText("2 values saved.")).toBeInTheDocument();
  });
});

describe("findings of a large section (web audit A2, FR-UX-AUD-002)", () => {
  it("every page is read", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["dq.findings.read", "marks.read"]));
    const finding = (id: string, name: string) => ({
      id,
      rule_id: "DQ-033",
      severity: "blocker",
      status: "open",
      message: `Marks missing: ${name}`,
      student: { student_id: STUDENT, full_name: name, admission_no: id },
    });
    stub.routes["GET /bff/api/v1/dq/findings"] = (_request, url) =>
      url.searchParams.get("cursor") === "p2"
        ? page([finding("f2", "Synthetica Second")])
        : Response.json({ data: [finding("f1", "Synthetica First")], next_cursor: "p2" });
    const found = await fetchFindings(
      createBffClient({ kind: "staff", locale: "en" }),
      IA.key,
      SECTION,
    );
    expect(found.map((f) => f.id)).toEqual(["f1", "f2"]);
    const calls = stub.callsTo("GET /bff/api/v1/dq/findings");
    expect(calls.map((c) => c.url.searchParams.get("cursor"))).toEqual([null, "p2"]);
    expect(calls[1]?.url.searchParams.getAll("rule_id")).toEqual(["DQ-033", "DQ-034"]);
  });
});
