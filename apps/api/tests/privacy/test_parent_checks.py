"""DPDP Rules 2025, Rule 10: every consent records how the office checked the parent
(FR-DPDP-067..FR-DPDP-071; docs/privacy/dpdp-rule10-gap-check.md). Synthetic data only.

Covers both consent registers (optional purposes, ADR-0049; APAAR, ADR-0039): ``given`` needs
``parent_check``; ``guardian_on_record`` needs the guardian on the student's record; the check is
kept on the entry, in the audit event and in the access report; the readiness checklist counts
consents without a check and students who are now 18 and still rest on a parent's consent.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.apaar import subjects as apaar_subjects
from app.core.db import tenant_session
from app.core.subjects import Subject
from app.privacy import consents_subjects, readiness_service
from app.privacy.readiness_service import _adult_on

pytestmark = pytest.mark.db
CP = sys.modules["sos_test_consent_support"]
EX = sys.modules["sos_test_exports_objects"]
TESTS = Path(__file__).resolve().parents[1]
BASE = "/api/v1/students/{}/consents"
READINESS = "/api/v1/privacy/readiness"


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


A = _load("sos_test_apaar_support", TESTS / "apaar" / "support.py")
SW = sys.modules["sos_test_student_world"]


@pytest.fixture(scope="module")
def school(world: Any, admin_engine: Engine) -> Any:
    """A school of its own, so the checklist counts start from nothing."""
    return EX.build_school(admin_engine)


def _record(api: Any, who: Any, sid: uuid.UUID, body: dict[str, Any]) -> Any:
    return api.call(
        who, "POST", BASE.format(sid), json=body, headers={"Idempotency-Key": uuid.uuid4().hex}
    )


def _codes(res: Any) -> set[tuple[str, str]]:
    return {(e["field"], e["code"]) for e in res.json().get("errors", [])}


def _item(api: Any, school: Any) -> dict[str, Any]:
    out = api.call(school.people["principal"], "GET", READINESS).json()
    return next(i for i in out["items"] if i["key"] == "parent_checks")


def test_FR_DPDP_069_adult_age_is_completed_years() -> None:
    today = dt.date(2026, 11, 15)
    assert _adult_on(dt.date(2008, 11, 15), today) is True
    assert _adult_on(dt.date(2008, 11, 16), today) is False
    # Born on 29 February: 18 on 1 March.
    assert _adult_on(dt.date(2008, 2, 29), dt.date(2026, 2, 28)) is False
    assert _adult_on(dt.date(2008, 2, 29), dt.date(2026, 3, 1)) is True


def test_FR_DPDP_068_070_071_079_parent_checks_in_both_registers_and_the_checklist(
    school: Any, api: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    staff = school.people["office_staff"]
    admin = school.people["office_admin"]
    assert _item(api, school)["status"] == "not_applicable"

    # Optional purpose: no check -> 422; "on the record" without the guardian -> 422.
    pid = CP.shared_purpose(api, school, admin_engine)
    sid = CP.student(school)
    doc = CP.signed_form(admin_engine, school, staff)
    missing = _record(api, staff, sid, {**CP.given(pid, doc), "parent_check": None})
    assert missing.status_code == 422
    assert ("parent_check", "parent_check_required") in _codes(missing)
    on_record = _record(api, staff, sid, CP.given(pid, doc, parent_check="guardian_on_record"))
    assert on_record.status_code == 422
    assert ("guardian_id", "guardian_required") in _codes(on_record)
    guardian = SW.add_guardian(school, sid, full_name="Synthetica Parent", phone="9876509876")
    ok = _record(
        api,
        staff,
        sid,
        CP.given(pid, doc, parent_check="guardian_on_record", guardian_id=str(guardian)),
    )
    assert ok.status_code == 201, ok.text
    state = next(p for p in ok.json()["purposes"] if p["purpose_id"] == str(pid))
    assert state["current"]["parent_check"] == "guardian_on_record"
    # A refusal needs no check (it is not a consent).
    sid_refused = CP.student(school)
    refused = _record(api, staff, sid_refused, CP.refused(pid))
    assert refused.status_code == 201, refused.text

    # APAAR register: the same rules.
    apaar_sid = A.student(school)
    form = A.signed_form(admin_engine, school, admin)
    res = A.record(api, admin, apaar_sid, {**A.given(form), "parent_check": None})
    assert res.status_code == 422
    assert ("parent_check", "parent_check_required") in _codes(res)
    res = A.record(api, admin, apaar_sid, A.given(form))
    assert res.status_code == 201, res.text
    assert res.json()["current"]["parent_check"] == "identity_document_seen"

    # Audit events carry the code; never a name or a number.
    with admin_engine.connect() as c:
        summaries = [
            r[0]
            for r in c.execute(
                text(
                    "SELECT summary FROM audit.events WHERE tenant_id = :t "
                    "AND action IN ('consent.recorded', 'apaar.consent.recorded') "
                    "AND summary->>'status' = 'given'"
                ),
                {"t": school.tenant_id},
            )
        ]
    assert sorted(s["parent_check"] for s in summaries) == [
        "guardian_on_record",
        "identity_document_seen",
    ]

    # The access report says how the parent was checked.
    SW.configure_keyring()
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        subject = Subject(kind="student", id=sid)
        (section,) = consents_subjects.subject_report(db, subject)
        assert "Parent checked by" in section.columns
        assert "Guardian on record" in section.rows[0]
        (section,) = apaar_subjects.subject_report(db, Subject(kind="student", id=apaar_sid))
        assert "Identity document seen" in section.rows[0]

    # The checklist: two current consents, both checked; nobody is 18 yet.
    item = _item(api, school)
    assert item["status"] == "done", item
    assert item["detail"] == {"given": 2, "without_check": 0, "students_now_adult": 0}

    # A consent recorded before 0110 (no check) and a student who is now 18: to do.
    with admin_engine.begin() as c:
        c.execute(
            text("ALTER TABLE sis.apaar_consents DISABLE TRIGGER USER"),
        )
        c.execute(
            text("UPDATE sis.apaar_consents SET parent_check = NULL WHERE student_id = :s"),
            {"s": apaar_sid},
        )
        c.execute(text("ALTER TABLE sis.apaar_consents ENABLE TRIGGER USER"))
    # The synthetic students were born on 14 March 2012: with the age set to 14 they count as
    # "now an adult" (the real age is 18; the arithmetic is tested above).
    monkeypatch.setattr(readiness_service, "ADULT_AGE", 14)
    item = _item(api, school)
    assert item["status"] == "todo"
    assert item["detail"] == {"given": 2, "without_check": 1, "students_now_adult": 2}
