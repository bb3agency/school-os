import { screen, within } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { messages, renderWithIntl } from "@/test/render";
import routeMap from "./route-permissions.json";
import { SchoolShell } from "./SchoolShell";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return { ...actual, usePathname: () => path.current };
});
const path = vi.hoisted(() => ({ current: "/" }));

function navLinks() {
  return within(screen.getByRole("navigation", { name: "Main" }))
    .getAllByRole("link")
    .map((link) => link.textContent);
}

describe("FR-SHW-001: a page the role does not include", () => {
  afterEach(() => {
    path.current = "/";
  });
  const at = (address: string, permissions: string[] | null) => {
    path.current = address;
    const { unmount } = renderWithIntl(
      <SchoolShell permissions={permissions}>
        <p>the screen</p>
      </SchoolShell>,
    );
    const shown = screen.queryByText("the screen") !== null;
    const said = screen.queryByRole("heading", { level: 1, name: messages.en.shell.closed.title });
    expect(said === null).toBe(shown);
    unmount();
    return shown;
  };

  it("says so once instead of drawing the screen and its refused lists", () => {
    expect(at("/imports", ["student.read_basic"])).toBe(false);
    expect(at("/imports", ["import.run"])).toBe(true);
    // A page under an entry, which the menu does not list.
    expect(at("/exam-schedule/rooms", ["student.read_basic"])).toBe(false);
    expect(at("/exam-schedule/rooms", ["exam.schedule.read"])).toBe(true);
  });

  it("leaves a screen with words of its own, and unknown permissions, alone", () => {
    expect(at("/fees/receipts", ["student.read_basic"])).toBe(true);
    expect(at("/imports", null)).toBe(true);
    // A paused school answers with no permissions at all; its banner says why.
    expect(at("/imports", [])).toBe(true);
  });
});

describe("FR-PLT-004: a paused school (BR-08, 16 §5.5)", () => {
  const OWNER = Object.keys(routeMap.roles.owner);

  it("FR-DDA-361: offers only home, plan and billing and the data export", () => {
    renderWithIntl(
      <SchoolShell paused permissions={OWNER} features={{ fees: true, messaging: true }}>
        <p>x</p>
      </SchoolShell>,
    );
    expect(navLinks()).toEqual([
      messages.en.school.nav.home,
      messages.en.school.nav.billing,
      messages.en.admin.nav.dataExport,
    ]);
  });

  it("FR-DDA-361: closes no page with 'not for your role' (the banner says why)", () => {
    path.current = "/imports";
    renderWithIntl(
      <SchoolShell paused permissions={OWNER}>
        <p>the screen</p>
      </SchoolShell>,
    );
    path.current = "/";
    expect(screen.getByText("the screen")).toBeInTheDocument();
  });
});

describe("school navigation (UX only; the API checks every call)", () => {
  it("shows data quality, correction requests and support access by permission", () => {
    renderWithIntl(
      <SchoolShell
        permissions={["dq.findings.read", "student.identity_change.approve", "breakglass.approve"]}
      >
        <p>x</p>
      </SchoolShell>,
    );
    expect(navLinks()).toEqual(
      expect.arrayContaining(["Check before submitting", "Correction requests", "Support access"]),
    );
  });

  it("hides them without the permissions (either correction permission is enough)", () => {
    renderWithIntl(
      <SchoolShell permissions={["student.identity_change.request"]}>
        <p>x</p>
      </SchoolShell>,
    );
    const links = navLinks();
    expect(links).toContain("Correction requests");
    expect(links).not.toContain("Check before submitting");
    expect(links).not.toContain("Support access");
  });

  it("School structure needs student.read_basic, which GET /academic-years requires (FR-TEN-010)", () => {
    const { unmount } = renderWithIntl(
      <SchoolShell permissions={["support.ticket.create"]}>
        <p>x</p>
      </SchoolShell>,
    );
    expect(navLinks()).toContain("School settings");
    expect(navLinks()).not.toContain("School structure");
    unmount();
    renderWithIntl(
      <SchoolShell permissions={["student.read_basic"]}>
        <p>x</p>
      </SchoolShell>,
    );
    expect(navLinks()).toContain("School structure");
  });

  it("shows the Tally items only while the school's connector is on (M6, ADR-0032)", () => {
    const { unmount } = renderWithIntl(
      <SchoolShell permissions={["finance.read", "tally.configure"]}>
        <p>x</p>
      </SchoolShell>,
    );
    expect(navLinks()).not.toContain("Tally fee dues");
    expect(navLinks()).not.toContain("Tally connector");
    unmount();
    renderWithIntl(
      <SchoolShell permissions={["finance.read", "tally.configure"]} features={{ tally: true }}>
        <p>x</p>
      </SchoolShell>,
    );
    expect(navLinks()).toEqual(expect.arrayContaining(["Tally fee dues", "Tally connector"]));
  });

  it("hides the Tally items without a Tally permission even when the connector is on", () => {
    renderWithIntl(
      <SchoolShell permissions={["student.read_basic"]} features={{ tally: true }}>
        <p>x</p>
      </SchoolShell>,
    );
    expect(navLinks()).not.toContain("Tally fee dues");
    expect(navLinks()).not.toContain("Tally connector");
  });

  it("shows the M5 classroom group by permission, and drops a group left empty", () => {
    renderWithIntl(
      <SchoolShell permissions={["attendance.read"]}>
        <p>x</p>
      </SchoolShell>,
    );
    const nav = screen.getByRole("navigation", { name: "Main" });
    const classroom = within(nav).getByRole("list", { name: "Classroom" });
    expect(
      within(classroom)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Attendance"]);
    // Nothing in "Ask" for this user: no heading without items.
    expect(within(nav).queryByText("Ask")).toBeNull();
  });
});

describe("school sidebar: school, account and top bar (docs/17 §5.2)", () => {
  beforeEach(() => {
    // The idle warning asks the BFF for the session once; signed out here.
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ authenticated: false, kind: "staff" })),
    );
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function sidebar(): HTMLElement {
    const node = document.querySelector<HTMLElement>("[data-sidebar-mode='inline']");
    if (!node) throw new Error("no sidebar");
    return node;
  }

  it("names the active school at the top and offers 'Switch school' only to multi-school users", () => {
    const { unmount } = renderWithIntl(
      <SchoolShell schoolName="Sample Model School" canSwitchSchool>
        <p>x</p>
      </SchoolShell>,
    );
    const top = within(sidebar());
    expect(top.getByText("Current school")).toBeInTheDocument();
    expect(top.getByText("Sample Model School")).toBeInTheDocument();
    const change = top.getByRole("link", { name: "Switch school" });
    expect(change).toHaveAttribute("href", "/choose-school");
    // One place only: not in the top bar any more.
    expect(
      within(screen.getByRole("banner")).queryByRole("link", { name: "Switch school" }),
    ).toBeNull();
    unmount();

    renderWithIntl(
      <SchoolShell schoolName="Sample Model School">
        <p>x</p>
      </SchoolShell>,
    );
    expect(screen.queryByRole("link", { name: "Switch school" })).toBeNull();
  });

  it("the account area shows who is signed in, their role and Lock now; the idle warning once", () => {
    renderWithIntl(
      <SchoolShell
        account={{
          kind: "staff",
          displayName: "Sample Clerk",
          roles: ["office_staff", "custom_role_x"],
        }}
      >
        <p>x</p>
      </SchoolShell>,
    );
    const account = within(sidebar()).getByRole("region", { name: "Your account" });
    expect(within(account).getByText("Signed in as Sample Clerk")).toBeInTheDocument();
    // System roles by name; a custom role key is never shown raw.
    expect(within(account).getByText("Office staff")).toBeInTheDocument();
    expect(account).not.toHaveTextContent("custom_role_x");
    expect(within(account).getByRole("button", { name: "Lock now" })).toBeInTheDocument();
    // Nothing duplicated: one account area, the idle warning outside the sidebar.
    expect(screen.getAllByRole("region", { name: "Your account" })).toHaveLength(1);
    const dialogs = Array.from(document.querySelectorAll("dialog"));
    // The menu drawer and the command palette are the shell's own dialogs.
    expect(
      dialogs.filter(
        (dialog) => !dialog.classList.contains("drawer") && !dialog.classList.contains("palette"),
      ),
    ).toHaveLength(1);
    expect(sidebar().querySelector("dialog")).toBeNull();
  });

  it("the top bar keeps the bell and the language switch; the sidebar does not repeat them", () => {
    renderWithIntl(
      <SchoolShell topbarActions={<button type="button">Notifications</button>}>
        <p>x</p>
      </SchoolShell>,
      // Telugu switched on explicitly (ADR-0036): the language switch exists only then.
      { telugu: true },
    );
    const bar = within(screen.getByRole("banner"));
    expect(bar.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
    expect(bar.getByRole("navigation", { name: "Language" })).toBeInTheDocument();
    expect(within(sidebar()).queryByRole("navigation", { name: "Language" })).toBeNull();
    expect(screen.getAllByRole("navigation", { name: "Language" })).toHaveLength(1);
  });

  it("Telugu: menu, headings and account in Telugu; long labels wrap, never truncate", () => {
    renderWithIntl(
      <SchoolShell
        permissions={["user.manage", "dq.findings.read", "attendance.read"]}
        account={{ kind: "staff", displayName: "Sample Clerk", roles: ["principal"] }}
        schoolName="Sample Model School"
      >
        <p>x</p>
      </SchoolShell>,
      "te",
    );
    const te = messages.te;
    const nav = within(sidebar()).getByRole("navigation", { name: te.school.nav.label });
    expect(within(nav).getByRole("link", { name: te.school.nav.users })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: te.attendance.nav })).toBeInTheDocument();
    expect(
      within(nav).getByRole("list", { name: te.school.nav.sections.checks }),
    ).toBeInTheDocument();
    expect(within(sidebar()).getByText(te.shell.currentSchool)).toBeInTheDocument();
    const account = within(sidebar()).getByRole("region", { name: te.shell.account });
    expect(within(account).getByText(te.school.users.roles.principal)).toBeInTheDocument();
    expect(within(sidebar()).getByRole("button", { name: te.shell.collapse })).toBeInTheDocument();
    expect(sidebar().querySelector(".truncate")).toBeNull();
  });
});
