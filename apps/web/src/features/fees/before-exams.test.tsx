import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import type { Settings as MessagingSettings } from "@/features/messaging/data";
import { BeforeExamsScreen } from "./BeforeExamsScreen";
import type { ExamChoices, ExamDues, ExamWavePreview } from "./before-exams";

/**
 * "Fees before exams" (FR-FEE-143..159; D89): finance.read sees fees due per section before the
 * chosen exam with the "information only" note, prints the accountant's list and the count
 * summary, and a message.send holder previews and sends the polite reminder wave (counts only,
 * the wording parents read, one Idempotency-Key). Synthetic data only.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/fees/before-exams",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.fees.beforeExams;
const wave = messages.en.messaging.examWave;
const EXAM = "exam:0192f3a4-0000-7000-8000-00000000b001";
const BOARD = "calendar:bseap_ssc_2027_exam_fee";

const CHOICES: ExamChoices = {
  as_of: "2026-11-15",
  items: [
    {
      key: EXAM,
      kind: "exam",
      label: "Synthetic term 2 exam",
      starts_on: "2026-12-05",
      ends_on: null,
      confirmed: true,
      classes: [],
      past: false,
    },
    {
      key: BOARD,
      kind: "calendar",
      label: "Synthetic SSC exam fee window",
      starts_on: "2026-12-10",
      ends_on: "2026-12-20",
      confirmed: false,
      classes: ["X"],
      past: false,
    },
  ],
};

function dues(exam = CHOICES.items[0]!): ExamDues {
  return {
    exam,
    as_of: "2026-11-15",
    bands: [
      { from_days: 0, to_days: 30 },
      { from_days: 31, to_days: 90 },
      { from_days: 91, to_days: null },
    ],
    sections: [
      {
        section_id: "0192f3a4-0000-7000-8000-00000000c901",
        class_id: "0192f3a4-0000-7000-8000-00000000c900",
        class_section: "Class IX A",
        students: 40,
        students_with_dues: 7,
        families_with_dues: 6,
        band_students: [5, 2, 0],
        bands: ["17500.00", "7000.00", "0.00"],
        overdue: "24500.00",
        due_before_exam_students: 40,
        due_before_exam: "140000.00",
        earlier_years_students: 1,
        earlier_years: "2500.00",
      },
    ],
    students: 40,
    students_with_dues: 7,
    families_with_dues: 6,
    band_students: [5, 2, 0],
    bands_total: ["17500.00", "7000.00", "0.00"],
    overdue_total: "24500.00",
    due_before_exam_students: 40,
    due_before_exam_total: "140000.00",
    earlier_years_students: 1,
    earlier_years_total: "2500.00",
    min_reminder_amount: "0.00",
  };
}

function preview(): ExamWavePreview {
  return {
    preview_token: "ew_" + "a".repeat(40),
    exam_key: EXAM,
    exam_label: "Synthetic term 2 exam",
    students_with_dues: 7,
    families_with_dues: 6,
    families: 4,
    students: 5,
    guardians: 4,
    recipients: 5,
    skipped_students: { family_already_reminded: 1, below_minimum: 1 },
    skipped_guardians: { no_optin: 2 },
    earlier: { families: 1, messages: 1, last_queued_at: "2026-11-10T05:00:00Z" },
    estimated_cost_inr: "0.68",
    utility_rate_inr: "0.115",
    gst_percent: "18",
    blocked_reason: null,
  };
}

function settings(): MessagingSettings {
  return {
    notices_enabled: true,
    absence_alerts_enabled: true,
    fee_reminders_enabled: false,
    fee_receipts_enabled: false,
    contact_changes_enabled: false,
    absence_replies_enabled: false,
    absence_replies_template_ready: false,
    late_alerts_enabled: false,
    absence_alert_time: "11:00:00",
    quiet_start: "21:00:00",
    quiet_end: "07:00:00",
    daily_cap: null,
    default_daily_cap: 225,
    office_phone: null,
    no_message_dates: [],
    utility_rate_inr: "0.115",
    gst_percent: "18",
    version: 1,
  };
}

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  stub.routes["GET /bff/api/v1/fees/before-exams/exams"] = () => Response.json(CHOICES);
  stub.routes["GET /bff/api/v1/fees/before-exams"] = (request) => {
    const key = new URL(request.url).searchParams.get("exam");
    const exam = CHOICES.items.find((x) => x.key === key) ?? CHOICES.items[0]!;
    return Response.json(dues(exam));
  };
  stub.routes["GET /bff/api/v1/messaging/settings"] = () => Response.json(settings());
  stub.routes["POST /bff/api/v1/fees/before-exams/reminders/preview"] = () =>
    Response.json(preview());
  stub.routes["POST /bff/api/v1/fees/before-exams/reminders"] = () =>
    Response.json(
      {
        families: 4,
        students: 5,
        recipients: 5,
        queued: 5,
        skipped_students: {},
        skipped_guardians: {},
      },
      { status: 202 },
    );
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () =>
    Response.json(me(permissions, { roles: ["principal"] }));
}

describe("Fees before exams (FR-FEE-143..151)", () => {
  it("shows fees due per section before the soonest exam, information only", async () => {
    signedIn(["finance.read"]);
    renderWithIntl(<BeforeExamsScreen />);
    expect(await screen.findAllByText("Class IX A")).not.toHaveLength(0);
    expect(screen.getByText(en.infoTitle)).toBeInTheDocument();
    expect(screen.getByText(en.infoBody)).toBeInTheDocument();
    expect(screen.getAllByText("₹24,500.00").length).toBeGreaterThan(0);
    expect(screen.getAllByText("₹1,40,000.00").length).toBeGreaterThan(0);
    expect(screen.getByText("Earlier years, apart: ₹2,500.00")).toBeInTheDocument();
    const select = screen.getByLabelText(en.exam);
    expect(select).toHaveValue(EXAM);
    // Prints open the API pages through the BFF with the exam key.
    const list = screen.getByRole("link", { name: new RegExp(en.printList) });
    expect(list).toHaveAttribute(
      "href",
      `/bff/api/v1/fees/before-exams/print?exam=${encodeURIComponent(EXAM)}`,
    );
    expect(screen.getByRole("link", { name: new RegExp(en.printSummary) })).toHaveAttribute(
      "href",
      `/bff/api/v1/fees/before-exams/summary/print?exam=${encodeURIComponent(EXAM)}`,
    );
    // No message.send: no wave button.
    expect(screen.queryByRole("button", { name: en.sendWave })).toBeNull();
  });

  it("marks a calendar date nobody confirmed as expected", async () => {
    signedIn(["finance.read"]);
    renderWithIntl(<BeforeExamsScreen />);
    const select = await screen.findByLabelText(en.exam);
    await userEvent.selectOptions(select, BOARD);
    expect(await screen.findByText(en.expectedHint)).toBeInTheDocument();
    await waitFor(() =>
      expect(
        stub
          .callsTo("GET /bff/api/v1/fees/before-exams")
          .some((c) => c.url.search.includes("calendar")),
      ).toBe(true),
    );
  });

  it("explains who can see it, without calling the API", async () => {
    signedIn(["message.send"]);
    renderWithIntl(<BeforeExamsScreen />);
    expect(await screen.findByText(messages.en.fees.noAccessTitle)).toBeInTheDocument();
    expect(stub.callsTo("GET /bff/api/v1/fees/before-exams/exams")).toHaveLength(0);
  });

  it("says fees are off (404 module_hidden)", async () => {
    signedIn(["finance.read"]);
    stub.routes["GET /bff/api/v1/fees/before-exams/exams"] = () => problem(404, "module_hidden");
    renderWithIntl(<BeforeExamsScreen />);
    expect(await screen.findByText(messages.en.fees.off.title)).toBeInTheDocument();
  });

  it("says when there is no exam to choose", async () => {
    signedIn(["finance.read"]);
    stub.routes["GET /bff/api/v1/fees/before-exams/exams"] = () =>
      Response.json({ as_of: "2026-11-15", items: [] });
    renderWithIntl(<BeforeExamsScreen />);
    expect(await screen.findByText(en.noExamsTitle)).toBeInTheDocument();
  });
});

describe("Reminder wave before the exam (FR-FEE-152..157)", () => {
  it("previews counts and the wording, then sends once with an Idempotency-Key", async () => {
    signedIn(["finance.read", "message.send"]);
    renderWithIntl(<BeforeExamsScreen />);
    const open = await screen.findByRole("button", { name: en.sendWave });
    await userEvent.click(open);
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(wave.wording)).toBeInTheDocument();
    expect(within(dialog).getByText(wave.studentReasons.family_already_reminded)).toBeVisible();
    expect(within(dialog).getByText(wave.earlierTitle)).toBeInTheDocument();
    expect(
      JSON.parse(
        stub.callsTo("POST /bff/api/v1/fees/before-exams/reminders/preview")[0]?.body ?? "{}",
      ),
    ).toEqual({ exam: EXAM });
    await userEvent.click(within(dialog).getByRole("button", { name: "Send 5 reminders" }));
    expect(await within(dialog).findByText(/5 reminders are queued/)).toBeInTheDocument();
    const sent = stub.callsTo("POST /bff/api/v1/fees/before-exams/reminders");
    expect(sent).toHaveLength(1);
    expect(JSON.parse(sent[0]?.body ?? "{}")).toEqual({
      exam: EXAM,
      preview_token: preview().preview_token,
    });
    expect(sent[0]?.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("cannot send when WhatsApp is blocked", async () => {
    signedIn(["finance.read", "message.send"]);
    stub.routes["POST /bff/api/v1/fees/before-exams/reminders/preview"] = () =>
      Response.json({ ...preview(), blocked_reason: "template_not_approved" });
    renderWithIntl(<BeforeExamsScreen />);
    await userEvent.click(await screen.findByRole("button", { name: en.sendWave }));
    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByText(messages.en.messaging.send.blockedTitle),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Send 5 reminders" })).toBeDisabled();
  });
});
