"""Certificates when the school turns to the next year (wave 2, D117). Synthetic data only."""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest

from app.academics import service as academics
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
    starts = dt.date(W.YEAR_STARTS.year + 1, 6, 1)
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
    starts = dt.date(W.YEAR_STARTS.year + 1, 6, 1)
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
