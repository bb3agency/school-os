import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { SetupScreen } from "./SetupScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees/setup",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * FR-LIVE-009: "New version" makes "a draft copy you can change", and no screen could change a
 * draft: an accountant could only activate the copy as it was (first live month, wave P1).
 */
const en = messages.en.fees.setup;
const HEAD = "0192f3a4-0000-7000-8000-00000000f201";
const YEAR = "0192f3a4-0000-7000-8000-00000000f301";
const CLASS = "0192f3a4-0000-7000-8000-00000000f303";
const DRAFT = "0192f3a4-0000-7000-8000-00000000f398";

const draft = {
  id: DRAFT,
  academic_year_id: YEAR,
  class_id: CLASS,
  category_code: null,
  plan_version: 2,
  status: "draft",
  name: "Class IX 2026-27",
  late_fee_rule: { kind: "flat_per_instalment", amount: "100.00", grace_days: 10, cap: null },
  previous_plan_id: "0192f3a4-0000-7000-8000-00000000f397",
  lines: [
    {
      head_id: HEAD,
      head_code: "TUI",
      head_name: "Tuition fee",
      annual_amount: "24000.00",
      gst_exempt: true,
    },
  ],
  instalments: ["2026-06-30", "2026-12-15"].map((due_on, i) => ({
    instalment_no: i + 1,
    label: `Term ${i + 1}`,
    due_on,
    amounts: { [HEAD]: "12000.00" },
    total: "12000.00",
  })),
  annual_total: "24000.00",
  accounts: 0,
  version: 4,
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  const list = (data: unknown[]) => Response.json({ data, next_cursor: null });
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["fee.manage"]));
  // The head was taken out of use after the older version: the draft still charges it.
  stub.routes["GET /bff/api/v1/fees/heads"] = () =>
    Response.json([
      {
        id: HEAD,
        code: "TUI",
        name: "Tuition fee",
        kind: "tuition",
        gst_exempt: true,
        tax_tuition: true,
        active: false,
        sort_order: 1,
        version: 1,
      },
    ]);
  stub.routes["GET /bff/api/v1/fees/plans"] = () => Response.json([draft]);
  stub.routes["GET /bff/api/v1/academic-years"] = () =>
    list([
      {
        id: YEAR,
        label: "2026-27",
        starts_on: "2026-06-01",
        ends_on: "2027-04-30",
        is_current: true,
      },
    ]);
  stub.routes["GET /bff/api/v1/classes"] = () => list([{ id: CLASS, display_en: "Class IX" }]);
  stub.routes[`PATCH /bff/api/v1/fees/plans/${DRAFT}`] = () =>
    Response.json({ ...draft, version: 5 });
});

afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

it.each([
  ["per_day", "2026-06-30", true],
  ["flat_per_instalment", "2026-06-30", true],
  ["none", "2026-06-30", false],
  ["per_day", "2999-06-30", false],
] as const)(
  "FR-WALK-005: the preview says from when late fees count (%s, due %s)",
  async (kind, due, shown) => {
    const plan = {
      ...draft,
      status: "active",
      late_fee_rule: { ...draft.late_fee_rule, kind },
      instalments: draft.instalments.map((i) => ({ ...i, due_on: due })),
    };
    stub.routes["GET /bff/api/v1/fees/plans"] = () => Response.json([plan]);
    stub.routes[`POST /bff/api/v1/fees/plans/${DRAFT}/apply`] = () =>
      Response.json({
        dry_run: true,
        students: 30,
        accounts_created: 30,
        already_present: 0,
        charges_posted: 60,
        skipped: [],
      });
    renderWithIntl(<SetupScreen />);
    await userEvent.click(await screen.findByRole("button", { name: en.applyPreview }));
    await screen.findByText(/30 students in the class/);
    const note = kind === "none" ? null : screen.queryByText(en.applyLate[kind]);
    expect(note !== null).toBe(shown);
  },
);

it("FR-WALK-013: no two items of the fee menu have one name", () => {
  const labels = Object.values(messages.en.fees.nav);
  expect(new Set(labels).size).toBe(labels.length);
});

it("FR-LIVE-009: a draft plan is changed before it is activated", { timeout: 20_000 }, async () => {
  const user = userEvent.setup();
  renderWithIntl(<SetupScreen />);
  // The late fee shows on the plan, not only in the editor.
  expect(
    await screen.findByText(/Late fee: ₹100\.00 for each overdue instalment/),
  ).toHaveTextContent("after 10 grace days");
  await user.click(screen.getByRole("button", { name: new RegExp(en.editDraft) }));
  const second = await screen.findByRole("textbox", { name: "Tuition fee, instalment 2" });
  expect(second).toHaveValue("12000.00");
  expect(screen.getByLabelText(en.class)).toBeDisabled();
  await user.clear(second);
  await user.type(second, "13000");
  await user.click(screen.getByRole("button", { name: en.saveDraft }));
  const route = `PATCH /bff/api/v1/fees/plans/${DRAFT}`;
  await waitFor(() => expect(stub.callsTo(route)).toHaveLength(1));
  const [call] = stub.callsTo(route);
  expect(call?.headers.get("if-match")).toBe('W/"4"');
  expect(JSON.parse(call?.body ?? "{}")).toEqual({
    name: "Class IX 2026-27",
    lines: [{ head_id: HEAD, annual_amount: "25000.00" }],
    instalments: [
      {
        instalment_no: 1,
        label: "Term 1",
        due_on: "2026-06-30",
        amounts: { [HEAD]: "12000.00" },
      },
      {
        instalment_no: 2,
        label: "Term 2",
        due_on: "2026-12-15",
        amounts: { [HEAD]: "13000.00" },
      },
    ],
    late_fee_rule: {
      kind: "flat_per_instalment",
      amount: "100.00",
      grace_days: 10,
      cap: null,
    },
  });
  expect(stub.callsTo("POST /bff/api/v1/fees/plans")).toHaveLength(0);
});
