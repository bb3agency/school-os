/* eslint-disable no-restricted-properties -- "Show the whole menu" is a UI preference kept in
   browser storage, so these tests read and clear it. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MENU_STORAGE_KEY, resetMenuFolds } from "@/components/ui/menu-folds";
import { messages, renderWithIntl } from "@/test/render";
import { dailyFirst, dailyPagesFor, SHORT_MENU } from "./daily-menu";
import { NAV_WORDS } from "./nav-words";
import { SCHOOL_PAGES } from "./school-actions";
import routeMap from "./route-permissions.json";
import { schoolNavGroups, SchoolShell, type NavTranslate } from "./SchoolShell";

const path = vi.hoisted(() => ({ current: "/" }));
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return { ...actual, usePathname: () => path.current };
});

const ROLES = routeMap.roles as Record<string, Record<string, string>>;
const FEATURES = { fees: true, messaging: true, admissions: true };
const sections = messages.en.school.nav.sections;
const menuTexts = messages.en.ui.menu;

function shell(role: string) {
  return (
    <SchoolShell
      permissions={Object.keys(ROLES[role] ?? {})}
      features={FEATURES}
      account={{ kind: "staff", displayName: "Sample Person", roles: [role] }}
    >
      <h1>Page</h1>
    </SchoolShell>
  );
}
const menu = () => screen.getByRole("navigation", { name: "Main" });
const links = () => within(menu()).getAllByRole("link");

beforeEach(() => {
  path.current = "/";
  window.localStorage.clear();
  resetMenuFolds();
});

describe("a long menu starts with the day's pages (FR-FIT-132)", () => {
  it.each([
    ["principal", 12],
    ["owner", 12],
    ["office_admin", 12],
    ["office_staff", 12],
    ["accountant", 12],
  ])("%s sees at most %i links until a group is opened", (role, most) => {
    renderWithIntl(shell(role));
    const daily = within(menu()).getByRole("list", { name: sections.daily });
    expect(within(daily).getAllByRole("link").length).toBeGreaterThanOrEqual(6);
    expect(links().length).toBeLessThanOrEqual(most);
    expect(within(daily).getAllByRole("link")[0]).toHaveTextContent("Home");
  });

  it("the group with the current page is open, the others open with one press", async () => {
    path.current = "/fees/cheques";
    renderWithIntl(shell("principal"));
    expect(within(menu()).getByRole("link", { name: "Cheques" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    const records = within(menu()).getByRole("button", { name: sections.records });
    expect(records).toHaveAttribute("aria-expanded", "false");
    expect(within(menu()).queryByRole("link", { name: "Documents" })).toBeNull();
    await userEvent.click(records);
    expect(records).toHaveAttribute("aria-expanded", "true");
    expect(within(menu()).getByRole("link", { name: "Documents" })).toBeVisible();
  });

  it("a daily page stays in the menu once, and the trail still names its own group", () => {
    path.current = "/students";
    renderWithIntl(shell("office_staff"));
    expect(within(menu()).getAllByRole("link", { name: "Students" })).toHaveLength(1);
    const trail = within(screen.getByRole("banner")).getByRole("navigation", {
      name: "Where you are",
    });
    expect(trail).toHaveTextContent(sections.records);
    expect(trail).not.toHaveTextContent(sections.daily);
  });

  it("'Show the whole menu' opens every group and is remembered on this computer", async () => {
    const { unmount } = renderWithIntl(shell("office_admin"));
    const folded = links().length;
    await userEvent.click(within(menu()).getByRole("button", { name: menuTexts.whole }));
    expect(links().length).toBeGreaterThan(folded + 30);
    expect(window.localStorage.getItem(MENU_STORAGE_KEY)).toBe("whole");
    unmount();
    resetMenuFolds();
    renderWithIntl(shell("office_admin"));
    expect(links().length).toBeGreaterThan(folded + 30);
    await userEvent.click(within(menu()).getByRole("button", { name: menuTexts.fold }));
    expect(links()).toHaveLength(folded);
    expect(window.localStorage.getItem(MENU_STORAGE_KEY)).toBeNull();
  });

  it("a short menu (a subject teacher's) stays as it is", () => {
    renderWithIntl(shell("teacher"));
    expect(within(menu()).queryByText(sections.daily)).toBeNull();
    expect(within(menu()).queryByRole("button")).toBeNull();
    expect(links().length).toBeLessThanOrEqual(SHORT_MENU);
  });

  it("two jobs: both lists, each page once; a school's own role gets the office's", () => {
    const both = dailyPagesFor(["accountant", "office_staff"]);
    expect(new Set(both).size).toBe(both.length);
    expect(both).toContain("/certificates");
    expect(dailyPagesFor(["counsellor"])).toEqual(dailyPagesFor(["office_staff"]));
    expect(dailyPagesFor(null)).toEqual([]);
    const some = [{ id: "a", label: "A", items: [{ href: "/", label: "Home" }] }];
    expect(dailyFirst(some, { label: "Every day", hrefs: ["/"] })).toBe(some);
  });
});

describe("other words for a page (FR-FIT-133)", () => {
  it("belong to pages of the menu only, and every listed page has its words", () => {
    const nav = schoolNavGroups(((key: string) => key) as unknown as NavTranslate)
      .flatMap((group) => group.items)
      .map((item) => item.href);
    expect(Object.keys(NAV_WORDS).filter((href) => !nav.includes(href))).toEqual([]);
    expect(SCHOOL_PAGES.filter((page) => nav.includes(page.href))).toEqual([]);
  });
});
