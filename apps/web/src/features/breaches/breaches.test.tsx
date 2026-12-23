import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { notificationHref } from "@/features/notifications/data";
import { NowField } from "./NowField";
import { BreachDetailScreen } from "./BreachDetailScreen";
import { BreachesScreen } from "./BreachesScreen";
import { NewBreachScreen } from "./NewBreachScreen";
import { DutyClockPill } from "./parts";
import {
  dutyClock,
  registerOrder,
  type Breach,
  type BreachDetail,
  type Duty,
  type DutyClock,
} from "./types";

const push = vi.fn();
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/privacy/breaches",
    useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/** Breach register (ADR-0050; US-2701, US-2702; FR-DPDP-030..035). Synthetic data only. */
const bm = messages.en.breaches;
const NOW = new Date("2026-10-21T06:00:00Z");
const B1 = "0192f3a4-0000-7000-8000-00000000b001";
const B2 = "0192f3a4-0000-7000-8000-00000000b002";
const READ = "privacy.breach.read";
const MANAGE = "privacy.breach.manage";
let stub: BffStub;

function duties(extra: Partial<Record<Duty["key"], Partial<Duty>>> = {}): Duty[] {
  return (["board_notice", "board_report", "people_notified"] as const).map((key) => ({
    key,
    due_at:
      key === "board_notice"
        ? "2026-10-21T00:00:00Z"
        : key === "board_report"
          ? "2026-10-22T23:00:00Z"
          : null,
    done_at: null,
    method: null,
    overdue: key === "board_notice",
    default_rule: key === "board_notice",
    ...extra[key],
  }));
}

function breach(extra: Partial<Breach> = {}): Breach {
  return {
    id: B1,
    origin: "school",
    noticed_at: "2026-10-20T00:00:00Z",
    categories: ["contact", "attendance"],
    approx_children: 1284,
    approx_guardians: 2100,
    approx_staff: 0,
    status: "open",
    duties: duties(),
    next_duty: { key: "board_notice", due_at: "2026-10-21T00:00:00Z", hours_left: -6 },
    processor_facts: null,
    platform_reopens: 0,
    platform_reopened_at: null,
    platform_incident_id: null,
    closed_at: null,
    created_at: "2026-10-20T00:10:00Z",
    version: 3,
    ...extra,
  };
}

function detail(extra: Partial<BreachDetail> = {}): BreachDetail {
  return {
    ...breach(),
    description: "A printed attendance list with parents' phone numbers was left on a bus.",
    containment: null,
    close_reason: null,
    affected: { students: 0, guardians: 0, staff: 0 },
    recorded_by_name: "Venkata Naga Sai Lakshmi Prasanna Kumari Bhimavarapu",
    ...extra,
  };
}

function setMe(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  stub = installBffStub("staff");
  push.mockReset();
});
afterEach(() => {
  uninstallBffStub();
  vi.useRealTimers();
});

describe("duty clocks (FR-DPDP-032)", () => {
  it("counts whole hours left, overdue, within the hour, done and no clock", () => {
    expect(dutyClock({ due_at: "2026-10-22T23:30:00Z", done_at: null }, NOW)).toEqual({
      state: "due",
      hours: 41,
    });
    expect(dutyClock({ due_at: "2026-10-21T00:00:00Z", done_at: null }, NOW)).toEqual({
      state: "overdue",
      hours: 6,
    });
    expect(dutyClock({ due_at: "2026-10-21T06:30:00Z", done_at: null }, NOW)).toEqual({
      state: "dueSoon",
    });
    expect(dutyClock({ due_at: null, done_at: null }, NOW)).toEqual({ state: "noClock" });
    expect(
      dutyClock({ due_at: "2026-10-21T00:00:00Z", done_at: "2026-10-20T10:00:00Z" }, NOW).state,
    ).toBe("done");
  });

  it("a breach notification opens the breach (resource_type breach_record)", () => {
    expect(notificationHref({ resource_type: "breach_record", resource_id: B1 })).toBe(
      `/privacy/breaches/${B1}`,
    );
  });

  it("puts open notices from SchoolOS first", () => {
    const rows = registerOrder([
      breach({ id: B1 }),
      breach({ id: B2, origin: "processor_notice" }),
    ]);
    expect(rows.map((row) => row.id)).toEqual([B2, B1]);
  });
});

describe("US-2701 breach register", () => {
  it("shows the next duty with its time left and a processor notice on top", async () => {
    setMe([READ, MANAGE]);
    stub.routes["GET /bff/api/v1/privacy/breaches"] = () =>
      Response.json([
        breach(),
        breach({
          id: B2,
          origin: "processor_notice",
          next_duty: { key: "board_report", due_at: "2026-10-22T23:00:00Z", hours_left: 41 },
        }),
      ]);
    renderWithIntl(<BreachesScreen />);
    expect(await screen.findByText("Board report due in 41 h")).toBeInTheDocument();
    expect(screen.getByText("Board notice overdue by 6 h")).toBeInTheDocument();
    expect(screen.getByText("SchoolOS reported a breach on its side")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: bm.record })).toHaveAttribute(
      "href",
      expect.stringContaining("/privacy/breaches/new"),
    );
  });

  it("auditors read the register without the record action", async () => {
    setMe([READ]);
    stub.routes["GET /bff/api/v1/privacy/breaches"] = () => Response.json([]);
    renderWithIntl(<BreachesScreen />);
    expect(await screen.findByText(bm.emptyTitle)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: bm.record })).toBeNull();
  });

  it("without privacy.breach.read nothing is loaded", async () => {
    setMe(["student.read_basic"]);
    renderWithIntl(<BreachesScreen />);
    expect(await screen.findByText(bm.noPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/privacy/breaches")).toEqual([]);
  });

  it("the form lists every problem in an error summary before sending", async () => {
    setMe([READ, MANAGE]);
    const user = userEvent.setup();
    renderWithIntl(<NewBreachScreen />);
    await user.click(await screen.findByRole("button", { name: bm.form.submit }));
    const summary = await screen.findByRole("alert");
    expect(within(summary).getByText(messages.en.validation.chooseCategories)).toBeInTheDocument();
    expect(stub.callsTo("POST /bff/api/v1/privacy/breaches")).toEqual([]);
  });
});

describe("US-2702 breach detail", () => {
  it("shows three duty clocks and records a duty as done with If-Match", async () => {
    setMe([READ, MANAGE]);
    stub.routes[`GET /bff/api/v1/privacy/breaches/${B1}`] = () => Response.json(detail());
    stub.routes[`PATCH /bff/api/v1/privacy/breaches/${B1}`] = () =>
      Response.json(detail({ version: 4 }));
    const user = userEvent.setup();
    renderWithIntl(<BreachDetailScreen breachId={B1} />);
    expect(await screen.findByText("Board notice overdue by 6 h")).toBeInTheDocument();
    expect(screen.getByText("Board report due in 41 h")).toBeInTheDocument();
    expect(screen.getByText("Families and staff told: as soon as possible")).toBeInTheDocument();
    const buttons = screen.getAllByRole("button", { name: bm.detail.markDone });
    expect(buttons).toHaveLength(3);
    await user.click(buttons[0] as HTMLElement);
    const dialog = screen.getByRole("dialog", { name: "Mark done: Board notice" });
    await user.selectOptions(within(dialog).getByLabelText(bm.detail.method), "portal");
    await user.click(within(dialog).getByRole("button", { name: bm.detail.markDone }));
    await waitFor(() =>
      expect(stub.callsTo(`PATCH /bff/api/v1/privacy/breaches/${B1}`)).toHaveLength(1),
    );
    const call = stub.callsTo(`PATCH /bff/api/v1/privacy/breaches/${B1}`)[0];
    expect(call?.headers.get("if-match")).toBe('W/"3"');
    const body = JSON.parse(call?.body ?? "{}") as { board_notice?: { method: string } };
    expect(body.board_notice?.method).toBe("portal");
  });

  it("closing with open duties needs a reason; the API's refusal is explained", async () => {
    setMe([READ, MANAGE]);
    stub.routes[`GET /bff/api/v1/privacy/breaches/${B1}`] = () => Response.json(detail());
    stub.routes[`PATCH /bff/api/v1/privacy/breaches/${B1}`] = () => problem(409, "duties_open");
    const user = userEvent.setup();
    renderWithIntl(<BreachDetailScreen breachId={B1} />);
    await user.click(await screen.findByRole("button", { name: bm.detail.close }));
    const dialog = screen.getByRole("dialog", { name: bm.detail.closeTitle });
    await user.click(within(dialog).getByRole("button", { name: bm.detail.close }));
    expect(
      await within(dialog).findByText(messages.en.validation.reasonTooShort),
    ).toBeInTheDocument();
    await user.type(
      within(dialog).getByLabelText(bm.detail.closeReason),
      "The bus company returned the list unopened.",
    );
    await user.click(within(dialog).getByRole("button", { name: bm.detail.close }));
    expect(await within(dialog).findByText(bm.errors.duties_open.title)).toBeInTheDocument();
  });

  it("a reader sees the facts but no actions", async () => {
    setMe([READ]);
    stub.routes[`GET /bff/api/v1/privacy/breaches/${B1}`] = () => Response.json(detail());
    renderWithIntl(<BreachDetailScreen breachId={B1} />);
    expect(await screen.findByText(/left on a bus/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: bm.detail.markDone })).toBeNull();
    expect(screen.queryByRole("button", { name: bm.drafts.makeNotice })).toBeNull();
  });

  it("D49: a breach SchoolOS reopened says so and can be closed again", async () => {
    setMe([READ, MANAGE]);
    stub.routes[`GET /bff/api/v1/privacy/breaches/${B1}`] = () =>
      Response.json(
        detail({
          origin: "processor_notice",
          platform_incident_id: "0192f3a4-0000-7000-8000-00000000e001",
          platform_reopens: 2,
          platform_reopened_at: "2026-10-21T04:00:00Z",
        }),
      );
    renderWithIntl(<BreachDetailScreen breachId={B1} />);
    expect(await screen.findByText(bm.detail.reopenedTitle)).toBeInTheDocument();
    expect(
      screen.getByText(/reopened this incident on 21\/10\/2026.*2 times in all/),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: bm.detail.close })).toBeInTheDocument();
  });

  it("D49: no reopen note on a breach SchoolOS never reopened", async () => {
    setMe([READ]);
    stub.routes[`GET /bff/api/v1/privacy/breaches/${B1}`] = () => Response.json(detail());
    renderWithIntl(<BreachDetailScreen breachId={B1} />);
    expect(await screen.findByText(/left on a bus/)).toBeInTheDocument();
    expect(screen.queryByText(bm.detail.reopenedTitle)).toBeNull();
  });
});

describe("D59 affected-people picker", () => {
  const YEAR = "0192f3a4-0000-7000-8000-0000000000a1";
  const CLASS = "0192f3a4-0000-7000-8000-0000000000c1";
  const SECTION = "0192f3a4-0000-7000-8000-0000000000d1";
  const stamp = {
    version: 1,
    created_at: "2026-06-01T00:00:00Z",
    updated_at: "2026-06-01T00:00:00Z",
  };

  it("counts a picked section and fills the form; only counts are saved", async () => {
    setMe([READ, MANAGE]);
    stub.routes[`GET /bff/api/v1/privacy/breaches/${B1}`] = () => Response.json(detail());
    stub.routes["GET /bff/api/v1/academic-years"] = () =>
      page([
        {
          id: YEAR,
          label: "2026-27",
          starts_on: "2026-06-01",
          ends_on: "2027-03-31",
          is_current: true,
          ...stamp,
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
          ...stamp,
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
          ...stamp,
        },
      ]);
    stub.routes[`POST /bff/api/v1/privacy/breaches/${B1}/affected:count`] = () =>
      Response.json({ students: 38, guardians: 61, staff: 0 });
    stub.routes[`PATCH /bff/api/v1/privacy/breaches/${B1}`] = () =>
      Response.json(detail({ version: 4 }));
    const user = userEvent.setup();
    renderWithIntl(<BreachDetailScreen breachId={B1} />);
    await user.click(await screen.findByRole("button", { name: bm.detail.editFacts }));
    await user.click(screen.getByRole("button", { name: bm.picker.open }));
    const picker = screen.getByRole("dialog", { name: bm.picker.title });
    const use = within(picker).getByRole("button", { name: bm.picker.use });
    expect(use).toBeDisabled();
    await user.click(await within(picker).findByRole("checkbox", { name: "Class IX · A" }));
    await user.click(within(picker).getByRole("button", { name: bm.picker.count }));
    expect(
      await within(picker).findByText("38 children, 61 parents and guardians, 0 staff"),
    ).toBeInTheDocument();
    const call = stub.callsTo(`POST /bff/api/v1/privacy/breaches/${B1}/affected:count`)[0];
    const sent = JSON.parse(call?.body ?? "{}") as { section_ids?: string[] };
    expect(sent.section_ids).toEqual([SECTION]);
    await user.click(use);
    await waitFor(() => expect(picker).not.toHaveAttribute("open"));
    const edit = screen.getByRole("dialog", { name: bm.detail.editFactsTitle });
    expect(within(edit).getByLabelText(bm.form.approxChildren)).toHaveValue("38");
    expect(within(edit).getByLabelText(bm.form.approxGuardians)).toHaveValue("61");
    // D66: focus lands on the filled count, not back on the picker's trigger.
    expect(within(edit).getByLabelText(bm.form.approxChildren)).toHaveFocus();
    await user.click(within(edit).getByRole("button", { name: bm.detail.saveFacts }));
    await waitFor(() =>
      expect(stub.callsTo(`PATCH /bff/api/v1/privacy/breaches/${B1}`)).toHaveLength(1),
    );
    const saved = JSON.parse(
      stub.callsTo(`PATCH /bff/api/v1/privacy/breaches/${B1}`)[0]?.body ?? "{}",
    ) as Record<string, unknown>;
    expect(saved.approx_children).toBe(38);
    expect(saved.approx_guardians).toBe(61);
    expect(saved).not.toHaveProperty("section_ids");
  });
});

describe("worst case: duty clock chips wrap on a phone (T2-1, NFR-A11Y-001)", () => {
  // break-ui: the longest duty name and the longest clock sentence, in English and in Telugu
  // (the switch on), inside a 320px card. jsdom does not lay out, so the check is the chip's
  // wrapping classes: a nowrap sm chip with a sentence runs past its card at 360px.
  const cases: Array<[string, DutyClock]> = [
    ["done", { state: "done", doneAt: "2026-12-31T23:59:00Z" }],
    ["overdue", { state: "overdue", hours: 1234 }],
    ["no clock", { state: "noClock" }],
  ];
  it.each(cases)("%s: the chip may wrap and never forces one line", (_, clock) => {
    for (const locale of ["en", "te"] as const) {
      const { container, unmount } = renderWithIntl(
        <div className="w-80">
          <DutyClockPill duty="people_notified" clock={clock} />
        </div>,
        locale,
      );
      const chip = container.querySelector("span.rounded-full");
      expect(chip?.textContent?.length, locale).toBeGreaterThan(15);
      expect(chip?.className, locale).toContain("break-anywhere");
      expect(chip?.className, locale).not.toContain("whitespace-nowrap");
      unmount();
    }
  });
});

describe("the time a duty was done (web audit A2, FR-UX-AUD-029)", () => {
  it("starts at the time the field appears", () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-10-21T10:00:00Z") });
    try {
      renderWithIntl(<NowField name="done_at" label="Done at" />);
      expect(screen.getByLabelText("Done at")).toHaveValue("2026-10-21T15:30");
      expect(screen.getByLabelText("Done at")).toHaveAttribute("max", "2026-10-21T15:30");
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("finding one affected student (web audit A2, SEC-008, FR-UX-AUD-033)", () => {
  it("sends the name in the body, never in a URL that proxies log", async () => {
    setMe([READ, MANAGE]);
    stub.routes[`GET /bff/api/v1/privacy/breaches/${B1}`] = () => Response.json(detail());
    for (const list of ["academic-years", "classes", "sections"]) {
      stub.routes[`GET /bff/api/v1/${list}`] = () => page([]);
    }
    stub.routes["GET /bff/api/v1/students"] = () => page([]);
    stub.routes["POST /bff/api/v1/students/search"] = () => page([]);
    const user = userEvent.setup();
    renderWithIntl(<BreachDetailScreen breachId={B1} />);
    await user.click(await screen.findByRole("button", { name: bm.detail.editFacts }));
    await user.click(screen.getByRole("button", { name: bm.picker.open }));
    const picker = screen.getByRole("dialog", { name: bm.picker.title });
    await user.type(within(picker).getByLabelText(bm.picker.studentSearch), "Synthetica Ravi");
    await user.click(within(picker).getByRole("button", { name: bm.picker.find }));
    await waitFor(() => expect(stub.callsTo("POST /bff/api/v1/students/search")).toHaveLength(1));
    const call = stub.callsTo("POST /bff/api/v1/students/search")[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ query: "Synthetica Ravi", limit: 20 });
    expect(stub.calls.some((one) => /Synthetica/.test(decodeURIComponent(String(one.url))))).toBe(
      false,
    );
  });
});

/** Whether closing the tab now would ask first (the shared unsaved-changes warning). */
function asksBeforeLeaving(): boolean {
  const event = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(event);
  return event.defaultPrevented;
}

describe("leaving a breach half written (FR-DDA-513)", () => {
  it("asks once something is typed", async () => {
    setMe([READ, MANAGE]);
    renderWithIntl(<NewBreachScreen />);
    const what = await screen.findByRole("textbox", { name: bm.form.descriptionLabel });
    expect(asksBeforeLeaving()).toBe(false);
    await userEvent.type(what, "A synthetic list was left on a shared desk.");
    expect(asksBeforeLeaving()).toBe(true);
  });
});
