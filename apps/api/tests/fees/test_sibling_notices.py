"""Notices of new sibling concession suggestions (wave F10; US-4804; FR-FEE-266..275; lead
defaults, PO to confirm).

Synthetic data only. Each test makes its own school (the notices are counts over the whole
school), with fees on and the members of the fee tests. A notice is an in-app notification to
the holders of ``fee.concession.request``; nothing is ever requested or applied by it.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.db import tenant_session
from app.fees import service as fees
from app.fees import siblings
from app.fees.schemas import PlanApplyIn
from app.fees.sibling_schemas import SiblingRuleIn, SiblingTierIn
from app.students import service as students
from app.students.schemas import StudentCreate

pytestmark = pytest.mark.db
F: Any = __import__("sys").modules["sos_test_fees_support"]
SW = F.SW
W = F.W
TEMPLATE = "fee.sibling_suggestions.new"


@pytest.fixture
def fresh(world: Any, admin_engine: Engine) -> Any:
    F.install()
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin_engine, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    for role in ("principal", "office_admin", "office_staff", "accountant", "teacher"):
        s.people[role] = W.add_member(admin_engine, s.tenant_id, [role])
    F.enable(admin_engine, s.tenant_id)
    return s


def _rule(school: Any, *, enabled: bool = True) -> Any:
    setup = F.ensure_setup(school)
    current = F.call(school, "accountant", fees.get_sibling_rule)
    body = SiblingRuleIn(
        enabled=enabled,
        order_by="date_of_birth",
        head_ids=[setup.tui],
        tiers=[SiblingTierIn(from_position=2, basis="percent", value=Decimal("10.00"))],
        cap=None,
    )
    return F.call(
        school, "accountant", fees.save_sibling_rule, body, expected_version=current.version
    )


def _child(school: Any, dob: str, guardian: uuid.UUID | None = None) -> tuple[uuid.UUID, Any]:
    SW.configure_keyring()
    name = f"Synthetica Notice {uuid.uuid4().hex[:6]}"
    values = SW.identity_values(name, dob, "Kommineni Ramana", "Kommineni Sarada")
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        sid = students.create_student(
            db,
            SW.admin_ctx(school),
            StudentCreate(values=values, section_id=school.ids["section_9a"]),
        ).id
    if guardian is None:
        guardian = SW.add_guardian(school, sid, full_name="Synthetica Notice Guardian")
    else:
        SW.add_guardian(school, sid, guardian_id=guardian)
    return sid, guardian


def _apply(school: Any) -> Any:
    setup = F.ensure_setup(school)
    return F.call(
        school,
        "accountant",
        fees.apply_plan,
        setup.plan_id,
        PlanApplyIn(section_ids=[school.ids["section_9a"]], include_past_instalments=True),
    )


def _notices(admin: Engine, school: Any, who: str = "office_admin") -> list[dict[str, Any]]:
    with admin.connect() as c:
        rows = c.execute(
            text(
                "SELECT params, resource_type, resource_id FROM ops.notifications "
                "WHERE tenant_id = :t AND recipient_membership_id = :m AND template_key = :k "
                "ORDER BY created_at, id"
            ),
            {"t": school.tenant_id, "m": school.people[who].membership_id, "k": TEMPLATE},
        ).mappings()
        return [dict(r) for r in rows]


def _count(admin: Engine, school: Any, sql: str) -> int:
    with admin.connect() as c:
        value: object = c.execute(text(sql), {"t": school.tenant_id}).scalar_one()
    return int(str(value))


def test_FR_FEE_266_a_plan_apply_tells_the_concession_requesters(
    fresh: Any, admin_engine: Engine
) -> None:
    _rule(fresh)
    _elder, guardian = _child(fresh, "2012-01-10")
    _child(fresh, "2014-02-20", guardian)
    _apply(fresh)

    (notice,) = _notices(admin_engine, fresh)
    assert notice["params"] == {"families": 1, "children": 1}
    assert notice["resource_type"] == "fee_sibling_suggestions"
    assert notice["resource_id"] == fresh.ids["year"]
    # Counts only: no names, ids of students or amounts (FR-FEE-272).
    assert "Synthetica" not in str(notice)
    # Holders of fee.concession.request only (the teacher holds no fee permission).
    assert _notices(admin_engine, fresh, "teacher") == []
    # FR-FEE-271: nothing is requested or applied.
    assert (
        _count(admin_engine, fresh, "SELECT count(*) FROM fin.concessions WHERE tenant_id = :t")
        == 0
    )
    assert (
        _count(
            admin_engine,
            fresh,
            "SELECT count(*) FROM fin.sibling_suggestion_notices WHERE tenant_id = :t "
            "AND trigger = 'plan_applied'",
        )
        == 1
    )


def test_FR_FEE_267_once_per_family_and_rule_version(fresh: Any, admin_engine: Engine) -> None:
    _rule(fresh)
    _elder, guardian = _child(fresh, "2012-01-10")
    _child(fresh, "2014-02-20", guardian)
    _apply(fresh)
    assert len(_notices(admin_engine, fresh)) == 1
    # A third child of the same family under the same rule version: not told again.
    _child(fresh, "2016-03-30", guardian)
    _apply(fresh)
    assert len(_notices(admin_engine, fresh)) == 1
    # A new family is told (only that family is counted).
    _other_elder, other = _child(fresh, "2011-05-05")
    _child(fresh, "2013-06-06", other)
    _apply(fresh)
    notices = _notices(admin_engine, fresh)
    assert [n["params"] for n in notices] == [
        {"families": 1, "children": 1},
        {"families": 1, "children": 1},
    ]
    # A new rule version may tell every family again.
    _rule(fresh)
    _child(fresh, "2017-07-07", other)
    _apply(fresh)
    latest = _notices(admin_engine, fresh)[-1]["params"]
    assert latest["families"] == 2
    assert latest["children"] == 4


def test_FR_FEE_268_no_rule_or_rule_off_tells_nobody(fresh: Any, admin_engine: Engine) -> None:
    _elder, guardian = _child(fresh, "2012-01-10")
    _child(fresh, "2014-02-20", guardian)
    _apply(fresh)
    assert _notices(admin_engine, fresh) == []
    _rule(fresh, enabled=False)
    _child(fresh, "2016-03-30", guardian)
    _apply(fresh)
    assert _notices(admin_engine, fresh) == []


def test_FR_FEE_269_requested_children_are_not_suggested_again(
    fresh: Any, admin_engine: Engine
) -> None:
    from app.fees.sibling_schemas import SiblingRequestsIn

    _rule(fresh)
    _elder, guardian = _child(fresh, "2012-01-10")
    younger, _ = _child(fresh, "2014-02-20", guardian)
    _apply(fresh)
    account = F.account(fresh, younger)
    F.call(
        fresh,
        "office_admin",
        fees.request_sibling_concessions,
        SiblingRequestsIn(academic_year_id=fresh.ids["year"], account_ids=[account]),
    )
    # A new rule version: the requested child is no longer "suggested", so nothing to tell.
    _rule(fresh)
    _child(fresh, "2020-01-01")  # an only child: no family
    _apply(fresh)
    assert len(_notices(admin_engine, fresh)) == 1


def test_FR_FEE_270_fees_off_and_dry_runs_tell_nobody(fresh: Any, admin_engine: Engine) -> None:
    _rule(fresh)
    _elder, guardian = _child(fresh, "2012-01-10")
    _child(fresh, "2014-02-20", guardian)
    setup = F.ensure_setup(fresh)
    F.call(
        fresh,
        "accountant",
        fees.apply_plan,
        setup.plan_id,
        PlanApplyIn(
            section_ids=[fresh.ids["section_9a"]], include_past_instalments=True, dry_run=True
        ),
    )
    assert _notices(admin_engine, fresh) == []
    F.enable(admin_engine, fresh.tenant_id, on=False)
    try:
        with tenant_session(fresh.tenant_id) as db:
            assert siblings.notify_new_suggestions(db, None, trigger="admission") == 0
    finally:
        F.enable(admin_engine, fresh.tenant_id)
    with pytest.raises(ValueError, match="by_hand"), tenant_session(fresh.tenant_id) as db:
        siblings.notify_new_suggestions(db, None, trigger="by_hand")


def test_FR_FEE_273_another_schools_families_are_never_counted(
    fresh: Any, world: Any, admin_engine: Engine
) -> None:
    other = W.School(W.provision_school())
    other.people["owner"] = W.add_member(admin_engine, other.tenant_id, ["owner"])
    W.build_structure(other, other.people["owner"])
    for role in ("office_admin", "accountant"):
        other.people[role] = W.add_member(admin_engine, other.tenant_id, [role])
    F.enable(admin_engine, other.tenant_id)
    _rule(other)
    _elder, guardian = _child(other, "2012-01-10")
    _child(other, "2014-02-20", guardian)
    _apply(other)
    assert len(_notices(admin_engine, other)) == 1
    _rule(fresh)
    _apply(fresh)
    assert _notices(admin_engine, fresh) == []


def test_FR_FEE_274_the_notice_table_is_append_only(fresh: Any, admin_engine: Engine) -> None:
    _rule(fresh)
    _elder, guardian = _child(fresh, "2012-01-10")
    _child(fresh, "2014-02-20", guardian)
    _apply(fresh)
    with tenant_session(fresh.tenant_id) as db:
        for sql in (
            "UPDATE fin.sibling_suggestion_notices SET children = 2",
            "DELETE FROM fin.sibling_suggestion_notices",
        ):
            with pytest.raises(DBAPIError), db.begin_nested():
                db.execute(text(sql))
