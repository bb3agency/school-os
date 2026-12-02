"""Fee financing partners: settings, partners, financed payments, manual settlement, clawback
(US-2120; FR-FEE-160..166, FR-FEE-171..173; ADR-0063). Internal: other modules use
``app.fees.service``. Settlement files and the review queue are
:mod:`app.fees.financing_settlements`; the report is :mod:`app.fees.financing_reports`.

- **The partner lends, not SchoolOS.** A financing partner (Jodo, GrayQuest, LEO1, ...) pays the
  school upfront and the parent repays the partner in EMIs. The partner is the merchant and the
  lender for the EMI; SchoolOS never lends, never holds money, never scores a family (invariant
  14) and sends the partner nothing: the parent applies with the partner directly. SchoolOS
  records the partner's settlement to the school, nothing more.
- **Per-school switch, default off.** Without ``fin.financing_settings.enabled`` every write
  answers 404 ``financing_off``; reads still show what was recorded.
- **Financed payment.** For one student fee account, the instalments and heads a partner will
  settle (each within what is due now, collectable heads only; no two awaiting financed payments
  on the same line), with the partner's own reference for matching.
- **Settlement -> receipt.** The settlement posts an ordinary gap-free receipt
  (:func:`app.fees.receipts.write_receipt`) with mode ``financing`` and ``method``
  ``financing:<partner key>`` for the gross amount (what the partner paid plus its fee or
  subvention): the parent's fee is paid in full. The partner's fee or subvention is the school's
  financing cost, written to ``fin.financing_cost_entries`` (an expense line of its own), never to
  the student's fee ledger and never as a concession. A mismatch is never forced: the amount must
  equal the financed amount and every line must still be due.
- **Clawback.** The partner takes a settlement back: the receipt goes to the existing
  cancellation maker-checker (reason ``financing_clawback``); on approval the ledger gets its
  ``payment_reversal`` entries and the financing cost its reversal
  (:mod:`app.fees.financing_hooks`). A financing receipt is never refunded to the parent.
- **Audit** (same transaction; ids, codes and amounts only, never names):
  ``fee.financing.settings_updated``, ``fee.financing.partner_added`` / ``partner_updated``,
  ``fee.financing.financed_recorded`` / ``financed_withdrawn``, ``fee.financing.settled``,
  ``fee.financing.clawback_requested``; the receipt itself is ``fee.receipt.issued``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_logger
from app.fees import _common as c
from app.fees import approvals, ledger, links, receipts
from app.fees import financing_repository as frepo
from app.fees import repository as repo
from app.fees.financing_config import OTHER, FinancingConfig, load_financing_config
from app.fees.financing_models import FinancedPayment, FinancingPartner, SettlementLine
from app.fees.financing_schemas import (
    CatalogueEntryOut,
    ClawbackIn,
    FinancedLineOut,
    FinancedPaymentIn,
    FinancedPaymentOut,
    FinancedStatus,
    FinancedWithdrawIn,
    FinancingSettingsIn,
    FinancingSettingsOut,
    ManualSettlementIn,
    PartnerIn,
    PartnerOut,
    PartnerPatch,
)
from app.fees.models import Receipt, StudentFeeAccount
from app.fees.money import ZERO, total
from app.fees.schemas import CancellationOut, CancellationRequest
from app.identity import service as identity
from app.students import service as students
from app.students.schemas import StudentSummary

log = get_logger(__name__)

MODE: Final = "financing"
CLAWBACK_REASON: Final = "financing_clawback"
READERS: Final = (c.COLLECT, c.MANAGE, c.RECONCILE, c.READ)
STATUSES: Final = ("awaiting", "settled", "withdrawn")


def config() -> FinancingConfig:
    return load_financing_config()


@contextmanager
def db_errors() -> Iterator[None]:
    """Financing constraints first, then the fee ledger's."""
    try:
        yield
    except DBAPIError as exc:
        mapped = frepo.translate_db_error(exc) or repo.translate_db_error(exc)
        if mapped is None:
            raise
        raise mapped from exc


class FinancingOff(NotFound):
    code = "financing_off"

    def __init__(self) -> None:
        super().__init__(
            "Fee financing is off for this school. Turn it on in Settings > Fees > Fee financing."
        )


class SettlementMismatch(Conflict):
    """A settlement that does not fit the financed payment or the account (never forced)."""

    MESSAGES: Final = {
        "amount_differs": "The settled amount plus the partner's fee is not the financed amount. "
        "Check the partner's report; the financed payment is never changed to fit.",
        "account_closed": "This fee account is closed.",
        "exceeds_due": "Some of the financed lines are no longer due (paid another way or "
        "changed). Withdraw the financed payment and record it again for what is due.",
        "not_collectable": "A taxable fee head cannot be paid with a SchoolOS receipt.",
        "partner_differs": "This settlement is from another partner than the financed payment.",
    }

    def __init__(self, reason: str) -> None:
        super().__init__(self.MESSAGES.get(reason, "This settlement does not fit."), code=reason)


# --- gate ---------------------------------------------------------------------------------------


def is_enabled(session: Session) -> bool:
    row = frepo.get_settings(session)
    return bool(row is not None and row.enabled)


def require_enabled(session: Session, ctx: UserContext) -> None:
    c.require_on(session, ctx)
    if not is_enabled(session):
        raise FinancingOff()


# --- settings (FR-FEE-160) -----------------------------------------------------------------------


def _settings_out(session: Session) -> FinancingSettingsOut:
    row = frepo.get_settings(session)
    cfg = config()
    return FinancingSettingsOut(
        enabled=bool(row is not None and row.enabled),
        configured=row is not None,
        catalogue=[
            CatalogueEntryOut(key=p.key, name=p.name, verified=p.verified) for p in cfg.partners
        ],
        settlement_file_verified=cfg.settlement_file.verified,
        version=row.version if row is not None else 0,
        updated_at=row.updated_at if row is not None else None,
    )


def get_settings(session: Session, ctx: UserContext) -> FinancingSettingsOut:
    """The switch and the partner catalogue (``fee.collect``, ``fee.manage``, ``fee.reconcile``
    or ``finance.read``)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)
    return _settings_out(session)


def put_settings(
    session: Session, ctx: UserContext, data: FinancingSettingsIn, *, expected_version: int | None
) -> FinancingSettingsOut:
    """Turn fee financing on or off for the school (``fee.manage``; ``If-Match`` once saved).
    Turning it off keeps every record; only new financed payments and settlements stop."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    row = frepo.get_settings(session, lock=True)
    if row is not None:
        c.check_version(row, expected_version)
    values = {"enabled": data.enabled, "updated_by": ctx.membership_id}
    with db_errors():
        if row is None:
            row = frepo.insert_settings(session, {"id": new_id(), **values})
        else:
            row = frepo.update_settings(session, row.id, values)
    c.record(
        session,
        action="fee.financing.settings_updated",
        resource_type="fee_financing_settings",
        resource_id=row.id,
        summary={"enabled": data.enabled},
    )
    return _settings_out(session)


# --- partners (FR-FEE-161, FR-FEE-162) ------------------------------------------------------------


def _partner_out(row: FinancingPartner) -> PartnerOut:
    spec = config().partner(row.partner_key)
    return PartnerOut(
        id=row.id,
        partner_key=row.partner_key,
        display_name=row.display_name,
        settlement_account_ref=row.settlement_account_ref,
        active=row.active,
        verified=bool(spec and spec.verified),
        version=row.version,
    )


def list_partners(session: Session, ctx: UserContext) -> list[PartnerOut]:
    """The school's financing partners, active first (readers as for the settings)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)
    return [_partner_out(p) for p in frepo.list_partners(session)]


def _check_text(field: str, value: str | None) -> None:
    if value:
        c.refuse_aadhaar(field, value)


def create_partner(session: Session, ctx: UserContext, data: PartnerIn) -> PartnerOut:
    """Add a partner from the catalogue (``fee.manage``). ``other`` needs a typed name; a
    catalogue partner keeps the catalogue name. 422 ``unknown_partner``, ``name_required``,
    ``too_many_partners``; 409 ``partner_exists``. Audited."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    cfg = config()
    spec = cfg.partner(data.partner_key)
    if spec is None:
        raise ValidationFailed([c.error("partner_key", "unknown_partner")])
    if data.partner_key == OTHER:
        if not data.display_name:
            raise ValidationFailed([c.error("display_name", "name_required")])
        name = data.display_name
    else:
        name = spec.name
    _check_text("display_name", name)
    _check_text("settlement_account_ref", data.settlement_account_ref)
    if frepo.count_partners(session) >= cfg.limits.partners_max:
        raise ValidationFailed([c.error("partner_key", "too_many_partners")])
    with db_errors():
        row = frepo.insert_partner(
            session,
            {
                "id": new_id(),
                "partner_key": data.partner_key,
                "display_name": name,
                "settlement_account_ref": data.settlement_account_ref,
                "created_by": ctx.membership_id,
            },
        )
    c.record(
        session,
        action="fee.financing.partner_added",
        resource_type="fee_financing_partner",
        resource_id=row.id,
        summary={"partner_key": row.partner_key},
    )
    return _partner_out(row)


def update_partner(
    session: Session,
    ctx: UserContext,
    partner_id: uuid.UUID,
    data: PartnerPatch,
    *,
    expected_version: int | None,
) -> PartnerOut:
    """Rename (``other`` only), change the settlement account reference or (de)activate a
    partner (``fee.manage``; optional ``If-Match``). An inactive partner gets no new financed
    payments or settlements; its records stay. 422 ``name_fixed``. Audited."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    row = frepo.get_partner(session, partner_id, lock=True)
    if row is None:
        raise NotFound("Partner not found")
    c.check_version(row, expected_version)
    values: dict[str, Any] = {}
    if data.display_name is not None and data.display_name != row.display_name:
        if row.partner_key != OTHER:
            raise ValidationFailed([c.error("display_name", "name_fixed")])
        _check_text("display_name", data.display_name)
        values["display_name"] = data.display_name
    if data.clear_settlement_account_ref:
        values["settlement_account_ref"] = None
    elif data.settlement_account_ref is not None:
        _check_text("settlement_account_ref", data.settlement_account_ref)
        values["settlement_account_ref"] = data.settlement_account_ref
    if data.active is not None:
        values["active"] = data.active
    if not values:
        return _partner_out(row)
    with db_errors():
        row = frepo.update_partner(session, row.id, values)
    c.record(
        session,
        action="fee.financing.partner_updated",
        resource_type="fee_financing_partner",
        resource_id=row.id,
        summary={"fields": sorted(values), "active": row.active},
    )
    return _partner_out(row)


def active_partner(
    session: Session, partner_id: uuid.UUID, *, lock: bool = False
) -> FinancingPartner:
    row = frepo.get_partner(session, partner_id, lock=lock)
    if row is None:
        raise NotFound("Partner not found")
    if not row.active:
        raise Conflict(
            "This partner is switched off. Switch it on in the fee financing settings first.",
            code="partner_inactive",
        )
    return row


# --- financed payments (FR-FEE-163..166) ----------------------------------------------------------


def _alloc_key(item: dict[str, Any]) -> tuple[int, uuid.UUID | None]:
    head = item.get("head_id")
    return int(item["instalment_no"]), uuid.UUID(str(head)) if head else None


def parts_of(row: FinancedPayment) -> list[tuple[int, uuid.UUID | None, Decimal]]:
    return [(*_alloc_key(a), Decimal(str(a["amount"]))) for a in row.allocations]


def check_parts(
    dues: ledger.Dues, parts: Sequence[tuple[int, uuid.UUID | None, Decimal]]
) -> str | None:
    """``None`` when every line is still due for at least its part and collectable; else the
    reason code (``exceeds_due``, ``not_collectable``)."""
    for inst_no, head_id, amount in parts:
        found = dues.line(inst_no, head_id)
        if found is None:
            return "exceeds_due"
        _, line = found
        if not line.collectable:
            return "not_collectable"
        if amount > line.due:
            return "exceeds_due"
    return None


@dataclass(frozen=True, slots=True)
class _Context:
    partners: dict[uuid.UUID, FinancingPartner]
    accounts: dict[uuid.UUID, StudentFeeAccount]
    students: dict[uuid.UUID, StudentSummary]
    receipts: dict[uuid.UUID, Receipt]
    lines: dict[uuid.UUID, SettlementLine]
    names: dict[uuid.UUID, str]
    labels: dict[tuple[uuid.UUID, int, uuid.UUID | None], tuple[str, str]]


def _context(session: Session, ctx: UserContext, rows: Sequence[FinancedPayment]) -> _Context:
    accounts = repo.accounts_by_id(session, {r.account_id for r in rows})
    receipt_ids = {r.receipt_id for r in rows if r.receipt_id is not None}
    labels: dict[tuple[uuid.UUID, int, uuid.UUID | None], tuple[str, str]] = {}
    heads = repo.heads_by_id(session)
    today = c.today(session)
    for account in accounts.values():
        dues = ledger.dues_for(session, account, today)
        for bucket, line in dues.lines:
            labels[(account.id, bucket.instalment_no, bucket.head_id)] = (
                line.label,
                line.head_name or ledger.LATE_FEE_NAME,
            )
    for row in rows:
        for inst_no, head_id, _ in parts_of(row):
            key = (row.account_id, inst_no, head_id)
            if key not in labels:
                head = heads.get(head_id) if head_id else None
                labels[key] = (f"Instalment {inst_no}", head.name if head else ledger.LATE_FEE_NAME)
    return _Context(
        partners=frepo.partners_by_id(session, {r.partner_id for r in rows}),
        accounts=accounts,
        students=students.summaries(session, ctx, {a.student_id for a in accounts.values()}),
        receipts=repo.receipts_by_id(session, receipt_ids),
        lines=frepo.line_of_receipt(session, receipt_ids),
        names=identity.member_display_names(session, {r.requested_by for r in rows}),
        labels=labels,
    )


def _status(row: FinancedPayment, receipt: Receipt | None) -> FinancedStatus:
    if row.status == "settled" and receipt is not None and receipt.status == "cancelled":
        return "clawed_back"
    if row.status == "settled":
        return "settled"
    if row.status == "withdrawn":
        return "withdrawn"
    return "awaiting"


def _financed_out(row: FinancedPayment, x: _Context) -> FinancedPaymentOut:
    account = x.accounts.get(row.account_id)
    student_id = account.student_id if account is not None else uuid.UUID(int=0)
    student = x.students.get(student_id)
    receipt = x.receipts.get(row.receipt_id) if row.receipt_id else None
    line = x.lines.get(row.receipt_id) if row.receipt_id else None
    partner = x.partners.get(row.partner_id)
    return FinancedPaymentOut(
        id=row.id,
        account_id=row.account_id,
        student_id=student_id,
        student_name=student.display_name if student else None,
        admission_no=student.admission_no if student else None,
        class_section=student.class_section if student else None,
        partner_id=row.partner_id,
        partner_name=partner.display_name if partner else "",
        partner_ref=row.partner_ref,
        amount=row.amount,
        allocations=[
            FinancedLineOut(
                instalment_no=inst_no,
                head_id=head_id,
                label=x.labels.get((row.account_id, inst_no, head_id), ("", ""))[0],
                head_name=x.labels.get((row.account_id, inst_no, head_id), ("", ""))[1],
                amount=amount,
            )
            for inst_no, head_id, amount in parts_of(row)
        ],
        status=_status(row, receipt),
        receipt_id=row.receipt_id,
        receipt_number=receipt.receipt_number if receipt else None,
        settled_on=line.settlement_date if line else None,
        received=line.amount if line else None,
        deduction=line.deduction if line else None,
        requested_by_name=x.names.get(row.requested_by),
        requested_at=row.requested_at,
        version=row.version,
    )


def financed_out_many(
    session: Session, ctx: UserContext, rows: Sequence[FinancedPayment]
) -> list[FinancedPaymentOut]:
    x = _context(session, ctx, rows)
    return [_financed_out(r, x) for r in rows]


def _load_financed(session: Session, row_id: uuid.UUID, *, lock: bool = False) -> FinancedPayment:
    row = frepo.get_financed(session, row_id, lock=lock)
    if row is None:
        raise NotFound("Financed payment not found")
    return row


def list_for_account(
    session: Session, ctx: UserContext, account_id: uuid.UUID
) -> list[FinancedPaymentOut]:
    """The account's financed payments, newest first (readers as for the settings)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)
    ledger.load_account(session, account_id)
    return financed_out_many(session, ctx, frepo.financed_of_account(session, account_id))


def list_financed(
    session: Session, ctx: UserContext, *, status: str | None, limit: int
) -> list[FinancedPaymentOut]:
    """The school's financed payments, newest first, optionally of one status (``awaiting``,
    ``settled``, ``withdrawn``)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)
    return financed_out_many(session, ctx, frepo.list_financed(session, status=status, limit=limit))


def get_financed(session: Session, ctx: UserContext, row_id: uuid.UUID) -> FinancedPaymentOut:
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)
    return financed_out_many(session, ctx, [_load_financed(session, row_id)])[0]


def create_financed(
    session: Session, ctx: UserContext, account_id: uuid.UUID, data: FinancedPaymentIn
) -> FinancedPaymentOut:
    """Record that a partner will settle these lines of the account (``fee.collect``). Each line
    must be due now for at least its amount and collectable, and not already on an awaiting
    financed payment. Nothing is posted until the partner settles. 409 ``account_closed``,
    ``partner_inactive``, ``already_financed``, ``head_not_collectable``,
    ``partner_ref_in_use``; 422 for the allocations. Audited."""
    require_enabled(session, ctx)
    c.require_school_wide(ctx, c.COLLECT)
    account = ledger.load_account(session, account_id, lock=True)
    if account.status != "open":
        raise Conflict("This fee account is closed.", code="account_closed")
    partner = active_partner(session, data.partner_id)
    dues = ledger.dues_for(session, account, c.today(session))
    taken = {
        (inst_no, head_id)
        for f in frepo.financed_of_account(session, account.id)
        if f.status == "awaiting"
        for inst_no, head_id, _ in parts_of(f)
    }
    seen: set[tuple[int, uuid.UUID | None]] = set()
    stored: list[dict[str, Any]] = []
    for i, part in enumerate(data.allocations):
        key = (part.instalment_no, part.head_id)
        if key in seen:
            raise ValidationFailed([c.error(f"allocations.{i}", "duplicate")])
        seen.add(key)
        found = dues.line(part.instalment_no, part.head_id)
        if found is None:
            raise ValidationFailed([c.error(f"allocations.{i}", "invalid")])
        _, line = found
        if not line.collectable:
            raise receipts.HeadNotCollectable()
        if part.amount > line.due:
            raise ValidationFailed([c.error(f"allocations.{i}.amount", "above_due")])
        if key in taken:
            raise Conflict(
                "Part of this is already on a financed payment waiting for the partner's "
                "settlement. Withdraw that one first.",
                code="already_financed",
            )
        stored.append(
            {
                "instalment_no": part.instalment_no,
                "head_id": str(part.head_id) if part.head_id else None,
                "amount": f"{part.amount:.2f}",
            }
        )
    amount = total(p.amount for p in data.allocations)
    if amount > c.settings().limits.max_amount:
        raise ValidationFailed([c.error("allocations", "too_large")])
    with db_errors():
        row = frepo.insert_financed(
            session,
            {
                "id": new_id(),
                "account_id": account.id,
                "partner_id": partner.id,
                "partner_ref": data.partner_ref.upper() if data.partner_ref else None,
                "amount": amount,
                "allocations": stored,
                "requested_by": ctx.membership_id,
            },
        )
    c.record(
        session,
        action="fee.financing.financed_recorded",
        resource_type="fee_financed_payment",
        resource_id=row.id,
        summary={
            "account_id": account.id,
            "student_id": account.student_id,
            "partner_id": partner.id,
            "amount": c.money_text(amount),
            "lines": len(stored),
        },
    )
    return financed_out_many(session, ctx, [row])[0]


def withdraw_financed(
    session: Session, ctx: UserContext, row_id: uuid.UUID, data: FinancedWithdrawIn
) -> FinancedPaymentOut:
    """The partner will not settle (loan not approved, paid another way, entered by mistake):
    an awaiting financed payment is withdrawn (``fee.collect``). 409
    ``financed_payment_decided``. Audited."""
    require_enabled(session, ctx)
    c.require_school_wide(ctx, c.COLLECT)
    row = _load_financed(session, row_id, lock=True)
    if row.status != "awaiting":
        raise Conflict(
            "This financed payment is already settled or withdrawn. Reload to see it.",
            code="financed_payment_decided",
        )
    with db_errors():
        row = frepo.update_financed(
            session,
            row.id,
            {"status": "withdrawn", "decided_by": ctx.membership_id, "decided_at": c.now(session)},
        )
    c.record(
        session,
        action="fee.financing.financed_withdrawn",
        resource_type="fee_financed_payment",
        resource_id=row.id,
        summary={"reason_code": data.reason_code, "account_id": row.account_id},
    )
    return financed_out_many(session, ctx, [row])[0]


# --- posting a settlement (FR-FEE-167..170) -------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Fit:
    """What posting a settlement for a financed payment needs, or why it cannot be posted."""

    reason: str | None
    account: StudentFeeAccount | None = None
    dues: ledger.Dues | None = None


def fit(session: Session, financed: FinancedPayment, gross: Decimal, today: dt.date) -> Fit:
    """Whether a settlement of ``gross`` fits ``financed`` now (never forced). The caller locked
    the account and then checked the day (FR-FEE-282)."""
    if gross != financed.amount:
        return Fit("amount_differs")
    account = ledger.load_account(session, financed.account_id)
    if account.status != "open":
        return Fit("account_closed")
    dues = ledger.dues_for(session, account, today)
    reason = check_parts(dues, parts_of(financed))
    if reason is not None:
        return Fit(reason)
    return Fit(None, account, dues)


def post(
    session: Session,
    ctx: UserContext,
    *,
    financed: FinancedPayment,
    partner: FinancingPartner,
    fitted: Fit,
    settlement_date: dt.date,
    reference: str,
    today: dt.date,
) -> Receipt:
    """Write the receipt (mode ``financing``, gap-free number) and settle the financed payment,
    in the caller's transaction. The caller has locked the account, checked the day, called
    :func:`fit` and :func:`close_links`, and inserts the settlement line and the cost entry."""
    assert fitted.account is not None  # noqa: S101 - see fit()
    assert fitted.dues is not None  # noqa: S101
    account = fitted.account
    student = students.summaries(session, ctx, [account.student_id]).get(account.student_id)
    if student is None:
        raise NotFound("Fee account not found")
    collector = identity.member_display_names(session, [ctx.membership_id]).get(ctx.membership_id)
    details = {
        "method": f"{MODE}:{partner.partner_key}",
        "partner_id": str(partner.id),
        "partner": partner.display_name,
        "reference": reference,
        "settlement_date": settlement_date.isoformat(),
    }
    parts = parts_of(financed)
    row = receipts.write_receipt(
        session,
        account=account,
        amount=financed.amount,
        mode=MODE,
        details=details,
        utr=None,
        parts=parts,
        dues=fitted.dues,
        receipt_date=today,
        student=student,
        collected_by=ctx.membership_id,
        collector_name=collector,
        actor_user_id=ctx.user_id,
    )
    with db_errors():
        frepo.update_financed(
            session,
            financed.id,
            {
                "status": "settled",
                "receipt_id": row.id,
                "decided_by": ctx.membership_id,
                "decided_at": c.now(session),
            },
        )
    return row


def close_links(session: Session, ctx: UserContext, financed: FinancedPayment) -> None:
    """Close the open payment links on the lines a settlement is about to pay (FR-PAY-006).
    Called for every settlement of the transaction before its first receipt (FR-FEE-282)."""
    links.close_overlapping(
        session,
        financed.account_id,
        {p[0] for p in parts_of(financed)},
        cancelled_by=ctx.membership_id,
    )


def record_cost(
    session: Session, ctx: UserContext, line: SettlementLine, receipt: Receipt, today: dt.date
) -> None:
    """The partner's fee or subvention as the school's financing cost (FR-FEE-169)."""
    if line.deduction <= ZERO:
        return
    with db_errors():
        frepo.insert_cost(
            session,
            {
                "id": new_id(),
                "line_id": line.id,
                "receipt_id": receipt.id,
                "partner_id": line.partner_id,
                "entry_kind": "subvention",
                "amount": line.deduction,
                "entry_date": today,
                "posted_by": ctx.membership_id,
            },
        )


def audit_settled(
    session: Session, line: SettlementLine, receipt: Receipt, financed: FinancedPayment
) -> None:
    c.record(
        session,
        action="fee.financing.settled",
        resource_type="fee_financed_payment",
        resource_id=financed.id,
        summary={
            "line_id": line.id,
            "receipt_number": receipt.receipt_number,
            "partner_id": line.partner_id,
            "amount": c.money_text(line.gross_amount),
            "deduction": c.money_text(line.deduction),
        },
    )


def settle_manually(
    session: Session, ctx: UserContext, row_id: uuid.UUID, data: ManualSettlementIn
) -> FinancedPaymentOut:
    """Record the partner's settlement of one financed payment from its report or advice
    (``fee.reconcile``): a ``manual`` settlement line and the receipt, in one transaction.
    The settled amount plus the partner's fee must equal the financed amount and every line must
    still be due (409 ``amount_differs``, ``exceeds_due``, ``not_collectable``,
    ``account_closed``; never forced). 409 ``settlement_recorded`` for a reference already
    recorded, ``financed_payment_decided``, ``day_closed``; 422 ``in_future``."""
    require_enabled(session, ctx)
    c.require_school_wide(ctx, c.RECONCILE)
    frepo.lock_settlements(session)
    financed = _load_financed(session, row_id, lock=True)
    if financed.status != "awaiting":
        raise Conflict(
            "This financed payment is already settled or withdrawn. Reload to see it.",
            code="financed_payment_decided",
        )
    partner = active_partner(session, financed.partner_id)
    today = c.today(session)
    if data.settlement_date > today:
        raise ValidationFailed([c.error("settlement_date", "in_future")])
    reference = data.reference.upper()
    if frepo.known_references(session, partner.id, [reference]):
        raise Conflict(
            "This settlement reference of the partner is already recorded.",
            code="settlement_recorded",
        )
    gross = data.amount + data.deduction
    ledger.load_account(session, financed.account_id, lock=True)  # before the day (FR-FEE-282)
    c.ensure_day_open(session, today)
    fitted = fit(session, financed, gross, today)
    if fitted.reason is not None:
        raise SettlementMismatch(fitted.reason)
    close_links(session, ctx, financed)
    receipt = post(
        session,
        ctx,
        financed=financed,
        partner=partner,
        fitted=fitted,
        settlement_date=data.settlement_date,
        reference=reference,
        today=today,
    )
    with db_errors():
        imported = frepo.insert_import(
            session,
            {
                "id": new_id(),
                "partner_id": partner.id,
                "source": "manual",
                "line_count": 1,
                "posted_count": 1,
                "review_count": 0,
                "duplicate_count": 0,
                "imported_by": ctx.membership_id,
            },
        )
        line = frepo.insert_line(
            session,
            {
                "id": new_id(),
                "import_id": imported.id,
                "partner_id": partner.id,
                "line_no": 1,
                "settlement_date": data.settlement_date,
                "reference": reference,
                "partner_student_ref": financed.partner_ref,
                "amount": data.amount,
                "deduction": data.deduction,
                "status": "posted",
                "financed_payment_id": financed.id,
                "receipt_id": receipt.id,
            },
        )
    record_cost(session, ctx, line, receipt, today)
    audit_settled(session, line, receipt, financed)
    log.info("fees.financing_settled", resource_id=financed.id)
    return get_financed(session, ctx, financed.id)


# --- clawback (FR-FEE-172) -----------------------------------------------------------------------


def clawback(
    session: Session, ctx: UserContext, row_id: uuid.UUID, data: ClawbackIn
) -> CancellationOut:
    """The partner took the settlement back (``fee.reconcile``): a ``financing_clawback``
    cancellation request is raised on the receipt through the existing maker-checker (another
    holder of ``fee.receipt.cancel`` decides; the ledger and the financing cost change only when
    it is approved). 409 ``not_settled``, ``receipt_cancelled``, ``receipt_has_refunds``."""
    require_enabled(session, ctx)
    c.require_school_wide(ctx, c.RECONCILE)
    financed = _load_financed(session, row_id, lock=True)
    if financed.status != "settled" or financed.receipt_id is None:
        raise Conflict("Only a settled financed payment can be clawed back.", code="not_settled")
    out = approvals.request_cancellation(
        session,
        ctx,
        financed.receipt_id,
        CancellationRequest(reason_code=CLAWBACK_REASON, reason=data.reason),
    )
    c.record(
        session,
        action="fee.financing.clawback_requested",
        resource_type="fee_financed_payment",
        resource_id=financed.id,
        summary={"cancellation_id": out.id, "receipt_id": financed.receipt_id},
    )
    return out


# --- reads for other parts of the module ----------------------------------------------------------


def deductions_of_receipts(
    session: Session, receipt_ids: Sequence[uuid.UUID]
) -> tuple[dict[uuid.UUID, Decimal], dict[uuid.UUID, Decimal]]:
    """``(subvention per receipt, reversal per receipt)`` (positive amounts) for the Tally feed."""
    cost: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    back: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for e in frepo.costs_of_receipts(session, receipt_ids):
        if e.entry_kind == "subvention":
            cost[e.receipt_id] += e.amount
        else:
            back[e.receipt_id] -= e.amount
    return dict(cost), dict(back)


__all__ = [
    "CLAWBACK_REASON",
    "MODE",
    "FinancingOff",
    "SettlementMismatch",
    "active_partner",
    "audit_settled",
    "check_parts",
    "clawback",
    "close_links",
    "config",
    "create_financed",
    "create_partner",
    "deductions_of_receipts",
    "fit",
    "get_financed",
    "get_settings",
    "is_enabled",
    "list_financed",
    "list_for_account",
    "list_partners",
    "parts_of",
    "post",
    "put_settings",
    "record_cost",
    "require_enabled",
    "settle_manually",
    "update_partner",
    "withdraw_financed",
]
