"""Billing e-mails from the control plane: invoice payment reminders and usage-threshold e-mails
to the school's billing contact (FR-PLT-019, FR-PLT-021; FR-PLT-061..069, FR-PLT-080..082;
docs/16 §5.8b; lead decision D94, PO to confirm).

**Who gets them.** The billing account's ``billing_email``: the school's own account, or the
group's account for a consolidated group invoice (docs/16 §5.6, §5.9a). Owners and principals
are told about usage in the app and, at 100 %, by e-mail from the school side (D57, D70); this
module adds the billing contact, who is not a SchoolOS user. Nothing ever goes to parents.

**Transport.** The e-mail provider of the staff invitations (``app.notifications.email``:
``SOS_EMAIL_PROVIDER``; SES in staging and production, the in-memory fake locally and in CI).
Only the transport is used (``get_sender`` and the message and error types; ADR-0020 amendment
of D94, pinned in ``tests/platform/test_boundaries.py``): no tenant table, no school session.
While no provider is configured the job does nothing and records nothing, like the
invitations: nothing is sent later for the days it was off beyond the catch-up window.

**Payment reminders (FR-PLT-019).** The daily beat task ``billing.send_emails`` (09:00 IST,
shared deployment only) looks at every issued invoice with a balance due whose reminders are not
paused. For each step of ``billing.yaml`` ``billing_emails.invoice_reminders.schedule`` (at
issue, 3 days before due, on the due date, 7 and 14 days after) it computes the day; the latest
step whose day is today or up to ``catch_up_days`` earlier, and not before the issue date, is
sent once: ``platform.invoice_reminders`` is unique per invoice and step. The row is claimed
(``sending``) and committed before the provider is called, then settled (``sent``,
``outcome_unknown`` or ``rejected``) with the audit event ``invoice.reminder_emailed`` in the
same transaction. A provider failure that certainly did not send (``EmailUnavailable``)
releases the claim so a later run (inside the window) tries again; a claim left by a crash is
shown as ``outcome_unknown`` and never sent again (no duplicate e-mail). Paid, void and draft
invoices get nothing; neither do schools in ``skip_school_statuses`` (offboarding, deleted).
While ``SOS_PLATFORM_PAYMENTS_ENABLED`` is on, an active payment link (FA-13) asking exactly the
balance due is put in the e-mail.

**Pause (FR-PLT-019, D94).** Operators with ``platform.invoices.manage`` may pause one issued
invoice's reminders with a reason (``platform.invoice_reminder_pauses``) and resume them; both
audited (``invoice.reminders_paused`` / ``invoice.reminders_resumed``). Steps whose day passes
while paused are not sent late beyond the catch-up window.

**Usage thresholds (FR-PLT-021).** The same task e-mails the school's billing contact each new
row of ``platform.usage_threshold_events`` (plan limits at 80 and 100 %, the AI answer bundle at
80 and 100 %) not older than ``threshold_emails.max_age_days``, once per crossing
(``platform.usage_threshold_emails``; audit ``usage.threshold_emailed``). When 80 and 100 of
the same metric and period are both new, only 100 is sent and 80 is recorded ``superseded``.

**Trial end (docs/16 §9.2; FR-SHW-043).** The same task reminds the billing contact of a school in
trial 14 and 3 days before the trial ends (``billing_emails.trial_reminders``), once per step and
end date (``platform.trial_reminders``; audit ``subscription.trial_reminder_emailed``), with the
claim and outcome rules above. An extended trial is reminded again before its new end.

Addresses, subjects and bodies are never logged, audited or stored: log lines carry the
template key, IDs, counts and outcome codes only (invariant 5).
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from importlib import resources
from typing import Any, Final, Literal

import yaml
from sqlalchemy import RowMapping, and_, delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.db import platform_session
from app.core.errors import Conflict, NotFound
from app.core.ids import new_id
from app.core.logging import get_logger
from app.notifications.email import (
    EmailError,
    EmailMessage,
    EmailOutcomeUnknown,
    EmailRejected,
    EmailSender,
    EmailUnavailable,
    get_sender,
)
from app.platform import models as m
from app.platform import payment_links
from app.platform import repository as repo
from app.platform.common import SYSTEM, Actor, audit_platform, config, now, today_ist
from app.platform.schemas import InvoiceRemindersOut, InvoiceReminderStepOut

log = get_logger(__name__)

REMINDER_ACTION: Final = "invoice.reminder_emailed"
THRESHOLD_ACTION: Final = "usage.threshold_emailed"
TRIAL_ACTION: Final = "subscription.trial_reminder_emailed"
TRIAL_TEMPLATE: Final = "trial_reminder.ends_soon"
PAUSED_ACTION: Final = "invoice.reminders_paused"
RESUMED_ACTION: Final = "invoice.reminders_resumed"
AI_ANSWERS_METRIC: Final = "ai_answers"

_PLACEHOLDER: Final = re.compile(r"\{([a-z_]+)\}")
_KEY_RE: Final = re.compile(r"^[a-z_]+(\.[a-z_]+)+$")
_STEP_KEY_RE: Final = re.compile(r"^[a-z][a-z0-9_]{0,39}$")

Outcome = Literal["sent", "outcome_unknown", "rejected", "retry"]


class BillingEmailConfigError(ValueError):
    """``billing.yaml`` ``billing_emails`` or ``email_templates.yaml`` is malformed."""


# --- templates --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Template:
    key: str
    params: frozenset[str]
    subject: str
    body: str


@lru_cache(maxsize=1)
def _templates_raw() -> dict[str, Any]:
    text = resources.files("app.platform").joinpath("email_templates.yaml").read_text("utf-8")
    raw = yaml.safe_load(text)
    if not isinstance(raw, dict) or not isinstance(raw.get("version"), int):
        raise BillingEmailConfigError("email_templates.yaml: expected a mapping with a version")
    return raw


def template_version() -> int:
    return int(_templates_raw()["version"])


@lru_cache(maxsize=1)
def templates() -> dict[str, Template]:
    items = _templates_raw().get("templates")
    if not isinstance(items, dict) or not items:
        raise BillingEmailConfigError("email_templates.yaml: 'templates' must be a mapping")
    out: dict[str, Template] = {}
    for key, spec in items.items():
        if not _KEY_RE.match(str(key)) or not isinstance(spec, dict):
            raise BillingEmailConfigError(f"bad template {key!r}")
        if set(spec) != {"params", "subject", "body"}:
            raise BillingEmailConfigError(f"{key}: needs exactly params, subject and body")
        params, subject, body = spec["params"], spec["subject"], spec["body"]
        if not isinstance(params, list) or not all(isinstance(p, str) for p in params):
            raise BillingEmailConfigError(f"{key}: params must be a list of names")
        if not isinstance(subject, str) or not isinstance(body, str) or "\n" in subject.strip():
            raise BillingEmailConfigError(f"{key}: subject is one line and body is text")
        used = set(_PLACEHOLDER.findall(subject)) | set(_PLACEHOLDER.findall(body))
        if used != set(params):
            raise BillingEmailConfigError(f"{key}: placeholders must equal params")
        out[str(key)] = Template(str(key), frozenset(params), subject.strip(), body.strip())
    return out


def _fill(text: str, params: Mapping[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda match: params[match.group(1)], text)


def render(key: str, params: Mapping[str, str]) -> tuple[str, str]:
    """(subject, plain-text body) of template ``key``; ``params`` must be exactly its params."""
    template = templates().get(key)
    if template is None:
        raise BillingEmailConfigError(f"unknown template {key!r}")
    if set(params) != template.params:
        raise BillingEmailConfigError(f"{key}: params must be exactly {sorted(template.params)}")
    subject = " ".join(_fill(template.subject, params).split())
    return subject, _fill(template.body, params).strip() + "\n"


def metric_label(metric: str) -> str:
    labels: dict[str, str] = _templates_raw()["metric_labels"]
    return labels.get(metric, labels["other"])


def payment_section(url: str | None, expires_on: dt.date | None) -> str:
    snippets: dict[str, str] = _templates_raw()["payment_section"]
    if url is None or expires_on is None:
        return snippets["without_link"]
    return _fill(
        snippets["with_link"], {"payment_url": url, "link_expires_on": day_text(expires_on)}
    )


def day_text(day: dt.date) -> str:
    return f"{day.day} {calendar.month_name[day.month]} {day.year}"


def rupees(amount: Decimal) -> str:
    """Indian digit grouping: ₹1,23,456.00."""
    whole, _, paise = f"{Decimal(amount):.2f}".partition(".")
    sign = "-" if whole.startswith("-") else ""
    whole = whole.lstrip("-")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return f"{sign}₹{whole}.{paise}"


# --- configuration ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Step:
    key: str
    relative_to: Literal["issue", "due"]
    days: int

    @property
    def template_key(self) -> str:
        if self.relative_to == "issue":
            return "invoice_reminder.issued"
        if self.days < 0:
            return "invoice_reminder.due_soon"
        if self.days == 0:
            return "invoice_reminder.due_today"
        return "invoice_reminder.overdue"

    def send_on(self, issue_date: dt.date, due_date: dt.date) -> dt.date:
        base = issue_date if self.relative_to == "issue" else due_date
        return base + dt.timedelta(days=self.days)


def _cfg() -> dict[str, Any]:
    section: dict[str, Any] = config()["billing_emails"]
    return section


@lru_cache(maxsize=1)
def schedule() -> tuple[Step, ...]:
    raw = _cfg()["invoice_reminders"]["schedule"]
    steps: list[Step] = []
    for item in raw:
        key, base, days = item.get("key"), item.get("from"), item.get("days")
        if not isinstance(key, str) or not _STEP_KEY_RE.match(key):
            raise BillingEmailConfigError(f"bad reminder key {key!r}")
        if base not in ("issue", "due") or not isinstance(days, int) or not -60 <= days <= 120:
            raise BillingEmailConfigError(f"{key}: from must be issue or due, days -60..120")
        steps.append(Step(key, base, days))
    if len({s.key for s in steps}) != len(steps) or not steps:
        raise BillingEmailConfigError("reminder keys must be unique and at least one")
    return tuple(steps)


def _catch_up_days() -> int:
    return int(_cfg()["invoice_reminders"]["catch_up_days"])


def _skip_statuses(section: str) -> frozenset[str]:
    return frozenset(str(v) for v in _cfg()[section]["skip_school_statuses"])


def due_step(issue_date: dt.date, due_date: dt.date, today: dt.date) -> Step | None:
    """The latest step due today or up to ``catch_up_days`` earlier, never before issue."""
    earliest = today - dt.timedelta(days=_catch_up_days())
    best: tuple[dt.date, int, Step] | None = None
    for position, step in enumerate(schedule()):
        day = step.send_on(issue_date, due_date)
        if day < issue_date or not earliest <= day <= today:
            continue
        if best is None or (day, position) > (best[0], best[1]):
            best = (day, position, step)
    return best[2] if best else None


def _email_on() -> EmailSender | None:
    return get_sender()


# --- sending ----------------------------------------------------------------------------------


def _deliver(sender: EmailSender, message: EmailMessage) -> tuple[Outcome, str | None]:
    try:
        sender.send(message)
    except EmailOutcomeUnknown as exc:
        return "outcome_unknown", exc.code
    except EmailUnavailable as exc:
        return "retry", exc.code
    except EmailRejected as exc:
        return "rejected", exc.code
    except EmailError as exc:
        return "rejected", exc.code
    return "sent", None


def _balance(invoice: Mapping[Any, Any]) -> Decimal:
    return (
        Decimal(invoice["total_inr"])
        - Decimal(invoice["amount_paid_inr"])
        - Decimal(invoice["tds_inr"])
    )


def _school_closed(s: Session, tenant_id: uuid.UUID | None, section: str) -> bool:
    if tenant_id is None:
        return False
    dep = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == tenant_id)
    return dep is not None and str(dep["tenant_status"]) in _skip_statuses(section)


def _invoice_schools(s: Session, invoice: Mapping[Any, Any]) -> list[RowMapping]:
    """The deployments of the school an invoice bills, or of every school on a group's."""
    if invoice["tenant_id"] is not None:
        ids = [invoice["tenant_id"]]
    else:
        billed = select(m.invoices.c.tenant_id).where(
            m.invoices.c.consolidated_into_id == invoice["id"]
        )
        ids = list(s.execute(billed).scalars())
    d = m.deployments
    return list(s.execute(select(d).where(d.c.tenant_id.in_(ids))).mappings())


def _template_key(s: Session, step: Step, invoice: Mapping[Any, Any]) -> str:
    """The step's template; the overdue one says so when a school it bills is suspended."""
    if step.template_key == "invoice_reminder.overdue" and any(
        d["tenant_status"] == "suspended" for d in _invoice_schools(s, invoice)
    ):
        return "invoice_reminder.overdue_paused"
    return step.template_key


def _where_to_see(s: Session, invoice: Mapping[Any, Any]) -> str:
    schools = _invoice_schools(s, invoice)
    on_page = invoice["tenant_id"] is not None and all(d["mode"] == "shared" for d in schools)
    snippets: dict[str, str] = _templates_raw()["where_to_see"]
    return snippets["school_page" if on_page else "support"].strip()


def _payment_link(s: Session, invoice: Mapping[Any, Any]) -> tuple[str | None, dt.date | None]:
    """An active, unexpired FA-13 link asking exactly the balance due, while online payment of
    SchoolOS invoices is on (FR-PAY-026)."""
    if not payment_links.enabled():
        return None, None
    t = m.invoice_payment_links
    link = s.execute(
        select(t.c.short_url, t.c.amount_inr, t.c.expire_by).where(
            t.c.invoice_id == invoice["id"], t.c.status == "active", t.c.expire_by > now()
        )
    ).first()
    if link is None or Decimal(link.amount_inr) != _balance(invoice):
        return None, None
    return str(link.short_url), today_ist(link.expire_by)


@dataclass(frozen=True, slots=True)
class _Claim:
    row_id: uuid.UUID
    invoice_id: uuid.UUID
    tenant_id: uuid.UUID | None
    invoice_number: str
    step: Step
    message: EmailMessage
    with_link: bool


def _reminder_step(s: Session, inv: Mapping[Any, Any] | None, today: dt.date) -> Step | None:
    """The step to send now for a locked invoice row, or ``None``: only an issued invoice with
    a balance due, issued on or before today, not paused, of a school that is not closing."""
    if inv is None or inv["status"] != "issued" or _balance(inv) <= 0:
        return None
    if inv["issue_date"] is None or inv["due_date"] is None or inv["issue_date"] > today:
        return None
    pauses = m.invoice_reminder_pauses
    if repo.get_by(s, pauses, pauses.c.invoice_id == inv["id"]) is not None:
        return None
    if _school_closed(s, inv["tenant_id"], "invoice_reminders"):
        return None
    return due_step(inv["issue_date"], inv["due_date"], today)


def _claim_reminder(invoice_id: uuid.UUID, today: dt.date) -> _Claim | None:
    with platform_session() as s:
        inv = (
            s.execute(
                select(m.invoices)
                .where(m.invoices.c.id == invoice_id)
                .with_for_update(skip_locked=True)
            )
            .mappings()
            .one_or_none()
        )
        step = _reminder_step(s, inv, today)
        if inv is None or step is None:
            return None
        account = repo.get(s, m.billing_accounts, inv["billing_account_id"])
        if account is None or not account["billing_email"]:
            return None
        url, expires_on = _payment_link(s, inv)
        params = {
            "recipient": str(inv["recipient_legal_name"]),
            "invoice_number": str(inv["invoice_number"]),
            "amount_due": rupees(_balance(inv)),
            "due_on": day_text(inv["due_date"]),
            # period_end is the first day not billed: name the last day, like the invoice.
            "period": (
                f"{day_text(inv['period_start'])} to "
                f"{day_text(inv['period_end'] - dt.timedelta(days=1))}"
            ),
            "payment_section": payment_section(url, expires_on),
        }
        if step.template_key == "invoice_reminder.issued":
            params["payment_section"] += "\n\n" + _where_to_see(s, inv)
        if step.template_key == "invoice_reminder.overdue":
            params["days_overdue"] = str((today - inv["due_date"]).days)
        template_key = _template_key(s, step, inv)
        subject, body = render(template_key, params)
        row_id = new_id()
        claimed = s.execute(
            pg_insert(m.invoice_reminders)
            .values(
                id=row_id,
                invoice_id=invoice_id,
                reminder_key=step.key,
                offset_days=step.days,
                send_on=step.send_on(inv["issue_date"], inv["due_date"]),
                status="sending",
                template_key=template_key,
                template_version=template_version(),
                with_payment_link=url is not None,
            )
            .on_conflict_do_nothing(index_elements=["invoice_id", "reminder_key"])
            .returning(m.invoice_reminders.c.id)
        ).scalar_one_or_none()
        if claimed is None:
            return None
        return _Claim(
            row_id=row_id,
            invoice_id=invoice_id,
            tenant_id=inv["tenant_id"],
            invoice_number=str(inv["invoice_number"]),
            step=step,
            message=EmailMessage(
                to=str(account["billing_email"]),
                subject=subject,
                text=body,
                template_key=template_key,
                language="en",
            ),
            with_link=url is not None,
        )


def _settle_reminder(claim: _Claim, outcome: Outcome, error_code: str | None) -> None:
    t = m.invoice_reminders
    with platform_session() as s:
        if outcome == "retry":
            # Certainly not sent: release the claim so a later run inside the window retries.
            s.execute(delete(t).where(t.c.id == claim.row_id, t.c.status == "sending"))
            return
        s.execute(
            update(t)
            .where(t.c.id == claim.row_id)
            .values(
                status=outcome,
                error_code=error_code,
                sent_at=now() if outcome == "sent" else None,
            )
        )
        audit_platform(
            s,
            SYSTEM,
            REMINDER_ACTION,
            "invoice",
            claim.invoice_id,
            {
                "invoice_number": claim.invoice_number,
                "reminder": claim.step.key,
                "template": claim.message.template_key,
                "outcome": outcome,
                "with_payment_link": claim.with_link,
            },
            tenant_id=claim.tenant_id,
        )


def _open_invoice_ids(today: dt.date) -> list[uuid.UUID]:
    inv, pauses = m.invoices, m.invoice_reminder_pauses
    with platform_session() as s:
        return list(
            s.execute(
                select(inv.c.id)
                .outerjoin(pauses, pauses.c.invoice_id == inv.c.id)
                .where(
                    inv.c.status == "issued",
                    inv.c.issue_date <= today,
                    inv.c.total_inr > inv.c.amount_paid_inr + inv.c.tds_inr,
                    pauses.c.invoice_id.is_(None),
                )
                .order_by(inv.c.issue_date, inv.c.id)
            ).scalars()
        )


def send_invoice_reminders(*, today: dt.date | None = None) -> dict[str, int]:
    """Send the payment reminders due today (FR-PLT-019). Counts by outcome."""
    counts = {"sent": 0, "outcome_unknown": 0, "rejected": 0, "retry": 0}
    sender = _email_on()
    if sender is None:
        log.info("platform.billing_email.skipped", action="invoice_reminders", outcome="email_off")
        return counts
    today = today or today_ist()
    for invoice_id in _open_invoice_ids(today):
        try:
            claim = _claim_reminder(invoice_id, today)
            if claim is None:
                continue
            outcome, code = _deliver(sender, claim.message)
            _settle_reminder(claim, outcome, code)
        except Exception as exc:
            log.warning(
                "platform.billing_email.failed",
                resource_type="invoice",
                resource_id=str(invoice_id),
                error_type=type(exc).__name__,
            )
            continue
        counts[outcome] += 1
        log.info(
            "platform.billing_email.reminder",
            resource_type="invoice",
            resource_id=str(invoice_id),
            action=claim.message.template_key,
            outcome=outcome,
            error_code=code,
        )
    return counts


# --- usage thresholds -------------------------------------------------------------------------


def _threshold_template(metric: str, threshold: int) -> str:
    if metric == AI_ANSWERS_METRIC:
        return f"usage_threshold.ai_answers_{'used_up' if threshold >= 100 else 'near'}"
    return f"usage_threshold.limit_{'reached' if threshold >= 100 else 'near'}"


def _new_crossings(since: dt.datetime) -> dict[tuple[uuid.UUID, str, dt.date], list[RowMapping]]:
    e, x = m.usage_threshold_events, m.usage_threshold_emails
    with platform_session() as s:
        rows = s.execute(
            select(e)
            .outerjoin(
                x,
                and_(
                    x.c.tenant_id == e.c.tenant_id,
                    x.c.metric == e.c.metric,
                    x.c.threshold == e.c.threshold,
                    x.c.period_start == e.c.period_start,
                ),
            )
            .where(x.c.tenant_id.is_(None), e.c.crossed_at >= since)
            .order_by(e.c.tenant_id, e.c.metric, e.c.period_start, e.c.threshold)
        ).mappings()
        groups: dict[tuple[uuid.UUID, str, dt.date], list[RowMapping]] = {}
        for r in rows:
            groups.setdefault((r["tenant_id"], r["metric"], r["period_start"]), []).append(r)
    return groups


@dataclass(frozen=True, slots=True)
class _ThresholdClaim:
    tenant_id: uuid.UUID
    metric: str
    threshold: int
    period_start: dt.date
    message: EmailMessage


def _claim_threshold(rows: list[RowMapping]) -> _ThresholdClaim | None:
    top = rows[-1]  # ordered by threshold
    tenant_id, metric, period = top["tenant_id"], str(top["metric"]), top["period_start"]
    threshold = int(top["threshold"])
    key = _threshold_template(metric, threshold)
    with platform_session() as s:
        if _school_closed(s, tenant_id, "threshold_emails"):
            return None
        dep = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == tenant_id)
        account = repo.get_by(s, m.billing_accounts, m.billing_accounts.c.tenant_id == tenant_id)
        if dep is None or account is None or not account["billing_email"]:
            return None
        params = {"school": str(dep["school_name"]), "threshold": str(threshold)}
        if metric == AI_ANSWERS_METRIC:
            params["included"] = f"{int(top['limit_value']):,}"
        else:
            params["metric_label"] = metric_label(metric)
        subject, body = render(key, params)
        base = {
            "tenant_id": tenant_id,
            "metric": metric,
            "period_start": period,
            "template_key": key,
            "template_version": template_version(),
        }
        claimed = s.execute(
            pg_insert(m.usage_threshold_emails)
            .values(**base, threshold=threshold, status="sending")
            .on_conflict_do_nothing()
            .returning(m.usage_threshold_emails.c.tenant_id)
        ).scalar_one_or_none()
        if claimed is None:
            return None
        for lower in rows[:-1]:
            s.execute(
                pg_insert(m.usage_threshold_emails)
                .values(
                    {
                        **base,
                        "threshold": int(lower["threshold"]),
                        "status": "superseded",
                        "template_key": _threshold_template(metric, int(lower["threshold"])),
                    }
                )
                .on_conflict_do_nothing()
            )
        return _ThresholdClaim(
            tenant_id,
            metric,
            threshold,
            period,
            EmailMessage(
                to=str(account["billing_email"]),
                subject=subject,
                text=body,
                template_key=key,
                language="en",
            ),
        )


def _settle_threshold(claim: _ThresholdClaim, outcome: Outcome, error_code: str | None) -> None:
    x = m.usage_threshold_emails
    where = (
        x.c.tenant_id == claim.tenant_id,
        x.c.metric == claim.metric,
        x.c.threshold == claim.threshold,
        x.c.period_start == claim.period_start,
    )
    with platform_session() as s:
        if outcome == "retry":
            s.execute(delete(x).where(*where, x.c.status == "sending"))
            return
        s.execute(
            update(x)
            .where(*where)
            .values(
                status=outcome,
                error_code=error_code,
                sent_at=now() if outcome == "sent" else None,
            )
        )
        audit_platform(
            s,
            SYSTEM,
            THRESHOLD_ACTION,
            "tenant",
            claim.tenant_id,
            {
                "metric": claim.metric,
                "threshold": claim.threshold,
                "period_start": str(claim.period_start),
                "template": claim.message.template_key,
                "outcome": outcome,
            },
            tenant_id=claim.tenant_id,
        )


def send_threshold_emails(*, at: dt.datetime | None = None) -> dict[str, int]:
    """E-mail new threshold crossings to the school's billing contact (FR-PLT-021)."""
    counts = {"sent": 0, "outcome_unknown": 0, "rejected": 0, "retry": 0}
    sender = _email_on()
    if sender is None:
        log.info("platform.billing_email.skipped", action="threshold_emails", outcome="email_off")
        return counts
    since = (at or now()) - dt.timedelta(days=int(_cfg()["threshold_emails"]["max_age_days"]))
    for (tenant_id, _metric, _period), rows in _new_crossings(since).items():
        try:
            claim = _claim_threshold(rows)
            if claim is None:
                continue
            outcome, code = _deliver(sender, claim.message)
            _settle_threshold(claim, outcome, code)
        except Exception as exc:
            log.warning(
                "platform.billing_email.failed",
                tenant_id=str(tenant_id),
                resource_type="usage_threshold",
                error_type=type(exc).__name__,
            )
            continue
        counts[outcome] += 1
        log.info(
            "platform.billing_email.threshold",
            tenant_id=str(tenant_id),
            action=claim.message.template_key,
            count=claim.threshold,
            outcome=outcome,
            error_code=code,
        )
    return counts


# --- trial end (docs/16 §9.2; FR-SHW-043) -------------------------------------------------------


@lru_cache(maxsize=1)
def trial_schedule() -> tuple[tuple[str, int], ...]:
    """(key, days before the trial's end), the earliest reminder first."""
    steps: list[tuple[str, int]] = []
    for item in _cfg()["trial_reminders"]["schedule"]:
        key, days = item.get("key"), item.get("days_before")
        if not isinstance(key, str) or not _STEP_KEY_RE.match(key):
            raise BillingEmailConfigError(f"bad trial reminder key {key!r}")
        if not isinstance(days, int) or not 1 <= days <= 60:
            raise BillingEmailConfigError(f"{key}: days_before must be 1..60")
        steps.append((key, days))
    if len({k for k, _ in steps}) != len(steps) or not steps:
        raise BillingEmailConfigError("trial reminder keys must be unique and at least one")
    return tuple(sorted(steps, key=lambda s: -s[1]))


def due_trial_step(started_on: dt.date, ends_on: dt.date, today: dt.date) -> str | None:
    """The latest step due today or up to ``catch_up_days`` earlier; never for a day before the
    trial began, and nothing from the end day on."""
    if today >= ends_on:
        return None
    earliest = today - dt.timedelta(days=int(_cfg()["trial_reminders"]["catch_up_days"]))
    due = None
    for key, days in trial_schedule():
        day = ends_on - dt.timedelta(days=days)
        if max(earliest, started_on) <= day <= today:
            due = key
    return due


@dataclass(frozen=True, slots=True)
class _TrialClaim:
    row_id: uuid.UUID
    subscription_id: uuid.UUID
    tenant_id: uuid.UUID
    step: str
    ends_on: dt.date
    message: EmailMessage


def _claim_trial(subscription_id: uuid.UUID, today: dt.date) -> _TrialClaim | None:
    subs, t = m.subscriptions, m.trial_reminders
    with platform_session() as s:
        sub = (
            s.execute(
                select(subs).where(subs.c.id == subscription_id).with_for_update(skip_locked=True)
            )
            .mappings()
            .one_or_none()
        )
        if sub is None or sub["status"] != "trial" or sub["trial_ends_at"] is None:
            return None
        ends_on = today_ist(sub["trial_ends_at"])  # billing days are IST days (audit L-07)
        step = due_trial_step(sub["current_period_start"], ends_on, today)
        if step is None or _school_closed(s, sub["tenant_id"], "trial_reminders"):
            return None
        dep = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == sub["tenant_id"])
        account = repo.get(s, m.billing_accounts, sub["billing_account_id"])
        if dep is None or account is None or not account["billing_email"]:
            return None
        days_left = (ends_on - today).days
        subject, body = render(
            TRIAL_TEMPLATE,
            {
                "school": str(dep["school_name"]),
                "ends_on": day_text(ends_on),
                "when": "tomorrow" if days_left == 1 else f"in {days_left} days",
            },
        )
        row_id = new_id()
        claimed = s.execute(
            pg_insert(t)
            .values(
                id=row_id,
                subscription_id=subscription_id,
                reminder_key=step,
                trial_ends_on=ends_on,
                status="sending",
                template_key=TRIAL_TEMPLATE,
                template_version=template_version(),
            )
            .on_conflict_do_nothing(
                index_elements=["subscription_id", "reminder_key", "trial_ends_on"]
            )
            .returning(t.c.id)
        ).scalar_one_or_none()
        if claimed is None:
            return None
        return _TrialClaim(
            row_id=row_id,
            subscription_id=subscription_id,
            tenant_id=sub["tenant_id"],
            step=step,
            ends_on=ends_on,
            message=EmailMessage(
                to=str(account["billing_email"]),
                subject=subject,
                text=body,
                template_key=TRIAL_TEMPLATE,
                language="en",
            ),
        )


def _settle_trial(claim: _TrialClaim, outcome: Outcome, error_code: str | None) -> None:
    t = m.trial_reminders
    with platform_session() as s:
        if outcome == "retry":
            s.execute(delete(t).where(t.c.id == claim.row_id, t.c.status == "sending"))
            return
        s.execute(
            update(t)
            .where(t.c.id == claim.row_id)
            .values(
                status=outcome,
                error_code=error_code,
                sent_at=now() if outcome == "sent" else None,
            )
        )
        audit_platform(
            s,
            SYSTEM,
            TRIAL_ACTION,
            "subscription",
            claim.subscription_id,
            {
                "reminder": claim.step,
                "trial_ends_on": claim.ends_on.isoformat(),
                "template": claim.message.template_key,
                "outcome": outcome,
            },
            tenant_id=claim.tenant_id,
        )


def send_trial_reminders(*, today: dt.date | None = None) -> dict[str, int]:
    """Remind the billing contacts of trials that end soon (docs/16 §9.2). Counts by outcome."""
    counts = {"sent": 0, "outcome_unknown": 0, "rejected": 0, "retry": 0}
    sender = _email_on()
    if sender is None:
        log.info("platform.billing_email.skipped", action="trial_reminders", outcome="email_off")
        return counts
    today = today or today_ist()
    with platform_session() as s:
        ids: list[uuid.UUID] = list(
            s.execute(
                select(m.subscriptions.c.id)
                .where(m.subscriptions.c.status == "trial")
                .order_by(m.subscriptions.c.id)
            ).scalars()
        )
    for subscription_id in ids:
        try:
            claim = _claim_trial(subscription_id, today)
            if claim is None:
                continue
            outcome, code = _deliver(sender, claim.message)
            _settle_trial(claim, outcome, code)
        except Exception as exc:
            log.warning(
                "platform.billing_email.failed",
                resource_type="subscription",
                resource_id=str(subscription_id),
                error_type=type(exc).__name__,
            )
            continue
        counts[outcome] += 1
        log.info(
            "platform.billing_email.trial_reminder",
            resource_type="subscription",
            resource_id=str(subscription_id),
            action=claim.message.template_key,
            outcome=outcome,
            error_code=code,
        )
    return counts


def send_due(*, today: dt.date | None = None) -> dict[str, dict[str, int]]:
    """Beat task body: invoice reminders, trial-end reminders, then threshold e-mails."""
    return {
        "invoice_reminders": send_invoice_reminders(today=today),
        "trial_reminders": send_trial_reminders(today=today),
        "threshold_emails": send_threshold_emails(),
    }


# --- operator view and pause (FR-PLT-019) ----------------------------------------------------


def _invoice_or_404(s: Session, invoice_id: uuid.UUID, *, for_update: bool = False) -> RowMapping:
    inv = repo.get(s, m.invoices, invoice_id, for_update=for_update)
    if inv is None:
        raise NotFound("Invoice not found")
    return inv


def _history(s: Session, inv: Mapping[Any, Any], today: dt.date) -> InvoiceRemindersOut:
    t, pauses, ops = m.invoice_reminders, m.invoice_reminder_pauses, m.operators
    sent = {
        r["reminder_key"]: r
        for r in s.execute(select(t).where(t.c.invoice_id == inv["id"])).mappings()
    }
    pause = (
        s.execute(
            select(pauses, ops.c.display_name)
            .outerjoin(ops, ops.c.id == pauses.c.paused_by)
            .where(pauses.c.invoice_id == inv["id"])
        )
        .mappings()
        .one_or_none()
    )
    open_invoice = inv["status"] == "issued" and _balance(inv) > 0
    next_due: Step | None = None
    if open_invoice and inv["issue_date"] is not None and inv["due_date"] is not None:
        next_due = due_step(inv["issue_date"], inv["due_date"], today)
    steps: list[InvoiceReminderStepOut] = []
    for step in schedule():
        row = sent.get(step.key)
        day: dt.date | None = None
        if inv["issue_date"] is not None and inv["due_date"] is not None:
            day = step.send_on(inv["issue_date"], inv["due_date"])
        if row is not None:
            status = "outcome_unknown" if row["status"] == "sending" else str(row["status"])
            steps.append(
                InvoiceReminderStepOut(
                    key=step.key,
                    offset_days=step.days,
                    relative_to=step.relative_to,
                    send_on=row["send_on"],
                    status=status,
                    sent_at=row["sent_at"],
                    with_payment_link=bool(row["with_payment_link"]),
                )
            )
            continue
        # Still to come: a day after today (never before issue), or the step the next run sends.
        future = open_invoice and (
            (day is not None and day > today and day >= inv["issue_date"])
            or (next_due is not None and next_due.key == step.key)
        )
        steps.append(
            InvoiceReminderStepOut(
                key=step.key,
                offset_days=step.days,
                relative_to=step.relative_to,
                send_on=day,
                status="scheduled" if future else "not_sent",
            )
        )
    return InvoiceRemindersOut(
        enabled=_email_on() is not None,
        paused=pause is not None,
        paused_at=pause["paused_at"] if pause else None,
        paused_by=pause["paused_by"] if pause else None,
        paused_by_name=pause["display_name"] if pause else None,
        pause_reason=pause["reason"] if pause else None,
        steps=steps,
    )


def reminder_history(invoice_id: uuid.UUID, *, today: dt.date | None = None) -> InvoiceRemindersOut:
    """The invoice's reminder steps with what was sent and whether they are paused."""
    with platform_session() as s:
        return _history(s, _invoice_or_404(s, invoice_id), today or today_ist())


def pause_reminders(actor: Actor, invoice_id: uuid.UUID, reason: str) -> InvoiceRemindersOut:
    """Pause an issued invoice's reminders (409 ``invalid_state`` for a draft, paid or void
    invoice, ``already_paused``). Audited ``invoice.reminders_paused`` (number only)."""
    with platform_session() as s:
        inv = _invoice_or_404(s, invoice_id, for_update=True)
        if inv["status"] != "issued":
            raise Conflict(
                "Only an issued, unpaid invoice has reminders to pause.", code="invalid_state"
            )
        claimed = s.execute(
            pg_insert(m.invoice_reminder_pauses)
            .values(invoice_id=invoice_id, paused_by=actor.operator_id, reason=reason)
            .on_conflict_do_nothing()
            .returning(m.invoice_reminder_pauses.c.invoice_id)
        ).scalar_one_or_none()
        if claimed is None:
            raise Conflict(
                "The reminders of this invoice are already paused.", code="already_paused"
            )
        audit_platform(
            s,
            actor,
            PAUSED_ACTION,
            "invoice",
            invoice_id,
            {"invoice_number": inv["invoice_number"]},
            tenant_id=inv["tenant_id"],
        )
        return _history(s, inv, today_ist())


def resume_reminders(actor: Actor, invoice_id: uuid.UUID) -> InvoiceRemindersOut:
    """Resume paused reminders (409 ``not_paused``). Steps whose day passed more than the
    catch-up window ago stay unsent. Audited ``invoice.reminders_resumed``."""
    p = m.invoice_reminder_pauses
    with platform_session() as s:
        inv = _invoice_or_404(s, invoice_id, for_update=True)
        gone = s.execute(
            delete(p).where(p.c.invoice_id == invoice_id).returning(p.c.invoice_id)
        ).scalar_one_or_none()
        if gone is None:
            raise Conflict("The reminders of this invoice are not paused.", code="not_paused")
        audit_platform(
            s,
            actor,
            RESUMED_ACTION,
            "invoice",
            invoice_id,
            {"invoice_number": inv["invoice_number"]},
            tenant_id=inv["tenant_id"],
        )
        return _history(s, inv, today_ist())
