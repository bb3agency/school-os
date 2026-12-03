import type { AnnouncementBrief } from "@schoolos/api-client";
import { screen, within } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { AnnouncementBanner, resetDismissedAnnouncements } from "./AnnouncementBanner";
import { HomeView, type HomeData } from "./HomeView";

/** The home at first sight (FR-UI-050) and the announcement line above every page (FR-UI-051). */

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof Navigation>()),
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({ locale: "en" }),
}));

const t = messages.en.school.home;

const ready = <T,>(data: T) => ({ status: "ready" as const, data });
const checks = (blockers: number, warnings: number) =>
  ready({
    blockers,
    warnings,
    students_with_blockers: blockers,
    by_rule: [],
    by_severity: {},
    last_run: null,
    profile_key: null,
  }) as unknown as HomeData["checks"];

const office: HomeData = {
  name: "Lakshmi Devi",
  permissions: ["dq.findings.read", "student.create", "import.run", "kb.ask", "user.manage"],
  roles: ["office_admin"],
  checks: checks(2, 1),
  pending: ready({ count: 0, more: false }),
  imports: ready([]),
};

/** 3 December 2026, 20:30 UTC is already 2 in the morning of the 4th in India. */
const at = (iso: string) => vi.setSystemTime(new Date(iso));
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  at("2026-12-03T04:00:00Z");
});
afterEach(() => {
  vi.useRealTimers();
});

describe("the home's first lines", () => {
  it("greets by the time of day in India, with the day in words, whatever the PC's clock zone", () => {
    const { unmount } = renderWithIntl(<HomeView data={office} />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Good morning, Lakshmi Devi",
    );
    expect(screen.getByText("Thursday, 3 December 2026")).toBeVisible();
    unmount();
    at("2026-12-03T12:00:00Z"); // 17:30 IST
    renderWithIntl(<HomeView data={office} />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Good evening");
    expect(intlErrors).toEqual([]);
  });

  it("counts what is waiting only when every number is in", () => {
    const { unmount } = renderWithIntl(<HomeView data={office} />);
    expect(screen.getByText("1 thing is waiting for you.")).toBeVisible();
    unmount();
    const { unmount: second } = renderWithIntl(
      <HomeView data={{ ...office, pending: { status: "loading" } }} />,
    );
    expect(screen.getByText(t.summary.plain)).toBeVisible();
    second();
    const { unmount: third } = renderWithIntl(
      <HomeView data={{ ...office, pending: { status: "error" } as HomeData["pending"] }} />,
    );
    expect(screen.getByText(t.summary.plain)).toBeVisible();
    third();
    renderWithIntl(<HomeView data={{ ...office, checks: checks(0, 0) }} />);
    expect(screen.getByText("Nothing is waiting for you.")).toBeVisible();
  });

  it("before the name is known it is simply the home", () => {
    renderWithIntl(<HomeView data={{ ...office, name: null }} />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(t.title);
  });
});

describe("rows and shortcuts", () => {
  it("each row's tile says how it stands, beside words that say the same", () => {
    renderWithIntl(<HomeView data={office} />);
    const work = screen.getByRole("region", { name: t.work.title });
    const tone = (title: string) =>
      within(work)
        .getByRole("heading", { name: title })
        .closest("li")
        ?.querySelector("[data-tone]")
        ?.getAttribute("data-tone");
    expect(tone(t.checksToReview)).toBe("danger");
    expect(tone(t.changesWaiting)).toBe("success");
    expect(within(work).getByText(t.work.changesNone)).toBeVisible();
  });

  it("offers only what the person may do and the header does not already offer", () => {
    renderWithIntl(<HomeView data={office} />);
    // Two or more make a list: here only "Invite a staff member" is left, so there is none.
    expect(screen.queryByRole("region", { name: t.shortcuts })).toBeNull();
  });

  it("lists several shortcuts, each once on the page", () => {
    renderWithIntl(
      <HomeView
        data={{
          ...office,
          permissions: [...(office.permissions ?? []), "document.upload", "student.export"],
        }}
      />,
    );
    const links = within(screen.getByRole("region", { name: t.shortcuts })).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/documents/new",
      "/documents/new?type=circular",
      "/exports/new/student-list",
      "/settings/users/new",
    ]);
    expect(screen.getAllByRole("link", { name: messages.en.ui.palette.addStudent })).toHaveLength(
      1,
    );
  });

  it("one lonely count that a row repeats is not shown twice", () => {
    renderWithIntl(
      <HomeView
        data={{
          ...office,
          roles: ["principal"],
          permissions: ["student.identity_change.approve"],
          checks: null,
          imports: null,
          pending: ready({ count: 4, more: false }),
        }}
      />,
    );
    expect(screen.queryByRole("region", { name: t.kpi.label })).toBeNull();
    expect(screen.getByText("4 changes are waiting for approval.")).toBeVisible();
  });
});

describe("the announcement line", () => {
  const NOTICE: AnnouncementBrief = {
    id: "0192f3a4-0000-7000-8000-00000000aa02",
    severity: "info",
    title_en: "New guide",
    title_te: "New guide",
    body_en: "How to close the day.",
    body_te: "How to close the day.",
    starts_at: "2026-12-01T00:00:00Z",
    ends_at: "2099-12-06T01:30:00Z",
  };

  it("is in the server's first HTML, so it never pushes the page down later", () => {
    const { container } = renderWithIntl(<AnnouncementBanner initial={[NOTICE]} />);
    // At once, without waiting for an answer, and nothing is asked again.
    expect(container).toHaveTextContent("New guide How to close the day.");
    expect(stub.callsTo("GET /bff/api/v1/announcements")).toHaveLength(0);
  });

  let stub: BffStub;
  beforeEach(() => {
    stub = installBffStub("staff");
    resetDismissedAnnouncements();
  });
  afterEach(uninstallBffStub);

  it("is one line of text with its end time and a named Hide, not a panel", async () => {
    vi.useRealTimers();
    stub.routes["GET /bff/api/v1/announcements"] = () =>
      Response.json([
        {
          id: "0192f3a4-0000-7000-8000-00000000aa01",
          severity: "maintenance",
          title_en: "Maintenance on Sunday",
          title_te: "Maintenance on Sunday",
          body_en: "SchoolOS is unavailable from 06:00 to 07:00.",
          body_te: "SchoolOS is unavailable from 06:00 to 07:00.",
          starts_at: "2026-12-01T00:00:00Z",
          ends_at: "2099-12-06T01:30:00Z",
        },
      ]);
    renderWithIntl(<AnnouncementBanner />);
    const title = await screen.findByText("Maintenance on Sunday");
    expect(title.parentElement).toHaveTextContent(
      "Maintenance on Sunday SchoolOS is unavailable from 06:00 to 07:00.",
    );
    // Outside the part that may be cut.
    expect(screen.getByText("Shown until 06/12/2099 07:00").closest(".line-clamp-3")).toBeNull();
    expect(screen.getByRole("button", { name: "Hide: Maintenance on Sunday" })).toBeVisible();
  });
});
