import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MarksScreen } from "@/features/insights/MarksScreen";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl, testQueryClient } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { teachersBySubject, type Subject, type SubjectCatalogue } from "./data";
import { SubjectsScreen } from "./SubjectsScreen";
import { SubjectTeachersScreen } from "./SubjectTeachersScreen";

/**
 * Subjects, subject teachers and the subject teacher's marks grid (FT-02; ADR-0060;
 * FR-MRK-026..040). Synthetic data only.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/settings/structure/subjects",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const t = messages.en.subjects;
const tm = messages.en.marks;
const YEAR = "0192f3a4-0000-7000-8000-000000000b01";
const CLASS = "0192f3a4-0000-7000-8000-000000000b02";
const SECTION = "0192f3a4-0000-7000-8000-000000000b03";
const MAT = "0192f3a4-0000-7000-8000-000000000b04";
const ENG = "0192f3a4-0000-7000-8000-000000000b05";
const TEACHER = "0192f3a4-0000-7000-8000-000000000b06";
const EXAM = "0192f3a4-0000-7000-8000-000000000b07";
const STUDENT = "0192f3a4-0000-7000-8000-000000000b08";

function subject(id: string, code: string, name: string, extra: Partial<Subject> = {}): Subject {
  return {
    id,
    academic_year_id: YEAR,
    class_id: CLASS,
    code,
    name,
    max_marks: "100.00",
    optional: false,
    language_group: null,
    position: 10,
    source: "default",
    retired: false,
    in_use: false,
    version: 1,
    ...extra,
  };
}

function catalogue(): SubjectCatalogue {
  return {
    academic_year_id: YEAR,
    defaults_verified: false,
    classes: [
      {
        class_id: CLASS,
        label: "Class IX",
        board: "BSEAP",
        subjects: [
          subject(MAT, "MAT", "Mathematics", { in_use: true }),
          subject(ENG, "ENG", "English", { language_group: "second_language" }),
        ],
      },
    ],
  };
}

const SECTION_OUT = { id: SECTION, class_id: CLASS, academic_year_id: YEAR, label: "IX-A" };

let stub: BffStub;

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/academic-years"] = () =>
    page([
      {
        id: YEAR,
        label: "2026-27",
        starts_on: "2026-06-01",
        ends_on: "2027-03-31",
        is_current: true,
        archived_at: null,
        in_use: true,
        version: 1,
      },
    ]);
  stub.routes["GET /bff/api/v1/classes"] = () =>
    page([
      {
        id: CLASS,
        code: "IX",
        display_en: "Class IX",
        display_te: "",
        sort_order: 120,
        archived_at: null,
        in_use: true,
        version: 1,
      },
    ]);
  stub.routes["GET /bff/api/v1/sections"] = () =>
    page([
      {
        id: SECTION,
        academic_year_id: YEAR,
        class_id: CLASS,
        name: "A",
        class_teacher_membership_id: null,
        archived_at: null,
        in_use: true,
        version: 1,
      },
    ]);
  stub.routes[`GET /bff/api/v1/academic-years/${YEAR}/subjects`] = () => Response.json(catalogue());
  stub.routes[`GET /bff/api/v1/academic-years/${YEAR}/subject-mapping`] = () =>
    Response.json({
      academic_year_id: YEAR,
      truncated: false,
      items: [
        {
          class_id: CLASS,
          class_label: "Class IX",
          subject_text: "Maths",
          papers: 12,
          exams: 2,
          suggestion: { id: MAT, code: "MAT", name: "Mathematics" },
        },
      ],
    });
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

describe("subject helpers", () => {
  it("groups teachers by subject", () => {
    const grouped = teachersBySubject([
      { subject_id: MAT, membership_id: "a" },
      { subject_id: MAT, membership_id: "b" },
      { subject_id: ENG, membership_id: "c" },
    ]);
    expect(grouped.get(MAT)).toEqual(["a", "b"]);
    expect(grouped.get(ENG)).toEqual(["c"]);
  });
});

describe("subjects screen (FR-MRK-026..029)", () => {
  it("lists each class's subjects; readers get no changes", async () => {
    signedIn(["student.read_basic"]);
    renderWithIntl(<SubjectsScreen />);
    const table = await screen.findByRole("table");
    expect(within(table).getByText("Mathematics")).toBeVisible();
    expect(within(table).getByText(t.language.second_language)).toBeVisible();
    expect(within(table).getByText(t.state.inUse)).toBeVisible();
    expect(screen.queryByRole("button", { name: t.add.trigger })).toBeNull();
    expect(screen.queryByText(t.defaults.title)).toBeNull();
    expect(screen.queryByText(t.mapping.title)).toBeNull();
  });

  it("adds the board's subjects and says they are unverified", async () => {
    signedIn(["student.read_basic", "tenant.structure.manage"]);
    stub.routes[`POST /bff/api/v1/academic-years/${YEAR}/subjects/defaults`] = () =>
      Response.json({ added: 7, classes: 1, skipped_no_board: 0, verified: false });
    const user = userEvent.setup();
    renderWithIntl(<SubjectsScreen />);
    // Every class has subjects already: the once-a-year card is folded.
    await user.click(await screen.findByText(t.defaults.title));
    expect(screen.getByText(t.defaults.unverified)).toBeVisible();
    await user.click(screen.getByRole("button", { name: t.defaults.add }));
    expect(await screen.findByText(/Added 7 subjects to 1 class/)).toBeVisible();
    const [call] = stub.callsTo(`POST /bff/api/v1/academic-years/${YEAR}/subjects/defaults`);
    expect(JSON.parse(String(call?.body))).toEqual({});
  });

  it("keeps the code and name of a subject used in marks read-only", async () => {
    signedIn(["student.read_basic", "tenant.structure.manage"]);
    const user = userEvent.setup();
    renderWithIntl(<SubjectsScreen />);
    const [edit] = await screen.findAllByRole("button", { name: t.edit.trigger });
    await user.click(edit as HTMLElement);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(t.edit.inUse)).toBeVisible();
    expect(within(dialog).getByLabelText(t.fields.name)).toHaveAttribute("readonly");
  });

  it("previews a mapping before linking old subject names", async () => {
    signedIn(["student.read_basic", "exam.manage"]);
    stub.routes[`POST /bff/api/v1/academic-years/${YEAR}/subject-mapping/preview`] = () =>
      Response.json({
        subject: { id: MAT, code: "MAT", name: "Mathematics" },
        papers: 12,
        exams: 2,
        locked_exams: 1,
        conflicts: 0,
      });
    stub.routes[`POST /bff/api/v1/academic-years/${YEAR}/subject-mapping`] = () =>
      Response.json({ mapped: 12, exams: 2 });
    const user = userEvent.setup();
    const client = testQueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    renderWithIntl(<SubjectsScreen />, "en", client);
    await user.click(await screen.findByRole("button", { name: t.mapping.preview }));
    await user.click(await screen.findByRole("button", { name: "Link 12 marks" }));
    expect(await screen.findByText(/Linked 12 marks/)).toBeVisible();
    // The linked papers show on the marks grid and report cards: those keys refetch (Q3 journey).
    const keys = invalidate.mock.calls.map(([filters]) => filters?.queryKey);
    expect(keys).toEqual(
      expect.arrayContaining([
        ["staff", "exams"],
        ["staff", "marks"],
        ["staff", "report-cards"],
      ]),
    );
    const [call] = stub.callsTo(`POST /bff/api/v1/academic-years/${YEAR}/subject-mapping`);
    expect(JSON.parse(String(call?.body))).toEqual({
      class_id: CLASS,
      subject_text: "Maths",
      subject_id: MAT,
      expected_papers: 12,
    });
  });

  it("never offers to link while a student has both marks", async () => {
    signedIn(["student.read_basic", "exam.manage"]);
    stub.routes[`POST /bff/api/v1/academic-years/${YEAR}/subject-mapping/preview`] = () =>
      Response.json({
        subject: { id: MAT, code: "MAT", name: "Mathematics" },
        papers: 12,
        exams: 2,
        locked_exams: 0,
        conflicts: 1,
      });
    const user = userEvent.setup();
    renderWithIntl(<SubjectsScreen />);
    await user.click(await screen.findByRole("button", { name: t.mapping.preview }));
    expect(await screen.findByText(/already has a mark for this subject/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Link 12 marks" })).toBeDisabled();
  });
});

describe("subject teachers screen (FR-MRK-030, 031)", () => {
  it("saves one teacher per subject", async () => {
    signedIn(["student.read_basic", "subject.allocate"]);
    stub.routes["GET /bff/api/v1/subject-allocations/teachers"] = () =>
      Response.json({ teachers: [{ membership_id: TEACHER, display_name: "Synthetic Lakshmi" }] });
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/subject-allocations`] = () =>
      Response.json({
        section: SECTION_OUT,
        subjects: catalogue().classes[0]?.subjects ?? [],
        allocations: [],
      });
    stub.routes[`PUT /bff/api/v1/sections/${SECTION}/subject-allocations`] = () =>
      Response.json({ section: SECTION_OUT, subjects: [], allocations: [] });
    const user = userEvent.setup();
    renderWithIntl(<SubjectTeachersScreen />);
    await screen.findByRole("option", { name: "Class IX A" });
    await user.selectOptions(screen.getByRole("combobox", { name: t.teachers.section }), SECTION);
    await user.selectOptions(
      await screen.findByRole("combobox", { name: "Teacher of Mathematics" }),
      TEACHER,
    );
    await user.click(screen.getByRole("button", { name: t.teachers.save }));
    expect(await screen.findByText(t.teachers.saved)).toBeVisible();
    const [call] = stub.callsTo(`PUT /bff/api/v1/sections/${SECTION}/subject-allocations`);
    expect(JSON.parse(String(call?.body))).toEqual({
      allocations: [{ subject_id: MAT, membership_id: TEACHER }],
    });
  });

  it("does not count a teacher who can no longer enter marks (FR-DDA-251)", async () => {
    signedIn(["student.read_basic", "subject.allocate"]);
    const GONE = "0192f3a4-0000-7000-8000-000000000b09";
    stub.routes["GET /bff/api/v1/subject-allocations/teachers"] = () =>
      Response.json({ teachers: [{ membership_id: TEACHER, display_name: "Synthetic Lakshmi" }] });
    // The API names no one for a teacher who left or lost the role.
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/subject-allocations`] = () =>
      Response.json({
        section: SECTION_OUT,
        subjects: catalogue().classes[0]?.subjects ?? [],
        allocations: [
          { subject_id: MAT, membership_id: GONE, display_name: null },
          { subject_id: ENG, membership_id: TEACHER, display_name: "Synthetic Lakshmi" },
        ],
      });
    const user = userEvent.setup();
    renderWithIntl(<SubjectTeachersScreen />);
    await screen.findByRole("option", { name: "Class IX A" });
    await user.selectOptions(screen.getByRole("combobox", { name: t.teachers.section }), SECTION);
    const maths = await screen.findByRole("combobox", { name: "Teacher of Mathematics" });
    expect(maths).toHaveValue("");
    expect(maths).toHaveAccessibleDescription(t.teachers.formerTeacher);
    expect(screen.getByText("1 subject without a teacher")).toBeVisible();
    expect(screen.queryByText(t.teachers.allGiven)).not.toBeInTheDocument();
  });

  it("tells others they can't choose subject teachers", async () => {
    signedIn(["student.read_basic"]);
    renderWithIntl(<SubjectTeachersScreen />);
    expect(await screen.findByText(t.teachers.noAccessTitle)).toBeVisible();
  });
});

describe("subject teacher's marks (FR-MRK-032..034)", () => {
  beforeEach(() => {
    stub.routes["GET /bff/api/v1/exams"] = () =>
      Response.json([
        {
          id: EXAM,
          academic_year_id: YEAR,
          name: "Synthetic SA1",
          held_on: "2026-11-10",
          version: 1,
          locked: false,
          locked_at: null,
          unlocked_at: null,
          unlock_reason: null,
        },
      ]);
    stub.routes["GET /bff/api/v1/subject-allocations/mine"] = () =>
      Response.json({
        academic_year_id: YEAR,
        allocations: [{ section: SECTION_OUT, subject: subject(MAT, "MAT", "Mathematics") }],
      });
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
      Response.json({
        section: SECTION_OUT,
        exam: {
          id: EXAM,
          academic_year_id: YEAR,
          name: "Synthetic SA1",
          held_on: "2026-11-10",
          version: 1,
          locked: false,
          locked_at: null,
          unlocked_at: null,
          unlock_reason: null,
        },
        subjects: ["Mathematics"],
        columns: [
          {
            subject: "Mathematics",
            subject_id: MAT,
            code: "MAT",
            max_marks: "80.00",
            optional: false,
          },
        ],
        subject_scope: "allocated",
        students: [
          {
            student: {
              student_id: STUDENT,
              full_name: "Synthetica Kumar",
              admission_no: "SYN-1",
              roll_no: "1",
            },
            marks: [
              {
                subject: "Mathematics",
                subject_id: MAT,
                max_marks: "80.00",
                marks: "60.00",
                absent: false,
                version: 1,
                changed_after_lock: false,
              },
            ],
            percent: null,
          },
        ],
      });
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks/history`] = () =>
      Response.json({ section: SECTION_OUT, exam: { id: EXAM }, changes: [] });
  });

  it("offers only the allocated sections and subject, without the overall percentage", async () => {
    signedIn(["student.read_basic", "marks.subject.read", "marks.subject.record"]);
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
      Response.json({ written: 1, unchanged: 0 });
    const user = userEvent.setup();
    renderWithIntl(<MarksScreen />);
    await screen.findByRole("option", { name: "IX-A" });
    await screen.findByRole("option", { name: /Synthetic SA1/ });
    await user.selectOptions(screen.getByRole("combobox", { name: tm.section }), SECTION);
    await user.selectOptions(screen.getByRole("combobox", { name: tm.exam }), EXAM);
    expect(await screen.findByText(tm.subjectTeacher.scopeNote)).toBeVisible();
    expect(screen.queryByRole("columnheader", { name: tm.columns.percent })).toBeNull();
    expect(screen.queryByText(tm.import.title)).toBeNull();
    const subjectBox = screen.getByRole("combobox", { name: tm.entry.subject });
    await user.selectOptions(subjectBox, "Mathematics");
    expect(screen.getByLabelText(tm.entry.max)).toHaveValue("80");
    await user.type(screen.getByLabelText("Marks of Synthetica Kumar"), "70");
    await user.click(screen.getByRole("button", { name: tm.entry.save }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`)).toHaveLength(
        1,
      ),
    );
    const [call] = stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`);
    expect(JSON.parse(String(call?.body))).toMatchObject({
      entries: [{ subject: "Mathematics", subject_id: MAT, marks: "70", expected_version: 1 }],
    });
  });

  it("explains a refusal for another subject", async () => {
    signedIn(["student.read_basic", "marks.subject.read", "marks.subject.record"]);
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
      problem(422, "validation_error", {
        errors: [
          {
            field: "entries.0.subject",
            code: "subject_not_allocated",
            message_key: "errors.subject_not_allocated",
          },
        ],
      });
    const user = userEvent.setup();
    renderWithIntl(<MarksScreen />);
    await screen.findByRole("option", { name: "IX-A" });
    await screen.findByRole("option", { name: /Synthetic SA1/ });
    await user.selectOptions(screen.getByRole("combobox", { name: tm.section }), SECTION);
    await user.selectOptions(screen.getByRole("combobox", { name: tm.exam }), EXAM);
    await user.selectOptions(
      await screen.findByRole("combobox", { name: tm.entry.subject }),
      "Mathematics",
    );
    await user.type(screen.getByLabelText("Marks of Synthetica Kumar"), "70");
    await user.click(screen.getByRole("button", { name: tm.entry.save }));
    expect(
      await screen.findByText(messages.en.insights.problems.subject_not_allocated),
    ).toBeVisible();
  });
});

describe("subjects screen messages (web audit A2, FR-UX-AUD-003, FR-UX-AUD-006)", () => {
  it("says the old name was linked although its row leaves the list", async () => {
    signedIn(["student.read_basic", "exam.manage"]);
    const MAP = `/bff/api/v1/academic-years/${YEAR}/subject-mapping`;
    stub.routes[`POST ${MAP}/preview`] = () =>
      Response.json({
        subject: { id: MAT, code: "MAT", name: "Mathematics" },
        papers: 12,
        exams: 2,
        locked_exams: 0,
        conflicts: 0,
      });
    stub.routes[`POST ${MAP}`] = () => {
      stub.routes[`GET ${MAP}`] = () => Response.json({ items: [], truncated: false });
      return Response.json({ mapped: 12, exams: 2 });
    };
    const user = userEvent.setup();
    renderWithIntl(<SubjectsScreen />);
    await user.click(await screen.findByRole("button", { name: t.mapping.preview }));
    await user.click(await screen.findByRole("button", { name: "Link 12 marks" }));
    expect(await screen.findByText(t.mapping.none)).toBeVisible();
    expect(screen.getByText(/Linked 12 marks/)).toBeVisible();
  });

  it("a school without an academic year is told so, not left loading", async () => {
    signedIn(["student.read_basic"]);
    stub.routes["GET /bff/api/v1/academic-years"] = () => page([]);
    renderWithIntl(<SubjectsScreen />);
    expect(await screen.findByText("Add an academic year first")).toBeVisible();
    expect(screen.queryByText("Loading…")).not.toBeInTheDocument();
  });
});
