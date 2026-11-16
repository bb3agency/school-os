import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { FollowupPanel } from "./FollowupPanel";
import { followupBody, istDay, type FollowupLog, type Promises } from "./followups";
import { PromisesScreen } from "./PromisesScreen";

/**
 * Fee follow-up log (FM-09; ADR-0073; FR-FEE-246..265). Synthetic accounts and notes only.
 * Coded entries, a promise to pay, a pause of fee reminders; corrections are new entries.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees/promises",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.fees.followups;
const ACC = "0192f3a4-0000-7000-8000-00000000f001";
const STUDENT = "0192f3a4-0000-7000-8000-00000000f002";
const ENTRY = "0192f3a4-0000-7000-8000-00000000f003";
const LOG_PATH = `/bff/api/v1/fees/accounts/${ACC}/followups`;

const PROMISE: NonNullable<FollowupLog["state"]["promise"]> = {
  entry_id: ENTRY,
  promised_on: "2026-11-16",
  promised_by: "2026-11-30",
  amount: "2000.00",
  paid_since: "0.00",
  status: "due",
};

const LOG: FollowupLog = {
  account_id: ACC,
  student_id: STUDENT,
  state: {
    as_of: "2026-11-16",
    paused: { until: "2026-11-30", reason: "promise_agreed", entry_id: ENTRY },
    promise: PROMISE,
    last_contact_on: "2026-11-16",
  },
  entries: [
    {
      id: ENTRY,
      account_id: ACC,
      entry_on: "2026-11-16",
      action: "spoke_to_guardian",
      outcome: "promised_to_pay",
      promised_by: "2026-11-30",
      promised_amount: "2000.00",
      pause_until: "2026-11-30",
      pause_reason: "promise_agreed",
      pause_lifted: false,
      corrects_id: null,
      corrected: false,
      has_note: true,
      note: "Synthetic note: will pay after salary",
      recorded_by_name: "Synthetic Accountant",
      created_at: "2026-11-16T05:00:00Z",
    },
  ],
  total: 1,
  can_record: true,
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes[`GET ${LOG_PATH}`] = () => Response.json(LOG);
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(permissions, { roles: ["accountant"] }));
}

describe("followupBody (FR-FEE-246, FR-FEE-247)", () => {
  it("keeps codes and drops empty fields, a promise only with its outcome", () => {
    expect(
      followupBody({
        action: "call_made",
        outcome: "",
        promised_by: "2026-12-01",
        pause_until: "",
        pause_reason: "",
        note: "  ",
      }),
    ).toEqual({ action: "call_made", lift_pause: false });
    expect(
      followupBody({
        action: "spoke_to_guardian",
        outcome: "promised_to_pay",
        promised_by: "2026-12-01",
        promised_amount: "1500",
        pause_until: "2026-12-01",
        pause_reason: "promise_agreed",
        note: " Synthetic note ",
      }),
    ).toEqual({
      action: "spoke_to_guardian",
      lift_pause: false,
      outcome: "promised_to_pay",
      promised_by: "2026-12-01",
      promised_amount: "1500",
      pause_until: "2026-12-01",
      pause_reason: "promise_agreed",
      note: "Synthetic note",
    });
    expect(followupBody({ action: "record_only", lift_pause: true, pause_until: "x" })).toEqual({
      action: "record_only",
      lift_pause: true,
    });
  });

  it("uses India's day", () => {
    expect(istDay(0, new Date("2026-11-16T20:00:00Z"))).toBe("2026-11-17");
  });
});

describe("FollowupPanel (FR-FEE-250, FR-FEE-264)", () => {
  it("shows the pause, the promise, the note and the limits", async () => {
    signedIn(["finance.read", "fee.followup.record"]);
    renderWithIntl(<FollowupPanel accountId={ACC} />);
    expect(await screen.findByText("Synthetic note: will pay after salary")).toBeInTheDocument();
    expect(screen.getByText(en.limitsTitle)).toBeInTheDocument();
    expect(screen.getByText(en.promiseStatus.due)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: en.lift })).toBeInTheDocument();
  });

  it("logs an entry with an Idempotency-Key", { timeout: 20_000 }, async () => {
    signedIn(["finance.read", "fee.followup.record"]);
    const key = `POST ${LOG_PATH}`;
    stub.routes[key] = () => Response.json(LOG.entries[0], { status: 201 });
    const user = userEvent.setup();
    renderWithIntl(<FollowupPanel accountId={ACC} />);
    await user.click(await screen.findByRole("button", { name: en.log }));
    const dialog = await screen.findByRole("dialog");
    await user.selectOptions(within(dialog).getByLabelText(en.action), "call_no_answer");
    await user.click(within(dialog).getByRole("button", { name: en.save }));
    await waitFor(() => expect(stub.callsTo(key)).toHaveLength(1));
    const body = JSON.parse(stub.callsTo(key)[0]?.body ?? "null") as Record<string, unknown>;
    expect(body).toMatchObject({ action: "call_no_answer" });
    expect(body).not.toHaveProperty("promised_by");
    expect(stub.callsTo(key)[0]?.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("finance.read alone sees the codes, not the note, and cannot log", async () => {
    signedIn(["finance.read"]);
    stub.routes[`GET ${LOG_PATH}`] = () =>
      Response.json({
        ...LOG,
        can_record: false,
        entries: LOG.entries.map((e) => ({ ...e, note: null })),
      });
    renderWithIntl(<FollowupPanel accountId={ACC} />);
    expect(await screen.findByText(en.noteHidden)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en.log })).toBeNull();
  });
});

describe("PromisesScreen (FR-FEE-255, FR-FEE-265)", () => {
  const PROMISES: Promises = {
    as_of: "2026-11-16",
    status: "open",
    rows: [
      {
        account_id: ACC,
        student_id: STUDENT,
        display_name: "Synthetica Promise",
        admission_no: "F/SYN009",
        class_section: "IX A",
        academic_year_label: "2026-27",
        earlier_year: false,
        promise: PROMISE,
        overdue: "3500.00",
        paused_until: "2026-11-30",
        last_contact_on: "2026-11-16",
      },
    ],
    due: 1,
    due_soon: 0,
    due_soon_days: 7,
    broken: 0,
    kept: 2,
  };

  it("lists promises with counts", async () => {
    signedIn(["finance.read"]);
    stub.routes["GET /bff/api/v1/fees/followups/promises"] = () => Response.json(PROMISES);
    renderWithIntl(<PromisesScreen />);
    expect(await screen.findByText("Synthetica Promise")).toBeInTheDocument();
    const counts = screen.getByLabelText(messages.en.fees.promises.countsLabel);
    expect(within(counts).getByText(messages.en.fees.promises.kept)).toBeInTheDocument();
  });

  it("is for finance readers only", async () => {
    signedIn(["fee.collect"]);
    renderWithIntl(<PromisesScreen />);
    expect(await screen.findByText(messages.en.fees.noAccessTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/fees/followups/promises")).toHaveLength(0);
  });
});
