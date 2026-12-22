"""Certificates when the school turns to the next year (wave 2, D117). Synthetic data only."""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest

from app.academics import service as academics
from app.academics.schemas import AttendanceEntryIn, AttendanceWrite
from app.certificates import service as certificates
from app.core.db import tenant_session
from app.students import service as students
from app.students.schemas import PromotionCommitIn
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearCreate, SectionCreate

pytestmark = pytest.mark.db
C = sys.modules["sos_test_certificates_support"]
SW = C.SW
W = C.W


def test_FR_DDA_237_a_bonafide_before_the_new_years_first_day_names_the_class_finished(
    make_school: Any, admin_engine: Any
) -> None:
    """The office makes the new year current in the holidays (class teachers, fees). A child
    who has not sat one day of it was certified as "studying in Class X in the academic year"
    of next June."""
    school = make_school(admin_engine)
    owner = school.people["owner"]
    child = C.student(school, "section_9a")
    starts = W.YEAR_ENDS + dt.timedelta(days=1)  # any month of the year (FR-DDA-329)
    assert starts > C.today()
    with tenant_session(school.tenant_id, owner.user_id) as db:
        coming = tenancy.create_academic_year(
            db,
            AcademicYearCreate(
                label=W.year_label(starts),
                starts_on=starts,
                ends_on=dt.date(starts.year + 1, 3, 31),
            ),
        )
        for klass, name in (("class_ix", "A"), ("class_ix", "C"), ("class_x", "A")):
            tenancy.create_section(
                db,
                SectionCreate(academic_year_id=coming.id, class_id=school.ids[klass], name=name),
            )
        students.commit_promotion(
            db,
            SW.admin_ctx(school),
            school.ids["year"],
            PromotionCommitIn(to_academic_year_id=coming.id),
        )
        tenancy.set_current_academic_year(db, coming.id, expected_version=coming.version)

    certificate = C.issue(school, child, "bonafide")

    content = certificate.content
    assert content is not None
    details = {line.key: line.value for line in content.details}
    assert content.class_label_en == "Class IX A"
    assert content.academic_year_label == W.YEAR_LABEL
    assert details["study_to"] == f"Class IX A ({W.YEAR_LABEL}), still studying"
    preview = C.call(
        school,
        school.people["office_admin"],
        "office_admin",
        certificates.preview,
        child,
        "bonafide",
    )
    assert preview.class_label == "Class IX A"


def test_FR_DDA_243_a_child_who_left_in_the_holidays_is_not_in_the_new_classs_register(
    make_school: Any, admin_engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Promoted with the class, gone before the first day (the commonest time to ask for a
    transfer certificate): June's register of the new class listed them as leaving on the first
    day, a child who never sat in it."""
    school = make_school(admin_engine)
    owner = school.people["owner"]
    gone = C.student(school, "section_9a")
    stays = C.student(school, "section_9a")
    starts = W.YEAR_ENDS + dt.timedelta(days=1)  # any month of the year (FR-DDA-329)
    with tenant_session(school.tenant_id, owner.user_id) as db:
        coming = tenancy.create_academic_year(
            db,
            AcademicYearCreate(
                label=W.year_label(starts),
                starts_on=starts,
                ends_on=dt.date(starts.year + 1, 3, 31),
            ),
        )
        sections = {
            klass: tenancy.create_section(
                db,
                SectionCreate(academic_year_id=coming.id, class_id=school.ids[klass], name=name),
            ).id
            for klass, name in (("class_ix", "A"), ("class_ix", "C"), ("class_x", "A"))
        }
        students.commit_promotion(
            db,
            SW.admin_ctx(school),
            school.ids["year"],
            PromotionCommitIn(to_academic_year_id=coming.id),
        )
        students.withdraw_for_transfer_certificate(
            db, gone, left_on=C.today(), certificate_id=uuid.uuid4()
        )
        tenancy.set_current_academic_year(db, coming.id, expected_version=coming.version)

    # A week into the new year.
    later = starts + dt.timedelta(days=7)
    monkeypatch.setattr(academics, "today_ist", lambda: later)
    register = C.call(
        school,
        school.people["principal"],
        "principal",
        academics.attendance_month,
        sections["class_x"],
        starts.strftime("%Y-%m"),
    )

    assert [s.student.student_id for s in register.students] == [stays]


def test_FR_DDA_244_last_years_month_register_still_lists_the_class(
    make_school: Any, admin_engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The register is the record an inspector asks for. From the day the new year was current,
    the month register of a finished year printed its school days and not one child."""
    school = make_school(admin_engine)
    owner = school.people["owner"]
    child = C.student(school, "section_9a")
    principal = school.people["principal"]
    marked_on = C.today()
    C.call(
        school,
        principal,
        "principal",
        academics.record_attendance,
        school.ids["section_9a"],
        AttendanceWrite(
            entries=[AttendanceEntryIn(student_id=child, on_date=marked_on, status="present")]
        ),
    )
    starts = W.YEAR_ENDS + dt.timedelta(days=1)  # any month of the year (FR-DDA-329)
    with tenant_session(school.tenant_id, owner.user_id) as db:
        coming = tenancy.create_academic_year(
            db,
            AcademicYearCreate(
                label=W.year_label(starts),
                starts_on=starts,
                ends_on=dt.date(starts.year + 1, 3, 31),
            ),
        )
        for klass, name in (("class_ix", "A"), ("class_ix", "C"), ("class_x", "A")):
            tenancy.create_section(
                db,
                SectionCreate(academic_year_id=coming.id, class_id=school.ids[klass], name=name),
            )
        students.commit_promotion(
            db,
            SW.admin_ctx(school),
            school.ids["year"],
            PromotionCommitIn(to_academic_year_id=coming.id),
        )

    def listed() -> list[tuple[uuid.UUID, dict[str, str]]]:
        register = C.call(
            school,
            principal,
            "principal",
            academics.attendance_month,
            school.ids["section_9a"],
            marked_on.strftime("%Y-%m"),
        )
        return [(s.student.student_id, dict(s.days)) for s in register.students]

    expected = [(child, {marked_on.isoformat(): "present"})]
    # Promoted, and the new year not yet the current one.
    assert listed() == expected
    with tenant_session(school.tenant_id, owner.user_id) as db:
        tenancy.set_current_academic_year(db, coming.id, expected_version=coming.version)
    monkeypatch.setattr(academics, "today_ist", lambda: starts + dt.timedelta(days=7))
    assert listed() == expected
