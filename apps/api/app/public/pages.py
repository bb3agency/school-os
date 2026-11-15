"""Parent page content (wave R2-3H; ADR-0046 decisions 2, 5 and 9; FR-PUB-007..009, FR-PAY-005;
US-2401..US-2405).

Assemblers for ``/public/links/current/*`` (``app.public.api``). Each one runs in the link's
school's ``tenant_session`` (RLS) on a handle already re-read by
:func:`app.public.service.load_handle`, and reads ONLY through other modules' public services:
``circulars.service`` (the notice), ``fees.service`` (receipt, dues, payment links, UPI),
``students.service`` (the guardian's links, the child's first name and class, the guardian's
language), ``messaging.service`` (the opt-in state, the office phone, the closure page) and
``academics.service`` (an approved report card and its PDF; FR-PUB-018).

The page shows exactly ADR-0046 decision 2 for its kind; every response is an explicit allowlist
(``app.public.schemas``). Anything that does not open a page raises
:class:`app.public.guards.PublicNotFound`, the same 404 as an unknown key, so a caller learns
nothing about a school, a child or a guardian:

- the handle's ``target_type`` is not the one of its kind (``PARENT_TARGET_TYPES``);
- receipt, dues and opt-in links without a guardian, or whose guardian is no longer linked to
  the receipt's or account's student (BOLA across guardians; FR-PUB-007);
- a notice that is not approved, an unknown receipt, a closed account, fees switched off (dues),
  WhatsApp messages not offered here (opt-in).

Nothing here logs a name, amount, phone or key (invariant 5); audit events are written by the
owning services (``notice.downloaded``, ``fee.receipt.downloaded``, ``fee.payment_link.created``,
``guardian.updated``) in the same transaction.
"""

from __future__ import annotations

import uuid
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.circulars import service as circulars
from app.core.errors import DomainError
from app.core.languages import Language
from app.fees import service as fees
from app.messaging import service as messaging
from app.public.config import PARENT_TARGET_TYPES, ParentKind, is_parent_kind, rules
from app.public.guards import PublicNotFound
from app.public.schemas import (
    LanguageChoice,
    ParentAutopayInstalmentOut,
    ParentAutopayOut,
    ParentAutopayStartOut,
    ParentAutopayStopOut,
    ParentClosureOut,
    ParentDocumentLinkOut,
    ParentDocumentPreparingOut,
    ParentDueInstalmentOut,
    ParentDuesOut,
    ParentEarlierYearOut,
    ParentNoticeOut,
    ParentOptinCategoryOut,
    ParentOptinOut,
    ParentPaymentStatusOut,
    ParentPayOut,
    ParentReceiptLineOut,
    ParentReceiptOut,
    ParentReportCardOut,
    ParentTaxCertificateOut,
    ParentUpiOut,
)
from app.public.service import HandleView
from app.students import service as students
from app.tenancy import service as tenancy


class PaymentLinkRefused(DomainError):
    """The provider answered with a link outside ``pay_redirect_hosts`` (fail closed)."""

    status, code, title = 502, "payment_link_failed", "The payment page could not be opened"


def target(handle: HandleView, kind: ParentKind) -> uuid.UUID:
    """The handle's target id when it is a ``kind`` link pointing at the right type, else 404."""
    if handle.kind != kind or not is_parent_kind(handle.kind):
        raise PublicNotFound()
    if handle.target_type != PARENT_TARGET_TYPES[kind]:
        raise PublicNotFound()
    return handle.target_id


def _guardian_of(session: Session, handle: HandleView, student_id: uuid.UUID) -> uuid.UUID:
    """The link's guardian, still linked to ``student_id`` (else 404)."""
    guardian_id = handle.guardian_id
    if guardian_id is None:
        raise PublicNotFound()
    if student_id not in students.guardian_student_ids(session, guardian_id):
        raise PublicNotFound()
    return guardian_id


# --- notice -------------------------------------------------------------------------------------


def notice(session: Session, handle: HandleView, language: Language) -> ParentNoticeOut:
    found = circulars.parent_notice(session, target(handle, "parent_notice"), language)
    if found is None:
        raise PublicNotFound()
    return ParentNoticeOut(
        title=found.title, body=found.body, date=found.approved_on, has_pdf=found.pdf_available
    )


# --- receipt ------------------------------------------------------------------------------------


def _receipt(session: Session, handle: HandleView) -> fees.ParentReceipt:
    found = fees.parent_receipt(session, target(handle, "parent_receipt"))
    if found is None:
        raise PublicNotFound()
    _guardian_of(session, handle, found.student_id)
    return found


def _tax_certificate(session: Session, student_id: uuid.UUID) -> ParentTaxCertificateOut | None:
    """FM-06 (FR-FEE-057): the "Tax certificate" button of the child's receipt or dues page."""
    found = fees.parent_tax_certificate(session, student_id)
    if found is None:
        return None
    return ParentTaxCertificateOut(financial_year=found.financial_year, issued=found.issued)


def receipt(session: Session, handle: HandleView) -> ParentReceiptOut:
    found = _receipt(session, handle)
    return ParentReceiptOut(
        receipt_number=found.receipt_number,
        receipt_date=found.receipt_date,
        student_name=found.student_name,
        class_section=found.class_section,
        admission_no=found.admission_no,
        lines=[
            ParentReceiptLineOut(label=x.label, head_name=x.head_name, amount=x.amount)
            for x in found.lines
        ],
        amount=found.amount,
        amount_in_words=found.amount_in_words,
        mode=found.mode,
        cancelled_on=found.cancelled_on,
        has_pdf=found.pdf_ready,
        tax_certificate=_tax_certificate(session, found.student_id),
        financing_partner=found.financing_partner,
    )


# --- dues and paying ----------------------------------------------------------------------------


def _account(session: Session, handle: HandleView) -> tuple[uuid.UUID, uuid.UUID]:
    """``(account id, student id)`` of a dues link whose guardian is still the child's."""
    account_id = target(handle, "parent_dues")
    student_id = fees.parent_account_student(session, account_id)
    if student_id is None:
        raise PublicNotFound()
    _guardian_of(session, handle, student_id)
    return account_id, student_id


def dues(session: Session, handle: HandleView) -> ParentDuesOut:
    account_id, student_id = _account(session, handle)
    found = fees.parent_dues(session, account_id)
    child = students.parent_page_child(session, student_id)
    if found is None or child is None:
        raise PublicNotFound()
    upi = fees.parent_upi_qr(session)
    return ParentDuesOut(
        child_first_name=child.first_name,
        class_name=child.class_name,
        as_of=found.as_of,
        earlier_years=[ParentEarlierYearOut(label=e.label, due=e.due) for e in found.earlier_years],
        instalments=[
            ParentDueInstalmentOut(
                instalment_no=i.instalment_no,
                label=i.label,
                due_on=i.due_on,
                due=i.due,
                late_fee=i.late_fee,
                overdue=i.overdue,
            )
            for i in found.instalments
        ],
        total_due=found.total_due,
        late_fee_total=found.late_fee_total,
        sponsored_total=found.sponsored_total,
        pay_online=bool(found.instalments) and fees.payments_connected(session),
        upi=ParentUpiOut(payee_name=upi[0], upi_id=upi[1], qr_svg=upi[2]) if upi else None,
        office_phone=messaging.office_phone(session),
        tax_certificate=_tax_certificate(session, student_id),
    )


def pay(session: Session, handle: HandleView, instalments: list[int]) -> ParentPayOut:
    """Create or reuse the payment link for the ticked instalments (ADR-0046 decision 9).
    ``reused`` tells the route not to spend the ``public_pay`` budget. Errors from
    ``fees.service`` pass through (409 ``payments_not_connected``, ``nothing_due``,
    ``too_many_links``; 422 ``instalments``; 502 ``payment_link_failed``); fees switched off is
    the uniform 404."""
    account_id, _ = _account(session, handle)
    if fees.parent_dues(session, account_id) is None:
        raise PublicNotFound()
    made = fees.parent_pay(session, account_id, instalments, public_handle_id=handle.handle_id)
    parts = urlsplit(made.link.short_url)
    if parts.scheme != "https" or not rules().pay_redirect_allowed(parts.hostname):
        raise PaymentLinkRefused()
    return ParentPayOut(
        redirect_url=made.link.short_url, amount=made.link.amount, reused=made.reused
    )


def payment(session: Session, handle: HandleView, intent_ref: str | None) -> ParentPaymentStatusOut:
    """The status of the payment link Razorpay returned from (``intent_ref`` = its reference,
    the intent id as 32 hex characters), else of the newest link this dues link made."""
    account_id, _ = _account(session, handle)
    intent_id: uuid.UUID | None = None
    if intent_ref is not None:
        try:
            intent_id = uuid.UUID(hex=intent_ref)
        except ValueError:
            raise PublicNotFound() from None
    found = fees.parent_payment(
        session, account_id, intent_id=intent_id, public_handle_id=handle.handle_id
    )
    if found is None:
        raise PublicNotFound()
    status = found.status
    if status not in ("created", "paid", "expired", "cancelled", "failed"):  # pragma: no cover
        raise PublicNotFound()
    return ParentPaymentStatusOut(
        status=status,
        amount=found.amount,
        receipt_issued=found.receipt_issued,
    )


# --- UPI Autopay (ADR-0064 amends ADR-0046; FR-FEE-182..184, FR-FEE-191) ----------------------


def _autopay_account(session: Session, handle: HandleView) -> tuple[uuid.UUID, uuid.UUID]:
    """``(account id, guardian id)`` of an Autopay link whose guardian is still the child's."""
    account_id = target(handle, "parent_autopay")
    student_id = fees.parent_account_student(session, account_id)
    if student_id is None:
        raise PublicNotFound()
    return account_id, _guardian_of(session, handle, student_id)


def autopay(session: Session, handle: HandleView) -> ParentAutopayOut:
    """The Autopay page: 404 while fees or the school's Autopay switch are off."""
    account_id, _ = _autopay_account(session, handle)
    found = fees.parent_autopay(session, account_id)
    if found is None:
        raise PublicNotFound()
    child = students.parent_page_child(session, found.student_id)
    if child is None:
        raise PublicNotFound()
    return ParentAutopayOut(
        child_first_name=child.first_name,
        class_name=child.class_name,
        status=found.status or "none",
        limit=found.limit,
        notice_hours=found.notice_hours,
        notify_days_before_due=found.notify_days_before_due,
        upcoming=[
            ParentAutopayInstalmentOut(
                instalment_no=i.instalment_no, label=i.label, due_on=i.due_on, amount=i.amount
            )
            for i in found.upcoming
        ],
        can_start=found.can_start,
        can_stop=found.can_stop,
        office_phone=messaging.office_phone(session),
    )


def autopay_start(session: Session, handle: HandleView) -> ParentAutopayStartOut:
    """Start (or reuse while open) the mandate on the school's own provider account
    (ADR-0064 decision 6): a parent write, behind the school switch. Errors from
    ``fees.service`` pass through (409 ``autopay_off``, ``autopay_mandate_exists``,
    ``nothing_due``, ``payments_not_connected``; 502 ``autopay_link_failed``); the provider's
    page must be on ``pay_redirect_hosts`` (else 502 ``payment_link_failed``)."""
    account_id, guardian_id = _autopay_account(session, handle)
    if fees.parent_autopay(session, account_id) is None:
        raise PublicNotFound()
    made = fees.parent_autopay_start(
        session, account_id, guardian_id=guardian_id, public_handle_id=handle.handle_id
    )
    parts = urlsplit(made.redirect_url)
    if parts.scheme != "https" or not rules().pay_redirect_allowed(parts.hostname):
        raise PaymentLinkRefused()
    return ParentAutopayStartOut(redirect_url=made.redirect_url, reused=made.reused)


def autopay_stop(session: Session, handle: HandleView) -> ParentAutopayStopOut:
    """The parent stops Autopay (RBI: the payer may withdraw a mandate at any time); 404 when
    there is nothing to stop."""
    account_id, _ = _autopay_account(session, handle)
    if fees.parent_autopay(session, account_id) is None:
        raise PublicNotFound()
    fees.parent_autopay_stop(session, account_id)
    return ParentAutopayStopOut(status="cancelled")


# --- documents ----------------------------------------------------------------------------------


def document(
    session: Session, handle: HandleView
) -> ParentDocumentLinkOut | ParentDocumentPreparingOut:
    """The notice's or receipt's PDF (presigned, at most 5 minutes), else 404. A notice whose
    stored render expired answers "being prepared" while the worker renders it again (D71)."""
    found: tuple[object, object] | None
    if handle.kind == "parent_notice":
        notice_pdf = circulars.parent_notice_pdf(session, target(handle, "parent_notice"))
        if notice_pdf == circulars.PDF_PREPARING:
            return ParentDocumentPreparingOut(
                status="preparing", retry_after_s=rules().document_retry_after_s
            )
        if isinstance(notice_pdf, circulars.PdfCoolingDown):
            # A failed render cools down (AZ-02): the time left, nothing queued.
            return ParentDocumentPreparingOut(
                status="preparing", retry_after_s=notice_pdf.retry_after_s
            )
        found = None if isinstance(notice_pdf, str) else notice_pdf
    elif handle.kind == "parent_receipt":
        _receipt(session, handle)
        found = fees.parent_receipt_pdf(session, target(handle, "parent_receipt"))
    elif handle.kind == "parent_report_card":
        card_id = _report_card(session, handle).card_id
        found = academics.parent_report_card_pdf(session, card_id)
    else:
        raise PublicNotFound()
    if found is None:
        raise PublicNotFound()
    url, expires_at = found
    return ParentDocumentLinkOut.model_validate({"url": url, "expires_at": expires_at})


def tax_certificate(
    session: Session, handle: HandleView
) -> ParentDocumentLinkOut | ParentDocumentPreparingOut:
    """FM-06 (FR-FEE-058): the PDF of the child's latest issued tuition fee certificate of the
    button's financial year, from a receipt or dues link (presigned, at most 5 minutes). A read:
    nothing is issued here. 404 when none is issued (or fees are off); 202 ``preparing`` while
    the worker makes the PDF."""
    if handle.kind == "parent_receipt":
        student_id = _receipt(session, handle).student_id
    elif handle.kind == "parent_dues":
        _, student_id = _account(session, handle)
    else:
        raise PublicNotFound()
    found = fees.parent_tax_certificate_pdf(session, student_id)
    if found == fees.TAX_CERTIFICATE_PREPARING:
        return ParentDocumentPreparingOut(
            status="preparing", retry_after_s=rules().document_retry_after_s
        )
    if found is None or isinstance(found, str):
        raise PublicNotFound()
    url, expires_at = found
    return ParentDocumentLinkOut.model_validate({"url": url, "expires_at": expires_at})


# --- opt-in -------------------------------------------------------------------------------------


def _optin_guardian(handle: HandleView) -> uuid.UUID:
    guardian_id = target(handle, "parent_optin")
    if handle.guardian_id is None or handle.guardian_id != guardian_id:
        raise PublicNotFound()
    return guardian_id


def optin(session: Session, handle: HandleView) -> ParentOptinOut:
    guardian_id = _optin_guardian(handle)
    states = messaging.parent_optin_state(session, guardian_id)
    if states is None:
        raise PublicNotFound()
    own = students.guardian_language(session, guardian_id)
    return ParentOptinOut(
        categories=[
            ParentOptinCategoryOut.model_validate(
                {
                    "category": s.category,
                    "status": s.status,
                    "stopped_by_parent": s.stopped_by_parent,
                }
            )
            for s in states
        ],
        language_choice=own if own is not None else "school",
        school_language=tenancy.parent_language(session),
    )


def closure(session: Session, handle: HandleView, language: Language) -> ParentClosureOut:
    """FP-02 follow-up (FR-PUB-013): the closure message's read-only page: dates, the reason
    phrase in ``language``, the principal's order text and the reopening date (once sent).
    404 for a link without a guardian, another target type, or a closure that is gone (the
    13-month retention) or while WhatsApp messages are not offered here."""
    closure_id = target(handle, "parent_closure")
    if handle.guardian_id is None:
        raise PublicNotFound()
    page = messaging.closure_page(session, closure_id, language)
    if page is None:
        raise PublicNotFound()
    return ParentClosureOut(
        closed_from=page.closed_from,
        closed_to=page.closed_to,
        reason=page.reason,
        notice_text=page.notice_text,
        reopens_on=page.reopens_on,
    )


# --- report card (ADR-0046 amendment of 2026-11-15; FR-PUB-017..FR-PUB-022) -------------------


def _report_card(session: Session, handle: HandleView) -> academics.ParentReportCard:
    """The link's card while it can be shown (approved, this generation, the school's switch on)
    and its guardian is still linked to the card's student; else the uniform 404."""
    found = academics.parent_report_card(session, target(handle, "parent_report_card"))
    if found is None:
        raise PublicNotFound()
    _guardian_of(session, handle, found.student_id)
    return found


def report_card(session: Session, handle: HandleView) -> ParentReportCardOut:
    """The approved report card, read-only (FR-PUB-018): exactly what is printed on it without
    a rank, the admission number, a guardian or another child. Views are counted on the link
    (the first one audited ``public.link.viewed``), never with a name or number."""
    found = _report_card(session, handle)
    return ParentReportCardOut.model_validate(found.page)


def set_language(session: Session, handle: HandleView, choice: LanguageChoice) -> ParentOptinOut:
    """The parent's message language (ADR-0044 decision 4; FR-LANG-003). Never processed while
    the school is suspended (owner decision D31: the guard's resolver already refuses an opt-in
    link of a suspended school)."""
    guardian_id = _optin_guardian(handle)
    if messaging.parent_optin_state(session, guardian_id) is None:
        raise PublicNotFound()
    language: Language | None = None if choice == "school" else choice
    students.set_guardian_language_from_parent_page(
        session, guardian_id, language, handle_id=handle.handle_id
    )
    return optin(session, handle)


__all__ = [
    "PaymentLinkRefused",
    "autopay",
    "autopay_start",
    "autopay_stop",
    "closure",
    "document",
    "dues",
    "notice",
    "optin",
    "pay",
    "payment",
    "receipt",
    "report_card",
    "set_language",
    "target",
    "tax_certificate",
]
