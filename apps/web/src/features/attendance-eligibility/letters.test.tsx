import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl } from "@/test/render";
import { SECTION, STUDENT, me, structureRoutes } from "@/test/school-fixtures";
import { LettersScreen } from "./LettersScreen";
import {
  batchPrintHref,
  kindsFor,
  letterPrintHref,
  type AttendanceLetter,
  type AttendanceLetters,
  type LetterMessagesPreview,
} from "./data";

/**
 * Attendance-shortage parent letters (FT-07; FR-ATT-061..FR-ATT-080): the kinds offered per
 * status, the register with its print links, and the WhatsApp message with a preview for an
 * issue's letters delivered by WhatsApp. Synthetic data only.
 */

const push = vi.fn();
vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/attendance-eligibility/letters",
    useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const t = messages.en.attendanceEligibility.letters;
const YEAR = "0192f3a4-0000-7000-8000-0000000000y1";
const CLASS = "0192f3a4-0000-7000-8000-0000000000c9";
const LETTER = "0192f3a4-0000-7000-8000-0000000ft701";
const BATCH = "0192f3a4-0000-7000-8000-0000000ft702";
const READ = ["attendance_eligibility.read", "student.read_basic"];
let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
  Object.assign(stub.routes, structureRoutes());
});

afterEach(() => {
  uninstallBffStub();
});

function signIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
}

function letter(over: Partial<AttendanceLetter> = {}): AttendanceLetter {
  return {
    id: LETTER,
    batch_id: BATCH,
    academic_year_id: YEAR,
    student: {
      student_id: STUDENT,
      full_name: "Synthetica Anil Varma",
      admission_no: "SYN-21",
      roll_no: "21",
    },
    section: { id: SECTION, class_id: CLASS, academic_year_id: YEAR, label: "X-A" },
    board: "CBSE",
    kind: "below_threshold",
    kind_label: "Attendance below the board's threshold",
    delivery: "whatsapp",
    as_of: "2026-11-13",
    percent: 68.4,
    attended_days: 61,
    counted_days: 89,
    threshold_percent: 75,
    window_starts_on: "2026-06-01",
    cutoff_on: "2027-01-01",
    status: "at_risk",
    rule_version: 1,
    text_version: 1,
    issued_by_name: "Synthetic Principal Suresh",
    issued_at: "2026-11-13T05:00:00Z",
    ...over,
  };
}

function register(items: AttendanceLetter[]): AttendanceLetters {
  return {
    academic_year_id: YEAR,
    items,
    total: items.length,
    truncated: false,
    kinds: [],
    deliveries: [],
  };
}

const PREVIEW: LetterMessagesPreview = {
  preview_token: "al_" + "c".repeat(40),
  letters: 1,
  other_letters: 0,
  students: 1,
  recipients: 1,
  skipped_students: {},
  skipped_guardians: { no_optin: 1 },
  example_text:
    "Attendance update from Synthetic School: your child's attendance this year is 68.4% as of 13 Nov 2026.",
  estimated_cost_inr: "0.13",
  utility_rate_inr: "0.11",
  gst_percent: "18",
  blocked_reason: null,
};

describe("FR-ATT-062 helpers", () => {
  it("offer letters only for students close to or below the threshold", () => {
    expect(kindsFor("watch")).toEqual(["watch"]);
    expect(kindsFor("short")).toEqual(["below_threshold", "final_notice"]);
    expect(kindsFor("eligible")).toEqual([]);
    expect(kindsFor("no_data")).toEqual([]);
    expect(letterPrintHref(LETTER)).toBe(`/bff/api/v1/attendance-letters/${LETTER}/print`);
    expect(batchPrintHref(BATCH)).toBe(`/bff/api/v1/attendance-letter-batches/${BATCH}/print`);
  });
});

describe("FR-ATT-067 letter register", () => {
  it("lists letters with their figures and print links; readers cannot send", async () => {
    signIn(READ);
    stub.routes["GET /bff/api/v1/attendance-letters"] = () => Response.json(register([letter()]));
    renderWithIntl(<LettersScreen batchId={BATCH} />);
    const table = await screen.findByRole("table", { name: t.title });
    const row = within(table).getByText("Synthetica Anil Varma").closest("tr")!;
    expect(within(row).getByText(t.kind.below_threshold)).toBeInTheDocument();
    expect(within(row).getByText("68.4% (61 of 89 days)")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: /Print/ })).toHaveAttribute(
      "href",
      `/bff/api/v1/attendance-letters/${LETTER}/print`,
    );
    expect(screen.getByRole("link", { name: t.printBatch })).toHaveAttribute(
      "href",
      `/bff/api/v1/attendance-letter-batches/${BATCH}/print`,
    );
    expect(screen.queryByRole("button", { name: t.sendWhatsapp })).not.toBeInTheDocument();
  });

  it("says when no letter was issued", async () => {
    signIn(READ);
    stub.routes["GET /bff/api/v1/attendance-letters"] = () => Response.json(register([]));
    renderWithIntl(<LettersScreen batchId={null} />);
    expect(await screen.findByText(t.empty)).toBeInTheDocument();
  });
});

describe("FR-ATT-071..FR-ATT-075 WhatsApp message", () => {
  it("previews the message and sends it once with the preview token", async () => {
    signIn([...READ, "message.send"]);
    stub.routes["GET /bff/api/v1/attendance-letters"] = () => Response.json(register([letter()]));
    stub.routes[`POST /bff/api/v1/attendance-letter-batches/${BATCH}/whatsapp/preview`] = () =>
      Response.json(PREVIEW);
    stub.routes[`POST /bff/api/v1/attendance-letter-batches/${BATCH}/whatsapp`] = () =>
      Response.json(
        { students: 1, recipients: 1, queued: 1, skipped_students: {}, skipped_guardians: {} },
        { status: 202 },
      );
    renderWithIntl(<LettersScreen batchId={BATCH} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: t.sendWhatsapp }));
    expect(await screen.findByText(t.messages.exampleTitle)).toBeInTheDocument();
    expect(screen.getByText(/68\.4% as of 13 Nov 2026/)).toBeInTheDocument();
    expect(screen.getByText("1 parent has not agreed to attendance messages")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send 1 message" }));
    await waitFor(() =>
      expect(
        stub.callsTo(`POST /bff/api/v1/attendance-letter-batches/${BATCH}/whatsapp`),
      ).toHaveLength(1),
    );
    const [sent] = stub.callsTo(`POST /bff/api/v1/attendance-letter-batches/${BATCH}/whatsapp`);
    expect(JSON.parse(String(sent?.body))).toEqual({ preview_token: PREVIEW.preview_token });
    expect(sent?.headers.get("idempotency-key")).toBeTruthy();
  });

  it("offers no message for an issue of handed letters", async () => {
    signIn([...READ, "message.send"]);
    stub.routes["GET /bff/api/v1/attendance-letters"] = () =>
      Response.json(register([letter({ delivery: "handed" })]));
    renderWithIntl(<LettersScreen batchId={BATCH} />);
    expect(await screen.findByRole("link", { name: t.printBatch })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t.sendWhatsapp })).not.toBeInTheDocument();
  });
});
