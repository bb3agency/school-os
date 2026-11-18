import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, renderWithIntl, testQueryClient } from "@/test/render";
import { me } from "@/test/school-fixtures";
import {
  changedRemarks,
  resultPercent,
  weightProblem,
  weightsFor,
  type AssessmentScheme,
  type Batch,
  type Readiness,
  type Remarks,
  type SectionResults,
} from "./data";
import { ReportCardsScreen } from "./ReportCardsScreen";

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
});
