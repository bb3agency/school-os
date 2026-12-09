"""Synthetic control-plane rows for ``make seed-synthetic`` (FR-SEED-001..FR-SEED-012). NEVER real
data. Local and CI only: :mod:`app.devtools.seed_synthetic` checks ``SOS_ENV`` before importing
this module, and :func:`app.platform.synthetic.ensure_school_billing` checks it again.

Every write goes through the control plane's own functions, so validation and the platform
audit chain apply as for an operator:

- **Operators** (FR-SEED-001): one per role of ``app/platform/roles.yaml``
  (:func:`app.devtools.plan.operator_plan`). The ``platform_owner`` is created through
  ``operators.bootstrap_owner`` when no active owner exists, otherwise invited by the first
  active owner; the others are invited by the synthetic owner (``operators.invite_operator``).
  Each one has a sign-in account with the documented password (:mod:`app.devtools.sign_ins`) and
  is then activated through the first-sign-in path (``platform.auth.load_operator``).
- **Plans** (FR-SEED-002): ``synth-standard`` (flat, monthly, published) and ``synth-growth``
  (per student, left as a draft), created and published by the billing admin
  (``billing.create_plan``, ``billing.set_plan_status``).
- **Schools** (FR-SEED-003..005): each seeded school gets its fleet row, billing account and
  subscription on ``synth-standard`` (:mod:`app.platform.synthetic`). The first school (and
  every other odd one out: index 0, 2, ...) is active since two months ago; the others are on
  trial since ten days ago.
- **Invoices** (FR-SEED-006): for an active school, the first period's invoice is issued on its
  period start and paid in full by bank transfer five days later; the second period's invoice is
  issued on its period start and left unpaid, so it is overdue (``billing.issue_invoice``,
  ``billing.create_manual_draft``, ``billing.record_payment``).
- **Support** (FR-SEED-007): on the first school, one ticket opened in the app by the school's
  office admin (``platform.service.open_ticket_from_tenant`` plus the school-chain audit the
  route records) with an operator reply and a school reply, and one ticket the support agent
  logged from a phone call with an internal note (``support.open_ticket_by_operator``,
  ``support.add_operator_message``).
- **Announcements** (FR-SEED-008): an information banner running now and a maintenance window
  starting in five days, for all schools (``announcements.create``).

Texts are fixed English sentences with no personal data; amounts and dates are deterministic for
the day of the run. Idempotent (FR-SEED-010): operators by e-mail, plans by code, school rows by
school, invoices by period, payments by invoice, tickets by subject, announcements by title.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Final

from app.audit import service as audit
from app.core.config import get_settings
from app.core.db import tenant_session
from app.devtools import sign_ins
from app.devtools.plan import DatasetPlan, OperatorSpec, TenantPlan, operator_plan
from app.identity.principal import Principal
from app.identity.synthetic import SyntheticAccountError
from app.platform import announcements, billing, operators, support, usage
from app.platform import service as control_plane
from app.platform import synthetic as platform_synthetic
from app.platform.auth import load_operator
from app.platform.common import Actor, add_months, now, today_ist
from app.platform.schemas import (
    AnnouncementIn,
    BillingAccountIn,
    InvoiceOut,
    OperatorOut,
    PaymentIn,
    PlanIn,
    PlanOut,
    SchoolTicketMessageIn,
    TicketCreateOperator,
    TicketCreateSchool,
    TicketOut,
)

REQUEST_ID: Final = "seed-synthetic"
PAGE: Final = 200
OWNER_ROLE: Final = "platform_owner"
PUBLISHED_PLAN: Final = "synth-standard"
DRAFT_PLAN: Final = "synth-growth"
DEMO_PLAN: Final = "shared"  # the plan of the public pricing page
ACTIVE_SINCE_MONTHS: Final = 2
TRIAL_SINCE_DAYS: Final = 10
PAID_AFTER_DAYS: Final = 5

PLANS: Final[tuple[PlanIn, ...]] = (
    PlanIn(
        code=PUBLISHED_PLAN,
        name="Synthetic Standard",
        tier="shared",
        billing_period="monthly",
        pricing_model="flat",
        base_price_inr=Decimal("4000.00"),
        gst_rate="18",
        trial_days=30,
        description="Synthetic plan for local demos. Not a real price.",
    ),
    PlanIn(
        code=DRAFT_PLAN,
        name="Synthetic Growth (draft)",
        tier="shared",
        billing_period="monthly",
        pricing_model="per_student",
        base_price_inr=Decimal("2000.00"),
        per_student_price_inr=Decimal("20.00"),
        included_students=100,
        gst_rate="18",
        trial_days=30,
        description="Synthetic draft plan for local demos. Not a real price.",
    ),
)

SCHOOL_TICKET = TicketCreateSchool(
    category="import",
    priority="p3",
    subject="Synthetic: which columns does the student import template need?",
    body="We are preparing our first spreadsheet import. Which columns are required?",
)
OPERATOR_REPLY: Final = (
    "Thank you. Admission number, name, date of birth, class and section are required; the "
    "template on the import screen lists the optional columns."
)
SCHOOL_REPLY: Final = "Thank you, the import worked."
PHONE_TICKET = TicketCreateOperator(
    tenant_id=uuid.UUID(int=0),  # replaced per school
    channel="phone",
    category="billing",
    priority="p2",
    subject="Synthetic: question about the first invoice",
    body="The school called about the due date of its second invoice.",
)
INTERNAL_NOTE: Final = "Synthetic internal note: explained the payment terms; follow up next week."

ANNOUNCEMENTS: Final = (
    ("info", "Synthetic: new help articles", "Synthetic banner: new help articles are online.", 1),
    (
        "maintenance",
        "Synthetic: planned maintenance",
        "Synthetic banner: the service will be read-only for 30 minutes on Sunday night.",
        5,
    ),
)


class ControlPlaneSeedError(RuntimeError):
    """The control plane could not be seeded (message never contains personal data)."""


@dataclass
class ControlPlaneSummary:
    created: Counter[str] = field(default_factory=Counter)
    counts: dict[str, int] = field(default_factory=dict)
    operator_ids: dict[str, uuid.UUID] = field(default_factory=dict)
    subscription_ids: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        return {
            "counts": dict(sorted(self.counts.items())),
            "created": {k: v for k, v in sorted(self.created.items()) if v},
        }


# --- operators -----------------------------------------------------------------------------------


def _all_operators() -> list[OperatorOut]:
    out: list[OperatorOut] = []
    cursor: str | None = None
    while True:
        page, cursor = operators.list_operators(limit=PAGE, cursor=cursor)
        out.extend(page)
        if cursor is None:
            return out


def _by_email() -> dict[str, OperatorOut]:
    """Operators by e-mail (made-up operators have their own ``.invalid`` addresses)."""
    return {o.email.lower(): o for o in _all_operators()}


def _activate(subject: str) -> None:
    """First sign-in (MFA) activates an invited operator (``platform.auth.load_operator``)."""
    at = dt.datetime.now(dt.UTC)
    load_operator(
        Principal(
            subject=subject,
            issuer=get_settings().operator_issuer,
            kind="operator",
            auth_time=at,
            mfa=True,
            session_id=None,
            expires_at=at + dt.timedelta(minutes=10),
        ),
        REQUEST_ID,
    )


def _ensure_operators(specs: Iterable[OperatorSpec], summary: ControlPlaneSummary) -> None:
    specs = list(specs)
    try:
        subjects = sign_ins.prepare_operators(specs)
    except SyntheticAccountError as exc:
        raise ControlPlaneSeedError(str(exc)) from exc
    known = _by_email()
    owner_spec = next(s for s in specs if s.role == OWNER_ROLE)
    owner = known.get(owner_spec.email)
    if owner is None:
        active_owners = [
            o for o in known.values() if o.status == "active" and OWNER_ROLE in o.roles
        ]
        if not active_owners:
            operators.bootstrap_owner(
                subject=subjects[owner_spec.email],
                email=owner_spec.email,
                display_name=owner_spec.display_name,
            )
        else:
            _add(
                Actor(active_owners[0].id, REQUEST_ID),
                owner_spec,
                subjects[owner_spec.email],
            )
        summary.created["operators"] += 1
    owner = _by_email()[owner_spec.email]
    if owner.status == "invited":
        _activate(subjects[owner_spec.email])
    actor = Actor(owner.id, REQUEST_ID)
    for spec in specs:
        if spec.role == OWNER_ROLE:
            continue
        row = known.get(spec.email)
        if row is None:
            row = _add(actor, spec, subjects[spec.email])
            summary.created["operators"] += 1
        if row.status == "invited":
            _activate(subjects[spec.email])
    by_email = _by_email()
    for spec in specs:
        row = by_email[spec.email]
        if row.status != "active":
            raise ControlPlaneSeedError(f"the synthetic {spec.role} operator is {row.status}")
        summary.operator_ids[spec.role] = row.id


def _add(actor: Actor, spec: OperatorSpec, subject: str) -> OperatorOut:
    return operators.add_operator(
        actor,
        subject=subject,
        email=spec.email,
        display_name=spec.display_name,
        roles=[spec.role],
    )


def _actor(summary: ControlPlaneSummary, role: str) -> Actor:
    return Actor(summary.operator_ids[role], REQUEST_ID)


# --- plans ---------------------------------------------------------------------------------------


def _ensure_plans(summary: ControlPlaneSummary) -> PlanOut:
    actor = _actor(summary, "billing_admin")
    plans = billing.list_plans()
    for data in PLANS:
        versions = [p for p in plans if p.code == data.code]
        if not versions:
            versions = [billing.create_plan(actor, data)]
            summary.created["plans"] += 1
        if data.code == PUBLISHED_PLAN and not any(p.status == "published" for p in versions):
            draft = next(p for p in versions if p.status == "draft")
            billing.set_plan_status(actor, draft.id, "published")
            summary.created["plans_published"] += 1
    return next(p for p in billing.list_plans("published") if p.code == PUBLISHED_PLAN)


# --- schools: fleet row, account, subscription, invoices ----------------------------------------


def _account(school: TenantPlan) -> BillingAccountIn:
    return BillingAccountIn(
        legal_name=school.name,
        billing_email=f"billing@{school.code}.example.invalid",
        address_line1="1 Synthetic Road",
        city="Vijayawada",
        district="NTR",
        postal_code="520001",
        state_code="37",
    )


def _is_active_school(school: TenantPlan) -> bool:
    return school.index % 2 == 0


def _live_invoices(tenant_id: uuid.UUID) -> list[InvoiceOut]:
    items, _ = billing.list_invoices(tenant_id=tenant_id, limit=PAGE)
    return sorted((i for i in items if i.status != "void"), key=lambda i: i.period_start)


def _ensure_invoices(
    school: TenantPlan, subscription_id: uuid.UUID, summary: ControlPlaneSummary
) -> None:
    """First period issued and paid, second issued and overdue (FR-SEED-006)."""
    actor = _actor(summary, "billing_admin")
    today = today_ist()
    invoices = _live_invoices(school.tenant_id)
    if not invoices:
        sub = billing.get_subscription(subscription_id)
        billing.create_manual_draft(actor, subscription_id, sub.current_period_start)
        summary.created["invoices"] += 1
        invoices = _live_invoices(school.tenant_id)
    first = invoices[0]
    second = next((i for i in invoices if i.period_start == first.period_end), None)
    if second is None and first.period_end <= today:
        billing.create_manual_draft(actor, subscription_id, first.period_end)
        summary.created["invoices"] += 1
        second = next(
            i for i in _live_invoices(school.tenant_id) if i.period_start == first.period_end
        )
    if first.status == "draft":
        first = billing.issue_invoice(actor, first.id, today=min(first.period_start, today))
        summary.created["invoices_issued"] += 1
    if first.status == "issued" and first.amount_paid_inr == 0:
        received = min(first.period_start + dt.timedelta(days=PAID_AFTER_DAYS), today)
        billing.record_payment(
            actor,
            first.id,
            PaymentIn(
                method="bank_transfer",
                amount_inr=first.total_inr,
                received_on=received,
                reference=f"SYNTH-{school.code.upper()}-1",
                notes="Synthetic payment.",
            ),
            today=received,
        )
        summary.created["payments"] += 1
    if second is not None and second.status == "draft":
        billing.issue_invoice(actor, second.id, today=min(second.period_start, today))
        summary.created["invoices_issued"] += 1


def _ensure_school(
    school: TenantPlan,
    plan_id: uuid.UUID,
    summary: ControlPlaneSummary,
    *,
    started_on: dt.date | None = None,
) -> None:
    today = today_ist()
    active = started_on is not None or _is_active_school(school)
    started_on = started_on or (
        add_months(today, -ACTIVE_SINCE_MONTHS)
        if active
        else today - dt.timedelta(days=TRIAL_SINCE_DAYS)
    )
    result = platform_synthetic.ensure_school_billing(
        _actor(summary, "billing_admin"),
        tenant_id=school.tenant_id,
        code=school.code,
        school_name=school.name,
        boards=school.boards,
        plan_id=plan_id,
        account=_account(school),
        start_as="active" if active else "trial",
        started_on=started_on,
    )
    summary.created.update(f"school_{name}s" for name in result.created)
    # Yesterday's counts, as the nightly job takes them: the school's Plan and billing page said
    # "Students 0" for a demo school of 400 until the next night (FR-QA5-086).
    usage.collect_tenant(school.tenant_id, today - dt.timedelta(days=1))
    summary.subscription_ids[school.tenant_id] = result.subscription_id
    if billing.get_subscription(result.subscription_id).status != "trial":
        _ensure_invoices(school, result.subscription_id, summary)


# --- support tickets ----------------------------------------------------------------------------


def _tickets(tenant_id: uuid.UUID) -> dict[str, TicketOut]:
    items, _ = support.list_tickets(tenant_id=tenant_id, limit=PAGE)
    return {t.subject: t for t in items}


def _ensure_tickets(
    school: TenantPlan, office_admin_id: uuid.UUID, summary: ControlPlaneSummary
) -> None:
    agent = _actor(summary, "support_agent")
    tickets = _tickets(school.tenant_id)
    ticket = tickets.get(SCHOOL_TICKET.subject)
    if ticket is None:
        # As POST /api/v1/support/tickets: control-plane row plus the school-chain event.
        ticket = control_plane.open_ticket_from_tenant(
            school.tenant_id, office_admin_id, SCHOOL_TICKET
        )
        with tenant_session(school.tenant_id, office_admin_id) as session:
            audit.record(
                session,
                action="support.ticket_opened",
                resource_type="support_ticket",
                resource_id=ticket.id,
                summary={"category": SCHOOL_TICKET.category, "priority": SCHOOL_TICKET.priority},
                request_id=REQUEST_ID,
            )
        summary.created["tickets"] += 1
    messages = support.get_ticket(ticket.id).messages
    if not any(m.author_type == "operator" and not m.internal_note for m in messages):
        support.add_operator_message(agent, ticket.id, OPERATOR_REPLY, internal_note=False)
        summary.created["ticket_messages"] += 1
    if sum(1 for m in messages if m.author_type == "school_user") < 2:
        control_plane.reply_from_tenant(
            school.tenant_id,
            office_admin_id,
            ticket.id,
            SchoolTicketMessageIn(body=SCHOOL_REPLY),
            manager=False,
        )
        with tenant_session(school.tenant_id, office_admin_id) as session:
            audit.record(
                session,
                action="support.ticket_updated",
                resource_type="support_ticket",
                resource_id=ticket.id,
                summary={"message": "school_reply"},
                request_id=REQUEST_ID,
            )
        summary.created["ticket_messages"] += 1
    phone = tickets.get(PHONE_TICKET.subject)
    if phone is None:
        phone = support.open_ticket_by_operator(
            agent, PHONE_TICKET.model_copy(update={"tenant_id": school.tenant_id})
        )
        summary.created["tickets"] += 1
    if not any(m.internal_note for m in support.get_ticket(phone.id).messages):
        support.add_operator_message(agent, phone.id, INTERNAL_NOTE, internal_note=True)
        summary.created["ticket_messages"] += 1


# --- announcements ------------------------------------------------------------------------------


def _ensure_announcements(summary: ControlPlaneSummary) -> None:
    actor = _actor(summary, "support_agent")
    items, _ = announcements.list_announcements(limit=PAGE)
    titles = {a.title_en for a in items}
    at = now().replace(microsecond=0)
    for severity, title, body, starts_in_days in ANNOUNCEMENTS:
        if title in titles:
            continue
        starts = (
            at - dt.timedelta(days=1)
            if starts_in_days <= 1
            else at + dt.timedelta(days=starts_in_days)
        )
        announcements.create(
            actor,
            AnnouncementIn(
                title_en=title,
                body_en=body,
                severity=severity,
                audience="all",
                starts_at=starts,
                ends_at=starts + dt.timedelta(days=30),
                status="scheduled",
            ),
        )
        summary.created["announcements"] += 1


# --- counts --------------------------------------------------------------------------------------


def counts(plan: DatasetPlan, specs: Iterable[OperatorSpec]) -> dict[str, int]:
    """What the seeded control plane holds for this plan (ids, statuses and counts only)."""
    emails = {s.email for s in specs}
    ops = [o for o in _all_operators() if o.email.lower() in emails]
    plans = [p for p in billing.list_plans() if p.code in {d.code for d in PLANS}]
    out: Counter[str] = Counter()
    out["operators"] = len(ops)
    out["operators_active"] = sum(1 for o in ops if o.status == "active")
    out["plans"] = len(plans)
    out["plans_published"] = sum(1 for p in plans if p.status == "published")
    today = today_ist()
    for school in plan.tenants:
        sub = next((s for s in _subscriptions() if s.tenant_id == school.tenant_id), None)
        if sub is not None:
            out[f"subscriptions_{sub.status}"] += 1
        for inv in _live_invoices(school.tenant_id):
            if inv.status == "issued" and inv.due_date is not None and inv.due_date < today:
                out["invoices_overdue"] += 1
            out[f"invoices_{inv.status}"] += 1
            out["payments"] += sum(
                1 for p in billing.list_payments(inv.id) if p.status == "recorded"
            )
        for ticket in _tickets(school.tenant_id).values():
            if ticket.subject.startswith("Synthetic:"):
                out["tickets"] += 1
                out["ticket_messages"] += len(support.get_ticket(ticket.id).messages)
    items, _ = announcements.list_announcements(limit=PAGE)
    titles = {t for _, t, _, _ in ANNOUNCEMENTS}
    out["announcements"] = sum(1 for a in items if a.title_en in titles)
    return dict(out)


def _subscriptions() -> list[Any]:
    out: list[Any] = []
    cursor: str | None = None
    while True:
        page, cursor = billing.list_subscriptions(limit=PAGE, cursor=cursor)
        out.extend(s for s in page if s.status != "cancelled")
        if cursor is None:
            return out


# --- entry point ---------------------------------------------------------------------------------


def seed_demo_school(school: TenantPlan) -> Counter[str]:
    """The demo school as the operators see it (FR-QA5-078; idempotent): the operators, its fleet
    row, and a subscription to the published shared plan since a month ago, with the first month
    paid and this month's invoice issued and not yet due."""
    summary = ControlPlaneSummary()
    _ensure_operators(operator_plan(), summary)
    fallback = _ensure_plans(summary)
    plan = next((p for p in billing.list_plans("published") if p.code == DEMO_PLAN), fallback)
    _ensure_school(school, plan.id, summary, started_on=add_months(today_ist(), -1))
    return summary.created


def seed_control_plane(
    plan: DatasetPlan, *, office_admins: dict[uuid.UUID, uuid.UUID]
) -> ControlPlaneSummary:
    """Seed operators, plans, the schools' billing, tickets and announcements (idempotent).

    ``office_admins`` maps each school id to its first office admin's user id (the member who
    opens the in-app ticket)."""
    summary = ControlPlaneSummary()
    specs = operator_plan(seed=plan.seed, dataset_version=plan.dataset_version)
    _ensure_operators(specs, summary)
    published = _ensure_plans(summary)
    for school in plan.tenants:
        _ensure_school(school, published.id, summary)
    first = plan.tenants[0]
    _ensure_tickets(first, office_admins[first.tenant_id], summary)
    _ensure_announcements(summary)
    summary.counts = counts(plan, specs)
    return summary
