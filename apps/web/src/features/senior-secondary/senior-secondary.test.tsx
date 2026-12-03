import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { BoardScheme } from "@/features/board-candidates/data";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { SeniorPrecheckScreen } from "./SeniorPrecheckScreen";
import { SeniorStreamsScreen } from "./SeniorStreamsScreen";
import { SeniorSubjectsScreen } from "./SeniorSubjectsScreen";
import {
  draftOf,
  entryFor,
  parseCodes,
  unknownCodes,
  withRequired,
  type Precheck,
  type SeniorCatalogue,
  type SeniorGrid,
  type Stream,
} from "./data";

/** CBSE Classes XI and XII (ADR-0071, FR-SNR-011..035). Synthetic data only. */

const sm = messages.en.seniorSecondary;
const SECTION = "0192f3a4-0000-7000-8000-00000000f110";
const STUDENT = "0192f3a4-0000-7000-8000-00000000f111";
const STREAM_ID = "0192f3a4-0000-7000-8000-00000000f112";

const STREAM: Stream = {
  id: STREAM_ID,
  name: "Science (Physics, Chemistry, Mathematics)",
  template_key: "science_pcm",
  sort_order: 0,
  retired: false,
  subjects: [
    { code: "042", name: "Physics", required: true },
    { code: "043", name: "Chemistry", required: true },
    { code: "041", name: "Mathematics", required: false },
  ],
  students: 1,
  version: 1,
};

const options = [
  { code: "301", label: "English Core" },
  { code: "042", label: "Physics" },
  { code: "043", label: "Chemistry" },
  { code: "041", label: "Mathematics" },
  { code: "044", label: "Biology" },
  { code: "241", label: "Applied Mathematics" },
];

const SCHEME: BoardScheme = {
  key: "cbse-senior-secondary",
  version: 1,
  label_en: "CBSE senior secondary (Classes XI and XII)",
  board: "CBSE",
  classes: ["XI", "XII"],
  verified: false,
  source: ["https://example.org/scheme"],
  source_note: "Scheme of studies.",
  medium_required: false,
  medium_options: ["english", "hindi"],
  languages: [{ slot: "first_language", required: true, options: [options[0]!] }],
  subjects: [
    {
      key: "electives",
      label_en: "Subjects 2 onwards",
      required: true,
      min: 4,
      max: 9,
      options: options.slice(1),
    },
  ],
  max_subjects: 5,
  photo_required: true,
  keys: ["exam_medium", "first_language", "board_subjects", "photo_signature_ready"],
  entry: "ordered",
  exclusive: [
    { key: "mathematics", label_en: "Mathematics or Applied Mathematics", codes: ["041", "241"] },
  ],
};

const GRID: SeniorGrid = {
  section_id: SECTION,
  class_section: "XI-A",
  class_code: "XI",
  applies: true,
  scheme: SCHEME,
  streams: [STREAM],
  ready_count: 0,
  rows: [
    {
      student_id: STUDENT,
      admission_no: "A-201",
      display_name: "Synthetica Senior",
      roll_no: "1",
      stream_id: null,
      subjects: ["301", "041", "241"],
      exam_medium: null,
      photo_signature_ready: false,
      issues: [
        { field: "board_subjects", reason: "too_few", group: "electives" },
        { field: "board_subjects", reason: "exclusive", group: "mathematics", code: "241" },
      ],
      stream_issues: [{ reason: "no_stream" }],
      ready: false,
    },
  ],
};

const CATALOGUE: SeniorCatalogue = {
  version: 1,
  verified: false,
  read_on: "2026-11-16",
  source: ["https://example.org/scheme"],
  source_note: "Scheme of studies.",
  applies: true,
  scheme_key: "cbse-senior-secondary",
  precheck_profiles: { XI: "cbse-registration-2027", XII: "cbse-loc-2027" },
  medium: ["english", "hindi"],
  rules: {
    min_subjects: 5,
    max_subjects: 6,
    max_subjects_to_confirm: null,
    subject_one: ["301"],
    main_subjects: 5,
    same_subjects_in_xii: true,
  },
  groups: [
    { key: "L", label_en: "Languages (Group L)" },
    { key: "A", label_en: "Academic electives (Group A)" },
  ],
  subjects: [
    { code: "301", name: "English Core", group: "L", theory: 80, practical: 0, ia: 20 },
    { code: "042", name: "Physics", group: "A", theory: 70, practical: 30, ia: 0 },
    { code: "043", name: "Chemistry", group: "A", theory: 70, practical: 30, ia: 0 },
  ],
  exclusive: [],
  internal_areas: [],
  templates: [{ key: "science_pcm", name: "Science (PCM)", required: ["042"], choices: ["301"] }],
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/academic-years"] = () =>
    page([{ id: "y1", label: "2026-27", is_current: true }]);
  stub.routes["GET /bff/api/v1/classes"] = () =>
    page([{ id: "c11", code: "XI", display_en: "Class XI", display_te: null, sort_order: 140 }]);
  stub.routes["GET /bff/api/v1/sections"] = () =>
    page([{ id: SECTION, academic_year_id: "y1", class_id: "c11", name: "A" }]);
  stub.routes[`GET /bff/api/v1/sections/${SECTION}/senior-subjects`] = () => Response.json(GRID);
  stub.routes["GET /bff/api/v1/senior-secondary/catalogue"] = () => Response.json(CATALOGUE);
  stub.routes["GET /bff/api/v1/senior-secondary/streams"] = () =>
    Response.json({ applies: true, streams: [STREAM] });
  stub.routes["GET /bff/api/v1/board-candidates/schemes"] = () => Response.json([SCHEME]);
});
afterEach(uninstallBffStub);

describe("senior secondary helpers", () => {
  it("reads typed codes in order, without repeats", () => {
    expect(parseCodes(" 301, 042 043;041  042 ")).toEqual(["301", "042", "043", "041"]);
    expect(parseCodes("")).toEqual([]);
    expect(unknownCodes(["301", "999"], new Set(["301"]))).toEqual(["999"]);
  });

  it("adds the stream's required subjects after the typed ones", () => {
    expect(withRequired(["301", "041"], STREAM)).toEqual(["301", "041", "042", "043"]);
    expect(withRequired(["301"], undefined)).toEqual(["301"]);
  });

  it("sends only what changed, and an emptied list to clear it (FR-STU-037)", () => {
    const row = GRID.rows[0]!;
    const before = draftOf(row);
    expect(before.subjects).toBe("301 041 241");
    expect(entryFor(STUDENT, before, before)).toBeNull();
    expect(entryFor(STUDENT, before, { ...before, subjects: "" })).toEqual({
      student_id: STUDENT,
      subjects: [],
    });
    const none = { ...before, subjects: "" };
    expect(entryFor(STUDENT, none, none)).toBeNull();
    expect(
      entryFor(STUDENT, before, {
        stream: STREAM_ID,
        subjects: "301 042 043 041 044",
        photo: true,
      }),
    ).toEqual({
      student_id: STUDENT,
      stream_id: STREAM_ID,
      subjects: ["301", "042", "043", "041", "044"],
      photo_signature_ready: true,
    });
  });
});

describe("Class XI and XII subjects screen", () => {
  it("shows board and stream issues and saves the changed rows", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["student.read_basic", "student.update_nonidentity"]));
    stub.routes[`PUT /bff/api/v1/sections/${SECTION}/senior-subjects`] = () =>
      Response.json({ recorded: 2, unchanged: 0, streams_recorded: 1, grid: GRID });
    const user = userEvent.setup();
    renderWithIntl(<SeniorSubjectsScreen />);
    await user.selectOptions(
      await screen.findByRole("combobox", { name: sm.section }),
      await screen.findByRole("option", { name: /Class XI/ }),
    );
    const table = await screen.findByRole("table", { name: sm.grid.tableLabel });
    expect(within(table).getByText(sm.streamIssue.no_stream)).toBeInTheDocument();
    expect(
      within(table).getByText(
        "Subjects: Mathematics or Applied Mathematics cannot be taken together (241)",
      ),
    ).toBeInTheDocument();
    await user.selectOptions(
      within(table).getByRole("combobox", { name: "Stream: Synthetica Senior" }),
      STREAM_ID,
    );
    const input = within(table).getByRole("textbox", {
      name: "Subjects in order (CBSE codes): Synthetica Senior",
    });
    await user.clear(input);
    await user.type(input, "301 041 999");
    expect(within(table).getByText(/Not in the CBSE list: 999/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save 1 student" })).toBeDisabled();
    await user.clear(input);
    await user.type(input, "301 041");
    await user.click(within(table).getByRole("button", { name: /Add the stream's subjects/ }));
    expect(input).toHaveValue("301 041 042 043");
    await user.click(screen.getByRole("button", { name: "Save 1 student" }));
    await waitFor(() =>
      expect(stub.callsTo(`PUT /bff/api/v1/sections/${SECTION}/senior-subjects`)).toHaveLength(1),
    );
    const [call] = stub.callsTo(`PUT /bff/api/v1/sections/${SECTION}/senior-subjects`);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      source: "parent_form",
      rows: [{ student_id: STUDENT, stream_id: STREAM_ID, subjects: ["301", "041", "042", "043"] }],
    });
    expect(await screen.findByText("Saved 2 values; 1 stream recorded.")).toBeInTheDocument();
  });

  it("is read-only without student.update_nonidentity", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.read_basic"]));
    const user = userEvent.setup();
    renderWithIntl(<SeniorSubjectsScreen />);
    await user.selectOptions(
      await screen.findByRole("combobox", { name: sm.section }),
      await screen.findByRole("option", { name: /Class XI/ }),
    );
    const table = await screen.findByRole("table", { name: sm.grid.tableLabel });
    expect(within(table).getAllByRole("textbox")[0]).toBeDisabled();
    expect(screen.queryByRole("button", { name: /^Save/ })).not.toBeInTheDocument();
  });

  it("says when the section is not Class XI or XII", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.read_basic"]));
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/senior-subjects`] = () =>
      Response.json({ ...GRID, applies: false, scheme: null, rows: [] });
    const user = userEvent.setup();
    renderWithIntl(<SeniorSubjectsScreen />);
    await user.selectOptions(
      await screen.findByRole("combobox", { name: sm.section }),
      await screen.findByRole("option", { name: /Class XI/ }),
    );
    expect(await screen.findByText(sm.grid.notSeniorTitle)).toBeInTheDocument();
  });
});

describe("Class XI and XII streams screen", () => {
  it("lists streams and adds one from a template", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["student.read_basic", "tenant.structure.manage"]));
    stub.routes["POST /bff/api/v1/senior-secondary/streams"] = () =>
      Response.json({ ...STREAM, id: "new" }, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<SeniorStreamsScreen />);
    expect(await screen.findByRole("heading", { name: STREAM.name })).toBeInTheDocument();
    expect(screen.getByText(/Physics 042 · everyone/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: sm.streams.add }));
    await user.selectOptions(
      screen.getByRole("combobox", { name: new RegExp(sm.streams.template) }),
      "science_pcm",
    );
    expect(screen.getByRole("textbox", { name: sm.streams.name })).toHaveValue("Science (PCM)");
    await user.click(screen.getByRole("button", { name: sm.streams.create }));
    await waitFor(() =>
      expect(stub.callsTo("POST /bff/api/v1/senior-secondary/streams")).toHaveLength(1),
    );
    const [call] = stub.callsTo("POST /bff/api/v1/senior-secondary/streams");
    expect(call?.headers.get("Idempotency-Key")).toBeTruthy();
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      sort_order: 0,
      name: "Science (PCM)",
      template_key: "science_pcm",
      subjects: [
        { code: "301", required: false },
        { code: "042", required: true },
      ],
    });
  });

  it("explains schools whose Class XI and XII are not CBSE", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["student.read_basic", "tenant.structure.manage"]));
    stub.routes["GET /bff/api/v1/senior-secondary/streams"] = () =>
      Response.json({ applies: false, streams: [] });
    renderWithIntl(<SeniorStreamsScreen />);
    expect(await screen.findByText(sm.notCbseTitle)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: sm.streams.add })).not.toBeInTheDocument();
  });
});

describe("Class XI and XII pre-check", () => {
  it("shows main and additional subjects and the Class XII mark split", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.read_basic"]));
    const sheet = (classCode: "XI" | "XII"): Precheck => ({
      class_code: classCode,
      profile_key: classCode === "XI" ? "cbse-registration-2027" : "cbse-loc-2027",
      scheme_key: "cbse-senior-secondary",
      scheme_version: 1,
      verified: false,
      applies: true,
      ready_count: 1,
      no_stream_count: 0,
      rows: [
        {
          student_id: STUDENT,
          admission_no: "A-201",
          display_name: "Synthetica Senior",
          class_section: `${classCode}-A`,
          stream: "Commerce",
          subjects: ["301", "055", "054", "030", "041", "065"].map((code, index) => ({
            position: index + 1,
            code,
            name: code === "055" ? "Accountancy" : `Subject ${code}`,
            main: index < 5,
            theory: 80,
            practical: 20,
            ia: 0,
          })),
          issues: [],
          stream_issues: [],
          ready: true,
        },
      ],
    });
    stub.routes["GET /bff/api/v1/senior-secondary/precheck"] = (request) =>
      Response.json(
        sheet(new URL(request.url).searchParams.get("class_code") === "XII" ? "XII" : "XI"),
      );
    const user = userEvent.setup();
    renderWithIntl(<SeniorPrecheckScreen />);
    const table = await screen.findByRole("table", { name: sm.precheck.tableLabel });
    expect(within(table).getAllByText(sm.main)).toHaveLength(5);
    expect(within(table).getAllByText(sm.additional)).toHaveLength(1);
    // A code of ours ("cbse-registration-2027") told the office nothing.
    expect(screen.queryByText(/cbse-registration-2027/)).toBeNull();
    expect(screen.getByText(/run the CBSE check/)).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: sm.precheck.classXii }));
    expect(await screen.findAllByText(/theory 80, practical 20, internal 0/)).not.toHaveLength(0);
    expect(screen.getByText(/cbse-loc-2027/)).toBeInTheDocument();
  });
});

describe("a student on a retired stream (web audit A2, FR-UX-AUD-002)", () => {
  it("their stream is named as retired, and saving other fields leaves it alone", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["student.read_basic", "student.update_nonidentity"]));
    const OLD = "0192f3a4-0000-7000-8000-00000000c0ff";
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/senior-subjects`] = () =>
      Response.json({ ...GRID, rows: GRID.rows.map((row) => ({ ...row, stream_id: OLD })) });
    const user = userEvent.setup();
    renderWithIntl(<SeniorSubjectsScreen />);
    await user.selectOptions(
      await screen.findByRole("combobox", { name: sm.section }),
      await screen.findByRole("option", { name: /Class XI/ }),
    );
    const stream = await screen.findByRole("combobox", { name: "Stream: Synthetica Senior" });
    expect(stream).toHaveValue(OLD);
    expect(within(stream).getByRole("option", { name: sm.grid.retiredStream })).toHaveProperty(
      "selected",
      true,
    );
    await user.selectOptions(stream, STREAM_ID);
    expect(within(stream).queryByRole("option", { name: sm.grid.retiredStream })).toBeNull();
  });
});
