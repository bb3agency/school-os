import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import {
  changedEntries,
  levelFromKey,
  moveCell,
  setHpcBatchPollDelayForTesting,
  storedCells,
  type Batch,
  type Grid,
  type HpcFormat,
  type Progress,
} from "./data";
import { HpcScreen } from "./HpcScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/hpc",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

// Synthetic fixtures only (invented names).
const id = (suffix: string) => `0192f3a4-0000-7000-8000-${suffix.padStart(12, "0")}`;
const STAMP = {
  version: 1,
  created_at: "2026-06-01T04:30:00Z",
  updated_at: "2026-06-01T04:30:00Z",
};
const YEAR = {
  id: id("y1"),
  label: "2026-27",
  starts_on: "2026-06-01",
  ends_on: "2027-03-31",
  is_current: true,
  archived_at: null,
  ...STAMP,
};
const CLASS_V = {
  id: id("c5"),
  code: "V",
  display_en: "Class V",
  display_te: "5వ తరగతి",
  sort_order: 50,
  archived_at: null,
  ...STAMP,
};
const SECTION = {
  id: id("s5"),
  academic_year_id: YEAR.id,
  class_id: CLASS_V.id,
  name: "A",
  class_teacher_membership_id: null,
  archived_at: null,
  ...STAMP,
};
const SEC = { id: SECTION.id, class_id: CLASS_V.id, academic_year_id: YEAR.id, label: "V-A" };
const ASHA = {
  student_id: id("1"),
  full_name: "Asha Synthetic",
  admission_no: "S-1",
  roll_no: "1",
};
const BALA = {
  student_id: id("2"),
  full_name: "Bala Synthetic",
  admission_no: "S-2",
  roll_no: "2",
};
const LEVELS = [
  { value: 1, label: "Beginner" },
  { value: 2, label: "Progressing" },
  { value: 3, label: "Proficient" },
  { value: 4, label: "Advanced" },
];
const ITEMS = [
  { key: "numbers", label: "Works with numbers", type: "level" as const, max_length: null },
  { key: "shapes", label: "Works with shapes", type: "level" as const, max_length: null },
];
const FORMAT: HpcFormat = {
  key: "parakh-preparatory",
  version: 1,
  stage: "preparatory",
  title: "Holistic progress card, preparatory stage (Classes III-V)",
  classes: ["III", "IV", "V"],
  verified: false,
  sources: ["PARAKH"],
  terms: [
    { key: "T1", name: "Term 1" },
    { key: "T2", name: "Term 2" },
  ],
  parts: [
    {
      key: "teacher",
      title: "Teacher's assessment",
      levels: LEVELS,
      domains: [{ key: "mathematics", title: "Mathematics", items: ITEMS }],
    },
    {
      key: "about_me",
      title: "All about me",
      levels: LEVELS.slice(0, 3),
      domains: [
        {
          key: "about_me",
          title: "All about me",
          items: [{ key: "likes", label: "I like", type: "text", max_length: 120 }],
        },
      ],
    },
  ],
};
const PROGRESS: Progress = {
  section: SEC,
  term: "T1",
  format_key: FORMAT.key,
  students: 2,
  domains: [
    { part: "teacher", domain: "mathematics", title: "Mathematics", cells: 4, filled: 1 },
    { part: "about_me", domain: "about_me", title: "All about me", cells: 2, filled: 0 },
  ],
  batch_id: null,
  batch_status: null,
};
const GRID: Grid = {
  section: SEC,
  term: "T1",
  term_name: "Term 1",
  format_key: FORMAT.key,
  format_version: 1,
  verified: false,
  part: "teacher",
  part_title: "Teacher's assessment",
  domain: "mathematics",
  domain_title: "Mathematics",
  items: ITEMS,
  levels: LEVELS,
  frozen: false,
  students: [
    { student: ASHA, cells: [{ item_key: "numbers", level: 2, text: null, version: 3 }] },
    { student: BALA, cells: [] },
  ],
};
const BATCH: Batch = {
  id: id("b1"),
  academic_year_id: YEAR.id,
  section: SEC,
  term: "T1",
  term_name: "Term 1",
  format_key: FORMAT.key,
  format_version: 1,
  status: "pending_approval",
  generation: 1,
  generated_at: "2026-10-01T05:00:00Z",
  approved_at: null,
  cards: 2,
  pdfs_ready: 0,
  outdated: false,
  version: 1,
  items: [
    {
      id: id("k1"),
      student: ASHA,
      generation: 1,
      pdf_status: "none",
      pdf_generation: null,
      has_pdf: false,
      version: 1,
    },
  ],
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function school(permissions: string[], progress: Progress = PROGRESS) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([YEAR]);
  stub.routes["GET /bff/api/v1/classes"] = () => page([CLASS_V]);
  stub.routes["GET /bff/api/v1/sections"] = () => page([SECTION]);
  stub.routes["GET /bff/api/v1/hpc/formats"] = () => Response.json({ formats: [FORMAT] });
  stub.routes[`GET /bff/api/v1/sections/${SECTION.id}/hpc/progress`] = () =>
    Response.json(progress);
  stub.routes[`GET /bff/api/v1/sections/${SECTION.id}/hpc/entries`] = () => Response.json(GRID);
  stub.routes[`GET /bff/api/v1/hpc-batches/${BATCH.id}`] = () => Response.json(BATCH);
}

async function pickSection() {
  const user = userEvent.setup();
  const picker = await screen.findByRole("combobox", { name: "Section" });
  await waitFor(() => expect(picker).not.toBeDisabled());
  await user.selectOptions(picker, SECTION.id);
  return user;
}

describe("the entry grid on a phone (FR-UI-096)", () => {
  const before = window.matchMedia;
  beforeEach(() => {
    window.matchMedia = ((query: string) => ({
      matches: query.includes("width <"),
      media: query,
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    })) as typeof window.matchMedia;
  });
  afterEach(() => {
    window.matchMedia = before;
  });

  it("one item for the whole class, one tap a level, the next item below, the same save", async () => {
    school(["hpc.read", "hpc.record", "student.read_basic"]);
    stub.routes[`PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`] = () =>
      Response.json({
        written: 1,
        cells: [{ student_id: BALA.student_id, item_key: "numbers", version: 1 }],
      });
    renderWithIntl(<HpcScreen />);
    const user = await pickSection();
    const asha = await screen.findByRole("group", { name: "Asha Synthetic, Works with numbers" });
    expect(within(asha).getByRole("button", { name: "2 Progressing" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.queryByRole("table")).toBeNull();
    const bala = screen.getByRole("group", { name: "Bala Synthetic, Works with numbers" });
    // FR-QA5-197: the number drawn on the button is in its name.
    await user.click(within(bala).getByRole("button", { name: "4 Advanced" }));
    expect(screen.getByLabelText("Item")).toHaveDisplayValue("Works with numbers (2 of 2)");
    await user.click(screen.getByRole("button", { name: "Save now" }));
    await waitFor(() =>
      expect(stub.callsTo(`PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`)).toHaveLength(1),
    );
    const [call] = stub.callsTo(`PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`);
    expect(
      (JSON.parse(call?.body ?? "{}") as { entries: { level: number }[] }).entries,
    ).toMatchObject([{ student_id: BALA.student_id, item_key: "numbers", level: 4 }]);
    await user.click(screen.getByRole("button", { name: "Next item" }));
    expect(
      screen.getByRole("group", { name: "Asha Synthetic, Works with shapes" }),
    ).toBeInTheDocument();
  });
});

describe("entry grid helpers (FR-HPC-011..FR-HPC-013)", () => {
  it("sends only changed cells with the version read; empty clears", () => {
    const stored = storedCells(GRID);
    expect(
      changedEntries(GRID, stored, {
        [`${ASHA.student_id}|numbers`]: 2,
        [`${BALA.student_id}|numbers`]: 4,
        [`${ASHA.student_id}|shapes`]: null,
      }),
    ).toEqual([
      { student_id: BALA.student_id, item_key: "numbers", expected_version: 0, level: 4 },
    ]);
    expect(changedEntries(GRID, stored, { [`${ASHA.student_id}|numbers`]: null })).toEqual([
      { student_id: ASHA.student_id, item_key: "numbers", expected_version: 3 },
    ]);
    expect(changedEntries(GRID, stored, { [`${ASHA.student_id}|nothing`]: 1 })).toEqual([]);
  });

  it("number keys choose a level within the scale and arrows stay inside the grid", () => {
    expect(levelFromKey("3", 4)).toBe(3);
    expect(levelFromKey("5", 4)).toBeNull();
    expect(levelFromKey("a", 4)).toBeNull();
    expect(moveCell(0, 0, "ArrowUp", 2, 2)).toEqual([0, 0]);
    expect(moveCell(0, 0, "ArrowDown", 2, 2)).toEqual([1, 0]);
    expect(moveCell(1, 1, "ArrowRight", 2, 2)).toEqual([1, 1]);
    expect(moveCell(0, 1, "Enter", 2, 2)).toEqual([1, 1]);
    expect(moveCell(0, 0, "Tab", 2, 2)).toBeNull();
  });
});

describe("progress cards screen (ADR-0066)", () => {
  it("without an HPC permission it explains and loads nothing", async () => {
    school([]);
    renderWithIntl(<HpcScreen />);
    expect(await screen.findByText("You cannot open progress cards")).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/hpc/formats")).toHaveLength(0);
  });

  it("FR-UX-SEL-001: a class teacher's only section is chosen; two are left to pick", async () => {
    school(["hpc.read", "hpc.record"]);
    const first = renderWithIntl(<HpcScreen />);
    await waitFor(() =>
      expect(screen.getByRole("combobox", { name: "Section" })).toHaveValue(SECTION.id),
    );
    first.unmount();

    stub.routes["GET /bff/api/v1/sections"] = () =>
      page([SECTION, { ...SECTION, id: "0192f3a4-0000-7000-8000-00000000e0b2", name: "B" }]);
    renderWithIntl(<HpcScreen />);
    const picker = await screen.findByRole("combobox", { name: "Section" });
    await waitFor(() => expect(within(picker).getAllByRole("option")).toHaveLength(3));
    expect(picker).toHaveValue("");
  });

  it("says the formats are not checked and asks for a format first", async () => {
    school(["hpc.read"], { ...PROGRESS, format_key: null, domains: [] });
    renderWithIntl(<HpcScreen />);
    expect(await screen.findByText("Formats not yet checked")).toBeInTheDocument();
    await pickSection();
    expect(
      await screen.findByText("This class has no progress card format yet"),
    ).toBeInTheDocument();
  });

  it("the class teacher keys levels with the number keys and the grid autosaves", async () => {
    school(["hpc.read", "hpc.record"]);
    stub.routes[`PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`] = () =>
      Response.json({
        saved: 1,
        removed: 0,
        unchanged: 0,
        cells: [{ student_id: BALA.student_id, item_key: "numbers", version: 1 }],
      });
    renderWithIntl(<HpcScreen />);
    const user = await pickSection();
    const cell = await screen.findByRole("button", {
      name: /Bala Synthetic, Works with numbers/,
    });
    const gridReads = stub.callsTo(`GET /bff/api/v1/sections/${SECTION.id}/hpc/entries`).length;
    const progressReads = stub.callsTo(
      `GET /bff/api/v1/sections/${SECTION.id}/hpc/progress`,
    ).length;
    cell.focus();
    await user.keyboard("4");
    expect(cell).toHaveTextContent("Advanced");
    // The next row's cell has focus; the arrow key moves back up.
    await user.keyboard("{ArrowUp}");
    expect(
      screen.getByRole("button", { name: /Asha Synthetic, Works with numbers/ }),
    ).toHaveFocus();
    await waitFor(
      () =>
        expect(stub.callsTo(`PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`)).toHaveLength(1),
      { timeout: 4000 },
    );
    const [call] = stub.callsTo(`PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`);
    expect(JSON.parse(String(call?.body))).toEqual({
      term: "T1",
      part: "teacher",
      domain: "mathematics",
      entries: [
        { student_id: BALA.student_id, item_key: "numbers", expected_version: 0, level: 4 },
      ],
    });
    expect(await screen.findByText("All changes saved")).toBeInTheDocument();
    // The saved versions and the filled counts are read again (no stale grid or counts after
    // moving to another domain and back).
    await waitFor(() =>
      expect(stub.callsTo(`GET /bff/api/v1/sections/${SECTION.id}/hpc/entries`).length).toBe(
        gridReads + 1,
      ),
    );
    await waitFor(() =>
      expect(stub.callsTo(`GET /bff/api/v1/sections/${SECTION.id}/hpc/progress`).length).toBe(
        progressReads + 1,
      ),
    );
  });

  it("a refused save keeps the value and offers Try again", async () => {
    school(["hpc.read", "hpc.record"]);
    stub.routes[`PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`] = () =>
      problem(409, "hpc_cards_approved");
    renderWithIntl(<HpcScreen />);
    const user = await pickSection();
    const cell = await screen.findByRole("button", { name: /Bala Synthetic, Works with numbers/ });
    cell.focus();
    await user.keyboard("3");
    expect(
      await screen.findByRole("button", { name: "Try again" }, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
    expect(cell).toHaveTextContent("Proficient");
  });

  it("a save that did not reach the school is retried with the same key (FR-HPC-045)", async () => {
    school(["hpc.read", "hpc.record"]);
    const PUT = `PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`;
    let reachable = false;
    stub.routes[PUT] = () =>
      reachable
        ? Response.json({
            saved: 1,
            removed: 0,
            unchanged: 0,
            cells: [{ student_id: BALA.student_id, item_key: "numbers", version: 1 }],
          })
        : problem(503, "unavailable");
    renderWithIntl(<HpcScreen />);
    const user = await pickSection();
    const cell = await screen.findByRole("button", { name: /Bala Synthetic, Works with numbers/ });
    cell.focus();
    await user.keyboard("3");
    const retry = await screen.findByRole("button", { name: "Retry" }, { timeout: 4000 });
    expect(screen.getByText("Not saved")).toBeInTheDocument();
    // HPC keeps nothing on the device (ADR-0078): the alert says so.
    expect(screen.getByText(/kept on this screen only/)).toBeInTheDocument();
    expect(cell).toHaveTextContent("Proficient");
    reachable = true;
    await user.click(retry);
    expect(await screen.findByText("All changes saved")).toBeInTheDocument();
    const calls = stub.callsTo(PUT);
    expect(calls).toHaveLength(2);
    const first = calls[0]?.headers.get("idempotency-key");
    expect(first).toMatch(/^[A-Za-z0-9_-]{8,128}$/);
    expect(calls[1]?.headers.get("idempotency-key")).toBe(first);
    expect(calls[1]?.body).toBe(calls[0]?.body);
  });

  it("an edit after a failed save sends a new key (FR-HPC-046)", async () => {
    school(["hpc.read", "hpc.record"]);
    const PUT = `PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`;
    stub.routes[PUT] = () => problem(503, "unavailable");
    renderWithIntl(<HpcScreen />);
    const user = await pickSection();
    const cell = await screen.findByRole("button", { name: /Bala Synthetic, Works with numbers/ });
    cell.focus();
    await user.keyboard("3");
    await screen.findByRole("button", { name: "Retry" }, { timeout: 4000 });
    cell.focus();
    await user.keyboard("2");
    expect(screen.queryByText("Not saved")).not.toBeInTheDocument();
    await waitFor(() => expect(stub.callsTo(PUT)).toHaveLength(2), { timeout: 4000 });
    const [first, second] = stub.callsTo(PUT);
    expect(second?.headers.get("idempotency-key")).not.toBe(first?.headers.get("idempotency-key"));
    expect(JSON.parse(String(second?.body)).entries[0].level).toBe(2);
  });

  it("readers see the grid without editing it", async () => {
    school(["hpc.read"]);
    renderWithIntl(<HpcScreen />);
    const user = await pickSection();
    const cell = await screen.findByRole("button", { name: /Bala Synthetic, Works with numbers/ });
    cell.focus();
    await user.keyboard("4");
    expect(cell).toHaveTextContent("Not entered");
    expect(stub.callsTo(`PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`)).toHaveLength(0);
  });

  it("FR-QA5-059: cards older than the entries say so and cannot be approved", async () => {
    school(["hpc.read", "hpc.approve", "hpc.generate"], { ...PROGRESS, batch_id: BATCH.id });
    stub.routes[`GET /bff/api/v1/hpc-batches/${BATCH.id}`] = () =>
      Response.json({ ...BATCH, outdated: true });
    renderWithIntl(<HpcScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Cards" }));
    expect(
      await screen.findByText("Something was entered after these cards were made"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve 2 cards" })).toBeDisabled();
  });

  it("the principal approves a draft batch; print views open the API pages", async () => {
    school(["hpc.read", "hpc.approve", "hpc.generate"], { ...PROGRESS, batch_id: BATCH.id });
    stub.routes[`POST /bff/api/v1/hpc-batches/${BATCH.id}/approve`] = () =>
      Response.json({ ...BATCH, status: "approved", approved_at: "2026-10-02T05:00:00Z" });
    renderWithIntl(<HpcScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Cards" }));
    expect(await screen.findByText("Draft")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Print all cards/ })).toHaveAttribute(
      "href",
      `/bff/api/v1/hpc-batches/${BATCH.id}/print`,
    );
    expect(screen.getByRole("link", { name: /Preview/ })).toHaveAttribute(
      "href",
      `/bff/api/v1/hpc-cards/${BATCH.items[0]!.id}/print`,
    );
    await user.click(screen.getByRole("button", { name: "Approve 2 cards" }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/hpc-batches/${BATCH.id}/approve`)).toHaveLength(1),
    );
    const [call] = stub.callsTo(`POST /bff/api/v1/hpc-batches/${BATCH.id}/approve`);
    expect(call?.headers.get("if-match")).toBe('W/"1"');
  });

  it("FR-HPC-026: after approval the batch is read again (passively) until the PDFs are made", async () => {
    setHpcBatchPollDelayForTesting(() => 20);
    try {
      school(["hpc.read", "hpc.approve", "hpc.generate"], { ...PROGRESS, batch_id: BATCH.id });
      const approved = { ...BATCH, status: "approved" as const, approved_at: "2026-10-02T05:00Z" };
      const queued = {
        ...approved,
        items: [{ ...BATCH.items[0]!, pdf_status: "queued" as const }],
      };
      const made = {
        ...approved,
        pdfs_ready: 1,
        items: [{ ...BATCH.items[0]!, pdf_status: "ready" as const, has_pdf: true }],
      };
      // The worker finishes when the flag is set (not after a number of reads).
      let workerDone = false;
      let isApproved = false;
      stub.routes[`GET /bff/api/v1/hpc-batches/${BATCH.id}`] = () =>
        Response.json(isApproved ? (workerDone ? made : queued) : BATCH);
      stub.routes[`POST /bff/api/v1/hpc-batches/${BATCH.id}/approve`] = () => {
        isApproved = true;
        return Response.json(queued);
      };
      renderWithIntl(<HpcScreen />);
      const user = await pickSection();
      await user.click(await screen.findByRole("tab", { name: "Cards" }));
      await user.click(await screen.findByRole("button", { name: "Approve 2 cards" }));
      await waitFor(() => expect(isApproved).toBe(true));
      await waitFor(() =>
        expect(
          stub.callsTo(`GET /bff/api/v1/hpc-batches/${BATCH.id}`).length,
        ).toBeGreaterThanOrEqual(2),
      );
      expect(screen.queryByRole("button", { name: "Download PDF" })).not.toBeInTheDocument();
      workerDone = true;
      expect(await screen.findByRole("button", { name: "Download PDF" })).toBeInTheDocument();
      const reads = stub.callsTo(`GET /bff/api/v1/hpc-batches/${BATCH.id}`);
      expect(reads.at(-1)?.headers.get("x-sos-passive")).toBe("1");
    } finally {
      setHpcBatchPollDelayForTesting(null);
    }
  });
});

describe("progress card entries are not lost between domains (web audit A2, FR-UX-AUD-004)", () => {
  const ENTRIES = `PUT /bff/api/v1/sections/${SECTION.id}/hpc/entries`;

  it("picking the next domain before the autosave sends the waiting cells", async () => {
    school(["hpc.read", "hpc.record"]);
    stub.routes[ENTRIES] = () =>
      Response.json({
        saved: 1,
        removed: 0,
        unchanged: 0,
        cells: [{ student_id: BALA.student_id, item_key: "numbers", version: 1 }],
      });
    renderWithIntl(<HpcScreen />);
    const user = await pickSection();
    const cell = await screen.findByRole("button", { name: /Bala Synthetic, Works with numbers/ });
    cell.focus();
    await user.keyboard("4");
    stub.routes[`GET /bff/api/v1/sections/${SECTION.id}/hpc/entries`] = () =>
      Response.json({ ...GRID, part: "about_me", domain: "about_me" });
    await user.selectOptions(screen.getByRole("combobox", { name: "Part and area" }), "1");
    await waitFor(() => expect(stub.callsTo(ENTRIES)).toHaveLength(1), { timeout: 900 });
    expect(JSON.parse(String(stub.callsTo(ENTRIES)[0]?.body)).entries).toEqual([
      { student_id: BALA.student_id, item_key: "numbers", expected_version: 0, level: 4 },
    ]);
  });

  it("after a refused save another domain asks first", async () => {
    school(["hpc.read", "hpc.record"]);
    stub.routes[ENTRIES] = () => problem(409, "hpc_cards_approved");
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderWithIntl(<HpcScreen />);
    const user = await pickSection();
    const cell = await screen.findByRole("button", { name: /Bala Synthetic, Works with numbers/ });
    cell.focus();
    await user.keyboard("3");
    await screen.findByRole("button", { name: "Try again" }, { timeout: 4000 });
    await user.selectOptions(screen.getByRole("combobox", { name: "Part and area" }), "1");
    expect(confirm).toHaveBeenCalledWith(messages.en.entryRecovery.switchWarning);
    expect(screen.getByRole("combobox", { name: "Part and area" })).toHaveValue("0");
    expect(cell).toHaveTextContent("Proficient");
    confirm.mockRestore();
  });
});
