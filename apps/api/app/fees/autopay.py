"""UPI Autopay: recurring e-mandates for monthly fee instalments on the school's own payment
provider account (ADR-0064; lead decision D89; FR-FEE-180..199). Internal to ``app.fees``: other
modules use ``app.fees.service``.

- **The school is the merchant (ADR-0042 decision 2).** The mandate and every debit live in the
  school's own Razorpay account (the existing connection, its credentials and its webhook);
  SchoolOS never receives, holds or routes money. A debit is posted to the ledger as an ordinary
  online receipt (mode ``razorpay``, the same gap-free series) with ``mode_details.via
  upi_autopay``; the parent's receipt page says "Paid by UPI Autopay".
- **Switches (FR-FEE-180, FR-FEE-181).** The school switch (``fin.autopay_settings``, off by
  default) and, per fee plan with monthly instalments, the plan switch (``fin.autopay_plans``).
  ``fee.manage``; read with ``fee.collect``, ``fee.manage`` or ``finance.read``.
- **Starting a mandate (FR-FEE-182..184; ADR-0064 amends ADR-0046).** The office makes a
  ``parent_autopay`` link for one guardian of the child (``fee.collect``; shown once); on that
  page the guardian starts the mandate on the provider's hosted page (a parent write behind the
  school switch). The mandate's maximum per debit is the RBI limit without additional
  authentication (``autopay.yaml``, Rs 15,000). At most one live mandate per fee account.
- **Status (FR-FEE-185).** The provider's ``token.*`` webhooks (and a daily re-check) move the
  mandate: ``created`` -> ``active`` / ``rejected`` / ``expired``; ``active`` <-> ``paused``;
  any live state -> ``cancelled``. The status is always re-fetched from the provider; the
  webhook's own figures are never trusted (FR-PAY-008 applied to mandates).
- **Debits (FR-FEE-186..190).** Daily, for each active mandate of an enabled plan, each
  instalment falling due within ``notify_days_before_due`` days (and not before the mandate was
  active) gets one debit request for exactly what that instalment still owes on its collectable
  fee heads (never more; never the late fee, lead default; capped at the mandate maximum and the
  limit). The request triggers the payer's pre-debit notification; the provider debits no
  sooner than ``min_notice_hours`` (24) later. A failed debit leaves the instalment due and is
  tried again after ``retry_after_days``, at most ``max_attempts`` times; then the office
  collects it. A debit that comes in after the dues were paid some other way is never receipted:
  a reconciliation exception asks a person to refund it (FR-PAY-009).
- **Stopping (FR-FEE-191, FR-FEE-192).** The parent may cancel at any time (in the UPI app, or on
  the Autopay page while its link works); the office may pause (SchoolOS stops requesting
  debits), resume or cancel (at the provider) with a reason (``fee.manage``). A cancelled mandate
  stops everything; a disconnected payment account cancels every live mandate on the next run.
- **Privacy (FR-FEE-195; ADR-0064 decision 4).** Only statuses and the provider's ids are kept;
  no UPI ID (VPA), bank, phone or email is read out of a provider response or stored. Logs and
  audit carry ids, codes, counts and amounts only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise
from typing import Any, Final

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.authz.http import decode_cursor, encode_cursor
from app.core.db import tenant_session
from app.core.errors import Conflict, DomainError, NotFound, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_logger
from app.fees import _common as c
from app.fees import autopay_repository as arepo
from app.fees import ledger, links, online, receipts
from app.fees import online_repository as orepo
from app.fees import repository as repo
from app.fees.autopay_config import AutopayConfig, load_autopay_config
from app.fees.autopay_models import AutopayDebit, AutopayMandate
from app.fees.autopay_schemas import (
    AutopayAccountOut,
    AutopayCancelIn,
    AutopayDebitOut,
    AutopayInviteIn,
    AutopayInviteOut,
    AutopayMandateDetailOut,
    AutopayMandateOut,
    AutopayMandatePage,
    AutopayNextDebit,
    AutopayPlanIn,
    AutopayPlanOut,
    AutopaySettingsIn,
    AutopaySettingsOut,
)
from app.fees.models import FeePlan, StudentFeeAccount
from app.fees.money import IST, ZERO, total
from app.fees.online_models import PaymentConnection
from app.fees.payments_runtime import settings as payments_settings
from app.fees.providers import ProviderError
from app.fees.providers.autopay import (
    Debit,
    DebitRequest,
    Mandate,
    MandateProvider,
    MandateRequest,
    get_mandate_provider,
)
from app.public import service as public
from app.students import service as students
from app.students.schemas import SearchFilters, StudentSummary
from app.tenancy import service as tenancy

log = get_logger(__name__)

READERS: Final = (c.COLLECT, c.MANAGE, c.READ)
RESOURCE: Final = "fee_autopay_mandate"
LINK_KIND: Final = "parent_autopay"
VIA: Final = "upi_autopay"
REFERENCE_PREFIX: Final = "ap_"
COLLECTOR_NAME: Final = "UPI Autopay (Razorpay)"


def cfg() -> AutopayConfig:
    return load_autopay_config()


# --- errors ---------------------------------------------------------------------------------------


class AutopayOff(Conflict):
    code = "autopay_off"

    def __init__(self) -> None:
        super().__init__(
            "UPI Autopay is off for this school or this fee plan. Turn it on in Settings > Fees."
        )


class MandateExists(Conflict):
    code = "autopay_mandate_exists"

    def __init__(self) -> None:
        super().__init__(
            "This fee account already has an Autopay mandate. Stop it first to start a new one."
        )


class NotMonthly(Conflict):
    code = "autopay_plan_not_monthly"

    def __init__(self) -> None:
        super().__init__(
            "Autopay needs a fee plan with monthly instalments (at least two, about a month "
            "apart). Change the plan's due dates first."
        )


class PlanNotActive(Conflict):
    code = "autopay_plan_not_active"

    def __init__(self) -> None:
        super().__init__("Only an active fee plan can use Autopay. Activate the plan first.")


class MandateNotLive(Conflict):
    code = "autopay_mandate_not_live"

    def __init__(self) -> None:
        super().__init__("This mandate is already cancelled, rejected or expired.")


class PausedByPayer(Conflict):
    code = "autopay_paused_by_payer"

    def __init__(self) -> None:
        super().__init__(
            "The parent paused this mandate in their UPI app. Only the parent can resume it there."
        )


class GuardianNotLinked(ValidationFailed):
    def __init__(self) -> None:
        super().__init__([c.error("guardian_id", "not_linked", "errors.fees.guardian_not_linked")])


class PublicLinkUnavailable(Conflict):
    code = "public_link_unavailable"

    def __init__(self) -> None:
        super().__init__("Parent links are not set up for this school yet. Contact support.")


class MandateNotFound(NotFound):
    def __init__(self) -> None:
        super().__init__("Autopay mandate not found")


@contextmanager
def _db_errors() -> Iterator[None]:
    try:
        yield
    except DBAPIError as exc:
        mapped = arepo.translate_db_error(exc)
        if mapped is None:
            raise
        raise mapped from exc


def _provider() -> MandateProvider:
    return get_mandate_provider()


def _audit(
    session: Session,
    action: str,
    resource_id: uuid.UUID | None,
    summary: dict[str, Any],
    *,
    system: bool = False,
) -> None:
    c.record(
        session,
        action=action,
        resource_type=RESOURCE,
        resource_id=resource_id,
        summary=summary,
        system=system,
    )


def _provider_call[T](call: Callable[..., T], *args: Any) -> T:
    """A provider call from the worker: transient failures retry the event or run later."""
    try:
        return call(*args)
    except ProviderError as exc:
        raise online.RetryLater(exc.code) from None


def _connection(session: Session) -> PaymentConnection | None:
    conn = orepo.live_connection(session)
    return conn if conn is not None and conn.status == "active" else None


# --- switches -------------------------------------------------------------------------------------


def school_enabled(session: Session) -> bool:
    row = arepo.get_settings(session)
    return bool(row is not None and row.enabled)


def _instalment_rows(session: Session, plan_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[Any]]:
    out: dict[uuid.UUID, list[Any]] = {p: [] for p in plan_ids}
    for row in repo.plan_instalments(session, list(plan_ids)):
        out.setdefault(row.plan_id, []).append(row)
    for rows in out.values():
        rows.sort(key=lambda r: (r.due_on, r.instalment_no))
    return out


def is_monthly(due_dates: Sequence[dt.date]) -> bool:
    """FR-FEE-181: at least ``min_instalments`` due dates, consecutive ones between
    ``monthly_gap_days_min`` and ``monthly_gap_days_max`` days apart."""
    rules = cfg().plans
    dates = sorted(due_dates)
    if len(dates) < rules.min_instalments:
        return False
    return all(
        rules.monthly_gap_days_min <= (b - a).days <= rules.monthly_gap_days_max
        for a, b in pairwise(dates)
    )


def _largest(rows: Sequence[Any], heads: dict[uuid.UUID, Any]) -> Decimal:
    best = ZERO
    for row in rows:
        amount = total(
            Decimal(str(v))
            for k, v in (row.amounts or {}).items()
            if (h := heads.get(uuid.UUID(str(k)))) is not None and h.gst_exempt
        )
        best = max(best, amount)
    return best


def _plan_outs(session: Session) -> list[AutopayPlanOut]:
    plans = [p for p in repo.list_plans(session) if p.status == "active"]
    enabled = arepo.enabled_plans(session)
    rows = _instalment_rows(session, [p.id for p in plans])
    heads = repo.heads_by_id(session)
    return [
        AutopayPlanOut(
            plan_id=p.id,
            name=p.name,
            academic_year_id=p.academic_year_id,
            class_id=p.class_id,
            instalments=len(rows.get(p.id, [])),
            monthly=is_monthly([r.due_on for r in rows.get(p.id, [])]),
            enabled=p.id in enabled,
            largest_instalment=_largest(rows.get(p.id, []), heads),
        )
        for p in plans
    ]


def get_settings(session: Session, ctx: UserContext) -> AutopaySettingsOut:
    """FR-FEE-180/181 (``fee.collect``, ``fee.manage`` or ``finance.read``)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)
    row = arepo.get_settings(session)
    rules = cfg()
    return AutopaySettingsOut(
        enabled=bool(row and row.enabled),
        payments_connected=_connection(session) is not None,
        limit=rules.limit,
        min_notice_hours=rules.rbi.min_notice_hours,
        notify_days_before_due=rules.debits.notify_days_before_due,
        max_attempts=rules.debits.max_attempts,
        plans=_plan_outs(session),
        version=row.version if row else 0,
    )


def put_settings(
    session: Session, ctx: UserContext, data: AutopaySettingsIn, *, expected_version: int | None
) -> AutopaySettingsOut:
    """The school switch (``fee.manage``; ``If-Match`` once saved). Turning it on needs a live
    payment connection (409 ``payments_not_connected``). Turning it off stops new links and new
    debit requests; mandates stay (the office may cancel them). Audit
    ``fee.autopay.settings_updated``."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    if data.enabled and _connection(session) is None:
        raise online.PaymentsNotConnected()
    row = arepo.get_settings(session, lock=True)
    with _db_errors(), c.db_errors():
        if row is None:
            row = arepo.insert_settings(
                session,
                id=new_id(),
                tenant_id=ctx.tenant_id,
                enabled=data.enabled,
                updated_by=ctx.membership_id,
            )
            changed = data.enabled
        else:
            c.check_version(row, expected_version)
            changed = row.enabled != data.enabled
            if changed:
                row = arepo.update_settings(
                    session, row.id, {"enabled": data.enabled, "updated_by": ctx.membership_id}
                )
    if changed:
        _audit(
            session,
            "fee.autopay.settings_updated",
            row.id,
            {"enabled": data.enabled},
        )
    return get_settings(session, ctx)


def set_plan(
    session: Session, ctx: UserContext, plan_id: uuid.UUID, data: AutopayPlanIn
) -> AutopayPlanOut:
    """Autopay on or off for one active fee plan with monthly instalments (``fee.manage``;
    FR-FEE-181). 404 unknown plan; 409 ``autopay_plan_not_active``, ``autopay_plan_not_monthly``.
    Off: no new debit requests for its accounts (requested ones run). Audit
    ``fee.autopay.plan_enabled`` / ``fee.autopay.plan_disabled``."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    plan = repo.get_plan(session, plan_id, lock=True)
    if plan is None:
        raise NotFound("Fee plan not found")
    enabled = arepo.enabled_plans(session)
    if data.enabled and plan.id not in enabled:
        if plan.status != "active":
            raise PlanNotActive()
        rows = _instalment_rows(session, [plan.id])[plan.id]
        if not is_monthly([r.due_on for r in rows]):
            raise NotMonthly()
        with _db_errors(), c.db_errors():
            arepo.insert_plan(
                session,
                id=new_id(),
                tenant_id=ctx.tenant_id,
                plan_id=plan.id,
                enabled_by=ctx.membership_id,
            )
        _audit(session, "fee.autopay.plan_enabled", plan.id, {"plan_id": plan.id})
    elif not data.enabled and plan.id in enabled:
        arepo.delete_plan(session, plan.id)
        _audit(session, "fee.autopay.plan_disabled", plan.id, {"plan_id": plan.id})
    found = next(p for p in _plan_outs_for(session, plan) if p.plan_id == plan.id)
    return found


def _plan_outs_for(session: Session, plan: FeePlan) -> list[AutopayPlanOut]:
    rows = _instalment_rows(session, [plan.id])
    heads = repo.heads_by_id(session)
    return [
        AutopayPlanOut(
            plan_id=plan.id,
            name=plan.name,
            academic_year_id=plan.academic_year_id,
            class_id=plan.class_id,
            instalments=len(rows[plan.id]),
            monthly=is_monthly([r.due_on for r in rows[plan.id]]),
            enabled=plan.id in arepo.enabled_plans(session),
            largest_instalment=_largest(rows[plan.id], heads),
        )
    ]


def _plan_enabled(session: Session, plan_id: uuid.UUID) -> bool:
    """The account's plan, or an earlier version of it, has Autopay on (plan versions keep
    their accounts' mandates working)."""
    enabled = arepo.enabled_plans(session)
    seen: set[uuid.UUID] = set()
    current: uuid.UUID | None = plan_id
    while current is not None and current not in seen:
        if current in enabled:
            return True
        seen.add(current)
        plan = repo.get_plan(session, current)
        current = plan.previous_plan_id if plan is not None else None
    return False


def available(session: Session, account: StudentFeeAccount) -> bool:
    """Fees on, the school switch on, the account open and its plan enabled, payments
    connected (FR-FEE-182)."""
    return (
        c.fees_on(session, account.tenant_id)
        and school_enabled(session)
        and account.status == "open"
        and _plan_enabled(session, account.plan_id)
        and _connection(session) is not None
    )


# --- amounts (FR-FEE-186, FR-FEE-189) -------------------------------------------------------------


def instalment_parts(
    dues: ledger.Dues, instalment_no: int
) -> list[tuple[int, uuid.UUID | None, Decimal]]:
    """What the instalment still owes per collectable fee head, oldest line first. The late-fee
    line (``head_id`` None) is never part of an Autopay debit (lead default, FR-FEE-189)."""
    return [
        (b.instalment_no, b.head_id, o.due)
        for b, o in dues.lines
        if b.instalment_no == instalment_no
        and b.head_id is not None
        and o.collectable
        and o.due > 0
    ]


def debit_amount(dues: ledger.Dues, instalment_no: int, mandate_max: Decimal) -> Decimal:
    """Exactly what the instalment owes (without late fees), capped at the mandate maximum and
    the RBI limit."""
    owed = total(p for _, _, p in instalment_parts(dues, instalment_no))
    return min(owed, mandate_max, cfg().limit)


def _allocate(
    parts: Sequence[tuple[int, uuid.UUID | None, Decimal]], amount: Decimal
) -> list[tuple[int, uuid.UUID | None, Decimal]] | None:
    """``amount`` over ``parts`` in order (a capped debit pays the first heads first); ``None``
    when the parts cannot take it all."""
    if total(p for _, _, p in parts) < amount:
        return None
    left = amount
    out: list[tuple[int, uuid.UUID | None, Decimal]] = []
    for no, head, room in parts:
        if left <= 0:
            break
        take = min(room, left)
        out.append((no, head, take))
        left -= take
    return out


def _due_dates(dues: ledger.Dues) -> dict[int, dt.date]:
    out: dict[int, dt.date] = {}
    for _, line in dues.lines:
        if line.due_on is not None:
            out.setdefault(line.instalment_no, line.due_on)
    return out


def _labels(dues: ledger.Dues) -> dict[int, str]:
    out: dict[int, str] = {}
    for _, line in dues.lines:
        out.setdefault(line.instalment_no, line.label)
    return out


# --- views ----------------------------------------------------------------------------------------


def _debit_out(row: AutopayDebit, numbers: dict[uuid.UUID, str]) -> AutopayDebitOut:
    return AutopayDebitOut(
        id=row.id,
        instalment_no=row.instalment_no,
        due_on=row.due_on,
        attempt_no=row.attempt_no,
        amount=row.amount,
        status=row.status,
        notified_at=row.notified_at,
        debit_after=row.debit_after,
        outcome_at=row.outcome_at,
        failure_code=row.failure_code,
        receipt_id=row.receipt_id,
        receipt_number=numbers.get(row.receipt_id) if row.receipt_id else None,
        next_attempt_on=row.next_attempt_on,
    )


def _left_on(session: Session, student_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, dt.date]:
    """The students who are no longer at the school -> the day they left. SchoolOS takes nothing
    from a family for an instalment that falls due after that day (FR-DDA-249); what fell due
    before it is still owed and collected."""
    statuses = students.record_statuses(session, student_ids)
    gone = [s for s in student_ids if statuses.get(s) not in students.LIVE_STATUSES]
    return students.leaving_dates(session, gone) if gone else {}


def _collectable_dates(dues: ledger.Dues, left_on: dt.date | None) -> dict[int, dt.date]:
    """:func:`_due_dates` less the instalments that fall due after the child left."""
    return {no: due for no, due in _due_dates(dues).items() if left_on is None or due <= left_on}


def _next_debit(
    mandate: AutopayMandate,
    debits: Sequence[AutopayDebit],
    dues: ledger.Dues | None,
    today: dt.date,
    left_on: dt.date | None,
) -> AutopayNextDebit | None:
    open_rows = [d for d in debits if d.status == "notified"]
    if open_rows:
        d = min(open_rows, key=lambda r: r.due_on)
        return AutopayNextDebit(
            instalment_no=d.instalment_no,
            due_on=d.due_on,
            amount=d.amount,
            status="notified",
            on=max(d.due_on, d.debit_after.astimezone(IST).date()),
        )
    if mandate.status != "active" or dues is None:
        return None
    rules = cfg().debits
    retries = [
        d
        for d in debits
        if d.status == "failed"
        and d.next_attempt_on is not None
        and d.attempt_no < rules.max_attempts
        and (left_on is None or d.due_on <= left_on)
    ]
    if retries:
        d = min(retries, key=lambda r: r.next_attempt_on or today)
        amount = debit_amount(dues, d.instalment_no, mandate.max_amount)
        if amount >= rules.min_amount:
            return AutopayNextDebit(
                instalment_no=d.instalment_no,
                due_on=d.due_on,
                amount=amount,
                status="retry",
                on=d.next_attempt_on or today,
            )
    done = {d.instalment_no for d in debits}
    start = (mandate.activated_at or mandate.created_at).astimezone(IST).date()
    dates = _collectable_dates(dues, left_on)
    for no, due_on in sorted(dates.items(), key=lambda kv: (kv[1], kv[0])):
        if no in done or due_on < max(today, start):
            continue
        amount = debit_amount(dues, no, mandate.max_amount)
        if amount < rules.min_amount:
            continue
        return AutopayNextDebit(
            instalment_no=no,
            due_on=due_on,
            amount=amount,
            status="planned",
            on=max(today, due_on - dt.timedelta(days=rules.notify_days_before_due)),
        )
    return None


def _mandate_outs(
    session: Session, ctx: UserContext | None, mandates: Sequence[AutopayMandate]
) -> list[AutopayMandateOut]:
    if not mandates:
        return []
    accounts = arepo.accounts_by_id(session, {m.account_id for m in mandates})
    debits = arepo.debits_of_mandates(session, [m.id for m in mandates])
    today = c.today(session)
    dues = ledger.dues_of(session, list(accounts.values()), today)
    left = _left_on(session, {a.student_id for a in accounts.values()})
    summaries: dict[uuid.UUID, StudentSummary] = (
        students.summaries(session, ctx, {a.student_id for a in accounts.values()})
        if ctx is not None
        else {}
    )
    out: list[AutopayMandateOut] = []
    for m in mandates:
        account = accounts[m.account_id]
        s = summaries.get(account.student_id)
        rows = debits.get(m.id, [])
        failed = [d for d in rows if d.status == "failed"]
        out.append(
            AutopayMandateOut(
                id=m.id,
                account_id=m.account_id,
                student_id=account.student_id,
                student_name=s.display_name if s else None,
                class_section=s.class_section if s else None,
                admission_no=s.admission_no if s else None,
                mandate_code=m.mandate_code,
                status=m.status,
                max_amount=m.max_amount,
                pause_source=m.pause_source,
                cancel_source=m.cancel_source,
                cancel_reason=m.cancel_reason,
                failure_code=m.failure_code,
                created_at=m.created_at,
                activated_at=m.activated_at,
                paused_at=m.paused_at,
                cancelled_at=m.cancelled_at,
                next_debit=_next_debit(
                    m, rows, dues.get(account.id), today, left.get(account.student_id)
                ),
                failed_debits=len(failed),
                paid_debits=sum(1 for d in rows if d.status == "paid"),
                last_failure_code=(
                    max(failed, key=lambda d: d.notified_at).failure_code if failed else None
                ),
                version=m.version,
            )
        )
    return out


def _require_reader(session: Session, ctx: UserContext) -> None:
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)


def list_mandates(
    session: Session,
    ctx: UserContext,
    *,
    status: Sequence[str] | None = None,
    section_id: uuid.UUID | None = None,
    class_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: int | None = None,
) -> AutopayMandatePage:
    """Mandates, newest first, with status, next debit and failures (FR-FEE-193; ``fee.collect``,
    ``fee.manage`` or ``finance.read``). Filters: status, a student, a section or a class
    (current-year sections)."""
    _require_reader(session, ctx)
    size = min(limit or cfg().lists.page_size, cfg().lists.max_page_size)
    account_ids: list[uuid.UUID] | None = None
    if student_id is not None or section_id is not None or class_id is not None:
        wanted: set[uuid.UUID] = set()
        if student_id is not None:
            wanted.add(student_id)
        else:
            sections: set[uuid.UUID] = set()
            if section_id is not None:
                sections.add(section_id)
            if class_id is not None:
                sections.update(s.id for s in tenancy.list_sections(session, class_id=class_id))
            if sections:
                page = students.search(
                    session,
                    ctx,
                    SearchFilters(section_id=section_id, class_id=class_id),
                    limit=1000,
                )
                wanted.update(s.id for s in page.data if s.section_id in sections)
        account_ids = arepo.account_ids_of_students(session, wanted)
    after: tuple[dt.datetime, uuid.UUID] | None = None
    raw = decode_cursor(cursor)
    if raw is not None:
        try:
            after = (dt.datetime.fromisoformat(str(raw["t"])), uuid.UUID(str(raw["i"])))
        except (KeyError, ValueError):
            raise ValidationFailed([c.error("cursor", "invalid")]) from None
    rows = arepo.list_mandates(
        session, statuses=status, account_ids=account_ids, after=after, limit=size + 1
    )
    more = len(rows) > size
    rows = rows[:size]
    nxt = (
        encode_cursor({"t": rows[-1].created_at.isoformat(), "i": str(rows[-1].id)})
        if more and rows
        else None
    )
    return AutopayMandatePage(items=_mandate_outs(session, ctx, rows), next_cursor=nxt)


def _load(session: Session, mandate_id: uuid.UUID, *, lock: bool = False) -> AutopayMandate:
    row = arepo.get_mandate(session, mandate_id, lock=lock)
    if row is None:
        raise MandateNotFound()
    return row


def _detail(session: Session, ctx: UserContext, mandate: AutopayMandate) -> AutopayMandateDetailOut:
    base = _mandate_outs(session, ctx, [mandate])[0]
    rows = arepo.debits_of_mandates(session, [mandate.id]).get(mandate.id, [])
    numbers = {
        r.id: r.receipt_number
        for r in repo.receipts_by_id(session, {d.receipt_id for d in rows if d.receipt_id}).values()
    }
    return AutopayMandateDetailOut(
        **base.model_dump(), debits=[_debit_out(d, numbers) for d in rows]
    )


def get_mandate(
    session: Session, ctx: UserContext, mandate_id: uuid.UUID
) -> AutopayMandateDetailOut:
    """One mandate with every debit attempt (``fee.collect``, ``fee.manage`` or
    ``finance.read``); 404 for another school's (RLS)."""
    _require_reader(session, ctx)
    return _detail(session, ctx, _load(session, mandate_id))


def account_autopay(session: Session, ctx: UserContext, account_id: uuid.UUID) -> AutopayAccountOut:
    """The fee account screen's Autopay box (readers); 404 unknown account."""
    _require_reader(session, ctx)
    account = ledger.load_account(session, account_id)
    latest = arepo.latest_mandate(session, account.id)
    return AutopayAccountOut(
        available=available(session, account),
        mandate=_mandate_outs(session, ctx, [latest])[0] if latest else None,
    )


def invite(
    session: Session, ctx: UserContext, account_id: uuid.UUID, data: AutopayInviteIn
) -> AutopayInviteOut:
    """A ``parent_autopay`` link (7 days) for one guardian of the account's child, shown once to
    the office to hand over (QR on screen or copied into the school's own message;
    ``fee.collect``; FR-FEE-182). 404 unknown account; 409 ``autopay_off``,
    ``autopay_mandate_exists`` (active or paused), ``public_link_unavailable``; 422 guardian not
    linked. Audit ``fee.autopay.link_issued`` (never the link)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.COLLECT)
    arepo.lock_account(session, account_id)
    account = ledger.load_account(session, account_id)
    if not available(session, account):
        raise AutopayOff()
    live = arepo.live_mandate(session, account.id)
    if live is not None and live.status in ("active", "paused"):
        raise MandateExists()
    if account.student_id not in students.guardian_student_ids(session, data.guardian_id):
        raise GuardianNotLinked()
    base = payments_settings().public_base_url
    if not base:
        raise PublicLinkUnavailable()
    issued = public.issue_parent_link(
        session,
        kind=LINK_KIND,
        target_id=account.id,
        guardian_id=data.guardian_id,
        created_by=ctx.user_id,
    )
    if issued.key is None or issued.expires_at is None:  # pragma: no cover - parent kinds
        raise PublicLinkUnavailable()
    _audit(
        session,
        "fee.autopay.link_issued",
        account.id,
        {"account_id": account.id, "guardian_id": data.guardian_id, "handle_id": issued.handle_id},
    )
    return AutopayInviteOut(url=f"{base.rstrip('/')}/p/{issued.key}", expires_at=issued.expires_at)


# --- office actions (FR-FEE-192) ------------------------------------------------------------------


def _close_open_debits(session: Session, mandate_id: uuid.UUID, reason: str) -> int:
    now = arepo.now(session)
    count = 0
    for d in arepo.open_debits(session, mandate_id):
        arepo.update_debit(
            session, d.id, {"status": "cancelled", "outcome_at": now, "failure_code": reason}
        )
        count += 1
    return count


def pause(
    session: Session, ctx: UserContext, mandate_id: uuid.UUID, *, expected_version: int | None
) -> AutopayMandateDetailOut:
    """The office pauses an active mandate: SchoolOS requests no new debit until resumed (a
    debit already notified still runs; ``fee.manage``). 409 unless active. Audit
    ``fee.autopay.mandate_paused``."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    mandate = _load(session, mandate_id, lock=True)
    c.check_version(mandate, expected_version)
    if mandate.status != "active":
        raise Conflict("Only an active mandate can be paused.", code="autopay_not_active")
    mandate = arepo.update_mandate(
        session,
        mandate.id,
        {
            "status": "paused",
            "paused_at": arepo.now(session),
            "pause_source": "school",
            "paused_by": ctx.membership_id,
        },
    )
    _audit(session, "fee.autopay.mandate_paused", mandate.id, {"account_id": mandate.account_id})
    return _detail(session, ctx, mandate)


def resume(
    session: Session, ctx: UserContext, mandate_id: uuid.UUID, *, expected_version: int | None
) -> AutopayMandateDetailOut:
    """The office resumes a mandate it paused (``fee.manage``). 409 when the parent paused it
    (only the parent resumes it in the UPI app) or it is not paused. Audit
    ``fee.autopay.mandate_resumed``."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    mandate = _load(session, mandate_id, lock=True)
    c.check_version(mandate, expected_version)
    if mandate.status != "paused":
        raise Conflict("Only a paused mandate can be resumed.", code="autopay_not_paused")
    if mandate.pause_source == "payer":
        raise PausedByPayer()
    mandate = arepo.update_mandate(
        session,
        mandate.id,
        {"status": "active", "paused_at": None, "pause_source": None, "paused_by": None},
    )
    _audit(session, "fee.autopay.mandate_resumed", mandate.id, {"account_id": mandate.account_id})
    return _detail(session, ctx, mandate)


def _cancel_at_provider(session: Session, mandate: AutopayMandate) -> None:
    conn = orepo.get_connection(session, mandate.connection_id)
    if conn is None or conn.status != "active":
        return  # the connection is gone: the provider account no longer debits for SchoolOS
    try:
        _provider().cancel_mandate(
            online.credentials(conn),
            mandate.provider_link_id,
            mandate.provider_customer_id,
            mandate.provider_token_id,
        )
    except ProviderError as exc:
        if exc.code == "not_found":
            return
        if exc.code == "auth_failed":
            online.mark_revoked(session, conn, "auth_failed")
        raise online.ProviderFailed(
            "Razorpay did not cancel the mandate. Try again in a few minutes.",
            code="autopay_cancel_failed",
        ) from None


def _mark_cancelled(
    session: Session,
    mandate: AutopayMandate,
    *,
    source: str,
    reason: str,
    by: uuid.UUID | None,
) -> AutopayMandate:
    now = arepo.now(session)
    row = arepo.update_mandate(
        session,
        mandate.id,
        {
            "status": "cancelled",
            "cancelled_at": now,
            "cancel_source": source,
            "cancel_reason": reason,
            "cancelled_by": by,
            "paused_at": None,
            "pause_source": None,
            "paused_by": None,
        },
    )
    closed = _close_open_debits(session, mandate.id, "mandate_cancelled")
    _audit(
        session,
        "fee.autopay.mandate_cancelled",
        mandate.id,
        {
            "account_id": mandate.account_id,
            "source": source,
            "reason": reason,
            "debits_closed": closed,
        },
        system=by is None,
    )
    return row


def cancel(
    session: Session,
    ctx: UserContext,
    mandate_id: uuid.UUID,
    data: AutopayCancelIn,
    *,
    expected_version: int | None,
) -> AutopayMandateDetailOut:
    """The office cancels a live mandate at the provider with a reason code (``fee.manage``;
    FR-FEE-192). Open debits are closed. 409 when it is no longer live; 502
    ``autopay_cancel_failed`` when the provider did not accept it (nothing changes). Audit
    ``fee.autopay.mandate_cancelled``."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    mandate = _load(session, mandate_id, lock=True)
    c.check_version(mandate, expected_version)
    if mandate.status not in arepo.LIVE:
        raise MandateNotLive()
    _cancel_at_provider(session, mandate)
    mandate = _mark_cancelled(
        session, mandate, source="school", reason=data.reason, by=ctx.membership_id
    )
    return _detail(session, ctx, mandate)


# --- the parent page (ADR-0064 amends ADR-0046; FR-FEE-182..184, FR-FEE-191) ------------------


@dataclass(frozen=True, slots=True)
class ParentAutopayInstalment:
    instalment_no: int
    label: str
    due_on: dt.date
    amount: Decimal


@dataclass(frozen=True, slots=True)
class ParentAutopay:
    """What the ``parent_autopay`` page shows: the mandate's status (``None`` before one is
    started), the limit, the upcoming instalments Autopay would take (without late fees) and
    whether the parent may start or stop it now. ``student_id`` is for the caller's checks."""

    student_id: uuid.UUID
    status: str | None
    limit: Decimal
    notice_hours: int
    notify_days_before_due: int
    upcoming: tuple[ParentAutopayInstalment, ...]
    can_start: bool
    can_stop: bool


@dataclass(frozen=True, slots=True)
class ParentAutopayStart:
    redirect_url: str
    reused: bool


def parent_view(session: Session, account_id: uuid.UUID) -> ParentAutopay | None:
    """The parent page's content, or ``None`` (the uniform 404) while fees or the school switch
    are off or the account is gone."""
    account = repo.get_account(session, account_id)
    if account is None or not c.fees_on(session, account.tenant_id):
        return None
    if not school_enabled(session):
        return None
    latest = arepo.latest_mandate(session, account.id)
    today = c.today(session)
    dues = ledger.dues_for(session, account, today)
    labels = _labels(dues)
    rules = cfg()
    upcoming = []
    left = _left_on(session, [account.student_id]).get(account.student_id)
    for no, due_on in sorted(_collectable_dates(dues, left).items(), key=lambda kv: (kv[1], kv[0])):
        if due_on < today:
            continue
        amount = debit_amount(dues, no, rules.limit)
        if amount >= rules.debits.min_amount:
            upcoming.append(ParentAutopayInstalment(no, labels.get(no, ""), due_on, amount))
    status = latest.status if latest else None
    live = latest is not None and latest.status in arepo.LIVE
    return ParentAutopay(
        student_id=account.student_id,
        status=status,
        limit=rules.limit,
        notice_hours=rules.rbi.min_notice_hours,
        notify_days_before_due=rules.debits.notify_days_before_due,
        upcoming=tuple(upcoming),
        can_start=available(session, account)
        and bool(upcoming)
        and (not live or (latest is not None and latest.status == "created")),
        can_stop=live,
    )


def _code(mandate_id: uuid.UUID) -> str:
    return mandate_id.hex[-8:].upper()


def _description(session: Session) -> str:
    name = tenancy.get_tenant(session).name.strip()
    limit = cfg().mandate.school_name_max_length
    short = name if len(name) <= limit else name[: limit - 1].rstrip() + "…"
    return cfg().mandate.description.format(school=short)


def parent_start(
    session: Session,
    account_id: uuid.UUID,
    *,
    guardian_id: uuid.UUID,
    public_handle_id: uuid.UUID,
) -> ParentAutopayStart:
    """Start (or reuse while its page is open) the mandate on the provider's hosted page
    (FR-FEE-183). 409 ``autopay_off``, ``autopay_mandate_exists``, ``nothing_due``; 502
    ``autopay_link_failed``. Audit ``fee.autopay.mandate_started`` (system, via parent link)."""
    arepo.lock_account(session, account_id)
    account = ledger.load_account(session, account_id, lock=True)
    if not available(session, account):
        raise AutopayOff()
    view = parent_view(session, account.id)
    now = arepo.now(session)
    live = arepo.live_mandate(session, account.id, lock=True)
    if live is not None:
        if live.status == "created" and live.link_expires_at > now + dt.timedelta(minutes=15):
            return ParentAutopayStart(redirect_url=live.short_url, reused=True)
        if live.status != "created":
            raise MandateExists()
        # A registration page that is (about to be) closed: replace it.
        arepo.update_mandate(
            session, live.id, {"status": "expired", "failure_code": "registration_replaced"}
        )
    if view is None or not view.upcoming:
        raise online.NothingDue()
    conn = _connection(session)
    if conn is None:
        raise online.PaymentsNotConnected()
    rules = cfg()
    mandate_id = new_id()
    code = _code(mandate_id)
    link_expires = now + dt.timedelta(hours=rules.mandate.registration_hours)
    mandate_expires = now + dt.timedelta(days=31 * rules.mandate.validity_months)
    request = MandateRequest(
        reference_id=mandate_id.hex,
        customer_label=rules.mandate.customer_label.format(code=code),
        description=_description(session),
        max_amount=rules.limit,
        registration_amount=rules.mandate.registration_amount,
        frequency=rules.mandate.frequency,
        expire_at=mandate_expires,
        link_expire_by=link_expires,
        notes={"autopay": mandate_id.hex},
    )
    try:
        made = _provider().create_mandate(online.credentials(conn), request)
    except ProviderError as exc:
        if exc.code == "auth_failed":
            online.mark_revoked(session, conn, "auth_failed")
        log.warning("autopay.provider_failed", action="create_mandate", error_code=exc.code)
        raise online.ProviderFailed(
            "Razorpay did not open the Autopay page. Try again in a few minutes.",
            code="autopay_link_failed",
        ) from None
    with _db_errors(), c.db_errors():
        mandate = arepo.insert_mandate(
            session,
            id=mandate_id,
            tenant_id=account.tenant_id,
            account_id=account.id,
            connection_id=conn.id,
            mandate_code=code,
            status="created",
            max_amount=rules.limit,
            provider_link_id=made.id,
            provider_customer_id=made.customer_id,
            short_url=made.short_url,
            link_expires_at=link_expires,
            mandate_expires_at=mandate_expires,
            guardian_id=guardian_id,
            public_handle_id=public_handle_id,
            created_via="parent_page",
        )
    _audit(
        session,
        "fee.autopay.mandate_started",
        mandate.id,
        {
            "account_id": account.id,
            "guardian_id": guardian_id,
            "max_amount": c.money_text(rules.limit),
            "via": "parent_link",
        },
        system=True,
    )
    return ParentAutopayStart(redirect_url=made.short_url, reused=False)


def parent_stop(session: Session, account_id: uuid.UUID) -> str:
    """The parent stops Autopay from the page (FR-FEE-191): cancelled at the provider, then here
    (source ``payer``). 404 when there is no live mandate. Audit ``fee.autopay.mandate_cancelled``
    (system)."""
    mandate = arepo.live_mandate(session, account_id, lock=True)
    if mandate is None:
        raise MandateNotFound()
    _cancel_at_provider(session, mandate)
    _mark_cancelled(session, mandate, source="payer", reason="parent_request", by=None)
    return "cancelled"


# --- provider events (webhook inbox; FR-FEE-185, FR-FEE-188) --------------------------------------


_TERMINAL: Final = frozenset({"cancelled", "rejected", "expired"})


def _sync(
    session: Session, conn: PaymentConnection, mandate: AutopayMandate, remote: Mandate
) -> str:
    """Apply the provider's re-fetched status to the mandate (never the webhook's own)."""
    now = arepo.now(session)
    before = mandate.status
    values: dict[str, Any] = {"last_checked_at": now}
    outcome = "no_change"
    if before in _TERMINAL:
        arepo.update_mandate(session, mandate.id, values)
        return "no_change"
    target = remote.status
    if target == "active":
        if before == "created":
            values.update(
                {"status": "active", "activated_at": now, "provider_token_id": remote.token_id}
            )
            outcome = "mandate_active"
        elif before == "paused" and mandate.pause_source == "payer":
            values.update({"status": "active", "paused_at": None, "pause_source": None})
            outcome = "mandate_resumed"
    elif target == "paused" and before == "active":
        values.update({"status": "paused", "paused_at": now, "pause_source": "payer"})
        outcome = "mandate_paused"
    elif target == "cancelled":
        if remote.token_id and mandate.provider_token_id is None:
            values["provider_token_id"] = remote.token_id
        arepo.update_mandate(session, mandate.id, values)
        fresh = arepo.get_mandate(session, mandate.id, lock=True) or mandate
        _mark_cancelled(session, fresh, source="payer", reason="payer_cancelled", by=None)
        return "mandate_cancelled"
    elif target in ("rejected", "expired") and before == "created":
        values.update(
            {
                "status": target,
                "failure_code": "authorisation_rejected"
                if target == "rejected"
                else "link_expired",
            }
        )
        outcome = f"mandate_{target}"
    arepo.update_mandate(session, mandate.id, values)
    if outcome != "no_change":
        _audit(
            session,
            "fee.autopay.mandate_status",
            mandate.id,
            {"account_id": mandate.account_id, "from": before, "to": values.get("status")},
            system=True,
        )
    del conn
    return outcome


def _token_event(session: Session, conn: PaymentConnection, payload: dict[str, Any]) -> str:
    token = payload.get("token") or {}
    mandate = arepo.mandate_for_token(session, token.get("id"), token.get("customer_id"))
    if mandate is None:
        return "not_schoolos"
    remote = _provider_call(
        _provider().fetch_mandate,
        online.credentials(conn),
        mandate.provider_link_id,
        mandate.provider_customer_id,
        mandate.provider_token_id
        or (token.get("id") if isinstance(token.get("id"), str) else None),
    )
    return _sync(session, conn, mandate, remote)


def _exception(
    session: Session,
    debit: AutopayDebit,
    remote: Debit,
    *,
    kind: str,
    reason: str,
    expected: Decimal | None = None,
) -> str:
    online.open_exception(
        session,
        kind=kind,
        reason=reason,
        dedupe=remote.payment_id or debit.provider_order_id,
        provider_payment_id=remote.payment_id,
        amount=remote.amount,
        expected_amount=expected if expected is not None else debit.amount,
    )
    arepo.update_debit(
        session,
        debit.id,
        {
            "status": "exception",
            "outcome_at": arepo.now(session),
            "provider_payment_id": remote.payment_id,
            "failure_code": reason,
        },
    )
    _audit(
        session,
        "fee.autopay.debit_exception",
        debit.mandate_id,
        {"debit_id": debit.id, "reason": reason},
        system=True,
    )
    return "autopay_exception"


def _receipt(  # noqa: PLR0911 - one outcome per check (FR-PAY-009 applied to debits)
    session: Session, debit: AutopayDebit, remote: Debit, paid_at: dt.datetime
) -> str:
    if remote.payment_id is None:  # pragma: no cover - captured debits name their payment
        raise online.RetryLater("payment_missing")
    existing = orepo.receipt_for_payment(session, remote.payment_id)
    if existing is not None:
        if debit.status != "paid":
            arepo.update_debit(
                session,
                debit.id,
                {
                    "status": "paid",
                    "receipt_id": existing.id,
                    "provider_payment_id": remote.payment_id,
                    "outcome_at": arepo.now(session),
                },
            )
        return "duplicate"
    if remote.currency != "INR":
        return _exception(session, debit, remote, kind="amount_mismatch", reason="currency")
    if remote.amount != debit.amount:
        return _exception(session, debit, remote, kind="amount_mismatch", reason="amount")
    account = ledger.load_account(session, debit.account_id, lock=True)
    if account.status != "open":
        return _exception(
            session, debit, remote, kind="paid_not_receipted", reason="account_closed"
        )
    receipt_date = online._receipt_date(session, paid_at)
    dues = ledger.dues_for(session, account, c.today(session))
    parts = _allocate(instalment_parts(dues, debit.instalment_no), remote.amount)
    if parts is None:
        # Paid some other way meanwhile (counter, link): never a second receipt (FR-FEE-190).
        return _exception(
            session, debit, remote, kind="paid_not_receipted", reason="dues_already_paid"
        )
    student = students.summaries(
        session, online._system_ctx(account.tenant_id), [account.student_id]
    ).get(account.student_id)
    if student is None:
        return _exception(
            session, debit, remote, kind="paid_not_receipted", reason="student_not_found"
        )
    # Payment links asking for the same instalment would collect it twice (FR-PAY-006); closed
    # before the receipt takes its number (FR-FEE-282).
    links.close_overlapping(session, account.id, {debit.instalment_no})
    row = receipts.write_receipt(
        session,
        account=account,
        amount=remote.amount,
        mode="razorpay",
        details={
            "provider": online.PROVIDER,
            "payment_id": remote.payment_id,
            "method": "upi",
            "via": VIA,
            "debit_id": debit.id.hex,
        },
        utr=None,
        parts=parts,
        dues=dues,
        receipt_date=receipt_date,
        student=student,
        collected_by=None,
        collector_name=COLLECTOR_NAME,
        actor_user_id=online.SYSTEM_ID,
        provider_payment_id=remote.payment_id,
        payment_intent_id=None,
        system=True,
    )
    arepo.update_debit(
        session,
        debit.id,
        {
            "status": "paid",
            "receipt_id": row.id,
            "provider_payment_id": remote.payment_id,
            "outcome_at": arepo.now(session),
            "failure_code": None,
        },
    )
    _audit(
        session,
        "fee.autopay.debit_paid",
        debit.mandate_id,
        {"debit_id": debit.id, "receipt_id": row.id, "amount": c.money_text(remote.amount)},
        system=True,
    )
    return "autopay_receipt_issued"


def _failed(session: Session, debit: AutopayDebit, remote: Debit) -> str:
    rules = cfg().debits
    today = c.today(session)
    retry = (
        today + dt.timedelta(days=rules.retry_after_days)
        if debit.attempt_no < rules.max_attempts
        else None
    )
    arepo.update_debit(
        session,
        debit.id,
        {
            "status": "failed",
            "outcome_at": arepo.now(session),
            "provider_payment_id": remote.payment_id,
            "failure_code": "debit_failed",
            "next_attempt_on": retry,
        },
    )
    _audit(
        session,
        "fee.autopay.debit_failed",
        debit.mandate_id,
        {"debit_id": debit.id, "attempt": debit.attempt_no, "retry": retry is not None},
        system=True,
    )
    return "autopay_failed"


def apply_debit(
    session: Session, conn: PaymentConnection, debit: AutopayDebit, *, at: dt.datetime | None
) -> str:
    """Re-fetch one debit from the provider and act on it (FR-FEE-188): a receipt for a captured
    debit (idempotent per provider payment id), a failure with its retry date, else nothing."""
    remote = _provider_call(
        _provider().fetch_debit, online.credentials(conn), debit.provider_order_id
    )
    if debit.status not in ("notified", "failed", "cancelled"):
        # Paid or an exception already: a repeat event changes nothing.
        return "duplicate" if debit.status == "paid" else "no_change"
    if remote.status == "captured":
        return _receipt(session, debit, remote, remote.at or at or arepo.now(session))
    if remote.status == "failed" and debit.status == "notified":
        return _failed(session, debit, remote)
    return "pending"


def _payment_event(
    session: Session, conn: PaymentConnection, kind: str, payload: dict[str, Any], at: Any
) -> str | None:
    payment = payload.get("payment") or {}
    order_id = payment.get("order_id")
    if not isinstance(order_id, str):
        return None
    debit = arepo.debit_by_order(session, order_id, lock=True)
    if debit is None:
        return None
    del kind
    return apply_debit(session, conn, debit, at=at if isinstance(at, dt.datetime) else None)


TOKEN_EVENTS: Final = frozenset(
    {"token.confirmed", "token.rejected", "token.paused", "token.cancelled"}
)
PAYMENT_EVENTS: Final = frozenset({"payment.captured", "payment.failed", "payment.authorized"})


def handle_event(
    session: Session, conn: PaymentConnection, kind: str, payload: dict[str, Any], at: Any
) -> str | None:
    """The webhook inbox hook (registered with :func:`app.fees.online.register_event_hook`):
    mandate events and payments of Autopay debit orders; ``None`` for anything else (the online
    payment flow then handles it)."""
    if kind in TOKEN_EVENTS:
        return _token_event(session, conn, payload)
    if kind in PAYMENT_EVENTS:
        return _payment_event(session, conn, kind, payload, at)
    return None


online.register_event_hook(handle_event)


# --- the daily run (worker; FR-FEE-186, FR-FEE-187, FR-FEE-194) -----------------------------------


def _request_debit(
    session: Session,
    conn: PaymentConnection,
    mandate: AutopayMandate,
    *,
    instalment_no: int,
    due_on: dt.date,
    attempt_no: int,
    amount: Decimal,
) -> str:
    rules = cfg()
    debit_id = new_id()
    request = DebitRequest(
        customer_id=mandate.provider_customer_id,
        token_id=mandate.provider_token_id or "",
        amount=amount,
        reference=f"{REFERENCE_PREFIX}{debit_id.hex}",
        description=_description(session),
        notes={"autopay_debit": debit_id.hex, "mandate": mandate.mandate_code},
    )
    try:
        made = _provider().create_debit(online.credentials(conn), request)
    except ProviderError as exc:
        if exc.code == "auth_failed":
            online.mark_revoked(session, conn, "auth_failed")
        if exc.transient or exc.code == "auth_failed":
            return f"retry_{exc.code}"[:60]
        # The provider refused the mandate (paused or cancelled there): re-check it.
        remote = _provider_call(
            _provider().fetch_mandate,
            online.credentials(conn),
            mandate.provider_link_id,
            mandate.provider_customer_id,
            mandate.provider_token_id,
        )
        _sync(session, conn, mandate, remote)
        return "refused"
    now = arepo.now(session)
    with _db_errors(), c.db_errors():
        arepo.insert_debit(
            session,
            id=debit_id,
            tenant_id=mandate.tenant_id,
            mandate_id=mandate.id,
            account_id=mandate.account_id,
            instalment_no=instalment_no,
            due_on=due_on,
            attempt_no=attempt_no,
            amount=amount,
            status="notified",
            provider_order_id=made.order_id,
            provider_payment_id=made.payment_id,
            notified_at=now,
            debit_after=now + dt.timedelta(hours=rules.rbi.min_notice_hours),
        )
    _audit(
        session,
        "fee.autopay.debit_requested",
        mandate.id,
        {
            "debit_id": debit_id,
            "instalment_no": instalment_no,
            "attempt": attempt_no,
            "amount": c.money_text(amount),
        },
        system=True,
    )
    return "requested"


def _due_requests(
    session: Session, mandate: AutopayMandate, today: dt.date
) -> list[tuple[int, dt.date, int, Decimal]]:
    """``(instalment, due date, attempt, amount)`` to request today for one active mandate."""
    rules = cfg()
    account = repo.get_account(session, mandate.account_id)
    if account is None or account.status != "open" or not _plan_enabled(session, account.plan_id):
        return []
    dues = ledger.dues_for(session, account, today)
    debits = arepo.debits_of_mandates(session, [mandate.id]).get(mandate.id, [])
    by_instalment: dict[int, list[AutopayDebit]] = {}
    for d in debits:
        by_instalment.setdefault(d.instalment_no, []).append(d)
    start = (mandate.activated_at or mandate.created_at).astimezone(IST).date()
    window = dt.timedelta(days=rules.debits.notify_days_before_due)
    out: list[tuple[int, dt.date, int, Decimal]] = []
    left = _left_on(session, [account.student_id]).get(account.student_id)
    for no, due_on in sorted(_collectable_dates(dues, left).items(), key=lambda kv: (kv[1], kv[0])):
        rows = sorted(by_instalment.get(no, []), key=lambda d: d.attempt_no)
        amount = debit_amount(dues, no, mandate.max_amount)
        if amount < rules.debits.min_amount:
            continue
        if not rows:
            # First attempt: from notify_days_before_due days ahead until the due date, for
            # instalments falling due after the mandate became active.
            if due_on < start or not (due_on - window <= today <= due_on):
                continue
            out.append((no, due_on, 1, amount))
            continue
        last = rows[-1]
        if (
            last.status == "failed"
            and last.next_attempt_on is not None
            and last.next_attempt_on <= today
            and last.attempt_no < rules.debits.max_attempts
        ):
            out.append((no, due_on, last.attempt_no + 1, amount))
    return out


def _cancel_for_connection(session: Session) -> int:
    """Live mandates of a connection that is no longer active are cancelled (provider)."""
    active = _connection(session)
    count = 0
    for mandate in arepo.mandates_with_status(session, arepo.LIVE):
        if active is not None and mandate.connection_id == active.id:
            continue
        conn = orepo.get_connection(session, mandate.connection_id)
        if conn is not None and conn.status == "revoked":
            continue  # revoked: may come back after the owner reconnects the same account
        locked = arepo.get_mandate(session, mandate.id, lock=True)
        if locked is None or locked.status not in arepo.LIVE:
            continue
        _mark_cancelled(session, locked, source="provider", reason="payments_disconnected", by=None)
        count += 1
    return count


def _check_registrations(
    tenant_id: uuid.UUID, connection_id: uuid.UUID, mandate_ids: Sequence[uuid.UUID]
) -> Counter[str]:
    totals: Counter[str] = Counter()
    for mandate_id in mandate_ids:
        with tenant_session(tenant_id) as session:
            conn = orepo.get_connection(session, connection_id)
            mandate = arepo.get_mandate(session, mandate_id, lock=True)
            if conn is None or mandate is None or mandate.status != "created":
                continue
            try:
                remote = _provider().fetch_mandate(
                    online.credentials(conn),
                    mandate.provider_link_id,
                    mandate.provider_customer_id,
                    mandate.provider_token_id,
                )
            except ProviderError:
                totals["check_failed"] += 1
                continue
            if remote.status == "created" and mandate.link_expires_at <= arepo.now(session):
                remote = Mandate(remote.link_id, remote.customer_id, None, "expired", None)
            totals[_sync(session, conn, mandate, remote)] += 1
    return totals


def _request_due(
    tenant_id: uuid.UUID, connection_id: uuid.UUID, mandate_ids: Sequence[uuid.UUID]
) -> Counter[str]:
    totals: Counter[str] = Counter()
    for mandate_id in mandate_ids:
        with tenant_session(tenant_id) as session:
            conn = orepo.get_connection(session, connection_id)
            mandate = arepo.get_mandate(session, mandate_id)
            if conn is None or conn.status != "active" or mandate is None:
                continue
            arepo.lock_account(session, mandate.account_id)
            mandate = arepo.get_mandate(session, mandate_id, lock=True)
            if mandate is None or mandate.status != "active":
                continue
            today = c.today(session)
            for no, due_on, attempt, amount in _due_requests(session, mandate, today):
                outcome = _request_debit(
                    session,
                    conn,
                    mandate,
                    instalment_no=no,
                    due_on=due_on,
                    attempt_no=attempt,
                    amount=amount,
                )
                totals[outcome] += 1
    return totals


def _recheck_stale(
    tenant_id: uuid.UUID, connection_id: uuid.UUID, debit_ids: Sequence[uuid.UUID]
) -> Counter[str]:
    totals: Counter[str] = Counter()
    for debit_id in debit_ids:
        with tenant_session(tenant_id) as session:
            conn = orepo.get_connection(session, connection_id)
            debit = arepo.get_debit(session, debit_id, lock=True)
            if conn is None or conn.status != "active" or debit is None:
                continue
            savepoint = session.begin_nested()
            try:
                totals[apply_debit(session, conn, debit, at=None)] += 1
                savepoint.commit()
            except (online.RetryLater, DomainError):
                savepoint.rollback()
                totals["check_failed"] += 1
    return totals


def run(tenant_id: uuid.UUID) -> dict[str, int]:
    """Worker, daily: re-check registrations still open, request the debits that fall due (each
    mandate in its own transaction; a provider outage skips to the next run), re-fetch debits
    whose outcome is overdue, and cancel mandates whose payment account was disconnected.
    Counts only."""
    totals: Counter[str] = Counter()
    with tenant_session(tenant_id) as session:
        if not c.fees_on(session, tenant_id):
            return {}
        totals["cancelled_disconnected"] += _cancel_for_connection(session)
        conn = _connection(session)
        if conn is None:
            return dict(totals)
        pending = [m.id for m in arepo.mandates_with_status(session, ("created",))]
        active = [m.id for m in arepo.mandates_with_status(session, ("active",))]
        stale_before = arepo.now(session) - dt.timedelta(hours=cfg().debits.stale_after_hours)
        stale = [d.id for d in arepo.stale_debits(session, stale_before)]
        switch_on = school_enabled(session)
        connection_id = conn.id
    totals.update(_check_registrations(tenant_id, connection_id, pending))
    if switch_on:
        totals.update(_request_due(tenant_id, connection_id, active))
    totals.update(_recheck_stale(tenant_id, connection_id, stale))
    return dict(totals)


__all__ = [
    "LINK_KIND",
    "VIA",
    "ParentAutopay",
    "ParentAutopayInstalment",
    "ParentAutopayStart",
    "account_autopay",
    "apply_debit",
    "available",
    "cancel",
    "debit_amount",
    "get_mandate",
    "get_settings",
    "handle_event",
    "instalment_parts",
    "invite",
    "is_monthly",
    "list_mandates",
    "parent_start",
    "parent_stop",
    "parent_view",
    "pause",
    "put_settings",
    "resume",
    "run",
    "set_plan",
]
