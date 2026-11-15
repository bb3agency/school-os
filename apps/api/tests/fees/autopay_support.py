"""UPI Autopay test objects (ADR-0064; synthetic data only, the fake providers, no network).

Loaded by path from ``tests/fees`` (after ``support.py`` and ``online_support.py``). A school of
its own (:func:`make_school`) with fees on, the fee roles, a connected payment account and a
monthly Class IX plan of three instalments (tomorrow, in 31 and in 61 days): tuition 3,000 and
exam 500 (collectable) plus transport 1,000 (taxable: never collected by SchoolOS) each, and a
flat late fee of 50.

- :func:`account_with_guardian` makes a fresh student, fee account and guardian.
- :func:`start` plays the guardian on the Autopay page (the parent link and its POST) and
  returns the registration at the fake provider; :func:`authorize` approves it there and
  delivers the signed ``token.confirmed`` webhook.
- :func:`debit_paid` / :func:`debit_failed` run the bank and deliver ``payment.*``.
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.fees import autopay
from app.fees import service as fees
from app.fees.providers.autopay import Debit, Mandate
from app.fees.providers.autopay_fake import STATE, webhook_body
from app.fees.schemas import FeePlanCreate, HeadCreate, InstalmentIn, LateFeeRule, PlanLineIn
from app.public import service as public

F: Any = sys.modules["sos_test_fees_support"]
P: Any = sys.modules["sos_test_fees_online_support"]
W: Any = F.W
D = Decimal
PUBLIC_BASE = "https://app.example.test"
CURRENT = "/api/v1/public/links/current"


def make_school(admin: Engine) -> Any:
    F.install()
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    for role in ("principal", "office_admin", "office_staff", "accountant", "auditor_readonly"):
        s.people[role] = W.add_member(admin, s.tenant_id, [role])
    F.enable(admin, s.tenant_id)
    heads = {}
    for code, name, kind, exempt in (
        ("TUI", "Tuition fee", "tuition", True),
        ("EXM", "Exam fee", "exam", True),
        ("BUS", "Transport fee", "transport", False),
    ):
        heads[code] = F.call(
            s,
            "accountant",
            fees.create_head,
            HeadCreate(code=code, name=name, kind=kind, gst_exempt=exempt),
        ).id
    today = F.today()
    dues = [today + dt.timedelta(days=d) for d in (1, 31, 61)]
    plan = F.call(
        s,
        "accountant",
        fees.create_plan,
        FeePlanCreate(
            academic_year_id=s.ids["year"],
            class_id=s.ids["class_ix"],
            name="Class IX monthly",
            lines=[
                PlanLineIn(head_id=heads["TUI"], annual_amount=D("9000.00")),
                PlanLineIn(head_id=heads["EXM"], annual_amount=D("1500.00")),
                PlanLineIn(head_id=heads["BUS"], annual_amount=D("3000.00")),
            ],
            instalments=[
                InstalmentIn(
                    instalment_no=i + 1,
                    label=f"Month {i + 1}",
                    due_on=due,
                    amounts={
                        heads["TUI"]: D("3000.00"),
                        heads["EXM"]: D("500.00"),
                        heads["BUS"]: D("1000.00"),
                    },
                )
                for i, due in enumerate(dues)
            ],
            late_fee_rule=LateFeeRule(kind="flat_per_instalment", amount=D("50.00")),
        ),
    )
    plan = F.call(s, "accountant", fees.activate_plan, plan.id, expected_version=plan.version)
    s.ids["autopay_plan"] = plan.id
    s.ids["heads"] = heads
    s.ids["dues"] = dues
    return s


def account_with_guardian(school: Any) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """``(student, account, guardian)``: a fresh 9A student charged the monthly plan."""
    sid = F.student(school)
    from app.fees.schemas import PlanApplyIn

    F.call(
        school,
        "accountant",
        fees.apply_plan,
        school.ids["autopay_plan"],
        PlanApplyIn(section_ids=[school.ids["section_9a"]], include_past_instalments=True),
    )
    with tenant_session(school.tenant_id) as s:
        raw: object = s.execute(
            text("SELECT id FROM fin.student_fee_accounts WHERE student_id = :s"), {"s": sid}
        ).scalar_one()
    guardian: uuid.UUID = F.SW.add_guardian(school, sid, full_name="Synthetic Autopay Parent")
    return sid, uuid.UUID(str(raw)), guardian


def switch_on(school: Any) -> None:
    from app.fees.autopay_schemas import AutopayPlanIn, AutopaySettingsIn

    F.call(
        school,
        "accountant",
        fees.put_autopay_settings,
        AutopaySettingsIn(enabled=True),
        expected_version=None,
    )
    F.call(
        school,
        "accountant",
        fees.set_autopay_plan,
        school.ids["autopay_plan"],
        AutopayPlanIn(enabled=True),
    )


def parent_link(school: Any, account_id: uuid.UUID, guardian_id: uuid.UUID) -> str:
    owner = school.people["owner"]
    with tenant_session(school.tenant_id, owner.user_id) as db:
        issued = public.issue_parent_link(
            db,
            kind="parent_autopay",
            target_id=account_id,
            guardian_id=guardian_id,
            created_by=owner.user_id,
        )
    assert issued.key is not None
    return issued.key


def public_call(client: TestClient, method: str, path: str, key: str) -> Any:
    psup: Any = sys.modules["sos_test_public_support"]
    return psup.public_call(client, method, path, token=key)


def start(client: TestClient, key: str) -> dict[str, Any]:
    """The guardian taps "Start Autopay": where the page sends them."""
    res = public_call(client, "POST", CURRENT + "/autopay", key)
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    return out


def mandate_row(admin: Engine, account_id: uuid.UUID) -> dict[str, Any]:
    rows = P.rows(
        admin,
        "SELECT * FROM fin.autopay_mandates WHERE account_id = :a ORDER BY created_at DESC",
        a=account_id,
    )
    assert rows
    row: dict[str, Any] = rows[0]
    return row


def remote(admin: Engine, account_id: uuid.UUID) -> Mandate:
    return STATE.mandates[mandate_row(admin, account_id)["provider_link_id"]]


def deliver_token(school: Any, api: Any, conn: Any, event: str, mandate: Mandate) -> Any:
    res = P.deliver(api, conn, webhook_body(event, mandate=mandate))
    assert res.status_code == 200, res.text
    P.process(school)
    return res


def authorize(school: Any, api: Any, conn: Any, admin: Engine, account_id: uuid.UUID) -> Mandate:
    m = STATE.authorize(mandate_row(admin, account_id)["provider_link_id"])
    deliver_token(school, api, conn, "token.confirmed", m)
    return m


def debits(admin: Engine, account_id: uuid.UUID) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = P.rows(
        admin,
        "SELECT * FROM fin.autopay_debits WHERE account_id = :a ORDER BY instalment_no, attempt_no",
        a=account_id,
    )
    return out


def run(school: Any) -> dict[str, int]:
    out: dict[str, int] = autopay.run(school.tenant_id)
    return out


def bank(school: Any, api: Any, conn: Any, order_id: str, *, success: bool = True) -> Debit:
    """The notice window passes, the bank runs the debit and the webhook comes in."""
    STATE.age(order_id)
    done = STATE.execute(order_id, success=success)
    event = "payment.captured" if done.status == "captured" else "payment.failed"
    res = P.deliver(api, conn, webhook_body(event, debit=done))
    assert res.status_code == 200, res.text
    P.process(school)
    return done


def set_retry_today(admin: Engine, debit_id: Any) -> None:
    with admin.begin() as c:
        c.execute(
            text("UPDATE fin.autopay_debits SET next_attempt_on = current_date WHERE id = :i"),
            {"i": debit_id},
        )


def active_mandate(
    school: Any, api: Any, conn: Any, admin: Engine, client: TestClient
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """A fresh account with an active mandate: ``(student, account, guardian)``."""
    sid, account, guardian = account_with_guardian(school)
    start(client, parent_link(school, account, guardian))
    authorize(school, api, conn, admin, account)
    assert mandate_row(admin, account)["status"] == "active"
    return sid, account, guardian
