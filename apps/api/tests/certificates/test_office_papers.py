"""Certificates as a school office really prints and hands them over (wave N1-2; FR-FIT-020..030).
Synthetic data only."""

from __future__ import annotations

import datetime as dt
import json
import sys
import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.certificates import formats as tc_formats
from app.certificates import paper, study, templates
from app.certificates import service as certificates
from app.certificates.schemas import SerialStartIn
from app.core.db import tenant_session
from app.core.errors import ValidationFailed
from app.students import service as students
from app.students.schemas import StudentCreate, ValueIn

pytestmark = pytest.mark.db
C = sys.modules["sos_test_certificates_support"]


def _register(key: str, value: str) -> ValueIn:
    return ValueIn(attribute_key=key, source="admission_register", value=value)


def _preview(school: Any, sid: uuid.UUID, kind: str) -> Any:
    who = school.people["office_admin"]
    return C.call(school, who, "office_admin", certificates.preview, sid, kind)


def _print(api: Any, school: Any, cert: Any, query: str = "", role: str = "office_staff") -> Any:
    res = api.call(school.people[role], "GET", f"/api/v1/certificates/{cert.id}/print{query}")
    assert res.status_code == 200, res.text
    return res


def _set(admin: Engine, school: Any, patch: dict[str, Any]) -> None:
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE core.tenants SET settings = COALESCE(settings, '{}'::jsonb) "
                "|| CAST(:p AS jsonb) WHERE id = :t"
            ),
            {"p": json.dumps(patch), "t": school.tenant_id},
        )


@pytest.fixture(scope="module")
def office(make_school: Any, admin_engine: Engine) -> Any:
    """A school of its own: its settings, serial numbers and prepared TCs are this file's."""
    return make_school(admin_engine)


@pytest.fixture
def cbse(office: Any, admin_engine: Engine) -> Iterator[None]:
    _set(admin_engine, office, {"certificate_format": {"transfer": "cbse-tc-2027"}})
    yield
    _set(admin_engine, office, {"certificate_format": {"transfer": "generic-v1"}})


# --- the words (FR-FIT-023, FR-FIT-024) ----------------------------------------------------------


def test_FR_FIT_023_a_bonafide_names_both_parents_the_birth_date_in_words_and_the_purpose(
    office: Any, api: Any
) -> None:
    cert = C.issue(office, C.student(office), "bonafide", inputs={"purpose": "railway_concession"})
    page = _print(api, office, cert).text
    assert "son of <strong>Kommineni Ramana</strong> and <strong>Kommineni Sarada</strong>" in page
    assert "14/03/2012</strong> (Fourteenth March Two Thousand Twelve)" in page
    assert "His date of birth as per the admission register" in page
    assert "<strong>Railway concession</strong>" in page


def test_FR_FIT_023_other_needs_its_words_and_prints_only_them(office: Any, api: Any) -> None:
    sid = C.student(office)
    with pytest.raises(ValidationFailed) as exc:
        C.issue(office, sid, "bonafide", inputs={"purpose": "other"})
    assert [(e["field"], e["code"]) for e in exc.value.errors or []] == [
        ("inputs.purpose_note", "missing")
    ]
    cert = C.issue(
        office, sid, "bonafide", inputs={"purpose": "other", "purpose_note": "NCC enrolment"}
    )
    page = _print(api, office, cert).text
    assert "<strong>NCC enrolment</strong>" in page
    assert "Other (" not in page


def test_FR_FIT_023_the_mother_stands_where_no_father_is_recorded(office: Any, api: Any) -> None:
    values = [
        v
        for v in C.SW.identity_values(
            "Synthetica One Parent", "2012-03-14", "x", "Kommineni Sarada"
        )
        if v.attribute_key != "father_name"
    ]
    values.append(_register("admission_no", f"M/{uuid.uuid4().hex[:6].upper()}"))
    with tenant_session(office.tenant_id, office.people["owner"].user_id) as db:
        sid = students.create_student(
            db,
            C.SW.admin_ctx(office),
            StudentCreate(values=values, section_id=office.ids["section_9a"]),
        ).id
    assert _preview(office, sid, "bonafide").can_issue
    page = _print(api, office, C.issue(office, sid, "bonafide")).text
    assert "son of <strong>Kommineni Sarada</strong>," in page
    tc = C.approve(office, C.issue(office, sid, "transfer"))
    assert tc.content is not None
    father = next(line for line in tc.content.fields if line.key == "father_name")
    assert father.value == "—", "never an empty line somebody could fill in"


def test_FR_FIT_023_the_clerk_is_told_what_the_office_wants_besides(office: Any, api: Any) -> None:
    res = api.call(office.people["office_staff"], "GET", "/api/v1/certificates/types")
    bonafide = next(t for t in res.json() if t["key"] == "bonafide")
    purpose = next(i for i in bonafide["inputs"] if i["key"] == "purpose")
    choices = {c["value"]: c for c in purpose["choices"]}
    assert "UIDAI" in choices["aadhaar_update"]["office_note"]["text"]
    assert choices["aadhaar_update"]["office_note"]["verified"] is True
    assert choices["bus_pass"]["office_note"]["verified"] is False
    assert choices["bank_account"]["office_note"] is None
    assert [c["value"] for c in purpose["choices"] if c["note_required"]] == ["other"]


def test_FR_FIT_024_a_study_certificate_with_conduct_is_a_study_and_conduct_certificate(
    office: Any, api: Any
) -> None:
    sid = C.student(office)
    both = C.issue(office, sid, "study", inputs={"conduct": "very_good"})
    assert both.content is not None
    assert both.content.title_en == "Study and conduct certificate"
    page = _print(api, office, both).text
    assert "STUDY AND CONDUCT CERTIFICATE" in page
    assert "conduct and character in this period have been <strong>very good</strong>" in page
    assert "has been studying in this school" in page
    assert "still studying" not in page
    plain = C.issue(office, sid, "study")
    assert plain.content is not None
    assert plain.content.title_en == "Study certificate"
    assert "conduct" not in _print(api, office, plain).text.split("<body>")[1].lower()


# --- class by class (FR-FIT-022) -----------------------------------------------------------------


def test_FR_FIT_022_a_study_certificate_lists_every_year_and_asks_for_the_earlier_ones(
    office: Any, api: Any, admin_engine: Engine
) -> None:
    # Counted from the school's year, so the test holds in every school year (FR-DDA-329).
    this = C.W.YEAR_STARTS.year
    first, second = (C.W.year_label(dt.date(this - back, 6, 1)) for back in (2, 1))
    sid = C.student(office, extra=[_register("admission_date", f"{this - 2}-06-14")])
    rows = _preview(office, sid, "study").study_years
    assert [(r.academic_year_label, r.class_label, r.input_name) for r in rows] == [
        (first, None, f"class_in_{this - 2}"),
        (second, None, f"class_in_{this - 1}"),
        (C.W.YEAR_LABEL, "Class IX A", None),
    ]
    head = {"address_en": "1 Synthetic Road", "mandal_district": "Synthetic mandal, Guntur"}
    _set(admin_engine, office, {"certificate_letterhead": head})
    cert = C.issue(office, sid, "study", inputs={f"class_in_{this - 2}": " Class VII "})
    assert cert.content is not None
    assert [(y.academic_year_label, y.class_label) for y in cert.content.study_years] == [
        (first, "Class VII"),
        (second, None),
        (C.W.YEAR_LABEL, "Class IX A"),
    ]
    page = _print(api, office, cert).text
    assert f"<td>{first}</td><td>Class VII</td>" in page
    blank = f'<td>{second}</td><td class="blank"></td>'
    assert blank in page, "left to fill by hand, never guessed"
    assert "Synthetic mandal, Guntur" in page


def test_FR_FIT_022_only_the_earlier_years_may_be_typed(office: Any) -> None:
    sid = C.student(office)
    for key in ("class_in_2025", "class_in_2026"):
        with pytest.raises(ValidationFailed) as exc:
            C.issue(office, sid, "study", inputs={key: "Class VIII"})
        assert exc.value.errors is not None
        assert exc.value.errors[0]["code"] == "unknown_input"


def test_FR_FIT_022_the_class_of_admission_is_typed_only_when_it_is_not_known(office: Any) -> None:
    old = C.student(office, extra=[_register("admission_date", "2019-06-14")])
    assert _preview(office, old, "transfer").ask_admission_class
    tc = C.approve(
        office, C.issue(office, old, "transfer", inputs=C.tc_inputs(admission_class="Class II"))
    )
    assert tc.content is not None
    assert {d.key: d.value for d in tc.content.details}["admission_class"] == "Class II"
    new = C.student(office)
    assert not _preview(office, new, "transfer").ask_admission_class
    with pytest.raises(ValidationFailed):
        C.issue(office, new, "transfer", inputs=C.tc_inputs(admission_class="Class II"))


def test_FR_FIT_022_years_before_the_records_count_back_one_class_a_year() -> None:
    """Pure: the suggestion is the class list counted back, and stops at its first class."""
    year: Any = SimpleNamespace(id=uuid.uuid4(), label="2026-27", starts_on=dt.date(2026, 6, 12))
    classes: list[Any] = [
        SimpleNamespace(id=uuid.uuid4(), code=code, display_en=name, sort_order=n, archived_at=None)
        for n, (code, name) in enumerate([("UKG", "UKG"), ("I", "Class I"), ("II", "Class II")])
    ]
    section = uuid.uuid4()
    row: Any = SimpleNamespace(academic_year_id=year.id, section_id=section)
    rows = study.study_years(
        [row],
        years={year.id: year},
        labels={section: "Class II B"},
        class_ids={section: classes[2].id},
        classes=classes,
        admitted=dt.date(2023, 4, 2),  # before June: the 2022-23 year
    )
    assert [(r.academic_year_label, r.suggested or r.class_label) for r in rows] == [
        ("2022-23", None),
        ("2023-24", None),
        ("2024-25", "UKG"),
        ("2025-26", "Class I"),
        ("2026-27", "Class II B"),
    ]
    assert study.class_in_words("x") == "Tenth"
    assert study.class_in_words("LKG") is None


# --- the paper (FR-FIT-020, FR-FIT-021, FR-FIT-029) ----------------------------------------------


def test_FR_FIT_021_the_paper_is_the_schools_and_can_be_changed_for_one_print(
    office: Any, api: Any, admin_engine: Engine
) -> None:
    cert = C.issue(office, C.student(office), "bonafide")
    body = _print(api, office, cert).text.split("<body>")[1]
    assert body.count('class="school"') == 1
    assert 'class="sheet"' in body
    half = _print(api, office, cert, "?paper=half").text.split("<body>")[1]
    assert half.count('<div class="half">') == 2, "the second half is the office copy"
    assert "OFFICE COPY" in half
    assert "Received the original certificate" in half
    try:
        _set(
            admin_engine,
            office,
            {
                "certificate_paper": {
                    "letterhead": "preprinted",
                    "top_mm": 50,
                    "bottom_mm": 15,
                    "small_paper": "a4",
                }
            },
        )
        pre = _print(api, office, cert).text.split("<body>")[1]
        assert 'class="sheet top-50 bottom-15"' in pre
        assert 'class="school"' not in pre, "the paper already carries the school's name"
        plain = _print(api, office, cert, "?letterhead=plain&photo=true").text.split("<body>")[1]
        assert 'class="school"' in plain
        assert "Photograph" in plain
    finally:
        _set(admin_engine, office, {"certificate_paper": {}})
    bad = api.call(
        office.people["office_staff"], "GET", f"/api/v1/certificates/{cert.id}/print?paper=a0"
    )
    assert bad.status_code == 422


def test_FR_FIT_021_the_school_saves_its_paper_in_steps_of_5_mm(office: Any, api: Any) -> None:
    owner = office.people["owner"]
    version = api.call(owner, "GET", "/api/v1/tenant").headers["ETag"]
    good = {"letterhead": "preprinted", "top_mm": 40, "bottom_mm": 10, "small_paper": "half"}
    for value, status in (({**good, "top_mm": 42}, 422), ({**good, "top_mm": 105}, 422)):
        res = api.call(
            owner,
            "PATCH",
            "/api/v1/tenant",
            json={"certificate_paper": value},
            headers={"If-Match": version},
        )
        assert res.status_code == status, res.text
    for value in (good, {}):
        res = api.call(
            owner,
            "PATCH",
            "/api/v1/tenant",
            json={"certificate_paper": value},
            headers={"If-Match": version},
        )
        assert res.status_code == 200, res.text
        version = res.headers["ETag"]
    assert res.json()["settings"]["certificate_paper"]["small_paper"] == "a4"


def test_FR_FIT_021_a_transfer_certificate_is_always_a_whole_sheet(office: Any, api: Any) -> None:
    tc = C.issued_tc(office)
    page = _print(api, office, tc, "?paper=half&office_copy=true&countersign=true").text
    body = page.split("<body>")[1]
    assert '<div class="half">' not in body
    assert body.count('class="sheet"') == 2
    assert body.count("Counter-signature of the education officer") == 1
    assert body.count("OFFICE COPY") == 1


def test_FR_FIT_020_a_certificate_issued_before_keeps_its_page_and_so_do_its_copies(
    office: Any, api: Any, admin_engine: Engine
) -> None:
    cert = C.issue(office, C.student(office), "bonafide")
    with admin_engine.begin() as c:
        # As if it had been issued in the old layout (the row itself is frozen for the app).
        c.execute(text("ALTER TABLE sis.certificates DISABLE TRIGGER USER"))
        c.execute(
            text("UPDATE sis.certificates SET template_version = 'v2' WHERE id = :i"),
            {"i": cert.id},
        )
        c.execute(text("ALTER TABLE sis.certificates ENABLE TRIGGER USER"))
    page = _print(api, office, cert, "?paper=half").text
    assert "template v2" in page
    assert '<div class="half">' not in page
    copy = C.duplicate(office, cert.id)
    assert "template v2" in _print(api, office, copy).text
    assert (copy.paper_choice, cert.paper_choice) == (False, True)
    new = C.issue(office, C.student(office), "bonafide")
    res = api.call(
        office.people["office_staff"], "GET", f"/api/v1/certificates/print?id={new.id}&id={cert.id}"
    )
    assert res.status_code == 409
    assert res.json()["code"] == "certificate_old_layout"


def test_FR_FIT_029_a_class_is_printed_on_one_page_in_the_order_given(
    office: Any, api: Any, admin_engine: Engine
) -> None:
    certs = [C.issue(office, C.student(office), "bonafide") for _ in range(3)]
    ids = "&".join(f"id={c.id}" for c in reversed(certs))
    clerk = office.people["office_staff"]
    res = api.call(clerk, "GET", f"/api/v1/certificates/print?{ids}&paper=half")
    assert res.status_code == 200, res.text
    body = res.text.split("<body>")[1]
    assert body.count('class="sheet pair"') == 2
    assert body.count('<div class="half">') == 3
    places = [body.index(str(c.serial)) for c in certs]
    assert places == sorted(places, reverse=True)
    with admin_engine.connect() as c:
        viewed: int = c.execute(
            text(
                "SELECT count(DISTINCT resource_id) FROM audit.events WHERE tenant_id = :t "
                "AND action = 'certificate.print_viewed' AND resource_id = ANY(:ids)"
            ),
            {"t": office.tenant_id, "ids": [x.id for x in certs]},
        ).scalar_one()
    assert viewed == 3, "each one is audited"


def test_FR_FIT_029_one_certificate_out_of_reach_answers_404_for_all(
    office: Any, school: Any, api: Any
) -> None:
    mine = C.issue(office, C.student(office), "bonafide")
    theirs = C.issue(school, C.student(school), "bonafide")
    clerk = office.people["office_staff"]
    path = f"/api/v1/certificates/print?id={mine.id}&id={theirs.id}"
    assert api.call(clerk, "GET", path).status_code == 404
    other_class = C.issue(office, C.student(office, "section_10a"), "bonafide")
    path = f"/api/v1/certificates/print?id={mine.id}&id={other_class.id}"
    assert api.call(office.people["scoped_clerk"], "GET", path).status_code == 404
    assert api.call(office.people["accountant"], "GET", path).status_code == 403
    many = "&".join(f"id={uuid.uuid4()}" for _ in range(61))
    assert api.call(clerk, "GET", f"/api/v1/certificates/print?{many}").status_code == 422


def test_FR_FIT_020_the_page_is_black_and_white_locked_down_and_names_no_vendor(
    office: Any, api: Any
) -> None:
    res = _print(api, office, C.issue(office, C.student(office), "conduct"))
    csp = res.headers["Content-Security-Policy"]
    assert "script-src" not in csp
    assert "img-src data:" in csp
    assert v_hash(paper.STYLE) in csp
    assert "SchoolOS" not in res.text
    assert "margin: 0; }" in paper.STYLE.split("@page slip")[0], "no browser header or footer"
    assert "rgba(" not in paper.STYLE
    assert "background: #f" not in paper.STYLE.replace("background: #fff", "")


def v_hash(style: str) -> str:
    return templates._style_hash(style)


# --- CBSE (FR-FIT-025) ---------------------------------------------------------------------------


def _cbse_inputs(**overrides: str) -> dict[str, str]:
    return {
        "last_exam_result": "Class VIII annual examination, passed",
        "failed_before": "failed_no",
        "subjects_studied": "Telugu, Hindi, English, Mathematics, Science, Social Studies",
        "promotion": "promoted",
        "conduct": "good",
        "application_date": C.today().isoformat(),
        "leaving_date": C.today().isoformat(),
        "leaving_reason": "course_completed",
        **overrides,
    }


def test_FR_FIT_025_the_cbse_tc_prints_the_proforma_lines_in_order_without_fees(
    office: Any, cbse: None
) -> None:
    fmt = tc_formats.get_format("cbse-tc-2027")
    assert fmt is not None
    assert fmt.verified is False
    tc = C.approve(office, C.issue(office, C.student(office), "transfer", inputs=_cbse_inputs()))
    assert tc.content is not None
    lines = {line.key: line.value for line in tc.content.fields}
    assert list(lines)[:4] == ["full_name", "mother_name", "father_name", "dob"]
    assert lines["class_at_leaving_words"] == "Ninth"
    assert lines["failed_before"] == "No"
    assert lines["community"] is None, "a labelled blank unless the school prints it (D15)"
    assert not [k for k in lines if "fee" in k or "dues" in k]


def test_FR_FIT_027_the_next_tc_of_the_class_starts_from_the_last_one(
    office: Any, cbse: None
) -> None:
    C.issue(office, C.student(office), "transfer", inputs=_cbse_inputs(remarks="One child only"))
    found = {
        s.key: (s.value, s.source)
        for s in _preview(office, C.student(office), "transfer").input_suggestions
    }
    assert found["subjects_studied"] == (_cbse_inputs()["subjects_studied"], "same_class")
    assert found["leaving_reason"] == ("course_completed", "same_class")
    assert found["application_date"] == (C.today().isoformat(), "today")
    assert not {"conduct", "remarks", "failed_before", "days_attended"} & set(found)
    other = _preview(office, C.student(office, "section_10a"), "transfer").input_suggestions
    assert {s.key for s in other if s.source == "same_class"} == set(), "another class"
    # A child who left alone in the middle of the year says nothing about the class's last day.
    C.issue(
        office,
        C.student(office),
        "transfer",
        inputs=_cbse_inputs(leaving_reason="parent_transferred"),
    )
    again = _preview(office, C.student(office), "transfer").input_suggestions
    assert {s.key for s in again if s.source == "same_class"} == {"subjects_studied"}


def test_FR_FIT_027_what_the_childs_own_record_says_comes_first(
    office: Any, cbse: None, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fields a school's records may have (class of admission, community, marks of identification):
    read by key, absent in a school without them."""
    own = {
        "admission_class": "VI",
        "community": "bc_b",
        "identification_mark_1": "A mole on the left cheek",
        "exam_medium": "english",
    }
    real = students.canonical_values

    def canonical(session: Any, ids: Any, keys: Any, **kw: Any) -> Any:
        out = real(session, ids, keys, **kw)
        for per in out.values():
            for key in set(keys) & set(own):
                per[key] = students.CanonicalValue(
                    value=own[key],
                    source="admission_register",
                    verified=True,
                    provisional=False,
                    conflicts=(),
                )
        return out

    monkeypatch.setattr(students, "canonical_values", canonical)
    sid = C.student(office, extra=[_register("admission_date", "2023-06-14")])
    assert not _preview(office, sid, "transfer").ask_admission_class
    assert _preview(office, sid, "study").study_years[0].suggested == "Class VI"
    try:
        _set(admin_engine, office, {"print_restricted_tc_fields": True})
        tc = C.approve(office, C.issue(office, sid, "transfer", inputs=_cbse_inputs()))
    finally:
        _set(admin_engine, office, {"print_restricted_tc_fields": False})
    assert tc.content is not None
    lines = {line.key: line.value for line in tc.content.fields}
    assert (lines["admission_class"], lines["community"]) == ("Class VI", "BC-B")
    _set(admin_engine, office, {"certificate_format": {"transfer": "ap-tc-2027"}})
    found = {
        s.key: (s.value, s.source)
        for s in _preview(office, C.student(office), "transfer").input_suggestions
    }
    assert found["identification_mark_1"] == ("A mole on the left cheek", "record")
    assert found["medium"] == ("medium_english", "record")


# --- the approver reads all of it (FR-FIT-026) ---------------------------------------------------


def test_FR_FIT_026_the_approver_reads_every_line_on_the_screen(office: Any, api: Any) -> None:
    tc = C.pending_tc(office)
    path = f"/api/v1/certificates/{tc.id}"
    draft = api.call(office.people["principal"], "GET", path).json()["draft"]
    assert draft["serial"] == "—"
    assert {line["key"] for line in draft["fields"]} >= {"full_name", "dob"}
    assert {line["key"] for line in draft["details"]} >= {"dob_in_words", "leaving_date"}
    issued = C.approve(office, tc)
    out = api.call(office.people["principal"], "GET", f"/api/v1/certificates/{issued.id}").json()
    assert out["draft"] is None
    assert out["content"] is not None


# --- numbers (FR-FIT-028) ------------------------------------------------------------------------


def test_FR_FIT_028_numbers_carry_on_from_the_certificate_book(
    make_school: Any, admin_engine: Engine, api: Any
) -> None:
    fresh = make_school(admin_engine)
    owner, clerk = fresh.people["owner"], fresh.people["office_admin"]
    path = "/api/v1/certificates/serial-numbers"
    before = {n["certificate_type"]: n for n in api.call(clerk, "GET", path).json()}
    assert before["transfer"]["next_number"] == 1
    assert before["transfer"]["can_set_start"] is True
    res = api.call(owner, "PUT", path, json={"certificate_type": "transfer", "next_number": 413})
    assert res.status_code == 200, res.text
    after = {n["certificate_type"]: n for n in res.json()}
    assert after["transfer"]["next_serial"] == f"TC/{C.W.YEAR_LABEL}/0413"
    lower = api.call(owner, "PUT", path, json={"certificate_type": "transfer", "next_number": 5})
    assert lower.status_code == 422, "a number may have been written on paper since"
    assert C.issued_tc(fresh).serial == f"TC/{C.W.YEAR_LABEL}/0413"
    late = api.call(owner, "PUT", path, json={"certificate_type": "transfer", "next_number": 900})
    assert (late.status_code, late.json()["code"]) == (409, "serial_start_taken")
    assert (
        api.call(
            clerk, "PUT", path, json={"certificate_type": "study", "next_number": 2}
        ).status_code
        == 403
    )
    with admin_engine.connect() as c:
        summary: dict[str, Any] = c.execute(
            text(
                "SELECT summary FROM audit.events WHERE tenant_id = :t "
                "AND action = 'certificate.serial_start_set'"
            ),
            {"t": fresh.tenant_id},
        ).scalar_one()
    assert summary["next_number"] == 413


def test_FR_FIT_028_another_schools_numbers_do_not_move(office: Any, school: Any) -> None:
    def number() -> int:
        with tenant_session(school.tenant_id) as db:
            rows = certificates.serial_numbers(db)
        return next(r.next_number for r in rows if r.certificate_type == "conduct")

    before = number()
    who = office.people["owner"]
    with tenant_session(office.tenant_id, who.user_id) as db:
        start = next(r for r in certificates.serial_numbers(db) if r.certificate_type == "conduct")
        if start.can_set_start:
            certificates.set_serial_start(
                db,
                SerialStartIn(certificate_type="conduct", next_number=start.next_number + 700),
            )
    assert number() == before


# --- registers (FR-FIT-030) ----------------------------------------------------------------------


def test_FR_FIT_030_registers_are_printed_for_binding_and_closed(office: Any, api: Any) -> None:
    C.issued_tc(office)
    who = office.people["office_admin"]
    for kind in ("transfer-certificates", "certificates", "admission-withdrawal"):
        for size in ("a4", "legal", "a3"):
            res = api.call(who, "GET", f"/api/v1/registers/{kind}?paper={size}")
            assert res.status_code == 200, res.text
            assert f'<main class="{size}">' in res.text
            assert "Certified that this register for" in res.text
            assert "Principal (signature and seal)" in res.text
    assert "counter(page)" in templates.REGISTER_STYLE
    assert api.call(who, "GET", "/api/v1/registers/certificates?paper=b5").status_code == 422
