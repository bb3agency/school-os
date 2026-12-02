"""Subject catalogue, subject-teacher allocations and marks entry, free-text mapping (FT-02;
lead decision D88; ADR-0060; FR-MRK-026..FR-MRK-040; invariants 1, 3, 7).

Synthetic school from ``tests/insights/support.py`` built for this module (class IX: 9A, 9C;
class X: 10A; ``teacher`` holds the teacher role). Synthetic data only (invariant 11).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.academics import service as academics
from app.academics import subject_catalogue as catalogue
from app.academics.schemas import ExamCreate, MarkIn, MarksWrite, SheetIn
from app.academics.sheets import normalise_header
from app.academics.subject_schemas import (
    AllocationIn,
    SectionAllocationsWrite,
    SubjectCreate,
    SubjectDefaultsIn,
    SubjectMappingConfirm,
    SubjectMappingIn,
    SubjectUpdate,
)
from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed

pytestmark = pytest.mark.db


def _support() -> Any:
    import sys

    return sys.modules["sos_test_insights_support"]


S = _support()


@pytest.fixture(scope="module")
def own(world: Any, admin_engine: Engine) -> Any:
    school = S.insights_school(admin_engine)
    school.people["teacher2"] = S.W.add_member(
        admin_engine, school.tenant_id, ["teacher"], display_name="Synthetic Teacher Lakshmi"
    )
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        out = catalogue.add_defaults(
            db,
            principal,
            school.ids["year"],
            SubjectDefaultsIn(class_ids=[school.ids["class_ix"]], board="BSEAP"),
        )
        assert out.added == 7
        subjects = catalogue.catalogue(db, principal, school.ids["year"], school.ids["class_ix"])
    by_code = {s.code: s.id for s in subjects.classes[0].subjects}
    school.ids.update({f"subj_{code.lower()}": sid for code, sid in by_code.items()})
    with tenant_session(school.tenant_id, principal.user_id) as db:
        catalogue.set_section_allocations(
            db,
            principal,
            school.ids["section_9a"],
            SectionAllocationsWrite(
                allocations=[
                    AllocationIn(
                        subject_id=school.ids["subj_mat"],
                        membership_id=school.people["teacher"].membership_id,
                    ),
                    AllocationIn(
                        subject_id=school.ids["subj_eng"],
                        membership_id=school.people["teacher2"].membership_id,
                    ),
                ]
            ),
        )
    return school


def _exam(school: Any) -> uuid.UUID:
    actor = S.principal_ctx(school)
    with tenant_session(school.tenant_id, actor.user_id) as db:
        out = academics.create_exam(
            db,
            actor,
            ExamCreate(name=f"Synthetic SA {uuid.uuid4().hex[:6]}", held_on=S.school_days(1)[0]),
        )
    return out.id


def _teacher(school: Any, key: str = "teacher") -> Any:
    # No membership scopes: the school scope a ctx gets by default must NOT widen the subject
    # permissions (ADR-0060).
    return S.ctx(school, "teacher", school.people[key])


def _write(
    school: Any,
    actor: Any,
    exam_id: uuid.UUID,
    entries: list[MarkIn],
    section_key: str = "section_9a",
) -> Any:
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return academics.record_marks(
            db, actor, school.ids[section_key], exam_id, MarksWrite(entries=entries)
        )


def _mark(school: Any, subject: str, marks: float, key: str = "a1", **kw: Any) -> MarkIn:
    return MarkIn(
        student_id=school.ids[key], subject=subject, max_marks=Decimal(100), marks=marks, **kw
    )


def _grid(school: Any, actor: Any, exam_id: uuid.UUID, section_key: str = "section_9a") -> Any:
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return academics.section_marks(db, actor, school.ids[section_key], exam_id)


def _codes(err: pytest.ExceptionInfo[ValidationFailed]) -> list[str]:
    return [e["code"] for e in err.value.errors]


def _events(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    with admin.connect() as c:
        return [
            dict(r._mapping)
            for r in c.execute(
                text(
                    "SELECT resource_id, summary FROM audit.events "
                    "WHERE tenant_id = :t AND action = :a ORDER BY seq"
                ),
                {"t": tenant_id, "a": action},
            )
        ]


# --- defaults (FR-MRK-027) ------------------------------------------------------------------------


def test_FR_MRK_027_defaults_are_unverified_and_well_formed() -> None:
    defaults = catalogue.load_defaults()
    assert defaults.verified is False
    assert set(defaults.boards) == {"BSEAP", "CBSE", "CISCE"}
    for board in defaults.boards.values():
        seen_classes: set[str] = set()
        for stage in board.stages:
            assert not seen_classes & set(stage.classes), "a class is in two stages"
            seen_classes |= set(stage.classes)
            keys = [normalise_header(s.code) for s in stage.subjects]
            keys += [normalise_header(s.name) for s in stage.subjects]
            assert len(keys) == len(set(keys)), "codes and names of a class must be distinct"


def test_FR_MRK_027_defaults_never_overwrite_and_repeat_adds_nothing(
    own: Any, admin_engine: Engine
) -> None:
    principal = S.principal_ctx(own)
    with tenant_session(own.tenant_id, principal.user_id) as db:
        again = catalogue.add_defaults(
            db,
            principal,
            own.ids["year"],
            SubjectDefaultsIn(class_ids=[own.ids["class_ix"]], board="BSEAP"),
        )
    assert again.added == 0
    assert again.verified is False
    event = _events(admin_engine, own.tenant_id, "subject.defaults_added")[0]
    assert event["summary"]["added"] == 7


def test_FR_MRK_027_class_without_a_known_board_is_skipped(own: Any) -> None:
    principal = S.principal_ctx(own)
    with tenant_session(own.tenant_id, principal.user_id) as db:
        out = catalogue.add_defaults(
            db, principal, own.ids["year"], SubjectDefaultsIn(class_ids=[own.ids["class_x"]])
        )
    # The synthetic school has no board set, so class X's board is unknown.
    assert out.added == 0
    assert out.skipped_no_board == 1


# --- catalogue (FR-MRK-026, 028, 029) -------------------------------------------------------------


def test_FR_MRK_026_catalogue_lists_subjects_per_class(own: Any) -> None:
    teacher = _teacher(own)
    with tenant_session(own.tenant_id, teacher.user_id) as db:
        out = catalogue.catalogue(db, teacher, own.ids["year"])
    ix = next(c for c in out.classes if c.class_id == own.ids["class_ix"])
    assert [s.code for s in ix.subjects][:3] == ["TEL", "HIN", "ENG"]
    assert all(s.source == "default" for s in ix.subjects)
    assert out.defaults_verified is False


def test_FR_MRK_028_names_and_codes_are_distinct_per_class(own: Any) -> None:
    principal = S.principal_ctx(own)
    for body, code in (
        (
            SubjectCreate(class_id=own.ids["class_ix"], code="mat", name="Maths II"),
            "subject_code_taken",
        ),
        (
            SubjectCreate(class_id=own.ids["class_ix"], code="MATH", name="mathematics"),
            "subject_name_taken",
        ),
        (SubjectCreate(class_id=own.ids["class_ix"], code="XX", name="Eng"), "subject_name_taken"),
        (SubjectCreate(class_id=uuid.uuid4(), code="ART", name="Art"), "unknown_class"),
    ):
        with (
            tenant_session(own.tenant_id, principal.user_id) as db,
            pytest.raises(ValidationFailed) as err,
        ):
            catalogue.add_subject(db, principal, own.ids["year"], body)
        assert code in _codes(err)


def test_FR_MRK_028_add_and_retire_a_school_subject(own: Any, admin_engine: Engine) -> None:
    principal = S.principal_ctx(own)
    with tenant_session(own.tenant_id, principal.user_id) as db:
        art = catalogue.add_subject(
            db,
            principal,
            own.ids["year"],
            SubjectCreate(
                class_id=own.ids["class_x"], code="art", name="Art Education", optional=True
            ),
        )
    assert art.code == "ART"
    assert art.source == "school"
    with tenant_session(own.tenant_id, principal.user_id) as db:
        renamed = catalogue.update_subject(
            db,
            principal,
            art.id,
            SubjectUpdate(name="Art", retired=True),
            expected_version=art.version,
        )
    assert renamed.name == "Art"
    assert renamed.retired is True
    with tenant_session(own.tenant_id, principal.user_id) as db, pytest.raises(PreconditionFailed):
        catalogue.update_subject(
            db, principal, art.id, SubjectUpdate(position=5), expected_version=art.version
        )
    event = _events(admin_engine, own.tenant_id, "subject.updated")[-1]
    assert event["summary"]["fields"] == ["name", "retired_at"]


def test_FR_MRK_029_code_and_name_are_fixed_once_marks_use_the_subject(own: Any) -> None:
    exam_id = _exam(own)
    _write(own, S.principal_ctx(own), exam_id, [_mark(own, "Social Studies", 40)])
    principal = S.principal_ctx(own)
    with tenant_session(own.tenant_id, principal.user_id) as db, pytest.raises(Conflict) as err:
        catalogue.update_subject(
            db, principal, own.ids["subj_soc"], SubjectUpdate(name="Social"), expected_version=None
        )
    assert err.value.code == "subject_in_use"
    with tenant_session(own.tenant_id, principal.user_id) as db:
        out = catalogue.update_subject(
            db,
            principal,
            own.ids["subj_soc"],
            SubjectUpdate(max_marks=Decimal(80)),
            expected_version=None,
        )
    assert out.max_marks == Decimal(80)
    assert out.in_use is True


# --- allocations (FR-MRK-030, 031) ----------------------------------------------------------------


def test_FR_MRK_030_allocation_lists_teachers_and_pairs(own: Any) -> None:
    principal = S.principal_ctx(own)
    with tenant_session(own.tenant_id, principal.user_id) as db:
        teachers = catalogue.teachers(db, principal)
        section = catalogue.section_allocations(db, principal, own.ids["section_9a"])
    members = {t.membership_id for t in teachers.teachers}
    assert own.people["teacher"].membership_id in members
    assert own.people["ct"].membership_id not in members  # no marks.subject.record
    pairs = {(a.subject_id, a.membership_id) for a in section.allocations}
    assert (own.ids["subj_mat"], own.people["teacher"].membership_id) in pairs
    assert section.section.label == "IX-A"


def test_FR_MRK_031_allocation_refuses_bad_pairs(own: Any, admin_engine: Engine) -> None:
    principal = S.principal_ctx(own)
    with tenant_session(own.tenant_id, principal.user_id) as db:
        x_subject = catalogue.add_subject(
            db,
            principal,
            own.ids["year"],
            SubjectCreate(class_id=own.ids["class_x"], code="MAT", name="Mathematics"),
        )
    body = SectionAllocationsWrite(
        allocations=[
            AllocationIn(
                subject_id=x_subject.id, membership_id=own.people["teacher"].membership_id
            ),
            AllocationIn(
                subject_id=own.ids["subj_tel"], membership_id=own.people["ct"].membership_id
            ),
        ]
    )
    with (
        tenant_session(own.tenant_id, principal.user_id) as db,
        pytest.raises(ValidationFailed) as err,
    ):
        catalogue.set_section_allocations(db, principal, own.ids["section_9a"], body)
    assert _codes(err) == ["unknown_subject", "not_a_subject_teacher"]
    events = _events(admin_engine, own.tenant_id, "subject.allocations_set")
    assert events[0]["summary"] == {"added": 2, "removed": 0, "total": 2}


def test_FR_MRK_034_my_allocations(own: Any) -> None:
    teacher = _teacher(own)
    with tenant_session(own.tenant_id, teacher.user_id) as db:
        mine = catalogue.my_allocations(db, teacher)
    assert [(a.section.label, a.subject.code) for a in mine.allocations] == [("IX-A", "MAT")]


# --- subject-teacher marks (FR-MRK-032..035; ADR-0060) --------------------------------------------


def test_FR_MRK_032_subject_teacher_records_only_allocated_subjects(
    own: Any, admin_engine: Engine
) -> None:
    exam_id = _exam(own)
    teacher = _teacher(own)
    out = _write(
        own, teacher, exam_id, [_mark(own, "mat", 71), _mark(own, "MATHEMATICS", 60, "a2")]
    )
    assert out.written == 2
    with admin_engine.connect() as c:
        rows = c.execute(
            text("SELECT subject, subject_id FROM sis.exam_marks WHERE exam_id = :e"),
            {"e": exam_id},
        ).all()
    # The code and the name (any case) both name the catalogue subject.
    assert {(r.subject, r.subject_id) for r in rows} == {("Mathematics", own.ids["subj_mat"])}


def test_FR_MRK_032_subject_teacher_cannot_write_another_subject(own: Any) -> None:
    exam_id = _exam(own)
    teacher = _teacher(own)
    for entry in (
        _mark(own, "English", 50),
        _mark(own, "Maths", 50),  # not a catalogue subject: never guessed
        _mark(own, "x", 50, subject_id=own.ids["subj_eng"]),
    ):
        with pytest.raises(ValidationFailed) as err:
            _write(own, teacher, exam_id, [entry])
        assert _codes(err) == ["subject_not_allocated"]


def test_FR_MRK_032_subject_teacher_cannot_reach_another_section(own: Any) -> None:
    exam_id = _exam(own)
    teacher = _teacher(own)
    for section_key in ("section_9c", "section_10a"):
        with pytest.raises(NotFound):
            _write(own, teacher, exam_id, [_mark(own, "MAT", 50, "c1")], section_key)
        with pytest.raises(NotFound):
            _grid(own, teacher, exam_id, section_key)


def test_FR_MRK_033_grid_shows_only_allocated_columns(own: Any) -> None:
    exam_id = _exam(own)
    _write(
        own,
        S.principal_ctx(own),
        exam_id,
        [_mark(own, "Mathematics", 80), _mark(own, "English", 30), _mark(own, "Telugu", 90)],
    )
    teacher = _teacher(own)
    grid = _grid(own, teacher, exam_id)
    assert grid.subject_scope == "allocated"
    assert [c.subject for c in grid.columns] == ["Mathematics"]
    a1 = next(s for s in grid.students if s.student.student_id == own.ids["a1"])
    assert [m.subject for m in a1.marks] == ["Mathematics"]
    assert a1.percent is None
    assert {s.student.student_id for s in grid.students} == {own.ids["a1"], own.ids["a2"]}
    full = _grid(own, S.ct_ctx(own), exam_id)
    assert full.subject_scope == "all"
    assert [c.code for c in full.columns][:3] == ["TEL", "HIN", "ENG"]
    full_a1 = next(s for s in full.students if s.student.student_id == own.ids["a1"])
    assert full_a1.percent == pytest.approx(66.7)


def test_FR_MRK_033_history_shows_only_allocated_subjects(own: Any) -> None:
    exam_id = _exam(own)
    principal = S.principal_ctx(own)
    _write(own, principal, exam_id, [_mark(own, "Mathematics", 80), _mark(own, "English", 30)])
    _write(own, principal, exam_id, [_mark(own, "Mathematics", 81), _mark(own, "English", 31)])
    teacher = _teacher(own)
    with tenant_session(own.tenant_id, teacher.user_id) as db:
        history = academics.marks_history(db, teacher, own.ids["section_9a"], exam_id)
    assert [c.subject for c in history.changes] == ["Mathematics"]


def test_FR_MRK_033_history_limit_counts_the_teachers_own_subjects(
    own: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A2-1: the newest ``HISTORY_LIMIT`` changes are taken among the subject teacher's papers;
    later changes of other subjects never push theirs out of the list."""
    exam_id = _exam(own)
    principal = S.principal_ctx(own)
    _write(own, principal, exam_id, [_mark(own, "Mathematics", 80), _mark(own, "English", 30)])
    _write(own, principal, exam_id, [_mark(own, "Mathematics", 81)])
    for value in (31, 32, 33):
        _write(own, principal, exam_id, [_mark(own, "English", value)])
    monkeypatch.setattr(academics, "HISTORY_LIMIT", 2)
    teacher = _teacher(own)
    with tenant_session(own.tenant_id, teacher.user_id) as db:
        history = academics.marks_history(db, teacher, own.ids["section_9a"], exam_id)
    assert [c.subject for c in history.changes] == ["Mathematics"]
    with tenant_session(own.tenant_id, principal.user_id) as db:
        full = academics.marks_history(db, principal, own.ids["section_9a"], exam_id)
    assert [c.new_marks for c in full.changes] == [33, 32]


def test_FR_MRK_035_lock_and_expected_version_still_apply(own: Any) -> None:
    exam_id = _exam(own)
    teacher = _teacher(own)
    _write(own, teacher, exam_id, [_mark(own, "MAT", 50)])
    with pytest.raises(PreconditionFailed) as stale:
        _write(own, teacher, exam_id, [_mark(own, "MAT", 51, expected_version=0)])
    assert stale.value.code == "marks_changed"
    exam_ctx = S.ctx(own, "exam_coordinator", own.people["exam"])
    with tenant_session(own.tenant_id, exam_ctx.user_id) as db:
        academics.lock_exam(db, exam_ctx, exam_id)
    with pytest.raises(Conflict) as locked:
        _write(own, teacher, exam_id, [_mark(own, "MAT", 52)])
    assert locked.value.code == "exam_locked"


def test_FR_MRK_032_class_teacher_unchanged_but_new_papers_need_the_catalogue(own: Any) -> None:
    exam_id = _exam(own)
    ct = S.ct_ctx(own)
    assert _write(own, ct, exam_id, [_mark(own, "MAT", 40), _mark(own, "eng", 41)]).written == 2
    with pytest.raises(ValidationFailed) as err:
        _write(own, ct, exam_id, [_mark(own, "Drawing", 40)])
    assert _codes(err) == ["unknown_subject"]
    grid = _grid(own, ct, exam_id)
    a1 = next(s for s in grid.students if s.student.student_id == own.ids["a1"])
    assert sorted(m.subject for m in a1.marks) == ["English", "Mathematics"]


# --- sheets (FR-MRK-038) --------------------------------------------------------------------------


def test_FR_MRK_038_sheet_headers_map_to_the_catalogue(own: Any, admin_engine: Engine) -> None:
    exam_id = _exam(own)
    doc = S.sheet_document(
        admin_engine,
        own,
        b"Adm No,maths,ENG,Social Studys\nMax marks,100,100,100\nSYN-A1,40,50,60\n",
        uploader="principal",
    )
    out = academics.preview_marks_sheet(
        S.principal_ctx(own), own.ids["section_9a"], exam_id, SheetIn(document_id=doc)
    )
    assert out.subjects == ["English"]
    assert {(e.subject, e.subject_id) for e in out.entries} == {("English", own.ids["subj_eng"])}
    issues = {(i.column, i.code, i.hint) for i in out.issues}
    assert (2, "unknown_subject", "Mathematics") in issues
    assert (4, "unknown_subject", "Social Studies") in issues


# --- free-text mapping (FR-MRK-036, 037) ----------------------------------------------------------


def _free_text_papers(admin: Engine, school: Any, exam_id: uuid.UUID, subject: str) -> None:
    """Papers typed before the catalogue existed (inserted as the old code stored them)."""
    with admin.begin() as c:
        for key in ("a1", "a2"):
            c.execute(
                text(
                    "INSERT INTO sis.exam_marks (id, tenant_id, exam_id, student_id, section_id, "
                    "subject, max_marks, marks, recorded_by) VALUES (:i, :t, :e, :s, :sec, :subj, "
                    "100, 33, :u)"
                ),
                {
                    "i": uuid.uuid4(),
                    "t": school.tenant_id,
                    "e": exam_id,
                    "s": school.ids[key],
                    "sec": school.ids["section_9a"],
                    "subj": subject,
                    "u": school.people["principal"].user_id,
                },
            )


def test_FR_MRK_036_037_mapping_preview_confirm_and_audit(own: Any, admin_engine: Engine) -> None:
    exam_id = _exam(own)
    _free_text_papers(admin_engine, own, exam_id, "Biology")
    principal = S.principal_ctx(own)
    with tenant_session(own.tenant_id, principal.user_id) as db:
        listed = catalogue.mapping_candidates(db, principal, own.ids["year"])
    item = next(i for i in listed.items if i.subject_text == "Biology")
    assert item.papers == 2
    assert item.exams == 1
    assert item.suggestion is None or item.suggestion.code == "BS"
    body = SubjectMappingIn(
        class_id=own.ids["class_ix"], subject_text="biology", subject_id=own.ids["subj_bs"]
    )
    with tenant_session(own.tenant_id, principal.user_id) as db:
        preview = catalogue.preview_mapping(db, principal, own.ids["year"], body)
    assert (preview.papers, preview.exams, preview.conflicts) == (2, 1, 0)
    confirm = SubjectMappingConfirm(**body.model_dump(), expected_papers=3)
    with (
        tenant_session(own.tenant_id, principal.user_id) as db,
        pytest.raises(PreconditionFailed) as stale,
    ):
        catalogue.apply_mapping(db, principal, own.ids["year"], confirm)
    assert stale.value.code == "mapping_changed"
    confirm = SubjectMappingConfirm(**body.model_dump(), expected_papers=2)
    with tenant_session(own.tenant_id, principal.user_id) as db:
        done = catalogue.apply_mapping(db, principal, own.ids["year"], confirm)
    assert done.mapped == 2
    with admin_engine.connect() as c:
        rows = c.execute(
            text("SELECT subject, subject_id, marks FROM sis.exam_marks WHERE exam_id = :e"),
            {"e": exam_id},
        ).all()
    assert {(r.subject, r.subject_id, r.marks) for r in rows} == {
        ("Biological Science", own.ids["subj_bs"], Decimal("33.00"))
    }
    event = _events(admin_engine, own.tenant_id, "marks.subjects_mapped")[-1]
    assert event["summary"]["papers"] == 2
    with tenant_session(own.tenant_id, principal.user_id) as db, pytest.raises(Conflict) as none:
        catalogue.apply_mapping(db, principal, own.ids["year"], confirm)
    assert none.value.code == "nothing_to_map"


def test_FR_MRK_037_mapping_never_merges_two_papers(own: Any) -> None:
    exam_id = _exam(own)
    principal = S.principal_ctx(own)
    _write(own, principal, exam_id, [_mark(own, "Physical Science", 70)])
    with tenant_session(own.tenant_id, principal.user_id) as db:
        db.execute(
            text(
                "INSERT INTO sis.exam_marks (id, tenant_id, exam_id, student_id, section_id, "
                "subject, max_marks, marks, recorded_by) VALUES (:i, :t, :e, :s, :sec, 'Physics', "
                "100, 20, :u)"
            ),
            {
                "i": uuid.uuid4(),
                "t": own.tenant_id,
                "e": exam_id,
                "s": own.ids["a1"],
                "sec": own.ids["section_9a"],
                "u": principal.user_id,
            },
        )
    body = SubjectMappingIn(
        class_id=own.ids["class_ix"], subject_text="Physics", subject_id=own.ids["subj_ps"]
    )
    with tenant_session(own.tenant_id, principal.user_id) as db:
        preview = catalogue.preview_mapping(db, principal, own.ids["year"], body)
    assert preview.conflicts == 1
    with tenant_session(own.tenant_id, principal.user_id) as db, pytest.raises(Conflict) as err:
        catalogue.apply_mapping(
            db,
            principal,
            own.ids["year"],
            SubjectMappingConfirm(**body.model_dump(), expected_papers=preview.papers),
        )
    assert err.value.code == "mapping_conflict"


def test_FR_MRK_036_mapping_refuses_a_subject_of_another_class(own: Any) -> None:
    principal = S.principal_ctx(own)
    with (
        tenant_session(own.tenant_id, principal.user_id) as db,
        pytest.raises(ValidationFailed) as err,
    ):
        catalogue.preview_mapping(
            db,
            principal,
            own.ids["year"],
            SubjectMappingIn(
                class_id=own.ids["class_x"], subject_text="Maths", subject_id=own.ids["subj_mat"]
            ),
        )
    assert _codes(err) == ["unknown_subject"]
