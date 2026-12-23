import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { notificationHref } from "@/features/notifications/data";
import { setSchoolDateFormat } from "@/lib/date-format";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { CircularDetailScreen } from "./CircularDetailScreen";
import { CircularsScreen } from "./CircularsScreen";
import { GiveCard } from "./GiveCard";
import {
  dueState,
  looksPersonal,
  noticeComplete,
  noticeText,
  READ,
  REVIEW,
  setCircularsPollDelayForTesting,
  setNoticeDownloadOpenerForTesting,
  TASK_READ,
  todayIst,
  type Circular,
  type CircularDetail,
  type Notice,
  type Task,
} from "./data";
import { resetUnsavedGuardForTesting } from "@/features/sheets/unsaved";
import { NoticeDetailScreen } from "./NoticeDetailScreen";
import { NoticesScreen } from "./NoticesScreen";
import { groupTasks, taskGroup, TasksScreen } from "./TasksScreen";

const push = vi.fn();
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/circulars",
    useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en;
/** Telugu switched on explicitly (ADR-0036): the bilingual behaviour these tests pin. */
const TELUGU_ON = { telugu: true } as const;
const TELUGU_SCRIPT = /[\u0C00-\u0C7F]/;
const DOC = "0192f3a4-0000-7000-8000-00000000d001";
const SUGGESTION = "0192f3a4-0000-7000-8000-00000000e001";
const TASK = "0192f3a4-0000-7000-8000-00000000f001";
const NOTICE = "0192f3a4-0000-7000-8000-00000000a111";
const OWNER = "0192f3a4-0000-7000-8000-0000000000b7";
const QUOTE = "All Headmasters are requested to submit the UDISE+ sheets on or before 15/10/2026.";
const SIGNED = "https://s3.synthetic.test/sos-files/t/x/exports/n/notice.pdf?X-Amz-Signature=abc";

function circular(overrides: Partial<Circular> = {}): Circular {
  return {
    document_id: DOC,
    title: "UDISE+ data collection",
    issuer: "DEO Sitarampuram",
    issued_on: "2026-10-01",
    current_version_no: 1,
    reading_status: "ready",
    reading_error: null,
    reviewed: false,
    open_suggestions: 1,
    tasks: 0,
    given_to: null,
    created_at: "2026-10-01T04:30:00Z",
    ...overrides,
  };
}

function detail(overrides: Partial<CircularDetail["reading"] & object> = {}): CircularDetail {
  return {
    ...circular(),
    whole_school: true,
    sensitivity: "C1",
    reading: {
      id: "0192f3a4-0000-7000-8000-00000000c001",
      version_no: 1,
      status: "ready",
      error_code: null,
      issuer: "Office of the District Educational Officer, Sitarampuram",
      reference_no: "Rc.No.101/A/2026",
      issued_on: "2026-10-01",
      subject: "UDISE+ data collection",
      summary_en: "Submit the UDISE+ sheets by 15 October.",
      summary_te: "UDISE+ వివరాలు 15 అక్టోబర్ లోగా సమర్పించండి.",
      summary_sources: [{ source: `sos://doc/${DOC}/v1#p1`, passage: 1, page: 1, quote: QUOTE }],
      suggestions: [
        {
          id: SUGGESTION,
          position: 1,
          title: "Submit the UDISE+ sheets",
          details: null,
          due_on: "2026-10-15",
          citation: { source: `sos://doc/${DOC}/v1#p1`, passage: 1, page: 1, quote: QUOTE },
          status: "suggested",
          task_id: null,
          decided_at: null,
          version: 1,
        },
      ],
      suggestions_dropped: 0,
      passages_sent: 1,
      passages_total: 1,
      attempts: 1,
      can_retry: false,
      ai_generated: true,
      reviewed_at: null,
      reviewed_by: null,
      completed_at: "2026-10-01T04:31:00Z",
      version: 2,
      ...overrides,
    },
  };
}

function task(overrides: Partial<Task> = {}): Task {
  return {
    id: TASK,
    title: "Submit the UDISE+ sheets",
    details: null,
    owner: { membership_id: OWNER, display_name: "Synthetic Clerk" },
    due_on: "2020-01-01",
    status: "open",
    overdue: true,
    source: "circular",
    document_id: DOC,
    citation: { source: `sos://doc/${DOC}/v1#p1`, passage: 1, page: 1, quote: QUOTE },
    created_by: null,
    created_at: "2026-10-01T04:30:00Z",
    completed_at: null,
    cancelled_at: null,
    version: 3,
    ...overrides,
  };
}

function notice(overrides: Partial<Notice> = {}): Notice {
  return {
    id: NOTICE,
    source: "circular",
    document_id: DOC,
    status: "draft",
    ai_drafted: true,
    draft_error: null,
    title_en: "Sports day",
    body_en: "Sports day is on 14/11/2026.",
    title_te: "క్రీడా దినోత్సవం",
    body_te: "క్రీడా దినోత్సవం 14/11/2026న.",
    created_by: null,
    approved_by: null,
    approved_at: null,
    render_status: null,
    render_error: null,
    files_available: false,
    created_at: "2026-10-02T04:30:00Z",
    updated_at: "2026-10-02T04:30:00Z",
    version: 1,
    ...overrides,
  };
}

/** A notice the AI is still drafting in the background (FR-NOTICE-003). */
function drafting(overrides: Partial<Notice> = {}): Partial<Notice> {
  return {
    status: "drafting",
    ai_drafted: false,
    title_en: "",
    body_en: "",
    title_te: "",
    body_te: "",
    updated_at: new Date().toISOString(),
    ...overrides,
  };
}

let stub: BffStub;
let opened: string[];

beforeEach(() => {
  stub = installBffStub("staff");
  opened = [];
  push.mockReset();
  setCircularsPollDelayForTesting(() => 20);
  setNoticeDownloadOpenerForTesting((url) => opened.push(url));
  stub.routes["GET /bff/api/v1/task-assignees"] = () =>
    Response.json([
      { membership_id: OWNER, display_name: "Synthetic Clerk", roles: ["office_staff"] },
    ]);
});
afterEach(() => {
  uninstallBffStub();
  setCircularsPollDelayForTesting(null);
  setNoticeDownloadOpenerForTesting(null);
  setSchoolDateFormat(null);
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

describe("circulars inbox and detail (US-1601, US-1602)", () => {
  it("lists circulars that still need a person, with the reading status", async () => {
    signedIn(["document.read"]);
    stub.routes["GET /bff/api/v1/circulars"] = () =>
      page([
        circular(),
        circular({
          document_id: "0192f3a4-0000-7000-8000-00000000d002",
          title: "Done one",
          reviewed: true,
        }),
      ]);
    renderWithIntl(<CircularsScreen />);
    expect(await screen.findByRole("link", { name: "UDISE+ data collection" })).toBeVisible();
    expect(screen.queryByText("Done one")).toBeNull();
    expect(screen.getByText(en.circulars.status.ready)).toBeVisible();
    await userEvent.click(screen.getByRole("radio", { name: en.circulars.showAll }));
    expect(screen.getByText("Done one")).toBeVisible();
  });

  it("shows the AI reading with source chips and confirms a suggestion with If-Match", async () => {
    signedIn(["document.read", "circular.review", "notice.draft"]);
    stub.routes[`GET /bff/api/v1/circulars/${DOC}`] = () => Response.json(detail());
    stub.routes[`POST /bff/api/v1/circular-suggestions/${SUGGESTION}/confirm`] = () =>
      Response.json(task(), { status: 201 });
    renderWithIntl(<CircularDetailScreen documentId={DOC} />, TELUGU_ON);
    expect(await screen.findByText("Rc.No.101/A/2026")).toBeVisible();
    expect(screen.getAllByText(en.circulars.aiBadge).length).toBeGreaterThan(0);
    // Every AI statement comes with its source: the sentence of the circular (CLAUDE.md §10).
    expect(screen.getAllByText(QUOTE).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("UDISE+ వివరాలు 15 అక్టోబర్ లోగా సమర్పించండి.")).toHaveAttribute(
      "lang",
      "te",
    );
    const form = screen
      .getByRole("button", { name: en.circulars.suggestion.confirm })
      .closest("form");
    expect(form).not.toBeNull();
    await userEvent.click(
      within(form as HTMLElement).getByRole("button", { name: en.circulars.suggestion.confirm }),
    );
    // An owner is required before anything is sent.
    expect(await screen.findByText(en.validation.required)).toBeVisible();
    expect(
      stub.callsTo(`POST /bff/api/v1/circular-suggestions/${SUGGESTION}/confirm`),
    ).toHaveLength(0);
    await userEvent.selectOptions(screen.getByLabelText(en.circulars.suggestion.owner), OWNER);
    await userEvent.click(screen.getByRole("button", { name: en.circulars.suggestion.confirm }));
    await waitFor(() =>
      expect(
        stub.callsTo(`POST /bff/api/v1/circular-suggestions/${SUGGESTION}/confirm`),
      ).toHaveLength(1),
    );
    const call = stub.callsTo(`POST /bff/api/v1/circular-suggestions/${SUGGESTION}/confirm`)[0];
    expect(call?.headers.get("If-Match")).toBe('W/"1"');
    // DL-08: the task title starts neutral, never the AI summary (task holders may not see
    // the circular); the reviewer can type their own.
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      owner_membership_id: OWNER,
      title: en.circulars.suggestion.defaultTaskTitle,
      due_on: "2026-10-15",
    });
  });

  it("shows the suggested due date in the school's format, checks it and sends ISO", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(
        me(["document.read", "circular.review"], {
          settings: { idle_timeout_minutes: 15, date_format: "DD-MM-YYYY", languages: ["en"] },
        }),
      );
    stub.routes[`GET /bff/api/v1/circulars/${DOC}`] = () => Response.json(detail());
    stub.routes[`POST /bff/api/v1/circular-suggestions/${SUGGESTION}/confirm`] = () =>
      Response.json(task(), { status: 201 });
    renderWithIntl(<CircularDetailScreen documentId={DOC} />);
    const user = userEvent.setup();
    const due = await screen.findByLabelText(en.circulars.suggestion.dueOn);
    await waitFor(() =>
      expect(screen.getByLabelText(en.circulars.suggestion.dueOn)).toHaveValue("15-10-2026"),
    );
    expect(due).not.toHaveAttribute("type", "date");
    expect(screen.getByLabelText(en.circulars.suggestion.dueOn)).toHaveAccessibleDescription(
      "Use DD-MM-YYYY, for example 15-10-2026.",
    );
    await user.selectOptions(screen.getByLabelText(en.circulars.suggestion.owner), OWNER);
    const field = screen.getByLabelText(en.circulars.suggestion.dueOn);
    await user.clear(field);
    await user.type(field, "31-02-2026");
    await user.click(screen.getByRole("button", { name: en.circulars.suggestion.confirm }));
    expect(
      await screen.findByText("Enter a real date as DD-MM-YYYY, for example 15-10-2026."),
    ).toBeVisible();
    const confirm = `POST /bff/api/v1/circular-suggestions/${SUGGESTION}/confirm`;
    expect(stub.callsTo(confirm)).toHaveLength(0);
    await user.clear(field);
    await user.type(field, "20-10-2026");
    await user.click(screen.getByRole("button", { name: en.circulars.suggestion.confirm }));
    await waitFor(() => expect(stub.callsTo(confirm)).toHaveLength(1));
    expect(JSON.parse(stub.callsTo(confirm)[0]?.body ?? "{}")).toMatchObject({
      due_on: "2026-10-20",
    });
  });

  it("explains manual review and offers a retry", async () => {
    signedIn(["document.read", "circular.review"]);
    stub.routes[`GET /bff/api/v1/circulars/${DOC}`] = () =>
      Response.json({
        ...detail({
          status: "needs_review",
          error_code: "ai_budget_exhausted",
          can_retry: true,
          suggestions: [],
        }),
        reading_status: "needs_review",
      });
    stub.routes[`POST /bff/api/v1/circulars/${DOC}/read`] = () =>
      problem(409, "reading_in_progress");
    renderWithIntl(<CircularDetailScreen documentId={DOC} />);
    expect(await screen.findByText(en.circulars.reason.ai_budget_exhausted)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: en.circulars.tryAgain }));
    expect(await screen.findByText(en.circulars.errors.reading_in_progress.title)).toBeVisible();
  });

  it("drafts a parent notice from a C1 circular and opens it", async () => {
    signedIn(["document.read", "notice.draft"]);
    stub.routes[`GET /bff/api/v1/circulars/${DOC}`] = () => Response.json(detail());
    stub.routes["POST /bff/api/v1/notices"] = () =>
      Response.json(notice(drafting()), {
        status: 202,
        headers: { Location: `/api/v1/notices/${NOTICE}` },
      });
    renderWithIntl(<CircularDetailScreen documentId={DOC} />);
    await userEvent.click(await screen.findByRole("button", { name: en.circulars.draftNotice }));
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/notices/${NOTICE}`));
    const call = stub.callsTo("POST /bff/api/v1/notices")[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ source: "circular", document_id: DOC });
    expect(call?.headers.get("Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("a retry after a lost answer reuses the Idempotency-Key, so no second notice is drafted (XO-01, FR-NOTICE-003)", async () => {
    signedIn(["document.read", "notice.draft"]);
    stub.routes[`GET /bff/api/v1/circulars/${DOC}`] = () => Response.json(detail());
    let answers = 0;
    stub.routes["POST /bff/api/v1/notices"] = () =>
      (answers += 1) === 1
        ? problem(502, "bad_gateway")
        : Response.json(notice(drafting()), { status: 202 });
    renderWithIntl(<CircularDetailScreen documentId={DOC} />);
    const button = await screen.findByRole("button", { name: en.circulars.draftNotice });
    await userEvent.click(button);
    await screen.findByText(messages.en.errors.api.bad_gateway.title);
    await userEvent.click(button);
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/notices/${NOTICE}`));
    const [first, second] = stub.callsTo("POST /bff/api/v1/notices");
    expect(first?.headers.get("idempotency-key")).toBeTruthy();
    expect(second?.headers.get("idempotency-key")).toBe(first?.headers.get("idempotency-key"));
  });
});

describe("tasks (US-1603, US-1604)", () => {
  it("below 640px the tasks are cards: title, due in words, owner, status, actions (docs/17 §5.7)", async () => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn((query: string) => ({
        matches: query === "(width < 40rem)",
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
      })),
    );
    try {
      signedIn(["task.read"]);
      stub.routes["GET /bff/api/v1/tasks"] = () => page([task()]);
      renderWithIntl(<TasksScreen />);
      // The inbox is grouped by due date: an overdue task is in the "Overdue" group.
      const list = await screen.findByRole("list", { name: en.tasks.groups.overdue });
      const card = within(list).getByRole("listitem");
      expect(within(card).getByText(task().title)).toBeVisible();
      expect(within(card).getByText(en.tasks.due.overdue)).toBeVisible();
      expect(
        within(card).getByRole("button", { name: `${en.tasks.move.done}: ${task().title}` }),
      ).toBeVisible();
      expect(screen.queryByRole("table")).toBeNull();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("shows my tasks with overdue in words and marks one done with If-Match", async () => {
    signedIn(["task.read"]);
    stub.routes["GET /bff/api/v1/tasks"] = () => page([task()]);
    stub.routes[`POST /bff/api/v1/tasks/${TASK}/status`] = () =>
      Response.json(task({ status: "done" }));
    renderWithIntl(<TasksScreen />);
    const done = await screen.findByRole("button", {
      name: `${en.tasks.move.done}: ${task().title}`,
    });
    expect(within(done.closest("tr") as HTMLElement).getByText(en.tasks.due.overdue)).toBeVisible();
    // No school view and no cancel without task.read_all / task.manage.
    expect(screen.queryByRole("radio", { name: en.tasks.view.all })).toBeNull();
    expect(screen.queryByRole("button", { name: new RegExp(en.tasks.move.cancelled) })).toBeNull();
    await userEvent.click(
      screen.getByRole("button", { name: `${en.tasks.move.done}: ${task().title}` }),
    );
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/tasks/${TASK}/status`)).toHaveLength(1),
    );
    const call = stub.callsTo(`POST /bff/api/v1/tasks/${TASK}/status`)[0];
    expect(call?.headers.get("If-Match")).toBe('W/"3"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ status: "done" });
    expect(stub.callsTo("GET /bff/api/v1/tasks")[0]?.url.searchParams.get("view")).toBe("mine");
  });

  it("pages through more than 100 tasks (docs/09 §2)", async () => {
    signedIn(["task.read"]);
    stub.routes["GET /bff/api/v1/tasks"] = (_request, url) =>
      url.searchParams.get("cursor") === "tasks-2"
        ? page([task({ id: "0192f3a4-0000-7000-8000-00000000a7f2", title: "Second page task" })])
        : Response.json({ data: [task()], next_cursor: "tasks-2" });
    renderWithIntl(<TasksScreen />);
    expect(
      await screen.findByRole("button", { name: `${en.tasks.move.done}: ${task().title}` }),
    ).toBeVisible();
    const pager = screen.getByRole("navigation", { name: en.tasks.pagesLabel });
    await userEvent.click(within(pager).getByRole("button", { name: /Next/ }));
    expect(
      await screen.findByRole("button", { name: `${en.tasks.move.done}: Second page task` }),
    ).toBeVisible();
    // The list (and its pager) is drawn again for the new page.
    const again = screen.getByRole("navigation", { name: en.tasks.pagesLabel });
    await userEvent.click(within(again).getByRole("button", { name: /Previous/ }));
    expect(
      await screen.findByRole("button", { name: `${en.tasks.move.done}: ${task().title}` }),
    ).toBeVisible();
  });

  it("FR-DDA-351: a group that runs on to another page counts only what is on this page, and says so", async () => {
    signedIn(["task.read"]);
    stub.routes["GET /bff/api/v1/tasks"] = (_request, url) =>
      url.searchParams.get("cursor") === "tasks-2"
        ? page([task({ id: "0192f3a4-0000-7000-8000-00000000a7f2", title: "Second page task" })])
        : Response.json({ data: [task()], next_cursor: "tasks-2" });
    renderWithIntl(<TasksScreen />);
    expect(
      await screen.findByRole("heading", { level: 2, name: /1 task on this page$/ }),
    ).toBeVisible();
    const pager = screen.getByRole("navigation", { name: en.tasks.pagesLabel });
    await userEvent.click(within(pager).getByRole("button", { name: /Next/ }));
    await screen.findByRole("button", { name: `${en.tasks.move.done}: Second page task` });
    expect(screen.getByRole("heading", { level: 2, name: /1 task on this page$/ })).toBeVisible();
  });

  it("managers see the whole school and can add a task", async () => {
    signedIn(["task.read", "task.read_all", "task.manage"]);
    stub.routes["GET /bff/api/v1/tasks"] = () => page([]);
    stub.routes["POST /bff/api/v1/tasks"] = () => Response.json(task(), { status: 201 });
    renderWithIntl(<TasksScreen />);
    await userEvent.click(await screen.findByRole("radio", { name: en.tasks.view.all }));
    await waitFor(() =>
      expect(
        stub.callsTo("GET /bff/api/v1/tasks").some((c) => c.url.searchParams.get("view") === "all"),
      ).toBe(true),
    );
    await userEvent.click(screen.getByRole("button", { name: en.tasks.addTask }));
    expect(await screen.findByLabelText(en.tasks.new.taskTitle)).toHaveFocus();
    await userEvent.type(screen.getByLabelText(en.tasks.new.taskTitle), "Send the fee report");
    await userEvent.selectOptions(await screen.findByLabelText(en.tasks.new.owner), OWNER);
    await userEvent.type(screen.getByLabelText(en.tasks.new.dueOn), "2026-12-01");
    await userEvent.click(screen.getByRole("button", { name: en.tasks.new.submit }));
    await waitFor(() => expect(stub.callsTo("POST /bff/api/v1/tasks")).toHaveLength(1));
    expect(JSON.parse(stub.callsTo("POST /bff/api/v1/tasks")[0]?.body ?? "{}")).toEqual({
      title: "Send the fee report",
      owner_membership_id: OWNER,
      due_on: "2026-12-01",
    });
  });

  it("a retry after a lost answer reuses the Idempotency-Key, so no second task is made (WD-02, FR-TASK-003)", async () => {
    signedIn(["task.read", "task.read_all", "task.manage"]);
    stub.routes["GET /bff/api/v1/tasks"] = () => page([]);
    let answers = 0;
    stub.routes["POST /bff/api/v1/tasks"] = () =>
      (answers += 1) === 1 ? problem(502, "bad_gateway") : Response.json(task(), { status: 201 });
    renderWithIntl(<TasksScreen />);
    await userEvent.click(await screen.findByRole("button", { name: en.tasks.addTask }));
    await userEvent.type(await screen.findByLabelText(en.tasks.new.taskTitle), "Send the report");
    await userEvent.selectOptions(await screen.findByLabelText(en.tasks.new.owner), OWNER);
    await userEvent.type(screen.getByLabelText(en.tasks.new.dueOn), "2026-12-01");
    await userEvent.click(screen.getByRole("button", { name: en.tasks.new.submit }));
    await waitFor(() => expect(stub.callsTo("POST /bff/api/v1/tasks")).toHaveLength(1));
    await screen.findByText(messages.en.errors.api.bad_gateway.title);
    await userEvent.click(screen.getByRole("button", { name: en.tasks.new.submit }));
    await waitFor(() => expect(stub.callsTo("POST /bff/api/v1/tasks")).toHaveLength(2));
    const [first, second] = stub.callsTo("POST /bff/api/v1/tasks");
    expect(first?.headers.get("idempotency-key")).toBeTruthy();
    expect(second?.headers.get("idempotency-key")).toBe(first?.headers.get("idempotency-key"));
  });

  it("dueState says overdue, today, soon and later", () => {
    const today = "2026-10-10";
    expect(dueState({ due_on: "2026-10-09", status: "open" }, today)).toBe("overdue");
    expect(dueState({ due_on: "2026-10-10", status: "open" }, today)).toBe("today");
    expect(dueState({ due_on: "2026-10-12", status: "in_progress" }, today)).toBe("soon");
    expect(dueState({ due_on: "2026-10-20", status: "open" }, today)).toBe("later");
    expect(dueState({ due_on: "2026-10-01", status: "done" }, today)).toBe("closed");
    expect(todayIst(new Date("2026-10-09T19:00:00Z"))).toBe("2026-10-10");
  });

  it("groups the inbox by due date and keeps the API's order inside a group", () => {
    const today = "2026-10-10";
    expect(taskGroup({ due_on: "2026-10-09", status: "open" }, today)).toBe("overdue");
    expect(taskGroup({ due_on: "2026-10-09", status: "done" }, today)).toBe("earlier");
    expect(taskGroup({ due_on: "2026-10-10", status: "open" }, today)).toBe("today");
    expect(taskGroup({ due_on: "2026-10-17", status: "open" }, today)).toBe("week");
    expect(taskGroup({ due_on: "2026-10-18", status: "open" }, today)).toBe("later");
    const rows = [
      task({ id: "a", due_on: "2026-10-01" }),
      task({ id: "b", due_on: "2026-10-12" }),
      task({ id: "c", due_on: "2026-10-05" }),
    ];
    expect(groupTasks(rows, today).map((g) => [g.group, g.tasks.map((x) => x.id)])).toEqual([
      ["overdue", ["a", "c"]],
      ["week", ["b"]],
    ]);
  });

  it("shows each due-date group with its count", async () => {
    signedIn(["task.read"]);
    stub.routes["GET /bff/api/v1/tasks"] = () =>
      page([
        task(),
        task({
          id: "0192f3a4-0000-7000-8000-00000000f0f2",
          title: "Far away",
          due_on: "2099-01-01",
        }),
      ]);
    renderWithIntl(<TasksScreen />);
    expect(
      await screen.findByRole("heading", { level: 2, name: /^Overdue\s*1 task$/ }),
    ).toBeVisible();
    expect(screen.getByRole("heading", { level: 2, name: /^Later\s*1 task$/ })).toBeVisible();
  });
});

describe("parent notices (US-1605, US-1606)", () => {
  it("pages through more than 50 notices (docs/09 §2)", async () => {
    signedIn(["notice.draft"]);
    stub.routes["GET /bff/api/v1/notices"] = (_request, url) =>
      url.searchParams.get("cursor") === "notices-2"
        ? page([notice({ id: "0192f3a4-0000-7000-8000-00000000b0f2", title_en: "Older notice" })])
        : Response.json({
            data: [notice({ title_en: "Newest notice" })],
            next_cursor: "notices-2",
          });
    renderWithIntl(<NoticesScreen />);
    expect(await screen.findByRole("link", { name: "Newest notice" })).toBeVisible();
    const pager = screen.getByRole("navigation", { name: en.notices.pagesLabel });
    await userEvent.click(within(pager).getByRole("button", { name: /Next/ }));
    expect(await screen.findByRole("link", { name: "Older notice" })).toBeVisible();
  });

  it("refuses personal numbers before drafting from staff text", async () => {
    signedIn(["notice.draft"]);
    stub.routes["GET /bff/api/v1/notices"] = () => page([]);
    renderWithIntl(<NoticesScreen />);
    await userEvent.type(await screen.findByLabelText(en.notices.new.textLabel), "Call 9876543210");
    expect(screen.getByText(en.notices.new.personal)).toBeVisible();
    expect(screen.getByRole("button", { name: en.notices.new.draftWithAi })).toBeDisabled();
    expect(looksPersonal("Sports day on 14/11/2026 at 9:00")).toBe(false);
    expect(looksPersonal("mail office@example.org")).toBe(true);
  });

  it("starts an AI notice (202) and opens it while it is drafted in the background", async () => {
    signedIn(["notice.draft"]);
    stub.routes["GET /bff/api/v1/notices"] = () => page([]);
    stub.routes["POST /bff/api/v1/notices"] = () =>
      Response.json(notice(drafting({ source: "staff_text", document_id: null })), {
        status: 202,
        headers: { Location: `/api/v1/notices/${NOTICE}` },
      });
    renderWithIntl(<NoticesScreen />);
    await userEvent.type(
      await screen.findByLabelText(en.notices.new.textLabel),
      "Sports day on 14/11/2026 at 9:00",
    );
    await userEvent.click(screen.getByRole("button", { name: en.notices.new.draftWithAi }));
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/notices/${NOTICE}`));
    const call = stub.callsTo("POST /bff/api/v1/notices")[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      source: "staff_text",
      text: "Sports day on 14/11/2026 at 9:00",
    });
    expect(call?.headers.get("Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("shows progress while the AI drafts, asks again with backoff, then opens the draft", async () => {
    signedIn(["notice.draft"]);
    let asked = 0;
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => {
      asked += 1;
      return Response.json(asked < 3 ? notice(drafting()) : notice({ version: 2 }));
    };
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />, TELUGU_ON);
    expect(await screen.findByText(en.notices.drafting.title)).toBeVisible();
    expect(screen.getByText(en.notices.drafting.body)).toBeVisible();
    expect(screen.getAllByText(en.notices.status.drafting).length).toBeGreaterThan(0);
    // Nothing to edit or approve while drafting.
    expect(screen.queryByLabelText(en.notices.editor.title)).toBeNull();
    expect(await screen.findByText(en.notices.aiDrafted)).toBeVisible();
    expect(screen.getAllByLabelText(en.notices.editor.title)[0]).toHaveValue("Sports day");
    expect(asked).toBe(3);
    // Done: no more asking.
    await new Promise((resolve) => setTimeout(resolve, 80));
    expect(asked).toBe(3);
  });

  it("says when drafting takes longer than usual", async () => {
    signedIn(["notice.draft"]);
    const longAgo = new Date(Date.now() - 5 * 60_000).toISOString();
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () =>
      Response.json(notice(drafting({ updated_at: longAgo })));
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    expect(await screen.findByText(en.notices.drafting.slow)).toBeVisible();
  });

  it("a failed AI draft says why and can be tried again with If-Match", async () => {
    signedIn(["notice.draft"]);
    let current = notice(
      drafting({ status: "draft_failed", draft_error: "ai_budget_exhausted", version: 2 }),
    );
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => Response.json(current);
    stub.routes[`POST /bff/api/v1/notices/${NOTICE}/draft`] = () => {
      current = notice(drafting({ version: 3 }));
      return Response.json(current, { status: 202 });
    };
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />, TELUGU_ON);
    expect(await screen.findByText(en.notices.draftFailed.title)).toBeVisible();
    expect(screen.getByText(en.notices.draftError.ai_budget_exhausted)).toBeVisible();
    // Writing it by hand stays possible.
    expect(screen.getAllByLabelText(en.notices.editor.title)[0]).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: en.notices.draftFailed.retry }));
    expect(await screen.findByText(en.notices.drafting.title)).toBeVisible();
    const call = stub.callsTo(`POST /bff/api/v1/notices/${NOTICE}/draft`)[0];
    expect(call?.headers.get("If-Match")).toBe('W/"2"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({});
  });

  it("FR-FIT-088: an empty notice starts from a usual text; a blank left in it stops the approval", async () => {
    signedIn(["notice.draft", "notice.approve"]);
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () =>
      Response.json(notice({ title_en: "", body_en: "", title_te: "", body_te: "" }));
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    const usual = await screen.findByLabelText(en.notices.editor.usual.label);
    await userEvent.selectOptions(usual, "holiday");
    const title = screen.getByLabelText(en.notices.editor.title);
    expect(title).toHaveValue("Holiday on [date]");
    expect(screen.queryByLabelText(en.notices.editor.usual.label)).toBeNull();
    const approve = screen.getByRole("button", { name: en.notices.editor.approve });
    expect(approve).toBeDisabled();
    expect(screen.getByText(/Fill in or remove these blanks/)).toHaveTextContent("[date]");
    await userEvent.clear(title);
    await userEvent.type(title, "Holiday on 15/01/2027");
    const body = screen.getByLabelText(en.notices.editor.body);
    await userEvent.clear(body);
    await userEvent.type(body, "The school is closed for Kanuma.");
    expect(approve).toBeEnabled();
  });

  it("explains a refused retry", async () => {
    signedIn(["notice.draft"]);
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () =>
      Response.json(notice(drafting({ status: "draft_failed", draft_error: "worker_error" })));
    stub.routes[`POST /bff/api/v1/notices/${NOTICE}/draft`] = () =>
      problem(409, "notice_not_draft_failed");
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    expect(await screen.findByText(en.notices.draftError.other)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: en.notices.draftFailed.retry }));
    expect(await screen.findByText(en.notices.errors.notice_not_draft_failed.title)).toBeVisible();
  });

  it("marks an AI draft, saves the edit, then approves with the new version", async () => {
    signedIn(["notice.draft", "notice.approve"]);
    let current = notice();
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => Response.json(current);
    stub.routes[`PATCH /bff/api/v1/notices/${NOTICE}`] = () => {
      current = notice({ title_en: "Sports day 2026", version: 2 });
      return Response.json(current);
    };
    stub.routes[`POST /bff/api/v1/notices/${NOTICE}/approve`] = () => {
      current = notice({
        title_en: "Sports day 2026",
        status: "approved",
        render_status: "queued",
        version: 3,
      });
      return Response.json(current);
    };
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    expect(await screen.findByText(en.notices.aiDrafted)).toBeVisible();
    const title = screen.getAllByLabelText(en.notices.editor.title)[0] as HTMLInputElement;
    await userEvent.clear(title);
    await userEvent.type(title, "Sports day 2026");
    expect(screen.getByText(en.notices.editor.unsaved)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: en.notices.editor.approve }));
    // Approving is confirmed in a dialog that says what it changes.
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(en.notices.editor.approveConsequence)).toBeVisible();
    expect(stub.callsTo(`POST /bff/api/v1/notices/${NOTICE}/approve`)).toHaveLength(0);
    await userEvent.click(within(dialog).getByRole("button", { name: en.notices.editor.approve }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/notices/${NOTICE}/approve`)).toHaveLength(1),
    );
    expect(stub.callsTo(`PATCH /bff/api/v1/notices/${NOTICE}`)[0]?.headers.get("If-Match")).toBe(
      'W/"1"',
    );
    expect(
      stub.callsTo(`POST /bff/api/v1/notices/${NOTICE}/approve`)[0]?.headers.get("If-Match"),
    ).toBe('W/"2"');
  });

  it("an approved notice copies both languages and downloads the PDF", async () => {
    signedIn(["notice.draft"]);
    const approved = notice({ status: "approved", files_available: true, render_status: "ready" });
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => Response.json(approved);
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}/download-url`] = () =>
      Response.json({
        url: SIGNED,
        expires_at: "2026-10-02T04:35:00Z",
        filename: "n.pdf",
        mime_type: "application/pdf",
      });
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />, TELUGU_ON);
    await userEvent.click(await screen.findByRole("button", { name: en.notices.approved.copy }));
    expect(writeText).toHaveBeenCalledWith(noticeText(approved, { telugu: true }));
    expect(noticeText(approved, { telugu: true })).toContain("క్రీడా దినోత్సవం");
    expect(await screen.findByText(en.notices.approved.copied)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: en.notices.approved.downloadPdf }));
    await waitFor(() => expect(opened).toEqual([SIGNED]));
    expect(document.body.textContent).not.toContain("X-Amz-Signature");
  });
});

describe("circulars and notices with Telugu switched off (ADR-0036, the default)", () => {
  const off = messages.englishOnly;

  it("the AI reading shows the English summary only", async () => {
    signedIn(["document.read", "circular.review", "notice.draft"]);
    stub.routes[`GET /bff/api/v1/circulars/${DOC}`] = () => Response.json(detail());
    const { container } = renderWithIntl(<CircularDetailScreen documentId={DOC} />);
    expect(await screen.findByText("Rc.No.101/A/2026")).toBeVisible();
    expect(screen.getByRole("region", { name: off.circulars.summaryEn })).toBeVisible();
    expect(screen.queryByRole("region", { name: en.circulars.summaryTe })).toBeNull();
    expect(container.textContent ?? "").not.toMatch(TELUGU_SCRIPT);
    expect(container.textContent ?? "").not.toMatch(/Telugu/);
    expect(container.querySelector("[lang='te']")).toBeNull();
  });

  it("the notices list shows no Telugu titles", async () => {
    signedIn(["notice.draft"]);
    stub.routes["GET /bff/api/v1/notices"] = () =>
      Response.json({ data: [notice()], next_cursor: null });
    const { container } = renderWithIntl(<NoticesScreen />);
    expect(await screen.findByRole("link", { name: "Sports day" })).toBeVisible();
    expect(container.textContent ?? "").not.toMatch(TELUGU_SCRIPT);
    expect(container.textContent ?? "").not.toMatch(/Telugu/);
  });

  it("the editor asks for English only, saves English only and approves an English notice", async () => {
    signedIn(["notice.draft", "notice.approve"]);
    let current = notice({ title_te: "", body_te: "" });
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => Response.json(current);
    stub.routes[`PATCH /bff/api/v1/notices/${NOTICE}`] = () => {
      current = notice({ title_en: "Sports day 2026", title_te: "", body_te: "", version: 2 });
      return Response.json(current);
    };
    stub.routes[`POST /bff/api/v1/notices/${NOTICE}/approve`] = () => {
      current = { ...current, status: "approved", render_status: "queued", version: 3 };
      return Response.json(current);
    };
    const { container } = renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    expect(await screen.findByText(en.notices.aiDrafted)).toBeVisible();
    expect(screen.getAllByLabelText(en.notices.editor.title)).toHaveLength(1);
    expect(screen.getAllByLabelText(en.notices.editor.body)).toHaveLength(1);
    expect(container.querySelector("[lang='te']")).toBeNull();
    expect(container.textContent ?? "").not.toMatch(/Telugu/);
    // Telugu texts are empty, yet the notice is complete: approving is possible.
    expect(screen.queryByText(off.notices.editor.incomplete)).toBeNull();
    const title = screen.getByLabelText(en.notices.editor.title);
    await userEvent.clear(title);
    await userEvent.type(title, "Sports day 2026");
    await userEvent.click(screen.getByRole("button", { name: en.notices.editor.approve }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: en.notices.editor.approve }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/notices/${NOTICE}/approve`)).toHaveLength(1),
    );
    expect(
      JSON.parse(stub.callsTo(`PATCH /bff/api/v1/notices/${NOTICE}`)[0]?.body ?? "{}"),
    ).toEqual({ title_en: "Sports day 2026", body_en: "Sports day is on 14/11/2026." });
  });

  it("an approved notice previews and copies English only", async () => {
    signedIn(["notice.draft"]);
    const approved = notice({ status: "approved", files_available: true, render_status: "ready" });
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => Response.json(approved);
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const { container } = renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    await userEvent.click(await screen.findByRole("button", { name: en.notices.approved.copy }));
    expect(writeText).toHaveBeenCalledWith("Sports day\nSports day is on 14/11/2026.");
    expect(container.textContent ?? "").not.toMatch(TELUGU_SCRIPT);
    expect(container.querySelector("[lang='te']")).toBeNull();
  });

  it("drafting shows English wording and one English skeleton", async () => {
    signedIn(["notice.draft"]);
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => Response.json(notice(drafting()));
    renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    expect(await screen.findByText(off.notices.drafting.title)).toBeVisible();
    expect(document.body.textContent ?? "").not.toMatch(/Telugu/);
  });

  it("noticeText and noticeComplete leave Telugu out unless it is switched on", () => {
    const text = notice();
    expect(noticeText(text)).toBe("Sports day\nSports day is on 14/11/2026.");
    expect(noticeText(text, { telugu: true })).toContain("క్రీడా దినోత్సవం");
    const englishOnly = notice({ title_te: "", body_te: "" });
    expect(noticeComplete(englishOnly)).toBe(true);
    expect(noticeComplete(englishOnly, { telugu: true })).toBe(false);
  });
});

describe("messages and links", () => {
  it("every circulars, tasks and notices message exists in Telugu", () => {
    const keys = (value: unknown, prefix = ""): string[] =>
      value && typeof value === "object"
        ? Object.entries(value).flatMap(([k, v]) => keys(v, `${prefix}${k}.`))
        : [prefix.slice(0, -1)];
    for (const ns of ["circulars", "tasks", "notices"] as const) {
      expect(keys(messages.te[ns]).sort()).toEqual(keys(messages.en[ns]).sort());
    }
  });

  it("notifications open the circular or the tasks page", () => {
    expect(notificationHref({ resource_type: "circular", resource_id: DOC })).toBe(
      `/circulars/${DOC}`,
    );
    expect(notificationHref({ resource_type: "task", resource_id: TASK })).toBe("/tasks");
  });
});

describe("lists and rows follow what others did (web audit A2, FR-UX-AUD-013)", () => {
  it("a task changed by someone else is read again, so the next click works", async () => {
    signedIn(["task.read", "task.manage"]);
    let version = 1;
    stub.routes["GET /bff/api/v1/tasks"] = () => page([task({ version })]);
    stub.routes[`POST /bff/api/v1/tasks/${TASK}/status`] = (request) => {
      if (request.headers.get("If-Match") === 'W/"1"') {
        version = 2;
        return problem(412, "version_mismatch");
      }
      return Response.json(task({ version: 3, status: "done" }));
    };
    renderWithIntl(<TasksScreen />);
    const user = userEvent.setup();
    const done = () => screen.findByRole("button", { name: new RegExp(en.tasks.move.done) });
    await user.click(await done());
    expect(await screen.findByText(en.tasks.errors.version_mismatch.title)).toBeVisible();
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/tasks").length).toBeGreaterThan(1));
    await user.click(await done());
    await waitFor(() =>
      expect(
        stub.callsTo(`POST /bff/api/v1/tasks/${TASK}/status`).at(-1)?.headers.get("If-Match"),
      ).toBe('W/"2"'),
    );
  });

  it("the circulars inbox finds what is left to review past the first page", async () => {
    signedIn(["document.read"]);
    stub.routes["GET /bff/api/v1/circulars"] = (_request, url) =>
      url.searchParams.get("cursor")
        ? page([circular({ title: "Old circular to decide", open_suggestions: 2 })])
        : Response.json({
            data: [
              circular({
                document_id: "0192f3a4-0000-7000-8000-00000000d0ff",
                title: "Reviewed circular",
                open_suggestions: 0,
                reviewed: true,
              }),
            ],
            next_cursor: "c1",
          });
    renderWithIntl(<CircularsScreen />);
    expect(await screen.findByText("Old circular to decide")).toBeVisible();
  });
});

describe("a circular and who acts on it (FR-FIT-128, FR-FIT-129)", () => {
  const list = (rows: Circular[]) => () => page(rows);

  it("the list names who has each circular; one given to someone leaves 'Not dealt with'", async () => {
    signedIn([READ, TASK_READ, "document.upload"]);
    stub.routes["GET /bff/api/v1/circulars"] = list([
      circular({ title: "Nobody has this", reading_status: "not_read", open_suggestions: 0 }),
      circular({
        document_id: "0192f3a4-0000-7000-8000-00000000d0c9",
        title: "The clerk has this",
        reading_status: "not_read",
        open_suggestions: 0,
        tasks: 1,
        given_to: {
          owner: { membership_id: OWNER, display_name: "Synthetic Clerk" },
          due_on: "2026-01-09",
          overdue: true,
        },
      }),
    ]);
    renderWithIntl(<CircularsScreen />);
    expect(await screen.findByRole("link", { name: "Nobody has this" })).toBeVisible();
    expect(screen.queryByRole("link", { name: "The clerk has this" })).toBeNull();
    await userEvent.click(screen.getByRole("radio", { name: "All" }));
    const row = (await screen.findByRole("link", { name: "The clerk has this" })).closest("tr");
    expect(row).toHaveTextContent("Synthetic Clerk");
    expect(row).toHaveTextContent("late, was due 09/01/2026");
    expect(screen.getByRole("link", { name: "Add a circular" })).toHaveAttribute(
      "href",
      "/documents/new?type=circular",
    );
  });

  it("a photo: give it to someone with the last day, no AI needed", async () => {
    signedIn([READ, REVIEW, TASK_READ, "task.read_all", "task.manage"]);
    const photo: CircularDetail = {
      ...circular({ reading_status: "not_read", open_suggestions: 0 }),
      sensitivity: "C1",
      whole_school: true,
      reading: null,
    };
    stub.routes[`GET /bff/api/v1/circulars/${DOC}`] = () => Response.json(photo);
    stub.routes["GET /bff/api/v1/tasks"] = () => page([]);
    stub.routes["POST /bff/api/v1/tasks"] = () => Response.json(task(), { status: 201 });
    renderWithIntl(<CircularDetailScreen documentId={DOC} />);
    await userEvent.selectOptions(
      await screen.findByRole("combobox", { name: "Give it to" }),
      OWNER,
    );
    await userEvent.type(screen.getByRole("textbox", { name: "Due date" }), "15/12/2026");
    // Everyone may read it, so its title is proposed for the task.
    expect(screen.getByRole("textbox", { name: "Task" })).toHaveValue("UDISE+ data collection");
    await userEvent.click(screen.getByRole("button", { name: "Give it to someone" }));
    await waitFor(() => expect(stub.callsTo("POST /bff/api/v1/tasks")).toHaveLength(1));
    expect(JSON.parse(stub.callsTo("POST /bff/api/v1/tasks")[0]?.body ?? "{}")).toEqual({
      owner_membership_id: OWNER,
      title: "UDISE+ data collection",
      due_on: "2026-12-15",
      document_id: DOC,
    });
    expect(await screen.findByText(messages.en.circulars.giveSaved)).toBeVisible();
  });

  it("a restricted circular proposes no title of its own (DL-08)", async () => {
    signedIn([READ, REVIEW, TASK_READ, "task.manage"]);
    stub.routes[`GET /bff/api/v1/circulars/${DOC}`] = () =>
      Response.json({
        ...circular({ reading_status: "not_read", open_suggestions: 0 }),
        sensitivity: "C2",
        whole_school: false,
        reading: null,
      });
    stub.routes["GET /bff/api/v1/tasks"] = () => page([]);
    renderWithIntl(<CircularDetailScreen documentId={DOC} />);
    expect(await screen.findByRole("textbox", { name: "Task" })).toHaveValue("Follow up circular");
  });

  it("one for information only is marked as dealt with by the person who read it", async () => {
    signedIn([READ, REVIEW]);
    const path = `/bff/api/v1/circulars/${DOC}`;
    stub.routes[`GET ${path}`] = () =>
      Response.json({
        ...circular({ reading_status: "not_read", open_suggestions: 0 }),
        sensitivity: "C1",
        whole_school: true,
        reading: null,
      });
    stub.routes[`POST ${path}/review`] = () => Response.json(detail());
    renderWithIntl(<CircularDetailScreen documentId={DOC} />);
    await userEvent.click(
      await screen.findByRole("button", { name: messages.en.circulars.readByHand }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: messages.en.circulars.markReviewed }),
    );
    await waitFor(() => expect(stub.callsTo(`POST ${path}/review`)).toHaveLength(1));
    expect(stub.callsTo(`POST ${path}/review`)[0]?.headers.get("if-match")).toBe('W/"0"');
  });
});

describe("a parent notice left half edited (FR-DDA-194)", () => {
  it("FR-DDA-194: reload or leaving asks while the edit is not saved, and not before", async () => {
    stub.routes[`GET /bff/api/v1/notices/${NOTICE}`] = () => Response.json(notice());
    const user = userEvent.setup();
    const { unmount } = renderWithIntl(<NoticeDetailScreen noticeId={NOTICE} />);
    const asked = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    const body = await screen.findByDisplayValue("Sports day is on 14/11/2026.");
    expect(asked()).toBe(false);
    await user.type(body, " Come at 9 am.");
    await waitFor(() => expect(asked()).toBe(true));
    unmount();
    resetUnsavedGuardForTesting();
  });
});

describe("who a circular was given to, when the list does not load (FR-DDA-379)", () => {
  it("FR-DDA-379: says it could not load, instead of the form for a circular nobody has", async () => {
    signedIn(["document.read", "task.read", "task.read_all", "task.manage"]);
    stub.routes["GET /bff/api/v1/tasks"] = () => problem(503, "service_unavailable");
    renderWithIntl(<GiveCard circular={detail()} />);
    expect(
      await screen.findByText(messages.en.common.loadErrorTitle, undefined, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(en.circulars.givePerson)).toBeNull();
  });
});
