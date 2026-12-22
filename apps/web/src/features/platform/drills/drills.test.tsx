import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { RESTORE_CHECKS } from "./data";
import { contactSchema, drillStepSchema, restoreDrillSchema } from "./schemas";
import { DrillReportCard } from "./DrillReportCard";
import { DrillsScreen } from "./DrillsScreen";
import { RestoreDrillDetailScreen } from "./RestoreDrillDetailScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/platform/drills",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * Drills in the operator console (F11-E; FR-PLT-095..105): the CERT-In point of contact, the
 * restore drills with RPO/RTO against the targets, and the drill report on a drill incident.
 * Synthetic data only: labels, codes and times.
 */
const dm = messages.en.platform.drills;
const OP = "0192f3a4-0000-7000-8000-0000000000f1";
const INC = "0192f3a4-0000-7000-8000-00000000d001";
let stub: BffStub;

function setPermissions(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/platform/me"] = () =>
    Response.json({ operator_id: OP, roles: ["platform_owner"], permissions, step_up_fresh: true });
}

const DRILL = {
  id: "0192f3a4-0000-7000-8000-00000000r001",
  environment: "dedicated",
  host_label: "ded-synthetic-01",
  backup_point_at: "2026-11-10T04:50:00Z",
  failure_at: "2026-11-10T04:55:00Z",
  restore_started_at: "2026-11-10T05:00:00Z",
  restore_finished_at: "2026-11-10T08:00:00Z",
  checks: Object.fromEntries(RESTORE_CHECKS.map((c) => [c, "pass"])),
  result: "passed",
  rpo_minutes: 5,
  rto_minutes: 185,
  rpo_target_minutes: 15,
  rto_target_minutes: 480,
  rpo_met: true,
  rto_met: true,
  recorded_by: OP,
  created_at: "2026-11-10T09:00:00Z",
};

beforeEach(() => {
  stub = installBffStub("operator");
});
afterEach(() => {
  uninstallBffStub();
});

describe("Drills screen (FR-PLT-097..103)", () => {
  it("shows that no CERT-In contact is designated and lists restore drills against targets", async () => {
    setPermissions(["platform.incidents.read", "platform.drills.read"]);
    stub.routes["GET /bff/api/v1/platform/settings/cert-in-contact"] = () =>
      Response.json({ current: null });
    stub.routes["GET /bff/api/v1/platform/restore-drills"] = () => page([DRILL]);
    renderWithIntl(<DrillsScreen />);
    expect(await screen.findByText(dm.contactNoneTitle)).toBeInTheDocument();
    expect(await screen.findByText("5 of 15 min")).toBeInTheDocument();
    expect(screen.getByText("185 of 480 min")).toBeInTheDocument();
    expect(screen.getByText("Dedicated host (ded-synthetic-01)")).toBeInTheDocument();
    // Read-only operators get neither the designate nor the record button.
    expect(screen.queryByRole("button", { name: dm.contactDesignate })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: dm.record })).not.toBeInTheDocument();
  });

  it("shows the designated contact and offers replace to platform owners", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.contact"]);
    stub.routes["GET /bff/api/v1/platform/settings/cert-in-contact"] = () =>
      Response.json({
        current: {
          id: "c1",
          name: "Synthetic Lead",
          role_title: "Security lead",
          designated_by: OP,
          designated_at: "2026-11-10T05:00:00Z",
        },
      });
    renderWithIntl(<DrillsScreen />);
    expect(await screen.findByText(/Synthetic Lead, Security lead/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: dm.contactReplace })).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/platform/restore-drills")).toHaveLength(0);
  });

  it("FR-QA5-167: designating sends the version the dialog was opened on as If-Match", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.contact"]);
    const url = "PUT /bff/api/v1/platform/settings/cert-in-contact";
    stub.routes["GET /bff/api/v1/platform/settings/cert-in-contact"] = () =>
      Response.json({ current: null, version: 3 });
    stub.routes[url] = () => Response.json({ current: null, version: 4 });
    const user = userEvent.setup();
    renderWithIntl(<DrillsScreen />);
    await user.click(await screen.findByRole("button", { name: dm.contactDesignate }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(dm.contactName), "Synthetic Lead");
    await user.type(within(dialog).getByLabelText(dm.contactRole), "Security lead");
    await user.click(within(dialog).getByRole("button", { name: dm.contactDesignate }));
    await waitFor(() => expect(stub.callsTo(url)).toHaveLength(1));
    expect(stub.callsTo(url)[0]?.headers.get("if-match")).toBe('"3"');
    expect(JSON.parse(stub.callsTo(url)[0]?.body ?? "{}")).toEqual({
      name: "Synthetic Lead",
      role_title: "Security lead",
    });
  });
});

describe("Drill report card (FR-PLT-095, FR-PLT-096, FR-PLT-099)", () => {
  it("shows the targets with achieved minutes and records a hand-kept step", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    const report = {
      incident_id: INC,
      status: "open",
      severity: "P1",
      opened_at: "2026-11-10T04:00:00Z",
      confirmed_at: null,
      cert_in_due_at: "2026-11-10T10:00:00Z",
      cert_in_reported_at: "2026-11-10T09:00:00Z",
      cert_in_contact_designated: false,
      steps: [
        {
          step: "cert_in_reported",
          at: "2026-11-10T09:00:00Z",
          source: "auto",
          recorded_by: null,
          minutes_from_t0: 300,
        },
      ],
      targets: [
        {
          step: "cert_in_reported",
          from_clock: "t0",
          target_minutes: 360,
          due_at: "2026-11-10T10:00:00Z",
          achieved_minutes: 300,
          met: true,
        },
        {
          step: "confirmed",
          from_clock: "t0",
          target_minutes: 60,
          due_at: "2026-11-10T05:00:00Z",
          achieved_minutes: null,
          met: null,
        },
      ],
      targets_met: 1,
      targets_total: 2,
      passed: false,
    };
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}/drill-report`] = () =>
      Response.json(report);
    stub.routes[`POST /bff/api/v1/platform/incidents/${INC}/drill-steps`] = () =>
      Response.json(report);
    renderWithIntl(<DrillReportCard incidentId={INC} manage />);
    expect(await screen.findByText("1 of 2 targets met")).toBeInTheDocument();
    expect(screen.getAllByText(dm.met).length).toBeGreaterThanOrEqual(2); // header and pill
    expect(screen.getByText(dm.notReached)).toBeInTheDocument();
    expect(screen.getByText(dm.contactNoneTitle)).toBeInTheDocument();
    expect(screen.getAllByText(dm.steps.cert_in_reported).length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole("button", { name: dm.recordStep }));
    expect(await screen.findByLabelText(dm.stepLabel)).toBeInTheDocument();
  });
});

describe("Restore drills list paging and links (FR-PLT-113, FR-PLT-114)", () => {
  it("links each drill to its page and loads the next page with the cursor", async () => {
    setPermissions(["platform.drills.read"]);
    const second = { ...DRILL, id: "0192f3a4-0000-7000-8000-00000000r002" };
    stub.routes["GET /bff/api/v1/platform/restore-drills"] = (request) =>
      new URL(request.url).searchParams.get("cursor") === "c2"
        ? page([second])
        : Response.json({ data: [DRILL], next_cursor: "c2" });
    renderWithIntl(<DrillsScreen />);
    const links = await screen.findAllByRole("link", { name: /Open restore drill of/ });
    expect(links[0]).toHaveAttribute(
      "href",
      expect.stringMatching(new RegExp(`/platform/drills/restore/${DRILL.id}$`)),
    );
    await userEvent.click(screen.getByRole("button", { name: messages.en.ui.loadMore.more }));
    expect(await screen.findAllByRole("link", { name: /Open restore drill of/ })).toHaveLength(2);
    const calls = stub.callsTo("GET /bff/api/v1/platform/restore-drills");
    expect(calls.at(-1)?.url.searchParams.get("cursor")).toBe("c2");
    expect(screen.queryByRole("button", { name: messages.en.ui.loadMore.more })).toBeNull();
  });
});

describe("Restore drill page (FR-PLT-113, FR-PLT-114)", () => {
  const PATH = `GET /bff/api/v1/platform/restore-drills/${DRILL.id}`;

  it("shows the facts, RPO and RTO against targets and every check with its result", async () => {
    setPermissions(["platform.drills.read"]);
    stub.routes[PATH] = () =>
      Response.json({
        ...DRILL,
        result: "failed",
        rto_minutes: 300,
        rto_met: false,
        checks: {
          ...DRILL.checks,
          row_counts: "fail",
          app_health: "skipped",
          new_future_check: "pass",
        },
      });
    renderWithIntl(<RestoreDrillDetailScreen drillId={DRILL.id} />);
    expect(await screen.findByRole("heading", { level: 1, name: /Restore of/ })).toBeVisible();
    expect(screen.getAllByText(dm.results.failed).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Dedicated host (ded-synthetic-01)").length).toBeGreaterThan(0);
    expect(screen.getByText("5 of 15 min")).toBeInTheDocument();
    expect(screen.getByText("300 of 480 min")).toBeInTheDocument();
    expect(screen.getByText(dm.missed)).toBeInTheDocument();
    for (const code of RESTORE_CHECKS) {
      expect(screen.getAllByText(dm.checks[code]).length).toBeGreaterThan(0);
    }
    expect(screen.getAllByText(dm.checkResults.fail).length).toBeGreaterThan(0);
    expect(screen.getAllByText(dm.checkResults.skipped).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Other check (new_future_check)").length).toBeGreaterThan(0);
    expect(screen.getByText(dm.recordedByYou)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: dm.title })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform[/]drills$/),
    );
  });

  it("names another operator by a short id", async () => {
    setPermissions(["platform.drills.read"]);
    stub.routes[PATH] = () =>
      Response.json({ ...DRILL, recorded_by: "0192f3a4-0000-7000-8000-0000000000f2" });
    renderWithIntl(<RestoreDrillDetailScreen drillId={DRILL.id} />);
    expect(await screen.findByText("by operator 0192f3a4")).toBeInTheDocument();
  });

  it("says so and asks nothing without platform.drills.read", async () => {
    setPermissions(["platform.incidents.read"]);
    renderWithIntl(<RestoreDrillDetailScreen drillId={DRILL.id} />);
    expect(await screen.findByText(dm.detailNoPermissionTitle)).toBeInTheDocument();
    expect(stub.callsTo(PATH)).toHaveLength(0);
  });

  it("shows not found with the way back for an unknown drill", async () => {
    setPermissions(["platform.drills.read"]);
    stub.routes[PATH] = () => problem(404, "not_found");
    renderWithIntl(<RestoreDrillDetailScreen drillId={DRILL.id} />);
    expect(await screen.findByText(dm.detailNotFoundTitle)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: dm.backToDrills })).toHaveAttribute(
      "href",
      expect.stringMatching(/[/]platform[/]drills$/),
    );
  });

  it("says how to recover when the load fails", async () => {
    setPermissions(["platform.drills.read"]);
    stub.routes[PATH] = () => problem(500, "internal");
    renderWithIntl(<RestoreDrillDetailScreen drillId={DRILL.id} />);
    expect(await screen.findByText(messages.en.common.loadErrorTitle)).toBeInTheDocument();
    expect(screen.getByText(messages.en.common.loadErrorBody)).toBeInTheDocument();
  });
});

describe("drill form schemas", () => {
  it("refuses numbers and e-mail addresses in the CERT-In contact", () => {
    expect(contactSchema.safeParse({ name: "Lead 98765", role_title: "CISO" }).success).toBe(false);
    expect(contactSchema.safeParse({ name: "a@b.test", role_title: "CISO" }).success).toBe(false);
    expect(contactSchema.safeParse({ name: "Synthetic Lead", role_title: "CISO" }).success).toBe(
      true,
    );
  });

  it("only accepts hand-kept drill steps", () => {
    const at = "2026-11-10T09:30";
    expect(drillStepSchema.safeParse({ step: "confirmed", at }).success).toBe(false);
    expect(drillStepSchema.safeParse({ step: "poc_contacted", at }).success).toBe(true);
  });

  it("builds the restore drill body with every check and refuses a passed drill with a failure", () => {
    const base = {
      environment: "dedicated",
      host_label: "ded-synthetic-01",
      backup_point_at: "2026-11-10T09:00",
      failure_at: "",
      restore_started_at: "2026-11-10T09:10",
      restore_finished_at: "2026-11-10T11:00",
      result: "passed",
      ...Object.fromEntries(RESTORE_CHECKS.map((c) => [`check_${c}`, "pass"])),
    };
    const ok = restoreDrillSchema.safeParse(base);
    expect(ok.success).toBe(true);
    if (ok.success) {
      expect(Object.keys(ok.data.checks).sort()).toEqual([...RESTORE_CHECKS].sort());
      expect(ok.data.failure_at).toBeNull();
    }
    expect(restoreDrillSchema.safeParse({ ...base, check_row_counts: "fail" }).success).toBe(false);
    expect(restoreDrillSchema.safeParse({ ...base, host_label: "" }).success).toBe(false);
    expect(
      restoreDrillSchema.safeParse({ ...base, restore_finished_at: "2026-11-10T09:05" }).success,
    ).toBe(false);
  });
});
