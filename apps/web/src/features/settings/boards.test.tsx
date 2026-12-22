import type { TenantProfile } from "@schoolos/api-client";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { me } from "@/test/records-fixtures";
import { expectOneCall, fireTwice } from "@/test/double-submit";
import { FeesSwitchCard } from "./FeesSwitchCard";
import { ParentLanguageCard } from "./ParentLanguageCard";
import { messages, renderWithIntl } from "@/test/render";
import { BoardsCard, boardRanges, boardsPatch } from "./BoardsCard";

const refresh = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/settings/school",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh, prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/** Boards per school and class, and the alongside mode (US-203, US-204; FR-TEN-020..022). */

const en = messages.en.schoolSettings.boards;
const KEY = ["staff", "tenant"] as const;

const TENANT: TenantProfile = {
  id: "0192f3a4-0000-7000-8000-000000000001",
  code: "synth-a",
  name: "Synthetic Model School A",
  boards: ["CBSE"],
  state_code: "37",
  status: "active",
  plan_tier: "shared",
  deployment_mode: "shared",
  settings: {
    languages: ["en"],
    date_format: "DD/MM/YYYY",
    idle_timeout_minutes: 15,
    ai_features_enabled: true,
    ai_memory_enabled: true,
    ai_monthly_budget_inr: 5000,
    class_boards: {},
    operating_mode: "full",
    current_erp_name: "",
    fees_enabled: false,
    parent_language: "en",
    privacy_request_target_days: 7,
  },
  modules_hidden: [],
  version: 7,
};

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => uninstallBffStub());

describe("FR-TEN-020..022: boards and operating mode", () => {
  it("sends only what changed", () => {
    expect(boardsPatch(TENANT, ["CBSE"], {}, "full", "")).toEqual({});
    expect(
      boardsPatch(TENANT, ["CBSE", "BSEAP"], { XI: "BSEAP" }, "alongside", "Synthetic ERP"),
    ).toEqual({
      boards: ["CBSE", "BSEAP"],
      class_boards: { XI: "BSEAP" },
      operating_mode: "alongside",
      current_erp_name: "Synthetic ERP",
    });
  });

  it("asks for class boards with two boards and the ERP name in alongside mode, then saves", async () => {
    stub.routes["PATCH /bff/api/v1/tenant"] = () => Response.json({ ...TENANT, version: 8 });
    const user = userEvent.setup();
    renderWithIntl(<BoardsCard tenant={TENANT} manage tenantKey={KEY} />);
    expect(screen.queryByLabelText(en.classLabel.replace("{code}", "XI"))).toBeNull();
    await user.click(screen.getByRole("checkbox", { name: en.names.BSEAP }));
    const classXi = screen.getByLabelText(en.classLabel.replace("{code}", "XI"));
    await user.selectOptions(classXi, "BSEAP");
    expect(screen.queryByLabelText(en.erpNameField)).toBeNull();
    await user.click(screen.getByRole("radio", { name: en.modes.alongside.label }));
    await user.type(screen.getByLabelText(en.erpNameField), "Synthetic ERP");
    await user.click(screen.getByRole("button", { name: en.save }));
    await waitFor(() => expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(1));
    const call = stub.callsTo("PATCH /bff/api/v1/tenant")[0];
    expect(call?.headers.get("if-match")).toBe('W/"7"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      boards: ["BSEAP", "CBSE"],
      class_boards: { XI: "BSEAP" },
      operating_mode: "alongside",
      current_erp_name: "Synthetic ERP",
    });
    expect(await screen.findByText(en.saved)).toBeInTheDocument();
  });

  it("FR-QA5-081: keeps the boards of the classes the form does not ask about", async () => {
    stub.routes["PATCH /bff/api/v1/tenant"] = () => Response.json({ ...TENANT, version: 8 });
    const user = userEvent.setup();
    const before = { NUR: "BSEAP", VIII: "BSEAP", X: "BSEAP", XI: "CBSE", XII: "CBSE" } as const;
    const tenant = {
      ...TENANT,
      boards: ["BSEAP", "CBSE"],
      settings: { ...TENANT.settings, class_boards: before },
    };
    renderWithIntl(<BoardsCard tenant={tenant} manage tenantKey={KEY} />);
    await user.click(screen.getByRole("button", { name: en.save }));
    expect(await screen.findByText(en.unchanged)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(en.classLabel.replace("{code}", "XI")), "BSEAP");
    await user.click(screen.getByRole("button", { name: en.save }));
    await waitFor(() => expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(1));
    expect(JSON.parse(stub.callsTo("PATCH /bff/api/v1/tenant")[0]?.body ?? "{}")).toEqual({
      class_boards: { ...before, XI: "BSEAP" },
    });
  });

  it("FR-QA5-081: says the boards of the classes as ranges, in school order", () => {
    expect(
      boardRanges({ X: "BSEAP", XII: "CBSE", NUR: "BSEAP", LKG: "BSEAP", XI: "CBSE", IX: "BSEAP" }),
    ).toEqual([
      { board: "BSEAP", from: "NUR", to: "LKG" },
      { board: "BSEAP", from: "IX", to: "X" },
      { board: "CBSE", from: "XI", to: "XII" },
    ]);
  });

  it("says nothing changed without calling the API", async () => {
    const user = userEvent.setup();
    renderWithIntl(<BoardsCard tenant={TENANT} manage tenantKey={KEY} />);
    await user.click(screen.getByRole("button", { name: en.save }));
    expect(await screen.findByText(en.unchanged)).toBeInTheDocument();
    expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(0);
  });

  it("shows the choice read-only without tenant.settings.manage", () => {
    renderWithIntl(
      <BoardsCard
        tenant={{
          ...TENANT,
          boards: ["CBSE", "BSEAP"],
          settings: {
            ...TENANT.settings,
            class_boards: { XI: "BSEAP" },
            operating_mode: "alongside",
          },
        }}
        manage={false}
        tenantKey={KEY}
      />,
    );
    expect(screen.queryByRole("button", { name: en.save })).toBeNull();
    expect(screen.getByText(`${en.names.CBSE}, ${en.names.BSEAP}`)).toBeInTheDocument();
    expect(screen.getByText(en.modes.alongside.label)).toBeInTheDocument();
  });
});

describe("one PATCH per submit or click (XP-05, FR-TEN-020, FR-LANG-001)", () => {
  it("the boards form sends one PATCH for two synchronous submits", async () => {
    stub.routes["PATCH /bff/api/v1/tenant"] = () => Response.json({ ...TENANT, version: 8 });
    const user = userEvent.setup();
    renderWithIntl(<BoardsCard tenant={TENANT} manage tenantKey={KEY} />);
    const bseap = screen.getByRole("checkbox", { name: en.names.BSEAP });
    await user.click(bseap);
    fireTwice(bseap.closest("form")!, "submit");
    await expectOneCall(stub, "PATCH /bff/api/v1/tenant");
  });

  it("the parent language card sends one PATCH for two synchronous clicks", async () => {
    stub.routes["PATCH /bff/api/v1/tenant"] = () => Response.json({ ...TENANT, version: 8 });
    renderWithIntl(<ParentLanguageCard tenant={TENANT} manage tenantKey={KEY} />);
    const [button] = screen.getAllByRole("button", { name: /Switch to/ });
    fireTwice(button!, "click");
    await expectOneCall(stub, "PATCH /bff/api/v1/tenant");
  });
});

describe("the sidebar follows the boards (web audit A2, FR-UX-AUD-014)", () => {
  it("the page is worked out again on the server after a save, not after a refusal", async () => {
    refresh.mockClear();
    stub.routes["PATCH /bff/api/v1/tenant"] = () =>
      Response.json({ code: "precondition_failed", status: 412 }, { status: 412 });
    const user = userEvent.setup();
    renderWithIntl(<BoardsCard tenant={TENANT} manage tenantKey={KEY} />);
    await user.click(screen.getByRole("checkbox", { name: en.names.BSEAP }));
    await user.click(screen.getByRole("button", { name: en.save }));
    await waitFor(() => expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(1));
    expect(
      await screen.findByText(messages.en.errors.api.precondition_failed.title),
    ).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
    stub.routes["PATCH /bff/api/v1/tenant"] = () => Response.json({ ...TENANT, version: 8 });
    await user.click(screen.getByRole("button", { name: en.save }));
    expect(await screen.findByText(en.saved)).toBeInTheDocument();
    expect(refresh).toHaveBeenCalledTimes(1);
  });
});

describe("the school's switch for fees (FR-FEE-001, FR-LIVE-003)", () => {
  const feesOn = { ...TENANT, settings: { ...TENANT.settings, fees_enabled: true } };
  const fees = messages.en.schoolSettings.feesSwitch;

  it("turns fees on with one PATCH of that setting", async () => {
    stub.routes["PATCH /bff/api/v1/tenant"] = () => Response.json({ ...feesOn, version: 8 });
    renderWithIntl(<FeesSwitchCard tenant={TENANT} manage tenantKey={KEY} />);
    fireTwice(screen.getByRole("button", { name: fees.turnOn }), "click");
    await expectOneCall(stub, "PATCH /bff/api/v1/tenant");
    const call = stub.callsTo("PATCH /bff/api/v1/tenant")[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ fees_enabled: true });
    expect(call?.headers.get("if-match")).toBe('W/"7"');
  });

  it("says SchoolOS still has to open fees while the fee routes answer 404", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["finance.read"]));
    stub.routes["GET /bff/api/v1/fees/status"] = () => problem(404, "module_hidden");
    renderWithIntl(<FeesSwitchCard tenant={feesOn} manage tenantKey={KEY} />);
    expect(await screen.findByText(fees.waitingTitle)).toBeInTheDocument();
  });

  it("FR-SHW-002: asks nothing about fees, and says nothing, for a reader who may not open them", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["student.read_basic"]));
    stub.routes["GET /bff/api/v1/fees/status"] = () => problem(403, "forbidden");
    renderWithIntl(<FeesSwitchCard tenant={feesOn} manage={false} tenantKey={KEY} />);
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(stub.callsTo("GET /bff/api/v1/fees/status")).toHaveLength(0);
    expect(screen.queryByText(fees.waitingTitle)).toBeNull();
    expect(screen.queryByRole("button", { name: fees.turnOff })).toBeNull();
  });
});
