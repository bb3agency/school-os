import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStoragePostForTesting } from "@/features/imports/upload";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl, testQueryClient } from "@/test/render";
import { me } from "@/test/school-fixtures";
import {
  RC_PERM,
  changedRemarks,
  resultPercent,
  setBatchPollDelayForTesting,
  weightProblem,
  weightsFor,
  type AssessmentScheme,
  type Batch,
  type Readiness,
  type Remarks,
  type SectionResults,
} from "./data";
import { ReportCardsScreen, gradeCounts } from "./ReportCardsScreen";
import { SchemesScreen } from "./SchemesScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/report-cards",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

// Synthetic fixtures only (invented names).
const id = (suffix: string) => `0192f3a4-0000-7000-8000-${suffix.padStart(12, "0")}`;
const STAMP = {
  version: 1,
  created_at: "2026-06-01T04:30:00Z",
  updated_at: "2026-06-01T04:30:00Z",
};
const YEAR = {
  id: id("y1"),
  label: "2026-27",
  starts_on: "2026-06-01",
  ends_on: "2027-03-31",
  is_current: true,
  archived_at: null,
  ...STAMP,
};
const CLASS_IX = {
  id: id("c9"),
  code: "IX",
  display_en: "Class IX",
  display_te: "9వ తరగతి",
  sort_order: 120,
  archived_at: null,
  ...STAMP,
};
const SECTION = {
  id: id("s9"),
  academic_year_id: YEAR.id,
  class_id: CLASS_IX.id,
  name: "A",
  class_teacher_membership_id: null,
  archived_at: null,
  ...STAMP,
};
const SEC = { id: SECTION.id, class_id: CLASS_IX.id, academic_year_id: YEAR.id, label: "IX-A" };
const ASHA = {
  student_id: id("1"),
  full_name: "Asha Synthetic",
  admission_no: "SYN-1",
  roll_no: "1",
};
const BALA = {
  student_id: id("2"),
  full_name: "Bala Synthetic",
  admission_no: "SYN-2",
  roll_no: "2",
};
const MAT = id("m1");
const EXAM = id("e1");

const RESULTS: SectionResults = {
  section: SEC,
  scheme_key: "bseap-cce",
  scheme_name: "AP State Board CCE (FA and SA)",
  period: "T1",
  periods: [
    { key: "T1", name: "Term 1" },
    { key: "T2", name: "Term 2" },
    { key: "annual", name: "Annual" },
  ],
  subjects: [{ id: MAT, code: "MAT", name: "Mathematics" }],
  exams: [
    {
      exam_id: EXAM,
      name: "Synthetic FA1",
      exam_type: "FA1",
      term: "T1",
      component: "formative",
      held_on: "2026-07-01",
      locked: false,
    },
  ],
  students: [
    {
      student: ASHA,
      results: [{ subject_id: MAT, percent: "76.00", grade: "B1", components: [] }],
      overall_percent: "76.00",
      overall_grade: "B1",
    },
    { student: BALA, results: [], overall_percent: null, overall_grade: null },
  ],
  unlinked_papers: 0,
};
const REMARKS: Remarks = {
  section: SEC,
  period: "T1",
  max_chars: 300,
  students: [
    { student: ASHA, remark: "Works steadily.", version: 1 },
    { student: BALA, remark: null, version: 0 },
  ],
  drafting: "off",
};
const READY: Readiness = {
  section: SEC,
  period: "T1",
  scheme_key: "bseap-cce",
  students: 2,
  remarks_written: 1,
  exams: [{ exam_id: EXAM, name: "Synthetic FA1", exam_type: "FA1", locked: false, papers: 2 }],
  missing_exam_types: ["FA2", "SA1"],
  unlocked_exam_ids: [EXAM],
  ready: false,
  batch_id: null,
};
const BATCH: Batch = {
  id: id("b1"),
  academic_year_id: YEAR.id,
  section: SEC,
  period: "T1",
  period_name: "Term 1",
  scheme_key: "bseap-cce",
  scheme_version: 1,
  status: "pending_approval",
  generation: 1,
  print_rank: false,
  generated_at: "2026-10-01T05:00:00Z",
  approved_at: null,
  cards: 1,
  pdfs_ready: 0,
  outdated: false,
  version: 1,
  items: [
    {
      id: id("k1"),
      student: ASHA,
      generation: 1,
      pdf_status: "none",
      pdf_generation: null,
      has_pdf: false,
      version: 1,
    },
  ],
};

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function school(permissions: string[], readiness: Readiness = READY) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
  stub.routes["GET /bff/api/v1/academic-years"] = () => page([YEAR]);
  stub.routes["GET /bff/api/v1/classes"] = () => page([CLASS_IX]);
  stub.routes["GET /bff/api/v1/sections"] = () => page([SECTION]);
  stub.routes[`GET /bff/api/v1/sections/${SECTION.id}/results`] = () => Response.json(RESULTS);
  stub.routes[`GET /bff/api/v1/sections/${SECTION.id}/report-card-remarks`] = () =>
    Response.json(REMARKS);
  stub.routes[`GET /bff/api/v1/sections/${SECTION.id}/report-cards/readiness`] = () =>
    Response.json(readiness);
  stub.routes[`GET /bff/api/v1/report-card-batches/${BATCH.id}`] = () => Response.json(BATCH);
}

async function pickSection() {
  const user = userEvent.setup();
  const picker = await screen.findByRole("combobox", { name: "Section" });
  await waitFor(() => expect(picker).not.toBeDisabled());
  await user.selectOptions(picker, SECTION.id);
  return user;
}

const SCHEME = {
  key: "bseap-cce",
  components: [
    { key: "formative", name: "FA", weight: 20, min_weight: 20, max_weight: 50 },
    { key: "summative", name: "SA", weight: 80, min_weight: 50, max_weight: 80 },
  ],
} as unknown as AssessmentScheme;

describe("report card helpers (FR-MRK-043, FR-RC-008)", () => {
  it("rounds the API's two-decimal percentages half up like the card (FR-RC-006, FR-MRK-005)", () => {
    // Number("72.35").toFixed(1) is "72.3" (binary float); the card PDF prints 72.4.
    expect(resultPercent("72.35")).toBe("72.4%");
    expect(resultPercent("72.25")).toBe("72.3%");
    expect(resultPercent("76.00")).toBe("76.0%");
    expect(resultPercent("100.00")).toBe("100.0%");
    expect(resultPercent("0.05")).toBe("0.1%");
    expect(resultPercent(null)).toBe("—");
  });

  it("checks weights like the API", () => {
    expect(weightsFor(SCHEME, {})).toEqual({ formative: 20, summative: 80 });
    expect(weightProblem(SCHEME, { formative: 30, summative: 70 })).toBeNull();
    expect(weightProblem(SCHEME, { formative: 10, summative: 90 })).toBe("bounds");
    expect(weightProblem(SCHEME, { formative: 30, summative: 80 })).toBe("total");
  });

  it("sends only changed remarks, with their versions; empty clears", () => {
    expect(
      changedRemarks(REMARKS, {
        [ASHA.student_id]: "Works steadily.",
        [BALA.student_id]: " Needs practice. ",
      }),
    ).toEqual([{ student_id: BALA.student_id, remark: "Needs practice.", expected_version: 0 }]);
    expect(changedRemarks(REMARKS, { [ASHA.student_id]: "" })).toEqual([
      { student_id: ASHA.student_id, remark: null, expected_version: 1 },
    ]);
  });
});

describe("report cards screen (FR-RC-008..FR-RC-022)", () => {
  it("without a report-card permission it explains and loads nothing", async () => {
    school([]);
    renderWithIntl(<ReportCardsScreen />);
    expect(await screen.findByText("Report cards are not part of your role")).toBeInTheDocument();
    expect(stub.callsTo(`GET /bff/api/v1/sections/${SECTION.id}/results`)).toHaveLength(0);
  });

  it("FR-UX-SEL-001: a class teacher's only section is chosen by itself", async () => {
    school(["report_card.read", "report_card.remark", "marks.read"]);
    renderWithIntl(<ReportCardsScreen />);
    await waitFor(() =>
      expect(screen.getByRole("combobox", { name: "Section" })).toHaveValue(SECTION.id),
    );
    expect(await screen.findAllByText("76.0%")).toHaveLength(2);
  });

  it("FR-UX-SEL-001: with two sections nothing is chosen", async () => {
    school(["report_card.read", "marks.read"]);
    stub.routes["GET /bff/api/v1/sections"] = () =>
      page([SECTION, { ...SECTION, id: "0192f3a4-0000-7000-8000-00000000e0b2", name: "B" }]);
    renderWithIntl(<ReportCardsScreen />);
    const picker = await screen.findByRole("combobox", { name: "Section" });
    await waitFor(() => expect(within(picker).getAllByRole("option")).toHaveLength(3));
    expect(picker).toHaveValue("");
    expect(stub.callsTo(`GET /bff/api/v1/sections/${SECTION.id}/results`)).toHaveLength(0);
  });

  it("shows derived results and warns about unlocked exams", async () => {
    school(["report_card.read", "marks.read"]);
    renderWithIntl(<ReportCardsScreen />);
    await pickSection();
    expect(await screen.findAllByText("76.0%")).toHaveLength(2);
    expect(screen.getByText("1 exam is not locked yet")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Term" })).toBeInTheDocument();
  });

  it("the class teacher types remarks and saves only the changed ones", async () => {
    school(["report_card.read", "report_card.remark", "marks.read"]);
    stub.routes[`PUT /bff/api/v1/sections/${SECTION.id}/report-card-remarks`] = () =>
      Response.json({ saved: 1, removed: 0, unchanged: 0 });
    renderWithIntl(<ReportCardsScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Remarks" }));
    const box = await screen.findByRole("textbox", { name: "Remark for Bala Synthetic" });
    await user.type(box, "Needs practice in algebra.");
    await user.click(screen.getByRole("button", { name: "Save 1 remark" }));
    expect(await screen.findByText("Remarks saved")).toBeInTheDocument();
    const [call] = stub.callsTo(`PUT /bff/api/v1/sections/${SECTION.id}/report-card-remarks`);
    expect(JSON.parse(String(call?.body))).toEqual({
      period: "T1",
      entries: [
        { student_id: BALA.student_id, remark: "Needs practice in algebra.", expected_version: 0 },
      ],
    });
  });

  it("hides Draft remarks while the school's setting is off (ADR-0065)", async () => {
    school(["report_card.read", "report_card.remark", "marks.read"]);
    renderWithIntl(<ReportCardsScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Remarks" }));
    await screen.findByRole("textbox", { name: "Remark for Bala Synthetic" });
    expect(screen.queryByRole("button", { name: "Draft remarks" })).not.toBeInTheDocument();
  });

  it("drafts are suggestions: the teacher uses one and the save records it (FR-RC-038..040)", async () => {
    school(["report_card.read", "report_card.remark", "marks.read"]);
    stub.routes[`GET /bff/api/v1/sections/${SECTION.id}/report-card-remarks`] = () =>
      Response.json({ ...REMARKS, drafting: "ai" });
    stub.routes[`POST /bff/api/v1/sections/${SECTION.id}/report-card-remarks/drafts`] = () =>
      Response.json({
        section_id: SECTION.id,
        period: "T1",
        drafting: "ai",
        ai_used: true,
        fallback_reason: null,
        phrase_bank_version: 1,
        prompt: "report_card_remark.v1",
        model: "synthetic-model",
        drafts: [
          {
            student_id: ASHA.student_id,
            text: null,
            source: null,
            reason: "no_results",
          },
          {
            student_id: BALA.student_id,
            text: "Bala has shown good work this term. Keep it up!",
            source: "ai",
            reason: null,
          },
        ],
      });
    stub.routes[`PUT /bff/api/v1/sections/${SECTION.id}/report-card-remarks`] = () =>
      Response.json({ saved: 1, removed: 0, unchanged: 0 });
    renderWithIntl(<ReportCardsScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Remarks" }));
    await user.click(await screen.findByRole("button", { name: "Draft remarks" }));
    expect(await screen.findByText("1 draft ready")).toBeInTheDocument();
    expect(screen.getByText("Suggested draft (AI, check before use)")).toBeInTheDocument();
    const [drafted] = stub.callsTo(
      `POST /bff/api/v1/sections/${SECTION.id}/report-card-remarks/drafts`,
    );
    expect(JSON.parse(String(drafted?.body))).toEqual({ period: "T1", use_ai: true });
    // Nothing is filled in by itself (invariant 9).
    const box = screen.getByRole("textbox", { name: "Remark for Bala Synthetic" });
    expect(box).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "Use this draft for Bala Synthetic" }));
    expect(box).toHaveValue("Bala has shown good work this term. Keep it up!");
    await user.type(box, " Well done.");
    await user.click(screen.getByRole("button", { name: "Save 1 remark" }));
    expect(await screen.findByText("Remarks saved")).toBeInTheDocument();
    const [call] = stub.callsTo(`PUT /bff/api/v1/sections/${SECTION.id}/report-card-remarks`);
    expect(JSON.parse(String(call?.body))).toEqual({
      period: "T1",
      entries: [
        {
          student_id: BALA.student_id,
          remark: "Bala has shown good work this term. Keep it up! Well done.",
          expected_version: 0,
          from_draft: "ai",
        },
      ],
    });
  });

  it("offers Lock for unlocked exams and keeps Generate disabled until all are locked", async () => {
    school(["report_card.read", "report_card.generate", "exam.manage", "marks.read"]);
    stub.routes[`POST /bff/api/v1/exams/${EXAM}/lock`] = () =>
      Response.json({
        id: EXAM,
        academic_year_id: YEAR.id,
        name: "Synthetic FA1",
        held_on: "2026-07-01",
        version: 2,
        locked: true,
      });
    const client = testQueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    renderWithIntl(<ReportCardsScreen />, "en", client);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Report cards" }));
    expect(await screen.findByRole("button", { name: "Generate report cards" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Lock FA1" }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/exams/${EXAM}/lock`)).toHaveLength(1),
    );
    // The marks screen shows the same lock: its exam list and grids refetch (Q3 journey).
    await waitFor(() => {
      const keys = invalidate.mock.calls.map(([filters]) => filters?.queryKey);
      expect(keys).toEqual(
        expect.arrayContaining([
          ["staff", "report-cards"],
          ["staff", "exams"],
          ["staff", "marks"],
        ]),
      );
    });
  });

  it("FR-QA5-056: cards older than the marks say so and cannot be approved", async () => {
    school(["report_card.read", "report_card.approve", "marks.read"], {
      ...READY,
      exams: [{ ...READY.exams[0]!, locked: true }],
      unlocked_exam_ids: [],
      ready: true,
      batch_id: BATCH.id,
    });
    stub.routes[`GET /bff/api/v1/report-card-batches/${BATCH.id}`] = () =>
      Response.json({ ...BATCH, outdated: true });
    renderWithIntl(<ReportCardsScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Report cards" }));
    expect(
      await screen.findByText("A mark or a remark changed after these cards were made"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve 1 report card" })).toBeDisabled();
  });

  it("the principal approves a draft batch; print views open the API pages", async () => {
    school(["report_card.read", "report_card.approve", "marks.read"], {
      ...READY,
      exams: [{ ...READY.exams[0]!, locked: true }],
      unlocked_exam_ids: [],
      ready: true,
      batch_id: BATCH.id,
    });
    stub.routes[`POST /bff/api/v1/report-card-batches/${BATCH.id}/approve`] = () =>
      Response.json({ ...BATCH, status: "approved", approved_at: "2026-10-02T05:00:00Z" });
    renderWithIntl(<ReportCardsScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Report cards" }));
    expect(await screen.findByText("Draft until approved")).toBeInTheDocument();
    const printAll = screen.getByRole("link", { name: /Print all cards/ });
    expect(printAll).toHaveAttribute("href", `/bff/api/v1/report-card-batches/${BATCH.id}/print`);
    expect(screen.getByRole("link", { name: /Preview/ })).toHaveAttribute(
      "href",
      `/bff/api/v1/report-cards/${BATCH.items[0]!.id}/print`,
    );
    await user.click(screen.getByRole("button", { name: "Approve 1 report card" }));
    const [call] = stub.callsTo(`POST /bff/api/v1/report-card-batches/${BATCH.id}/approve`);
    expect(call?.headers.get("if-match")).toBe('W/"1"');
  });

  it("FR-RC-018: after approval the batch is read again (passively) until the PDFs are made", async () => {
    setBatchPollDelayForTesting(() => 20);
    try {
      school(["report_card.read", "report_card.approve", "marks.read"], {
        ...READY,
        exams: [{ ...READY.exams[0]!, locked: true }],
        unlocked_exam_ids: [],
        ready: true,
        batch_id: BATCH.id,
      });
      const approved = { ...BATCH, status: "approved" as const, approved_at: "2026-10-02T05:00Z" };
      const queued = {
        ...approved,
        items: [{ ...BATCH.items[0]!, pdf_status: "queued" as const }],
      };
      const made = {
        ...approved,
        pdfs_ready: 1,
        items: [{ ...BATCH.items[0]!, pdf_status: "ready" as const, has_pdf: true }],
      };
      // The worker finishes when the flag is set (not after a number of reads).
      let workerDone = false;
      let isApproved = false;
      stub.routes[`GET /bff/api/v1/report-card-batches/${BATCH.id}`] = () =>
        Response.json(isApproved ? (workerDone ? made : queued) : BATCH);
      stub.routes[`POST /bff/api/v1/report-card-batches/${BATCH.id}/approve`] = () => {
        isApproved = true;
        return Response.json(queued);
      };
      renderWithIntl(<ReportCardsScreen />);
      const user = await pickSection();
      await user.click(await screen.findByRole("tab", { name: "Report cards" }));
      await user.click(await screen.findByRole("button", { name: "Approve 1 report card" }));
      // The bar says how many of the API's own count are made (FR-UI-030).
      expect(await screen.findByRole("progressbar", { name: "Making the PDFs" })).toHaveAttribute(
        "aria-valuetext",
        "0 of 1",
      );
      expect(screen.queryByRole("button", { name: "Download PDF" })).not.toBeInTheDocument();
      workerDone = true;
      expect(await screen.findByRole("button", { name: "Download PDF" })).toBeInTheDocument();
      const reads = stub.callsTo(`GET /bff/api/v1/report-card-batches/${BATCH.id}`);
      expect(reads.at(-1)?.headers.get("x-sos-passive")).toBe("1");
      // Every PDF is made: no more reads.
      const settled = stub.callsTo(`GET /bff/api/v1/report-card-batches/${BATCH.id}`).length;
      await new Promise((resolve) => setTimeout(resolve, 100));
      expect(stub.callsTo(`GET /bff/api/v1/report-card-batches/${BATCH.id}`)).toHaveLength(settled);
    } finally {
      setBatchPollDelayForTesting(null);
    }
  });
});

describe("remarks grid keyboard and per-card download (FR-RC-030)", () => {
  it("FR-RC-030: Tab moves to the next student, Ctrl+Enter saves, the count tracks the limit", async () => {
    school(["report_card.read", "report_card.remark", "marks.read"]);
    stub.routes[`PUT /bff/api/v1/sections/${SECTION.id}/report-card-remarks`] = () =>
      Response.json({ saved: 1, removed: 0, unchanged: 0 });
    renderWithIntl(<ReportCardsScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Remarks" }));
    const asha = await screen.findByRole("textbox", { name: "Remark for Asha Synthetic" });
    const bala = screen.getByRole("textbox", { name: "Remark for Bala Synthetic" });
    expect(screen.getByText("15 of 300 characters")).toBeInTheDocument();
    expect(asha).toHaveAccessibleDescription("15 of 300 characters");
    asha.focus();
    await user.tab();
    expect(bala).toHaveFocus();
    await user.paste("x".repeat(301));
    expect(screen.getByText("301 of 300 characters")).toBeInTheDocument();
    expect(bala).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("button", { name: "Save 1 remark" })).toBeDisabled();
    await user.clear(bala);
    await user.type(bala, "Reads aloud with care.");
    expect(screen.getByText("22 of 300 characters")).toBeInTheDocument();
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(await screen.findByText("Remarks saved")).toBeInTheDocument();
    const [call] = stub.callsTo(`PUT /bff/api/v1/sections/${SECTION.id}/report-card-remarks`);
    expect(JSON.parse(String(call?.body))).toEqual({
      period: "T1",
      entries: [
        { student_id: BALA.student_id, remark: "Reads aloud with care.", expected_version: 0 },
      ],
    });
  });

  it("FR-RC-030: a ready card downloads through its short-lived link", async () => {
    const ready = {
      ...BATCH,
      status: "approved" as const,
      approved_at: "2026-10-02T05:00:00Z",
      pdfs_ready: 1,
      items: [{ ...BATCH.items[0]!, pdf_status: "ready" as const, has_pdf: true }],
    };
    school(["report_card.read", "marks.read"], {
      ...READY,
      exams: [{ ...READY.exams[0]!, locked: true }],
      unlocked_exam_ids: [],
      ready: true,
      batch_id: BATCH.id,
    });
    stub.routes[`GET /bff/api/v1/report-card-batches/${BATCH.id}`] = () => Response.json(ready);
    stub.routes[`GET /bff/api/v1/report-cards/${BATCH.items[0]!.id}/download-url`] = () =>
      Response.json({
        url: "javascript:alert(1)",
        expires_at: "2026-10-02T05:05:00Z",
        filename: "card.pdf",
      });
    renderWithIntl(<ReportCardsScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Report cards" }));
    await user.click(await screen.findByRole("button", { name: "Download PDF" }));
    await waitFor(() =>
      expect(
        stub.callsTo(`GET /bff/api/v1/report-cards/${BATCH.items[0]!.id}/download-url`),
      ).toHaveLength(1),
    );
    // A link that is not https is never opened; the screen shows an error instead.
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});

describe("a class teacher's evening with remarks (FR-UI-093)", () => {
  it("shows only the children without a remark, and never hides the box being typed in", async () => {
    school(["report_card.read", "report_card.remark", "marks.read"]);
    renderWithIntl(<ReportCardsScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Remarks" }));
    expect(await screen.findByText("1 of 2 written")).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "Without a remark (1)" }));
    expect(screen.queryByLabelText("Remark for Asha Synthetic")).toBeNull();
    const bala = screen.getByLabelText("Remark for Bala Synthetic");
    await user.type(bala, "Asks good questions.");
    expect(bala).toHaveFocus();
    expect(screen.getByText("2 of 2 written")).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "All (2)" }));
    expect(screen.getByLabelText("Remark for Asha Synthetic")).toHaveValue("Works steadily.");
    expect(screen.getByLabelText("Remark for Bala Synthetic")).toHaveValue("Asks good questions.");
  });

  it("counts the children by overall grade, best first, and leaves out those without one", () => {
    const row = (grade: string | null, percent: string | null) =>
      ({ ...RESULTS.students[0]!, overall_grade: grade, overall_percent: percent }) as const;
    expect(
      gradeCounts([row("B1", "72"), row("A1", "95"), row("B1", "78"), row(null, null)]),
    ).toEqual([
      ["A1", 1],
      ["B1", 2],
    ]);
  });
});

describe("assessment scheme screen (FR-MRK-052, FR-MRK-060, FR-RC-030)", () => {
  const FULL_SCHEME = {
    key: "bseap-cce",
    version: 1,
    name: "AP State Board CCE (FA and SA)",
    board: "BSEAP",
    classes: ["IX"],
    verified: false,
    source: "Synthetic source note",
    report_format: "cce",
    absent: "left_out",
    terms: [{ key: "T1", name: "Term 1" }],
    components: [
      {
        key: "formative",
        name: "FA",
        weight: 20,
        min_weight: 20,
        max_weight: 50,
        combine: "average",
        best: null,
        annual: "all",
      },
      {
        key: "summative",
        name: "SA",
        weight: 80,
        min_weight: 50,
        max_weight: 80,
        combine: "average",
        best: null,
        annual: "all",
      },
    ],
    exam_types: [{ key: "FA1", name: "FA1", component: "formative", term: "T1" }],
    grades: [
      { grade: "A1", min: 91, max: 100, points: 10 },
      { grade: "A2", min: 0, max: 90, points: 9 },
    ],
  } as unknown as AssessmentScheme;

  function schemes(permissions: string[]) {
    school(permissions);
    stub.routes["GET /bff/api/v1/assessment-schemes"] = () =>
      Response.json({ schemes: [FULL_SCHEME] });
    stub.routes[`GET /bff/api/v1/academic-years/${YEAR.id}/assessment-schemes`] = () =>
      Response.json({
        academic_year_id: YEAR.id,
        classes: [
          {
            class_id: CLASS_IX.id,
            label: "Class IX",
            board: "BSEAP",
            scheme_key: "bseap-cce",
            scheme_version: 1,
            weights: { formative: 20, summative: 80 },
            suggested: ["bseap-cce"],
            version: 1,
          },
        ],
      });
    stub.routes["GET /bff/api/v1/exams"] = () =>
      Response.json([
        {
          id: EXAM,
          academic_year_id: YEAR.id,
          name: "Synthetic FA1",
          held_on: "2026-07-01",
          version: 1,
          locked: false,
          scheme_key: "bseap-cce",
          exam_type: "FA1",
          term: "T1",
          component: "formative",
        },
      ]);
    stub.routes["GET /bff/api/v1/report-cards/settings"] = () =>
      Response.json({ print_rank: false, logo_document_id: null, version: 0 });
  }

  it("FR-MRK-052: says the schemes are unverified starting points, for every role", async () => {
    schemes([]);
    renderWithIntl(<SchemesScreen />);
    expect(await screen.findByText("Check the schemes against your board")).toBeInTheDocument();
    expect(screen.getByText(/not checked against the 2026-27 board/)).toBeInTheDocument();
    expect(screen.getByText("Only exam managers choose schemes")).toBeInTheDocument();
  });

  it("FR-MRK-060: scheme and weights per class and the exam type of each exam", async () => {
    schemes(["exam.manage", "marks.read"]);
    renderWithIntl(<SchemesScreen />);
    const picker = await screen.findByRole("combobox", { name: "Scheme for Class IX" });
    expect(picker).toHaveValue("bseap-cce");
    expect(screen.getByRole("textbox", { name: "FA" })).toHaveValue("20");
    expect(screen.getByText("Grades: A1 91-100, A2 0-90.")).toBeInTheDocument();
    expect(
      await screen.findByRole("combobox", { name: "What Synthetic FA1 counts as" }),
    ).toHaveValue("bseap-cce:FA1");
    const user = userEvent.setup();
    const fa = screen.getByRole("textbox", { name: "FA" });
    await user.clear(fa);
    await user.type(fa, "30");
    expect(screen.getByText("The weights must add up to 100.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save scheme for Class IX" })).toBeDisabled();
    // the report-card settings are the principal's
    expect(screen.queryByText("Print the section rank")).not.toBeInTheDocument();
  });

  it("FR-RC-030: the principal sees the report-card settings", async () => {
    schemes(["report_card.read", "report_card.approve"]);
    renderWithIntl(<SchemesScreen />);
    expect(await screen.findByRole("switch")).not.toBeChecked();
    expect(screen.getByLabelText("School logo")).toHaveAttribute("type", "file");
    expect(screen.getByRole("button", { name: "Save settings" })).toBeDisabled();
  });

  it("FR-UI-094: the logo is a picture, not a document's ID to paste: checked, uploaded, saved", async () => {
    schemes(["report_card.read", "report_card.approve"]);
    const LOGO = id("f7");
    stub.routes["POST /bff/api/v1/documents/uploads"] = () =>
      Response.json({ upload_id: id("f8"), url: "https://files.test/put", fields: {} });
    stub.routes["POST /bff/api/v1/documents"] = () => Response.json({ id: LOGO }, { status: 201 });
    stub.routes[`GET /bff/api/v1/documents/${LOGO}`] = () =>
      Response.json({ id: LOGO, current_version: { status: "ready" } });
    stub.routes["PUT /bff/api/v1/report-cards/settings"] = () =>
      Response.json({ print_rank: false, logo_document_id: LOGO, version: 1 });
    setStoragePostForTesting(async () => undefined);
    renderWithIntl(<SchemesScreen />);
    const user = userEvent.setup({ applyAccept: false });
    const box = await screen.findByLabelText("School logo");
    await user.upload(box, new File(["x"], "logo.pdf", { type: "application/pdf" }));
    expect(screen.getByText("Choose a PNG or JPG picture.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    expect(stub.callsTo("POST /bff/api/v1/documents/uploads")).toHaveLength(0);
    await user.upload(box, new File(["x"], "logo.png", { type: "image/png" }));
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(stub.callsTo("PUT /bff/api/v1/report-cards/settings")).toHaveLength(1),
    );
    expect(
      JSON.parse(stub.callsTo("POST /bff/api/v1/documents/uploads")[0]?.body ?? "{}"),
    ).toMatchObject({ purpose: "other" });
    expect(
      JSON.parse(stub.callsTo("PUT /bff/api/v1/report-cards/settings")[0]?.body ?? "{}"),
    ).toEqual({ print_rank: false, logo_document_id: LOGO });
    setStoragePostForTesting(undefined);
  });
});

describe("report cards keep to one section and keep what is on screen (web audit A2, FR-UX-AUD-002, FR-UX-AUD-003)", () => {
  it("the batch generated for one section is never shown, approved or printed under another", async () => {
    const other = { ...SECTION, id: id("s8"), name: "B" };
    const otherSec = { ...SEC, id: other.id, label: "IX-B" };
    const ready = { ...READY, ready: true, unlocked_exam_ids: [] };
    school(["report_card.read", "report_card.generate", "marks.read"], ready);
    stub.routes["GET /bff/api/v1/sections"] = () => page([SECTION, other]);
    stub.routes[`GET /bff/api/v1/sections/${other.id}/results`] = () =>
      Response.json({ ...RESULTS, section: otherSec });
    stub.routes[`GET /bff/api/v1/sections/${other.id}/report-card-remarks`] = () =>
      Response.json({ ...REMARKS, section: otherSec });
    stub.routes[`GET /bff/api/v1/sections/${other.id}/report-cards/readiness`] = () =>
      Response.json({ ...ready, section: otherSec });
    stub.routes[`POST /bff/api/v1/sections/${SECTION.id}/report-cards`] = () =>
      Response.json(BATCH, { status: 201 });
    const client = testQueryClient();
    client.setDefaultOptions({ queries: { retry: false, gcTime: 60_000 } });
    renderWithIntl(<ReportCardsScreen />, "en", client);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Report cards" }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Section" }), other.id);
    await user.click(await screen.findByRole("tab", { name: "Report cards" }));
    await waitFor(() =>
      expect(
        stub.callsTo(`GET /bff/api/v1/sections/${other.id}/report-cards/readiness`),
      ).toHaveLength(1),
    );
    await user.selectOptions(screen.getByRole("combobox", { name: "Section" }), SECTION.id);
    await user.click(await screen.findByRole("tab", { name: "Report cards" }));
    await user.click(await screen.findByRole("button", { name: "Generate report cards" }));
    const printed = () => document.querySelectorAll(`a[href*="${BATCH.id}"]`).length;
    await waitFor(() => expect(printed()).toBeGreaterThan(0));
    await user.selectOptions(screen.getByRole("combobox", { name: "Section" }), other.id);
    await waitFor(() => expect(printed()).toBe(0));
  });

  it("a saved remark keeps the other draft suggestions and says it was saved", async () => {
    school(["report_card.read", "report_card.remark", "marks.read"]);
    let remarks: Remarks = { ...REMARKS, drafting: "phrase_bank" };
    stub.routes[`GET /bff/api/v1/sections/${SECTION.id}/report-card-remarks`] = () =>
      Response.json(remarks);
    const draft = (student: string, text: string) => ({
      student_id: student,
      text,
      source: "phrase_bank",
      reason: null,
    });
    stub.routes[`POST /bff/api/v1/sections/${SECTION.id}/report-card-remarks/drafts`] = () =>
      Response.json({
        section_id: SECTION.id,
        period: "T1",
        drafting: "phrase_bank",
        ai_used: false,
        fallback_reason: null,
        phrase_bank_version: 1,
        prompt: null,
        model: null,
        drafts: [
          draft(ASHA.student_id, "Asha did well this term."),
          draft(BALA.student_id, "Bala did well this term."),
        ],
      });
    stub.routes[`PUT /bff/api/v1/sections/${SECTION.id}/report-card-remarks`] = () => {
      remarks = {
        ...remarks,
        students: [
          { student: ASHA, remark: "Works steadily.", version: 1 },
          { student: BALA, remark: "Bala did well this term.", version: 1 },
        ],
      };
      return Response.json({ saved: 1, removed: 0, unchanged: 0 });
    };
    renderWithIntl(<ReportCardsScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Remarks" }));
    await user.click(await screen.findByRole("button", { name: "Draft remarks" }));
    await user.click(await screen.findByRole("button", { name: /Use.*Bala Synthetic/ }));
    await user.click(screen.getByRole("button", { name: "Save 1 remark" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Save remarks" })).toBeDisabled(),
    );
    expect(screen.getByText("Remarks saved")).toBeInTheDocument();
    expect(screen.getByText("Asha did well this term.")).toBeInTheDocument();
    // Rewritten by the teacher after the save: no longer a draft's remark, and not saved yet.
    const bala = screen.getByRole("textbox", { name: "Remark for Bala Synthetic" });
    await user.clear(bala);
    await user.type(bala, "Reads well.");
    expect(screen.queryByText("Remarks saved")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Save 1 remark" }));
    const path = `PUT /bff/api/v1/sections/${SECTION.id}/report-card-remarks` as const;
    await waitFor(() => expect(stub.callsTo(path)).toHaveLength(2));
    expect(JSON.parse(String(stub.callsTo(path)[1]?.body)).entries).toEqual([
      { student_id: BALA.student_id, remark: "Reads well.", expected_version: 1 },
    ]);
  });

  it("never overwrites a remark someone else saved while this one was being typed (FR-RC-008)", async () => {
    school(["report_card.read", "report_card.remark", "marks.read"]);
    let remarks: Remarks = REMARKS;
    stub.routes[`GET /bff/api/v1/sections/${SECTION.id}/report-card-remarks`] = () =>
      Response.json(remarks);
    const path = `PUT /bff/api/v1/sections/${SECTION.id}/report-card-remarks` as const;
    let finish: () => void = () => undefined;
    stub.routes[path] = () =>
      new Promise<Response>((resolve) => {
        finish = () => resolve(Response.json({ saved: 1, removed: 0, unchanged: 0 }));
      });
    renderWithIntl(<ReportCardsScreen />);
    const user = await pickSection();
    await user.click(await screen.findByRole("tab", { name: "Remarks" }));
    await user.type(
      await screen.findByRole("textbox", { name: "Remark for Bala Synthetic" }),
      "Reads well.",
    );
    await user.click(screen.getByRole("button", { name: "Save 1 remark" }));
    await waitFor(() => expect(stub.callsTo(path)).toHaveLength(1));
    const asha = screen.getByRole("textbox", { name: "Remark for Asha Synthetic" });
    await user.type(asha, " Kind.");
    // The list read again after the save holds the principal's new remark for Asha.
    remarks = {
      ...REMARKS,
      students: [
        { student: ASHA, remark: "Won the essay prize.", version: 2 },
        { student: BALA, remark: "Reads well.", version: 1 },
      ],
    };
    finish();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Save 1 remark" })).toBeEnabled(),
    );
    expect(asha).toHaveValue("Works steadily. Kind.");
    await user.click(screen.getByRole("button", { name: "Save 1 remark" }));
    await waitFor(() => expect(stub.callsTo(path)).toHaveLength(2));
    expect(JSON.parse(String(stub.callsTo(path)[1]?.body)).entries).toEqual([
      { student_id: ASHA.student_id, remark: "Works steadily. Kind.", expected_version: 1 },
    ]);
  });
});

describe("last year's report cards (FR-YEAR-010)", () => {
  const LAST = {
    ...YEAR,
    id: id("a0"),
    label: "Last year",
    starts_on: "2020-06-01",
    ends_on: "2021-03-31",
    is_current: false,
  };
  const NEXT = { ...LAST, id: id("a9"), label: "Next year", starts_on: "2099-06-01" };
  const OLD = { ...SECTION, id: id("s8"), academic_year_id: LAST.id, name: "Old" };

  function twoYears(permissions: string[]) {
    school(permissions);
    stub.routes["GET /bff/api/v1/academic-years"] = () => page([NEXT, YEAR, LAST]);
    stub.routes["GET /bff/api/v1/sections"] = () => page([SECTION, OLD]);
    stub.routes[`GET /bff/api/v1/sections/${OLD.id}/results`] = () => Response.json(RESULTS);
  }

  it("the office chooses a year that is over and gets its sections", async () => {
    twoYears([RC_PERM.read, RC_PERM.structure]);
    renderWithIntl(<ReportCardsScreen />);
    const user = userEvent.setup();
    const years = await screen.findByRole("combobox", { name: "Academic year" });
    expect(
      within(years)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual([`${YEAR.label} (current year)`, "Last year"]);
    await user.selectOptions(years, LAST.id);
    const section = screen.getByRole("combobox", { name: "Section" });
    await waitFor(() =>
      expect(within(section).getByRole("option", { name: /Old/ })).toBeInTheDocument(),
    );
    expect(within(section).queryByRole("option", { name: / A$/ })).toBeNull();
  });

  it("a class teacher, who reaches this year's students only, sees no year", async () => {
    twoYears([RC_PERM.read, RC_PERM.remark]);
    renderWithIntl(<ReportCardsScreen />);
    await screen.findByRole("combobox", { name: "Section" });
    expect(screen.queryByRole("combobox", { name: "Academic year" })).toBeNull();
  });
});
