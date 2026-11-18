"""Assessment schemes per class, derived results and printed report cards (FT-03, FT-04; lead
decision D89; FR-MRK-042..FR-MRK-050, FR-RC-001..FR-RC-025; invariants 1, 3, 4, 6, 7, 14).

Synthetic school from ``tests/insights/support.py`` built for this module (class IX: 9A with a1,
a2 and its class teacher ``ct``; 9C with c1 and ``ct9c``). Synthetic data only (invariant 11).
"""

from __future__ import annotations

import sys
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.academics import report_cards
from app.academics import scheme_service as schemes
from app.academics import service as academics
from app.academics import subject_catalogue as catalogue
from app.academics.report_card_schemas import (
    ClassSchemeWrite,
    ExamAssessmentIn,
    RemarkIn,
    RemarksWrite,
    ReportCardSettingsIn,
)
from app.academics.schemas import ExamCreate, ExamUnlockIn, MarkIn, MarksWrite
from app.academics.subject_schemas import SubjectDefaultsIn
from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.redaction import verhoeff_check_digit

pytestmark = pytest.mark.db

S = sys.modules["sos_test_insights_support"]
D = sys.modules.get("sos_test_documents_support") or S.D


class FakeRenderer:
    def __init__(self) -> None:
        self.pages: list[str] = []

    def render(self, html: str) -> bytes:
        self.pages.append(html)
        return bytes(D.pdf())


def _exam_ctx(school: Any) -> Any:
    return S.ctx(school, "exam_coordinator", school.people["exam"])


def _run(school: Any, actor: Any, fn: Any, *args: Any, **kw: Any) -> Any:
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return fn(db, actor, *args, **kw)


@pytest.fixture(scope="module")
def own(world: Any, admin_engine: Engine) -> Any:
    school = S.insights_school(admin_engine)
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        catalogue.add_defaults(
            db,
            principal,
            school.ids["year"],
            SubjectDefaultsIn(class_ids=[school.ids["class_ix"]], board="BSEAP"),
        )
        subjects = catalogue.catalogue(db, principal, school.ids["year"], school.ids["class_ix"])
    for s in subjects.classes[0].subjects:
        school.ids[f"subj_{s.code.lower()}"] = s.id
    days = S.school_days(3)
    exams: dict[str, uuid.UUID] = {}
    for i, key in enumerate(("FA1", "FA2", "SA1")):
        out = _run(
            school,
            _exam_ctx(school),
            academics.create_exam,
            ExamCreate(
                name=f"Synthetic {key} {uuid.uuid4().hex[:4]}",
                held_on=days[i],
                scheme_key="bseap-cce",
                exam_type=key,
            ),
        )
        exams[key] = out.id
    school.ids.update({f"exam_{k.lower()}": v for k, v in exams.items()})
    return school


def _marks(school: Any, exam_key: str, values: dict[str, tuple[float | None, float]]) -> None:
    entries = [
        MarkIn(
            student_id=school.ids[student],
            subject="Mathematics",
            subject_id=school.ids["subj_mat"],
            max_marks=Decimal(str(mx)),
            marks=None if m is None else Decimal(str(m)),
            absent=m is None,
        )
        for student, (m, mx) in values.items()
    ]
    _run(
        school,
        S.principal_ctx(school),
        academics.record_marks,
        school.ids["section_9a"],
        school.ids[f"exam_{exam_key.lower()}"],
        MarksWrite(entries=entries),
    )


def _set_scheme(school: Any, weights: dict[str, int] | None = None) -> Any:
    return _run(
        school,
        _exam_ctx(school),
        schemes.set_class_scheme,
        school.ids["year"],
        school.ids["class_ix"],
        ClassSchemeWrite(scheme_key="bseap-cce", weights=weights),
        expected_version=None,
    )


def _results(school: Any, actor: Any | None = None, period: str = "T1") -> Any:
    actor = actor or S.principal_ctx(school)
    with tenant_session(school.tenant_id, actor.user_id) as db:
        from app.tenancy import service as tenancy

        section = tenancy.get_section(db, school.ids["section_9a"])
        return academics.results_of_section(db, actor, section, period)


def _pct(out: Any, student_id: uuid.UUID, subject_id: uuid.UUID) -> Decimal | None:
    row = next(s for s in out.students if s.student.student_id == student_id)
    found = next((r for r in row.results if r.subject_id == subject_id), None)
    return None if found is None else found.percent


def _lock_all(school: Any) -> None:
    for key in ("fa1", "fa2", "sa1"):
        exam_id = school.ids[f"exam_{key}"]
        with tenant_session(school.tenant_id, school.people["exam"].user_id) as db:
            exam = academics.list_exams(db, _exam_ctx(school))
        if next(e for e in exam if e.id == exam_id).locked:
            continue
        _run(school, _exam_ctx(school), academics.lock_exam, exam_id)


# --- FT-03 schemes and results ------------------------------------------------------------------


def test_FR_MRK_042_scheme_choice_is_bounded_and_audited(own: Any, admin_engine: Engine) -> None:
    with pytest.raises(ValidationFailed) as err:
        _set_scheme(own, {"formative": 10, "summative": 90})
    assert {e["code"] for e in err.value.errors} == {"weight_out_of_bounds"}
    with pytest.raises(ValidationFailed) as err:
        _run(
            own,
            _exam_ctx(own),
            schemes.set_class_scheme,
            own.ids["year"],
            own.ids["class_ix"],
            ClassSchemeWrite(scheme_key="no-such-scheme"),
            expected_version=None,
        )
    assert err.value.errors[0]["code"] == "unknown_scheme"
    out = _set_scheme(own)
    assert out.scheme_key == "bseap-cce"
    assert out.weights == {"formative": 20, "summative": 80}
    with pytest.raises(PreconditionFailed):
        _run(
            own,
            _exam_ctx(own),
            schemes.set_class_scheme,
            own.ids["year"],
            own.ids["class_ix"],
            ClassSchemeWrite(scheme_key="bseap-cce"),
            expected_version=out.version + 5,
        )
    listed = _run(own, _exam_ctx(own), schemes.class_schemes, own.ids["year"])
    ix = next(c for c in listed.classes if c.class_id == own.ids["class_ix"])
    assert ix.scheme_key == "bseap-cce"
    assert "bseap-cce" in ix.suggested
    with admin_engine.connect() as c:
        n: Any = c.execute(
            text(
                "SELECT count(*) FROM audit.events WHERE tenant_id = :t "
                "AND action = 'assessment_scheme.set'"
            ),
            {"t": own.tenant_id},
        ).scalar_one()
    assert n >= 1


def test_FR_MRK_048_exam_type_is_unique_per_year_and_tag_comes_from_scheme(own: Any) -> None:
    with pytest.raises(ValidationFailed) as err:
        _run(
            own,
            _exam_ctx(own),
            academics.create_exam,
            ExamCreate(
                name="Synthetic FA1 again",
                held_on=S.school_days(1)[0],
                scheme_key="bseap-cce",
                exam_type="FA1",
            ),
        )
    assert err.value.errors[0]["code"] == "exam_type_taken"
    exams = _run(own, _exam_ctx(own), academics.list_exams)
    fa1 = next(e for e in exams if e.id == own.ids["exam_fa1"])
    assert (fa1.term, fa1.component) == ("T1", "formative")
    with pytest.raises(ValidationFailed) as err:
        _run(
            own,
            _exam_ctx(own),
            academics.set_exam_assessment,
            own.ids["exam_fa1"],
            ExamAssessmentIn(scheme_key="bseap-cce", exam_type="ZZ9"),
        )
    assert err.value.errors[0]["code"] == "unknown_exam_type"


def test_FR_MRK_045_results_follow_every_mark_change(own: Any, admin_engine: Engine) -> None:
    _set_scheme(own)
    _marks(own, "FA1", {"a1": (15, 20), "a2": (None, 20)})
    _marks(own, "FA2", {"a1": (17, 20), "a2": (10, 20)})
    _marks(own, "SA1", {"a1": (60, 80), "a2": (40, 80)})
    out = _results(own)
    assert out.scheme_key == "bseap-cce"
    assert _pct(out, own.ids["a1"], own.ids["subj_mat"]) == Decimal("76.00")
    # a2: FA1 absent is left out (FR-MRK-005): formative = 50, 0.2*50 + 0.8*50 = 50
    assert _pct(out, own.ids["a2"], own.ids["subj_mat"]) == Decimal("50.00")
    a1 = next(s for s in out.students if s.student.student_id == own.ids["a1"])
    assert a1.results[0].grade == "B1"
    assert {e.exam_type for e in out.exams} == {"FA1", "FA2", "SA1"}
    _marks(own, "SA1", {"a1": (80, 80)})
    assert _pct(_results(own), own.ids["a1"], own.ids["subj_mat"]) == Decimal("96.00")
    # school weights move the result in the same transaction as the scheme change
    _set_scheme(own, {"formative": 50, "summative": 50})
    assert _pct(_results(own), own.ids["a1"], own.ids["subj_mat"]) == Decimal("90.00")
    _set_scheme(own)
    _marks(own, "SA1", {"a1": (60, 80)})
    assert _pct(_results(own), own.ids["a1"], own.ids["subj_mat"]) == Decimal("76.00")
    with admin_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT period, percent FROM sis.subject_results WHERE tenant_id = :t "
                "AND student_id = :s ORDER BY period"
            ),
            {"t": own.tenant_id, "s": own.ids["a1"]},
        ).all()
    assert {r.period for r in rows} == {"T1", "annual"}


def test_FR_MRK_047_results_reach_class_teacher_only_for_own_section(own: Any) -> None:
    out = _results(own, S.ct_ctx(own))
    assert len(out.students) == 2
    other = S.ct_ctx(own, "ct9c", "section_9c")
    with tenant_session(own.tenant_id, other.user_id) as db:
        from app.tenancy import service as tenancy

        section = tenancy.get_section(db, own.ids["section_9a"])
        assert not schemes.can_read_results(other, section)


def test_FR_MRK_050_results_are_never_typed(own: Any) -> None:
    from sqlalchemy.exc import ProgrammingError

    with (
        pytest.raises(ProgrammingError, match="permission denied"),
        tenant_session(own.tenant_id) as db,
    ):
        db.execute(text("UPDATE sis.subject_results SET student_id = student_id"))


# --- FT-04 remarks --------------------------------------------------------------------------------


def _aadhaar() -> str:
    digits = "23456789012"
    return digits + str(verhoeff_check_digit(digits))


def test_FR_RC_008_remarks_are_typed_bounded_and_aadhaar_checked(own: Any) -> None:
    ct = S.ct_ctx(own)
    with pytest.raises(ValidationFailed) as err:
        _run(
            own,
            ct,
            report_cards.save_remarks,
            own.ids["section_9a"],
            RemarksWrite(
                period="T1", entries=[RemarkIn(student_id=own.ids["a1"], remark=f"x {_aadhaar()}")]
            ),
        )
    assert err.value.errors[0]["code"] == "aadhaar_full_number_rejected"
    with pytest.raises(ValidationFailed) as err:
        _run(
            own,
            ct,
            report_cards.save_remarks,
            own.ids["section_9a"],
            RemarksWrite(
                period="T1", entries=[RemarkIn(student_id=own.ids["a1"], remark="x" * 301)]
            ),
        )
    assert err.value.errors[0]["code"] == "remark_too_long"
    with pytest.raises(ValidationFailed) as err:
        _run(
            own,
            ct,
            report_cards.save_remarks,
            own.ids["section_9a"],
            RemarksWrite(period="T1", entries=[RemarkIn(student_id=own.ids["c1"], remark="Good")]),
        )
    assert err.value.errors[0]["code"] == "not_in_section"
    out = _run(
        own,
        ct,
        report_cards.save_remarks,
        own.ids["section_9a"],
        RemarksWrite(
            period="T1",
            entries=[
                RemarkIn(student_id=own.ids["a1"], remark="Works steadily.", expected_version=0),
                RemarkIn(student_id=own.ids["a2"], remark="Needs practice in algebra."),
            ],
        ),
    )
    assert (out.saved, out.removed) == (2, 0)
    listed = _run(own, ct, report_cards.remarks, own.ids["section_9a"], "T1")
    a1 = next(r for r in listed.students if r.student.student_id == own.ids["a1"])
    assert a1.remark == "Works steadily."
    assert a1.version == 1
    with pytest.raises(PreconditionFailed):
        _run(
            own,
            ct,
            report_cards.save_remarks,
            own.ids["section_9a"],
            RemarksWrite(
                period="T1",
                entries=[RemarkIn(student_id=own.ids["a1"], remark="Changed", expected_version=0)],
            ),
        )
    # another section's class teacher does not see the section
    with pytest.raises(NotFound):
        _run(
            own,
            S.ct_ctx(own, "ct9c", "section_9c"),
            report_cards.remarks,
            own.ids["section_9a"],
            "T1",
        )


# --- FT-04 batches --------------------------------------------------------------------------------


def test_FR_RC_011_generation_needs_locked_exams(own: Any) -> None:
    _set_scheme(own)
    _marks(own, "SA1", {"a1": (60, 80)})
    ready = _run(own, _exam_ctx(own), report_cards.readiness, own.ids["section_9a"], "T1")
    assert ready.unlocked_exam_ids
    assert not ready.ready
    with pytest.raises(Conflict) as err:
        _run(own, _exam_ctx(own), report_cards.generate, own.ids["section_9a"], "T1")
    assert err.value.code == "exams_not_locked"
    _lock_all(own)
    ready = _run(own, _exam_ctx(own), report_cards.readiness, own.ids["section_9a"], "T1")
    assert ready.ready
    assert ready.remarks_written == 2


def test_FR_RC_013_generate_approve_render_and_regenerate(own: Any, admin_engine: Engine) -> None:
    _lock_all(own)
    batch = _run(own, _exam_ctx(own), report_cards.generate, own.ids["section_9a"], "T1")
    assert batch.status == "pending_approval"
    assert batch.cards == 2
    assert batch.print_rank is False
    page = _run(own, S.ct_ctx(own), report_cards.batch_print_page, batch.id)
    assert "DRAFT" in page
    assert "Works steadily." in page
    assert "Mathematics" in page
    assert "Rank in section" not in page
    # remarks cannot change behind an approved batch; nothing renders before approval
    card_id = batch.items[0].id
    with pytest.raises(Conflict):
        _run(own, _exam_ctx(own), report_cards.retry_render, card_id)
    approved = _run(
        own,
        S.principal_ctx(own),
        report_cards.approve,
        batch.id,
        expected_version=batch.version,
    )
    assert approved.status == "approved"
    assert {c.pdf_status for c in approved.items} == {"queued"}
    with pytest.raises(Conflict) as err:
        _run(
            own,
            S.ct_ctx(own),
            report_cards.save_remarks,
            own.ids["section_9a"],
            RemarksWrite(period="T1", entries=[RemarkIn(student_id=own.ids["a1"], remark="Late")]),
        )
    assert err.value.code == "report_cards_approved"
    renderer = FakeRenderer()
    S.install()
    for item in approved.items:
        assert (
            report_cards.render_pdf(
                own.tenant_id, item.id, own.people["exam"].user_id, renderer=renderer
            )
            == "ready"
        )
        # idempotent
        assert (
            report_cards.render_pdf(
                own.tenant_id, item.id, own.people["exam"].user_id, renderer=renderer
            )
            == "ready"
        )
    assert len(renderer.pages) == 2
    assert "DRAFT" not in renderer.pages[0]
    with admin_engine.connect() as c:
        doc_id: Any = c.execute(
            text("SELECT document_id FROM sis.report_cards WHERE id = :i"), {"i": card_id}
        ).scalar_one()
        purpose: Any = c.execute(
            text("SELECT purpose FROM kb.documents WHERE id = :d"), {"d": doc_id}
        ).scalar_one()
    assert purpose == "report_card"
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE kb.document_versions SET status = 'ready' WHERE document_id = :d"),
            {"d": doc_id},
        )
    link = _run(own, S.ct_ctx(own), report_cards.download_url, card_id)
    assert link.filename.endswith(".pdf")
    # regenerate: back to approval, then a new version of the same document
    again = _run(own, _exam_ctx(own), report_cards.generate, own.ids["section_9a"], "T1")
    assert again.generation == 2
    assert again.status == "pending_approval"
    with pytest.raises(Conflict):
        _run(own, S.ct_ctx(own), report_cards.download_url, card_id)
    approved = _run(
        own, S.principal_ctx(own), report_cards.approve, again.id, expected_version=None
    )
    for item in approved.items:
        report_cards.render_pdf(
            own.tenant_id, item.id, own.people["exam"].user_id, renderer=renderer
        )
    with admin_engine.connect() as c:
        versions: Any = c.execute(
            text("SELECT count(*) FROM kb.document_versions WHERE document_id = :d"), {"d": doc_id}
        ).scalar_one()
        same_doc: Any = c.execute(
            text("SELECT document_id FROM sis.report_cards WHERE id = :i"), {"i": card_id}
        ).scalar_one()
    assert versions == 2
    assert same_doc == doc_id
    with pytest.raises(Conflict) as err:
        _run(own, S.principal_ctx(own), report_cards.approve, again.id, expected_version=None)
    assert err.value.code == "already_approved"


def test_FR_RC_016_unlocked_after_generation_blocks_approval(own: Any) -> None:
    _lock_all(own)
    batch = _run(own, _exam_ctx(own), report_cards.generate, own.ids["section_9a"], "T1")
    _run(
        own,
        S.principal_ctx(own),
        academics.unlock_exam,
        own.ids["exam_sa1"],
        ExamUnlockIn(reason="Synthetic re-totalling of one paper"),
    )
    with pytest.raises(Conflict) as err:
        _run(own, S.principal_ctx(own), report_cards.approve, batch.id, expected_version=None)
    assert err.value.code == "exams_not_locked"
    _lock_all(own)


def test_FR_RC_004_rank_only_when_the_school_turns_it_on(own: Any) -> None:
    _lock_all(own)
    settings = _run(
        own,
        S.principal_ctx(own),
        report_cards.set_settings,
        ReportCardSettingsIn(print_rank=True),
        expected_version=None,
    )
    assert settings.print_rank is True
    batch = _run(own, _exam_ctx(own), report_cards.generate, own.ids["section_9a"], "T1")
    assert batch.print_rank is True
    page = _run(own, _exam_ctx(own), report_cards.batch_print_page, batch.id)
    assert "Rank in section:</strong> 1 of 2" in page
    _run(
        own,
        S.principal_ctx(own),
        report_cards.set_settings,
        ReportCardSettingsIn(print_rank=False),
        expected_version=settings.version,
    )
    with pytest.raises(ValidationFailed) as err:
        _run(
            own,
            S.principal_ctx(own),
            report_cards.set_settings,
            ReportCardSettingsIn(logo_document_id=uuid.uuid4()),
            expected_version=None,
        )
    assert err.value.errors[0]["code"] == "logo_not_found"


def test_FR_RC_020_batches_and_cards_outside_reach_are_404(own: Any) -> None:
    other = S.ct_ctx(own, "ct9c", "section_9c")
    listed = _run(own, other, report_cards.list_batches, None)
    assert listed.batches == []
    mine = _run(own, S.ct_ctx(own), report_cards.list_batches, None)
    assert mine.batches
    batch_id = mine.batches[0].id
    with pytest.raises(NotFound):
        _run(own, other, report_cards.get_batch, batch_id)
    with pytest.raises(NotFound):
        _run(own, other, report_cards.batch_print_page, batch_id)
    detail = _run(own, S.ct_ctx(own), report_cards.get_batch, batch_id)
    with pytest.raises(NotFound):
        _run(own, other, report_cards.card_print_page, detail.items[0].id)


def test_FR_RC_025_report_card_data_service_api(own: Any) -> None:
    with tenant_session(own.tenant_id, own.people["exam"].user_id) as db:
        data = academics.report_card_data(db, own.ids["a1"], own.ids["section_9a"], "T1")
        missing = academics.report_card_data(db, own.ids["c1"], own.ids["section_9a"], "T1")
    assert data is not None
    assert missing is None
    assert data.scheme_key == "bseap-cce"
    assert [c.key for c in data.columns] == ["FA1", "FA2", "SA1"]
    maths = next(s for s in data.subjects if s.code == "MAT")
    assert maths.cells == ["15/20", "17/20", "60/80"]
    assert maths.grade == "B1"
    assert data.rank is None


def test_FR_RC_001_export_lists_the_new_tables(own: Any) -> None:
    with tenant_session(own.tenant_id) as db:
        names = {t.name for t in academics.export_records(db)}
    assert {
        "class_schemes",
        "subject_results",
        "report_card_settings",
        "report_card_remarks",
        "report_card_batches",
        "report_cards",
    } <= names


def test_FR_MRK_005_card_figures_round_half_up_like_the_marks_grid() -> None:
    """Q1: a stored 72.25 % shows as 72.3 on the card, as ``percent_of`` rounds it on the
    marks grid (one decimal, half up); never 72.2 (banker's rounding)."""
    from app.academics import report_card_templates as templates

    assert report_cards._fmt(Decimal("72.25")) == "72.3"
    assert report_cards._fmt(Decimal("72.05")) == "72.1"
    assert report_cards._fmt(Decimal("40.00")) == "40"
    assert templates._pct(Decimal("72.25")) == "72.3"
    assert templates._pct(Decimal("88.45")) == "88.5"
    assert academics.percent_of([(Decimal("28.9"), Decimal("40"), False)]) == 72.3
