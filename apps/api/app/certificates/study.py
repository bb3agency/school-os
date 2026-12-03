"""What a study certificate says class by class (FR-FIT-022), and the class in words of the CBSE
transfer certificate (FR-FIT-025).

Pure module. Colleges and counselling offices decide whether a child is a local candidate from
the years studied in one area, so they read each academic year with its class, not only "from"
and "to" (AP EAPCET counselling asks for study certificates from Class VI to Intermediate).

A child admitted before the school started with SchoolOS has years here that SchoolOS knows
nothing about. They are listed, and the class is typed from the admission register; counting back
one class a year is offered as something to check and never filled in by itself (a child may have
been kept back or admitted to another class).
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Final

from app.certificates.config import InputSpec
from app.certificates.schemas import StudyYear, StudyYearOut
from app.students.schemas import EnrollmentOut
from app.tenancy.schemas import AcademicYearOut, ClassOut

INPUT_PREFIX: Final = "class_in_"
CLASS_MAX_LENGTH: Final = 40
# Nursery to Class XII is fifteen years; more is a typing mistake in the admission date.
MAX_EARLIER_YEARS: Final = 15
EARLIER_INPUT: Final = InputSpec(kind="text", required=False, max_length=CLASS_MAX_LENGTH)

_WORDS: Final = {
    "I": "First",
    "II": "Second",
    "III": "Third",
    "IV": "Fourth",
    "V": "Fifth",
    "VI": "Sixth",
    "VII": "Seventh",
    "VIII": "Eighth",
    "IX": "Ninth",
    "X": "Tenth",
    "XI": "Eleventh",
    "XII": "Twelfth",
}


def class_in_words(code: str) -> str | None:
    """``IX`` -> ``Ninth``; ``None`` for a class with a name of its own (LKG, Nursery)."""
    return _WORDS.get(code.strip().upper())


def _label(start: int) -> str:
    return f"{start}-{(start + 1) % 100:02d}"


def _earlier_starts(admitted: dt.date, first: AcademicYearOut) -> list[int]:
    """The calendar years in which the academic years from admission to ``first`` began."""
    began = first.starts_on
    start = admitted.year if (admitted.month, admitted.day) >= (began.month, began.day) else None
    start = admitted.year - 1 if start is None else start
    count = began.year - start
    return list(range(start, began.year)) if 0 < count <= MAX_EARLIER_YEARS else []


def study_years(
    attended: Sequence[EnrollmentOut],
    *,
    years: Mapping[uuid.UUID, AcademicYearOut],
    labels: Mapping[uuid.UUID, str],
    class_ids: Mapping[uuid.UUID, uuid.UUID],
    classes: Sequence[ClassOut],
    admitted: dt.date | None,
    admission_class: str | None = None,
) -> list[StudyYearOut]:
    """Every academic year in this school, oldest first. ``attended``: the enrolments the child
    was in, in order; ``labels`` and ``class_ids`` by section id; one line per year (the last
    section of that year); ``admission_class``: as written in the student's record, for the
    first of the earlier years."""
    by_year: dict[uuid.UUID, EnrollmentOut] = {e.academic_year_id: e for e in attended}
    known = sorted(
        ((years[y], e) for y, e in by_year.items() if y in years), key=lambda p: p[0].starts_on
    )
    if not known:
        return []
    out: list[StudyYearOut] = []
    first_year, first = known[0]
    if admitted is not None and admitted < first_year.starts_on:
        order = sorted((c for c in classes if c.archived_at is None), key=lambda c: c.sort_order)
        position = next(
            (n for n, c in enumerate(order) if c.id == class_ids.get(first.section_id)), None
        )
        starts = _earlier_starts(admitted, first_year)
        for n, start in enumerate(starts):
            back = len(starts) - n
            guess = position - back if position is not None else -1
            out.append(
                StudyYearOut(
                    academic_year_label=_label(start),
                    class_label=None,
                    input_name=f"{INPUT_PREFIX}{start}",
                    suggested=admission_class
                    if n == 0 and admission_class
                    else (order[guess].display_en if guess >= 0 else None),
                )
            )
    out.extend(
        StudyYearOut(academic_year_label=y.label, class_label=labels.get(e.section_id))
        for y, e in known
    )
    return out


def earlier_inputs(rows: Sequence[StudyYearOut]) -> dict[str, InputSpec]:
    return {r.input_name: EARLIER_INPUT for r in rows if r.input_name is not None}


def printed_years(rows: Sequence[StudyYearOut], inputs: Mapping[str, str]) -> list[StudyYear]:
    """The table as printed: a year nobody typed a class for stays a blank to fill by hand."""
    return [
        StudyYear(
            academic_year_label=r.academic_year_label,
            class_label=r.class_label
            if r.input_name is None
            else (re.sub(r"\s+", " ", inputs.get(r.input_name, "")).strip() or None),
        )
        for r in rows
    ]


__all__ = [
    "CLASS_MAX_LENGTH",
    "EARLIER_INPUT",
    "INPUT_PREFIX",
    "class_in_words",
    "earlier_inputs",
    "printed_years",
    "study_years",
]
