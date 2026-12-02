"""School groups and consolidated invoices (FA-09; ADR-0069; FR-PLT-035..FR-PLT-060).

Pure consolidation (lines per school, discount bands, rounding), then the operator API on a
synthetic control plane: roles allowed and denied, attach/detach, the group billing account,
the consolidated invoice (preview, draft, GST lines, issue, payment, void, discard), past due
through a group invoice, and what a school still sees. All data is synthetic.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.db import platform_session
from app.platform import billing, groups
from app.platform.common import config, today_ist
from app.platform.permissions import catalog
from app.platform.schemas import PaymentIn

from .conftest import (
    Api,
    MakeOperator,
    Operator,
    billing_account_payload,
    letters,
    provision_payload,
)

D = Decimal
RULE = groups.DiscountRule(
    applies_to=frozenset({"subscription", "per_student"}),
    bands=(groups.DiscountBand(2, D("5.00")), groups.DiscountBand(5, D("10.00"))),
    description="Group discount {percent}% for {school}",
    verified=False,
)


def _line(kind: str, amount: str, *, rate: str = "18", desc: str = "SchoolOS Standard") -> Any:
    return groups.SourceLine(
        kind=kind,
        description=desc,
        sac_code="998314",
        quantity=D("1"),
        unit_price_inr=D(amount),
        amount_inr=D(amount),
        gst_rate=D(rate),
    )


def _block(label: str, *lines: Any) -> groups.SchoolBlock:
    block = groups.SchoolBlock(tenant_id=uuid.uuid4(), label=label)
    block.drafts.append((uuid.uuid4(), list(lines)))
    return block


# --- pure -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("position", "percent"),
    [(1, "0.00"), (2, "5.00"), (4, "5.00"), (5, "10.00"), (40, "10.00")],
)
def test_FR_PLT_047_discount_bands_by_position(position: int, percent: str) -> None:
    assert RULE.percent_for(position) == D(percent)


def test_FR_PLT_047_discount_rule_from_billing_yaml_is_unverified() -> None:
    rule = groups.discount_rule()
    assert rule.verified is False  # PENDING PRODUCT OWNER (FA-09)
    assert config()["groups"]["discount"]["verified"] is False
    assert rule.applies_to == {"subscription", "per_student"}
    assert [b.from_school for b in rule.bands] == sorted(b.from_school for b in rule.bands)


def test_FR_PLT_046_lines_per_school_with_labels_and_numbering() -> None:
    first = _block("Synthetic Public School", _line("subscription", "5000.00"))
    second = _block(
        "Synthetic High School",
        _line("subscription", "4999.99"),
        _line("one_time_fee", "15000.00", desc="Implementation"),
    )
    rows, per_school = groups.consolidate([first, second], RULE, label_max=60)
    assert [r["line_no"] for r in rows] == [1, 2, 3, 4]
    assert rows[0]["description"] == "Synthetic Public School: SchoolOS Standard"
    assert rows[0]["tenant_id"] == first.tenant_id
    assert rows[0]["source_invoice_id"] == first.drafts[0][0]
    # 5 % of 4999.99 = 249.9995, half-up to 250.00; the one-time fee gets no discount.
    discount = rows[3]
    assert (discount["kind"], discount["amount_inr"], discount["unit_price_inr"]) == (
        "discount",
        D("-250.00"),
        D("250.00"),
    )
    assert discount["description"] == "Group discount 5% for Synthetic High School"
    assert discount["source_invoice_id"] is None
    assert discount["tenant_id"] == second.tenant_id
    assert per_school[first.tenant_id] == (D("0.00"), D("5000.00"))
    assert per_school[second.tenant_id] == (D("5.00"), D("19749.99"))


def test_FR_PLT_046_discount_per_gst_rate_and_long_names_are_cut() -> None:
    first = _block("A", _line("subscription", "100.00"))
    second = _block(
        "B" * 300,
        _line("subscription", "1000.00", rate="18"),
        _line("per_student", "333.33", rate="12"),
        _line("addon", "699.00"),
    )
    rows, _ = groups.consolidate([first, second], RULE, label_max=60)
    assert all(len(r["description"]) <= 200 for r in rows)
    assert rows[1]["description"].startswith("B" * 59 + "…: ")
    discounts = [(r["gst_rate"], r["amount_inr"]) for r in rows if r["kind"] == "discount"]
    # one line per GST rate; the AI add-on is not discounted; 16.6665 -> 16.67
    assert discounts == [(D("12"), D("-16.67")), (D("18"), D("-50.00"))]


def test_FR_PLT_046_gst_on_the_whole_consolidated_invoice() -> None:
    blocks = [_block(f"School {i}", _line("subscription", "5000.00")) for i in range(3)]
    rows, _ = groups.consolidate(blocks, RULE, label_max=60)
    lines = [(r["amount_inr"], r["gst_rate"]) for r in rows]
    intra = billing.compute_tax(lines, supplier_state="37", place_of_supply="37")
    inter = billing.compute_tax(lines, supplier_state="37", place_of_supply="29")
    assert (intra.taxable_value_inr, intra.cgst_inr, intra.sgst_inr, intra.total_inr) == (
        D("14500.00"),
        D("1305.00"),
        D("1305.00"),
        D("17110.00"),
    )
    assert (inter.tax_type, inter.igst_inr, inter.total_inr) == (
        "igst",
        D("2610.00"),
        D("17110.00"),
    )


def test_FR_PLT_051_group_actions_need_no_second_operator_today() -> None:
    """Lead default (ADR-0069): roles.yaml names no two-person rule for groups or invoices, so
    one operator attaches schools and issues the consolidated invoice. Pinned so a change to
    roles.yaml shows up here."""
    cat = catalog()
    assert not cat.permissions["platform.groups.manage"].two_person
    assert not cat.permissions["platform.invoices.manage"].two_person
    assert cat.permissions["platform.groups.manage"].step_up


# --- API --------------------------------------------------------------------------------------


@pytest.fixture
def billing_admin(make_operator: MakeOperator) -> Operator:
    return make_operator("billing_admin")


def _school(
    api: Api, op: Operator, plan_id: uuid.UUID, *, start_as: str = "active", name: str = ""
) -> dict[str, Any]:
    body = provision_payload(plan_id, start_as=start_as)
    if name:
        body["school_name"] = name
    res = api.call("POST", "/tenants", op, json=body)
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    return out


def _group(api: Api, op: Operator, *, state: str | None = "37") -> dict[str, Any]:
    res = api.call(
        "POST",
        "/groups",
        op,
        json={"name": f"Synthetic Trust {letters(8)}", "legal_name": "Synthetic Trust"},
    )
    assert res.status_code == 201, res.text
    group: dict[str, Any] = res.json()
    if state is not None:
        put = api.call(
            "PUT",
            f"/groups/{group['id']}/billing-account",
            op,
            json={**billing_account_payload(state_code=state), "legal_name": "Synthetic Trust"},
        )
        assert put.status_code == 201, put.text
    return group


def _attach(api: Api, op: Operator, group_id: str, tenant_id: str) -> Any:
    return api.call("POST", f"/groups/{group_id}/schools", op, json={"tenant_id": tenant_id})


def _month() -> str:
    return today_ist().strftime("%Y-%m")


def _consolidated_into(sub_id: str) -> list[Any]:
    with platform_session() as s:
        return list(
            s.execute(
                text(
                    "SELECT consolidated_into_id FROM platform.invoices "
                    "WHERE subscription_id = :s AND status = 'draft'"
                ),
                {"s": sub_id},
            ).scalars()
        )


@pytest.fixture
def trust(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: Callable[..., uuid.UUID]
) -> dict[str, Any]:
    """A group with a billing account in AP and three schools on a 5000 plan, attached in
    order."""
    plan = make_plan(base_price_inr="5000.00")
    group = _group(api, billing_admin)
    schools = [_school(api, owner, plan, name=f"Synthetic School {i}") for i in (1, 2, 3)]
    for school in schools:
        assert _attach(api, billing_admin, group["id"], school["tenant_id"]).status_code == 200
    return {"group": group, "schools": schools, "plan": plan}


@pytest.mark.db
def test_FR_PLT_036_roles_allowed_and_denied(api: Api, make_operator: MakeOperator) -> None:
    body = {"name": f"Synthetic Trust {letters(8)}", "legal_name": "Synthetic Trust"}
    for role in ("platform_engineer", "support_agent", "platform_viewer"):
        assert api.call("POST", "/groups", make_operator(role), json=body).status_code == 403
    admin = make_operator("billing_admin")
    assert api.call("POST", "/groups", admin, json=body, fresh=False).status_code == 428
    created = api.call("POST", "/groups", admin, json=body)
    assert created.status_code == 201, created.text
    viewer = make_operator("platform_viewer")
    assert api.call("GET", f"/groups/{created.json()['id']}", viewer).status_code == 200
    assert api.call("GET", "/groups", make_operator("support_agent")).status_code == 403
    again = api.call("POST", "/groups", admin, json=body)
    assert (again.status_code, again.json()["code"]) == (409, "duplicate")


@pytest.mark.db
def test_FR_PLT_038_attach_detach_and_one_group_per_school(
    api: Api,
    owner: Operator,
    billing_admin: Operator,
    make_plan: Callable[..., uuid.UUID],
) -> None:
    plan = make_plan()
    school = _school(api, owner, plan, start_as="trial")
    first, second = _group(api, billing_admin, state=None), _group(api, billing_admin, state=None)
    res = _attach(api, billing_admin, first["id"], school["tenant_id"])
    assert res.status_code == 200, res.text
    detail = res.json()
    assert [s["tenant_id"] for s in detail["schools"]] == [school["tenant_id"]]
    assert detail["schools"][0]["subscription_status"] == "trial"
    assert detail["school_count"] == 1
    assert detail["has_billing_account"] is False
    for gid in (first["id"], second["id"]):
        dup = _attach(api, billing_admin, gid, school["tenant_id"])
        assert (dup.status_code, dup.json()["code"]) == (409, "already_in_group")
    unknown = _attach(api, billing_admin, first["id"], str(uuid.uuid4()))
    assert unknown.status_code == 404
    archive = api.call(
        "PATCH",
        f"/groups/{first['id']}",
        billing_admin,
        json={"status": "archived"},
        headers=api.if_match(f"/groups/{first['id']}", billing_admin),
    )
    assert (archive.status_code, archive.json()["code"]) == (409, "group_has_schools")
    gone = api.call("DELETE", f"/groups/{first['id']}/schools/{school['tenant_id']}", billing_admin)
    assert gone.status_code == 200
    assert gone.json()["schools"] == []
    assert (
        api.call(
            "DELETE", f"/groups/{first['id']}/schools/{school['tenant_id']}", billing_admin
        ).status_code
        == 404
    )
    assert _attach(api, billing_admin, second["id"], school["tenant_id"]).status_code == 200
    with platform_session() as s:
        actions: list[str] = list(
            s.execute(
                text(
                    "SELECT action FROM platform.audit_events WHERE subject_tenant_id = :t "
                    "AND action LIKE 'group.%' ORDER BY seq"
                ),
                {"t": school["tenant_id"]},
            ).scalars()
        )
    assert actions == ["group.school_attached", "group.school_detached", "group.school_attached"]


@pytest.mark.db
def test_FR_PLT_045_preview_needs_a_group_billing_account(
    api: Api, billing_admin: Operator
) -> None:
    group = _group(api, billing_admin, state=None)
    res = api.call("GET", f"/groups/{group['id']}/invoice-preview?month={_month()}", billing_admin)
    assert (res.status_code, res.json()["code"]) == (409, "no_group_billing_account")


@pytest.mark.db
def test_FR_PLT_046_consolidated_invoice_issue_and_pay(
    api: Api, billing_admin: Operator, trust: dict[str, Any]
) -> None:
    gid = trust["group"]["id"]
    preview = api.call("GET", f"/groups/{gid}/invoice-preview?month={_month()}", billing_admin)
    assert preview.status_code == 200, preview.text
    p = preview.json()
    assert [s["position"] for s in p["schools"]] == [1, 2, 3]
    assert [D(s["discount_percent"]) for s in p["schools"]] == [D("0"), D("5"), D("5")]
    assert (D(p["taxable_value_inr"]), D(p["cgst_inr"]), D(p["total_inr"])) == (
        D("14500.00"),
        D("1305.00"),
        D("17110.00"),
    )
    assert p["discount_verified"] is False
    res = api.call("POST", f"/groups/{gid}/invoices", billing_admin, json={"month": _month()})
    assert res.status_code == 201, res.text
    inv = res.json()
    assert (inv["group_id"], inv["tenant_id"], inv["subscription_id"]) == (gid, None, None)
    assert inv["recipient_legal_name"] == "Synthetic Trust"
    assert D(inv["total_inr"]) == D("17110.00")
    assert {line["tenant_id"] for line in inv["lines"]} == {
        s["tenant_id"] for s in trust["schools"]
    }
    for school in trust["schools"]:
        assert _consolidated_into(school["subscription_id"]) == [uuid.UUID(inv["id"])]
    # The school drafts cannot be issued, edited or discarded while billed by the group.
    source = p["schools"][0]["source_invoice_ids"][0]
    blocked = api.call(
        "POST",
        f"/invoices/{source}/issue",
        billing_admin,
        headers=api.if_match(f"/invoices/{source}", billing_admin),
    )
    assert (blocked.status_code, blocked.json()["code"]) == (409, "consolidated")
    assert (
        api.call(
            "DELETE",
            f"/invoices/{source}",
            billing_admin,
            headers=api.if_match(f"/invoices/{source}", billing_admin),
        ).status_code
        == 409
    )
    # A second consolidation of the month finds nothing left.
    again = api.call("POST", f"/groups/{gid}/invoices", billing_admin, json={"month": _month()})
    assert (again.status_code, again.json()["code"]) == (409, "nothing_to_consolidate")
    issued = api.call(
        "POST",
        f"/invoices/{inv['id']}/issue",
        billing_admin,
        headers=api.if_match(f"/invoices/{inv['id']}", billing_admin),
    )
    assert issued.status_code == 200, issued.text
    assert issued.json()["invoice_number"].startswith("SOS/")
    listed = api.call("GET", f"/invoices?group_id={gid}", billing_admin).json()["data"]
    assert [i["id"] for i in listed] == [inv["id"]]
    # A school never sees the group invoice (it names the other schools).
    for school in trust["schools"]:
        own = billing.tenant_invoice_summaries(uuid.UUID(school["tenant_id"]))
        assert all(i.group_id is None for i in own)
    paid = billing.record_payment(
        billing_admin.actor,
        uuid.UUID(inv["id"]),
        PaymentIn(
            method="bank_transfer",
            amount_inr=D("17110.00"),
            received_on=today_ist(),
            reference=f"UTR-{letters(8)}",
        ),
    )
    assert paid.status == "recorded"
    assert billing.get_invoice(uuid.UUID(inv["id"])).status == "paid"
    with platform_session() as s:
        row = s.execute(
            text("SELECT tenant_id, group_id FROM platform.payments WHERE id = :p"),
            {"p": paid.id},
        ).one()
    assert (row.tenant_id, str(row.group_id)) == (None, gid)


@pytest.mark.db
def test_FR_PLT_046_igst_for_a_group_billed_in_another_state(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    group = _group(api, billing_admin, state="29")
    school = _school(api, owner, make_plan(base_price_inr="5000.00"))
    _attach(api, billing_admin, group["id"], school["tenant_id"])
    res = api.call(
        "POST", f"/groups/{group['id']}/invoices", billing_admin, json={"month": _month()}
    )
    assert res.status_code == 201, res.text
    inv = res.json()
    assert (inv["tax_type"], D(inv["igst_inr"]), D(inv["cgst_inr"])) == (
        "igst",
        D("900.00"),
        D("0.00"),
    )


@pytest.mark.db
def test_FR_PLT_048_void_and_discard_free_the_school_drafts(
    api: Api, billing_admin: Operator, trust: dict[str, Any]
) -> None:
    gid, month = trust["group"]["id"], _month()
    first = api.call("POST", f"/groups/{gid}/invoices", billing_admin, json={"month": month})
    assert first.status_code == 201
    school = trust["schools"][0]
    detach = api.call("DELETE", f"/groups/{gid}/schools/{school['tenant_id']}", billing_admin)
    assert (detach.status_code, detach.json()["code"]) == (409, "group_draft_open")
    patch = api.call(
        "PATCH",
        f"/invoices/{first.json()['id']}",
        billing_admin,
        json={"lines": [{"kind": "adjustment", "description": "x", "unit_price_inr": "1.00"}]},
        headers=api.if_match(f"/invoices/{first.json()['id']}", billing_admin),
    )
    assert (patch.status_code, patch.json()["code"]) == (409, "group_invoice_lines")
    assert (
        api.call(
            "DELETE",
            f"/invoices/{first.json()['id']}",
            billing_admin,
            headers=api.if_match(f"/invoices/{first.json()['id']}", billing_admin),
        ).status_code
        == 204
    )
    assert _consolidated_into(school["subscription_id"]) == [None]
    second = api.call("POST", f"/groups/{gid}/invoices", billing_admin, json={"month": month})
    assert second.status_code == 201
    inv_id = second.json()["id"]
    assert (
        api.call(
            "POST",
            f"/invoices/{inv_id}/issue",
            billing_admin,
            headers=api.if_match(f"/invoices/{inv_id}", billing_admin),
        ).status_code
        == 200
    )
    void = api.call(
        "POST", f"/invoices/{inv_id}/void", billing_admin, json={"reason": "Wrong group month"}
    )
    assert void.status_code == 200, void.text
    assert _consolidated_into(school["subscription_id"]) == [None]
    # Freed drafts can be invoiced by the school again, or consolidated again.
    third = api.call("POST", f"/groups/{gid}/invoices", billing_admin, json={"month": month})
    assert third.status_code == 201


@pytest.mark.db
def test_FR_PLT_049_group_invoice_overdue_makes_its_schools_past_due(
    api: Api, billing_admin: Operator, trust: dict[str, Any]
) -> None:
    gid = trust["group"]["id"]
    inv = api.call("POST", f"/groups/{gid}/invoices", billing_admin, json={"month": _month()})
    inv_id = uuid.UUID(inv.json()["id"])
    issue_day = today_ist() - dt.timedelta(days=40)
    billing.issue_invoice(billing_admin.actor, inv_id, today=issue_day)
    billing.mark_past_due(today=today_ist())
    subs = [uuid.UUID(s["subscription_id"]) for s in trust["schools"]]
    assert {billing.get_subscription(sid).status for sid in subs} == {"past_due"}
    billing.record_payment(
        billing_admin.actor,
        inv_id,
        PaymentIn(
            method="cheque",
            amount_inr=D("17110.00"),
            received_on=today_ist(),
            reference=f"CHQ-{letters(6)}",
        ),
    )
    assert {billing.get_subscription(sid).status for sid in subs} == {"active"}


@pytest.mark.db
def test_FR_PLT_045_schools_without_a_draft_are_listed_as_skipped(
    api: Api,
    owner: Operator,
    billing_admin: Operator,
    make_plan: Callable[..., uuid.UUID],
) -> None:
    group = _group(api, billing_admin)
    trial = _school(api, owner, make_plan(), start_as="trial")
    _attach(api, billing_admin, group["id"], trial["tenant_id"])
    p = api.call(
        "GET", f"/groups/{group['id']}/invoice-preview?month={_month()}", billing_admin
    ).json()
    assert [(s["tenant_id"], s["skipped"]) for s in p["schools"]] == [
        (trial["tenant_id"], "no_draft")
    ]
    res = api.call(
        "POST", f"/groups/{group['id']}/invoices", billing_admin, json={"month": _month()}
    )
    assert (res.status_code, res.json()["code"]) == (409, "nothing_to_consolidate")


@pytest.mark.db
def test_FR_PLT_040_group_billing_account_needs_if_match_once_it_exists(
    api: Api, billing_admin: Operator
) -> None:
    group = _group(api, billing_admin)
    path = f"/groups/{group['id']}/billing-account"
    body = {**billing_account_payload(), "legal_name": "Synthetic Trust Renamed"}
    missing = api.call("PUT", path, billing_admin, json=body)
    assert (missing.status_code, missing.json()["code"]) == (400, "if_match_required")
    stale = api.call("PUT", path, billing_admin, json=body, headers={"If-Match": '"99"'})
    assert stale.status_code == 412
    ok = api.call("PUT", path, billing_admin, json=body, headers=api.if_match(path, billing_admin))
    assert ok.status_code == 200
    assert ok.json()["group_id"] == group["id"]
    assert ok.json()["tenant_id"] is None


@pytest.mark.db
def test_FR_PLT_050_schema_keeps_school_and_group_invoices_apart(trust: dict[str, Any]) -> None:
    school = trust["schools"][0]
    with pytest.raises(IntegrityError), platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.invoices SET group_id = :g "
                "WHERE subscription_id = :s AND status = 'draft'"
            ),
            {"g": trust["group"]["id"], "s": school["subscription_id"]},
        )
    with pytest.raises(IntegrityError), platform_session() as s:
        s.execute(
            text(
                "INSERT INTO platform.school_group_members (tenant_id, group_id, attached_by) "
                "SELECT :t, :g, created_by FROM platform.school_groups WHERE id = :g"
            ),
            {"t": school["tenant_id"], "g": trust["group"]["id"]},
        )


@pytest.mark.db
def test_FR_PLT_050_sos_app_cannot_read_group_tables(app_engine: Any) -> None:
    for table in ("platform.school_groups", "platform.school_group_members"):
        with app_engine.connect() as c, pytest.raises(Exception, match="permission denied"):
            c.execute(text(f"SELECT 1 FROM {table} LIMIT 1"))


@pytest.mark.db
def test_FR_PLT_046_service_refuses_an_unknown_group() -> None:
    with pytest.raises(Exception, match="Group not found"):
        groups.preview_invoice(uuid.uuid4(), "2026-11")
