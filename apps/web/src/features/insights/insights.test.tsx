import { QueryClient } from "@tanstack/react-query";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { ALL_STRUCTURE_KEYS } from "@/features/academic-structure/data";
import { AFTER_PROMOTION_KEYS } from "@/features/promotions/data";
import { resetUnsavedGuardForTesting } from "@/features/sheets/unsaved";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import type * as Upload from "@/features/imports/upload";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { uploadDocument } from "@/features/imports/upload";
import { notificationHref } from "@/features/notifications/data";
import { ApiError } from "@/lib/bff/query";
import { clearDeviceDrafts } from "@/lib/device-drafts";
import { formatDate } from "@/lib/format";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { expectOneCall, fireTwice } from "@/test/double-submit";
import { intlErrors, messages, renderWithIntl, testQueryClient } from "@/test/render";
import { SECTION, me, structureRoutes } from "@/test/school-fixtures";
import { AttendanceScreen } from "./AttendanceScreen";
import { recentMonths } from "./MonthRegister";
import {
  columnLetter,
  looksLikeAadhaar,
  todayIst,
  type AttendanceDay,
  type Flag,
  type FlagDetail,
  type Settings,
  type Summary,
  type Timeline,
} from "./data";
import { noteSchema } from "./schemas";
import { FlagDetailScreen } from "./FlagDetailScreen";
import { FlagsScreen } from "./FlagsScreen";
import { MarksScreen } from "./MarksScreen";
import { StudentInsights } from "./StudentInsights";

const push = vi.fn();
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/flags",
    useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const uploads = vi.hoisted(() => ({ next: "0192f3a4-0000-7000-8000-00000000d0c1" }));
vi.mock("@/features/imports/upload", async (importOriginal) => {
  const actual = await importOriginal<typeof Upload>();
  return { ...actual, uploadDocument: vi.fn(() => Promise.resolve(uploads.next)) };
});

const en = messages.en;
const FLAG = "0192f3a4-0000-7000-8000-00000000f501";
const STUDENT_ID = "0192f3a4-0000-7000-8000-00000000e501";
const OTHER_STUDENT = "0192f3a4-0000-7000-8000-00000000e502";
const OWNER = "0192f3a4-0000-7000-8000-0000000000b1";
const NEW_OWNER = "0192f3a4-0000-7000-8000-0000000000b9";
const YEAR = "0192f3a4-0000-7000-8000-0000000000y1";
const CLASS = "0192f3a4-0000-7000-8000-0000000000c9";

const READ = ["insights.read", "student.read_sensitive"];
const TEACHER = [...READ, "insights.note", "insights.act"];
const PRINCIPAL = [...TEACHER, "insights.manage"];

function flag(overrides: Partial<Flag> = {}): Flag {
  return {
    id: FLAG,
    student: {
      id: STUDENT_ID,
      full_name: "Synthetica Ravi",
      admission_no: "SYN-0001",
      section_label: "IX-A",
    },
    indicator: "attendance",
    rule: "attendance_streak",
    evidence: { days: 3, from: "2026-09-22", to: "2026-09-24", threshold: 3 },
    status: "open",
    owner: { membership_id: OWNER, display_name: "Synthetic Teacher" },
    raised_on: "2026-09-24",
    due_on: "2026-10-01",
    overdue: true,
    review_on: null,
    review_due: false,
    actioned: false,
    first_action_at: null,
    closed_at: null,
    close_reason: null,
    raised_by: null,
    version: 4,
    ...overrides,
  };
}

function detail(overrides: Partial<FlagDetail> = {}): FlagDetail {
  return {
    ...flag(),
    actions: [
      {
        id: "0192f3a4-0000-7000-8000-00000000f601",
        kind: "raised",
        acted_on: "2026-09-24",
        note: null,
        by: null,
        created_at: "2026-09-24T12:10:00Z",
      },
    ],
    ...overrides,
  };
}

const SUMMARY: Summary = {
  since: "2026-08-30",
  raised: 4,
  actioned_on_time: 3,
  actioned_late: 0,
  not_actioned: 1,
  overdue: 1,
  open: 2,
  review_due: 0,
};

function settings(): Settings {
  return {
    rules: [
      {
        key: "attendance_streak",
        indicator: "attendance",
        enabled: true,
        can_disable: false,
        threshold: 3,
        default: 3,
        min: 2,
        max: 5,
        window: null,
        min_days: null,
      },
      {
        key: "attendance_rate",
        indicator: "attendance",
        enabled: true,
        can_disable: true,
        threshold: 75,
        default: 75,
        min: 60,
        max: 90,
        window: 30,
        min_days: 10,
      },
    ],
    rules_version: 1,
    due_days: 7,
    version: 0,
    updated_at: null,
  };
}

function section() {
  return { id: SECTION, class_id: CLASS, academic_year_id: YEAR, label: "IX-A" };
}

function day(overrides: Partial<AttendanceDay> = {}): AttendanceDay {
  return {
    section: section(),
    on_date: todayIst(),
    marked: false,
    draft_keep_hours: 24,
    students: [
      {
        student: {
          student_id: STUDENT_ID,
          full_name: "Synthetica Ravi",
          admission_no: "SYN-0001",
          roll_no: "1",
        },
        status: null,
        version: 0,
      },
      {
        student: {
          student_id: OTHER_STUDENT,
          full_name: "Synthetica Anjali",
          admission_no: "SYN-0002",
          roll_no: "2",
        },
        status: null,
        version: 0,
      },
    ],
    counts: {},
    ...overrides,
  };
}

function timeline(): Timeline {
  return {
    student: {
      id: STUDENT_ID,
      full_name: "Synthetica Ravi",
      admission_no: "SYN-0001",
      section_label: "IX-A",
    },
    indicators: {
      attendance: {
        days: 20,
        present: 16,
        late: 1,
        absent: 3,
        leave: 0,
        half_day: 0,
        rate: 85,
        streak: 3,
        concern: true,
      },
      behaviour: { concerns: 1, window_days: 30, concern: false },
      course: {
        exam_id: "0192f3a4-0000-7000-8000-00000000ea01",
        percent: 62.5,
        previous_percent: 70,
        change: -7.5,
        concern: false,
      },
    },
    items: [
      { kind: "flag", on: "2026-09-24", flag: detail() },
      {
        kind: "note",
        on: "2026-09-20",
        note: {
          id: "0192f3a4-0000-7000-8000-00000000ab01",
          student_id: STUDENT_ID,
          category: "concern",
          noted_on: "2026-09-20",
          text: "Synthetic note: seemed tired in class.",
          by: { membership_id: OWNER, display_name: "Synthetic Teacher" },
          created_at: "2026-09-20T09:00:00Z",
        },
      },
      {
        kind: "exam",
        on: "2026-08-10",
        exam: {
          exam_id: "0192f3a4-0000-7000-8000-00000000ea01",
          name: "Formative assessment 1",
          percent: 62.5,
          papers: 5,
          absent_papers: 0,
        },
      },
      {
        kind: "attendance_month",
        on: "2026-09-01",
        attendance: {
          month: "2026-09",
          days: 20,
          present: 16,
          late: 1,
          absent: 3,
          leave: 0,
          half_day: 0,
          marks: [],
        },
      },
      {
        kind: "enrolment",
        on: "2026-06-12",
        enrolment: {
          section_label: "IX-A",
          status: "active",
          started_on: "2026-06-12",
          ended_on: null,
        },
      },
    ],
  };
}

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  push.mockReset();
  Object.assign(stub.routes, structureRoutes());
  stub.routes["GET /bff/api/v1/insights/summary"] = () => Response.json(SUMMARY);
  stub.routes["GET /bff/api/v1/insights/settings"] = () => Response.json(settings());
});
afterEach(() => {
  uninstallBffStub();
  // An unsaved attendance day holds the page's unsaved-changes guard (XA-05).
  resetUnsavedGuardForTesting();
  // FT-11: an unsent day kept on the device must not leak into the next test.
  clearDeviceDrafts();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

describe("flags list (US-1705, US-1706, US-1708; FR-EW-009, FR-EW-015)", () => {
  it("shows my flags with the reason in words and overdue in words", async () => {
    signedIn(TEACHER);
    stub.routes["GET /bff/api/v1/insights/flags"] = () => page([flag()]);
    renderWithIntl(<FlagsScreen />);
    const link = await screen.findByRole("link", { name: "Synthetica Ravi" });
    expect(link).toHaveAttribute("href", `/flags/${FLAG}`);
    const row = link.closest("tr") as HTMLElement;
    expect(
      within(row).getByText(/Absent 3 school days in a row \(22\/09\/2026 to 24\/09\/2026\)/),
    ).toBeVisible();
    expect(within(row).getByText(en.insights.overdue)).toBeVisible();
    expect(screen.getByText(en.insights.purpose)).toBeVisible();
    // Counts only (FR-EW-015): 3 of 4 acted on in time.
    expect(await screen.findByText("75%")).toBeVisible();
    const call = stub.callsTo("GET /bff/api/v1/insights/flags")[0];
    expect(call?.url.searchParams.get("view")).toBe("mine");
    expect(call?.url.searchParams.get("status")).toBeNull();
    // Only the principal changes rules.
    // The rules are read once a term: folded under the list.
    await userEvent.click(await screen.findByText(en.insights.rules.title));
    expect(screen.getByText(en.insights.rules.names.attendance_rate)).toBeVisible();
    expect(screen.queryByRole("button", { name: en.insights.rules.save })).toBeNull();
  });

  it("pages through more than 100 flags; a new filter starts at the first page (docs/09 §2)", async () => {
    signedIn(TEACHER);
    const second = "0192f3a4-0000-7000-8000-00000000f5f2";
    stub.routes["GET /bff/api/v1/insights/flags"] = (_request, url) =>
      url.searchParams.get("cursor") === "flags-2"
        ? page([
            flag({ id: second, student: { ...flag().student, full_name: "Synthetica Page Two" } }),
          ])
        : Response.json({ data: [flag()], next_cursor: "flags-2" });
    renderWithIntl(<FlagsScreen />);
    expect(await screen.findByRole("link", { name: "Synthetica Ravi" })).toBeVisible();
    const pager = screen.getByRole("navigation", { name: en.insights.pagesLabel });
    await userEvent.click(within(pager).getByRole("button", { name: /Next/ }));
    expect(await screen.findByRole("link", { name: "Synthetica Page Two" })).toBeVisible();
    expect(
      stub.callsTo("GET /bff/api/v1/insights/flags").at(-1)?.url.searchParams.get("cursor"),
    ).toBe("flags-2");
    await userEvent.selectOptions(screen.getByLabelText(en.insights.statusLabel), "closed");
    await waitFor(() =>
      expect(
        stub.callsTo("GET /bff/api/v1/insights/flags").at(-1)?.url.searchParams.get("status"),
      ).toBe("closed"),
    );
    expect(
      stub.callsTo("GET /bff/api/v1/insights/flags").at(-1)?.url.searchParams.get("cursor"),
    ).toBeNull();
  });

  it("asks for the school view and a status filter", async () => {
    signedIn(TEACHER);
    stub.routes["GET /bff/api/v1/insights/flags"] = () => page([]);
    renderWithIntl(<FlagsScreen />);
    expect(await screen.findByText(en.insights.emptyTitle)).toBeVisible();
    await userEvent.click(screen.getByRole("radio", { name: en.insights.view.all }));
    await userEvent.selectOptions(screen.getByLabelText(en.insights.statusLabel), "closed");
    await waitFor(() =>
      expect(
        stub
          .callsTo("GET /bff/api/v1/insights/flags")
          .some(
            (c) =>
              c.url.searchParams.get("view") === "all" &&
              c.url.searchParams.get("status") === "closed",
          ),
      ).toBe(true),
    );
  });

  it("FR-EW-030 lists the flags whose review is due, shown as a chip", async () => {
    signedIn(TEACHER);
    stub.routes["GET /bff/api/v1/insights/flags"] = () => page([]);
    renderWithIntl(<FlagsScreen />);
    expect(await screen.findByText(en.insights.emptyTitle)).toBeVisible();
    await userEvent.selectOptions(screen.getByLabelText(en.insights.dueLabel), "review_due");
    await waitFor(() =>
      expect(
        stub.callsTo("GET /bff/api/v1/insights/flags").at(-1)?.url.searchParams.get("due"),
      ).toBe("review_due"),
    );
    expect(
      await screen.findByRole("button", {
        name: `Remove filter ${en.insights.dueLabel}: ${en.insights.reviewDue}`,
      }),
    ).toBeVisible();
  });

  it("shows active filters as chips; removing one asks for the default again", async () => {
    signedIn(TEACHER);
    stub.routes["GET /bff/api/v1/insights/flags"] = () => page([]);
    renderWithIntl(<FlagsScreen />);
    expect(await screen.findByText(en.insights.emptyTitle)).toBeVisible();
    await userEvent.selectOptions(screen.getByLabelText(en.insights.statusLabel), "closed");
    const chip = await screen.findByRole("button", {
      name: `Remove filter ${en.insights.statusLabel}: ${en.insights.filter.closed}`,
    });
    await userEvent.click(chip);
    await waitFor(() =>
      expect(
        stub.callsTo("GET /bff/api/v1/insights/flags").at(-1)?.url.searchParams.get("status"),
      ).toBeNull(),
    );
    expect(screen.getByLabelText(en.insights.statusLabel)).toHaveValue("active");
  });

  it("says who can see flags when the user may not", async () => {
    signedIn(["student.read_basic"]);
    renderWithIntl(<FlagsScreen />);
    expect(await screen.findByText(en.insights.noAccessTitle)).toBeVisible();
    expect(stub.callsTo("GET /bff/api/v1/insights/flags")).toHaveLength(0);
  });

  it("the principal saves thresholds with If-Match; the AP rule cannot be switched off", async () => {
    signedIn(PRINCIPAL);
    stub.routes["GET /bff/api/v1/insights/flags"] = () => page([]);
    stub.routes["PUT /bff/api/v1/insights/settings"] = () =>
      Response.json({ ...settings(), version: 1 });
    renderWithIntl(<FlagsScreen />);
    await userEvent.click(await screen.findByText(en.insights.rules.title));
    const input = screen.getByLabelText(
      `Threshold for ${en.insights.rules.names.attendance_rate} (60 to 90)`,
    );
    await userEvent.clear(input);
    await userEvent.type(input, "80");
    // Only one on/off switch: attendance_rate (attendance_streak is always on). It is named
    // after its rule, not just "On" (several switches would otherwise sound the same).
    expect(screen.getAllByRole("checkbox")).toHaveLength(1);
    expect(
      screen.getByRole("checkbox", {
        name: `Use the rule ${en.insights.rules.names.attendance_rate}`,
      }),
    ).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: en.insights.rules.save }));
    await waitFor(() => expect(stub.callsTo("PUT /bff/api/v1/insights/settings")).toHaveLength(1));
    const call = stub.callsTo("PUT /bff/api/v1/insights/settings")[0];
    expect(call?.headers.get("If-Match")).toBe('W/"0"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      rules: {
        attendance_streak: { threshold: 3 },
        attendance_rate: { threshold: 80, enabled: true },
      },
    });
    expect(await screen.findByText(en.insights.rules.saved)).toBeVisible();
  });
});

describe("flag detail and intervention log (US-1706; FR-EW-007, FR-EW-014)", () => {
  it("logs an action with an idempotency key and closes with If-Match", async () => {
    signedIn(TEACHER);
    stub.routes[`GET /bff/api/v1/insights/flags/${FLAG}`] = () => Response.json(detail());
    stub.routes[`POST /bff/api/v1/insights/flags/${FLAG}/actions`] = () =>
      Response.json(detail({ status: "in_progress" }), { status: 201 });
    stub.routes[`POST /bff/api/v1/insights/flags/${FLAG}/close`] = () =>
      Response.json(detail({ status: "closed" }));
    renderWithIntl(<FlagDetailScreen flagId={FLAG} />);
    expect(await screen.findByText(en.insights.log.kind.raised)).toBeVisible();
    // Reassign and erase are for the principal only.
    expect(screen.queryByRole("button", { name: en.insights.assign.open })).toBeNull();
    expect(screen.queryByRole("button", { name: en.insights.erase.open })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: en.insights.action.add }));
    const dialog = await screen.findByRole("dialog", { name: en.insights.action.title });
    await userEvent.selectOptions(
      within(dialog).getByLabelText(en.insights.action.kind),
      "called_parent",
    );
    await userEvent.type(within(dialog).getByLabelText(en.insights.action.note), "Synthetic call.");
    await userEvent.click(within(dialog).getByRole("button", { name: en.insights.action.save }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/insights/flags/${FLAG}/actions`)).toHaveLength(1),
    );
    const action = stub.callsTo(`POST /bff/api/v1/insights/flags/${FLAG}/actions`)[0];
    expect(action?.headers.get("Idempotency-Key")).toBeTruthy();
    expect(JSON.parse(action?.body ?? "{}")).toEqual({
      kind: "called_parent",
      acted_on: todayIst(),
      note: "Synthetic call.",
    });

    await userEvent.click(screen.getByRole("button", { name: en.insights.close.open }));
    const close = await screen.findByRole("dialog", { name: en.insights.close.title });
    await userEvent.selectOptions(
      within(close).getByLabelText(en.insights.close.reasonLabel),
      "support_in_place",
    );
    await userEvent.click(within(close).getByRole("button", { name: en.insights.close.save }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/insights/flags/${FLAG}/close`)).toHaveLength(1),
    );
    const closed = stub.callsTo(`POST /bff/api/v1/insights/flags/${FLAG}/close`)[0];
    expect(closed?.headers.get("If-Match")).toBe('W/"4"');
    expect(JSON.parse(closed?.body ?? "{}")).toEqual({ reason: "support_in_place" });
  });

  it("refuses a 12-digit number in an action note before sending it", async () => {
    signedIn(TEACHER);
    stub.routes[`GET /bff/api/v1/insights/flags/${FLAG}`] = () => Response.json(detail());
    renderWithIntl(<FlagDetailScreen flagId={FLAG} />);
    await userEvent.click(await screen.findByRole("button", { name: en.insights.action.add }));
    const dialog = await screen.findByRole("dialog", { name: en.insights.action.title });
    await userEvent.selectOptions(within(dialog).getByLabelText(en.insights.action.kind), "other");
    await userEvent.type(within(dialog).getByLabelText(en.insights.action.note), "2345 6789 0123");
    await userEvent.click(within(dialog).getByRole("button", { name: en.insights.action.save }));
    expect(await within(dialog).findByText(en.validation.noAadhaar)).toBeVisible();
    expect(stub.callsTo(`POST /bff/api/v1/insights/flags/${FLAG}/actions`)).toHaveLength(0);
  });

  it("the principal gives the flag to an eligible member with If-Match", async () => {
    signedIn(PRINCIPAL);
    stub.routes[`GET /bff/api/v1/insights/flags/${FLAG}`] = () => Response.json(detail());
    stub.routes[`GET /bff/api/v1/insights/flags/${FLAG}/owners`] = () =>
      Response.json([
        { membership_id: OWNER, display_name: "Synthetic Teacher", roles: ["class_teacher"] },
        { membership_id: NEW_OWNER, display_name: "Synthetic Principal", roles: ["principal"] },
      ]);
    stub.routes[`POST /bff/api/v1/insights/flags/${FLAG}/assign`] = () =>
      Response.json(
        detail({ owner: { membership_id: NEW_OWNER, display_name: "Synthetic Principal" } }),
      );
    renderWithIntl(<FlagDetailScreen flagId={FLAG} />);
    await userEvent.click(await screen.findByRole("button", { name: en.insights.assign.open }));
    const dialog = await screen.findByRole("dialog", { name: en.insights.assign.title });
    await userEvent.selectOptions(
      within(dialog).getByLabelText(en.insights.assign.owner),
      NEW_OWNER,
    );
    await userEvent.click(within(dialog).getByRole("button", { name: en.insights.assign.save }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/insights/flags/${FLAG}/assign`)).toHaveLength(1),
    );
    const call = stub.callsTo(`POST /bff/api/v1/insights/flags/${FLAG}/assign`)[0];
    expect(call?.headers.get("If-Match")).toBe('W/"4"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ owner_membership_id: NEW_OWNER });
  });

  it("explains a closed flag in plain words", async () => {
    signedIn(TEACHER);
    stub.routes[`GET /bff/api/v1/insights/flags/${FLAG}`] = () => Response.json(detail());
    stub.routes[`POST /bff/api/v1/insights/flags/${FLAG}/close`] = () =>
      problem(409, "flag_closed");
    renderWithIntl(<FlagDetailScreen flagId={FLAG} />);
    await userEvent.click(await screen.findByRole("button", { name: en.insights.close.open }));
    const dialog = await screen.findByRole("dialog", { name: en.insights.close.title });
    await userEvent.selectOptions(
      within(dialog).getByLabelText(en.insights.close.reasonLabel),
      "improved",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: en.insights.close.save }));
    expect(await within(dialog).findByText(en.insights.errors.flag_closed.title)).toBeVisible();
  });
});

describe("one reachable section is chosen by itself (FR-UX-SEL-001, T2-1)", () => {
  const TWO_SECTIONS = "0192f3a4-0000-7000-8000-00000000e00b";

  function twoSections() {
    stub.routes["GET /bff/api/v1/sections"] = () =>
      Response.json({
        data: [
          { id: SECTION, class_id: CLASS, academic_year_id: YEAR, name: "A" },
          { id: TWO_SECTIONS, class_id: CLASS, academic_year_id: YEAR, name: "B" },
        ],
        next_cursor: null,
      });
  }

  it("attendance: a class teacher with one section sees that section's day at once", async () => {
    signedIn(["attendance.read", "attendance.record"]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () => Response.json(day());
    renderWithIntl(<AttendanceScreen />);
    const picker = await screen.findByLabelText(en.attendance.section);
    await waitFor(() => expect(picker).toHaveValue(SECTION));
    expect(await screen.findByText(en.attendance.notMarkedYet)).toBeVisible();
  });

  it("FR-DDA-366: offers only the classes a permission is held for (two roles)", async () => {
    // Exam coordinator and class teacher: every section is listed for them (student list),
    // attendance is their own section only (GET /me `scoped_permissions`, FR-IAM-040).
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(
        me(["attendance.read", "attendance.record"], {
          roles: ["class_teacher", "exam_coordinator"],
          scoped_permissions: ["attendance.read", "attendance.record"],
          scopes: [{ type: "section", ref: SECTION }],
        }),
      );
    twoSections();
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () => Response.json(day());
    renderWithIntl(<AttendanceScreen />);
    expect(await screen.findByText(en.attendance.notMarkedYet)).toBeVisible();
    const picker = screen.getByLabelText(en.attendance.section);
    const offered = within(picker)
      .getAllByRole("option")
      .map((option) => option.getAttribute("value"))
      .filter(Boolean);
    expect(offered).toEqual([SECTION]);
  });

  it("attendance: with two sections nothing is chosen", async () => {
    signedIn(["attendance.read", "attendance.record"]);
    twoSections();
    renderWithIntl(<AttendanceScreen />);
    const picker = await screen.findByLabelText(en.attendance.section);
    await waitFor(() => expect(within(picker).getAllByRole("option")).toHaveLength(3));
    expect(picker).toHaveValue("");
    expect(stub.callsTo(`GET /bff/api/v1/sections/${SECTION}/attendance`)).toHaveLength(0);
  });

  it("marks: a class teacher with one section has it chosen; two are left to pick", async () => {
    signedIn(["marks.read", "marks.record"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([]);
    const first = renderWithIntl(<MarksScreen />);
    const picker = await screen.findByLabelText(en.marks.section);
    await waitFor(() => expect(picker).toHaveValue(SECTION));
    first.unmount();

    twoSections();
    renderWithIntl(<MarksScreen />);
    const again = await screen.findByLabelText(en.marks.section);
    await waitFor(() => expect(within(again).getAllByRole("option")).toHaveLength(3));
    expect(again).toHaveValue("");
  });

  it("marks: a subject teacher with one allocated section has it chosen", async () => {
    signedIn(["marks.subject.read", "marks.subject.record"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([]);
    stub.routes["GET /bff/api/v1/subject-allocations/mine"] = () =>
      Response.json({
        academic_year_id: YEAR,
        allocations: [
          { section: { id: SECTION, label: "IX-A" }, subject: { id: "s1", name: "Maths" } },
        ],
      });
    renderWithIntl(<MarksScreen />);
    // The picker is swapped for the allocated one once GET /me says "subject teacher".
    await waitFor(() => expect(screen.getByLabelText(en.marks.section)).toHaveValue(SECTION));
    expect(screen.getByLabelText(en.marks.section)).not.toBeDisabled();
  });
});

describe("attendance (US-1701, US-1702; FR-ATT-001..004)", () => {
  it("marks a section's day: everyone starts present, one absent is saved", async () => {
    signedIn(["attendance.read", "attendance.record"]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () => Response.json(day());
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/attendance`] = () =>
      Response.json({ written: 2, unchanged: 0, dates: [todayIst()] });
    renderWithIntl(<AttendanceScreen />);
    const picker = await screen.findByLabelText(en.attendance.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    expect(await screen.findByText(en.attendance.notMarkedYet)).toBeVisible();
    const anjali = screen.getByRole("group", { name: "Attendance of Synthetica Anjali" });
    await userEvent.click(within(anjali).getByRole("radio", { name: en.attendance.status.absent }));
    await userEvent.click(screen.getByRole("button", { name: en.attendance.save }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)).toHaveLength(1),
    );
    const call = stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      source: "mark",
      entries: [
        { student_id: STUDENT_ID, on_date: todayIst(), status: "present", expected_version: 0 },
        { student_id: OTHER_STUDENT, on_date: todayIst(), status: "absent", expected_version: 0 },
      ],
    });
    expect(await screen.findByText("Saved 2 entries.")).toBeVisible();
    expect(
      stub
        .callsTo(`GET /bff/api/v1/sections/${SECTION}/attendance`)[0]
        ?.url.searchParams.get("date"),
    ).toBe(todayIst());
  });

  it("counts as you tap, marks everyone present again and keeps Save in the sticky bar", async () => {
    signedIn(["attendance.read", "attendance.record"]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () => Response.json(day());
    renderWithIntl(<AttendanceScreen />);
    const picker = await screen.findByLabelText(en.attendance.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    expect(await screen.findByText("2 present")).toBeVisible();
    expect(screen.getByText("0 absent")).toBeVisible();
    // A day not marked yet is not saved, even with everyone present.
    expect(screen.getByText(en.ui.saveBar.unsaved)).toBeVisible();
    const ravi = screen.getByRole("group", { name: "Attendance of Synthetica Ravi" });
    await userEvent.click(within(ravi).getByRole("radio", { name: en.attendance.status.late }));
    expect(screen.getByText("1 present")).toBeVisible();
    expect(screen.getByText("1 late")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: en.attendance.allPresent }));
    expect(screen.getByText("2 present")).toBeVisible();
    expect(within(ravi).getByRole("radio", { name: en.attendance.status.present })).toBeChecked();
    const save = screen.getByRole("button", { name: en.attendance.save });
    expect(save).toHaveAttribute("type", "submit");
    expect(save.closest("[data-dirty]")).not.toBeNull();
  });

  it("imports a sheet: problems name the cell, a clean preview saves as an import", async () => {
    signedIn(["attendance.read", "attendance.record"]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () => Response.json(day());
    let previews = 0;
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/attendance/sheet`] = () => {
      previews += 1;
      return Response.json(
        previews === 1
          ? {
              entries: [],
              dates: ["2026-09-01"],
              students: 1,
              issues: [{ row: 3, column: 3, code: "bad_code" }],
              issue_count: 1,
            }
          : {
              entries: [{ student_id: STUDENT_ID, on_date: "2026-09-01", status: "absent" }],
              dates: ["2026-09-01"],
              students: 1,
              issues: [],
              issue_count: 0,
              skipped: [{ row: 2, column: 2, code: "aadhaar_full_number_rejected" }],
              skipped_count: 1,
            },
      );
    };
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/attendance`] = () =>
      Response.json({ written: 1, unchanged: 0, dates: ["2026-09-01"] });
    renderWithIntl(<AttendanceScreen />);
    const picker = await screen.findByLabelText(en.attendance.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    const file = new File(["Admission no.,01/09/2026\nSYN-0001,X\n"], "september.csv", {
      type: "text/csv",
    });
    await userEvent.click(await screen.findByText(en.attendance.import.title));
    await userEvent.upload(await screen.findByLabelText(en.insights.sheet.file), file);
    await userEvent.click(screen.getByRole("button", { name: en.insights.sheet.read }));
    expect(await screen.findByText("C3")).toBeVisible();
    expect(screen.getByText(en.insights.sheet.codes.bad_code)).toBeVisible();
    expect(screen.getByText(en.insights.sheet.fixFirst)).toBeVisible();
    expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)).toHaveLength(0);

    await userEvent.upload(screen.getByLabelText(en.insights.sheet.file), file);
    await userEvent.click(screen.getByRole("button", { name: en.insights.sheet.read }));
    // FR-DDA-563: a skipped Aadhaar cell is named and does not stop the save.
    const save = await screen.findByRole("button", { name: "Save 1 entry" });
    expect(screen.getByText(/^1 cell holds a full Aadhaar number/)).toBeVisible();
    expect(screen.getByText("B2")).toBeVisible();
    await userEvent.click(save);
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)).toHaveLength(1),
    );
    expect(
      JSON.parse(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)[0]?.body ?? "{}"),
    ).toEqual({
      source: "import",
      entries: [{ student_id: STUDENT_ID, on_date: "2026-09-01", status: "absent" }],
    });
    const preview = stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance/sheet`)[0];
    expect(JSON.parse(preview?.body ?? "{}")).toEqual({ document_id: uploads.next });
  });

  it("a sheet read again after a lost answer reuses its upload keys (WD-07, FR-ATT-004)", async () => {
    signedIn(["attendance.read", "attendance.record"]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () => Response.json(day());
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/attendance/sheet`] = () =>
      Response.json({ entries: [], dates: [], students: 0, issues: [], issue_count: 0 });
    const upload = vi.mocked(uploadDocument);
    upload.mockClear();
    upload.mockRejectedValueOnce(new ApiError(502, "bad_gateway"));
    renderWithIntl(<AttendanceScreen />);
    const picker = await screen.findByLabelText(en.attendance.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    const file = new File(["Admission no.,01/09/2026\n"], "september.csv", {
      type: "text/csv",
      lastModified: 1,
    });
    await userEvent.click(await screen.findByText(en.attendance.import.title));
    await userEvent.upload(await screen.findByLabelText(en.insights.sheet.file), file);
    await userEvent.click(screen.getByRole("button", { name: en.insights.sheet.read }));
    await screen.findByText(en.errors.api.bad_gateway.title);
    await userEvent.upload(screen.getByLabelText(en.insights.sheet.file), file);
    await userEvent.click(screen.getByRole("button", { name: en.insights.sheet.read }));
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(2));
    const keys = upload.mock.calls.map((call) => call[3]?.keys);
    expect(keys[0]?.register).toBeTruthy();
    expect(keys[1]).toEqual(keys[0]);
  });

  it("shows the month register with register codes, printable on A4 landscape", async () => {
    signedIn(["attendance.read"]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () => Response.json(day());
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance/month`] = () =>
      Response.json({
        section: section(),
        month: todayIst().slice(0, 7),
        school_days: ["2026-09-01", "2026-09-02"],
        students: [
          {
            student: day().students[0]?.student,
            days: { "2026-09-01": "present", "2026-09-02": "absent" },
            counts: { present: 1, absent: 1 },
          },
          {
            student: day().students[1]?.student,
            days: { "2026-09-01": "present" },
            counts: { present: 1, absent: 0 },
            left_on: "2026-09-01",
          },
        ],
      });
    const { container } = renderWithIntl(<AttendanceScreen />);
    const picker = await screen.findByLabelText(en.attendance.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    // Read only: no save button and the import is not offered.
    expect(await screen.findByText(en.attendance.notMarkedYet)).toBeVisible();
    expect(screen.queryByRole("button", { name: en.attendance.save })).toBeNull();
    expect(screen.queryByLabelText(en.insights.sheet.file)).toBeNull();
    await userEvent.click(screen.getByRole("radio", { name: en.attendance.view.month }));
    const table = await screen.findByRole("table");
    expect(within(table).getByText("A")).toBeVisible();
    // FR-ATT-095: a student who left is on the register, marked with the date and not absent
    // on the days after it; the note is printed (nothing hides it on paper).
    const until = within(table).getByText(
      en.attendance.leftOn.replace("{date}", formatDate("2026-09-01") ?? ""),
    );
    const cells = within(until.closest("tr")!).getAllByRole("cell");
    expect(cells.slice(2).map((cell) => cell.textContent)).toEqual([
      expect.stringMatching(/^P/),
      "",
      // FR-FIT-083: days present, then days absent.
      "1",
      "0",
    ]);
    expect(until.closest('[data-print="hide"]')).toBeNull();
    expect(
      within(table).getAllByText(en.attendance.leftOn.split("{")[0] ?? "", { exact: false }),
    ).toHaveLength(1);
    // The code is read out in words too (header "Absent" + the cell).
    expect(within(table).getAllByText(en.attendance.status.absent)).toHaveLength(2);
    expect(container.querySelector('[data-print="landscape"]')).not.toBeNull();
    expect(screen.getByRole("button", { name: en.attendance.print })).toBeVisible();
    // XA-02 (FR-ATT-003): the printed register names its section and month in words (the
    // pickers do not print), not "2026-11".
    const monthName = new Intl.DateTimeFormat("en", {
      month: "long",
      year: "numeric",
      timeZone: "UTC",
    }).format(new Date(`${todayIst().slice(0, 7)}-01T00:00:00Z`));
    expect(
      screen.getByRole("heading", { name: `Register of IX-A for ${monthName}` }),
    ).toBeVisible();
    expect(screen.queryByText(todayIst().slice(0, 7), { exact: false })).toBeNull();
    expect(
      stub
        .callsTo(`GET /bff/api/v1/sections/${SECTION}/attendance/month`)[0]
        ?.url.searchParams.get("month"),
    ).toBe(todayIst().slice(0, 7));
  });

  it.each([
    ["a structure write", ALL_STRUCTURE_KEYS],
    ["a promotion", AFTER_PROMOTION_KEYS],
  ])(
    "the section picker shows a new year's sections after %s without a reload (XA-04, FR-TEN-010, FR-TEN-011)",
    async (_, keys) => {
      signedIn(["attendance.read", "attendance.record"]);
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      renderWithIntl(<AttendanceScreen />, "en", client);
      const picker = await screen.findByLabelText(en.attendance.section);
      await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
      const NEXT_YEAR = "0192f3a4-0000-7000-8000-0000000000y2";
      const NEW_SECTION = "0192f3a4-0000-7000-8000-00000000e009";
      // The office makes 2027-28 the current year (structure) or promotes into it.
      stub.routes["GET /bff/api/v1/academic-years"] = () =>
        Response.json({
          data: [
            { id: YEAR, is_current: false },
            { id: NEXT_YEAR, is_current: true },
          ],
          next_cursor: null,
        });
      stub.routes["GET /bff/api/v1/sections"] = () =>
        Response.json({
          data: [
            { id: SECTION, class_id: CLASS, academic_year_id: YEAR, name: "A" },
            { id: NEW_SECTION, class_id: CLASS, academic_year_id: NEXT_YEAR, name: "B" },
          ],
          next_cursor: null,
        });
      await act(() =>
        Promise.all(keys.map((queryKey) => client.invalidateQueries({ queryKey: [...queryKey] }))),
      );
      await waitFor(() =>
        expect(within(picker).queryByRole("option", { name: /B$/ })).not.toBeNull(),
      );
      expect(within(picker).queryByRole("option", { name: /A$/ })).toBeNull();
    },
  );

  describe("saving and leaving a marked day (XA-05, XA-06, FR-ATT-002)", () => {
    async function openDay(marked: boolean) {
      signedIn(["attendance.read", "attendance.record"]);
      stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () =>
        Response.json(
          marked
            ? day({
                marked: true,
                students: day().students.map((row) => ({ ...row, status: "present" })),
              })
            : day(),
        );
      stub.routes[`POST /bff/api/v1/sections/${SECTION}/attendance`] = () =>
        Response.json({ written: 1, unchanged: 0, dates: [todayIst()] });
      renderWithIntl(<AttendanceScreen />);
      const picker = await screen.findByLabelText(en.attendance.section);
      await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
      await userEvent.selectOptions(picker, SECTION);
      await screen.findByRole("group", { name: "Attendance of Synthetica Anjali" });
    }

    it("a correction sends only the students whose status changed (XA-06)", async () => {
      await openDay(true);
      const anjali = screen.getByRole("group", { name: "Attendance of Synthetica Anjali" });
      await userEvent.click(
        within(anjali).getByRole("radio", { name: en.attendance.status.absent }),
      );
      await userEvent.click(screen.getByRole("button", { name: en.attendance.save }));
      await waitFor(() =>
        expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)).toHaveLength(1),
      );
      expect(
        JSON.parse(
          stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)[0]?.body ?? "{}",
        ),
      ).toEqual({
        source: "mark",
        entries: [
          { student_id: OTHER_STUDENT, on_date: todayIst(), status: "absent", expected_version: 0 },
        ],
      });
    });

    it("saving a marked day with no change sends nothing (XA-06)", async () => {
      await openDay(true);
      await userEvent.click(screen.getByRole("button", { name: en.attendance.save }));
      expect(await screen.findByText("Nothing changed.")).toBeVisible();
      expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)).toHaveLength(0);
    });

    it("asks before another date or view drops unsaved statuses; warns on unload (XA-05)", async () => {
      await openDay(false);
      const question = "You have unsaved attendance for 2 students. Discard them?";
      // Unsaved: leaving the page asks the browser's own question.
      const unload = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(unload);
      expect(unload.defaultPrevented).toBe(true);

      await userEvent.click(screen.getByRole("radio", { name: en.attendance.view.month }));
      let dialog = await screen.findByRole("dialog", { name: en.attendance.discard.title });
      expect(within(dialog).getByText(question)).toBeVisible();
      await userEvent.click(
        within(dialog).getByRole("button", { name: en.attendance.discard.keep }),
      );
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(screen.getByRole("radio", { name: en.attendance.view.day })).toBeChecked();
      expect(
        screen.getByRole("group", { name: "Attendance of Synthetica Anjali" }),
      ).toBeInTheDocument();

      fireEvent.change(screen.getByLabelText(en.attendance.date), {
        target: { value: "2026-09-01" },
      });
      dialog = await screen.findByRole("dialog", { name: en.attendance.discard.title });
      await userEvent.click(
        within(dialog).getByRole("button", { name: en.attendance.discard.discard }),
      );
      await waitFor(() =>
        expect(
          stub
            .callsTo(`GET /bff/api/v1/sections/${SECTION}/attendance`)
            .map((call) => call.url.searchParams.get("date")),
        ).toContain("2026-09-01"),
      );
      expect(screen.getByLabelText(en.attendance.date)).toHaveValue("2026-09-01");
    });

    it("a saved day switches without asking (XA-05)", async () => {
      await openDay(true);
      await userEvent.click(screen.getByRole("radio", { name: en.attendance.view.month }));
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(screen.getByRole("radio", { name: en.attendance.view.month })).toBeChecked();
    });
  });

  it("refuses a file that is not a sheet before uploading", async () => {
    signedIn(["attendance.read", "attendance.record"]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () => Response.json(day());
    renderWithIntl(<AttendanceScreen />);
    const picker = await screen.findByLabelText(en.attendance.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    await userEvent.click(await screen.findByText(en.attendance.import.title));
    await userEvent.upload(
      await screen.findByLabelText(en.insights.sheet.file),
      new File(["x"], "photo.jpg", { type: "image/jpeg" }),
      { applyAccept: false },
    );
    await userEvent.click(screen.getByRole("button", { name: en.insights.sheet.read }));
    expect(await screen.findByText(en.insights.sheet.fileProblem.fileType)).toBeVisible();
  });
});

describe("marks (US-1703; FR-MRK-001..003)", () => {
  it("enters one subject's marks with AB for absent", async () => {
    const EXAM = "0192f3a4-0000-7000-8000-00000000ea01";
    const exam = {
      id: EXAM,
      academic_year_id: YEAR,
      name: "Formative assessment 1",
      held_on: "2026-08-10",
      version: 1,
    };
    signedIn(["marks.read", "marks.record"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([exam]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
      Response.json({
        section: section(),
        exam,
        subjects: [],
        students: day().students.map((row) => ({ student: row.student, marks: [], percent: null })),
      });
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
      Response.json({ written: 2, unchanged: 0, dates: [] });
    renderWithIntl(<MarksScreen />);
    const picker = await screen.findByLabelText(en.marks.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    const exams = screen.getByLabelText(en.marks.exam);
    await waitFor(() => expect(within(exams).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(exams, EXAM);
    // Only exam.manage holders add exams.
    expect(screen.queryByRole("button", { name: en.marks.newExam.submit })).toBeNull();
    await userEvent.type(await screen.findByLabelText(en.marks.entry.subject), "Telugu");
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "42.5");
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Anjali"), "ab");
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`)).toHaveLength(
        1,
      ),
    );
    const call = stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`)[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      source: "mark",
      entries: [
        {
          student_id: STUDENT_ID,
          subject: "Telugu",
          max_marks: "100",
          marks: "42.5",
          absent: false,
          expected_version: 0,
        },
        {
          student_id: OTHER_STUDENT,
          subject: "Telugu",
          max_marks: "100",
          marks: null,
          absent: true,
          expected_version: 0,
        },
      ],
    });
  });

  it("refuses marks above the maximum before sending", async () => {
    const EXAM = "0192f3a4-0000-7000-8000-00000000ea01";
    const exam = {
      id: EXAM,
      academic_year_id: YEAR,
      name: "Formative assessment 1",
      held_on: "2026-08-10",
      version: 1,
    };
    signedIn(["marks.read", "marks.record"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([exam]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
      Response.json({
        section: section(),
        exam,
        subjects: [],
        students: day().students.map((row) => ({ student: row.student, marks: [], percent: null })),
      });
    renderWithIntl(<MarksScreen />);
    const picker = await screen.findByLabelText(en.marks.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    const exams = screen.getByLabelText(en.marks.exam);
    await waitFor(() => expect(within(exams).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(exams, EXAM);
    await userEvent.type(await screen.findByLabelText(en.marks.entry.subject), "Telugu");
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "142");
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    expect(await screen.findByText(en.marks.entry.problem.marksInvalid)).toBeVisible();
    // The box itself says what to fix.
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(
      screen.getByText(
        "Type a number from 0 to 100, or AB. Leave it empty if the student does not write this subject.",
      ),
    ).toBeVisible();
    expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`)).toHaveLength(
      0,
    );
  });

  it("on a phone shows one student at a time and saves the same entries", async () => {
    const EXAM = "0192f3a4-0000-7000-8000-00000000ea01";
    const exam = {
      id: EXAM,
      academic_year_id: YEAR,
      name: "Formative assessment 1",
      held_on: "2026-08-10",
      version: 1,
    };
    const original = window.matchMedia;
    window.matchMedia = ((query: string) => ({
      matches: query.includes("40rem"),
      media: query,
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    })) as typeof window.matchMedia;
    try {
      signedIn(["marks.read", "marks.record"]);
      stub.routes["GET /bff/api/v1/exams"] = () => Response.json([exam]);
      stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
        Response.json({
          section: section(),
          exam,
          subjects: [],
          students: day().students.map((row) => ({
            student: row.student,
            marks: [],
            percent: null,
          })),
        });
      stub.routes[`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
        Response.json({ written: 2, unchanged: 0, dates: [] });
      renderWithIntl(<MarksScreen />);
      const picker = await screen.findByLabelText(en.marks.section);
      await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
      await userEvent.selectOptions(picker, SECTION);
      const exams = screen.getByLabelText(en.marks.exam);
      await waitFor(() => expect(within(exams).getAllByRole("option").length).toBeGreaterThan(1));
      await userEvent.selectOptions(exams, EXAM);
      await userEvent.type(await screen.findByLabelText(en.marks.entry.subject), "Telugu");
      expect(screen.getByText("Student 1 of 2")).toBeVisible();
      expect(screen.getByRole("button", { name: en.marks.entry.previous })).toBeDisabled();
      await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "42.5");
      expect(screen.queryByLabelText("Marks of Synthetica Anjali")).toBeNull();
      await userEvent.click(screen.getByRole("button", { name: en.marks.entry.next }));
      expect(screen.getByText("Student 2 of 2")).toBeVisible();
      await userEvent.type(screen.getByLabelText("Marks of Synthetica Anjali"), "ab");
      await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
      await waitFor(() =>
        expect(
          stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`),
        ).toHaveLength(1),
      );
      const call = stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`)[0];
      expect(JSON.parse(call?.body ?? "{}").entries).toEqual([
        {
          student_id: STUDENT_ID,
          subject: "Telugu",
          max_marks: "100",
          marks: "42.5",
          absent: false,
          expected_version: 0,
        },
        {
          student_id: OTHER_STUDENT,
          subject: "Telugu",
          max_marks: "100",
          marks: null,
          absent: true,
          expected_version: 0,
        },
      ]);
    } finally {
      window.matchMedia = original;
    }
  });

  describe("switching exam (XA-01, FR-MRK-002, FR-MRK-004)", () => {
    const EXAM_A = "0192f3a4-0000-7000-8000-00000000ea01";
    const EXAM_B = "0192f3a4-0000-7000-8000-00000000ea02";
    const examOf = (id: string, name: string) => ({
      id,
      academic_year_id: YEAR,
      name,
      held_on: "2026-08-10",
      version: 1,
    });
    const gridOf = (exam: ReturnType<typeof examOf>) => ({
      section: section(),
      exam,
      subjects: [],
      students: day().students.map((row) => ({ student: row.student, marks: [], percent: null })),
    });

    async function openExams() {
      signedIn(["marks.read", "marks.record"]);
      const a = examOf(EXAM_A, "Formative assessment 1");
      const b = examOf(EXAM_B, "Formative assessment 2");
      stub.routes["GET /bff/api/v1/exams"] = () => Response.json([a, b]);
      stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM_A}/marks`] = () =>
        Response.json(gridOf(a));
      stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM_B}/marks`] = () =>
        Response.json(gridOf(b));
      // The app's cache keeps a grid no screen is watching (default gcTime), as in the browser.
      renderWithIntl(
        <MarksScreen />,
        "en",
        new QueryClient({ defaultOptions: { queries: { retry: false } } }),
      );
      const picker = await screen.findByLabelText(en.marks.section);
      await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
      await userEvent.selectOptions(picker, SECTION);
      const exams = screen.getByLabelText(en.marks.exam);
      await waitFor(() => expect(within(exams).getAllByRole("option").length).toBeGreaterThan(2));
      // Exam B was looked at first, so its grid is cached when the teacher comes back to it.
      await userEvent.selectOptions(exams, EXAM_B);
      await screen.findByText("Marks for Formative assessment 2");
      await userEvent.selectOptions(exams, EXAM_A);
      await screen.findByText("Marks for Formative assessment 1");
      return exams;
    }

    it("typed marks for one exam are not kept for another", async () => {
      const exams = await openExams();
      await userEvent.type(await screen.findByLabelText(en.marks.entry.subject), "Telugu");
      await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "42");
      await userEvent.selectOptions(exams, EXAM_B);
      await screen.findByText("Marks for Formative assessment 2");
      expect(screen.getByLabelText(en.marks.entry.subject)).toHaveValue("");
      expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue("");
      await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
      expect(
        (await screen.findAllByText(en.marks.entry.problem.subjectRequired)).length,
      ).toBeGreaterThan(0);
      expect(
        stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM_B}/marks`),
      ).toHaveLength(0);
    });

    it("a sheet read for one exam cannot be saved into another", async () => {
      const exams = await openExams();
      stub.routes[`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM_A}/marks/sheet`] = () =>
        Response.json({
          entries: [
            {
              student_id: STUDENT_ID,
              subject: "Telugu",
              max_marks: "100",
              marks: "72",
              absent: false,
            },
          ],
          subjects: ["Telugu"],
          students: 1,
          issues: [],
          issue_count: 0,
        });
      const file = new File(["Admission no.,Telugu\nMaximum,100\nSYN-0001,72\n"], "fa1.csv", {
        type: "text/csv",
      });
      await userEvent.click(await screen.findByText(en.marks.import.title));
      await userEvent.upload(await screen.findByLabelText(en.insights.sheet.file), file);
      await userEvent.click(screen.getByRole("button", { name: en.insights.sheet.read }));
      expect(await screen.findByRole("button", { name: "Save 1 entry" })).toBeVisible();
      await userEvent.selectOptions(exams, EXAM_B);
      await screen.findByText("Marks for Formative assessment 2");
      expect(screen.queryByRole("button", { name: "Save 1 entry" })).toBeNull();
      expect(
        stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM_B}/marks`),
      ).toHaveLength(0);
    });
  });

  it("refuses marks the API cannot read: exponents, hex, three decimals (XA-03, FR-MRK-002)", async () => {
    const EXAM = "0192f3a4-0000-7000-8000-00000000ea01";
    const exam = {
      id: EXAM,
      academic_year_id: YEAR,
      name: "Formative assessment 1",
      held_on: "2026-08-10",
      version: 1,
    };
    signedIn(["marks.read", "marks.record"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([exam]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
      Response.json({
        section: section(),
        exam,
        subjects: [],
        students: day().students.map((row) => ({ student: row.student, marks: [], percent: null })),
      });
    renderWithIntl(<MarksScreen />);
    const picker = await screen.findByLabelText(en.marks.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    const exams = screen.getByLabelText(en.marks.exam);
    await waitFor(() => expect(within(exams).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(exams, EXAM);
    await userEvent.type(await screen.findByLabelText(en.marks.entry.subject), "Telugu");
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "4e1");
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Anjali"), "42.555");
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    expect(await screen.findByText(en.marks.entry.problem.marksInvalid)).toBeVisible();
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(screen.getByLabelText("Marks of Synthetica Anjali")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    // A maximum the API refuses (an exponent) is caught here too.
    // A browser's number box keeps "1e2" as typed (jsdom drops it key by key).
    fireEvent.change(screen.getByLabelText(en.marks.entry.max), { target: { value: "1e2" } });
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    expect(await screen.findAllByText(en.marks.entry.problem.maxInvalid)).not.toHaveLength(0);
    expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`)).toHaveLength(
      0,
    );
  });
});

describe("student timeline and notes (US-1704, US-1705, US-1707; FR-EW-010..013)", () => {
  it("FR-UI-022, FR-UI-023: draws the year from the timeline, and nothing the API withheld", async () => {
    signedIn(TEACHER);
    const full = timeline();
    const month = full.items.find((item) => item.kind === "attendance_month");
    const exam = full.items.find((item) => item.kind === "exam");
    if (!month?.attendance || !exam?.exam) throw new Error("fixture");
    month.attendance.marks = [
      { on: "2026-09-01", status: "present" },
      { on: "2026-09-04", status: "absent" },
    ];
    full.items.push({
      ...exam,
      on: "2026-07-20",
      exam: {
        ...exam.exam,
        exam_id: "0192f3a4-0000-7000-8000-00000000ee01",
        name: "Unit test 1",
        percent: 70,
      },
    });
    stub.routes[`GET /bff/api/v1/students/${STUDENT_ID}/timeline`] = () => Response.json(full);
    const { unmount } = renderWithIntl(<StudentInsights studentId={STUDENT_ID} />);
    const year = await screen.findByRole("table", { name: en.insights.yearView.attendanceTitle });
    expect(within(year).getByRole("cell", { name: "1 (on 4)" })).toBeInTheDocument();
    expect(screen.getByRole("figure", { name: en.insights.yearView.marksTitle })).toHaveTextContent(
      "From 70% in Unit test 1 to 62.5%",
    );
    unmount();
    // AA-17: without attendance.read and marks.read the API leaves these entries out.
    stub.routes[`GET /bff/api/v1/students/${STUDENT_ID}/timeline`] = () =>
      Response.json({
        ...full,
        items: full.items.filter((item) => !["attendance_month", "exam"].includes(item.kind)),
      });
    renderWithIntl(<StudentInsights studentId={STUDENT_ID} />);
    await screen.findByRole("list", { name: en.insights.timeline.title });
    expect(screen.queryByRole("figure")).toBeNull();
  });

  it("shows indicators and the timeline newest first with the flag's log", async () => {
    signedIn(TEACHER);
    stub.routes[`GET /bff/api/v1/students/${STUDENT_ID}/timeline`] = () =>
      Response.json(timeline());
    renderWithIntl(<StudentInsights studentId={STUDENT_ID} />);
    expect(await screen.findByText("85%")).toBeVisible();
    expect(screen.getByText("62.5%")).toBeVisible();
    expect(screen.getByText("-7.5 points from the previous exam")).toBeVisible();
    const list = screen.getByRole("list", { name: en.insights.timeline.title });
    const items = within(list).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Follow-up flag: Attendance");
    expect(within(list).getByText("Synthetic note: seemed tired in class.")).toBeVisible();
    expect(within(list).getByText(en.insights.log.kind.raised)).toBeVisible();
    expect(within(list).getByText("Placed in IX-A")).toBeVisible();
    // Erasing a note is for the principal only.
    expect(screen.queryByRole("button", { name: en.insights.notes.erase })).toBeNull();
  });

  it("adds a behaviour note and refuses Aadhaar numbers", async () => {
    signedIn(TEACHER);
    stub.routes[`GET /bff/api/v1/students/${STUDENT_ID}/timeline`] = () =>
      Response.json(timeline());
    stub.routes[`POST /bff/api/v1/students/${STUDENT_ID}/behaviour-notes`] = () =>
      Response.json(timeline().items[1]?.note, { status: 201 });
    renderWithIntl(<StudentInsights studentId={STUDENT_ID} />);
    await userEvent.click(await screen.findByRole("button", { name: en.insights.notes.add }));
    const dialog = await screen.findByRole("dialog", { name: en.insights.notes.title });
    await userEvent.selectOptions(
      within(dialog).getByLabelText(en.insights.notes.categoryLabel),
      "positive",
    );
    const text = within(dialog).getByLabelText(en.insights.notes.text);
    await userEvent.type(text, "Helped a classmate 234567890123");
    await userEvent.click(within(dialog).getByRole("button", { name: en.insights.notes.save }));
    expect(await within(dialog).findByText(en.validation.noAadhaar)).toBeVisible();
    expect(stub.callsTo(`POST /bff/api/v1/students/${STUDENT_ID}/behaviour-notes`)).toHaveLength(0);

    await userEvent.clear(text);
    await userEvent.type(text, "Helped a classmate with maths.");
    await userEvent.click(within(dialog).getByRole("button", { name: en.insights.notes.save }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/students/${STUDENT_ID}/behaviour-notes`)).toHaveLength(
        1,
      ),
    );
    const call = stub.callsTo(`POST /bff/api/v1/students/${STUDENT_ID}/behaviour-notes`)[0];
    expect(call?.headers.get("Idempotency-Key")).toBeTruthy();
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      category: "positive",
      noted_on: todayIst(),
      text: "Helped a classmate with maths.",
    });
  });

  it("outside the caller's scope says who can see the timeline", async () => {
    signedIn(TEACHER);
    stub.routes[`GET /bff/api/v1/students/${STUDENT_ID}/timeline`] = () =>
      problem(404, "not_found");
    renderWithIntl(<StudentInsights studentId={STUDENT_ID} />);
    expect(await screen.findByText(en.insights.timeline.notInScopeTitle)).toBeVisible();
  });
});

describe("helpers, messages and links", () => {
  it("names spreadsheet columns and spots Aadhaar-like numbers", () => {
    expect(columnLetter(1)).toBe("A");
    expect(columnLetter(26)).toBe("Z");
    expect(columnLetter(27)).toBe("AA");
    expect(looksLikeAadhaar("2345 6789 0123")).toBe(true);
    expect(looksLikeAadhaar("2345-6789-0123")).toBe(true);
    expect(looksLikeAadhaar("Roll 12, marks 45")).toBe(false);
    expect(
      noteSchema.safeParse({ category: "concern", noted_on: "2026-09-20", text: " " }).success,
    ).toBe(false);
  });

  it("offers the last twelve months for the register", () => {
    expect(recentMonths("2026-01-15", 3)).toEqual(["2026-01", "2025-12", "2025-11"]);
    expect(recentMonths("2026-09-29")).toHaveLength(12);
  });

  it("dates attendance in India time", () => {
    expect(todayIst(new Date("2026-09-28T19:00:00Z"))).toBe("2026-09-29");
    expect(todayIst(new Date("2026-09-28T18:00:00Z"))).toBe("2026-09-28");
  });

  it("every attendance, marks and insights message exists in Telugu", () => {
    const keys = (value: unknown, prefix = ""): string[] =>
      value && typeof value === "object"
        ? Object.entries(value).flatMap(([k, v]) => keys(v, `${prefix}${k}.`))
        : [prefix.slice(0, -1)];
    for (const ns of ["attendance", "marks", "insights"] as const) {
      expect(keys(messages.te[ns]).sort()).toEqual(keys(messages.en[ns]).sort());
    }
  });

  it("flag notifications open the flag", () => {
    expect(notificationHref({ resource_type: "insight_flag", resource_id: FLAG })).toBe(
      `/flags/${FLAG}`,
    );
  });
});

describe("the rules form saves once per submit (XP-05, FR-EW-014)", () => {
  it("two synchronous submits send one PUT", async () => {
    signedIn(PRINCIPAL);
    stub.routes["GET /bff/api/v1/insights/flags"] = () => page([]);
    stub.routes["PUT /bff/api/v1/insights/settings"] = () =>
      Response.json({ ...settings(), version: 1 });
    renderWithIntl(<FlagsScreen />);
    const input = await screen.findByLabelText(
      `Threshold for ${en.insights.rules.names.attendance_rate} (60 to 90)`,
    );
    await userEvent.clear(input);
    await userEvent.type(input, "80");
    fireTwice(input.closest("form")!, "submit");
    await expectOneCall(stub, "PUT /bff/api/v1/insights/settings");
  });
});

describe("two people saving the same day or exam (YA-01, YA-05, XA-06)", () => {
  it("a save carries each changed row's version; 412 reloads the day and keeps my changes", async () => {
    signedIn(["attendance.read", "attendance.record"]);
    const marked = (ravi: "present" | "absent", raviVersion: number) =>
      day({
        marked: true,
        students: day().students.map((row) =>
          row.student.student_id === STUDENT_ID
            ? { ...row, status: ravi, version: raviVersion }
            : { ...row, status: "present", version: 1 },
        ),
      });
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () =>
      Response.json(marked("present", 1));
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/attendance`] = () => {
      // Someone else marked Ravi absent before this save arrived.
      stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () =>
        Response.json(marked("absent", 2));
      return problem(412, "attendance_changed");
    };
    renderWithIntl(<AttendanceScreen />);
    const picker = await screen.findByLabelText(en.attendance.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    const anjali = await screen.findByRole("group", { name: "Attendance of Synthetica Anjali" });
    await userEvent.click(within(anjali).getByRole("radio", { name: en.attendance.status.late }));
    await userEvent.click(screen.getByRole("button", { name: en.attendance.save }));
    expect(await screen.findByText(en.attendance.changedBySomeone)).toBeVisible();
    const first = stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)[0];
    expect(JSON.parse(first?.body ?? "{}").entries).toEqual([
      { student_id: OTHER_STUDENT, on_date: todayIst(), status: "late", expected_version: 1 },
    ]);
    // The reloaded register shows the other person's change and keeps mine.
    const ravi = screen.getByRole("group", { name: "Attendance of Synthetica Ravi" });
    await waitFor(() =>
      expect(within(ravi).getByRole("radio", { name: en.attendance.status.absent })).toBeChecked(),
    );
    expect(
      within(screen.getByRole("group", { name: "Attendance of Synthetica Anjali" })).getByRole(
        "radio",
        { name: en.attendance.status.late },
      ),
    ).toBeChecked();
    // Saving again sends only my change, against the version just read.
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/attendance`] = () =>
      Response.json({ written: 1, unchanged: 0, dates: [todayIst()] });
    await userEvent.click(screen.getByRole("button", { name: en.attendance.save }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)).toHaveLength(2),
    );
    const second = stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)[1];
    expect(JSON.parse(second?.body ?? "{}").entries).toEqual([
      { student_id: OTHER_STUDENT, on_date: todayIst(), status: "late", expected_version: 1 },
    ]);
    expect(await screen.findByText("Saved 1 entry.")).toBeVisible();
  });

  it("a second correction after a save carries the new versions (FR-ATT-029, FR-UX-AUD-001)", async () => {
    signedIn(["attendance.read", "attendance.record"]);
    let version = 1;
    let anjaliNow: "present" | "late" = "present";
    let raviNow: "present" | "leave" = "present";
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/attendance`] = () =>
      Response.json(
        day({
          marked: true,
          students: day().students.map((row) =>
            row.student.student_id === OTHER_STUDENT
              ? { ...row, status: anjaliNow, version }
              : { ...row, status: raviNow, version: raviNow === "present" ? 1 : 2 },
          ),
        }),
      );
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/attendance`] = () => {
      anjaliNow = "late";
      version = 2;
      // Someone else marked Ravi on leave in the meantime.
      raviNow = "leave";
      return Response.json({ written: 1, unchanged: 0, dates: [todayIst()] });
    };
    renderWithIntl(<AttendanceScreen />);
    const picker = await screen.findByLabelText(en.attendance.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    const anjali = await screen.findByRole("group", { name: "Attendance of Synthetica Anjali" });
    await userEvent.click(within(anjali).getByRole("radio", { name: en.attendance.status.late }));
    await userEvent.click(screen.getByRole("button", { name: en.attendance.save }));
    expect(await screen.findByText("Saved 1 entry.")).toBeVisible();
    // Ravi was not touched here: the register shows what is saved now, and nothing is unsaved.
    const ravi = screen.getByRole("group", { name: "Attendance of Synthetica Ravi" });
    await waitFor(() =>
      expect(within(ravi).getByRole("radio", { name: en.attendance.status.leave })).toBeChecked(),
    );
    await userEvent.click(within(anjali).getByRole("radio", { name: en.attendance.status.absent }));
    await userEvent.click(screen.getByRole("button", { name: en.attendance.save }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)).toHaveLength(2),
    );
    const second = stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/attendance`)[1];
    expect(JSON.parse(second?.body ?? "{}").entries).toEqual([
      { student_id: OTHER_STUDENT, on_date: todayIst(), status: "absent", expected_version: 2 },
    ]);
  });

  it("marks carry each paper's version; 412 reloads the grid and keeps the typed marks", async () => {
    const EXAM = "0192f3a4-0000-7000-8000-00000000ea05";
    const exam = {
      id: EXAM,
      academic_year_id: YEAR,
      name: "Formative assessment 2",
      held_on: "2026-08-10",
      version: 1,
    };
    signedIn(["marks.read", "marks.record"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([exam]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
      Response.json({
        section: section(),
        exam,
        subjects: ["Telugu"],
        students: day().students.map((row) => ({
          student: row.student,
          marks:
            row.student.student_id === STUDENT_ID
              ? [{ subject: "Telugu", max_marks: "100", marks: "30", absent: false, version: 3 }]
              : [],
          percent: null,
        })),
      });
    stub.routes[`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () =>
      problem(412, "marks_changed");
    renderWithIntl(<MarksScreen />);
    const picker = await screen.findByLabelText(en.marks.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    const exams = screen.getByLabelText(en.marks.exam);
    await waitFor(() => expect(within(exams).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(exams, EXAM);
    await userEvent.type(await screen.findByLabelText(en.marks.entry.subject), "telugu");
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Ravi"), "40");
    await userEvent.type(screen.getByLabelText("Marks of Synthetica Anjali"), "ab");
    const reads = stub.callsTo(`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`).length;
    await userEvent.click(screen.getByRole("button", { name: en.marks.entry.save }));
    expect(await screen.findByText(en.marks.entry.changedBySomeone)).toBeVisible();
    const call = stub.callsTo(`POST /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`)[0];
    expect(
      JSON.parse(call?.body ?? "{}").entries.map(
        (entry: { student_id: string; expected_version: number }) => [
          entry.student_id,
          entry.expected_version,
        ],
      ),
    ).toEqual([
      [STUDENT_ID, 3],
      [OTHER_STUDENT, 0],
    ]);
    await waitFor(() =>
      expect(
        stub.callsTo(`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`).length,
      ).toBeGreaterThan(reads),
    );
    expect(screen.getByLabelText("Marks of Synthetica Ravi")).toHaveValue("40");
  });
});

describe("exam lock and marks history (FT-01; FR-MRK-008..FR-MRK-014)", () => {
  const EXAM = "0192f3a4-0000-7000-8000-00000000ea09";
  const base = {
    id: EXAM,
    academic_year_id: YEAR,
    name: "Summative assessment 1",
    held_on: "2026-11-02",
    version: 1,
  };

  async function pick() {
    renderWithIntl(<MarksScreen />);
    const picker = await screen.findByLabelText(en.marks.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    const exams = screen.getByLabelText(en.marks.exam);
    await waitFor(() => expect(within(exams).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(exams, EXAM);
  }

  function grid(exam: Record<string, unknown>, changed = false) {
    return Response.json({
      section: section(),
      exam,
      subjects: ["Telugu"],
      students: day().students.map((row) => ({
        student: row.student,
        marks:
          row.student.student_id === STUDENT_ID
            ? [
                {
                  subject: "Telugu",
                  max_marks: "100",
                  marks: "30",
                  absent: false,
                  version: 2,
                  changed_after_lock: changed,
                },
              ]
            : [],
        percent: null,
      })),
    });
  }

  it("a locked exam shows the banner, hides marks entry and flags marks changed after lock", async () => {
    const exam = { ...base, locked: true, locked_at: "2026-11-05T05:30:00Z" };
    signedIn(["marks.read", "marks.record"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([exam]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () => grid(exam, true);
    await pick();
    expect(await screen.findByText(en.marks.lock.bannerTitle)).toBeVisible();
    expect(screen.getByText(en.marks.lock.askPrincipal)).toBeVisible();
    expect(screen.getByText(en.marks.changedAfterLock)).toBeVisible();
    expect(screen.queryByLabelText(en.marks.entry.subject)).toBeNull();
    expect(screen.queryByText(en.marks.import.title)).toBeNull();
    expect(screen.queryByRole("button", { name: en.marks.lock.unlock })).toBeNull();
  });

  it("the exam coordinator locks an open exam", async () => {
    signedIn(["marks.read", "marks.record", "exam.manage"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([base]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () => grid(base);
    stub.routes[`POST /bff/api/v1/exams/${EXAM}/lock`] = () =>
      Response.json({ ...base, version: 2, locked: true, locked_at: "2026-11-09T05:30:00Z" });
    await pick();
    await userEvent.click(await screen.findByRole("button", { name: en.marks.lock.lock }));
    expect(await screen.findByText(en.marks.lock.lockedDone)).toBeVisible();
    expect(stub.callsTo(`POST /bff/api/v1/exams/${EXAM}/lock`)).toHaveLength(1);
  });

  it("after locking one exam, another exam does not say it was locked (FR-UX-AUD-002)", async () => {
    const second = { ...base, id: "0192f3a4-0000-7000-8000-00000000ea0a", name: "Synthetic FA9" };
    signedIn(["marks.read", "marks.record", "exam.manage"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([base, second]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () => grid(base);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${second.id}/marks`] = () =>
      grid(second);
    stub.routes[`POST /bff/api/v1/exams/${EXAM}/lock`] = () =>
      Response.json({ ...base, version: 2, locked: true, locked_at: "2026-11-09T05:30:00Z" });
    const client = testQueryClient();
    client.setDefaultOptions({ queries: { retry: false, gcTime: 60_000 } });
    renderWithIntl(<MarksScreen />, "en", client);
    const picker = await screen.findByLabelText(en.marks.section);
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, SECTION);
    const exams = screen.getByLabelText(en.marks.exam);
    await waitFor(() => expect(within(exams).getAllByRole("option").length).toBeGreaterThan(2));
    // Both grids are read once, so both are cached.
    await userEvent.selectOptions(exams, second.id);
    await screen.findByRole("button", { name: en.marks.lock.lock });
    await userEvent.selectOptions(exams, EXAM);
    await userEvent.click(await screen.findByRole("button", { name: en.marks.lock.lock }));
    expect(await screen.findByText(en.marks.lock.lockedDone)).toBeVisible();
    await userEvent.selectOptions(exams, second.id);
    await waitFor(() => expect(screen.queryByText(en.marks.lock.lockedDone)).toBeNull());
  });

  it("the principal unlocks with a reason; an empty reason is refused before sending", async () => {
    const exam = { ...base, locked: true, locked_at: "2026-11-05T05:30:00Z" };
    signedIn(["marks.read", "marks.record", "exam.manage", "exam.unlock"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([exam]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () => grid(exam);
    stub.routes[`POST /bff/api/v1/exams/${EXAM}/unlock`] = () =>
      Response.json({ ...base, version: 3, locked: false, unlock_reason: "Re-totalled" });
    await pick();
    const unlock = await screen.findByRole("button", { name: en.marks.lock.unlock });
    await userEvent.click(unlock);
    expect(stub.callsTo(`POST /bff/api/v1/exams/${EXAM}/unlock`)).toHaveLength(0);
    await userEvent.type(screen.getByLabelText(en.marks.lock.reason), "Re-totalled paper 2");
    await userEvent.click(unlock);
    expect(await screen.findByText(en.marks.lock.unlockedDone)).toBeVisible();
    const call = stub.callsTo(`POST /bff/api/v1/exams/${EXAM}/unlock`)[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ reason: "Re-totalled paper 2" });
  });

  it("opening the history lists each change with who, when and why", async () => {
    signedIn(["marks.read"]);
    stub.routes["GET /bff/api/v1/exams"] = () => Response.json([base]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks`] = () => grid(base);
    stub.routes[`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks/history`] = () =>
      Response.json({
        section: section(),
        exam: base,
        changes: [
          {
            student: day().students[0]?.student,
            subject: "Telugu",
            previous_max_marks: "100",
            previous_marks: "25",
            previous_absent: false,
            new_max_marks: "100",
            new_marks: "30",
            new_absent: false,
            source: "mark",
            after_lock: true,
            reason: "Re-totalled paper 2",
            changed_by_name: "Synthetic Principal Suresh",
            changed_at: "2026-11-06T06:00:00Z",
          },
        ],
      });
    await pick();
    expect(
      stub.callsTo(`GET /bff/api/v1/sections/${SECTION}/exams/${EXAM}/marks/history`),
    ).toHaveLength(0);
    await userEvent.click(await screen.findByText(en.marks.history.title));
    expect(await screen.findByText("Re-totalled paper 2")).toBeVisible();
    expect(screen.getByText("Synthetic Principal Suresh")).toBeVisible();
    expect(screen.getByText(en.marks.history.afterLock)).toBeVisible();
    expect(screen.getByText("25/100")).toBeVisible();
  });
});
