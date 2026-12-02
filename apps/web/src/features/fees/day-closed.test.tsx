import { QueryClient } from "@tanstack/react-query";
import { screen, waitFor } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { FINANCE_READ, KEYS, MANAGE, type DailyReport } from "./data";
import { DailyScreen } from "./ReportsScreens";

/** FR-UI-047: closing the day is a moment; opening a day closed earlier is not. */

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof Navigation>()),
  usePathname: () => "/fees/daily",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({ locale: "en" }),
}));

const t = messages.en.fees.daily;

function report(date: string, closed: boolean): DailyReport {
  return {
    date,
    by_mode: [],
    by_collector: [],
    receipts: [],
    cancellations: [],
    refunds: [],
    receipts_total: "6100.00",
    cancelled_total: "0.00",
    refunded_total: "0.00",
    net_total: "6100.00",
    cash_to_hand_over: "6100.00",
    cheque_to_hand_over: "0.00",
    closed: closed ? { closed_by_name: "Synthetic Accountant", receipt_count: 2 } : null,
  } as unknown as DailyReport;
}

let stub: BffStub;
let today: string;
let closed: boolean;
beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me([FINANCE_READ, MANAGE]));
  stub.routes["GET /bff/api/v1/fees/status"] = () =>
    Response.json({
      enabled: true,
      today,
      financial_year: "2026-27",
      day_closed: closed,
      paper_size: "A5",
    });
  stub.routes["GET /bff/api/v1/fees/reports/daily"] = () => Response.json(report(today, closed));
});
afterEach(uninstallBffStub);

it("the day closed on this screen: the moment, the amount and who closed it, announced", async () => {
  today = "2026-10-17";
  closed = false;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  renderWithIntl(<DailyScreen />, "en", client);
  await screen.findByRole("button", { name: t.close });
  expect(screen.queryByText(t.closedTitle)).toBeNull();
  closed = true;
  await client.invalidateQueries({ queryKey: KEYS.all });
  const moment = await waitFor(() => {
    const node = document.querySelector("[data-celebrate]");
    expect(node).not.toBeNull();
    return node as HTMLElement;
  });
  expect(moment).toHaveAttribute("role", "status");
  expect(moment).toHaveTextContent(t.closedTitle);
  expect(moment).toHaveTextContent("₹6,100.00");
  expect(moment).toHaveTextContent("Synthetic Accountant");
});

it("a day closed earlier: the quiet note, nothing plays", async () => {
  today = "2026-10-16";
  closed = true;
  renderWithIntl(<DailyScreen />);
  expect(await screen.findByText(t.closedTitle)).toBeVisible();
  expect(document.querySelector("[data-celebrate]")).toBeNull();
});
