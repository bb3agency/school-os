import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { messages, renderWithIntl } from "@/test/render";
import { letterHref, type UdiseLine, type UdiseRequestDetail } from "./api";
import { UdiseCorrectionsScreen, UdiseRequestScreen } from "./UdiseScreens";

const push = vi.fn();
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/findings/udise-corrections",
    useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * FR-UDI-019: the UDISE+ corrections list and request pages (prepare, print the letter, record
 * sent, close), by keyboard. The import's match basis and "Choose student" / "Skip row" are in
 * match-cell.test.tsx. Synthetic data only.
 */
const um = messages.en.udise;
const REQUEST = "0192f3a4-0000-7000-8000-00000000c001";
const BASE = "/bff/api/v1/dq/udise-corrections";
let stub: BffStub;

function line(state: UdiseLine["state"] = "open"): UdiseLine {
  return {
    student: {
      id: "0192f3a4-0000-7000-8000-0000000005a1",
      display_name: "Synthetica Kiran",
      admission_no: "SYN-7",
    },
    class_section: "IX-A",
    pen: "11111111111",
    attribute_key: "full_name",
    field_label: "Name",
    udise_value: "Synthetica Kiren",
    correct_value: "Synthetica Kiran",
    correct_source: "admission_register",
    evidence: [],
    matches_aadhaar: "yes",
    state,
    requested_in: null,
  } as UdiseLine;
}

function detail(status: UdiseRequestDetail["status"]): UdiseRequestDetail {
  return {
    id: REQUEST,
    profile_key: "bseap-ssc-2027",
    status,
    lines_count: 1,
    students_count: 1,
    prepared_by: "0192f3a4-0000-7000-8000-0000000000a1",
    prepared_at: "2026-11-09T05:00:00Z",
    sent_on: status === "prepared" ? null : "2026-11-10",
    sent_to: status === "prepared" ? null : "meo",
    sent_to_label: status === "prepared" ? null : "Mandal Educational Officer",
    closed_at: null,
    version: 2,
    verified: false,
    groups: [{ key: "names", label: "Names", lines: [line()] }],
    fixed_count: 0,
    open_count: 1,
    recipients: [{ key: "meo", label: "Mandal Educational Officer" }],
  };
}

function signedIn(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

beforeEach(() => {
  stub = installBffStub("staff");
  push.mockReset();
});
afterEach(uninstallBffStub);

describe("UDISE+ corrections list (FR-UDI-019)", () => {
  it("lists the differences and prepares a request by keyboard", async () => {
    signedIn(["dq.readiness.manage"]);
    stub.routes[`GET ${BASE}/candidates`] = () =>
      Response.json({
        profile_key: "bseap-ssc-2027",
        verified: false,
        groups: [{ key: "names", label: "Names", lines: [line()] }],
        lines_count: 1,
        students_count: 1,
        already_requested: 0,
        recipients: [],
      });
    stub.routes[`GET ${BASE}`] = () => Response.json([]);
    stub.routes[`POST ${BASE}`] = () =>
      Response.json({ ...detail("prepared"), groups: undefined }, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<UdiseCorrectionsScreen />);
    expect((await screen.findAllByText("Synthetica Kiran")).length).toBeGreaterThan(0);
    const trigger = screen.getByRole("button", { name: /Prepare request \(1 correction\)/ });
    trigger.focus();
    await user.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: um.prepare.confirm }));
    await waitFor(() => expect(stub.callsTo(`POST ${BASE}`)).toHaveLength(1));
    expect(stub.callsTo(`POST ${BASE}`)[0]?.headers.get("idempotency-key")).toBeTruthy();
    await waitFor(() =>
      expect(push).toHaveBeenCalledWith(`/findings/udise-corrections/${REQUEST}`),
    );
  });

  it("explains when the person may not manage readiness", async () => {
    signedIn(["student.read_basic"]);
    renderWithIntl(<UdiseCorrectionsScreen />);
    expect(await screen.findByText(um.noPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo(`GET ${BASE}/candidates`)).toEqual([]);
  });
});

describe("UDISE+ correction request (FR-UDI-019)", () => {
  it("prints the letter after the sign-in check and records the request as sent", async () => {
    signedIn(["dq.readiness.manage", "export.portal"]);
    stub.routes[`GET ${BASE}/${REQUEST}`] = () => Response.json(detail("prepared"));
    stub.routes[`GET ${BASE}/${REQUEST}/letter`] = () => new Response(null, { status: 204 });
    stub.routes[`POST ${BASE}/${REQUEST}/sent`] = () => Response.json(detail("sent"));
    const user = userEvent.setup();
    renderWithIntl(<UdiseRequestScreen requestId={REQUEST} />);
    await user.click(await screen.findByRole("button", { name: um.letter.prepare }));
    const open = await screen.findByRole("link", { name: new RegExp(um.letter.open) });
    expect(open).toHaveAttribute("href", letterHref(REQUEST));
    expect(open).toHaveAttribute("target", "_blank");

    await user.click(screen.getByRole("button", { name: um.sent.trigger }));
    const dialog = await screen.findByRole("dialog");
    await user.selectOptions(within(dialog).getByLabelText(um.sent.to), "meo");
    await user.click(within(dialog).getByRole("button", { name: um.sent.confirm }));
    await waitFor(() => expect(stub.callsTo(`POST ${BASE}/${REQUEST}/sent`)).toHaveLength(1));
    const [call] = stub.callsTo(`POST ${BASE}/${REQUEST}/sent`);
    expect(call?.headers.get("if-match")).toBe('W/"2"');
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({ sent_to: "meo" });
  });

  it("closes a sent request as done", async () => {
    signedIn(["dq.readiness.manage"]);
    stub.routes[`GET ${BASE}/${REQUEST}`] = () => Response.json(detail("sent"));
    stub.routes[`POST ${BASE}/${REQUEST}/close`] = () => Response.json(detail("done"));
    const user = userEvent.setup();
    renderWithIntl(<UdiseRequestScreen requestId={REQUEST} />);
    expect(await screen.findByText(um.letter.askPrincipal)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: um.sent.trigger })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: um.close.done.trigger }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: um.close.done.trigger }));
    await waitFor(() => expect(stub.callsTo(`POST ${BASE}/${REQUEST}/close`)).toHaveLength(1));
    const [call] = stub.callsTo(`POST ${BASE}/${REQUEST}/close`);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ outcome: "done" });
  });
});
