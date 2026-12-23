import { screen } from "@testing-library/react";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import type { AutopaySettings } from "./autopay";
import { AutopayScreen } from "./AutopayScreen";

/** UPI Autopay (FR-FEE-180..182). Synthetic values only. */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees/autopay",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.fees.autopay;
const SETTINGS: AutopaySettings = {
  enabled: false,
  limit: "15000.00",
  max_attempts: 3,
  min_notice_hours: 24,
  notify_days_before_due: 2,
  payments_connected: false,
  plans: [],
  version: 0,
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/fees/autopay/settings"] = () => Response.json(SETTINGS);
  stub.routes["GET /bff/api/v1/fees/autopay/mandates"] = () => page([]);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

describe("Autopay before online payments are connected", () => {
  it("FR-DDA-365: the counter is told who connects them, not sent to a page that refuses", async () => {
    // Office staff and the office administrator: fee.collect, no payments or finance read.
    signedIn(["fee.collect"]);
    renderWithIntl(<AutopayScreen />);
    expect(await screen.findByText(en.notConnectedTitle)).toBeInTheDocument();
    expect(screen.getByText(en.notConnectedOwner, { exact: false })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: en.notConnectedLink })).toBeNull();
  });

  it("FR-DDA-365: who may open Online payments gets the link", async () => {
    signedIn(["fee.manage", "finance.read"]);
    renderWithIntl(<AutopayScreen />);
    expect(await screen.findByRole("link", { name: en.notConnectedLink })).toHaveAttribute(
      "href",
      "/settings/payments",
    );
  });
});
