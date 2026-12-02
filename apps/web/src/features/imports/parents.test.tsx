import { screen, within } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { permissionsFrom } from "@/features/students/me";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import {
  ALL_RECORD_PERMISSIONS,
  ATTRIBUTES,
  ID,
  NOW,
  importBatch,
  importRow,
} from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { ImportDetailView, initialTarget } from "./ImportDetail";
import type { ImportBatch, ImportRow } from "./types";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/imports",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/** Parents and mobile numbers in a spreadsheet (FR-IMP-043..FR-IMP-053). Synthetic data only. */

const im = messages.en.imports;
const COLUMNS: ImportBatch["columns"] = [
  { index: 0, header: "Adm No", suggested: "admission_no", score: 100, target: null },
  { index: 1, header: "Father's Name", suggested: "father_name", score: 100, target: null },
  { index: 2, header: "Father Mobile", suggested: "father_phone", score: 100, target: null },
];
let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(uninstallBffStub);

function open(
  batch: Partial<ImportBatch>,
  {
    rows = [],
    permissions = ALL_RECORD_PERMISSIONS,
  }: { rows?: ImportRow[]; permissions?: readonly string[] } = {},
) {
  stub.routes[`GET /bff/api/v1/imports/${ID.import}/rows`] = () => page(rows);
  return renderWithIntl(
    <ImportDetailView
      batch={{ status: "ready", data: importBatch(batch) }}
      attributes={{ status: "ready", data: ATTRIBUTES }}
      permissions={permissionsFrom([...permissions])}
    />,
  );
}

describe("FR-IMP-043: choosing the parent columns", () => {
  it("pre-selects the number and says what it does and what it never does (FR-IMP-052)", () => {
    open({ columns: COLUMNS });
    const field = screen.getByLabelText<HTMLSelectElement>(
      im.mapping.targetFor.replace("{header}", "Father Mobile"),
    );
    expect(field).toHaveValue("father_phone");
    expect(within(field).getByRole("option", { name: im.targets.contact_phone })).toBeVisible();
    expect(screen.getByText(im.parents.noteNames)).toBeInTheDocument();
    expect(screen.getByText(im.parents.noteConsent)).toBeInTheDocument();
  });

  it("shows the columns as not imported without the permission (FR-IMP-049)", () => {
    open({ columns: COLUMNS, parents: "not_permitted" });
    const field = screen.getByLabelText<HTMLSelectElement>(
      im.mapping.targetFor.replace("{header}", "Father Mobile"),
    );
    expect(field).toHaveValue("ignore");
    expect(within(field).queryByRole("option", { name: im.targets.father_phone })).toBeNull();
    expect(screen.getByText(im.mapping.parentNotImported)).toBeInTheDocument();
    expect(screen.getByText(im.parents.notPermittedBody)).toBeInTheDocument();
    expect(screen.queryByText(im.parents.noteConsent)).toBeNull();
  });

  it("offers none of them for another office's list", () => {
    open({ columns: COLUMNS, source: "udise_plus", parents: "not_offered" });
    expect(screen.queryByText(im.parents.noteTitle)).toBeNull();
    expect(screen.queryByText(im.parents.notPermittedTitle)).toBeNull();
    const column = COLUMNS[2];
    expect(column && initialTarget(column, "not_offered")).toBe("ignore");
  });
});

describe("FR-IMP-046: the parents of each row", () => {
  it("names who is added, shared or completed, and never a number", async () => {
    open(
      { status: "validated", columns: COLUMNS, stats: { valid: 1, parents_new: 1 } },
      {
        rows: [
          importRow({
            parents: [
              {
                relationship: "father",
                name: "Synthetica Ramana",
                has_phone: true,
                action: "share",
                primary: true,
              },
              {
                relationship: "mother",
                name: "Synthetica Lakshmi",
                has_phone: false,
                action: "new",
                primary: false,
              },
            ],
            warnings: [
              {
                field: "father_phone",
                code: "parent_phone_kept",
                message_key: "errors.parent_phone_kept",
              },
            ],
          }),
        ],
      },
    );
    expect(await screen.findByText(/Synthetica Ramana/)).toBeInTheDocument();
    expect(
      screen.getByText(
        [im.parents.action.share, im.parents.withNumber, im.parents.mainContact].join(", "),
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(im.parents.action.new)).toBeInTheDocument();
    expect(screen.getByText(new RegExp(im.issues.parent_phone_kept.slice(0, 40)))).toBeVisible();
  });

  it("shows no parents column when the file has none", async () => {
    open({ status: "validated", stats: { valid: 1 } }, { rows: [importRow()] });
    expect(await screen.findByText("Venkata Sai K.")).toBeInTheDocument();
    expect(screen.queryByText(im.rows.colParents)).toBeNull();
  });
});

describe("FR-IMP-052: after adding the numbers", () => {
  const added: Partial<ImportBatch> = {
    status: "committed",
    committed_at: NOW,
    stats: { committed: 1, parents_new: 2, parent_numbers: 1 },
  };

  it("points to the join slips, for people who may print them", () => {
    open(added, { permissions: [...ALL_RECORD_PERMISSIONS, "messaging.optin.record"] });
    expect(screen.getByText(im.parents.addedNote)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: im.parents.slips })).toHaveAttribute(
      "href",
      expect.stringContaining("/messages/slips"),
    );
  });

  it("keeps the note without the link for everybody else", () => {
    open(added, { permissions: ["import.run"] });
    expect(screen.getByText(im.parents.addedNote)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: im.parents.slips })).toBeNull();
  });
});

describe("FR-IMP-049: numbers for students already here (A-10)", () => {
  it("says who may add them only to people who may not", () => {
    const { unmount } = open({ columns: COLUMNS });
    expect(screen.queryByText(im.parents.noteSensitive)).toBeNull();
    unmount();
    open(
      { columns: COLUMNS },
      { permissions: ALL_RECORD_PERMISSIONS.filter((key) => key !== "student.read_sensitive") },
    );
    expect(screen.getByText(im.parents.noteSensitive)).toBeInTheDocument();
  });
});

describe("FR-IMP-055: a large undo runs in the background", () => {
  const committed: Partial<ImportBatch> = { status: "committed", committed_at: NOW };

  it("shows that it is running, with nothing to press", () => {
    open({ ...committed, status: "reverting" });
    expect(screen.getByText(im.detail.busy.reverting)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: im.revert.open })).toBeNull();
  });

  it("offers to start it again once its worker is gone", () => {
    open({ ...committed, status: "reverting", can_revert: true });
    expect(screen.getByText(im.detail.undoStuckTitle)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: im.revert.open })).toBeInTheDocument();
  });

  it("says on the import why the worker refused it", () => {
    open({ ...committed, error_code: "import_parents_in_use" });
    expect(screen.getByText(im.failure.import_parents_in_use)).toBeInTheDocument();
  });
});
