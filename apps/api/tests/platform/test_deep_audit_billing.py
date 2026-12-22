"""SchoolOS billing its schools month after month (docs/03 §3.154; FR-DDA-149..160).

A school that leaves, a school billed through its group, a run asked too early, and what the
billing e-mails tell a school. Synthetic operators and schools only.
"""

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
from app.notifications import email
from app.platform import billing, billing_emails, usage
from app.platform.common import SYSTEM, add_months, today_ist
from app.platform.schemas import InvoiceOut

from .conftest import Api, MakeOperator, Operator
from .test_billing import _drafts, _school
from .test_groups import _attach, _group
from .test_invoice_reminders import email_on  # noqa: F401  (fixture)

pytestmark = pytest.mark.db


def _sql(statement: str, **params: Any) -> Any:
    with platform_session() as s:
        result: Any = s.execute(text(statement), params)
        return result.fetchall() if result.returns_rows else None


def _period(sub: str) -> tuple[dt.date, dt.date]:
    row = _sql(
        "SELECT current_period_start, current_period_end FROM platform.subscriptions WHERE id = :s",
        s=sub,
    )[0]
    return row[0], row[1]


# --- FR-DDA-149: nothing is issued for days after the subscription ended -----------------------


def test_FR_DDA_149_a_cancelled_schools_next_period_draft_cannot_be_issued(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    """The monthly run drafts the coming period; the school then asks to leave at the end of the
    current one. That draft used to stay issuable until the period rolled: a numbered GST invoice,
    reminders and "overdue" for a month the school does not have."""
    sub = uuid.UUID(_school(api, owner, make_plan())["subscription_id"])
    _, end = _period(str(sub))
    coming = billing.create_manual_draft(owner.actor, sub, end)
    billing.cancel_subscription(owner.actor, sub, "School leaves at the period end")

    with pytest.raises(Conflict) as refused:
        billing.issue_invoice(owner.actor, coming.id)
    assert refused.value.code == "after_subscription_end"
    assert billing.get_invoice(coming.id).status == "draft"

    # The current period was served and is billed as usual; taking the cancellation back makes
    # the coming period billable again.
    current = _drafts(str(sub))[0]["id"]
    assert billing.issue_invoice(owner.actor, current).status == "issued"
    billing.keep_subscription(owner.actor, sub)
    assert billing.issue_invoice(owner.actor, coming.id).status == "issued"


def test_FR_DDA_149_a_school_that_closed_is_not_billed_for_later_days(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    sub = uuid.UUID(_school(api, owner, make_plan())["subscription_id"])
    tid = uuid.UUID(str(billing.get_subscription(sub).tenant_id))
    _, end = _period(str(sub))
    current = _drafts(str(sub))[0]["id"]
    coming = billing.create_manual_draft(owner.actor, sub, end)
    with platform_session() as s:
        billing.end_subscription_for_closure(s, SYSTEM, tid, reason="School is closing")

    with pytest.raises(Conflict) as refused:
        billing.issue_invoice(owner.actor, coming.id)
    assert refused.value.code == "after_subscription_end"
    # The days already served stay billable.
    assert billing.issue_invoice(owner.actor, current).status == "issued"


def test_FR_DDA_149_the_closing_invoice_of_extra_answers_is_still_issued(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    out = _school(api, owner, make_plan())
    sub = uuid.UUID(out["subscription_id"])
    bundle = billing.list_ai_bundles("published")[0]
    billing.set_ai_bundle(owner.actor, sub, bundle.id)
    today = today_ist()
    start = add_months(today, -1)
    _sql(
        "UPDATE platform.subscriptions SET current_period_start = :a, current_period_end = :b, "
        "billing_anchor_day = :d, ai_bundle_from = :f WHERE id = :s",
        a=start,
        b=today,
        d=today.day,
        f=start.replace(day=1),
        s=sub,
    )
    _sql("DELETE FROM platform.invoices WHERE subscription_id = :s", s=sub)
    _sql(
        "INSERT INTO platform.usage_daily (tenant_id, usage_date, source, active_users, "
        "staff_users, students_active, storage_bytes, documents, ai_answers) "
        "VALUES (:t, :d, 'shared_collector', 0, 0, 0, 0, 0, :n)",
        t=out["tenant_id"],
        d=start.replace(day=1),
        n=bundle.included_answers + 10,
    )
    billing.cancel_subscription(owner.actor, sub, "School leaves today")
    billing.roll_periods()

    closing = [d for d in _drafts(str(sub)) if d["period_start"] == today]
    assert len(closing) == 1
    issued = billing.issue_invoice(owner.actor, closing[0]["id"])
    assert [line.kind for line in issued.lines] == ["usage_overage"]


# --- FR-DDA-150: a period on the group's numbered invoice is invoiced ---------------------------


def test_FR_DDA_150_a_period_billed_on_a_group_invoice_counts_as_invoiced(
    api: Api,
    owner: Operator,
    make_operator: MakeOperator,
    make_plan: Callable[..., uuid.UUID],
) -> None:
    """A school billed through its group: once the group's invoice for the coming period is
    numbered, cancelling "at the period end" must be refused like for the school's own invoice
    (the group was charged for days the school would not have), and a price change applies from
    the period after it (it used to ask to discard a draft that cannot be discarded)."""
    billing_admin = make_operator("billing_admin")
    out = _school(api, owner, make_plan())
    sub = uuid.UUID(out["subscription_id"])
    group = _group(api, billing_admin)
    assert _attach(api, billing_admin, group["id"], out["tenant_id"]).status_code == 200
    _, end = _period(str(sub))
    coming = billing.create_manual_draft(owner.actor, sub, end)
    res = api.call(
        "POST",
        f"/groups/{group['id']}/invoices",
        billing_admin,
        json={"month": end.strftime("%Y-%m")},
    )
    assert res.status_code == 201, res.text
    billing.issue_invoice(owner.actor, uuid.UUID(res.json()["id"]))

    with pytest.raises(Conflict) as refused:
        billing.cancel_subscription(owner.actor, sub, "School leaves at the period end")
    assert refused.value.code == "next_period_invoiced"

    with platform_session() as s:
        row = s.execute(
            text("SELECT * FROM platform.subscriptions WHERE id = :s"), {"s": sub}
        ).mappings()
        next_on, _ = billing.next_invoice(s, row.one())
    assert next_on == coming.period_end

    changed = billing.set_price_override(owner.actor, sub, Decimal("4000"), "Agreed price")
    assert changed.price_override_inr == Decimal("4000")
    assert billing.get_invoice(coming.id).status == "draft"


# --- FR-DDA-151: a month is invoiced once it has started ----------------------------------------


def test_FR_DDA_151_the_invoice_run_refuses_a_month_that_has_not_started(
    api: Api, make_operator: MakeOperator
) -> None:
    """Run early (the next month, or a mistyped year), the drafts billed a half-collected month
    of AI answers and student numbers, the rest of which no invoice would ever bill, and the
    scheduled run of that month then did nothing."""
    admin = make_operator("billing_admin")
    ahead = add_months(today_ist().replace(day=1), 1).strftime("%Y-%m")
    # Other tests of this database may have run the month as the schedule does: compare.
    count = "SELECT count(*) FROM platform.job_runs WHERE idempotency_key = :k"
    before = _sql(count, k=f"invoices.generate:{ahead}")[0][0]
    res = api.call("POST", "/invoice-runs", admin, json={"month": ahead})
    assert res.status_code == 422, res.text
    assert res.json()["errors"][0]["field"] == "month"
    assert _sql(count, k=f"invoices.generate:{ahead}")[0][0] == before
    this_month = api.call(
        "POST", "/invoice-runs", admin, json={"month": today_ist().strftime("%Y-%m")}
    )
    assert this_month.status_code == 202, this_month.text


# --- FR-DDA-152, 154, 155: what the billing e-mails tell the school -----------------------------


def _issued(api: Api, owner: Operator, plan: uuid.UUID) -> tuple[str, InvoiceOut]:
    out = _school(api, owner, plan)
    draft = _drafts(out["subscription_id"])[0]["id"]
    return str(out["tenant_id"]), billing.issue_invoice(owner.actor, draft)


def _mail(fake: email.FakeEmailSender, number: str | None) -> str:
    found = [m.text for m in fake.sent if str(number) in m.subject]
    assert len(found) == 1
    return " ".join(found[0].split())


def test_FR_DDA_152_the_reminder_names_the_last_day_of_the_service_period(
    api: Api,
    owner: Operator,
    make_plan: Callable[..., uuid.UUID],
    email_on: email.FakeEmailSender,  # noqa: F811
) -> None:
    """The invoice PDF says 10/01 to 09/02; the e-mail about it said "10 January to
    10 February", a day more than was billed."""
    _, inv = _issued(api, owner, make_plan())
    billing_emails.send_invoice_reminders(today=today_ist())
    body = _mail(email_on, inv.invoice_number)
    last = billing_emails.day_text(inv.period_end - dt.timedelta(days=1))
    assert f"{billing_emails.day_text(inv.period_start)} to {last}" in body
    assert billing_emails.day_text(inv.period_end) not in body


@pytest.mark.parametrize("suspended", [True, False])
def test_FR_DDA_154_an_overdue_reminder_never_tells_a_suspended_school_it_is_not(
    api: Api,
    owner: Operator,
    make_plan: Callable[..., uuid.UUID],
    email_on: email.FakeEmailSender,  # noqa: F811
    suspended: bool,
) -> None:
    tid, inv = _issued(api, owner, make_plan())
    if suspended:
        _sql(
            "UPDATE platform.deployments SET tenant_status = 'suspended', "
            "tenant_status_reason = 'billing' WHERE tenant_id = :t",
            t=tid,
        )
    assert inv.due_date is not None
    billing_emails.send_invoice_reminders(today=inv.due_date + dt.timedelta(days=14))
    body = _mail(email_on, inv.invoice_number)
    assert "14 days overdue" in body
    assert ("Nothing has been switched off" in body) is not suspended
    assert ("Access to SchoolOS is paused" in body) is suspended


@pytest.mark.parametrize("mode", ["shared", "dedicated"])
def test_FR_DDA_155_a_reminder_sends_the_school_nowhere_that_shows_nothing(
    api: Api,
    owner: Operator,
    make_plan: Callable[..., uuid.UUID],
    email_on: email.FakeEmailSender,  # noqa: F811
    mode: str,
) -> None:
    """A school on its own server has no invoice list on its "Plan and billing" page, and the
    invoice carries no bank details, so the e-mail must not say otherwise."""
    tid, inv = _issued(api, owner, make_plan())
    if mode == "dedicated":
        _sql(
            "UPDATE platform.deployments SET mode = 'dedicated', heartbeat_key_id = 'hk-synth', "
            "heartbeat_key_ciphertext = 'synthetic'::bytea WHERE tenant_id = :t",
            t=tid,
        )
    billing_emails.send_invoice_reminders(today=today_ist())
    body = _mail(email_on, inv.invoice_number)
    assert ("Plan and billing" in body) is (mode == "shared")
    assert "bank details on the invoice" not in body
    assert "SchoolOS support" in body


# --- FR-DDA-156: trial answers are free, and a school in trial is never told otherwise ----------


def test_FR_DDA_156_a_school_in_trial_is_not_told_that_extra_answers_are_billed(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    """A bundle chosen during a long trial counted from the next calendar month, so the school
    saw "billed on next month's invoice" with an amount, and its billing contact was e-mailed the
    same, although trial answers are never billed."""
    out = _school(api, owner, make_plan(), start_as="trial")
    tid = uuid.UUID(out["tenant_id"])
    sub = uuid.UUID(out["subscription_id"])
    bundle = billing.list_ai_bundles("published")[0]
    today = today_ist()
    billing.set_ai_bundle(owner.actor, sub, bundle.id, today=add_months(today, -1))
    _sql(
        "INSERT INTO platform.usage_daily (tenant_id, usage_date, source, active_users, "
        "staff_users, students_active, storage_bytes, documents, ai_answers) "
        "VALUES (:t, :d, 'shared_collector', 0, 0, 0, 0, 0, :n)",
        t=tid,
        d=today.replace(day=1),
        n=bundle.included_answers + 10,
    )
    with platform_session() as s:
        assert usage.check_ai_quota(s, tid, today) == []
    seen = billing.school_ai_bundle(tid, sub)
    assert seen is not None
    assert (seen.answers_used, seen.extra_answers, seen.overage_so_far_inr) == (None, None, None)

    # Once the school pays, the month after activation counts as before.
    billing.activate_subscription(owner.actor, sub)
    later = billing.school_ai_bundle(tid, sub, today=add_months(today, 1))
    assert later is not None
    assert later.answers_used == 0
