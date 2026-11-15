import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import {
  checkDraft,
  draftOf,
  endable,
  requestable,
  type SiblingRule,
  type SiblingSuggestion,
  type SiblingSuggestions,
} from "./siblings";
import { SiblingsScreen } from "./SiblingsScreen";

/**
 * Sibling concessions (FR-FEE-226..245). Synthetic families only. The rule suggests; each
 * suggestion is a pending request approved by another person in Fee approvals.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees/siblings",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.fees.siblings;
const YEAR = "0192f3a4-0000-7000-8000-00000000d001";
const TUI = "0192f3a4-0000-7000-8000-00000000h001";
const ACC_A = "0192f3a4-0000-7000-8000-00000000a001";
const ACC_B = "0192f3a4-0000-7000-8000-00000000a002";

const RULE: SiblingRule = {
  configured: true,
  enabled: true,
  order_by: "date_of_birth",
  head_ids: [TUI],
  tiers: [{ from_position: 2, basis: "percent", value: "10.00" }],
  cap: null,
  version: 3,
  updated_at: "2026-11-16T05:00:00Z",
  updated_by_name: "Synthetic Accountant",
  examples: [
    {
      key: "percent_tiers",
      label: "2nd child 10% and 3rd child onwards 15% of tuition, by date of birth",
      order_by: "date_of_birth",
      head_ids: [TUI],
      tiers: [
        { from_position: 2, basis: "percent", value: "10.00" },
        { from_position: 3, basis: "percent", value: "15.00" },
      ],
      cap: null,
    },
  ],
};

function suggestion(
  account: string,
  name: string,
  status: SiblingSuggestion["status"],
): SiblingSuggestion {
  return {
    student_id: account.replace("a00", "b00"),
    display_name: name,
    admission_no: "F/SYN001",
    class_section: "IX A",
    account_id: account,
    position: 2,
    family_size: 2,
    status,
    basis: "percent",
    value: "10.00",
    estimated_amount: "600.00",
    targets: [],
    skipped_lines: 0,
    concession_id: null,
  };
}

const SUGGESTIONS: SiblingSuggestions = {
  academic_year_id: YEAR,
  as_of: "2026-11-16",
  rule_enabled: true,
  rule_version: 3,
  families: 2,
  suggested: 1,
  suggestions: [
    suggestion(ACC_A, "Synthetica Kavya", "suggested"),
    suggestion(ACC_B, "Synthetica Arjun", "requested"),
  ],
  ends: [],
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/fees/sibling-rule"] = () => Response.json(RULE);
  stub.routes["GET /bff/api/v1/fees/sibling-concessions"] = () => Response.json(SUGGESTIONS);
  stub.routes["GET /bff/api/v1/fees/heads"] = () =>
    Response.json([
      {
        id: TUI,
        code: "TUI",
        name: "Tuition fee",
        kind: "tuition",
        gst_exempt: true,
        active: true,
        sort_order: 1,
        tax_tuition: true,
        version: 1,
      },
    ]);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(permissions, { roles: ["office_admin"] }));
}

describe("rule form helpers (FR-FEE-226)", () => {
  it("checks heads, values, percentages and repeated steps", () => {
    const draft = draftOf(null);
    expect(checkDraft(draft).errors).toMatchObject({
      heads: "headsMissing",
      tier0: "valueInvalid",
    });
    const ok = checkDraft({
      ...draft,
      headIds: [TUI],
      tiers: [
        { fromPosition: 2, basis: "percent", value: "10" },
        { fromPosition: 3, basis: "amount", value: "2000.50" },
      ],
      cap: "5000",
    });
    expect(ok.body).toEqual({
      enabled: false,
      order_by: "date_of_birth",
      head_ids: [TUI],
      tiers: [
        { from_position: 2, basis: "percent", value: "10" },
        { from_position: 3, basis: "amount", value: "2000.50" },
      ],
      cap: "5000",
    });
    expect(
      checkDraft({
        ...draft,
        headIds: [TUI],
        tiers: [
          { fromPosition: 2, basis: "percent", value: "120" },
          { fromPosition: 2, basis: "amount", value: "10" },
        ],
      }).errors,
    ).toEqual({ tier0: "percentAbove", tier1: "positionRepeated" });
  });

  it("only suggested rows can be requested or ended", () => {
    expect(requestable(SUGGESTIONS.suggestions)).toEqual([ACC_A]);
    expect(endable([])).toEqual([]);
  });
});

describe("SiblingsScreen (FR-FEE-228..235)", () => {
  it("is for fee staff only (no API call otherwise)", async () => {
    signedIn(["student.read_basic"]);
    renderWithIntl(<SiblingsScreen />);
    expect(await screen.findByText(messages.en.fees.noAccessTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/fees/sibling-concessions")).toHaveLength(0);
  });

  it("asks for the chosen concessions in one request", { timeout: 20_000 }, async () => {
    signedIn(["fee.concession.request"]);
    const key = "POST /bff/api/v1/fees/sibling-concessions/requests";
    stub.routes[key] = () => Response.json({ requested: [], skipped: [] }, { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<SiblingsScreen />);
    expect(await screen.findByText("Synthetica Kavya")).toBeInTheDocument();
    expect(screen.getByText("1 student qualifies under your rule")).toBeInTheDocument();
    // A row already waiting for approval cannot be chosen again.
    expect(screen.queryByRole("checkbox", { name: "Choose Synthetica Arjun" })).toBeNull();
    await user.click(screen.getByRole("checkbox", { name: "Choose Synthetica Kavya" }));
    await user.click(screen.getByRole("button", { name: "Ask for 1 concession" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Ask for 1 concession" }));
    await waitFor(() => expect(stub.callsTo(key)).toHaveLength(1));
    expect(JSON.parse(stub.callsTo(key)[0]?.body ?? "null")).toEqual({
      academic_year_id: YEAR,
      account_ids: [ACC_A],
      reason: null,
    });
    expect(stub.callsTo(key)[0]?.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("lets the accountant save the rule with If-Match", { timeout: 20_000 }, async () => {
    signedIn(["fee.manage", "finance.read"]);
    stub.routes["GET /bff/api/v1/fees/reports/sibling-concessions"] = () =>
      Response.json({
        academic_year_id: YEAR,
        academic_year_label: "2026-27",
        rows: [],
        total_approved: "0.00",
        total_reversed: "0.00",
        total_net_cost: "0.00",
        by_hand_approved: 0,
        by_hand_amount: "0.00",
      });
    const key = "PUT /bff/api/v1/fees/sibling-rule";
    stub.routes[key] = () => Response.json({ ...RULE, version: 4 });
    const user = userEvent.setup();
    renderWithIntl(<SiblingsScreen />);
    await user.click(await screen.findByRole("tab", { name: en.tabRule }));
    await user.click(await screen.findByRole("button", { name: en.useExample }));
    await user.click(screen.getByRole("button", { name: en.saveRule }));
    await waitFor(() => expect(stub.callsTo(key)).toHaveLength(1));
    expect(stub.callsTo(key)[0]?.headers.get("If-Match")).toBe('W/"3"');
    expect(JSON.parse(stub.callsTo(key)[0]?.body ?? "null")).toMatchObject({
      enabled: true,
      head_ids: [TUI],
      tiers: [
        { from_position: 2, basis: "percent", value: "10.00" },
        { from_position: 3, basis: "percent", value: "15.00" },
      ],
    });
  });
});
