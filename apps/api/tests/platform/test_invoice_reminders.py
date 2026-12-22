"""Payment reminder e-mails of SchoolOS invoices and usage-threshold e-mails to the school's
billing contact (FR-PLT-019, FR-PLT-021; FR-PLT-061..069, FR-PLT-080..082; docs/16 §5.8b;
lead decision D94).

The daily job ``billing.send_emails`` e-mails the billing account's address through the
invitation e-mail provider (here the in-memory fake): at issue, 3 days before due, on the due
date, 7 and 14 days after; each step once (``platform.invoice_reminders``), audited in the same
transaction as the outcome. Paid, void, paused invoices and closing schools get nothing; nothing
happens while e-mail is off. Synthetic data only; addresses never reach logs or audit.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from app.core.config import EmailProviderKind, Settings
from app.core.db import platform_session
from app.notifications import email
from app.platform import billing, billing_emails
from app.platform import repository as repo
from app.platform.common import config, today_ist
from app.platform.link_providers.fake import FakeInvoiceLinks
from app.platform.schemas import PaymentIn

from .conftest import Api, MakeOperator, Operator, provision_payload
from .test_payment_links import payments_on  # noqa: F401  (fixture)

pytestmark = pytest.mark.db

BILLING_ADDRESS = "accounts@school.example.test"  # billing_account_payload's synthetic address
ON = Settings(
    email_provider=EmailProviderKind.FAKE,
    email_from="SchoolOS <no-reply@example.test>",
    email_app_url="https://app.example.test",
)
TODAY = today_ist()
DUE = TODAY + dt.timedelta(days=int(config()["billing"]["payment_terms_days"]))


@pytest.fixture
def email_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[email.FakeEmailSender]:
    monkeypatch.setattr(email, "get_settings", lambda: ON)
    fake = email.fake_sender()
    fake.clear()
    yield fake
    fake.clear()


@pytest.fixture
def billing_admin(make_operator: MakeOperator) -> Operator:
    return make_operator("billing_admin")


NewInvoice = Callable[..., tuple[uuid.UUID, uuid.UUID, str]]


@pytest.fixture
def new_invoice(api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]) -> NewInvoice:
    def make(*, issue: bool = True) -> tuple[uuid.UUID, uuid.UUID, str]:
        """(tenant id, invoice id, invoice number) of a new school's first invoice."""
        body = provision_payload(make_plan(base_price_inr="5000.00"), start_as="active")
        tid = uuid.UUID(api.call("POST", "/tenants", owner, json=body).json()["tenant_id"])
        with platform_session() as s:
            inv: Any = s.execute(
                text("SELECT id FROM platform.invoices WHERE tenant_id = :t"), {"t": tid}
            ).scalar_one()
        number = ""
        if issue:
            number = billing.issue_invoice(owner.actor, inv, today=TODAY).invoice_number or ""
        return tid, inv, number

    return make


def _mine(fake: email.FakeEmailSender, number: str) -> list[email.EmailMessage]:
    return [msg for msg in fake.sent if number in msg.subject]


def _rows(invoice_id: uuid.UUID) -> list[dict[str, Any]]:
    with platform_session() as s:
        return [
            dict(r)
            for r in s.execute(
                text(
                    "SELECT reminder_key, status, sent_at, with_payment_link, template_version "
                    "FROM platform.invoice_reminders WHERE invoice_id = :i ORDER BY send_on"
                ),
                {"i": invoice_id},
            ).mappings()
        ]


def _audit(resource_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    with platform_session() as s:
        return [
            dict(r)
            for r in s.execute(
                text(
                    "SELECT actor_type, summary, subject_tenant_id FROM platform.audit_events "
                    "WHERE resource_id = :r AND action = :a ORDER BY seq"
                ),
                {"r": resource_id, "a": action},
            ).mappings()
        ]


def _run(day: dt.date) -> dict[str, int]:
    return billing_emails.send_invoice_reminders(today=day)


# --- configuration and templates (unit) -------------------------------------------------------


def test_FR_PLT_061_schedule_is_configured_as_the_requirement_says() -> None:
    steps = [(s.key, s.relative_to, s.days) for s in billing_emails.schedule()]
    assert steps == [
        ("issued", "issue", 0),
        ("due_soon", "due", -3),
        ("due_today", "due", 0),
        ("overdue_7", "due", 7),
        ("overdue_14", "due", 14),
    ]


def test_FR_PLT_062_due_step_catch_up_and_never_before_issue() -> None:
    issue, due = dt.date(2026, 11, 1), dt.date(2026, 11, 16)

    def key(day: dt.date) -> str | None:
        step = billing_emails.due_step(issue, due, day)
        return step.key if step else None

    assert key(issue) == "issued"
    assert key(issue + dt.timedelta(days=2)) == "issued"  # caught up 2 days late
    assert key(issue + dt.timedelta(days=3)) is None  # missed for good
    assert key(due - dt.timedelta(days=3)) == "due_soon"
    assert key(due) == "due_today"
    assert key(due + dt.timedelta(days=1)) == "due_today"
    assert key(due + dt.timedelta(days=7)) == "overdue_7"
    assert key(due + dt.timedelta(days=14)) == "overdue_14"
    assert key(due + dt.timedelta(days=17)) is None
    assert key(issue - dt.timedelta(days=1)) is None
    # Terms shorter than 3 days: "3 days before due" falls before issue and is never sent.
    short_due = issue + dt.timedelta(days=2)
    assert billing_emails.due_step(issue, short_due, issue) is not None
    assert billing_emails.due_step(issue, short_due, issue).key == "issued"  # type: ignore[union-attr]


def test_FR_PLT_066_templates_are_plain_and_need_exactly_their_params() -> None:
    catalog = billing_emails.templates()
    assert {s.template_key for s in billing_emails.schedule()} <= set(catalog)
    assert billing_emails.template_version() == 2
    for key in (
        "usage_threshold.limit_near",
        "usage_threshold.limit_reached",
        "usage_threshold.ai_answers_near",
        "usage_threshold.ai_answers_used_up",
    ):
        assert key in catalog
    subject, body = billing_emails.render(
        "invoice_reminder.overdue",
        {
            "recipient": "Synthetic Educational Society",
            "invoice_number": "SOS/26-27/000001",
            "amount_due": billing_emails.rupees(Decimal("123456.5")),
            "due_on": "16 November 2026",
            "period": "1 November 2026 to 30 November 2026",
            "days_overdue": "7",
            "payment_section": billing_emails.payment_section(None, None),
        },
    )
    assert subject == "Overdue: SchoolOS invoice SOS/26-27/000001 (₹1,23,456.50)"
    assert "7 days overdue" in body
    assert "Nothing has been switched off" in body
    assert "{" not in body
    with pytest.raises(billing_emails.BillingEmailConfigError):
        billing_emails.render("invoice_reminder.issued", {"recipient": "x"})
    assert billing_emails.rupees(Decimal("5900")) == "₹5,900.00"
    assert billing_emails.rupees(Decimal("99")) == "₹99.00"


# --- the daily job ----------------------------------------------------------------------------


def test_FR_PLT_065_nothing_is_sent_or_recorded_while_email_is_off(
    new_invoice: NewInvoice,
) -> None:
    _, inv, _ = new_invoice()
    assert email.get_sender() is None
    assert _run(TODAY) == {"sent": 0, "outcome_unknown": 0, "rejected": 0, "retry": 0}
    assert _rows(inv) == []


def test_FR_PLT_019_each_step_is_emailed_once_to_the_billing_contact(
    new_invoice: NewInvoice,
    email_on: email.FakeEmailSender,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tid, inv, number = new_invoice()
    capsys.readouterr()
    _run(TODAY)
    _run(TODAY)  # a rerun sends nothing new
    sent = _mine(email_on, number)
    assert len(sent) == 1
    assert sent[0].to == BILLING_ADDRESS
    assert sent[0].template_key == "invoice_reminder.issued"
    assert "₹5,900.00" in sent[0].text
    assert "bank details" in sent[0].text
    rows = _rows(inv)
    assert [(r["reminder_key"], r["status"]) for r in rows] == [("issued", "sent")]
    assert rows[0]["sent_at"] is not None
    assert rows[0]["template_version"] == 2
    events = _audit(inv, "invoice.reminder_emailed")
    assert len(events) == 1
    assert events[0]["actor_type"] == "system"
    assert events[0]["subject_tenant_id"] == tid
    assert events[0]["summary"] == {
        "invoice_number": number,
        "reminder": "issued",
        "template": "invoice_reminder.issued",
        "outcome": "sent",
        "with_payment_link": False,
    }
    # A day with no step sends nothing; each later step once.
    for day, key in (
        (TODAY + dt.timedelta(days=5), None),
        (DUE - dt.timedelta(days=3), "invoice_reminder.due_soon"),
        (DUE, "invoice_reminder.due_today"),
        (DUE + dt.timedelta(days=7), "invoice_reminder.overdue"),
        (DUE + dt.timedelta(days=8), None),
        (DUE + dt.timedelta(days=14), "invoice_reminder.overdue"),
        (DUE + dt.timedelta(days=30), None),
    ):
        before = len(_mine(email_on, number))
        _run(day)
        _run(day)
        after = _mine(email_on, number)
        assert len(after) == before + (key is not None), day
        if key is not None:
            assert after[-1].template_key == key
    assert [r["reminder_key"] for r in _rows(inv)] == [
        "issued",
        "due_soon",
        "due_today",
        "overdue_7",
        "overdue_14",
    ]
    assert "14 days overdue" in _mine(email_on, number)[-1].text
    out = capsys.readouterr()
    logs = out.out + out.err
    assert "platform.billing_email.reminder" in logs
    for secret in (BILLING_ADDRESS, _mine(email_on, number)[0].subject):
        assert secret not in logs
    with platform_session() as s:
        summaries: list[str] = list(
            s.execute(
                text("SELECT summary::text FROM platform.audit_events WHERE resource_id = :r"),
                {"r": inv},
            ).scalars()
        )
    assert summaries
    assert all(BILLING_ADDRESS not in x for x in summaries)


def test_FR_PLT_063_paid_void_and_draft_invoices_get_no_reminder(
    new_invoice: NewInvoice, owner: Operator, email_on: email.FakeEmailSender
) -> None:
    _, paid, paid_no = new_invoice()
    billing.record_payment(
        owner.actor,
        paid,
        PaymentIn.model_validate(
            {
                "method": "bank_transfer",
                "amount_inr": "5900.00",
                "received_on": str(TODAY),
                "reference": f"UTR{uuid.uuid4().hex[:10].upper()}",
            }
        ),
    )
    _, void, void_no = new_invoice()
    billing.void_invoice(owner.actor, void, "Issued to the wrong school in error")
    _, draft, _ = new_invoice(issue=False)
    _run(TODAY)
    assert _mine(email_on, paid_no) == []
    assert _rows(paid) == []
    assert _mine(email_on, void_no) == []
    assert _rows(void) == []
    assert _rows(draft) == []


@pytest.mark.parametrize(("status", "reminded"), [("suspended", True), ("offboarding", False)])
def test_FR_PLT_063_school_status_rule(
    new_invoice: NewInvoice, email_on: email.FakeEmailSender, status: str, reminded: bool
) -> None:
    tid, inv, number = new_invoice()
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.deployments SET tenant_status = :st, tenant_status_reason = "
                "CASE WHEN :st = 'suspended' THEN 'billing' END WHERE tenant_id = :t"
            ),
            {"st": status, "t": tid},
        )
    _run(TODAY)
    assert bool(_mine(email_on, number)) is reminded
    assert bool(_rows(inv)) is reminded


@pytest.mark.usefixtures("payments_on")
def test_FR_PLT_064_active_payment_link_is_in_the_email(
    api: Api, new_invoice: NewInvoice, billing_admin: Operator, email_on: email.FakeEmailSender
) -> None:
    _, inv, number = new_invoice()
    res = api.call("POST", f"/invoices/{inv}/payment-links", billing_admin)
    assert res.status_code == 201, res.text
    url = res.json()["short_url"]
    _run(TODAY)
    (message,) = _mine(email_on, number)
    assert url in message.text
    assert "pay online" in message.text
    assert _rows(inv)[0]["with_payment_link"] is True
    FakeInvoiceLinks.reset()


def test_FR_PLT_064_no_link_while_online_payment_is_off(
    new_invoice: NewInvoice, email_on: email.FakeEmailSender
) -> None:
    _, inv, number = new_invoice()
    _run(TODAY)
    (message,) = _mine(email_on, number)
    assert "https://" not in message.text
    assert _rows(inv)[0]["with_payment_link"] is False


class _Failing:
    def __init__(self, exc: email.EmailError) -> None:
        self.exc = exc
        self.calls = 0

    def send(self, message: email.EmailMessage) -> str:
        self.calls += 1
        raise self.exc


def test_FR_PLT_062_provider_down_retries_unknown_and_rejected_never_resend(
    new_invoice: NewInvoice, monkeypatch: pytest.MonkeyPatch, email_on: email.FakeEmailSender
) -> None:
    _, down, down_no = new_invoice()
    failing = _Failing(email.EmailUnavailable("ServiceUnavailable"))
    monkeypatch.setattr(billing_emails, "_email_on", lambda: failing)
    _run(TODAY)
    assert _rows(down) == []  # certainly not sent: the claim is released
    assert _audit(down, "invoice.reminder_emailed") == []
    monkeypatch.setattr(billing_emails, "_email_on", lambda: email_on)
    _run(TODAY + dt.timedelta(days=1))  # inside the catch-up window
    assert len(_mine(email_on, down_no)) == 1

    for exc, status in (
        (email.EmailOutcomeUnknown("ReadTimeoutError"), "outcome_unknown"),
        (email.EmailRejected("MessageRejected"), "rejected"),
    ):
        _, inv, _ = new_invoice()
        failing = _Failing(exc)
        monkeypatch.setattr(billing_emails, "_email_on", lambda f=failing: f)
        _run(TODAY)
        calls = failing.calls
        _run(TODAY + dt.timedelta(days=1))
        assert failing.calls == calls  # never sent again
        assert [r["status"] for r in _rows(inv)] == [status]
        (event,) = _audit(inv, "invoice.reminder_emailed")
        assert event["summary"]["outcome"] == status


def test_FR_PLT_062_a_crashed_claim_is_shown_as_unknown_and_not_resent(
    new_invoice: NewInvoice, email_on: email.FakeEmailSender
) -> None:
    _, inv, number = new_invoice()
    with platform_session() as s:
        s.execute(
            text(
                "INSERT INTO platform.invoice_reminders (id, invoice_id, reminder_key, "
                "offset_days, send_on, status, template_key, template_version) VALUES "
                "(:i, :inv, 'issued', 0, :d, 'sending', 'invoice_reminder.issued', 1)"
            ),
            {"i": uuid.uuid4(), "inv": inv, "d": TODAY},
        )
    _run(TODAY)
    assert _mine(email_on, number) == []
    steps = billing_emails.reminder_history(inv, today=TODAY).steps
    assert steps[0].status == "outcome_unknown"


# --- operator view and pause (API) ------------------------------------------------------------


def test_FR_PLT_067_reminder_history_roles_and_404(
    api: Api, new_invoice: NewInvoice, make_operator: MakeOperator, email_on: email.FakeEmailSender
) -> None:
    _, inv, _ = new_invoice()
    _run(TODAY)
    for role in ("billing_admin", "platform_viewer", "platform_owner"):
        res = api.call("GET", f"/invoices/{inv}/reminders", make_operator(role))
        assert res.status_code == 200, (role, res.text)
    body = res.json()
    assert body["enabled"] is True
    assert body["paused"] is False
    assert [(s["key"], s["status"]) for s in body["steps"]] == [
        ("issued", "sent"),
        ("due_soon", "scheduled"),
        ("due_today", "scheduled"),
        ("overdue_7", "scheduled"),
        ("overdue_14", "scheduled"),
    ]
    assert body["steps"][2]["send_on"] == str(DUE)
    for role in ("support_agent", "platform_engineer"):
        res = api.call("GET", f"/invoices/{inv}/reminders", make_operator(role))
        assert res.status_code == 403, role
    unknown = api.call("GET", f"/invoices/{uuid.uuid4()}/reminders", make_operator("billing_admin"))
    assert unknown.status_code == 404


def test_FR_PLT_068_pause_and_resume_are_audited_and_stop_sending(
    api: Api,
    new_invoice: NewInvoice,
    billing_admin: Operator,
    make_operator: MakeOperator,
    email_on: email.FakeEmailSender,
) -> None:
    tid, inv, number = new_invoice()
    reason = {"reason": "School asked for time to pay, called on Monday"}
    viewer = make_operator("platform_viewer")
    denied = api.call("POST", f"/invoices/{inv}/reminders/pause", viewer, json=reason)
    assert denied.status_code == 403
    res = api.call("POST", f"/invoices/{inv}/reminders/pause", billing_admin, json=reason)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["paused"] is True
    assert body["paused_by"] == str(billing_admin.id)
    assert body["paused_by_name"] == "Synthetic Operator"
    assert body["pause_reason"] == reason["reason"]
    again = api.call("POST", f"/invoices/{inv}/reminders/pause", billing_admin, json=reason)
    assert (again.status_code, again.json()["code"]) == (409, "already_paused")
    (event,) = _audit(inv, "invoice.reminders_paused")
    assert event["summary"] == {"invoice_number": number}
    assert event["subject_tenant_id"] == tid

    _run(TODAY)
    assert _mine(email_on, number) == []
    assert _rows(inv) == []

    res = api.call("POST", f"/invoices/{inv}/reminders/resume", billing_admin)
    assert res.status_code == 200
    assert res.json()["paused"] is False
    assert len(_audit(inv, "invoice.reminders_resumed")) == 1
    resumed = api.call("POST", f"/invoices/{inv}/reminders/resume", billing_admin)
    assert (resumed.status_code, resumed.json()["code"]) == (409, "not_paused")
    _run(TODAY)
    assert len(_mine(email_on, number)) == 1

    short = api.call(
        "POST", f"/invoices/{inv}/reminders/pause", billing_admin, json={"reason": "x"}
    )
    assert short.status_code == 422
    missing = api.call(
        "POST", f"/invoices/{uuid.uuid4()}/reminders/pause", billing_admin, json=reason
    )
    assert missing.status_code == 404
    _, draft, _ = new_invoice(issue=False)
    res = api.call("POST", f"/invoices/{draft}/reminders/pause", billing_admin, json=reason)
    assert (res.status_code, res.json()["code"]) == (409, "invalid_state")


# --- usage thresholds to the billing contact (FR-PLT-021) -------------------------------------


def _cross(tid: uuid.UUID, metric: str, threshold: int, period: dt.date, limit: str) -> None:
    with platform_session() as s:
        assert repo.record_threshold(
            s,
            {
                "tenant_id": tid,
                "metric": metric,
                "threshold": threshold,
                "period_start": period,
                "usage_value": Decimal(limit) * threshold / 100,
                "limit_value": Decimal(limit),
            },
        )


def _threshold_rows(tid: uuid.UUID) -> list[tuple[str, int, str]]:
    with platform_session() as s:
        return [
            (r.metric, int(r.threshold), r.status)
            for r in s.execute(
                text(
                    "SELECT metric, threshold, status FROM platform.usage_threshold_emails "
                    "WHERE tenant_id = :t ORDER BY metric, threshold"
                ),
                {"t": tid},
            )
        ]


def _school_messages(fake: email.FakeEmailSender, key: str) -> list[email.EmailMessage]:
    return [msg for msg in fake.sent if msg.template_key == key]


def test_FR_PLT_069_threshold_crossings_email_the_billing_contact_once(
    new_invoice: NewInvoice, email_on: email.FakeEmailSender
) -> None:
    tid, _, _ = new_invoice(issue=False)
    # The job e-mails every school's new crossings: send what other tests left first, so the
    # count below is this school's alone whatever ran before.
    billing_emails.send_threshold_emails()
    email_on.clear()
    period = TODAY.replace(day=1)
    _cross(tid, "students", 80, period, "1000")
    billing_emails.send_threshold_emails()
    billing_emails.send_threshold_emails()
    near = _school_messages(email_on, "usage_threshold.limit_near")
    assert len(near) == 1
    assert near[0].to == BILLING_ADDRESS
    assert "80% of its SchoolOS plan's limit for active students" in near[0].text
    assert "Synthetic Public School" in near[0].subject
    _cross(tid, "students", 100, period, "1000")
    billing_emails.send_threshold_emails()
    assert len(_school_messages(email_on, "usage_threshold.limit_reached")) >= 1
    assert _threshold_rows(tid) == [("students", 80, "sent"), ("students", 100, "sent")]
    events = _audit(tid, "usage.threshold_emailed")
    assert [e["summary"]["threshold"] for e in events] == [80, 100]
    assert events[0]["summary"]["outcome"] == "sent"


def test_FR_PLT_080_both_new_send_only_100_and_old_crossings_are_not_emailed(
    new_invoice: NewInvoice, email_on: email.FakeEmailSender
) -> None:
    tid, _, _ = new_invoice(issue=False)
    period = TODAY.replace(day=1)
    _cross(tid, "ai_answers", 80, period, "1000")
    _cross(tid, "ai_answers", 100, period, "1000")
    _cross(tid, "documents", 80, period, "500")
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.usage_threshold_events SET crossed_at = now() - interval "
                "'10 days' WHERE tenant_id = :t AND metric = 'documents'"
            ),
            {"t": tid},
        )
    billing_emails.send_threshold_emails()
    assert _threshold_rows(tid) == [("ai_answers", 80, "superseded"), ("ai_answers", 100, "sent")]
    used_up = [
        msg
        for msg in _school_messages(email_on, "usage_threshold.ai_answers_used_up")
        if "1,000 AI answers" in msg.text
    ]
    assert used_up
    assert "Nothing is switched off" in used_up[-1].text
    assert len(_audit(tid, "usage.threshold_emailed")) == 1


def test_FR_PLT_081_threshold_emails_skip_closing_schools_and_email_off(
    new_invoice: NewInvoice, monkeypatch: pytest.MonkeyPatch
) -> None:
    tid, _, _ = new_invoice(issue=False)
    _cross(tid, "staff_users", 80, TODAY.replace(day=1), "50")
    assert billing_emails.send_threshold_emails()["sent"] == 0  # e-mail off
    assert _threshold_rows(tid) == []
    monkeypatch.setattr(email, "get_settings", lambda: ON)
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.deployments SET tenant_status = 'offboarding' WHERE tenant_id = :t"
            ),
            {"t": tid},
        )
    billing_emails.send_threshold_emails()
    assert _threshold_rows(tid) == []


# --- trial end (docs/16 §9.2; FR-SHW-043) -------------------------------------------------------


@pytest.fixture
def new_trial(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> Callable[[], tuple[uuid.UUID, uuid.UUID, dt.date]]:
    def make() -> tuple[uuid.UUID, uuid.UUID, dt.date]:
        """(tenant id, subscription id, the day the trial ends) of a new school in trial."""
        body = provision_payload(make_plan(trial_days=30), start_as="trial")
        tid = uuid.UUID(api.call("POST", "/tenants", owner, json=body).json()["tenant_id"])
        with platform_session() as s:
            sub: Any = s.execute(
                text("SELECT id, trial_ends_at FROM platform.subscriptions WHERE tenant_id = :t"),
                {"t": tid},
            ).one()
        return tid, sub.id, today_ist(sub.trial_ends_at)

    return make


def _trial_rows(sub_id: uuid.UUID) -> list[tuple[str, dt.date, str]]:
    with platform_session() as s:
        return [
            (r.reminder_key, r.trial_ends_on, r.status)
            for r in s.execute(
                text(
                    "SELECT reminder_key, trial_ends_on, status FROM platform.trial_reminders "
                    "WHERE subscription_id = :i ORDER BY trial_ends_on, claimed_at"
                ),
                {"i": sub_id},
            )
        ]


def _trial_run(day: dt.date) -> dict[str, int]:
    return billing_emails.send_trial_reminders(today=day)


def _before(end: dt.date, days: int) -> dt.date:
    return end - dt.timedelta(days=days)


def test_FR_SHW_043_trial_steps_catch_up_and_never_outside_the_trial() -> None:
    start, end = dt.date(2026, 11, 1), dt.date(2026, 12, 1)
    assert billing_emails.trial_schedule() == (("trial_ends_14", 14), ("trial_ends_3", 3))

    def key(days_left: int, *, started: dt.date = start) -> str | None:
        return billing_emails.due_trial_step(started, end, _before(end, days_left))

    assert key(15) is None
    assert key(14) == "trial_ends_14"
    assert key(12) == "trial_ends_14"  # caught up 2 days late
    assert key(11) is None
    assert key(3) == key(1) == "trial_ends_3"
    assert key(0) is None  # on the day itself an operator decides
    assert key(-1) is None
    # A 13-day trial: "14 days before" falls before it began.
    assert key(13, started=_before(end, 13)) is None


def test_FR_SHW_043_billing_contact_is_reminded_once_per_step_and_again_after_an_extension(
    new_trial: Callable[[], tuple[uuid.UUID, uuid.UUID, dt.date]],
    email_on: email.FakeEmailSender,
    billing_admin: Operator,
) -> None:
    tid, sub_id, end = new_trial()
    _trial_run(_before(end, 14))
    _trial_run(_before(end, 14))
    assert _trial_rows(sub_id) == [("trial_ends_14", end, "sent")]
    _trial_run(_before(end, 1))
    assert _trial_rows(sub_id)[1:] == [("trial_ends_3", end, "sent")]
    when = billing_emails.day_text(end)
    mine = [msg for msg in email_on.sent if msg.to == BILLING_ADDRESS and when in msg.subject]
    assert any("(in 14 days)" in msg.text for msg in mine)
    assert any("(tomorrow)" in msg.text for msg in mine)
    events = _audit(sub_id, "subscription.trial_reminder_emailed")
    assert [e["summary"]["reminder"] for e in events] == ["trial_ends_14", "trial_ends_3"]
    assert all(e["subject_tenant_id"] == tid for e in events)
    assert BILLING_ADDRESS not in str(events)

    later = dt.datetime.combine(end + dt.timedelta(days=20), dt.time(6), dt.UTC)
    billing.extend_trial(billing_admin.actor, sub_id, later)
    new_end = today_ist(later)
    _trial_run(_before(new_end, 3))
    assert _trial_rows(sub_id)[2:] == [("trial_ends_3", new_end, "sent")]


def test_FR_SHW_043_no_reminder_once_decided_or_closing_or_with_email_off(
    new_trial: Callable[[], tuple[uuid.UUID, uuid.UUID, dt.date]],
    monkeypatch: pytest.MonkeyPatch,
    billing_admin: Operator,
) -> None:
    _, off, end = new_trial()
    assert _trial_run(_before(end, 14))["sent"] == 0  # e-mail off
    assert _trial_rows(off) == []
    monkeypatch.setattr(email, "get_settings", lambda: ON)
    _, decided, end = new_trial()
    billing.activate_subscription(billing_admin.actor, decided)
    closing_school, closing, _ = new_trial()
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.deployments SET tenant_status = 'offboarding' WHERE tenant_id = :t"
            ),
            {"t": closing_school},
        )
    _trial_run(_before(end, 14))
    assert _trial_rows(decided) == []
    assert _trial_rows(closing) == []
    email.fake_sender().clear()


def test_FR_SHW_043_a_provider_that_did_not_send_is_tried_again(
    new_trial: Callable[[], tuple[uuid.UUID, uuid.UUID, dt.date]],
    email_on: email.FakeEmailSender,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, sub_id, end = new_trial()
    with monkeypatch.context() as patched:
        patched.setattr(billing_emails, "_deliver", lambda _s, _m: ("retry", "unavailable"))
        _trial_run(_before(end, 14))
    assert _trial_rows(sub_id) == []
    _trial_run(_before(end, 13))
    assert _trial_rows(sub_id) == [("trial_ends_14", end, "sent")]
