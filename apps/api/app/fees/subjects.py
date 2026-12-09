"""Data-principal access report contribution of the fees module (R3-1A; FR-DPDP-009,
ADR-0048 decision 6, PRV-031).

For a student: each fee account (plan, year, charged, concessions, paid, refunded, balance),
the receipts (number, date, amount, mode, status), concessions and refunds, under
``financial_records``; the number of bank statement lines matched to the student's receipts
under ``bank_statements`` (a count only, never the bank's narration).

Cheques (FR-QA5-105): for each cheque receipt what the school recorded about the cheque (taken to
the bank, cleared, returned by the bank, with the dates; FR-FEE-131..137).

Left out on purpose: reasons and decision notes (staff free text), cheque/bank/UTR details of
``mode_details``, receipt and voucher content and hashes, payment link URLs, and the payment
provider's raw notices (``provider_inboxes``): they carry no student reference other than inside
the encrypted payload, so nothing is matched to a student and the class is omitted.

UPI Autopay (ADR-0064) under ``autopay_mandates``: for a student, each mandate (code, status,
started, ended, limit) and each debit request (instalment, due date, amount, status); for a
guardian, the mandates that guardian started from an Autopay link (code, status, started,
ended). No UPI ID, bank or provider id (none is stored).

FM-11 sponsorships under ``financial_records``: sponsor name and type, the approved share and its
status (no reasons or notes).

FM-09 follow-ups under ``fee_followups``: each entry's date, what the school did, the outcome,
the promise and the pause (never the note or who recorded it; ADR-0073).

Sibling concessions made from the school's rule under ``financial_records`` (F14, lead decision
D101): when it was requested, the position the rule gave the child, how many children were
counted and whether it was ended; never a sibling's name or id (their own data).

A guardian otherwise: the schema records no payer guardian on receipts or payments, so there is
no other fee section. Fee records are kept for the school's accounts: this module never erases.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.report_format import (
    EMPTY,
    cap_rows,
    fmt_count,
    fmt_date,
    fmt_money,
    fmt_text,
    humanise,
)
from app.core.subjects import MAX_SECTION_ROWS, ReportSection, Subject
from app.fees import _common as c
from app.fees import autopay_repository as autopay_repo
from app.fees import bank_matching_repository as bank_repo
from app.fees import financing_repository as frepo
from app.fees import followups, ledger
from app.fees import repository as repo
from app.fees import sibling_repository as sibrepo
from app.fees import sponsor_repository as srepo
from app.fees import upi_repository as upi_repo
from app.fees.models import StudentFeeAccount
from app.tenancy import service as tenancy

FINANCIAL = "financial_records"
BANK = "bank_statements"
AUTOPAY = "autopay_mandates"

_MODES = {
    "cash": "Cash",
    "cheque": "Cheque",
    "bank_transfer": "Bank transfer",
    "upi_qr": "UPI",
    "card": "Card machine",
    "razorpay": "Online payment",
    "financing": "Financing partner",
    "original_method": "Original payment method",
}


def _mode(code: str | None) -> str:
    return _MODES.get(code or "", humanise(code))


def _accounts_section(session: Session, accounts: list[StudentFeeAccount]) -> ReportSection:
    plans = repo.plans_by_id(session, {a.plan_id for a in accounts})
    years = {y.id: y.label for y in tenancy.list_academic_years(session)}
    dues = ledger.dues_of(session, accounts, c.today(session))
    ordered = sorted(accounts, key=lambda a: (a.created_at, a.id), reverse=True)
    rows = []
    for a in ordered:
        totals = dues[a.id].totals()
        plan = plans.get(a.plan_id)
        rows.append(
            (
                fmt_text(years.get(a.academic_year_id)),
                fmt_text(plan.name if plan is not None else None),
                humanise(a.status),
                fmt_money(totals.charged + totals.late_fees + totals.adjustments),
                fmt_money(totals.concessions),
                fmt_money(totals.paid),
                fmt_money(totals.refunded),
                fmt_money(totals.balance),
            )
        )
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=FINANCIAL,
        title="Fee accounts",
        columns=(
            "Academic year",
            "Fee plan",
            "Status",
            "Total charged",
            "Concessions",
            "Paid",
            "Refunded",
            "Balance",
        ),
        rows=tuple(kept),
        note=note,
    )


def _receipts_section(session: Session, account_ids: list[uuid.UUID]) -> ReportSection | None:
    receipts, total = repo.receipts_of_accounts(session, account_ids, limit=MAX_SECTION_ROWS)
    if total == 0:
        return None
    rows = [
        (
            fmt_text(r.receipt_number),
            fmt_date(r.receipt_date),
            fmt_money(r.amount),
            _mode(r.mode),
            humanise(r.status),
        )
        for r in receipts
    ]
    kept, note = cap_rows(rows, total)
    return ReportSection(
        class_key=FINANCIAL,
        title="Fee receipts",
        columns=("Receipt number", "Date", "Amount", "Mode", "Status"),
        rows=tuple(kept),
        note=note,
    )


_CHEQUE_STATUS = {
    "received": "Received at the office",
    "deposited": "Taken to the bank",
    "cleared": "Cleared",
    "returned": "Returned by the bank",
}


def _cheques_section(session: Session, account_ids: list[uuid.UUID]) -> ReportSection | None:
    """FR-QA5-105: what the school recorded about each cheque the family paid with (taken to the
    bank, cleared, returned; FR-FEE-131..137). Never the cheque number, bank or payer (mode
    details stay out, as above)."""
    receipts, _ = repo.receipts_of_accounts(session, account_ids, limit=MAX_SECTION_ROWS)
    cheques = [r for r in receipts if r.mode == "cheque"]
    if not cheques:
        return None
    events = bank_repo.events_of(session, [r.id for r in cheques])
    rows = []
    for r in cheques:
        by = {e.status: e.event_date for e in events.get(r.id, [])}
        status = "received"
        for key in ("deposited", "cleared", "returned"):
            if key in by:
                status = key
        rows.append(
            (
                fmt_text(r.receipt_number),
                _CHEQUE_STATUS[status],
                fmt_date(by.get("deposited")),
                fmt_date(by.get("cleared")),
                fmt_date(by.get("returned")),
            )
        )
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=FINANCIAL,
        title="Cheques",
        columns=("Receipt number", "Status", "Deposited on", "Cleared on", "Returned on"),
        rows=tuple(kept),
        note=note,
    )


def _concessions_section(session: Session, account_ids: list[uuid.UUID]) -> ReportSection | None:
    found = repo.concessions_of_accounts(session, account_ids)
    if not found:
        return None
    rows = [
        (
            humanise(x.concession_type),
            f"{x.value.normalize():f}%" if x.basis == "percent" else fmt_money(x.value),
            fmt_money(x.total_amount) if x.total_amount is not None else EMPTY,
            fmt_date(x.requested_at),
            humanise(x.status),
        )
        for x in found
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=FINANCIAL,
        title="Fee concessions",
        columns=("Concession", "Value", "Total amount", "Requested on", "Status"),
        rows=tuple(kept),
        note=note,
    )


def _refunds_section(session: Session, account_ids: list[uuid.UUID]) -> ReportSection | None:
    found = repo.refunds_of_accounts(session, account_ids)
    if not found:
        return None
    rows = [
        (
            fmt_text(x.voucher_number),
            fmt_date(x.voucher_date or x.requested_at),
            fmt_money(x.amount),
            _mode(x.mode),
            humanise(x.status),
        )
        for x in found
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=FINANCIAL,
        title="Fee refunds",
        columns=("Voucher number", "Date", "Amount", "Mode", "Status"),
        rows=tuple(kept),
        note=note,
    )


def _mandate_rows(mandates: list[Any]) -> list[tuple[str, ...]]:
    return [
        (
            fmt_text(m.mandate_code),
            humanise(m.status),
            fmt_date(m.created_at),
            fmt_date(m.cancelled_at) if m.cancelled_at else EMPTY,
            fmt_money(m.max_amount),
        )
        for m in mandates
    ]


_MANDATE_COLUMNS = ("Mandate", "Status", "Started on", "Ended on", "Most per debit")


def _autopay_sections(session: Session, account_ids: list[uuid.UUID]) -> list[ReportSection]:
    mandates = autopay_repo.mandates_of_accounts(session, account_ids)
    if not mandates:
        return []
    kept, note = cap_rows(_mandate_rows(mandates))
    out = [
        ReportSection(
            class_key=AUTOPAY,
            title="UPI Autopay mandates",
            columns=_MANDATE_COLUMNS,
            rows=tuple(kept),
            note=note,
        )
    ]
    debits = autopay_repo.account_debits(session, account_ids)
    if debits:
        rows = [
            (
                fmt_count(d.instalment_no),
                fmt_date(d.due_on),
                fmt_money(d.amount),
                humanise(d.status),
            )
            for d in debits
        ]
        kept, note = cap_rows(rows)
        out.append(
            ReportSection(
                class_key=AUTOPAY,
                title="UPI Autopay debit requests",
                columns=("Instalment", "Due on", "Amount", "Status"),
                rows=tuple(kept),
                note=note,
            )
        )
    return out


def _guardian_report(session: Session, guardian_id: uuid.UUID) -> list[ReportSection]:
    mandates = autopay_repo.mandates_of_guardian(session, guardian_id)
    if not mandates:
        return []
    kept, note = cap_rows(_mandate_rows(mandates))
    return [
        ReportSection(
            class_key=AUTOPAY,
            title="UPI Autopay mandates started by this guardian",
            columns=_MANDATE_COLUMNS,
            rows=tuple(kept),
            note=note,
        )
    ]


def _financing_section(session: Session, account_ids: list[uuid.UUID]) -> ReportSection | None:
    """ADR-0063 (FR-FEE-179): fees a financing partner settled or is to settle for the student:
    partner, amount, status and the receipt. The partner's loan and EMI schedule are the
    partner's own records; SchoolOS holds none of them and shares nothing with the partner."""
    found = frepo.financed_of_accounts(session, account_ids)
    if not found:
        return None
    partners = frepo.partners_by_id(session, {f.partner_id for f in found})
    numbers = {
        r.id: r
        for r in repo.receipts_by_id(
            session, {f.receipt_id for f in found if f.receipt_id is not None}
        ).values()
    }
    rows = []
    for f in found:
        receipt = numbers.get(f.receipt_id) if f.receipt_id else None
        status = f.status
        if receipt is not None and receipt.status == "cancelled":
            status = "clawed_back"
        partner = partners.get(f.partner_id)
        rows.append(
            (
                fmt_text(partner.display_name if partner else None),
                fmt_money(f.amount),
                fmt_date(f.requested_at),
                humanise(status),
                fmt_text(receipt.receipt_number if receipt else None),
            )
        )
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=FINANCIAL,
        title="Fees paid through a financing partner",
        columns=("Partner", "Amount", "Recorded on", "Status", "Receipt number"),
        rows=tuple(kept),
        note=note
        or "The parent repays the partner; the loan and its EMI schedule are the partner's "
        "records, not the school's.",
    )


def _sponsorships_section(session: Session, account_ids: list[uuid.UUID]) -> ReportSection | None:
    """FM-11 (FR-FEE-224): sponsors who pay or paid part of the student's fees: sponsor, type,
    the approved share and status. Reasons and decision notes are staff free text (left out)."""
    found = srepo.sponsorships_of_accounts(session, account_ids)
    if not found:
        return None
    sponsors = srepo.sponsors_by_id(session, {f.sponsor_id for f in found})
    rows = []
    for f in found:
        sponsor = sponsors.get(f.sponsor_id)
        rows.append(
            (
                fmt_text(sponsor.name if sponsor else None),
                humanise(sponsor.sponsor_type if sponsor else None),
                fmt_money(f.total_amount) if f.total_amount is not None else EMPTY,
                fmt_date(f.requested_at),
                humanise(f.status),
            )
        )
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=FINANCIAL,
        title="Fee sponsorships",
        columns=("Sponsor", "Type", "Sponsored amount", "Requested on", "Status"),
        rows=tuple(kept),
        note=note
        or "The sponsor's statement lists the student's name and class only (docs/08 §22).",
    )


def _siblings_section(session: Session, account_ids: list[uuid.UUID]) -> ReportSection | None:
    """F14 (D101; FR-FEE-226..245): concessions made from the sibling rule: requested on, the
    child's position, the children counted and whether it was ended (no sibling is named)."""
    links = sibrepo.links_of_accounts(session, account_ids)
    if not links:
        return None
    ends = sibrepo.ends_of_links(session, [link.id for link in links])
    rows = []
    for link in links:
        statuses = {adjustment.status for _, adjustment in ends.get(link.id, [])}
        ended = (
            "Yes" if "approved" in statuses else ("Being ended" if "pending" in statuses else "No")
        )
        rows.append((fmt_date(link.created_at), str(link.position), str(link.family_size), ended))
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=FINANCIAL,
        title="Sibling concessions",
        columns=("Requested on", "Position among the children", "Children counted", "Ended"),
        rows=tuple(kept),
        note=note or "Brothers and sisters are not named here; each has their own report.",
    )


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """The student's fee records; for a guardian the Autopay mandates they started; [] for a
    member or a student without a fee account."""
    if subject.kind == "guardian":
        return _guardian_report(session, subject.id)
    if subject.kind != "student":
        return []
    accounts = repo.accounts_of_students(session, [subject.id])
    if not accounts:
        return []
    account_ids = [a.id for a in accounts]
    sections: list[ReportSection] = [_accounts_section(session, accounts)]
    for extra in (
        _receipts_section(session, account_ids),
        _cheques_section(session, account_ids),
        _concessions_section(session, account_ids),
        _refunds_section(session, account_ids),
        _financing_section(session, account_ids),
        _sponsorships_section(session, account_ids),
        _siblings_section(session, account_ids),
        followups.subject_section(session, account_ids),
    ):
        if extra is not None:
            sections.append(extra)
    matched = upi_repo.count_lines_matched_to_accounts(session, account_ids)
    if matched:
        sections.append(
            ReportSection(
                class_key=BANK,
                title="Bank statement lines linked to the student's receipts",
                columns=("Lines",),
                rows=((fmt_count(matched),),),
                note="The bank's narration text is not shown; it is erased after 90 days.",
            )
        )
    sections.extend(_autopay_sections(session, account_ids))
    return sections


def fee_targets_of_student(
    session: Session, student_id: uuid.UUID
) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    """The ids of the student's fee accounts and of all their receipts (what parent dues and
    receipt links point at; used by ``app.public`` for the access report, FR-DPDP-009)."""
    account_ids = [a.id for a in repo.accounts_of_students(session, [student_id])]
    return account_ids, repo.receipt_ids_of_accounts(session, account_ids)


__all__ = ["fee_targets_of_student", "subject_report"]
