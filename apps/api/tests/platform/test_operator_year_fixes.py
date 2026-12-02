"""What a year of running SchoolOS itself showed (wave Y1-4; docs/03 §3.113, FR-PYR).

One test per thing that stopped or misled an operator. Synthetic schools only; each test has its
own school."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from app.core.db import platform_session
from app.core.errors import Conflict
from app.platform import billing
from app.platform import models as m
from app.platform import repository as repo
from app.platform.common import SYSTEM
from app.platform.schemas import SubscriptionStartIn

from .conftest import Api, MakeOperator, Operator, provision_payload

pytestmark = pytest.mark.db

D = Decimal
MakePlan = Callable[..., uuid.UUID]


@pytest.fixture
def billing_admin(make_operator: MakeOperator) -> Operator:
    return make_operator("billing_admin")


def _school(api: Api, owner: Operator, plan: uuid.UUID, **extra: Any) -> dict[str, Any]:
    res = api.call(
        "POST", "/tenants", owner, json=provision_payload(plan, **{"start_as": "active", **extra})
    )
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    return out


def _invoices(sub: uuid.UUID) -> list[Any]:
    with platform_session() as s:
        return list(
            s.execute(
                text(
                    "SELECT * FROM platform.invoices WHERE subscription_id = :s "
                    "ORDER BY period_start, id"
                ),
                {"s": sub},
            ).mappings()
        )


def _monthly_run(sub: uuid.UUID) -> uuid.UUID:
    """The draft ``billing.generate_invoices`` makes on the 1st for the coming period."""
    with platform_session() as s:
        row = repo.get(s, m.subscriptions, sub, for_update=True)
        assert row is not None
        draft = billing.create_draft(s, SYSTEM, row, row["current_period_end"])
        assert draft is not None
        return uuid.UUID(str(draft["id"]))


def _change_plan(api: Api, op: Operator, sub: uuid.UUID, plan: uuid.UUID) -> Any:
    return api.call(
        "POST",
        f"/subscriptions/{sub}/change-plan",
        op,
        json={"plan_id": str(plan)},
        headers=api.if_match(f"/subscriptions/{sub}", op),
    )


def test_FR_PYR_001_a_plan_change_after_the_monthly_run_bills_the_new_plan(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    sub = uuid.UUID(_school(api, owner, make_plan())["subscription_id"])
    yearly = make_plan(billing_period="annual", base_price_inr="50000.00")
    nxt = billing.get_subscription(sub).current_period_end
    _monthly_run(sub)

    assert _change_plan(api, billing_admin, sub, yearly).status_code == 200
    billing.roll_periods(today=nxt)

    now = billing.get_subscription(sub)
    assert (now.plan_id, now.current_period_start) == (yearly, nxt)
    live = [i for i in _invoices(sub) if i["status"] != "void" and i["period_start"] >= nxt]
    assert [(i["period_start"], i["period_end"]) for i in live] == [(nxt, now.current_period_end)]
    assert live[0]["taxable_value_inr"] == D("50000.00")


def test_FR_PYR_003_voiding_the_overdue_invoice_clears_past_due(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    sub = uuid.UUID(_school(api, owner, make_plan())["subscription_id"])
    draft = _invoices(sub)[0]
    issued = billing.issue_invoice(billing_admin.actor, draft["id"])
    assert issued.due_date is not None
    billing.mark_past_due(today=issued.due_date + dt.timedelta(days=1))
    assert billing.get_subscription(sub).status == "past_due"
    res = api.call(
        "POST",
        f"/invoices/{draft['id']}/void",
        billing_admin,
        json={"reason": "Billed the wrong entity by mistake"},
    )
    assert res.status_code == 200, res.text
    after = billing.get_subscription(sub)
    assert (after.status, after.past_due_since, after.grace_ends_on) == ("active", None, None)


def test_FR_PYR_001_a_negotiated_price_and_a_bundle_reach_the_coming_draft(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    """The school's own page already estimated the new amount while the draft kept the old one."""
    sub = uuid.UUID(_school(api, owner, make_plan())["subscription_id"])
    first = _monthly_run(sub)
    path = f"/subscriptions/{sub}"
    res = api.call(
        "PUT",
        f"{path}/price-override",
        billing_admin,
        json={"price_override_inr": "4000.00", "reason": "Agreed for the second year"},
        headers=api.if_match(path, billing_admin),
    )
    assert res.status_code == 200, res.text
    with platform_session() as s:
        bundle: Any = s.execute(
            text(
                "SELECT id FROM platform.ai_bundles WHERE code = 'ai-lite' "
                "AND status = 'published' ORDER BY version DESC LIMIT 1"
            )
        ).scalar_one()
    res = api.call(
        "PUT",
        f"{path}/ai-bundle",
        billing_admin,
        json={"ai_bundle_id": str(bundle)},
        headers=api.if_match(path, billing_admin),
    )
    assert res.status_code == 200, res.text
    current, coming = _invoices(sub)
    assert current["taxable_value_inr"] == D("5000.00")  # the running period keeps its price
    assert coming["id"] != first
    assert coming["taxable_value_inr"] == D("4699.00")
    with platform_session() as s:
        row = repo.get(s, m.subscriptions, sub)
        assert row is not None
        assert billing.next_invoice(s, row)[1] == coming["total_inr"]


def test_FR_PYR_001_an_edited_draft_is_never_thrown_away(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    sub = uuid.UUID(_school(api, owner, make_plan())["subscription_id"])
    coming = _monthly_run(sub)
    path = f"/invoices/{coming}"
    res = api.call(
        "PATCH",
        path,
        billing_admin,
        json={"notes": "Credit agreed by phone"},
        headers=api.if_match(path, billing_admin),
    )
    assert res.status_code == 200, res.text
    bigger = make_plan(base_price_inr="9000.00")
    res = _change_plan(api, billing_admin, sub, bigger)
    assert (res.status_code, res.json()["code"]) == (409, "next_period_draft_edited")
    assert billing.get_subscription(sub).pending_plan_id is None
    # The way out the message names: discard it, change the plan; the roll drafts the period.
    gone = api.call("DELETE", path, billing_admin, headers=api.if_match(path, billing_admin))
    assert gone.status_code == 204, gone.text
    assert _change_plan(api, billing_admin, sub, bigger).status_code == 200
    billing.roll_periods(today=billing.get_subscription(sub).current_period_end)
    assert _invoices(sub)[-1]["taxable_value_inr"] == D("9000.00")


def test_FR_PYR_002_a_numbered_next_invoice_is_voided_before_plan_change_or_cancel(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    sub = uuid.UUID(_school(api, owner, make_plan())["subscription_id"])
    coming = _monthly_run(sub)
    issued = billing.issue_invoice(billing_admin.actor, coming)
    yearly = make_plan(billing_period="annual", base_price_inr="50000.00")
    res = _change_plan(api, billing_admin, sub, yearly)
    assert (res.status_code, res.json()["code"]) == (409, "next_period_invoiced")
    assert str(issued.invoice_number) in res.json()["detail"]
    reason = {"reason": "The school is moving away"}
    res = api.call("POST", f"/subscriptions/{sub}/cancel", billing_admin, json=reason)
    assert (res.status_code, res.json()["code"]) == (409, "next_period_invoiced")
    voided = api.call("POST", f"/invoices/{coming}/void", billing_admin, json=reason)
    assert voided.status_code == 200, voided.text
    assert _change_plan(api, billing_admin, sub, yearly).status_code == 200
    res = api.call("POST", f"/subscriptions/{sub}/cancel", billing_admin, json=reason)
    assert res.json()["cancel_at_period_end"] is True


def _past_due(sub: uuid.UUID, admin: Operator) -> dt.date:
    """Issue the first invoice and let it go past due; the first day after the grace."""
    issued = billing.issue_invoice(admin.actor, _invoices(sub)[0]["id"])
    assert issued.due_date is not None
    billing.mark_past_due(today=issued.due_date + dt.timedelta(days=1))
    grace = billing.get_subscription(sub).grace_ends_on
    assert grace is not None
    return grace


def test_FR_PYR_004_nobody_is_suspended_who_owes_nothing(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    sub = uuid.UUID(_school(api, owner, make_plan())["subscription_id"])
    grace = _past_due(sub, billing_admin)
    with platform_session() as s:  # a row left past due by a void before FR-PYR-003
        s.execute(
            text(
                "UPDATE platform.invoices SET status = 'void', voided_at = now(), "
                "void_reason = 'Synthetic old void' WHERE subscription_id = :s"
            ),
            {"s": sub},
        )
    with pytest.raises(Conflict) as err:
        billing.suspend_subscription(
            billing_admin.actor,
            sub,
            "Not paid",
            actor_is_owner=True,
            exam_window_override=True,
            today=grace,
        )
    assert err.value.code == "nothing_overdue"


def test_FR_PYR_005_a_cancellation_can_be_taken_back_before_the_period_ends(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    sub = uuid.UUID(_school(api, owner, make_plan())["subscription_id"])
    path = f"/subscriptions/{sub}"
    assert api.call("POST", f"{path}/keep", billing_admin).json()["code"] == "invalid_state"
    api.call("POST", f"{path}/cancel", billing_admin, json={"reason": "Asked by telephone"})
    kept = api.call("POST", f"{path}/keep", owner)
    assert (kept.status_code, kept.json()["cancel_at_period_end"]) == (200, False)
    end = billing.get_subscription(sub).current_period_end
    billing.roll_periods(today=end)
    assert billing.get_subscription(sub).status == "active"
    assert _invoices(sub)[-1]["period_start"] == end
    stale = api.call("POST", f"{path}/keep", billing_admin, fresh=False)
    assert stale.status_code == 428 or stale.json()["code"] == "step_up_required"


def test_FR_PYR_006_a_school_suspended_for_billing_whose_plan_ended_can_come_back(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    """Its subscription could not be reactivated (cancelled), and the school not either ("lifted
    from the subscription"): only offboarding was left."""
    plan = make_plan()
    school = _school(api, owner, plan)
    tid, sub = school["tenant_id"], uuid.UUID(school["subscription_id"])
    api.call("POST", f"/tenants/{tid}/activate", owner)
    grace = _past_due(sub, billing_admin)
    billing.suspend_subscription(
        owner.actor, sub, "Not paid", actor_is_owner=True, exam_window_override=True, today=grace
    )
    api.call("POST", f"/subscriptions/{sub}/cancel", billing_admin, json={"reason": "Left unpaid"})
    billing.roll_periods(today=max(grace, billing.get_subscription(sub).current_period_end))
    assert billing.get_subscription(sub).status == "cancelled"

    start = f"/tenants/{tid}/subscription"
    body = {"plan_id": str(plan), "start_as": "active"}
    with pytest.raises(Conflict) as owed:
        billing.start_subscription(
            billing_admin.actor,
            uuid.UUID(tid),
            SubscriptionStartIn(plan_id=plan),
            today=grace,
        )
    assert owed.value.code == "overdue_invoices"
    for invoice in _invoices(sub):
        if invoice["status"] == "issued":
            billing.void_invoice(billing_admin.actor, invoice["id"], "Written off, agreed")

    wrong_tier = make_plan(tier="dedicated")
    res = api.call("POST", start, billing_admin, json={"plan_id": str(wrong_tier)})
    assert (res.status_code, res.json()["code"]) == (409, "tier_change")
    res = api.call("POST", start, billing_admin, json=body)
    assert res.status_code == 201, res.text
    again = api.call("POST", start, billing_admin, json=body)
    assert (again.status_code, again.json()["code"]) == (409, "subscription_exists")
    detail = api.call("GET", f"/tenants/{tid}", owner).json()
    assert (detail["tenant_status"], detail["subscription"]["id"]) == ("active", res.json()["id"])
    assert len(_invoices(uuid.UUID(res.json()["id"]))) == 1


def test_FR_PYR_006_a_closing_school_gets_no_new_subscription_and_a_hold_stays(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    plan = make_plan()
    school = _school(api, owner, plan, start_as="trial")
    tid = school["tenant_id"]
    api.call("POST", f"/tenants/{tid}/activate", owner)
    sub = school["subscription_id"]
    api.call("POST", f"/subscriptions/{sub}/cancel", billing_admin, json={"reason": "Trial over"})
    api.call("POST", f"/tenants/{tid}/suspend", owner, json={"reason": "Security question open"})
    start = f"/tenants/{tid}/subscription"
    assert api.call("POST", start, billing_admin, json={"plan_id": str(plan)}).status_code == 201
    assert api.call("GET", f"/tenants/{tid}", owner).json()["tenant_status"] == "suspended"

    closing = _school(api, owner, plan, start_as="trial")
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.deployments SET tenant_status = 'offboarding' WHERE tenant_id = :t"
            ),
            {"t": closing["tenant_id"]},
        )
    res = api.call(
        "POST", f"/tenants/{closing['tenant_id']}/subscription", owner, json={"plan_id": str(plan)}
    )
    assert (res.status_code, res.json()["code"]) == (409, "invalid_state")


def test_FR_PYR_008_the_fleet_tile_counts_only_hosts_in_service(
    api: Api, owner: Operator, make_plan: MakePlan
) -> None:
    def tile() -> tuple[int, int, int]:
        board = api.call("GET", "/dashboard", owner).json()
        return (
            sum(board["fleet_by_status"].values()),
            board["schools_by_tier"].get("dedicated", 0),
            sum(board["fleet_versions"].values()),
        )

    fleet, dedicated, versions = tile()
    res = api.call(
        "POST",
        "/tenants",
        owner,
        json=provision_payload(make_plan(tier="dedicated"), tier="dedicated", owner=None),
    )
    assert res.status_code == 201, res.text
    assert tile() == (fleet + 1, dedicated + 1, versions + 1)
    with platform_session() as s:  # as offboarding and the decommission action leave it
        s.execute(
            text(
                "UPDATE platform.deployments SET tenant_status = 'deleted', "
                "status = 'decommissioned' WHERE id = :d"
            ),
            {"d": res.json()["deployment_id"]},
        )
    assert tile() == (fleet, dedicated, versions)


def test_FR_PYR_010_an_operator_who_leaves_hands_back_tickets_and_can_return(
    api: Api, owner: Operator, make_operator: MakeOperator, make_plan: MakePlan, email_on: None
) -> None:
    agent = make_operator("support_agent")
    tid = _school(api, owner, make_plan())["tenant_id"]

    def ticket() -> str:
        body = {
            "tenant_id": tid,
            "channel": "phone",
            "category": "other",
            "priority": "p3",
            "subject": "Synthetic question",
            "body": "Synthetic question about a screen",
        }
        res = api.call("POST", "/support/tickets", owner, json=body)
        assert res.status_code == 201, res.text
        path = f"/support/tickets/{res.json()['id']}"
        res = api.call(
            "PATCH",
            path,
            owner,
            json={"assigned_to": str(agent.id)},
            headers=api.if_match(path, owner),
        )
        assert res.json()["assigned_to_name"] == "Synthetic Operator"
        return path

    open_, done = ticket(), ticket()
    api.call("PATCH", done, owner, json={"status": "resolved"}, headers=api.if_match(done, owner))
    email = f"op-{agent.id.hex[:12]}@example.test"
    again = {
        "email": email,
        "display_name": "Synthetic Returner",
        "roles": ["platform_viewer"],
    }
    taken = api.call("POST", "/operators", owner, json=again)
    assert (taken.status_code, taken.json()["code"]) == (409, "duplicate")
    assert api.call("POST", f"/operators/{agent.id}/deactivate", owner).status_code == 200
    assert api.call("GET", open_, owner).json()["assigned_to"] is None
    assert api.call("GET", done, owner).json()["assigned_to"] == str(agent.id)  # its history

    back = api.call("POST", "/operators", owner, json=again)
    assert back.status_code == 201, back.text
    assert (back.json()["id"], back.json()["status"], back.json()["roles"]) == (
        str(agent.id),
        "invited",
        ["platform_viewer"],
    )
    # The old sign-in is gone; the new one works, with the new role only.
    with platform_session() as s:
        subject: str = s.execute(
            text("SELECT idp_subject FROM platform.operators WHERE id = :i"), {"i": agent.id}
        ).scalar_one()
    assert api.call("GET", "/me", agent).status_code == 403
    returned = Operator(agent.id, subject, ("platform_viewer",))
    assert api.call("GET", "/me", returned).json()["roles"] == ["platform_viewer"]


def test_FR_PYR_007_each_number_on_the_dashboard_opens_the_list_behind_it(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    def board() -> tuple[int, int, int, int]:
        out = api.call("GET", "/dashboard", owner).json()
        return (
            out["trials_ending_14d"],
            out["trials_ended"],
            out["schools_without_subscription"],
            out["past_due_count"],
        )

    def listed(path: str, key: str) -> set[str]:
        res = api.call("GET", f"{path}=true&limit=200", owner)
        assert res.status_code == 200, res.text
        return {row[key] for row in res.json()["data"]}

    before = board()
    plan = make_plan()
    schools = [_school(api, owner, plan, start_as="trial") for _ in range(3)]
    ending, ended, dropped = schools
    now = dt.datetime.now(dt.UTC)
    for school, days in ((ending, 5), (ended, -5)):
        with platform_session() as s:
            s.execute(
                text("UPDATE platform.subscriptions SET trial_ends_at = :e WHERE id = :i"),
                {"e": now + dt.timedelta(days=days), "i": school["subscription_id"]},
            )
    api.call(
        "POST",
        f"/subscriptions/{dropped['subscription_id']}/cancel",
        billing_admin,
        json={"reason": "They did not answer"},
    )
    # A suspended or cancelled school can still owe an invoice: it is on the overdue list, and
    # was not among the schools "past due" the dashboard used to link to.
    payer = _school(api, owner, plan)
    sub = uuid.UUID(payer["subscription_id"])
    issued = billing.issue_invoice(
        billing_admin.actor, _invoices(sub)[0]["id"], today=now.date() - dt.timedelta(days=40)
    )
    billing.cancel_subscription(billing_admin.actor, sub, "Leaving at the end")
    billing.roll_periods(today=billing.get_subscription(sub).current_period_end)

    after = board()
    assert tuple(a - b for a, b in zip(after, before, strict=True)) == (1, 1, 2, 1)
    tid = {name: s["tenant_id"] for name, s in zip("abc", schools, strict=True)}
    assert tid["a"] in (soon := listed("/tenants?trial_ending", "tenant_id"))
    assert tid["b"] not in soon
    assert tid["b"] in (over := listed("/tenants?trial_ended", "tenant_id"))
    assert tid["a"] not in over
    without = listed("/tenants?no_subscription", "tenant_id")
    assert {tid["c"], payer["tenant_id"]} <= without
    assert tid["a"] not in without
    assert str(issued.id) in listed("/invoices?overdue", "id")
    assert payer["tenant_id"] not in listed("/tenants?past_due", "tenant_id")


def test_FR_PYR_011_the_next_invoice_is_not_the_one_already_issued(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    """The school saw the same period twice: as an invoice to pay and as the next one to come."""
    sub = uuid.UUID(_school(api, owner, make_plan())["subscription_id"])

    def next_on() -> dt.date | None:
        with platform_session() as s:
            row = repo.get(s, m.subscriptions, sub)
            assert row is not None
            return billing.next_invoice(s, row)[0]

    coming = _monthly_run(sub)
    end = billing.get_subscription(sub).current_period_end
    assert next_on() == end  # a draft is not an invoice yet
    issued = billing.issue_invoice(billing_admin.actor, coming)
    assert next_on() == issued.period_end
    billing.void_invoice(billing_admin.actor, coming, "Issued by mistake")
    assert next_on() == end


def test_FR_PYR_011_a_trial_is_extended_to_a_day_that_is_still_to_come(
    api: Api, owner: Operator, billing_admin: Operator, make_plan: MakePlan
) -> None:
    sub = _school(api, owner, make_plan(), start_as="trial")["subscription_id"]
    now = dt.datetime.now(dt.UTC)
    with platform_session() as s:
        s.execute(
            text("UPDATE platform.subscriptions SET trial_ends_at = :e WHERE id = :i"),
            {"e": now - dt.timedelta(days=30), "i": sub},
        )

    def extend(days: int) -> Any:
        return api.call(
            "POST",
            f"/subscriptions/{sub}/extend-trial",
            billing_admin,
            json={"trial_ends_at": (now + dt.timedelta(days=days)).isoformat()},
        )

    assert extend(-10).status_code == 422  # later than before, but the trial would still be over
    assert extend(10).status_code == 200
