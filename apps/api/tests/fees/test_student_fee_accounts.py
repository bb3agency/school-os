"""The student record's fee accounts (FR-FEE-281; F13; lead decision D99, PO to confirm).

``GET /students/{id}/fee-accounts`` feeds the fee card of the student record: every fee account
of the student, newest year first, with the balance due and the overdue amount, for school-wide
holders of ``fee.collect`` or ``finance.read`` while fees are on. A teacher, a section-scoped
collector (invariant 3: fee data is school-wide only) and another school are refused; while fees
are off the route is 404 ``module_hidden`` and the web hides the card. Synthetic data only.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine

pytestmark = pytest.mark.db

F: Any = __import__("sys").modules["sos_test_fees_support"]
W = F.W


def _path(student_id: uuid.UUID) -> str:
    return f"/api/v1/students/{student_id}/fee-accounts"


def test_FR_FEE_281_fee_readers_see_the_students_accounts(school: Any, api: Any) -> None:
    sid = F.student(school)
    account_id = F.account(school, sid)
    for role in ("accountant", "office_staff", "principal", "auditor_readonly"):
        res = api.call(school.people[role], "GET", _path(sid))
        assert res.status_code == 200, (role, res.text)
        [row] = res.json()
        assert row["account_id"] == str(account_id)
        assert row["student_id"] == str(sid)
        assert row["status"] == "open"
        assert Decimal(row["balance"]) > 0
        assert Decimal(row["overdue"]) >= 0


def test_FR_FEE_281_a_student_without_an_account_has_an_empty_list(school: Any, api: Any) -> None:
    F.ensure_setup(school)
    sid = F.student(school)  # enrolled after the plan was applied: no account yet
    res = api.call(school.people["accountant"], "GET", _path(sid))
    assert res.status_code == 200, res.text
    assert res.json() == []


def test_FR_FEE_281_teachers_and_section_scoped_collectors_are_refused(
    school: Any, api: Any
) -> None:
    sid = F.student(school)
    F.account(school, sid)
    for role in ("class_teacher", "teacher", "scoped_collector"):
        res = api.call(school.people[role], "GET", _path(sid))
        assert res.status_code == 403, (role, res.text)


def test_FR_FEE_281_unknown_student_and_other_school_are_404(
    school: Any, world: Any, api: Any, admin_engine: Engine
) -> None:
    sid = F.student(school)
    F.account(school, sid)
    assert api.call(school.people["accountant"], "GET", _path(uuid.uuid4())).status_code == 404
    with F.fees_on(admin_engine, world.b.tenant_id):
        res = api.call(world.b.people["owner"], "GET", _path(sid))
        assert res.status_code == 404, res.text


def test_FR_FEE_281_fees_off_is_module_hidden(school: Any, api: Any, admin_engine: Engine) -> None:
    sid = F.student(school)
    F.enable(admin_engine, school.tenant_id, on=False)
    try:
        res = api.call(school.people["accountant"], "GET", _path(sid))
    finally:
        F.enable(admin_engine, school.tenant_id)
    assert res.status_code == 404, res.text
    assert res.json()["code"] == "module_hidden"
