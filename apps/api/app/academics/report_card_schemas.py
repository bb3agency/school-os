"""Pydantic IO for assessment schemes, computed results and report cards (FT-03, FT-04; lead
decision D89; FR-MRK-041..FR-MRK-060, FR-RC-001..FR-RC-030; docs/09 Report cards).

Results and remarks are personal data (C2): they are shown only to people who reach the section
with the route's permission. Remarks are typed by the class teacher (never derived from flags or
behaviour notes, invariant 14), length-limited and checked for full Aadhaar numbers.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field

from app.academics.schemas import RecordSectionOut, RosterStudentOut, Text, _In, _Out

Period = Annotated[str, Field(pattern=r"^(T[1-4]|annual)$", examples=["T1", "annual"])]
SchemeKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,31}$", examples=["bseap-cce"])]
ExamTypeKey = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]{0,7}$", examples=["FA1"])]
Combine = Literal["average", "best_of", "latest"]
BatchStatus = Literal["pending_approval", "approved"]
PdfStatus = Literal["none", "queued", "ready", "failed"]
ReportFormat = Literal["cce", "board_internal", "internal_written"]
# ADR-0065 (FR-RC-031..FR-RC-050): where a saved remark started. ``phrase_bank``: the school's
# versioned phrase bank; ``ai``: the AI rewrite of it. Drafting per school: off by default.
DraftSource = Literal["phrase_bank", "ai"]
RemarkDrafting = Literal["off", "phrase_bank", "ai"]


# --- scheme catalogue (FR-MRK-041) ---------------------------------------------------------------


class AssessmentTermOut(_Out):
    key: str
    name: str


class AssessmentComponentOut(_Out):
    key: str
    name: str
    weight: int = Field(description="The scheme's default weight (per cent)")
    min_weight: int
    max_weight: int
    combine: Combine
    best: int | None = Field(default=None, description="For ``best_of``: how many papers count")
    annual: Literal["all", "last_term"]


class AssessmentExamTypeOut(_Out):
    key: str
    name: str
    component: str
    term: str


class GradeBandOut(_Out):
    grade: str
    min: int = Field(description="Lowest whole percentage of the band")
    max: int = Field(description="Highest whole percentage of the band")
    points: int | None = None


class AssessmentSchemeOut(_Out):
    key: str
    version: int
    name: str
    board: Literal["BSEAP", "CBSE", "CISCE"]
    classes: list[str]
    verified: bool = Field(description="Always false until checked against the board (D3)")
    source: str
    report_format: ReportFormat
    absent: Literal["left_out", "zero"]
    terms: list[AssessmentTermOut]
    components: list[AssessmentComponentOut]
    exam_types: list[AssessmentExamTypeOut]
    grades: list[GradeBandOut]


class AssessmentSchemesOut(_Out):
    schemes: list[AssessmentSchemeOut]


# --- class schemes (FR-MRK-042, FR-MRK-043) ------------------------------------------------------


class ClassSchemeOut(_Out):
    class_id: uuid.UUID
    label: str
    board: Literal["BSEAP", "CBSE", "CISCE"] | None
    scheme_key: str | None = Field(description="None: no scheme chosen yet")
    scheme_version: int | None
    weights: dict[str, int] = Field(description="The school's weight per component (per cent)")
    suggested: list[str] = Field(
        description="Scheme keys made for this class, the school's board first"
    )
    version: int = Field(description="0 while no scheme is chosen; send it as If-Match")


class ClassSchemesOut(_Out):
    academic_year_id: uuid.UUID
    classes: list[ClassSchemeOut]


ComponentKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,31}$")]
Weight = Annotated[int, Field(ge=0, le=100)]


class ClassSchemeWrite(_In):
    scheme_key: SchemeKey
    weights: dict[ComponentKey, Weight] | None = Field(
        max_length=8,
        default=None,
        description="Weight per component; each within the scheme's bounds and together 100. "
        "Leave out for the scheme's defaults.",
    )


class ExamAssessmentIn(_In):
    scheme_key: SchemeKey | None = Field(
        default=None, description="None (with ``exam_type`` None) clears the tag"
    )
    exam_type: ExamTypeKey | None = None


# --- results (FR-MRK-044..FR-MRK-047) ------------------------------------------------------------


class ComponentScoreOut(_Out):
    key: str
    percent: Decimal | None = Field(description="None: no counted paper (left out)")
    weight: Decimal = Field(
        description="Weight used for this period (spread when another component had no paper)"
    )
    papers: int
    absent: int


class SubjectResultOut(_Out):
    subject_id: uuid.UUID
    percent: Decimal | None
    grade: str | None
    components: list[ComponentScoreOut]


class StudentResultsOut(_Out):
    student: RosterStudentOut
    results: list[SubjectResultOut]
    overall_percent: Decimal | None = Field(
        description="Mean of the subject percentages (subjects with a result)"
    )
    overall_grade: str | None


class ResultSubjectOut(_Out):
    id: uuid.UUID
    code: str
    name: str


class ResultExamOut(_Out):
    exam_id: uuid.UUID
    name: str
    exam_type: str
    term: str
    component: str
    held_on: dt.date
    locked: bool


class PeriodOut(_Out):
    key: str
    name: str


class SectionResultsOut(_Out):
    section: RecordSectionOut
    scheme_key: str | None
    scheme_name: str | None
    period: str
    periods: list[PeriodOut]
    subjects: list[ResultSubjectOut]
    exams: list[ResultExamOut] = Field(description="The scheme's exams that feed this period")
    students: list[StudentResultsOut]
    unlinked_papers: int = Field(
        description="Papers of these exams stored under free text (not in the results until "
        "mapped to the catalogue)"
    )


# --- settings (FR-RC-004, FR-RC-005) -------------------------------------------------------------


class ReportCardSettingsOut(_Out):
    print_rank: bool = Field(
        description="Print each student's rank in the section (off by default)"
    )
    logo_document_id: uuid.UUID | None
    version: int = Field(description="0 until first saved; send it as If-Match")


class ReportCardSettingsIn(_In):
    print_rank: bool = False
    logo_document_id: uuid.UUID | None = Field(
        default=None,
        description="An uploaded, virus-checked PNG or JPEG document (at most 256 KB) printed "
        "on the letterhead",
    )


# --- remarks (FR-RC-008..FR-RC-010) --------------------------------------------------------------


class RemarkRowOut(_Out):
    student: RosterStudentOut
    remark: str | None
    version: int = Field(description="0: no remark yet")


class RemarksOut(_Out):
    section: RecordSectionOut
    period: str
    max_chars: int
    students: list[RemarkRowOut]
    drafting: RemarkDrafting = Field(
        default="off",
        description="The school's remark drafting setting (ADR-0065; FR-RC-031): ``off`` hides "
        "Draft remarks; ``phrase_bank`` drafts from the phrase bank only; ``ai`` also lets the AI "
        "rewrite each draft.",
    )


class RemarkIn(_In):
    student_id: uuid.UUID
    remark: Text | None = Field(
        default=None, max_length=600, description="Empty or None removes the remark"
    )
    expected_version: int | None = Field(
        default=None,
        ge=0,
        le=2_147_483_647,
        description="The ``version`` read (0: none then); 412 ``remarks_changed`` when it moved",
    )
    from_draft: DraftSource | None = Field(
        default=None,
        description="The remark started from a draft of this kind (accepted or edited by the "
        "teacher; ADR-0065, FR-RC-040). Recorded in the save's audit event, never printed.",
    )


class RemarksWrite(_In):
    period: Period
    entries: list[RemarkIn] = Field(min_length=1, max_length=200)


class RemarksWriteOut(_Out):
    saved: int
    removed: int
    unchanged: int


# --- batches and cards (FR-RC-011..FR-RC-024) ----------------------------------------------------


class ReportCardReadinessExamOut(_Out):
    exam_id: uuid.UUID
    name: str
    exam_type: str
    locked: bool
    papers: int


class ReportCardReadinessOut(_Out):
    section: RecordSectionOut
    period: str
    scheme_key: str | None
    students: int
    remarks_written: int
    exams: list[ReportCardReadinessExamOut] = Field(
        description="Exams with papers in this section for the period; each must be locked"
    )
    missing_exam_types: list[str] = Field(description="Exam types of the period with no exam yet")
    unlocked_exam_ids: list[uuid.UUID]
    ready: bool = Field(
        description="Scheme set, at least one locked exam with papers, none unlocked"
    )
    batch_id: uuid.UUID | None


class GenerateIn(_In):
    period: Period


class ReportCardOut(_Out):
    id: uuid.UUID
    student: RosterStudentOut
    generation: int
    pdf_status: PdfStatus
    pdf_generation: int | None = Field(description="Which generation the stored PDF shows")
    has_pdf: bool
    version: int


class ReportCardBatchOut(_Out):
    id: uuid.UUID
    academic_year_id: uuid.UUID
    section: RecordSectionOut
    period: str
    period_name: str
    scheme_key: str
    scheme_version: int
    status: BatchStatus
    generation: int
    print_rank: bool
    generated_at: dt.datetime
    approved_at: dt.datetime | None
    cards: int
    pdfs_ready: int
    version: int


class ReportCardBatchDetailOut(ReportCardBatchOut):
    items: list[ReportCardOut]
    outdated: bool = Field(
        default=False,
        description="A mark, a weight or a remark changed since these cards were made: make them "
        "again (FR-QA5-056).",
    )


class ReportCardBatchesOut(_Out):
    academic_year_id: uuid.UUID | None
    batches: list[ReportCardBatchOut]


class ReportCardDownloadOut(_Out):
    url: str
    expires_at: dt.datetime
    filename: str


# --- frozen content (the service API other modules read; FR-RC-025) ------------------------------


class CardColumn(_Out):
    key: str
    label: str
    kind: Literal["exam_type", "component"]
    max: str | None = None


class CardSubject(_Out):
    code: str
    name: str
    cells: list[str]
    percent: Decimal | None
    grade: str | None


class CardAttendance(_Out):
    present: int
    working_days: int | None


class ReportCardContent(_Out):
    """Everything printed on one card, frozen when the batch is generated (FR-RC-013)."""

    template: ReportFormat
    school_name: str
    school_address: str
    school_affiliation: str
    school_place: str
    title: str
    period: str
    period_name: str
    year_label: str
    class_label: str
    student_name: str
    admission_no: str
    roll_no: str
    scheme_key: str
    scheme_name: str
    scheme_version: int
    columns: list[CardColumn]
    subjects: list[CardSubject]
    overall_percent: Decimal | None
    overall_grade: str | None
    rank: int | None
    rank_of: int | None
    attendance: CardAttendance | None
    remark: str | None
    grades: list[GradeBandOut]
    generated_on: dt.date
    generation: int


__all__ = [
    "AssessmentComponentOut",
    "AssessmentExamTypeOut",
    "AssessmentSchemeOut",
    "AssessmentSchemesOut",
    "AssessmentTermOut",
    "BatchStatus",
    "CardAttendance",
    "CardColumn",
    "CardSubject",
    "ClassSchemeOut",
    "ClassSchemeWrite",
    "ClassSchemesOut",
    "ComponentScoreOut",
    "ExamAssessmentIn",
    "GenerateIn",
    "GradeBandOut",
    "PdfStatus",
    "Period",
    "PeriodOut",
    "RemarkIn",
    "RemarkRowOut",
    "RemarksOut",
    "RemarksWrite",
    "RemarksWriteOut",
    "ReportCardBatchDetailOut",
    "ReportCardBatchOut",
    "ReportCardBatchesOut",
    "ReportCardContent",
    "ReportCardDownloadOut",
    "ReportCardOut",
    "ReportCardReadinessExamOut",
    "ReportCardReadinessOut",
    "ReportCardSettingsIn",
    "ReportCardSettingsOut",
    "ResultExamOut",
    "ResultSubjectOut",
    "SectionResultsOut",
    "StudentResultsOut",
    "SubjectResultOut",
]
