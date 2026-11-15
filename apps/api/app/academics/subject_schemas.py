"""Pydantic IO for the subject catalogue, subject allocations and the free-text subject mapping
(FT-02; ADR-0060; FR-MRK-026..FR-MRK-040; docs/09 Attendance and marks).

Nothing here is personal data: subject names and codes, class and section ids, and the display
names of the teachers allocated (shown only to ``subject.allocate`` holders).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.academics.schemas import RecordSectionOut, Text, _In, _Out

SubjectCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,11}$"
    ),
]
LanguageGroup = Literal["first_language", "second_language", "third_language"]
Board = Literal["BSEAP", "CBSE", "CISCE"]
MaxMarks = Annotated[Decimal, Field(gt=0, le=1000, max_digits=6, decimal_places=2)]
# FT-10 (FR-EXP-033): a board subject code (e.g. CBSE "041"), stored upper case.
BoardCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_]{1,15}$"
    ),
]
BoardCodes = Annotated[
    list[BoardCode],
    Field(
        max_length=4,
        description="Board subject codes this subject stands for (FT-10 board marks pre-check; "
        "e.g. CBSE 041 and 241 for Mathematics); unique among the class's subjects",
    ),
]


class SubjectOut(_Out):
    id: uuid.UUID
    academic_year_id: uuid.UUID
    class_id: uuid.UUID
    code: str
    name: str
    max_marks: Decimal
    optional: bool
    language_group: LanguageGroup | None
    board_codes: list[str] = Field(
        default_factory=list,
        description="Board subject codes this subject stands for (FT-10; FR-EXP-033)",
    )
    position: int
    source: Literal["default", "school"] = Field(
        description="``default``: added from the board defaults (unverified); ``school``: added "
        "by the school"
    )
    retired: bool = Field(description="Hidden from new marks; existing marks keep pointing at it")
    in_use: bool = Field(description="Marks point at it (its code and name can no longer change)")
    version: int


class ClassSubjectsOut(_Out):
    class_id: uuid.UUID
    label: str
    board: Board | None = Field(description="The board whose defaults apply to the class, if known")
    subjects: list[SubjectOut]


class SubjectCatalogueOut(_Out):
    academic_year_id: uuid.UUID
    defaults_verified: bool = Field(
        description="False: the board defaults are unverified starting points (D3)"
    )
    classes: list[ClassSubjectsOut]


class SubjectCreate(_In):
    class_id: uuid.UUID
    code: SubjectCode
    name: Text = Field(min_length=1, max_length=60)
    max_marks: MaxMarks = Decimal(100)
    optional: bool = False
    language_group: LanguageGroup | None = None
    board_codes: BoardCodes = Field(default_factory=list)
    position: int | None = Field(default=None, ge=0, le=999)


class SubjectUpdate(_In):
    code: SubjectCode | None = None
    name: Text | None = Field(default=None, min_length=1, max_length=60)
    max_marks: MaxMarks | None = None
    optional: bool | None = None
    language_group: LanguageGroup | Literal[""] | None = Field(
        default=None, description='``""`` clears it'
    )
    position: int | None = Field(default=None, ge=0, le=999)
    retired: bool | None = None
    board_codes: BoardCodes | None = Field(
        default=None, description="Replaces the subject's board codes (``[]`` clears them)"
    )


class SubjectDefaultsIn(_In):
    class_ids: list[uuid.UUID] | None = Field(
        default=None, max_length=40, description="Only these classes; default every class"
    )
    board: Board | None = Field(
        default=None,
        description="Use this board's defaults for every chosen class; default the class's "
        "board (school settings) or the school's only board",
    )


class SubjectDefaultsOut(_Out):
    added: int
    classes: int = Field(description="Classes that got at least one subject")
    skipped_no_board: int = Field(
        description="Classes left out because their board is not known (choose a board)"
    )
    verified: bool = Field(description="False: the defaults are unverified starting points (D3)")


# --- allocations ----------------------------------------------------------------------------------


class TeacherOut(_Out):
    membership_id: uuid.UUID
    display_name: str


class TeachersOut(_Out):
    teachers: list[TeacherOut]


class AllocationOut(_Out):
    subject_id: uuid.UUID
    membership_id: uuid.UUID
    display_name: str | None = Field(description="None: no longer an active member")


class SectionAllocationsOut(_Out):
    section: RecordSectionOut
    subjects: list[SubjectOut]
    allocations: list[AllocationOut]


class AllocationIn(_In):
    subject_id: uuid.UUID
    membership_id: uuid.UUID


class SectionAllocationsWrite(_In):
    allocations: list[AllocationIn] = Field(
        max_length=200,
        description="Every (subject, teacher) pair of the section; replaces the section's list",
    )


class MyAllocationOut(_Out):
    section: RecordSectionOut
    subject: SubjectOut


class MyAllocationsOut(_Out):
    academic_year_id: uuid.UUID | None
    allocations: list[MyAllocationOut]


# --- free-text subject mapping --------------------------------------------------------------------


class SubjectBriefOut(_Out):
    id: uuid.UUID
    code: str
    name: str


class FreeTextSubjectOut(_Out):
    class_id: uuid.UUID
    class_label: str
    subject_text: str = Field(description="The free-text subject as first typed")
    papers: int
    exams: int
    suggestion: SubjectBriefOut | None = Field(
        description="The closest catalogue subject of the class (never applied without a "
        "confirmation)"
    )


class SubjectMappingOut(_Out):
    academic_year_id: uuid.UUID
    items: list[FreeTextSubjectOut]
    truncated: bool = Field(description="More free-text subjects exist than listed")


class SubjectMappingIn(_In):
    class_id: uuid.UUID
    subject_text: Text = Field(min_length=1, max_length=60)
    subject_id: uuid.UUID


class SubjectMappingPreviewOut(_Out):
    subject: SubjectBriefOut
    papers: int = Field(description="Papers that would be linked and renamed")
    exams: int
    locked_exams: int = Field(description="Of those exams, the locked ones (no value changes)")
    conflicts: int = Field(
        description="Students who already have a paper of the catalogue subject in the same "
        "exam: the mapping is refused until these are corrected"
    )


class SubjectMappingConfirm(SubjectMappingIn):
    expected_papers: int = Field(
        ge=1, le=10_000_000, description="``papers`` from the preview (412 when it changed)"
    )


class SubjectMappingResultOut(_Out):
    mapped: int
    exams: int


__all__ = [
    "AllocationIn",
    "AllocationOut",
    "Board",
    "ClassSubjectsOut",
    "FreeTextSubjectOut",
    "LanguageGroup",
    "MyAllocationOut",
    "MyAllocationsOut",
    "SectionAllocationsOut",
    "SectionAllocationsWrite",
    "SubjectBriefOut",
    "SubjectCatalogueOut",
    "SubjectCreate",
    "SubjectDefaultsIn",
    "SubjectDefaultsOut",
    "SubjectMappingConfirm",
    "SubjectMappingIn",
    "SubjectMappingOut",
    "SubjectMappingPreviewOut",
    "SubjectMappingResultOut",
    "SubjectOut",
    "SubjectUpdate",
    "TeacherOut",
    "TeachersOut",
]
