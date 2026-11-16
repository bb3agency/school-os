import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { contactSchema, drillStepSchema, restoreDrillSchema, RESTORE_CHECKS } from "./data";
import { DrillReportCard } from "./DrillReportCard";
import { DrillsScreen } from "./DrillsScreen";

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
