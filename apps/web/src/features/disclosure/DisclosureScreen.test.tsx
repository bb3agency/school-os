import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import type { DisclosureDraft, DisclosureFormat } from "./data";
import { DisclosureScreen } from "./DisclosureScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/settings/disclosure",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/** CBSE disclosure screen (R3-1C; ADR-0051; FR-DISC-004, FR-DISC-008). Synthetic data only. */
const dm = messages.en.disclosure;
let stub: BffStub;

const FORMAT: DisclosureFormat = {
  key: "cbse-appendix-ix",
  version: 1,
  title: "Mandatory public disclosure",
  verified: true,
  sources: [],
  sections: [
    {
      key: "general",
      title: "General information",
      items: [
        {
          key: "affiliation_no",
          label: "Affiliation number",
          fill: "input",
          type: "text",
          required: true,
          contact: false,
          takes_documents: false,
          max_length: 40,
          max_value: null,
          max_rows: null,
        },
      ],
    },
  ],
};

const DRAFT: DisclosureDraft = {
  format_key: "cbse-appendix-ix",
  format_version: 1,
  inputs: { affiliation_no: "1130001" },
  documents: {},
  from_schoolos: {},
  missing: [],
  expired_policy: "warn",
  teacher_count_source: "memberships",
  teacher_count_source_used: "memberships",
  staff_register_on: false,
  version: 3,
  updated_at: null,
  updated_by_name: null,
};

function routes() {
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(["disclosure.edit", "disclosure.publish"]));
  stub.routes["GET /bff/api/v1/disclosure/format"] = () => Response.json(FORMAT);
  stub.routes["GET /bff/api/v1/disclosure/draft"] = () => Response.json(DRAFT);
  stub.routes["GET /bff/api/v1/disclosure/snapshots"] = () => Response.json([]);
  stub.routes["GET /bff/api/v1/disclosure/link"] = () => Response.json({ url: null });
}

beforeEach(() => {
  stub = installBffStub("staff");
  routes();
});
afterEach(() => uninstallBffStub());

describe("publishing never freezes a draft other than the one on screen (XP-01, FR-DISC-008)", () => {
  it("offers Publish only once the typed changes are saved", async () => {
    const user = userEvent.setup();
    renderWithIntl(<DisclosureScreen />);
    const field = await screen.findByLabelText(/Affiliation number/);
    const publish = screen.getByRole("button", { name: dm.publish.open });
    expect(publish).toBeEnabled();

    await user.clear(field);
    await user.type(field, "1130002");
    expect(screen.getByRole("button", { name: dm.publish.open })).toBeDisabled();
    expect(screen.getByText(dm.publish.saveFirst)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: messages.en.schoolSettings.discard }));
    expect(screen.getByRole("button", { name: dm.publish.open })).toBeEnabled();
    expect(screen.queryByText(dm.publish.saveFirst)).not.toBeInTheDocument();
  });
});

describe("the draft editor saves once per submit (XP-02, FR-DISC-004)", () => {
  it("two synchronous submits send one PUT", async () => {
    stub.routes["PUT /bff/api/v1/disclosure/draft"] = () =>
      Response.json({ ...DRAFT, version: 4, inputs: { affiliation_no: "1130002" } });
    const user = userEvent.setup();
    renderWithIntl(<DisclosureScreen />);
    const field = await screen.findByLabelText(/Affiliation number/);
    await user.clear(field);
    await user.type(field, "1130002");
    const form = field.closest("form");
    expect(form).not.toBeNull();
    act(() => {
      fireEvent.submit(form!);
      fireEvent.submit(form!);
    });
    await waitFor(() => expect(stub.callsTo("PUT /bff/api/v1/disclosure/draft")).toHaveLength(1));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(stub.callsTo("PUT /bff/api/v1/disclosure/draft")).toHaveLength(1);
  });
});

describe("format version 2 in the editor (FR-DISC-014, FR-DISC-016)", () => {
  const V2: DisclosureFormat = {
    ...FORMAT,
    version: 2,
    sections: [
      ...FORMAT.sections,
      {
        key: "staff",
        title: "Staff",
        items: [
          {
            key: "staff_qualifications",
            label: "Staff by category and highest qualification",
            fill: "input",
            type: "count_table",
            required: false,
            contact: false,
            takes_documents: false,
            max_length: null,
            max_value: 1000,
            max_rows: null,
            rows: [{ key: "pgt", label: "PGT" }],
            columns: [{ key: "doctorate", label: "Doctorate" }],
          },
        ],
      },
    ],
  };

  it("says the draft moved from version 1 and edits counts per category", async () => {
    stub.routes["GET /bff/api/v1/disclosure/format"] = () => Response.json(V2);
    stub.routes["GET /bff/api/v1/disclosure/draft"] = () =>
      Response.json({ ...DRAFT, format_version: 2, carried_over_from: 1, dropped: ["old_item"] });
    stub.routes["PUT /bff/api/v1/disclosure/draft"] = () =>
      Response.json({ ...DRAFT, format_version: 2, version: 4 });
    const user = userEvent.setup();
    renderWithIntl(<DisclosureScreen />);
    expect(await screen.findByText("Moved from format version 1")).toBeInTheDocument();
    expect(screen.getByText(/1 item from the old version/)).toBeInTheDocument();
    const cell = screen.getByRole("textbox", { name: "PGT, Doctorate" });
    await user.type(cell, "2");
    await user.click(screen.getByRole("button", { name: dm.save }));
    await waitFor(() => expect(stub.callsTo("PUT /bff/api/v1/disclosure/draft")).toHaveLength(1));
    const [call] = stub.callsTo("PUT /bff/api/v1/disclosure/draft");
    expect(JSON.parse(call!.body).inputs).toEqual({
      affiliation_no: "1130001",
      staff_qualifications: { pgt: { doctorate: 2 } },
    });
  });
});

describe("teacher counts from the staff register (FR-DISC-020..023)", () => {
  it("sends the chosen source with the draft", async () => {
    stub.routes["GET /bff/api/v1/disclosure/draft"] = () =>
      Response.json({ ...DRAFT, staff_register_on: true });
    stub.routes["PUT /bff/api/v1/disclosure/draft"] = () =>
      Response.json({ ...DRAFT, version: 4, teacher_count_source: "staff_register" });
    const user = userEvent.setup();
    renderWithIntl(<DisclosureScreen />);
    const select = await screen.findByLabelText(dm.teacherSource.label);
    expect(screen.getByText(dm.teacherSource.usingMemberships)).toBeInTheDocument();
    await user.selectOptions(select, "staff_register");
    await user.click(screen.getByRole("button", { name: dm.save }));
    await waitFor(() => expect(stub.callsTo("PUT /bff/api/v1/disclosure/draft")).toHaveLength(1));
    const [call] = stub.callsTo("PUT /bff/api/v1/disclosure/draft");
    expect(JSON.parse(call!.body).teacher_count_source).toBe("staff_register");
  });

  it("says when the register was chosen but is off", async () => {
    stub.routes["GET /bff/api/v1/disclosure/draft"] = () =>
      Response.json({ ...DRAFT, teacher_count_source: "staff_register" });
    renderWithIntl(<DisclosureScreen />);
    expect(await screen.findByText(dm.teacherSource.fallbackTitle)).toBeInTheDocument();
    expect(screen.getByText(dm.teacherSource.registerOff)).toBeInTheDocument();
  });
});

describe("saving the draft (web audit A2, FR-UX-AUD-003, FR-UX-AUD-021)", () => {
  it("says Saved, and takes no typing while the save runs", async () => {
    let stored = { ...DRAFT };
    stub.routes["GET /bff/api/v1/disclosure/draft"] = () => Response.json(stored);
    let finish: () => void = () => {};
    stub.routes["PUT /bff/api/v1/disclosure/draft"] = () =>
      new Promise<Response>((resolve) => {
        finish = () => {
          stored = { ...DRAFT, version: 4, inputs: { affiliation_no: "1130002" } };
          resolve(Response.json(stored));
        };
      });
    const user = userEvent.setup();
    renderWithIntl(<DisclosureScreen />);
    const field = await screen.findByLabelText(/Affiliation number/);
    await user.clear(field);
    await user.type(field, "1130002");
    await user.click(screen.getByRole("button", { name: dm.save }));
    await waitFor(() => expect(screen.getByLabelText(/Affiliation number/)).toBeDisabled());
    // The fieldset spaces its cards itself: the form's own spacing reaches only its children, so
    // with `display: contents` the sections stuck together.
    expect(screen.getByLabelText(/Affiliation number/).closest("fieldset")).toHaveClass(
      "space-y-5",
    );
    await waitFor(() => expect(stub.callsTo("PUT /bff/api/v1/disclosure/draft")).toHaveLength(1));
    finish();
    await waitFor(() => expect(screen.getByLabelText(/Affiliation number/)).toBeEnabled());
    expect(await screen.findByText(dm.saved)).toBeInTheDocument();
  });
});

describe("typed disclosure details are not lost by leaving the page", () => {
  it("FR-DDA-269: the browser asks before an unsaved draft is closed, and not once saved", async () => {
    stub.routes["PUT /bff/api/v1/disclosure/draft"] = () =>
      Response.json({ ...DRAFT, version: 4, inputs: { affiliation_no: "1130002" } });
    const user = userEvent.setup();
    renderWithIntl(<DisclosureScreen />);
    const field = await screen.findByLabelText(/Affiliation number/);
    const asks = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(asks()).toBe(false);
    await user.clear(field);
    await user.type(field, "1130002");
    expect(asks()).toBe(true);
    await user.click(screen.getByRole("button", { name: dm.save }));
    await screen.findByText(dm.saved);
    await waitFor(() => expect(asks()).toBe(false));
  });
});
