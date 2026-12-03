"""Holistic progress cards for Classes I-VIII (FT-05; ADR-0066; FR-HPC-001..FR-HPC-040;
invariants 1, 3, 4, 5, 7, 14).

Synthetic school from ``tests/insights/support.py`` (class IX: 9A with a1, a2 and its class
teacher ``ct``; 9C with c1 and ``ct9c``; exam coordinator ``exam``; subject teacher ``teacher``)
with the HPC switch on. Any class may follow any stage's format; class IX stands in for a
Class V here. Synthetic data only (invariant 11).
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.redaction import verhoeff_check_digit
from app.core.subjects import Subject
from app.hpc import formats, service
from app.hpc.schemas import HpcClassFormatWrite, HpcEntriesWrite, HpcEntryIn, HpcGenerateIn

pytestmark = pytest.mark.db

H = sys.modules["sos_test_hpc_support"]
S = H.insights_support()
D = S.D
APP = Path(__file__).resolve().parents[2] / "app"


class FakeRenderer:
    def __init__(self) -> None:
        self.pages: list[str] = []

    def render(self, html: str) -> bytes:
        self.pages.append(html)
        return bytes(D.pdf())


def _exam(school: Any) -> Any:
    return S.ctx(school, "exam_coordinator", school.people["exam"])


def _run(school: Any, actor: Any, fn: Any, *args: Any, **kw: Any) -> Any:
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return fn(db, actor, *args, **kw)


def _ready(school: Any) -> Any:
    _run(
        school,
        _exam(school),
        service.set_class_format,
        school.ids["year"],
        school.ids["class_ix"],
        HpcClassFormatWrite(format_key=H.FORMAT),
        expected_version=None,
    )
    return school


def _save(
    school: Any,
    actor: Any,
    cells: list[HpcEntryIn],
    *,
    part: str = "teacher",
    domain: str = "mathematics",
    term: str = "T1",
    section: str = "section_9a",
) -> Any:
    return _run(
        school,
        actor,
        service.save_entries,
        school.ids[section],
        HpcEntriesWrite(term=term, part=part, domain=domain, entries=cells),
    )


def _grid(school: Any, actor: Any, part: str = "teacher", domain: str = "mathematics") -> Any:
    return _run(
        school,
        actor,
        service.entries,
        school.ids["section_9a"],
        "T1",
        part_key=part,
        domain_key=domain,
    )


def _aadhaar() -> str:
    body = "23456789012"
    return body + verhoeff_check_digit(body)


# --- formats (FR-HPC-001..FR-HPC-006) ------------------------------------------------------------


def test_FR_HPC_001_three_stage_formats_unverified_with_every_part() -> None:
    found = {f.stage: f for f in formats.catalog()}
    assert set(found) == {"foundational", "preparatory", "middle"}
    for fmt in found.values():
        assert fmt.verified is False
        assert fmt.sources
        assert [p.key for p in fmt.parts] == ["teacher", "self", "peer", "parent", "about_me"]
        for part in fmt.parts:
            levels = fmt.levels(part)
            assert [lv.value for lv in levels] == list(range(1, len(levels) + 1))
            for d in part.domains:
                for item in d.items:
                    assert (item.type == "text") == (item.max_length is not None)
    assert formats.suggested_format("IV") == "parakh-preparatory"
    assert formats.suggested_format("VII") == "parakh-middle"
    assert formats.suggested_format("IX") is None


def test_FR_HPC_002_a_bad_format_file_is_refused(tmp_path: Path) -> None:
    good = (formats.FORMATS_DIR / "parakh-middle.v1.yaml").read_text(encoding="utf-8")
    bad = tmp_path / "parakh-middle.v1.yaml"
    bad.write_text(good.replace("label: Can be relied on", "label: Peer's name"), "utf-8")
    with pytest.raises(ValueError, match="never ask who gave a view"):
        formats.load_file(bad)
    wrong = tmp_path / "parakh-other.v1.yaml"
    wrong.write_text(good, "utf-8")
    with pytest.raises(ValueError, match="must match the file name"):
        formats.load_file(wrong)
    no_scale = tmp_path / "parakh-middle.v2.yaml"
    no_scale.write_text(
        good.replace("version: 1", "version: 2").replace("scale: parent", "scale: nope"), "utf-8"
    )
    with pytest.raises(ValueError, match="unknown scale"):
        formats.load_file(no_scale)
    first = formats.load_file(formats.FORMATS_DIR / "parakh-middle.v1.yaml")
    with pytest.raises(ValueError, match="without gaps"):
        formats.collect([first.model_copy(update={"version": 3})])


def test_FR_HPC_036_the_peer_part_takes_levels_only(tmp_path: Path) -> None:
    """F14 (lead decision D101): a typed peer view could name the classmate who gave it, and the
    student's access report shows every entry, so the peer part carries scale levels only."""
    good = (formats.FORMATS_DIR / "parakh-middle.v1.yaml").read_text(encoding="utf-8")
    texty = tmp_path / "parakh-middle.v1.yaml"
    texty.write_text(
        good.replace(
            "{key: dependable, label: Can be relied on}",
            "{key: dependable, label: Can be relied on, type: text, max_length: 120}",
        ),
        "utf-8",
    )
    with pytest.raises(ValueError, match="peer part takes levels only"):
        formats.load_file(texty)
    for found in formats.catalog():
        peer = found.part("peer")
        assert peer is not None
        assert {i.type for d in peer.domains for i in d.items} == {"level"}


# --- switch (FR-HPC-031) -------------------------------------------------------------------------


def test_FR_HPC_031_switched_off_every_route_is_module_hidden(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    H.set_enabled(admin_engine, school.tenant_id, False)
    principal = school.people["principal"]
    for path in (
        "/api/v1/hpc/formats",
        "/api/v1/hpc-batches",
        f"/api/v1/academic-years/{school.ids['year']}/hpc-formats",
    ):
        res = api.call(principal, "GET", path)
        assert res.status_code == 404, path
        assert res.json()["code"] == "module_hidden"
    res = api.call(principal, "GET", "/api/v1/tenant")
    assert "hpc" in res.json()["modules_hidden"]
    H.set_enabled(admin_engine, school.tenant_id, True)
    assert api.call(principal, "GET", "/api/v1/hpc/formats").status_code == 200
    assert "hpc" not in api.call(principal, "GET", "/api/v1/tenant").json()["modules_hidden"]


# --- setup (FR-HPC-003, FR-HPC-004) --------------------------------------------------------------


def test_FR_HPC_003_setup_chooses_a_format_per_class_audited(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    path = (
        f"/api/v1/academic-years/{school.ids['year']}/classes/{school.ids['class_ix']}/hpc-format"
    )
    ct = school.people["ct"]
    assert api.call(ct, "PUT", path, json={"format_key": H.FORMAT}).status_code == 403
    res = api.call(school.people["exam"], "PUT", path, json={"format_key": "parakh-nothing"})
    assert res.status_code == 422
    res = api.call(
        school.people["exam"],
        "PUT",
        path,
        json={"format_key": H.FORMAT},
        headers={"If-Match": 'W/"0"'},
    )
    assert res.status_code == 200, res.text
    assert res.json()["format_key"] == H.FORMAT
    assert res.json()["format_version"] == 1
    stale = api.call(
        school.people["exam"],
        "PUT",
        path,
        json={"format_key": H.FORMAT},
        headers={"If-Match": '"0"'},
    )
    assert stale.status_code == 412
    listed = api.call(ct, "GET", f"/api/v1/academic-years/{school.ids['year']}/hpc-formats")
    assert listed.status_code == 200
    ix = next(c for c in listed.json()["classes"] if c["class_id"] == str(school.ids["class_ix"]))
    assert ix["format_key"] == H.FORMAT
    other_year = api.call(
        school.people["exam"],
        "GET",
        f"/api/v1/academic-years/{uuid.uuid4()}/hpc-formats",
    )
    assert other_year.status_code == 404
    with admin_engine.connect() as c:
        actions = [
            r[0]
            for r in c.execute(
                text("SELECT action FROM audit.events WHERE tenant_id = :t"),
                {"t": school.tenant_id},
            )
        ]
    assert "hpc.format_set" in actions


def test_FR_HPC_004_format_key_is_kept_once_entries_exist(school: Any) -> None:
    _ready(school)
    _save(
        school,
        S.ct_ctx(school),
        [HpcEntryIn(student_id=school.ids["a1"], item_key="numbers", level=2)],
    )
    with pytest.raises(Conflict) as err:
        _run(
            school,
            _exam(school),
            service.set_class_format,
            school.ids["year"],
            school.ids["class_ix"],
            HpcClassFormatWrite(format_key="parakh-middle"),
            expected_version=None,
        )
    assert err.value.code == "hpc_entries_exist"


def test_FR_HPC_004_entries_of_a_student_who_left_still_keep_the_key(
    school: Any, admin_engine: Engine
) -> None:
    """Q1: the guard looks at the entries keyed in the class's sections, not only at the
    students enrolled there now."""
    _ready(school)
    _save(
        school,
        S.ct_ctx(school),
        [HpcEntryIn(student_id=school.ids["a1"], item_key="numbers", level=2)],
    )
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE sis.enrollments SET status = 'transferred' "
                "WHERE tenant_id = :t AND student_id = :s"
            ),
            {"t": school.tenant_id, "s": school.ids["a1"]},
        )
    with pytest.raises(Conflict) as err:
        _run(
            school,
            _exam(school),
            service.set_class_format,
            school.ids["year"],
            school.ids["class_ix"],
            HpcClassFormatWrite(format_key="parakh-middle"),
            expected_version=None,
        )
    assert err.value.code == "hpc_entries_exist"


# --- entry grid (FR-HPC-007..FR-HPC-016) ---------------------------------------------------------


def test_FR_HPC_007_grid_needs_a_format_and_stays_in_scope(school: Any) -> None:
    with pytest.raises(Conflict) as err:
        _grid(school, S.ct_ctx(school))
    assert err.value.code == "no_hpc_format"
    _ready(school)
    grid = _grid(school, S.ct_ctx(school))
    assert [s.student.student_id for s in grid.students] == [school.ids["a1"], school.ids["a2"]]
    assert [i.key for i in grid.items] == ["numbers", "shapes", "problems"]
    assert [lv.label for lv in grid.levels] == ["Beginner", "Progressing", "Proficient", "Advanced"]
    assert grid.verified is False
    assert grid.frozen is False
    with pytest.raises(NotFound):
        _grid(school, S.ct_ctx(school, "ct9c", "section_9c"))
    with pytest.raises(ValidationFailed):
        _grid(school, S.ct_ctx(school), domain="no_such_domain")


def test_FR_HPC_008_save_levels_and_texts_then_clear_with_versions(
    school: Any, admin_engine: Engine
) -> None:
    _ready(school)
    ct = S.ct_ctx(school)
    a1, a2 = school.ids["a1"], school.ids["a2"]
    out = _save(
        school,
        ct,
        [
            HpcEntryIn(student_id=a1, item_key="numbers", level=3, expected_version=0),
            HpcEntryIn(student_id=a2, item_key="numbers", level=1),
        ],
    )
    assert (out.saved, out.removed, out.unchanged) == (2, 0, 0)
    assert {c.version for c in out.cells} == {1}
    # Self-assessment keyed in from the child's sheet; about me is short text.
    _save(
        school,
        ct,
        [HpcEntryIn(student_id=a1, item_key="enjoy", level=3)],
        part="self",
        domain="my_learning",
    )
    _save(
        school,
        ct,
        [HpcEntryIn(student_id=a1, item_key="likes", text="Drawing  trees")],
        part="about_me",
        domain="about_me",
    )
    grid = _grid(school, ct, "about_me", "about_me")
    row = next(r for r in grid.students if r.student.student_id == a1)
    assert row.cells[0].text == "Drawing  trees"
    again = _save(school, ct, [HpcEntryIn(student_id=a1, item_key="numbers", level=3)])
    assert again.unchanged == 1
    with pytest.raises(PreconditionFailed):
        _save(
            school, ct, [HpcEntryIn(student_id=a1, item_key="numbers", level=4, expected_version=0)]
        )
    cleared = _save(school, ct, [HpcEntryIn(student_id=a1, item_key="numbers", expected_version=1)])
    assert cleared.removed == 1
    assert cleared.cells[0].version == 0
    with admin_engine.connect() as c:
        summaries = [
            r[0]
            for r in c.execute(
                text(
                    "SELECT summary::text FROM audit.events WHERE tenant_id = :t "
                    "AND action = 'hpc.entries_saved'"
                ),
                {"t": school.tenant_id},
            )
        ]
    assert summaries
    assert not any("Drawing" in s for s in summaries)


@pytest.mark.parametrize(
    ("cell", "part", "domain", "code"),
    [
        ({"item_key": "numbers", "level": 5}, "teacher", "mathematics", "level_out_of_scale"),
        ({"item_key": "nothing", "level": 1}, "teacher", "mathematics", "unknown_item"),
        ({"item_key": "numbers", "text": "good"}, "teacher", "mathematics", "level_item"),
        ({"item_key": "likes", "level": 1}, "about_me", "about_me", "text_item"),
        ({"item_key": "likes", "text": "x" * 121}, "about_me", "about_me", "text_too_long"),
        (
            {"item_key": "comment", "text": f"Aadhaar {_aadhaar()}"},
            "parent",
            "at_home",
            "aadhaar_full_number_rejected",
        ),
    ],
)
def test_FR_HPC_009_entries_are_checked_all_or_nothing(
    school: Any, cell: dict[str, Any], part: str, domain: str, code: str
) -> None:
    _ready(school)
    ct = S.ct_ctx(school)
    good = HpcEntryIn(student_id=school.ids["a2"], item_key="numbers", level=2)
    cells = [HpcEntryIn(student_id=school.ids["a1"], **cell)]
    if part == "teacher":
        cells.append(good)
    with pytest.raises(ValidationFailed) as err:
        _save(school, ct, cells, part=part, domain=domain)
    assert code in {e["code"] for e in err.value.errors}
    assert _grid(school, ct).students[1].cells == []


def test_FR_HPC_010_only_roster_students_and_record_holders(school: Any, api: Any) -> None:
    _ready(school)
    with pytest.raises(ValidationFailed) as err:
        _save(
            school,
            S.ct_ctx(school),
            [HpcEntryIn(student_id=school.ids["c1"], item_key="numbers", level=1)],
        )
    assert {e["code"] for e in err.value.errors} == {"not_in_section"}
    with pytest.raises(NotFound):
        _save(
            school,
            S.ct_ctx(school, "ct9c", "section_9c"),
            [HpcEntryIn(student_id=school.ids["a1"], item_key="numbers", level=1)],
        )
    path = f"/api/v1/sections/{school.ids['section_9a']}/hpc/entries"
    body = {
        "term": "T1",
        "part": "teacher",
        "domain": "mathematics",
        "entries": [{"student_id": str(school.ids["a1"]), "item_key": "numbers", "level": 2}],
    }
    for role in ("teacher", "office_admin", "owner"):
        assert api.call(school.people[role], "PUT", path, json=body).status_code == 403, role
    assert api.call(school.people["ct"], "PUT", path, json=body).status_code == 200
    assert api.call(school.people["exam"], "PUT", path, json=body).status_code == 200
    assert api.call(school.people["principal"], "PUT", path, json=body).status_code == 200
    assert api.call(school.people["ct9c"], "PUT", path, json=body).status_code == 404


def test_FR_HPC_015_progress_counts_filled_cells(school: Any) -> None:
    _ready(school)
    ct = S.ct_ctx(school)
    _save(
        school,
        ct,
        [
            HpcEntryIn(student_id=school.ids["a1"], item_key="numbers", level=2),
            HpcEntryIn(student_id=school.ids["a2"], item_key="shapes", level=2),
        ],
    )
    out = _run(school, ct, service.progress, school.ids["section_9a"], "T1")
    maths = next(d for d in out.domains if (d.part, d.domain) == ("teacher", "mathematics"))
    assert (maths.cells, maths.filled) == (6, 2)
    assert out.students == 2
    assert out.batch_id is None


# --- cards (FR-HPC-017..FR-HPC-030) --------------------------------------------------------------


def test_FR_HPC_017_generate_approve_freeze_print_and_pdf(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    _ready(school)
    ct, exam, principal = S.ct_ctx(school), _exam(school), S.principal_ctx(school)
    a1 = school.ids["a1"]
    _save(school, ct, [HpcEntryIn(student_id=a1, item_key="numbers", level=4)])
    _save(
        school,
        ct,
        [HpcEntryIn(student_id=a1, item_key="comment", text="Reads with us at night")],
        part="parent",
        domain="at_home",
    )
    with pytest.raises(NotFound):  # the class teacher cannot generate (no hpc.generate)
        _run(school, ct, service.generate, school.ids["section_9a"], HpcGenerateIn(term="T1"))
    batch = _run(school, exam, service.generate, school.ids["section_9a"], HpcGenerateIn(term="T1"))
    assert batch.status == "pending_approval"
    assert batch.cards == 2
    assert batch.generation == 1
    draft = _run(school, ct, service.batch_print_page, batch.id)
    assert "DRAFT · NOT APPROVED" in draft
    assert "Advanced" in draft
    assert "Reads with us at night" in draft
    assert "Format not yet checked against the official PARAKH card" in draft
    assert "rank" not in draft.lower()
    with pytest.raises(NotFound):
        _run(school, S.ct_ctx(school, "ct9c", "section_9c"), service.get_batch, batch.id)
    approved = _run(school, principal, service.approve, batch.id, expected_version=batch.version)
    assert approved.status == "approved"
    assert {c.pdf_status for c in approved.items} == {"queued"}
    with pytest.raises(Conflict) as err:
        _run(school, principal, service.approve, batch.id, expected_version=None)
    assert err.value.code == "already_approved"
    with pytest.raises(Conflict) as frozen:
        _save(school, ct, [HpcEntryIn(student_id=a1, item_key="numbers", level=1)])
    assert frozen.value.code == "hpc_cards_approved"
    assert _grid(school, ct).frozen is True
    card = next(c for c in approved.items if c.student.student_id == a1)
    with pytest.raises(Conflict) as not_ready:
        _run(school, ct, service.download_url, card.id)
    assert not_ready.value.code == "pdf_not_ready"
    renderer = FakeRenderer()
    assert (
        service.render_pdf(school.tenant_id, card.id, principal.user_id, renderer=renderer)
        == "ready"
    )
    assert (
        service.render_pdf(school.tenant_id, card.id, principal.user_id, renderer=renderer)
        == "ready"
    )
    assert len(renderer.pages) == 1
    assert "DRAFT" not in renderer.pages[0]
    with admin_engine.connect() as c:
        purpose: str = c.execute(
            text(
                "SELECT d.purpose FROM sis.hpc_cards h JOIN kb.documents d "
                "ON d.id = h.document_id WHERE h.id = :c"
            ),
            {"c": card.id},
        ).scalar_one()
    assert purpose == "report_card"
    # Regenerating puts the batch back to waiting and unfreezes the entries.
    again = _run(school, exam, service.generate, school.ids["section_9a"], HpcGenerateIn(term="T1"))
    assert again.status == "pending_approval"
    assert again.generation == 2
    _save(school, ct, [HpcEntryIn(student_id=a1, item_key="numbers", level=3)])
    res = api.call(school.people["ct"], "GET", f"/api/v1/hpc-cards/{card.id}/print")
    assert res.status_code == 200
    assert "style-src 'sha256-" in res.headers["content-security-policy"]


def test_FR_QA5_059_entries_made_after_the_cards_are_not_lost_by_the_approval(school: Any) -> None:
    """The teachers go on typing until the approval, which then freezes the grid: what they typed
    after the cards were made was on no card and could not be changed any more."""
    _ready(school)
    ct, exam, principal = S.ct_ctx(school), _exam(school), S.principal_ctx(school)
    section, a1 = school.ids["section_9a"], school.ids["a1"]
    _run(school, exam, service.generate, section, HpcGenerateIn(term="T1"))
    _save(school, ct, [HpcEntryIn(student_id=a1, item_key="numbers", level=2)])
    batch = _run(school, exam, service.generate, section, HpcGenerateIn(term="T1"))
    assert batch.outdated is False
    _save(school, ct, [HpcEntryIn(student_id=a1, item_key="numbers", level=1)])
    assert _run(school, principal, service.get_batch, batch.id).outdated is True
    with pytest.raises(Conflict) as err:
        _run(school, principal, service.approve, batch.id, expected_version=None)
    assert err.value.code == "hpc_cards_outdated"
    again = _run(school, exam, service.generate, section, HpcGenerateIn(term="T1"))
    out = _run(school, principal, service.approve, again.id, expected_version=None)
    assert (out.status, out.outdated) == ("approved", False)


def test_FR_QA5_059_a_child_who_left_keeps_the_card_when_they_are_made_again(
    school: Any, admin_engine: Engine
) -> None:
    _ready(school)
    exam, section = _exam(school), school.ids["section_9a"]
    made = _run(school, exam, service.generate, section, HpcGenerateIn(term="T1"))
    a2 = school.ids["a2"]
    assert a2 in {c.student.student_id for c in made.items}
    update = "UPDATE sis.enrollments SET status = :s, ended_on = :d WHERE student_id = :i"
    with admin_engine.begin() as c:
        gone = {"s": "transferred", "d": S.school_days(1)[0], "i": a2}
        c.execute(text(update), gone)
    try:
        again = _run(school, exam, service.generate, section, HpcGenerateIn(term="T1"))
        assert a2 in {c.student.student_id for c in again.items}
    finally:
        with admin_engine.begin() as c:
            c.execute(text(update), {"s": "active", "d": None, "i": a2})


def test_FR_HPC_020_cards_carry_attendance_and_refuse_dates_outside_the_year(school: Any) -> None:
    _ready(school)
    exam = _exam(school)
    days = S.school_days(2)
    S.record(school, "section_9a", {school.ids["a1"]: ["present", "absent"]}, days)
    import datetime as dt

    with pytest.raises(ValidationFailed):
        _run(
            school,
            exam,
            service.generate,
            school.ids["section_9a"],
            HpcGenerateIn(term="T1", attendance_until=dt.date(2030, 1, 1)),
        )
    batch = _run(school, exam, service.generate, school.ids["section_9a"], HpcGenerateIn(term="T1"))
    page = _run(school, exam, service.batch_print_page, batch.id)
    assert "Attendance up to" in page


def test_FR_HPC_020_student_without_marks_prints_not_recorded(school: Any) -> None:
    """Q1: a1 has marks, a2 has none; a2's card must say "not recorded", never "0 of N"."""
    _ready(school)
    exam = _exam(school)
    S.record(school, "section_9a", {school.ids["a1"]: ["present", "absent"]}, S.school_days(2))
    batch = _run(school, exam, service.generate, school.ids["section_9a"], HpcGenerateIn(term="T1"))
    page = _run(school, exam, service.batch_print_page, batch.id)
    assert "Attendance up to" in page
    assert "Attendance: not recorded" in page


def test_FR_HPC_028_other_school_objects_are_404(school: Any, admin_engine: Engine) -> None:
    other = H.hpc_school(admin_engine)
    H.set_format(other)
    b_batch, b_card = H.batch(other, "section_9a", other.ids["a1"], approved=True)
    principal = S.principal_ctx(school)
    _ready(school)
    for fn, arg in (
        (service.get_batch, b_batch),
        (service.batch_print_page, b_batch),
        (service.card_print_page, b_card),
        (service.download_url, b_card),
    ):
        with pytest.raises(NotFound):
            _run(school, principal, fn, arg)
    with pytest.raises(NotFound):
        _run(school, principal, service.progress, other.ids["section_9a"], "T1")


# --- privacy and purpose limit (FR-HPC-035..FR-HPC-038) ------------------------------------------


def test_FR_HPC_036_access_report_lists_the_students_own_entries_and_cards(school: Any) -> None:
    _ready(school)
    ct = S.ct_ctx(school)
    _save(school, ct, [HpcEntryIn(student_id=school.ids["a1"], item_key="numbers", level=2)])
    _save(school, ct, [HpcEntryIn(student_id=school.ids["a2"], item_key="numbers", level=4)])
    _run(
        school, _exam(school), service.generate, school.ids["section_9a"], HpcGenerateIn(term="T1")
    )
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        sections = service.subject_report(db, Subject(kind="student", id=school.ids["a1"]))
        assert service.subject_report(db, Subject(kind="guardian", id=uuid.uuid4())) == []
    assert [s.class_key for s in sections] == ["hpc_records", "hpc_records"]
    entries = sections[0]
    assert entries.rows == (
        (
            S.W.YEAR_LABEL,
            "T1",
            "Teacher's assessment",
            "Mathematics: Works with numbers and operations",
            "Progressing",
        ),
    )


def test_FR_HPC_035_insights_brief_and_ask_never_read_hpc() -> None:
    for module in ("insights", "brief", "knowledge", "dq", "exports"):
        for path in (APP / module).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            assert "app.hpc" not in source, path
            assert "hpc_entries" not in source, path
