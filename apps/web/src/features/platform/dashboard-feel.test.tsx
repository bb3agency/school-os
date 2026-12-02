import type { PlatformDashboard } from "@schoolos/api-client";
import { screen, within } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { expect, it, vi } from "vitest";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { DashboardView } from "./DashboardView";

/** FR-UI-052: four lead numbers, the others in one strip, then what needs attention. */

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof Navigation>()),
  usePathname: () => "/platform",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({ locale: "en" }),
}));

const t = messages.en.platform.dashboard;
const KPIS = {
  mrr_inr: "125000.00",
  arr_inr: "1500000.00",
  schools_by_status: { active: 12, suspended: 1 },
  schools_by_tier: { shared: 11, dedicated: 2 },
  trials_running: 3,
  past_due_count: 1,
  past_due_amount_inr: "5898.82",
  fleet_by_status: { healthy: 4, degraded: 1 },
  ai_spend_mtd_inr: "3200.50",
  open_tickets_by_priority: { p1: 3 },
  plan_limit_alerts: { "80": 1, "100": 1 },
} as unknown as PlatformDashboard;

it("leads with revenue, schools, overdue invoices and the fleet; the rest stand in one strip", () => {
  renderWithIntl(<DashboardView kpis={KPIS} />);
  const numbers = screen.getByRole("region", { name: t.kpisLabel });
  const lead = within(numbers).getAllByRole("group");
  expect(lead.map((card) => card.getAttribute("aria-labelledby"))).toHaveLength(4);
  expect(lead[0]).toHaveAccessibleName(t.mrr);
  expect(lead[1]).toHaveAccessibleName(t.activeSchools);
  expect(lead[2]).toHaveAccessibleName(t.pastDue);
  expect(lead[3]).toHaveAccessibleName(t.fleetHealth);
  // The strip: terms and their numbers, each still findable by its words.
  expect(within(numbers).getAllByRole("term")).toHaveLength(6);
  expect(within(numbers).getByText("₹15,00,000.00")).toBeVisible();
  // A number opens the list that explains it.
  expect(within(numbers).getByRole("link", { name: t.pastDue })).toHaveAttribute(
    "href",
    "/platform/invoices?overdue=true",
  );
  expect(screen.getByRole("region", { name: t.attention.title })).toBeVisible();
  expect(intlErrors).toEqual([]);
});

it("an operator who may read little sees only those numbers, and no empty strip", () => {
  renderWithIntl(
    <DashboardView kpis={{ schools_by_status: { active: 12 } } as unknown as PlatformDashboard} />,
  );
  const numbers = screen.getByRole("region", { name: t.kpisLabel });
  expect(within(numbers).getAllByRole("group")).toHaveLength(1);
  expect(within(numbers).queryByRole("term")).toBeNull();
});
