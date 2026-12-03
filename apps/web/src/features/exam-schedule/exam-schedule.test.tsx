import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import {
  doorListsHref,
  gridCells,
  hallTicketsHref,
  roomGrid,
  scheduleBody,
  seatLabel,
  EXAM_KEYS,
  type ExamSchedule,
  type SeatingPlan,
} from "./data";
import { ExamsScreen } from "./ExamsScreen";
import { PlanScreen } from "./PlanScreen";
import { ScheduleScreen } from "./ScheduleScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/exam-schedule",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

// Synthetic fixtures only (invented names).
const id = (suffix: string) => `0192f3a4-0000-7000-8000-${suffix.padStart(12, "0")}`;
const EXAM = id("e1");
const CLASS = id("c9");
const ENG = id("s1");
const MAT = id("s2");
const SECTION = id("a9");
const ROOM = id("r1");
const PLAN = id("p1");

const SCHEDULE: ExamSchedule = {
  exam_id: EXAM,
  exam_name: "Half-yearly",
  academic_year_id: id("y1"),
  entries: [
    {
      id: id("x1"),
      class_id: CLASS,
      class_label: "Class IX",
      subject_id: ENG,
      subject_name: "English",
      sits_on: "2027-02-08",
      session: "FN",
      starts_at: "09:30:00",
      ends_at: "12:30:00",
      warnings: [{ code: "holiday", detail: "Synthetic Festival" }],
      version: 2,
    },
  ],
  sessions: [
    {
      sits_on: "2027-02-08",
      session: "FN",
      classes: 1,
      plan_id: PLAN,
      plan_status: "draft",
      seated: 2,
    },
  ],
  classes: [
    {
      class_id: CLASS,
      class_label: "Class IX",
      subjects: [
        { id: ENG, code: "ENG", name: "English", retired: false },
        { id: MAT, code: "MAT", name: "Mathematics", retired: false },
      ],
      sections: [{ id: SECTION, label: "Class IX A" }],
    },
  ],
  session_rules: [
    { session: "FN", label: "Forenoon", starts_at: "09:30:00", ends_at: "12:30:00" },
    { session: "AN", label: "Afternoon", starts_at: "14:00:00", ends_at: "17:00:00" },
  ],
  warnings: 1,
  schedule_version: "v1",
  can_manage: true,
};

const seat = (student: string, name: string, row: number, col: number, k: number) => ({
  student_id: student,
  full_name: name,
  roll_no: "1",
  admission_no: "SYN-1",
  class_id: CLASS,
  section_id: SECTION,
  section_label: "IX-A",
  bench_row: row,
  bench_column: col,
  bench_seat: k,
  label: seatLabel({ room_id: ROOM, bench_row: row, bench_column: col, bench_seat: k }, 2),
  version: 1,
});

const PLAN_VIEW: SeatingPlan = {
  id: PLAN,
  exam_id: EXAM,
  exam_name: "Half-yearly",
  sits_on: "2027-02-08",
  session: "FN",
  status: "draft",
  algorithm: "interleave-v1",
  students: 2,
  same_class_neighbours: 1,
  sitting_now: 2,
  not_seated: 0,
  locked_at: null,
  unlocked_at: null,
  unlock_reason: null,
  rooms: [
    {
      room_id: ROOM,
      name: "Synthetic Room 1",
      position: 1,
      bench_rows: 1,
      bench_columns: 2,
      seats_per_bench: 2,
      capacity: 4,
      seats: [seat(id("1"), "Asha Synthetic", 1, 1, 1), seat(id("2"), "Bala Synthetic", 1, 1, 2)],
      invigilators: [],
    },
  ],
  version: 4,
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function school(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
  stub.routes["GET /bff/api/v1/exams"] = () =>
    Response.json([
      {
        id: EXAM,
        academic_year_id: id("y1"),
        name: "Half-yearly",
        held_on: "2027-02-08",
        version: 1,
        locked: false,
        locked_at: null,
        unlocked_at: null,
        unlock_reason: null,
        scheme_key: null,
        exam_type: null,
        term: null,
        component: null,
      },
    ]);
  stub.routes["GET /bff/api/v1/invigilation-duties/mine"] = () => Response.json({ items: [] });
  stub.routes[`GET /bff/api/v1/exams/${EXAM}/schedule`] = () => Response.json(SCHEDULE);
  stub.routes[`GET /bff/api/v1/seating-plans/${PLAN}`] = () => Response.json(PLAN_VIEW);
  stub.routes["GET /bff/api/v1/exam-invigilators"] = () => Response.json({ items: [] });
  stub.routes["GET /bff/api/v1/exam-rooms"] = () => Response.json({ items: [] });
}

describe("exam schedule helpers (FR-EXM-003, FR-EXM-016)", () => {
  it("sends only cells with a date, keeping saved ids and versions", () => {
    const cells = gridCells(SCHEDULE);
    expect(cells.size).toBe(2);
    expect(scheduleBody(cells.values())).toEqual([
      {
        id: id("x1"),
        expected_version: 2,
        class_id: CLASS,
        subject_id: ENG,
        sits_on: "2027-02-08",
        session: "FN",
        starts_at: "09:30",
        ends_at: "12:30",
      },
    ]);
  });

  it("labels seats and lays a room out front row first, bench by bench", () => {
    expect(seatLabel({ room_id: ROOM, bench_row: 2, bench_column: 3, bench_seat: 1 }, 1)).toBe(
      "R2-B3",
    );
    expect(seatLabel({ room_id: ROOM, bench_row: 2, bench_column: 3, bench_seat: 2 }, 2)).toBe(
      "R2-B3-B",
    );
    const [row] = roomGrid(PLAN_VIEW.rooms[0]!);
    expect(row!.map((c) => c.label)).toEqual(["R1-B1-A", "R1-B1-B", "R1-B2-A", "R1-B2-B"]);
    expect(row!.map((c) => c.benchStart)).toEqual([false, false, true, false]);
    expect(row![0]!.seat?.full_name).toBe("Asha Synthetic");
  });

  it("print links go through the BFF", () => {
    expect(hallTicketsHref(EXAM, SECTION)).toBe(
      `/bff/api/v1/exams/${EXAM}/sections/${SECTION}/hall-tickets/print`,
    );
    expect(doorListsHref(PLAN)).toBe(`/bff/api/v1/seating-plans/${PLAN}/door-lists/print`);
  });
});

describe("exam schedule screens (FR-EXM-046)", () => {
  it("without exam.schedule.read it explains and loads nothing", async () => {
    school([]);
    renderWithIntl(<ExamsScreen />);
    expect(await screen.findByText("You can't see the exam schedule")).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/exams")).toHaveLength(0);
  });

  it("lists the year's exams", async () => {
    school(["exam.schedule.read"]);
    renderWithIntl(<ExamsScreen />);
    expect(await screen.findByRole("link", { name: "Half-yearly" })).toBeInTheDocument();
    expect(screen.getByText("You have no invigilation duty yet.")).toBeInTheDocument();
  });

  it("shows warnings, never fees, and saves the grid", async () => {
    school(["exam.schedule.read", "exam.schedule.manage"]);
    stub.routes[`PUT /bff/api/v1/exams/${EXAM}/schedule`] = () => Response.json(SCHEDULE);
    renderWithIntl(<ScheduleScreen examId={EXAM} />);
    expect(await screen.findByText("Holiday")).toBeInTheDocument();
    expect(screen.getByText("Hall tickets are never held back for fees")).toBeInTheDocument();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Date of Class IX Mathematics"), "2027-02-09");
    await user.click(screen.getByRole("button", { name: "Save date sheet" }));
    await waitFor(() =>
      expect(stub.callsTo(`PUT /bff/api/v1/exams/${EXAM}/schedule`)).toHaveLength(1),
    );
    const [call] = stub.callsTo(`PUT /bff/api/v1/exams/${EXAM}/schedule`);
    expect((JSON.parse(String(call!.body)) as { entries: unknown[] }).entries).toHaveLength(2);
  });

  it("FR-UI-095: one class's dates go to the same subjects of the others, and only Save sends them", async () => {
    school(["exam.schedule.read", "exam.schedule.manage"]);
    const X = "0192f3a4-0000-7000-8000-00000000cc10";
    const other = {
      class_id: X,
      class_label: "Class X",
      subjects: [
        {
          id: "0192f3a4-0000-7000-8000-00000000cc11",
          code: "eng",
          name: "English",
          retired: false,
        },
        { id: "0192f3a4-0000-7000-8000-00000000cc12", code: "HIN", name: "Hindi", retired: false },
      ],
      sections: [],
    };
    stub.routes[`GET /bff/api/v1/exams/${EXAM}/schedule`] = () =>
      Response.json({ ...SCHEDULE, classes: [...SCHEDULE.classes, other] });
    stub.routes[`PUT /bff/api/v1/exams/${EXAM}/schedule`] = () => Response.json(SCHEDULE);
    renderWithIntl(<ScheduleScreen examId={EXAM} />);
    const user = userEvent.setup();
    const copy = await screen.findAllByRole("button", { name: /Use these dates/ });
    expect(copy).toHaveLength(1);
    await user.click(copy[0]!);
    expect(screen.getByLabelText("Date of Class X English")).toHaveValue("08/02/2027");
    expect(screen.getByLabelText("Date of Class X Hindi")).toHaveValue("");
    expect(screen.getByText("1 date of Class IX copied. Check it, then save.")).toBeVisible();
    // Nothing left to copy, nothing sent.
    expect(screen.queryByRole("button", { name: /Use these dates/ })).toBeNull();
    expect(stub.callsTo(`PUT /bff/api/v1/exams/${EXAM}/schedule`)).toHaveLength(0);
    // A date that cannot be read must not count as "no paper".
    const english = screen.getByLabelText("Date of Class IX English");
    await user.clear(english);
    await user.type(english, "31/02/2027");
    await user.click(screen.getByRole("button", { name: "Save date sheet" }));
    expect(screen.getByText(/One of the dates cannot be read/)).toBeVisible();
    expect(stub.callsTo(`PUT /bff/api/v1/exams/${EXAM}/schedule`)).toHaveLength(0);
  });

  it("FR-UI-095: a student's seat is found by name", async () => {
    school(["exam.schedule.read", "exam.schedule.manage"]);
    renderWithIntl(<PlanScreen planId={PLAN} />);
    const user = userEvent.setup();
    const name = PLAN_VIEW.rooms[0]!.seats[0]!.full_name!;
    await user.type(await screen.findByRole("combobox", { name: "Find a student" }), name);
    await user.keyboard("{Enter}");
    const seat = document.getElementById(`seat-${PLAN_VIEW.rooms[0]!.seats[0]!.student_id}`);
    expect(seat).toHaveFocus();
    expect(seat).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(new RegExp(`^${name}: .*Synthetic Room 1`))).toBeVisible();
  });

  it("locking a plan marks the exam's schedule stale, so its session shows Locked (FR-EXM-019)", async () => {
    school(["exam.schedule.read", "exam.schedule.manage"]);
    vi.spyOn(window, "open").mockReturnValue(null);
    stub.routes[`POST /bff/api/v1/seating-plans/${PLAN}/lock`] = () =>
      Response.json({ ...PLAN_VIEW, status: "locked", version: 5 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    // The schedule read on the exam's page, still fresh when the user comes back to it.
    client.setQueryData(EXAM_KEYS.schedule(EXAM), SCHEDULE);
    renderWithIntl(<PlanScreen planId={PLAN} />, { queryClient: client });
    await userEvent.setup().click(await screen.findByRole("button", { name: /Lock and print/ }));
    await waitFor(() =>
      expect(client.getQueryState(EXAM_KEYS.schedule(EXAM))?.isInvalidated).toBe(true),
    );
  });

  it("saving invigilators refreshes the saver's own duties (FR-EXM-034, FR-EXM-036)", async () => {
    school(["exam.schedule.read", "exam.schedule.manage"]);
    stub.routes[`PUT /bff/api/v1/seating-plans/${PLAN}/invigilators`] = () =>
      Response.json({ ...PLAN_VIEW, version: 5 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    // "Your invigilation duties", read on the exam list and still fresh.
    client.setQueryData(EXAM_KEYS.mine, { items: [] });
    renderWithIntl(<PlanScreen planId={PLAN} />, { queryClient: client });
    await userEvent.setup().click(await screen.findByRole("button", { name: "Save invigilators" }));
    await waitFor(() =>
      expect(stub.callsTo(`PUT /bff/api/v1/seating-plans/${PLAN}/invigilators`)).toHaveLength(1),
    );
    await waitFor(() => expect(client.getQueryState(EXAM_KEYS.mine)?.isInvalidated).toBe(true));
  });

  it("swaps two students with the keyboard and the plan's version", async () => {
    school(["exam.schedule.read", "exam.schedule.manage"]);
    stub.routes[`POST /bff/api/v1/seating-plans/${PLAN}/seat-moves`] = () =>
      Response.json({ ...PLAN_VIEW, version: 5 });
    renderWithIntl(<PlanScreen planId={PLAN} />);
    const asha = await screen.findByRole("button", { name: /Seat R1-B1-A: Asha Synthetic/ });
    const user = userEvent.setup();
    asha.focus();
    await user.keyboard("{Enter}");
    expect(asha).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Seat R1-B2-A: empty" }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/seating-plans/${PLAN}/seat-moves`)).toHaveLength(1),
    );
    const [call] = stub.callsTo(`POST /bff/api/v1/seating-plans/${PLAN}/seat-moves`);
    expect(call!.headers.get("If-Match")).toBe('W/"4"');
    expect(JSON.parse(String(call!.body))).toMatchObject({
      student_id: id("1"),
      bench_row: 1,
      bench_column: 2,
      bench_seat: 1,
    });
  });
});

describe("the date sheet and seating plans do not lose work (web audit A2, FR-UX-AUD-005)", () => {
  const MANAGE = ["exam.schedule.read", "exam.schedule.manage"];
  const KUMAR = { membership_id: id("m1"), display_name: "Kumar Synthetic" };
  const LATHA = { membership_id: id("m2"), display_name: "Latha Synthetic" };

  it("says the date sheet was saved although the saved papers remount the grid", async () => {
    school(MANAGE);
    const saved = { ...SCHEDULE, entries: [{ ...SCHEDULE.entries[0]!, version: 3 }], warnings: 1 };
    stub.routes[`PUT /bff/api/v1/exams/${EXAM}/schedule`] = () => Response.json(saved);
    renderWithIntl(<ScheduleScreen examId={EXAM} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Save date sheet" }));
    expect(await screen.findByText(/^Saved/)).toBeInTheDocument();
    // Not any more once a paper is changed again.
    const [date] = screen.getAllByLabelText(/^Date of/);
    fireEvent.change(date!, { target: { value: "21/10/2026" } });
    expect(screen.queryByText(/^Saved/)).toBeNull();
  });

  it("never deletes a paper someone else added since the page was opened (FR-EXM-051)", async () => {
    school(MANAGE);
    const path = `PUT /bff/api/v1/exams/${EXAM}/schedule` as const;
    stub.routes[path] = () =>
      Response.json({ title: "Changed", status: 412, code: "schedule_changed" }, { status: 412 });
    renderWithIntl(<ScheduleScreen examId={EXAM} />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Save date sheet" }));
    expect(await screen.findByText("Someone else changed the date sheet")).toBeInTheDocument();
    const [call] = stub.callsTo(path);
    expect(JSON.parse(String(call!.body))).toMatchObject({ expected_schedule_version: "v1" });
  });

  it("shows the paper of a retired subject, and clearing its date removes it (FR-EXM-052)", async () => {
    school(MANAGE);
    const retired = {
      ...SCHEDULE,
      classes: SCHEDULE.classes.map((c) => ({
        ...c,
        subjects: c.subjects.map((s) => (s.id === ENG ? { ...s, retired: true } : s)),
      })),
    };
    stub.routes[`GET /bff/api/v1/exams/${EXAM}/schedule`] = () => Response.json(retired);
    stub.routes[`PUT /bff/api/v1/exams/${EXAM}/schedule`] = () => Response.json(SCHEDULE);
    renderWithIntl(<ScheduleScreen examId={EXAM} />);
    expect(await screen.findByText("Retired subject")).toBeInTheDocument();
    const user = userEvent.setup();
    await user.clear(screen.getByLabelText("Date of Class IX English"));
    await user.click(screen.getByRole("button", { name: "Save date sheet" }));
    await waitFor(() =>
      expect(stub.callsTo(`PUT /bff/api/v1/exams/${EXAM}/schedule`)).toHaveLength(1),
    );
    const [call] = stub.callsTo(`PUT /bff/api/v1/exams/${EXAM}/schedule`);
    expect((JSON.parse(String(call!.body)) as { entries: unknown[] }).entries).toHaveLength(0);
  });

  it("a remade plan replaces the cached one, which had the old seats and version", async () => {
    school(MANAGE);
    stub.routes["GET /bff/api/v1/exam-rooms"] = () =>
      Response.json({
        items: [
          {
            id: ROOM,
            name: "Synthetic Room 1",
            bench_rows: 1,
            bench_columns: 2,
            seats_per_bench: 2,
            capacity: 4,
            active: true,
            version: 1,
          },
        ],
      });
    stub.routes[`POST /bff/api/v1/exams/${EXAM}/seating-plans`] = () =>
      Response.json({ ...PLAN_VIEW, version: 9 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(EXAM_KEYS.plan(PLAN), PLAN_VIEW);
    renderWithIntl(<ScheduleScreen examId={EXAM} />, { queryClient: client });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Make again" }));
    await user.click(await screen.findByRole("checkbox", { name: /Synthetic Room 1/ }));
    const remake = screen.getAllByRole("button", { name: "Make again" }).at(-1)!;
    await user.click(remake);
    await waitFor(() =>
      expect(client.getQueryData<SeatingPlan>(EXAM_KEYS.plan(PLAN))?.version).toBe(9),
    );
  });

  it("locking keeps invigilators ticked but not saved yet", async () => {
    school(MANAGE);
    vi.spyOn(window, "open").mockReturnValue(null);
    stub.routes["GET /bff/api/v1/exam-invigilators"] = () => Response.json({ items: [KUMAR] });
    stub.routes[`POST /bff/api/v1/seating-plans/${PLAN}/lock`] = () =>
      Response.json({ ...PLAN_VIEW, status: "locked", version: 5 });
    renderWithIntl(<PlanScreen planId={PLAN} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "Kumar Synthetic" }));
    await user.click(screen.getByRole("button", { name: /Lock and print/ }));
    expect(await screen.findByRole("link", { name: /door lists/i })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Kumar Synthetic" })).toBeChecked();
  });

  it("an invigilator who left can be unticked, so the duties can be saved again", async () => {
    school(MANAGE);
    stub.routes["GET /bff/api/v1/exam-invigilators"] = () => Response.json({ items: [KUMAR] });
    stub.routes[`GET /bff/api/v1/seating-plans/${PLAN}`] = () =>
      Response.json({
        ...PLAN_VIEW,
        rooms: [{ ...PLAN_VIEW.rooms[0]!, invigilators: [LATHA] }],
      });
    stub.routes[`PUT /bff/api/v1/seating-plans/${PLAN}/invigilators`] = () =>
      Response.json({ ...PLAN_VIEW, version: 5 });
    renderWithIntl(<PlanScreen planId={PLAN} />);
    const user = userEvent.setup();
    const latha = await screen.findByRole("checkbox", { name: /Latha Synthetic/ });
    expect(latha).toBeChecked();
    await user.click(latha);
    await user.click(screen.getByRole("button", { name: "Save invigilators" }));
    await waitFor(() =>
      expect(stub.callsTo(`PUT /bff/api/v1/seating-plans/${PLAN}/invigilators`)).toHaveLength(1),
    );
    const [call] = stub.callsTo(`PUT /bff/api/v1/seating-plans/${PLAN}/invigilators`);
    expect(JSON.parse(String(call!.body))).toEqual({
      rooms: [{ room_id: ROOM, membership_ids: [] }],
    });
  });

  it("a hall-ticket PDF whose state cannot be read gives the button back", async () => {
    school(MANAGE);
    const FILE = id("f1");
    stub.routes[`POST /bff/api/v1/exams/${EXAM}/sections/${SECTION}/hall-tickets/pdf`] = () =>
      Response.json({ export_id: FILE, status: "queued" }, { status: 202 });
    stub.routes[`GET /bff/api/v1/hall-ticket-files/${FILE}`] = () => problem(404, "not_found");
    renderWithIntl(<ScheduleScreen examId={EXAM} />);
    const make = await screen.findByRole("button", { name: /PDF/ });
    await userEvent.setup().click(make);
    expect(await screen.findByText(messages.en.examSchedule.tickets.failed)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /PDF/ })).toBeEnabled();
  });

  it("my duties that cannot be loaded are not shown as none", async () => {
    school(["exam.schedule.read"]);
    stub.routes["GET /bff/api/v1/invigilation-duties/mine"] = () => problem(503, "unavailable");
    renderWithIntl(<ExamsScreen />);
    await screen.findByRole("link", { name: "Half-yearly" });
    await waitFor(() => expect(screen.getByRole("alert")).toBeInTheDocument());
    expect(screen.queryByText("You have no invigilation duty yet.")).not.toBeInTheDocument();
  });
});
