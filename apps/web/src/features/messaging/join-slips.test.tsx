import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { CLASS, ID, SECTION, YEAR, me, summary } from "@/test/records-fixtures";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { MAX_CHOSEN_SLIPS, sectionSlipsHref } from "./data";
import { JoinSlipsScreen } from "./MessagesScreen";

/**
 * Join slips for selected students (US-2202 AC2; FR-MSG-009, FR-MSG-111; F13): the join slip
 * screen prints for the whole section or for students ticked from it; the print link carries
 * ids only. Without `student.read_basic` the picker is not offered. Synthetic data only.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/messages/slips",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.messaging.slips;
const FIRST = summary({ id: ID.student, display_name: "Synthetica First Child" });
const SECOND = summary({ id: ID.student2, display_name: "Synthetica Second Child" });

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([YEAR]);
  stub.routes["GET /bff/api/v1/classes"] = () => page([CLASS]);
  stub.routes["GET /bff/api/v1/sections"] = () => page([SECTION]);
  stub.routes["GET /bff/api/v1/students"] = () => page([FIRST, SECOND]);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

async function chooseSection(user: ReturnType<typeof userEvent.setup>) {
  const select = await screen.findByRole("combobox", { name: en.section });
  await within(select).findByRole("option", { name: /Class 9/ });
  await user.selectOptions(select, ID.section);
}

describe("FR-MSG-111: join slips for selected students", () => {
  it("builds a print link with the chosen students' ids only", () => {
    expect(sectionSlipsHref("s-1", ["notices"], ["a", "b"])).toBe(
      "/bff/api/v1/sections/s-1/join-slips?categories=notices&student_ids=a&student_ids=b",
    );
    expect(MAX_CHOSEN_SLIPS).toBe(100);
  });

  it("prints for the ticked students of the chosen section", async () => {
    signedIn(["messaging.optin.record", "student.read_basic"]);
    const user = userEvent.setup();
    renderWithIntl(<JoinSlipsScreen />);
    await chooseSection(user);
    // The whole section by default.
    expect(await screen.findByRole("link", { name: en.print })).toHaveAttribute(
      "href",
      expect.not.stringContaining("student_ids"),
    );

    await user.click(screen.getByRole("radio", { name: en.audienceChosen }));
    expect(await screen.findByText("Synthetica First Child")).toBeInTheDocument();
    expect(screen.getByText(en.chooseStudentsFirst)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: en.printChosen })).toBeNull();
    expect(stub.callsTo("GET /bff/api/v1/students")[0]?.url.searchParams.get("section_id")).toBe(
      ID.section,
    );

    await user.click(screen.getByRole("checkbox", { name: /Synthetica Second Child/ }));
    const link = await screen.findByRole("link", { name: en.printChosen });
    const href = link.getAttribute("href") ?? "";
    expect(href).toContain(`/bff/api/v1/sections/${ID.section}/join-slips?`);
    expect(href).toContain(`student_ids=${ID.student2}`);
    expect(href).not.toContain(ID.student + "&");
    expect(href).not.toContain("Synthetica");
    expect(link).toHaveAttribute("target", "_blank");

    await user.click(screen.getByRole("button", { name: en.selectAll }));
    expect(screen.getByText("2 students selected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: en.clearAll }));
    expect(screen.getByText("No student selected")).toBeInTheDocument();
  });

  it("does not offer the picker without student.read_basic", async () => {
    signedIn(["messaging.optin.record"]);
    const user = userEvent.setup();
    renderWithIntl(<JoinSlipsScreen />);
    await chooseSection(user);
    expect(await screen.findByRole("link", { name: en.print })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: en.audienceChosen })).toBeNull();
    expect(stub.callsTo("GET /bff/api/v1/students")).toHaveLength(0);
  });

  it("says when the section's students cannot be loaded", async () => {
    signedIn(["messaging.optin.record", "student.read_basic"]);
    stub.routes["GET /bff/api/v1/students"] = () => problem(500, "internal_error");
    const user = userEvent.setup();
    renderWithIntl(<JoinSlipsScreen />);
    await chooseSection(user);
    await user.click(await screen.findByRole("radio", { name: en.audienceChosen }));
    expect(
      await screen.findByText(en.studentsLoadError, {}, { timeout: 5000 }),
    ).toBeInTheDocument();
  });
});
