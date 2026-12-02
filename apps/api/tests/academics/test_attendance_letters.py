"""Attendance-shortage parent letters and the append-only letter register (FT-07;
FR-ATT-061..FR-ATT-080; US-4701..US-4705; invariants 1, 3, 4, 5, 7, 11, 14). Synthetic schools
from ``tests/insights/support.py``, built for this module.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
import uuid
from typing import Any

import pytest
import yaml
from pydantic import ValidationError
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.academics import attendance_letters as letters
from app.academics import calendar_service, eligibility
from app.academics import service as academics
from app.academics.attendance_letters_config import LetterTexts, load_letters
from app.academics.attendance_letters_schemas import AttendanceLettersIn
from app.academics.eligibility_schemas import EligibilitySettingsIn
from app.academics.schemas import CalendarPatternIn
from app.core.db import tenant_session
from app.core.errors import NotFound, ValidationFailed
from app.core.subjects import Subject
from app.students import service as students
from app.students.schemas import EnrollmentIn

pytestmark = pytest.mark.db

S = sys.modules["sos_test_insights_support"]

TODAY = dt.date(2026, 11, 13)  # a Friday
WINDOW = (dt.date(2026, 11, 2), dt.date(2026, 11, 27))  # 20 working days (Mon-Fri)
COUNTED = [dt.date(2026, 11, d) for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13)]


# --- the text (pure; FR-ATT-064, FR-ATT-066) ------------------------------------------------------


def test_FR_ATT_062_three_kinds_with_the_statuses_they_fit() -> None:
    cfg = load_letters()
    assert set(cfg.kinds) == {"watch", "below_threshold", "final_notice"}
    assert cfg.kinds["watch"].statuses == ("watch",)
    assert set(cfg.kinds["below_threshold"].statuses) == {"at_risk", "short"}
    assert cfg.kinds["final_notice"].before_cutoff_only is True
    assert [d.key for d in cfg.deliveries] == ["handed", "posted", "whatsapp"]
    assert cfg.text_version >= 1


def test_FR_ATT_066_letters_are_plain_and_never_threaten() -> None:
    cfg = load_letters()
    words = " ".join(
        [cfg.greeting, cfg.invitation, cfg.note, cfg.closing]
        + [k.title for k in cfg.kinds.values()]
        + [p for k in cfg.kinds.values() for p in k.paragraphs]
    ).casefold()
    for banned in ("barred", "debar", "not allowed", "detain", "penalty", "will not"):
        assert banned not in words, banned
    assert "class teacher" in cfg.invitation
    # Every kind states the percentage and the board's rule.
    for kind in cfg.kinds.values():
        joined = " ".join(kind.paragraphs)
        assert "${percent}%" in joined
        assert "${threshold}%" in joined


def test_FR_ATT_066_loader_refuses_a_threat_or_an_unknown_placeholder() -> None:
    raw = json.loads(load_letters().model_dump_json())
    threat = json.loads(json.dumps(raw))
    threat["kinds"]["watch"]["paragraphs"] = ["${student} will be barred from the exam."]
    with pytest.raises(ValidationError, match="plain and factual"):
        LetterTexts.model_validate(threat)
    unknown = json.loads(json.dumps(raw))
    unknown["invitation"] = "Please meet ${class_teacher_phone} at the school office."
    with pytest.raises(ValidationError, match="unknown placeholders"):
        LetterTexts.model_validate(unknown)


def test_FR_ATT_064_the_text_lives_in_a_versioned_file() -> None:
    path = eligibility.__file__.replace("eligibility.py", "attendance_letters.yaml")
    with open(path, encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    assert raw["text_version"] == load_letters().text_version


# --- the school -----------------------------------------------------------------------------------


def _boards(admin: Engine, tenant_id: uuid.UUID, boards: list[str]) -> None:
    with admin.begin() as c:
        c.execute(
            text("UPDATE core.tenants SET boards = :b WHERE id = :t"), {"b": boards, "t": tenant_id}
        )


def _student(school: Any, key: str, roll: str, started_on: dt.date | None = None) -> uuid.UUID:
    sid: uuid.UUID = S.SW.create(
        school, name=f"Synthetica {key.upper()} Rao", section_key=None, admission_no=f"SYN-{key}"
    )
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        students.enrol(
            db,
            S.SW.admin_ctx(school),
            sid,
            EnrollmentIn(section_id=school.ids["section_10a"], roll_no=roll, started_on=started_on),
        )
    school.ids[key] = sid
    return sid


@pytest.fixture(autouse=True)
def _today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(eligibility, "today_ist", lambda: TODAY)


@pytest.fixture(scope="module")
def cbse(world: Any, admin_engine: Engine) -> Any:
    """A CBSE school with a calendar, a window of 2..27 November and Class X students with 10 of
    10 (x1, eligible), 7 of 10 (x2, at_risk), 2 of 10 (x3, short), 0 of 10 (x4, short) and 7 of 9
    (x5, enrolled from 3 November: 77.8%, watch) attended days."""
    s = S.insights_school(admin_engine, S.W.FIXED_YEAR)
    _boards(admin_engine, s.tenant_id, ["CBSE"])
    principal = S.principal_ctx(s)
    with tenant_session(s.tenant_id, principal.user_id) as db:
        calendar_service.set_pattern(
            db, principal, s.ids["year"], CalendarPatternIn(weekly_off=[5, 6], saturdays_off=[])
        )
        eligibility.set_settings(
            db,
            principal,
            s.ids["year"],
            EligibilitySettingsIn(starts_on=WINDOW[0], ends_on=WINDOW[1], class_codes=["X", "XII"]),
            expected_version=0,
        )
    for key, roll in (("x2", "2"), ("x3", "3"), ("x4", "4")):
        _student(s, key, roll)
    _student(s, "x5", "5", started_on=COUNTED[1])
    S.record(
        s,
        "section_10a",
        {
            s.ids["x1"]: ["present"] * 10,
            s.ids["x2"]: ["present"] * 7 + ["absent"] * 3,
            s.ids["x3"]: ["present", "present"] + ["absent"] * 8,
            s.ids["x4"]: ["absent"] * 10,
        },
        COUNTED,
    )
    # 77.8%: at or above 75 but within the 5-point watch margin.
    S.record(s, "section_10a", {s.ids["x5"]: ["present"] * 7 + ["absent"] * 2}, COUNTED[1:])
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE core.tenants SET settings = "
                "jsonb_set(settings, '{certificate_letterhead}', CAST(:h AS jsonb)) WHERE id = :t"
            ),
            {
                "h": json.dumps(
                    {
                        "address_en": "1 Synthetic Road, Guntur",
                        "affiliation": "Synthetic affiliation 0000",
                        "place": "Guntur",
                    }
                ),
                "t": s.tenant_id,
            },
        )
    return s


def _manager(school: Any) -> Any:
    return S.ctx(school, "exam_coordinator", school.people["exam"])


def _issue(school: Any, keys: list[str], kind: str = "below_threshold", **extra: Any) -> Any:
    actor = _manager(school)
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return letters.issue_letters(
            db,
            actor,
            school.ids["section_10a"],
            AttendanceLettersIn(
                student_ids=[school.ids[k] for k in keys],
                kind=kind,
                delivery=extra.get("delivery", "handed"),
            ),
        )


def _events(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    with admin.connect() as c:
        return [
            dict(r._mapping)
            for r in c.execute(
                text(
                    "SELECT resource_id, resource_type, summary FROM audit.events "
                    "WHERE tenant_id = :t AND action = :a ORDER BY seq"
                ),
                {"t": tenant_id, "a": action},
            )
        ]


# --- issuing (FR-ATT-061..FR-ATT-063) -------------------------------------------------------------


def test_FR_ATT_061_issue_keeps_the_figures_and_is_audited(cbse: Any, admin_engine: Engine) -> None:
    batch = _issue(cbse, ["x3", "x2"])
    assert batch.kind == "below_threshold"
    assert batch.as_of == TODAY
    assert batch.section.label == "X-A"
    assert [r.student.student_id for r in batch.letters] == [cbse.ids["x2"], cbse.ids["x3"]]
    x2 = batch.letters[0]
    assert (x2.percent, x2.attended_days, x2.counted_days) == (70.0, 7, 10)
    assert (x2.threshold_percent, x2.window_starts_on, x2.cutoff_on) == (75, *WINDOW)
    assert (x2.status, x2.delivery, x2.text_version) == ("at_risk", "handed", 1)
    assert x2.issued_by_name is not None
    events = [
        e
        for e in _events(admin_engine, cbse.tenant_id, "attendance_letter.issued")
        if e["summary"]["batch_id"] == str(batch.batch_id)
    ]
    assert {e["resource_id"] for e in events} == {r.id for r in batch.letters}
    assert all(e["resource_type"] == "attendance_letter" for e in events)
    assert "Synthetica" not in str(events)


def test_FR_ATT_062_kind_must_fit_the_status(cbse: Any) -> None:
    with pytest.raises(ValidationFailed) as eligible:
        _issue(cbse, ["x1"])  # at or above the threshold: no shortage letter
    assert {e["code"] for e in eligible.value.errors} == {"letter_not_applicable"}
    with pytest.raises(ValidationFailed) as watch:
        _issue(cbse, ["x2"], kind="watch")  # below: a watch letter would understate it
    assert {e["code"] for e in watch.value.errors} == {"letter_not_applicable"}
    watched = _issue(cbse, ["x5"], kind="watch")
    assert watched.letters[0].status == "watch"
    with pytest.raises(ValidationFailed) as other:
        _issue(cbse, ["a1"])  # a student of another section
    assert {e["code"] for e in other.value.errors} == {"student_not_found"}


def test_FR_ATT_062_final_notice_only_before_the_cut_off(
    cbse: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _issue(cbse, ["x4"], kind="final_notice").letters[0].kind == "final_notice"
    monkeypatch.setattr(eligibility, "today_ist", lambda: WINDOW[1] + dt.timedelta(days=1))
    with pytest.raises(ValidationFailed) as late:
        _issue(cbse, ["x4"], kind="final_notice")
    assert "after_cutoff" in {e["code"] for e in late.value.errors}


def test_FR_ATT_062_a_section_outside_the_rule_is_refused(cbse: Any) -> None:
    actor = _manager(cbse)
    with tenant_session(cbse.tenant_id, actor.user_id) as db, pytest.raises(ValidationFailed) as no:
        letters.issue_letters(
            db,
            actor,
            cbse.ids["section_9a"],
            AttendanceLettersIn(student_ids=[cbse.ids["a1"]], kind="watch", delivery="posted"),
        )
    assert {e["code"] for e in no.value.errors} == {"eligibility_not_applied"}


def test_FR_ATT_063_the_register_is_append_only(cbse: Any, admin_engine: Engine) -> None:
    batch = _issue(cbse, ["x2"])
    actor = S.principal_ctx(cbse)
    with (
        tenant_session(cbse.tenant_id, actor.user_id) as db,
        pytest.raises(ProgrammingError, match="permission denied"),
    ):
        db.execute(text("DELETE FROM sis.attendance_letters"))
    with (
        tenant_session(cbse.tenant_id, actor.user_id) as db,
        pytest.raises(ProgrammingError, match="permission denied"),
    ):
        db.execute(text("UPDATE sis.attendance_letters SET delivery = 'posted'"))
    # Even the owner role cannot change an issued letter (the trigger).
    with (
        admin_engine.begin() as c,
        pytest.raises(DBAPIError, match="append-only"),
    ):
        c.execute(
            text("UPDATE sis.attendance_letters SET delivery = 'posted' WHERE id = :i"),
            {"i": batch.letters[0].id},
        )


# --- the register and the prints (FR-ATT-064..FR-ATT-068) -----------------------------------------


def test_FR_ATT_067_register_lists_newest_first_with_filters(cbse: Any) -> None:
    batch = _issue(cbse, ["x3"], delivery="posted")
    actor = S.principal_ctx(cbse)
    with tenant_session(cbse.tenant_id, actor.user_id) as db:
        listed = letters.list_letters(db, actor)
        one = letters.list_letters(db, actor, batch_id=batch.batch_id)
        mine = letters.list_letters(db, actor, student_id=cbse.ids["x3"])
        got = letters.get_letter(db, actor, batch.letters[0].id)
    assert listed.items[0].id == batch.letters[0].id
    assert listed.total >= 1
    assert [i.id for i in one.items] == [batch.letters[0].id]
    assert all(i.student.student_id == cbse.ids["x3"] for i in mine.items)
    assert got.delivery == "posted"
    assert {k.code for k in listed.kinds} == {"watch", "below_threshold", "final_notice"}


def test_FR_ATT_064_letter_page_is_plain_escaped_and_audited(
    cbse: Any, admin_engine: Engine
) -> None:
    batch = _issue(cbse, ["x2"])
    actor = S.principal_ctx(cbse)
    with tenant_session(cbse.tenant_id, actor.user_id) as db:
        page = letters.letter_page(db, actor, batch.letters[0].id)
    assert page.startswith("<!doctype html>")
    assert "Synthetica X2 Rao" in page
    assert "70.0%" in page
    assert "75%" in page
    assert "Please meet the class teacher of X-A" in page
    assert "1 Synthetic Road, Guntur" in page  # the letterhead fields the school filled in
    assert "Synthetic affiliation 0000" in page
    assert "Place: Guntur" in page
    assert "barred" not in page.casefold()
    assert "<script" not in page
    event = _events(admin_engine, cbse.tenant_id, "attendance_letter.printed")[-1]
    assert event["resource_id"] == batch.letters[0].id


def test_FR_ATT_065_batch_page_prints_one_page_per_letter(cbse: Any, admin_engine: Engine) -> None:
    batch = _issue(cbse, ["x4", "x2", "x3"])
    actor = S.principal_ctx(cbse)
    with tenant_session(cbse.tenant_id, actor.user_id) as db:
        page = letters.batch_page(db, actor, batch.batch_id)
    assert page.count("<article>") == 3
    # Roll order: x2 (2), x3 (3), x4 (4).
    assert page.index("Synthetica X2 Rao") < page.index("Synthetica X3 Rao")
    assert page.index("Synthetica X3 Rao") < page.index("Synthetica X4 Rao")
    event = _events(admin_engine, cbse.tenant_id, "attendance_letters.batch_printed")[-1]
    assert event["resource_id"] == batch.batch_id
    assert event["summary"]["letters"] == 3


def test_SEC_015_class_teacher_and_other_school_get_404(cbse: Any, world: Any) -> None:
    batch = _issue(cbse, ["x2"])
    ct = S.ct_ctx(cbse)  # class teacher of 9A
    with tenant_session(cbse.tenant_id, ct.user_id) as db:
        with pytest.raises(NotFound):
            letters.get_letter(db, ct, batch.letters[0].id)
        with pytest.raises(NotFound):
            letters.batch_page(db, ct, batch.batch_id)
        with pytest.raises(NotFound):
            letters.list_letters(db, ct, section_id=cbse.ids["section_10a"])
        assert letters.list_letters(db, ct).items == []
    other = S.ctx(world.b, "principal", world.b.people["owner"])
    with tenant_session(world.b.tenant_id, other.user_id) as db, pytest.raises(NotFound):
        letters.get_letter(db, other, batch.letters[0].id)


def test_FR_ATT_077_access_report_lists_the_letters(cbse: Any) -> None:
    _issue(cbse, ["x4"])
    with tenant_session(cbse.tenant_id, cbse.people["owner"].user_id) as db:
        sections = academics.subject_report(db, Subject("student", cbse.ids["x4"]))
    found = next(s for s in sections if s.title == "Attendance letters to parents")
    assert found.class_key == "attendance_and_marks"
    assert found.rows[0][1] in {"Below the board's threshold", "Final letter before the cut-off"}


def test_FR_ATT_078_logs_carry_no_names(
    cbse: Any, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    capsys.readouterr()
    batch = _issue(cbse, ["x2"])
    actor = S.principal_ctx(cbse)
    with tenant_session(cbse.tenant_id, actor.user_id) as db:
        letters.batch_page(db, actor, batch.batch_id)
    captured = capsys.readouterr()
    logs = captured.out + captured.err + caplog.text
    assert "Synthetica X2 Rao" not in logs
    assert "SYN-x2" not in logs


def test_FR_ATT_079_the_message_audience_has_only_whatsapp_letters(cbse: Any) -> None:
    handed = _issue(cbse, ["x2"])
    sent = _issue(cbse, ["x3", "x4"], delivery="whatsapp")
    actor = S.principal_ctx(cbse)
    with tenant_session(cbse.tenant_id, actor.user_id) as db:
        none = academics.attendance_letter_audience(db, actor, handed.batch_id)
        some = academics.attendance_letter_audience(db, actor, sent.batch_id)
    assert (none.letters, none.other_letters) == ((), 1)
    assert {m.student_id for m in some.letters} == {cbse.ids["x3"], cbse.ids["x4"]}
    assert {m.as_of for m in some.letters} == {"13 Nov 2026"}
    assert {m.percent for m in some.letters} == {"20.0", "0.0"}


# --- routes (FR-ATT-080; SEC-003) -----------------------------------------------------------------


def test_FR_ATT_080_routes_guard_idempotency_and_print_csp(cbse: Any, api: Any) -> None:
    section = cbse.ids["section_10a"]
    path = f"/api/v1/sections/{section}/attendance-letters"
    body = {"student_ids": [str(cbse.ids["x2"])], "kind": "below_threshold", "delivery": "handed"}
    key = {"Idempotency-Key": uuid.uuid4().hex}
    made = api.call(cbse.people["principal"], "POST", path, json=body, headers=key)
    assert made.status_code == 201, made.text
    again = api.call(cbse.people["principal"], "POST", path, json=body, headers=key)
    assert again.json()["batch_id"] == made.json()["batch_id"]
    # Reading is not issuing: the office and the class teacher may not issue.
    assert api.call(cbse.people["office_admin"], "POST", path, json=body).status_code == 403
    assert api.call(cbse.people["ct"], "POST", path, json=body).status_code == 403
    letter_id = made.json()["letters"][0]["id"]
    printed = api.call(
        cbse.people["office_admin"], "GET", f"/api/v1/attendance-letters/{letter_id}/print"
    )
    assert printed.status_code == 200
    assert printed.headers["content-type"].startswith("text/html")
    assert "style-src 'sha256-" in printed.headers["content-security-policy"]
    assert printed.headers["cache-control"] == "no-store"
    batch = api.call(
        cbse.people["principal"],
        "GET",
        f"/api/v1/attendance-letter-batches/{made.json()['batch_id']}/print",
    )
    assert batch.status_code == 200
    listed = api.call(cbse.people["exam"], "GET", "/api/v1/attendance-letters")
    assert listed.status_code == 200
    assert listed.json()["items"]
    teacher = api.call(cbse.people["ct"], "GET", f"/api/v1/attendance-letters/{letter_id}")
    assert teacher.status_code == 404
    unknown = api.call(
        cbse.people["principal"], "GET", f"/api/v1/attendance-letters/{uuid.uuid4()}"
    )
    assert unknown.status_code == 404
