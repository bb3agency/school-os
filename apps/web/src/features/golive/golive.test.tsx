import { QueryClient } from "@tanstack/react-query";
import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { ShellPages } from "@/components/shell/shell-pages";
import { HomeScreen } from "@/features/school/HomeView";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { GoLiveScreen } from "./GoLiveScreen";
import { STEP_KEYS, countArgs, nextStep, progressOf, type GoLive, type GoLiveStep } from "./data";

/** FA-11 school side (FR-ONB-001..020): the go-live checklist page and the home card. */

const g = messages.en.goLive;
let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(uninstallBffStub);

const step = (
  key: string,
  status: GoLiveStep["status"],
  counts: Record<string, number> = {},
  threshold: number | null = null,
): GoLiveStep => ({ key, status, counts, threshold, href: `/${key}`, opened: true });

function checklist(overrides: Partial<GoLive> = {}): GoLive {
  return {
    version: 1,
    steps: [
      step("structure", "done", { current_year: 1, classes: 12, sections: 24 }),
      step("students", "done", { students: 1 }, 1),
      step("register", "todo", { checked: 0, blockers: 0, warnings: 3 }),
      step("staff", "restricted"),
      step("class_teachers", "todo", { sections: 24, with_class_teacher: 19 }),
      step(
        "whatsapp",
        "todo",
        { connected: 1, guardians_with_phone: 610, opted_in: 212, share_percent: 34 },
        50,
      ),
      step("fees", "not_applicable"),
    ],
    done: 2,
    todo: 3,
    not_applicable: 1,
    restricted: 1,
    complete: false,
    ...overrides,
  };
}

describe("go-live data helpers", () => {
  it("progress counts the steps that apply, restricted ones included", () => {
    expect(progressOf(checklist())).toEqual({ done: 2, total: 6, percent: 33 });
    expect(progressOf({ done: 0, todo: 0, restricted: 0 })).toEqual({
      done: 0,
      total: 0,
      percent: 100,
    });
  });

  it("the next step is the first one to do", () => {
    expect(nextStep(checklist())?.key).toBe("register");
    expect(nextStep({ steps: [step("structure", "done")] })).toBeNull();
  });

  it("every step key has its messages and count arguments", () => {
    for (const key of STEP_KEYS) {
      const m = g.steps[key];
      expect(m.title && m.help && m.counts && m.action, key).toBeTruthy();
      expect(Object.keys(countArgs(step(key, "todo"))).length, key).toBeGreaterThan(0);
    }
    expect(countArgs(step("structure", "todo", { current_year: 1 }))).toMatchObject({
      year: "yes",
      classes: 0,
    });
  });

  it("the staff register step counts working and teaching people only (FR-ONB-031)", () => {
    expect(STEP_KEYS.indexOf("staff_register")).toBe(STEP_KEYS.indexOf("staff") + 1);
    expect(countArgs(step("staff_register", "done", { working: 5, teaching: 3 }, 1))).toEqual({
      working: 5,
      teaching: 3,
    });
  });
});

describe("go-live staff register step", () => {
  it("shows the register's counts and links to the register (FR-ONB-031)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["tenant.structure.manage"]));
    stub.routes["GET /bff/api/v1/go-live"] = () =>
      Response.json(
        checklist({
          steps: [
            {
              ...step("staff_register", "todo", { working: 0, teaching: 0 }, 1),
              href: "/staff-register",
            },
          ],
          done: 0,
          todo: 1,
          not_applicable: 0,
          restricted: 0,
          complete: false,
        }),
      );
    renderWithIntl(<GoLiveScreen />);
    const [item] = await screen.findAllByRole("listitem");
    expect(within(item!).getByText(g.steps.staff_register.title)).toBeVisible();
    expect(within(item!).getByText("Nobody on the register yet · 0 teaching")).toBeVisible();
    expect(
      within(item!).getByRole("link", { name: g.steps.staff_register.action }),
    ).toHaveAttribute("href", "/staff-register");
  });
});

describe("go-live buttons only to screens the person may open (FR-QA5-087)", () => {
  it("the owner's students step has no button to Imports, which the owner may not open", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["tenant.structure.manage"]));
    stub.routes["GET /bff/api/v1/go-live"] = () =>
      Response.json(
        checklist({
          steps: [
            { ...step("students", "done", { students: 400 }, 1), href: "/imports" },
            { ...step("register", "todo"), href: "/findings" },
          ],
          done: 1,
          todo: 1,
          not_applicable: 0,
          restricted: 0,
          complete: false,
        }),
      );
    renderWithIntl(
      <ShellPages.Provider value={[{ href: "/findings", label: "Check before submitting" }]}>
        <GoLiveScreen />
      </ShellPages.Provider>,
    );
    const [students, register] = await screen.findAllByRole("listitem");
    expect(within(students!).queryByRole("link")).toBeNull();
    expect(within(register!).getByRole("link")).toHaveAttribute("href", "/findings");
  });
});

describe("go-live checklist page", () => {
  it("shows each step with its status, counts and the screen that fixes it", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["tenant.structure.manage"]));
    stub.routes["GET /bff/api/v1/go-live"] = () => Response.json(checklist());
    renderWithIntl(<GoLiveScreen />);

    expect(
      await screen.findByRole("heading", { level: 2, name: "2 of 6 steps done" }),
    ).toBeVisible();
    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(7);
    const register = items[2]!;
    expect(within(register).getByText(g.steps.register.title)).toBeVisible();
    expect(within(register).getByText(g.status.todo)).toBeVisible();
    expect(
      within(register).getByText("Not checked yet · no open blockers · 3 warnings"),
    ).toBeVisible();
    expect(within(register).getByRole("link", { name: g.steps.register.action })).toHaveAttribute(
      "href",
      "/register",
    );
    expect(
      screen.getByText(
        "Connected · 212 of 610 guardians with a mobile number opted in (34%, target 50%)",
      ),
    ).toBeVisible();
    expect(screen.getByText("19 of 24 sections have a class teacher")).toBeVisible();
    // Restricted and not-applicable steps carry no counts and no link.
    const staff = items[3]!;
    expect(within(staff).getByText(g.restrictedBody)).toBeVisible();
    expect(within(staff).queryByRole("link")).toBeNull();
    const fees = items[6]!;
    expect(within(fees).getByText(g.status.not_applicable)).toBeVisible();
    expect(within(fees).getByText(g.notApplicableBody)).toBeVisible();
    // Done steps keep a quiet link to their screen.
    expect(
      within(items[0]!).getByRole("link", { name: `${g.view}: ${g.steps.structure.title}` }),
    ).toBeVisible();
    expect(intlErrors).toEqual([]);
  });

  it("FR-WALK-014: says that SchoolOS has not opened fees or Ask yet, and whom to ask", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me(["tenant.structure.manage", "support.ticket.create"]));
    stub.routes["GET /bff/api/v1/go-live"] = () =>
      Response.json(
        checklist({
          steps: [
            { ...step("fees", "not_applicable"), opened: false },
            { ...step("documents", "not_applicable"), opened: false },
            step("whatsapp", "not_applicable"),
          ],
        }),
      );
    renderWithIntl(<GoLiveScreen />);
    expect(await screen.findByText(g.notOpenedBody.fees)).toBeVisible();
    expect(screen.getByText(g.notOpenedBody.ask)).toBeVisible();
    expect(screen.getAllByText(g.status.not_opened)).toHaveLength(2);
    expect(screen.getByText(g.notApplicableBody)).toBeVisible();
    const links = screen.getAllByRole("link", { name: new RegExp(g.askSupport) });
    expect(links.map((link) => link.getAttribute("href"))).toEqual(["/support", "/support"]);
  });

  it("is read again each time it opens, even within the app's 30 s cache (journey Q3-1, D98)", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["tenant.structure.manage"]));
    let structure: GoLiveStep["status"] = "todo";
    stub.routes["GET /bff/api/v1/go-live"] = () =>
      Response.json(
        checklist({
          steps: [step("structure", structure, { current_year: 1, classes: 1, sections: 1 })],
          done: structure === "done" ? 1 : 0,
          todo: structure === "done" ? 0 : 1,
          not_applicable: 0,
          restricted: 0,
        }),
      );
    // The app's defaults (components/providers/QueryProvider.tsx): answers stay fresh 30 s.
    const client = new QueryClient({
      defaultOptions: { queries: { staleTime: 30_000, retry: false } },
    });
    const first = renderWithIntl(<GoLiveScreen />, "en", client);
    expect(await screen.findByText(g.status.todo)).toBeVisible();
    first.unmount();
    // The office admin adds the structure on its screen, then comes back through the menu.
    structure = "done";
    renderWithIntl(<GoLiveScreen />, "en", client);
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/go-live")).toHaveLength(2));
    expect(await screen.findByText(g.status.done)).toBeVisible();
  });

  it("without the permission: an explanation and no call", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.read_basic"]));
    renderWithIntl(<GoLiveScreen />);
    expect(await screen.findByText(g.noPermissionTitle)).toBeVisible();
    expect(stub.callsTo("GET /bff/api/v1/go-live")).toHaveLength(0);
  });
});

describe("go-live card on the home", () => {
  it("replaces the getting-started steps until the checklist is complete", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["tenant.structure.manage"]));
    stub.routes["GET /bff/api/v1/go-live"] = () => Response.json(checklist());
    renderWithIntl(<HomeScreen />);
    expect(
      await screen.findByText(
        "2 of 6 steps done. Finish the rest to bring SchoolOS into daily use.",
      ),
    ).toBeVisible();
    expect(screen.getByText(`Next: ${g.steps.register.title}`)).toBeVisible();
    expect(screen.getByRole("link", { name: g.home.action })).toHaveAttribute("href", "/go-live");
    expect(screen.queryByRole("list", { name: messages.en.school.home.steps.label })).toBeNull();
    expect(intlErrors).toEqual([]);
  });

  it("is gone once every step that applies is done", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["tenant.structure.manage"]));
    stub.routes["GET /bff/api/v1/go-live"] = () =>
      Response.json(checklist({ done: 6, todo: 0, restricted: 0, complete: true }));
    renderWithIntl(<HomeScreen />);
    await screen.findByText(messages.en.school.home.nothingTitle);
    expect(screen.queryByRole("link", { name: g.home.action })).toBeNull();
  });

  it("teachers never load it", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json({
        ...me(["tenant.structure.manage", "attendance.record"]),
        roles: ["teacher"],
      });
    renderWithIntl(<HomeScreen />);
    await screen.findByRole("link", { name: /Take attendance/ });
    expect(stub.callsTo("GET /bff/api/v1/go-live")).toHaveLength(0);
  });
});
