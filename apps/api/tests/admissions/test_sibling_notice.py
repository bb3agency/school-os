"""Admitting a younger sibling tells the concession requesters that the family now qualifies
under the school's sibling rule (wave F10; US-4804; FR-FEE-266..275). Synthetic data only."""

from __future__ import annotations

import sys
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.fees import service as fees
from app.fees.sibling_schemas import SiblingRuleIn, SiblingTierIn

pytestmark = pytest.mark.db
S = sys.modules["sos_test_admissions_support"]

BASE = S.BASE
SW = S.SW
IF1 = {"If-Match": 'W/"1"'}
TEMPLATE = "fee.sibling_suggestions.new"


def _notices(admin: Engine, school: Any) -> list[dict[str, Any]]:
    with admin.connect() as c:
        rows: Any = c.execute(
            text(
                "SELECT params FROM ops.notifications WHERE tenant_id = :t "
                "AND recipient_membership_id = :m AND template_key = :k"
            ),
            {
                "t": school.tenant_id,
                "m": school.people["office_admin"].membership_id,
                "k": TEMPLATE,
            },
        ).scalars()
        return list(rows)


def test_FR_FEE_266_admitting_a_younger_sibling_tells_the_office(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    fs = S.fees_support()
    fs.enable(admin_engine, school.tenant_id)
    setup = fs.ensure_setup(school)
    current = fs.call(school, "accountant", fees.get_sibling_rule)
    fs.call(
        school,
        "accountant",
        fees.save_sibling_rule,
        SiblingRuleIn(
            enabled=True,
            order_by="date_of_birth",
            head_ids=[setup.tui],
            tiers=[SiblingTierIn(from_position=2, basis="percent", value=Decimal("10.00"))],
        ),
        expected_version=current.version,
    )
    phone = S.phone_number()
    elder = SW.create(school, name="Synthetica Elder Notice", section_key="section_9a")
    guardian = SW.add_guardian(school, elder, full_name="Synthetic Father", phone=phone)
    res = api.call(
        school.people["office_staff"],
        "POST",
        f"{BASE}/enquiries",
        json={
            "academic_year_id": str(school.ids["year"]),
            "class_id": str(school.ids["class_ix"]),
            "child_first_name": "Younger",
            "guardian_name": "Synthetic Father",
            "phone": phone,
            "source": "walk_in",
            "sibling_guardian_id": str(guardian),
        },
    )
    assert res.status_code == 201, res.text
    enquiry = res.json()["id"]
    assert _notices(admin_engine, school) == []
    res = api.call(
        school.people["principal"],
        "POST",
        f"{BASE}/enquiries/{enquiry}:admit",
        json={
            "full_name": "Synthetica Younger Notice",
            "date_of_birth": "2014-05-01",
            "admission_no": f"N/{uuid.uuid4().hex[:6]}",
            "admission_date": S.ADMITTED.isoformat(),
            "section_id": str(school.ids["section_9a"]),
            "relationship": "father",
            "link_sibling_guardian": True,
            "fee": {"plan_id": str(setup.plan_id), "amount": "500.00", "mode": "cash"},
        },
        headers=IF1,
    )
    assert res.status_code == 201, res.text
    assert _notices(admin_engine, school) == [{"families": 1, "children": 1}]
    with admin_engine.connect() as c:
        trigger: object = c.execute(
            text("SELECT trigger FROM fin.sibling_suggestion_notices WHERE tenant_id = :t"),
            {"t": school.tenant_id},
        ).scalar_one()
        requests: object = c.execute(
            text("SELECT count(*) FROM fin.concessions WHERE tenant_id = :t"),
            {"t": school.tenant_id},
        ).scalar_one()
    assert trigger == "admission"
    assert requests == 0  # FR-FEE-271: never a request by itself
