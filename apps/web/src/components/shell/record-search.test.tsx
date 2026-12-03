import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearPaletteRecents, paletteRecents } from "@/components/console/CommandPalette";
import { rankItems } from "@/components/console/rank";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { renderWithIntl } from "@/test/render";
import { NAV_WORDS } from "./nav-words";
import { paperNumber } from "./record-search";
import { SchoolShell } from "./SchoolShell";

/*
 * FR-FIT-120..122, FR-FIT-133: what the office has in its hand when the phone rings. Synthetic
 * names and numbers only.
 */

const router = { push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() };
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return { ...actual, usePathname: () => "/", useRouter: () => router };
});

const STUDENTS = "POST /bff/api/v1/students/search";
const DOCUMENTS = "POST /bff/api/v1/documents/search";
const RECEIPTS = "GET /bff/api/v1/fees/receipts";
const CERTIFICATES = "GET /bff/api/v1/certificates";

let stub: BffStub;
beforeEach(() => {
  router.push.mockReset();
  clearPaletteRecents();
  stub = installBffStub();
  stub.routes["GET /bff/session"] = () => Response.json({ authenticated: false, kind: "staff" });
  stub.routes[STUDENTS] = () =>
    page([
      {
        id: "s-1",
        display_name: "Sample Ravi Teja",
        class_section: "IX-A",
        admission_no: "2019/0457",
        status: "active",
      },
    ]);
  stub.routes[DOCUMENTS] = () => page([]);
  stub.routes[RECEIPTS] = () => page([]);
  stub.routes[CERTIFICATES] = () => page([]);
});
afterEach(() => {
  uninstallBffStub();
});

const OFFICE = [
  "student.read_basic",
  "document.read",
  "certificate.read",
  "fee.collect",
  "import.run",
  "tenant.settings.manage",
];

async function open(permissions: readonly string[] = OFFICE) {
  renderWithIntl(
    <SchoolShell
      permissions={permissions}
      features={{ fees: true }}
      account={{ kind: "staff", displayName: "Sample Clerk", roles: ["office_staff"] }}
    >
      <h1>Today</h1>
    </SchoolShell>,
  );
  await userEvent.keyboard("{Control>}k{/Control}");
  return screen.getByRole("combobox");
}

describe("the number of a paper (FR-FIT-121)", () => {
  it.each([
    ["412", { number: "412", paper: null }],
    ["receipt 412", { number: "412", paper: "receipt" }],
    ["Receipt no. 412", { number: "412", paper: "receipt" }],
    ["TC 38", { number: "38", paper: "certificate" }],
    ["RCT/2026-27/000412", { number: "RCT/2026-27/000412", paper: null }],
    ["bonafide TC/2026-27/0038", { number: "TC/2026-27/0038", paper: "certificate" }],
  ])("%s", (text, expected) => {
    expect(paperNumber(text)).toEqual(expected);
  });
  it.each(["ravi", "ravi 9", "9b", "9848012345", "receipt", "2019/0457"])("not %s", (text) => {
    expect(paperNumber(text)).toBeNull();
  });
});

describe("finding a record from the palette (FR-FIT-133)", () => {
  it("half a name and Enter opens the child, not a page with the same letters", async () => {
    const box = await open();
    await userEvent.type(box, "ravi");
    await screen.findByRole("option", { name: /Sample Ravi Teja/ });
    expect(screen.getAllByRole("option")).toHaveLength(1);
    await userEvent.keyboard("{Enter}");
    expect(router.push).toHaveBeenCalledWith("/students/s-1");
    expect(paletteRecents()).toEqual([]);
  });

  it("'receipt 412' asks for the receipt only and shows whose it is", async () => {
    stub.routes[RECEIPTS] = () =>
      page([
        {
          id: "r-1",
          receipt_number: "RCT/2026-27/000412",
          student_name: "Sample Ravi Teja",
          amount: "2350.00",
          receipt_date: "2026-12-01",
        },
      ]);
    const box = await open();
    await userEvent.type(box, "receipt 412");
    const row = await screen.findByRole("option", { name: /RCT\/2026-27\/000412/ });
    expect(row).toHaveTextContent("Sample Ravi Teja");
    expect(row).toHaveTextContent("₹2,350");
    expect(stub.callsTo(RECEIPTS)[0]?.url.searchParams.get("number")).toBe("412");
    expect(stub.callsTo(STUDENTS)).toHaveLength(0);
    expect(stub.callsTo(CERTIFICATES)).toHaveLength(0);
    await userEvent.click(row);
    expect(router.push).toHaveBeenCalledWith("/fees/receipts/r-1");
  });

  it("a circular by words of its title opens its own page; the words go in the body", async () => {
    stub.routes[DOCUMENTS] = () =>
      page([
        {
          id: "d-1",
          title: "SSC nominal rolls",
          issuer: "DEO Sample",
          issued_on: "2026-11-30",
          doc_type: "circular",
        },
      ]);
    const box = await open();
    await userEvent.type(box, "nominal rolls deo");
    const group = await screen.findByRole("group", { name: "Documents" });
    await userEvent.click(within(group).getByRole("option"));
    expect(router.push).toHaveBeenCalledWith("/circulars/d-1");
    const call = stub.callsTo(DOCUMENTS).at(-1);
    expect(call?.url.search).toBe("");
  });

  it("asks only for what the person may open", async () => {
    const box = await open(["student.read_basic"]);
    await userEvent.type(box, "412");
    await screen.findByRole("option", { name: /Sample Ravi Teja/ });
    expect(stub.callsTo(RECEIPTS)).toHaveLength(0);
    expect(stub.callsTo(CERTIFICATES)).toHaveLength(0);
    expect(stub.callsTo(DOCUMENTS)).toHaveLength(0);
  });

  it("another source that fails leaves the children found", async () => {
    stub.routes[DOCUMENTS] = () => problem(500, "internal_error");
    const box = await open();
    await userEvent.type(box, "ravi");
    await screen.findByRole("option", { name: /Sample Ravi Teja/ });
    await waitFor(() => expect(stub.callsTo(DOCUMENTS).length).toBeGreaterThan(0));
    expect(screen.queryByText(/Could not search/)).toBeNull();
  });
});

describe("pages by the words of the office (FR-FIT-133)", () => {
  const items = [
    { id: "/certificates", label: "Certificates" },
    { id: "/fees/daily", label: "Daily collection" },
    { id: "/fees/dues", label: "Fee dues" },
    { id: "/settings/retention", label: "Data retention" },
    { id: "/settings/school", label: "School settings" },
  ].map((item) => ({ ...item, keywords: NAV_WORDS[item.id] ?? "" }));
  const first = (query: string) => rankItems(items, query)[0]?.id;

  it.each([
    ["bonafide", "/certificates"],
    ["tc", "/certificates"],
    ["day book", "/fees/daily"],
    ["defaulters", "/fees/dues"],
    ["logo", "/settings/school"],
    ["fee", "/fees/dues"],
  ])("%s", (query, expected) => {
    expect(first(query)).toBe(expected);
  });

  it("a child's name matches no page by its letters", () => {
    for (const name of ["ravi", "anitha", "sai teja", "ali", "lakshmi"]) {
      expect(rankItems(items, name), name).toEqual([]);
    }
  });
});
