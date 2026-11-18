import { screen } from "@testing-library/react";
import type { TenantBilling, UsageDaily } from "@schoolos/api-client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { ready } from "@/lib/loadable";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { renderWithIntl } from "@/test/render";
import { generatedFileBytes, UsageTable } from "@/features/platform/UsageTable";
import { BillingScreen, storedFilesOf } from "./BillingView";

/**
 * Storage split into the school's documents and generated files (FR-PLT-077; ADR-0076 as
 * amended): byte counts only, on the school's Plan and billing page and the operator usage
 * table. Synthetic data only.
 */

const T = "0192f3a4-0000-7000-8000-000000000001";
let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(uninstallBffStub);

function billing(extra: Record<string, unknown>): Record<string, unknown> {
  return {
    available: true,
    plan_code: "standard",
    plan_name: "Standard",
    tier: "shared",
    billing_period: "monthly",
    status: "active",
    current_period_start: "2026-11-01",
    current_period_end: "2026-11-30",
    trial_ends_at: null,
    past_due_since: null,
    grace_ends_on: null,
    cancel_at_period_end: false,
    usage_date: "2026-11-15",
    usage: [{ metric: "storage_gb", used: "2.10", limit: "10", percent: 21 }],
    amount_due_inr: "0.00",
    ...extra,
  };
}

describe("stored files breakdown (FR-PLT-077)", () => {
  it("the school page shows documents and generated files under the storage meter", async () => {
    stub.routes["GET /bff/api/v1/tenant/billing"] = () =>
      Response.json(
        billing({ stored_files: { documents_bytes: 1_610_612_736, generated_bytes: 524_288_000 } }),
      );
    stub.routes["GET /bff/api/v1/tenant/billing/invoices"] = () => page([]);
    renderWithIntl(<BillingScreen />);
    const note = await screen.findByText(/files SchoolOS made for you/);
    expect(note.textContent).toContain("1.5 GB");
    expect(note.textContent).toContain("500 MB");
  });

  it("says nothing when the split is not known", async () => {
    stub.routes["GET /bff/api/v1/tenant/billing"] = () =>
      Response.json(billing({ stored_files: null }));
    stub.routes["GET /bff/api/v1/tenant/billing/invoices"] = () => page([]);
    renderWithIntl(<BillingScreen />);
    expect(await screen.findByText("Standard")).toBeInTheDocument();
    expect(screen.queryByText(/files SchoolOS made for you/)).not.toBeInTheDocument();
  });

  it("reads only two byte counts from the API answer", () => {
    const plan = billing({
      stored_files: { documents_bytes: 10, generated_bytes: 5, file_name: "x.pdf" },
    }) as unknown as TenantBilling;
    expect(storedFilesOf(plan)).toEqual({ documents_bytes: 10, generated_bytes: 5 });
    expect(storedFilesOf(billing({}) as unknown as TenantBilling)).toBeNull();
    expect(
      storedFilesOf(
        billing({ stored_files: { documents_bytes: "10" } }) as unknown as TenantBilling,
      ),
    ).toBeNull();
  });

  it("the operator usage table has a generated files column, empty when unknown", () => {
    const day = (date: string, generated: number | null): UsageDaily =>
      ({
        tenant_id: T,
        usage_date: date,
        source: "shared_collector",
        active_users: 3,
        staff_users: 7,
        students_active: 120,
        storage_bytes: 2048,
        documents: 4,
        ai_queries: 0,
        ai_answers: 0,
        ai_input_tokens: 0,
        ai_output_tokens: 0,
        ai_cost_inr: "0.00",
        generated_file_bytes: generated,
      }) as unknown as UsageDaily;
    const rows = [day("2026-11-15", 1024), day("2026-11-14", null)];
    expect(rows.map(generatedFileBytes)).toEqual([1024, null]);
    renderWithIntl(<UsageTable usage={ready(rows)} caption="Usage" />);
    expect(screen.getByRole("columnheader", { name: "Of which generated files" })).toBeVisible();
    expect(screen.getByText("1 kB")).toBeInTheDocument();
  });
});
