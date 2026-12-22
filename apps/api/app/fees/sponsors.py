"""Sponsor and scheme payers: management scholarships, trust, CSR and alumni sponsors paying part
or all of a student's fees (FM-11; US-3901..US-3906; FR-FEE-200..225; internal: other modules use
``app.fees.service``).

- **Sponsors** (``fee.manage``): name, type, optional contact (encrypted under the school's key),
  optional PAN / GSTIN for receipts. Never an Aadhaar number.
- **Sponsorships** (maker-checker like concessions, ADR-0010): requested with
  ``fee.concession.request``, approved or rejected by another person with
  ``fee.concession.approve`` and step-up. Approval freezes the sponsor's share of each covered
  line; that share leaves the family's dues (no reminders, links or late fees for it) and is
  "expected from the sponsor". Ending an approved sponsorship (approver, step-up) gives what the
  sponsor has not paid back to the family.
- **Sponsor payments** (``fee.collect``): one remittance, written as one ordinary gap-free
  receipt per student account in the sponsor's name (the ledger model does not change: a receipt
  covers one account, ADR-0042). Cancellations and refunds of those receipts use the existing
  maker-checker; the sponsor then owes the line again.
- **Statement and utilisation** (``finance.read`` or ``fee.manage``): what each sponsor is
  expected to pay, received and still owes. The statement names covered students by name and
  class only (the sponsor is a third party; docs/08 §22).

Invariant 14: nothing here feeds insights, scoring or analytics. Audit in the same transaction
with ids, codes and amounts only; nothing personal is logged.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import uuid
from collections import defaultdict
from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.crypto import ciphertext_key_version
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_logger
from app.core.spreadsheet import safe_cell
from app.documents import service as documents
from app.fees import _common as c
from app.fees import approvals, ledger, receipts, sponsor_shares, templates
from app.fees import links as payment_links
from app.fees import repository as repo
from app.fees import sponsor_repository as srepo
from app.fees.models import StudentFeeAccount
from app.fees.money import HUNDRED, ZERO, group_indian, spread, total
from app.fees.schemas import DecisionIn, ReceiptCreate, RejectIn
from app.fees.sponsor_models import Sponsor, SponsorPayment, SponsorPaymentReceipt, Sponsorship
from app.fees.sponsor_schemas import (
    SponsoredLineOut,
    SponsorIn,
    SponsorOut,
    SponsorPatch,
    SponsorPaymentIn,
    SponsorPaymentOut,
    SponsorReceiptOut,
    SponsorshipCreate,
    SponsorshipEndIn,
    SponsorshipOut,
    SponsorStatementOut,
    StatementPaymentOut,
    StatementStudentOut,
    UtilisationOut,
    UtilisationRowOut,
)
from app.identity import service as identity
from app.students import crypto
from app.students import rotation as key_rotation
from app.students import service as students
from app.students.schemas import StudentSummary
from app.tenancy import service as tenancy

log = get_logger(__name__)

TABLE: Final = "fin.fee_sponsors"
CONTACT_COLUMN: Final = "contact_ciphertext"
LIVE: Final = ("approved", "ended")
MAX_SPONSORS: Final = 500
TYPE_LABELS: Final = {
    "management_scholarship": "Management scholarship",
    "trust": "Trust",
    "csr": "CSR",
    "alumni": "Alumni",
    "other": "Other",
}
SPONSOR_READERS: Final = (
    c.READ,
    c.MANAGE,
    c.COLLECT,
    c.CONCESSION_REQUEST,
    c.CONCESSION_APPROVE,
)
STATEMENT_READERS: Final = (c.READ, c.MANAGE)


@contextmanager
def db_errors() -> Iterator[None]:
    """Sponsor constraints first, then the fee ledger's."""
    try:
        yield
    except DBAPIError as exc:
        mapped = srepo.translate_db_error(exc) or repo.translate_db_error(exc)
        if mapped is None:
            raise
        raise mapped from exc


class SponsorInactive(Conflict):
    code = "sponsor_inactive"

    def __init__(self) -> None:
        super().__init__("This sponsor is switched off. Switch it on in Fees > Sponsors first.")


class NothingToSponsor(Conflict):
    code = "nothing_to_sponsor"

    def __init__(self) -> None:
        super().__init__(
            "The family owes nothing on these fee lines, so there is nothing to sponsor. Check "
            "the heads and dates; money already paid comes back with a refund."
        )


class AmountExceedsSponsorDue(Conflict):
    code = "amount_exceeds_sponsor_due"

    def __init__(self) -> None:
        super().__init__(
            "This is more than the sponsor still owes for these students. Lower the amount; "
            "SchoolOS takes no advances."
        )


# --- contact encryption and key rotation (SEC-012) ------------------------------------------------


def _encrypt_contact(
    session: Session, text: str | None, sponsor_id: uuid.UUID
) -> tuple[bytes | None, int | None]:
    if text is None:
        return None, None
    blob, version = crypto.encrypt_value(
        session, text, table=TABLE, column=CONTACT_COLUMN, row_id=sponsor_id
    )
    return blob, version


def _decrypt_contact(session: Session, row: Sponsor) -> str | None:
    if row.contact_ciphertext is None:
        return None
    try:
        return crypto.decrypt_value(
            session,
            bytes(row.contact_ciphertext),
            table=TABLE,
            column=CONTACT_COLUMN,
            row_id=row.id,
        )
    except crypto.CryptoError:  # pragma: no cover - tampered or moved ciphertext
        log.error("fees.sponsor_contact_unreadable", resource_id=row.id, error_code="crypto")
        return None


def reencrypt_batch(
    session: Session, keyring: crypto.TenantKeyring, target_version: int, limit: int
) -> int:
    """DEK rotation (``app.students.rotation.Reencryptor``): sponsor contacts under another key
    version are re-encrypted to ``target_version`` with the same associated data (rows locked,
    ``SKIP LOCKED``); returns how many."""
    done = 0
    for row in srepo.stale_contacts(session, target_version, limit):
        blob = bytes(row.contact_ciphertext or b"")
        if ciphertext_key_version(blob) != target_version:
            blob = crypto.reencrypt_value(
                session,
                blob,
                table=TABLE,
                column=CONTACT_COLUMN,
                row_id=row.id,
                key_version=target_version,
                keyring=keyring,
            )
        srepo.set_contact_ciphertext(session, row.id, blob, target_version)
        done += 1
    return done


key_rotation.register_reencryptor("fees_sponsors", reencrypt_batch)


def key_references(session: Session, key_version: int) -> int:
    """Sponsor contacts still under ``key_version`` (retiring a key waits for 0)."""
    return srepo.key_census(session).get(key_version, 0)


tenancy.KEY_REFERENCE_COUNTERS.append(key_references)


# --- sponsors (FR-FEE-200..202) -------------------------------------------------------------------


def _sponsor_out(
    session: Session, ctx: UserContext, row: Sponsor, covered: dict[uuid.UUID, int]
) -> SponsorOut:
    show = c.holds(ctx, c.MANAGE) or c.holds(ctx, c.READ)
    return SponsorOut(
        id=row.id,
        name=row.name,
        sponsor_type=row.sponsor_type,
        contact=_decrypt_contact(session, row) if show else None,
        has_contact=row.contact_ciphertext is not None,
        pan=row.pan,
        gstin=row.gstin,
        active=row.active,
        students_covered=covered.get(row.id, 0),
        version=row.version,
    )


def _covered_counts(session: Session) -> dict[uuid.UUID, int]:
    out: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for s in srepo.list_sponsorships(session, status="approved", sponsor_id=None, limit=100_000):
        out[s.sponsor_id].add(s.account_id)
    return {k: len(v) for k, v in out.items()}


def _check_text(field: str, value: str | None) -> None:
    if value is not None:
        c.refuse_aadhaar(field, value)


def list_sponsors(session: Session, ctx: UserContext) -> list[SponsorOut]:
    """The school's sponsors, active first, by name (FR-FEE-200)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *SPONSOR_READERS)
    covered = _covered_counts(session)
    return [_sponsor_out(session, ctx, r, covered) for r in srepo.list_sponsors(session)]


def get_sponsor(session: Session, ctx: UserContext, sponsor_id: uuid.UUID) -> SponsorOut:
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *SPONSOR_READERS)
    return _sponsor_out(session, ctx, _load_sponsor(session, sponsor_id), _covered_counts(session))


def _load_sponsor(session: Session, sponsor_id: uuid.UUID, *, lock: bool = False) -> Sponsor:
    row = srepo.get_sponsor(session, sponsor_id, lock=lock)
    if row is None:
        raise NotFound("Sponsor not found")
    return row


def create_sponsor(session: Session, ctx: UserContext, data: SponsorIn) -> SponsorOut:
    """Add a sponsor (``fee.manage``). 409 ``sponsor_exists`` (same name); 422 for an Aadhaar
    number in the name or contact, PAN/GSTIN shape, ``too_many_sponsors``. Audit
    ``fee.sponsor.created`` (id and type only)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    _check_text("name", data.name)
    _check_text("contact", data.contact)
    if srepo.count_sponsors(session) >= MAX_SPONSORS:
        raise ValidationFailed([c.error("name", "too_many_sponsors")])
    sponsor_id = new_id()
    blob, version = _encrypt_contact(session, data.contact, sponsor_id)
    with db_errors():
        row = srepo.insert_sponsor(
            session,
            {
                "id": sponsor_id,
                "name": data.name,
                "sponsor_type": data.sponsor_type,
                "contact_ciphertext": blob,
                "key_version": version,
                "pan": data.pan,
                "gstin": data.gstin,
                "created_by": ctx.membership_id,
            },
        )
    c.record(
        session,
        action="fee.sponsor.created",
        resource_type="fee_sponsor",
        resource_id=row.id,
        summary={"sponsor_type": row.sponsor_type},
    )
    return _sponsor_out(session, ctx, row, {})


def update_sponsor(
    session: Session,
    ctx: UserContext,
    sponsor_id: uuid.UUID,
    data: SponsorPatch,
    *,
    expected_version: int | None,
) -> SponsorOut:
    """Change a sponsor (``fee.manage``, ``If-Match``). Receipts already issued keep the name
    they were issued with. Audit ``fee.sponsor.updated`` (the changed field names)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    row = _load_sponsor(session, sponsor_id, lock=True)
    c.check_version(row, expected_version)
    given = data.model_fields_set
    values: dict[str, Any] = {}
    for field in ("name", "sponsor_type", "active"):
        if field in given:
            value = getattr(data, field)
            if value is None:
                raise ValidationFailed([c.error(field, "missing")])
            values[field] = value
    for field in ("pan", "gstin"):
        if field in given:
            values[field] = getattr(data, field)
    if "name" in values:
        _check_text("name", values["name"])
    if "contact" in given:
        _check_text("contact", data.contact)
        blob, version = _encrypt_contact(session, data.contact, row.id)
        values["contact_ciphertext"] = blob
        values["key_version"] = version
    if values:
        with db_errors():
            row = srepo.update_sponsor(session, row.id, values)
        c.record(
            session,
            action="fee.sponsor.updated",
            resource_type="fee_sponsor",
            resource_id=row.id,
            summary={"fields": sorted(k for k in values if k != "key_version")},
        )
    return _sponsor_out(session, ctx, row, _covered_counts(session))


# --- sponsorship lines and context ----------------------------------------------------------------


def _covered_lines(
    dues: ledger.Dues,
    *,
    head_ids: Collection[uuid.UUID] | None,
    starts_on: dt.date | None,
    ends_on: dt.date | None,
) -> list[tuple[sponsor_shares.Key, Decimal, Decimal]]:
    """``(key, base, room)`` of each line a sponsorship covers, in the ledger's order: collectable
    fee heads (never the late fee), the given heads, instalments due in the window; ``base`` =
    charge after concessions, ``room`` = what the family still owes on it."""
    wanted = set(head_ids) if head_ids is not None else None
    out: list[tuple[sponsor_shares.Key, Decimal, Decimal]] = []
    for bucket, line in dues.lines:
        if bucket.head_id is None or not line.collectable:
            continue
        if wanted is not None and bucket.head_id not in wanted:
            continue
        if starts_on is not None and (line.due_on is None or line.due_on < starts_on):
            continue
        if ends_on is not None and (line.due_on is None or line.due_on > ends_on):
            continue
        base = bucket.charged + bucket.concession
        if base <= 0:
            continue
        out.append(((bucket.instalment_no, bucket.head_id), base, line.due))
    return out


def _targets(
    dues: ledger.Dues,
    *,
    head_ids: Collection[uuid.UUID] | None,
    starts_on: dt.date | None,
    ends_on: dt.date | None,
    basis: str,
    value: Decimal,
    cap: Decimal | None,
) -> list[tuple[sponsor_shares.Key, Decimal]]:
    lines = _covered_lines(dues, head_ids=head_ids, starts_on=starts_on, ends_on=ends_on)
    parts = sponsor_shares.compute_targets(lines, basis=basis, value=value, cap=cap)
    found = [(key, p) for (key, _, _), p in zip(lines, parts, strict=True) if p > 0]
    if not found:
        raise NothingToSponsor()
    return found


@dataclass
class _Context:
    accounts: dict[uuid.UUID, StudentFeeAccount]
    dues: dict[uuid.UUID, ledger.Dues]
    students: dict[uuid.UUID, StudentSummary]
    sponsors: dict[uuid.UUID, Sponsor]
    paid: dict[uuid.UUID, dict[sponsor_shares.Key, Decimal]]
    names: dict[uuid.UUID, str]


def _context(session: Session, ctx: UserContext, rows: Sequence[Sponsorship]) -> _Context:
    accounts = repo.accounts_by_id(session, {r.account_id for r in rows})
    dues = ledger.dues_of(session, list(accounts.values()), c.today(session))
    return _Context(
        accounts=accounts,
        dues=dues,
        students=students.summaries(session, ctx, {a.student_id for a in accounts.values()}),
        sponsors=srepo.sponsors_by_id(session, {r.sponsor_id for r in rows}),
        paid=srepo.sponsor_paid_lines(session, [r.id for r in rows if r.status in LIVE]),
        names=identity.member_display_names(
            session, c.unique_ids([r.requested_by for r in rows] + [r.decided_by for r in rows])
        ),
    )


@dataclass(frozen=True)
class _Position:
    expected: Decimal
    received: Decimal
    outstanding: Decimal
    lines: list[SponsoredLineOut]


def _position(row: Sponsorship, x: _Context) -> _Position:
    dues = x.dues.get(row.account_id)
    labels: dict[sponsor_shares.Key, tuple[str, dt.date | None, str | None]] = {}
    if dues is not None:
        for b, o in dues.lines:
            labels[(b.instalment_no, b.head_id)] = (o.label, o.due_on, o.head_name)
    if row.status in LIVE:
        expected = sponsor_shares.expected_of(row.targets)
        paid = x.paid.get(row.id, {})
        parts = dues.sponsor_parts if dues is not None else {}
        lines = []
        for key, amount in expected.items():
            label, due_on, head_name = labels.get(key, (f"Instalment {key[0]}", None, None))
            owed = parts.get(key, {}).get(row.id, ZERO) if row.status == "approved" else ZERO
            lines.append(
                SponsoredLineOut(
                    instalment_no=key[0],
                    label=label,
                    due_on=due_on,
                    head_id=key[1],
                    head_name=head_name,
                    expected=amount,
                    paid=paid.get(key, ZERO),
                    outstanding=owed,
                )
            )
        return _Position(
            expected=row.total_amount or ZERO,
            received=total(paid.values()),
            outstanding=total(x.outstanding for x in lines),
            lines=lines,
        )
    preview: list[tuple[sponsor_shares.Key, Decimal]] = []
    if row.status == "pending" and dues is not None:
        try:
            preview = _targets(
                dues,
                head_ids=row.head_ids,
                starts_on=row.starts_on,
                ends_on=row.ends_on,
                basis=row.basis,
                value=row.value,
                cap=row.cap,
            )
        except NothingToSponsor:
            preview = []
    lines = []
    for key, amount in preview:
        label, due_on, head_name = labels.get(key, (f"Instalment {key[0]}", None, None))
        lines.append(
            SponsoredLineOut(
                instalment_no=key[0],
                label=label,
                due_on=due_on,
                head_id=key[1],
                head_name=head_name,
                expected=amount,
                paid=ZERO,
                outstanding=ZERO,
            )
        )
    return _Position(
        expected=total(p for _, p in preview), received=ZERO, outstanding=ZERO, lines=lines
    )


def _sponsorship_out(row: Sponsorship, x: _Context) -> SponsorshipOut:
    account = x.accounts.get(row.account_id)
    student = x.students.get(account.student_id) if account else None
    sponsor = x.sponsors.get(row.sponsor_id)
    pos = _position(row, x)
    return SponsorshipOut(
        id=row.id,
        sponsor_id=row.sponsor_id,
        sponsor_name=sponsor.name if sponsor else "",
        account_id=row.account_id,
        student_id=account.student_id if account else uuid.UUID(int=0),
        student_name=student.display_name if student else None,
        admission_no=student.admission_no if student else None,
        class_section=student.class_section if student else None,
        academic_year_id=account.academic_year_id if account else uuid.UUID(int=0),
        head_ids=list(row.head_ids) if row.head_ids is not None else None,
        starts_on=row.starts_on,
        ends_on=row.ends_on,
        basis=row.basis,
        value=row.value,
        cap=row.cap,
        reason=row.reason,
        evidence_document_id=row.evidence_document_id,
        status=row.status,
        expected=pos.expected,
        received=pos.received,
        outstanding=pos.outstanding,
        lines=pos.lines,
        requested_by=row.requested_by,
        requested_by_name=x.names.get(row.requested_by),
        requested_at=row.requested_at,
        decided_by=row.decided_by,
        decided_by_name=x.names.get(row.decided_by) if row.decided_by else None,
        decided_at=row.decided_at,
        decision_note=row.decision_note,
        ended_at=row.ended_at,
        end_reason=row.end_reason,
        version=row.version,
    )


def _outs(session: Session, ctx: UserContext, rows: Sequence[Sponsorship]) -> list[SponsorshipOut]:
    x = _context(session, ctx, rows)
    return [_sponsorship_out(r, x) for r in rows]


def _one(session: Session, ctx: UserContext, row: Sponsorship) -> SponsorshipOut:
    return _outs(session, ctx, [row])[0]


# --- sponsorships (FR-FEE-203..209) ---------------------------------------------------------------

READERS: Final = (c.READ, c.MANAGE, c.CONCESSION_REQUEST, c.CONCESSION_APPROVE, c.COLLECT)


def list_sponsorships(
    session: Session,
    ctx: UserContext,
    *,
    status: str | None = None,
    sponsor_id: uuid.UUID | None = None,
) -> list[SponsorshipOut]:
    """Sponsorships, newest first, optionally of one status or sponsor (FR-FEE-209)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)
    rows = srepo.list_sponsorships(
        session, status=status, sponsor_id=sponsor_id, limit=c.settings().limits.list_max
    )
    return _outs(session, ctx, rows)


def list_for_account(
    session: Session, ctx: UserContext, account_id: uuid.UUID
) -> list[SponsorshipOut]:
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)
    ledger.load_account(session, account_id)
    rows = srepo.sponsorships_of_accounts(session, [account_id])
    return _outs(session, ctx, rows)


def _load(session: Session, row_id: uuid.UUID, *, lock: bool = False) -> Sponsorship:
    row = srepo.get_sponsorship(session, row_id, lock=lock)
    if row is None:
        raise NotFound("Sponsorship not found")
    return row


def get_sponsorship(session: Session, ctx: UserContext, row_id: uuid.UUID) -> SponsorshipOut:
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)
    return _one(session, ctx, _load(session, row_id))


def request_sponsorship(
    session: Session, ctx: UserContext, account_id: uuid.UUID, data: SponsorshipCreate
) -> SponsorshipOut:
    """Ask for a sponsorship (``fee.concession.request``). The sponsor must be active (409
    ``sponsor_inactive``); heads must be collectable heads of the account's plan (422 on
    ``head_ids``); something must be left to sponsor (409 ``nothing_to_sponsor``); one live
    sponsorship per sponsor and account (409 ``sponsorship_exists``). Audit
    ``fee.sponsorship.requested``; the approvers are notified."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.CONCESSION_REQUEST)
    reason = c.clean_reason("reason", data.reason)
    if data.basis == "percent" and data.value > HUNDRED:
        raise ValidationFailed([c.error("value", "above_100_percent")])
    if data.starts_on and data.ends_on and data.ends_on < data.starts_on:
        raise ValidationFailed([c.error("ends_on", "before_start")])
    sponsor = _load_sponsor(session, data.sponsor_id)
    if not sponsor.active:
        raise SponsorInactive()
    account = ledger.load_account(session, account_id, lock=True)
    if account.status != "open":
        raise Conflict("This fee account is closed.", code="account_closed")
    if data.evidence_document_id is not None and not (
        documents.is_visible(session, ctx, data.evidence_document_id)
        and documents.evidence_exists(session, data.evidence_document_id)
    ):
        raise ValidationFailed([c.error("evidence_document_id", "invalid")])
    dues = ledger.dues_for(session, account, c.today(session))
    heads = None
    if data.head_ids is not None:
        heads = list(dict.fromkeys(data.head_ids))
        known = {b.head_id for b, o in dues.lines if b.head_id is not None and o.collectable}
        for i, h in enumerate(heads):
            if h not in known:
                raise ValidationFailed([c.error(f"head_ids.{i}", "invalid")])
    _targets(
        dues,
        head_ids=heads,
        starts_on=data.starts_on,
        ends_on=data.ends_on,
        basis=data.basis,
        value=data.value,
        cap=data.cap,
    )
    live = srepo.sponsorships_of_sponsor(
        session, sponsor.id, statuses=("pending", "approved"), account_ids=[account.id]
    )
    if live:
        raise Conflict(
            "This sponsor already has a sponsorship for this student this year. Open it, or "
            "end it first.",
            code="sponsorship_exists",
        )
    with db_errors():
        row = srepo.insert_sponsorship(
            session,
            {
                "id": new_id(),
                "sponsor_id": sponsor.id,
                "account_id": account.id,
                "head_ids": heads,
                "starts_on": data.starts_on,
                "ends_on": data.ends_on,
                "basis": data.basis,
                "value": data.value,
                "cap": data.cap,
                "reason": reason,
                "evidence_document_id": data.evidence_document_id,
                "requested_by": ctx.membership_id,
            },
        )
    c.record(
        session,
        action="fee.sponsorship.requested",
        resource_type="fee_sponsorship",
        resource_id=row.id,
        summary={
            "account_id": account.id,
            "sponsor_id": sponsor.id,
            "basis": row.basis,
            "value": c.money_text(row.value),
            "cap": c.money_text(row.cap) if row.cap is not None else None,
        },
    )
    approvals.notify_approvers(session, "sponsorship", row.id, account.id)
    return _one(session, ctx, row)


def _decide_checks(ctx: UserContext, row: Sponsorship, expected_version: int | None) -> None:
    c.check_version(row, expected_version)
    if row.status != "pending":
        raise c.RequestNotPending()
    if row.requested_by == ctx.membership_id:
        raise c.SelfApprovalForbidden()


def approve_sponsorship(
    session: Session,
    ctx: UserContext,
    row_id: uuid.UUID,
    data: DecisionIn,
    *,
    expected_version: int | None,
) -> SponsorshipOut:
    """Approve (``fee.concession.approve``, step-up, never the requester): the sponsor's share of
    each covered line is computed from today's dues and frozen (409 ``nothing_to_sponsor`` when
    the family no longer owes anything there). No ledger entry is posted: the share only moves
    from the family's dues to the sponsor's. Audit ``fee.sponsorship.approved``."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.CONCESSION_APPROVE)
    c.require_recent_mfa(ctx)
    row = _load(session, row_id, lock=True)
    _decide_checks(ctx, row, expected_version)
    note = c.clean_reason("note", data.note, required=False)
    account = ledger.load_account(session, row.account_id, lock=True)
    dues = ledger.dues_for(session, account, c.today(session))
    found = _targets(
        dues,
        head_ids=row.head_ids,
        starts_on=row.starts_on,
        ends_on=row.ends_on,
        basis=row.basis,
        value=row.value,
        cap=row.cap,
    )
    amount = total(p for _, p in found)
    with db_errors():
        row = srepo.update_sponsorship(
            session,
            row.id,
            {
                "status": "approved",
                "decided_by": ctx.membership_id,
                "decided_at": c.now(session),
                "decision_note": note,
                "total_amount": amount,
                "targets": [
                    {
                        "instalment_no": key[0],
                        "head_id": str(key[1]) if key[1] else None,
                        "amount": f"{part:.2f}",
                    }
                    for key, part in found
                ],
            },
        )
    payment_links.close_too_large(
        session, account, cancelled_by=ctx.membership_id
    )  # FR-FEE-285: the family now owes less than an open link may ask
    c.record(
        session,
        action="fee.sponsorship.approved",
        resource_type="fee_sponsorship",
        resource_id=row.id,
        summary={
            "account_id": row.account_id,
            "sponsor_id": row.sponsor_id,
            "total_amount": c.money_text(amount),
            "lines": len(found),
            "requested_by": row.requested_by,
        },
    )
    approvals.notify_decided(
        session,
        kind="sponsorship",
        request_id=row.id,
        account_id=row.account_id,
        requester=row.requested_by,
        decision="approved",
    )
    return _one(session, ctx, row)


def reject_sponsorship(
    session: Session,
    ctx: UserContext,
    row_id: uuid.UUID,
    data: RejectIn,
    *,
    expected_version: int | None,
) -> SponsorshipOut:
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.CONCESSION_APPROVE)
    c.require_recent_mfa(ctx)
    row = _load(session, row_id, lock=True)
    _decide_checks(ctx, row, expected_version)
    reason = c.clean_reason("reason", data.reason)
    with db_errors():
        row = srepo.update_sponsorship(
            session,
            row.id,
            {
                "status": "rejected",
                "decided_by": ctx.membership_id,
                "decided_at": c.now(session),
                "decision_note": reason,
            },
        )
    c.record(
        session,
        action="fee.sponsorship.rejected",
        resource_type="fee_sponsorship",
        resource_id=row.id,
        summary={"account_id": row.account_id, "requested_by": row.requested_by},
    )
    approvals.notify_decided(
        session,
        kind="sponsorship",
        request_id=row.id,
        account_id=row.account_id,
        requester=row.requested_by,
        decision="rejected",
    )
    return _one(session, ctx, row)


def withdraw_sponsorship(session: Session, ctx: UserContext, row_id: uuid.UUID) -> SponsorshipOut:
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.CONCESSION_REQUEST)
    row = _load(session, row_id, lock=True)
    if row.status != "pending":
        raise c.RequestNotPending()
    if row.requested_by != ctx.membership_id:
        raise c.NotRequester()
    with db_errors():
        row = srepo.update_sponsorship(session, row.id, {"status": "withdrawn"})
    c.record(
        session,
        action="fee.sponsorship.withdrawn",
        resource_type="fee_sponsorship",
        resource_id=row.id,
        summary={"account_id": row.account_id},
    )
    return _one(session, ctx, row)


def end_sponsorship(
    session: Session,
    ctx: UserContext,
    row_id: uuid.UUID,
    data: SponsorshipEndIn,
    *,
    expected_version: int | None,
) -> SponsorshipOut:
    """End an approved sponsorship (``fee.concession.approve``, step-up): what the sponsor has
    not paid goes back to the family's dues; receipts already issued stay. 409
    ``request_not_pending`` unless approved. Audit ``fee.sponsorship.ended`` with the amount
    handed back."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.CONCESSION_APPROVE)
    c.require_recent_mfa(ctx)
    row = _load(session, row_id, lock=True)
    c.check_version(row, expected_version)
    if row.status != "approved":
        raise c.RequestNotPending()
    reason = c.clean_reason("reason", data.reason)
    account = ledger.load_account(session, row.account_id, lock=True)
    before = _one(session, ctx, row)
    with db_errors():
        row = srepo.update_sponsorship(
            session,
            row.id,
            {
                "status": "ended",
                "ended_by": ctx.membership_id,
                "ended_at": c.now(session),
                "end_reason": reason,
            },
        )
    c.record(
        session,
        action="fee.sponsorship.ended",
        resource_type="fee_sponsorship",
        resource_id=row.id,
        summary={
            "account_id": account.id,
            "sponsor_id": row.sponsor_id,
            "returned_to_family": c.money_text(before.outstanding),
        },
    )
    return _one(session, ctx, row)


# --- sponsor payments (FR-FEE-210..214) -----------------------------------------------------------


def _owed(
    dues: ledger.Dues, sponsorship_id: uuid.UUID
) -> list[tuple[int, uuid.UUID | None, Decimal]]:
    """What a sponsorship still owes per line, in the ledger's allocation order."""
    out: list[tuple[int, uuid.UUID | None, Decimal]] = []
    for bucket, _ in dues.lines:
        part = dues.sponsor_parts.get((bucket.instalment_no, bucket.head_id), {}).get(
            sponsorship_id, ZERO
        )
        if part > 0:
            out.append((bucket.instalment_no, bucket.head_id, part))
    return out


def _first_due(dues: ledger.Dues, sponsorship_id: uuid.UUID) -> dt.date:
    owed = {(i, h) for i, h, _ in _owed(dues, sponsorship_id)}
    days = [
        o.due_on
        for b, o in dues.lines
        if (b.instalment_no, b.head_id) in owed and o.due_on is not None
    ]
    return min(days) if days else dt.date.max


def _payment_details(data: SponsorPaymentIn, today: dt.date) -> tuple[dict[str, str], str | None]:
    """The counter's own checks of the mode details and UTR (FR-FEE-010)."""
    probe = ReceiptCreate(
        account_id=uuid.UUID(int=0),
        amount=data.amount,
        mode=data.mode,
        mode_details=data.mode_details,
        utr=data.utr,
    )
    return receipts.mode_details_of(probe, today), receipts.utr_of(probe)


def record_payment(  # noqa: PLR0912, PLR0915 - one flow, checked in order
    session: Session, ctx: UserContext, data: SponsorPaymentIn
) -> SponsorPaymentOut:
    """Record a payment from a sponsor (``fee.collect``; ``Idempotency-Key``): one receipt per
    student account in the sponsor's name from the one gap-free series, dated today, each within
    what the sponsor owes there (409 ``amount_exceeds_sponsor_due``). Without ``allocations``
    the amount goes to the sponsor's oldest sponsored lines first. Errors: 409 ``day_closed``,
    ``sponsor_inactive``, ``account_closed``, ``utr_in_use``; 422 mode details, UTR,
    ``allocations_do_not_add_up``, ``upi_one_receipt``. Audit ``fee.sponsor.payment_recorded``
    and ``fee.receipt.issued`` per receipt."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.COLLECT)
    sponsor = _load_sponsor(session, data.sponsor_id)
    if not sponsor.active:
        raise SponsorInactive()
    if data.amount > c.settings().limits.max_amount:
        raise ValidationFailed([c.error("amount", "too_large")])
    today = c.today(session)
    details, utr = _payment_details(data, today)
    live = srepo.sponsorships_of_sponsor(session, sponsor.id, statuses=("approved",))
    by_id = {r.id: r for r in live}
    if data.allocations is not None:
        seen: set[uuid.UUID] = set()
        for i, a in enumerate(data.allocations):
            if a.sponsorship_id in seen or a.sponsorship_id not in by_id:
                raise ValidationFailed([c.error(f"allocations.{i}.sponsorship_id", "invalid")])
            seen.add(a.sponsorship_id)
        if total(a.amount for a in data.allocations) != data.amount:
            raise ValidationFailed(
                [c.error("allocations", "allocations_do_not_add_up")],
                detail="The amounts for each student must add up to the payment.",
            )
    # Lock order (FR-FEE-282): accounts by id, then the day, then the counter row last.
    account_ids = sorted({r.account_id for r in live}, key=str)
    accounts = {a: ledger.load_account(session, a, lock=True) for a in account_ids}
    c.ensure_day_open(session, today)
    dues = ledger.dues_of(session, list(accounts.values()), today)
    owed = {r.id: _owed(dues[r.account_id], r.id) for r in live}
    if data.allocations is not None:
        wanted = [(by_id[a.sponsorship_id], a.amount) for a in data.allocations]
    else:
        order = sorted(
            (r for r in live if owed[r.id]),
            key=lambda r: (_first_due(dues[r.account_id], r.id), r.requested_at, str(r.id)),
        )
        room = [total(p for _, _, p in owed[r.id]) for r in order]
        if data.amount > total(room):
            raise AmountExceedsSponsorDue()
        wanted = [
            (r, part) for r, part in zip(order, spread(data.amount, room), strict=True) if part > 0
        ]
    if not wanted:
        raise AmountExceedsSponsorDue()
    if data.mode == "upi_qr" and len(wanted) > 1:
        raise ValidationFailed(
            [c.error("allocations", "upi_one_receipt")],
            detail="One UPI payment (one UTR) is one receipt: record it for one student.",
        )
    plans: list[tuple[Sponsorship, Decimal, list[tuple[int, uuid.UUID | None, Decimal]]]] = []
    for row, amount in wanted:
        lines = owed[row.id]
        room_total = total(p for _, _, p in lines)
        if amount > room_total:
            raise AmountExceedsSponsorDue()
        if accounts[row.account_id].status != "open":
            raise Conflict("This fee account is closed.", code="account_closed")
        parts = spread(amount, [p for _, _, p in lines])
        plans.append(
            (row, amount, [(i, h, p) for (i, h, _), p in zip(lines, parts, strict=True) if p > 0])
        )
    if utr is not None:
        repo.lock_utr(session, utr)
        holder = repo.issued_receipt_with_utr(session, utr)
        if holder is not None:
            raise receipts.UtrInUse(holder.receipt_number)
    people = students.summaries(
        session, ctx, {accounts[r.account_id].student_id for r, _, _ in plans}
    )
    collector = identity.member_display_names(session, [ctx.membership_id]).get(ctx.membership_id)
    payment_id = new_id()
    with db_errors():
        payment = srepo.insert_payment(
            session,
            {
                "id": payment_id,
                "sponsor_id": sponsor.id,
                "payment_date": today,
                "amount": data.amount,
                "mode": data.mode,
                "mode_details": details,
                "receipt_count": len(plans),
                "recorded_by": ctx.membership_id,
            },
        )
    payer = {"kind": "sponsor", "name": sponsor.name, "pan": sponsor.pan or ""}
    links: list[dict[str, Any]] = []
    for row, amount, paying in plans:
        account = accounts[row.account_id]
        student = people.get(account.student_id)
        if student is None:
            raise NotFound("Fee account not found")
        receipt = receipts.write_receipt(
            session,
            account=account,
            amount=amount,
            mode=data.mode,
            details={
                **details,
                "payer": "sponsor",
                "sponsor_id": str(sponsor.id),
                "sponsor": sponsor.name,
                "sponsorship_id": str(row.id),
                "sponsor_payment_id": str(payment_id),
            },
            utr=utr,
            parts=paying,
            dues=dues[account.id],
            receipt_date=today,
            student=student,
            collected_by=ctx.membership_id,
            collector_name=collector,
            actor_user_id=ctx.user_id,
            payer=payer,
        )
        links.append(
            {
                "id": new_id(),
                "payment_id": payment_id,
                "sponsorship_id": row.id,
                "receipt_id": receipt.id,
                "amount": amount,
            }
        )
    with db_errors():
        srepo.insert_payment_receipts(session, links)
    c.record(
        session,
        action="fee.sponsor.payment_recorded",
        resource_type="fee_sponsor_payment",
        resource_id=payment.id,
        summary={
            "sponsor_id": sponsor.id,
            "mode": data.mode,
            "amount": c.money_text(data.amount),
            "receipts": len(plans),
        },
    )
    return _payments_out(session, ctx, [payment])[0]


def _payments_out(
    session: Session, ctx: UserContext, rows: Sequence[SponsorPayment]
) -> list[SponsorPaymentOut]:
    links = srepo.links_of_payments(session, [r.id for r in rows])
    found = srepo.receipts_of_links(session, links)
    accounts = repo.accounts_by_id(session, {r.account_id for r in found.values()})
    people = students.summaries(session, ctx, {a.student_id for a in accounts.values()})
    sponsors = srepo.sponsors_by_id(session, {r.sponsor_id for r in rows})
    names = identity.member_display_names(session, {r.recorded_by for r in rows})
    per: dict[uuid.UUID, list[SponsorPaymentReceipt]] = defaultdict(list)
    for x in links:
        per[x.payment_id].append(x)
    out = []
    for r in rows:
        items = []
        for x in per.get(r.id, []):
            receipt = found.get(x.receipt_id)
            if receipt is None:  # pragma: no cover - FK
                continue
            account = accounts.get(receipt.account_id)
            student = people.get(account.student_id) if account else None
            items.append(
                SponsorReceiptOut(
                    receipt_id=receipt.id,
                    receipt_number=receipt.receipt_number,
                    sponsorship_id=x.sponsorship_id,
                    account_id=receipt.account_id,
                    student_name=student.display_name if student else None,
                    class_section=student.class_section if student else None,
                    amount=x.amount,
                    status="cancelled" if receipt.status == "cancelled" else "issued",
                )
            )
        sponsor = sponsors.get(r.sponsor_id)
        out.append(
            SponsorPaymentOut(
                id=r.id,
                sponsor_id=r.sponsor_id,
                sponsor_name=sponsor.name if sponsor else "",
                payment_date=r.payment_date,
                amount=r.amount,
                mode=r.mode,
                mode_details={k: str(v) for k, v in (r.mode_details or {}).items()},
                receipts=items,
                recorded_by_name=names.get(r.recorded_by),
                created_at=r.created_at,
            )
        )
    return out


def list_payments(
    session: Session, ctx: UserContext, sponsor_id: uuid.UUID
) -> list[SponsorPaymentOut]:
    """A sponsor's payments, newest first, with their receipts (``fee.collect``,
    ``finance.read`` or ``fee.manage``)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.COLLECT, c.READ, c.MANAGE)
    _load_sponsor(session, sponsor_id)
    rows = srepo.payments_of_sponsor(session, sponsor_id, c.settings().limits.list_max)
    return _payments_out(session, ctx, rows)


def get_payment(session: Session, ctx: UserContext, payment_id: uuid.UUID) -> SponsorPaymentOut:
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.COLLECT, c.READ, c.MANAGE)
    row = srepo.get_payment(session, payment_id)
    if row is None:
        raise NotFound("Sponsor payment not found")
    return _payments_out(session, ctx, [row])[0]


# --- statement and utilisation (FR-FEE-215..220) --------------------------------------------------


def _year(
    session: Session, academic_year_id: uuid.UUID | None
) -> tuple[uuid.UUID | None, str | None]:
    if academic_year_id is not None:
        year = tenancy.get_academic_year(session, academic_year_id)
        return year.id, year.label
    current = tenancy.get_current_academic_year(session)
    return (current.id, current.label) if current else (None, None)


def _in_year(x: _Context, rows: Sequence[Sponsorship], year_id: uuid.UUID | None) -> list[Any]:
    if year_id is None:
        return list(rows)
    return [
        r
        for r in rows
        if (a := x.accounts.get(r.account_id)) is not None and a.academic_year_id == year_id
    ]


def statement(
    session: Session,
    ctx: UserContext,
    sponsor_id: uuid.UUID,
    academic_year_id: uuid.UUID | None = None,
) -> SponsorStatementOut:
    """The sponsor's statement for a year (default: the current year; ``finance.read`` or
    ``fee.manage``): each covered student by name and class only, what is expected, received and
    still owed, and the sponsor's payments with their receipt numbers (FR-FEE-215)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *STATEMENT_READERS)
    sponsor = _load_sponsor(session, sponsor_id)
    year_id, label = _year(session, academic_year_id)
    rows = srepo.sponsorships_of_sponsor(session, sponsor.id, statuses=LIVE)
    x = _context(session, ctx, rows)
    rows = _in_year(x, rows, year_id)
    students_out = []
    for r in rows:
        account = x.accounts[r.account_id]
        student = x.students.get(account.student_id)
        pos = _position(r, x)
        students_out.append(
            StatementStudentOut(
                sponsorship_id=r.id,
                student_name=(student.display_name if student else None) or "—",
                class_section=(student.class_section if student else None) or "—",
                status=r.status,
                expected=pos.expected,
                received=pos.received,
                outstanding=pos.outstanding,
            )
        )
    students_out.sort(key=lambda s: (s.class_section, s.student_name))
    wanted = {r.id for r in rows}
    links = list(srepo.links_of_sponsorships(session, wanted))
    found = srepo.receipts_of_links(session, links)
    payments: dict[uuid.UUID, list[str]] = defaultdict(list)
    amounts: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for link in links:
        receipt = found.get(link.receipt_id)
        if receipt is not None:
            payments[link.payment_id].append(receipt.receipt_number)
            amounts[link.payment_id] += link.amount
    payment_rows = [
        p
        for p in srepo.payments_of_sponsor(session, sponsor.id, c.settings().limits.list_max)
        if p.id in payments
    ]
    return SponsorStatementOut(
        sponsor_id=sponsor.id,
        sponsor_name=sponsor.name,
        sponsor_type=sponsor.sponsor_type,
        pan=sponsor.pan,
        gstin=sponsor.gstin,
        academic_year_id=year_id,
        academic_year_label=label,
        as_of=c.today(session),
        students=students_out,
        payments=[
            StatementPaymentOut(
                payment_id=p.id,
                payment_date=p.payment_date,
                amount=amounts[p.id],
                mode=p.mode,
                receipt_numbers=sorted(payments[p.id]),
            )
            for p in payment_rows
        ],
        expected=total(s.expected for s in students_out),
        received=total(s.received for s in students_out),
        outstanding=total(s.outstanding for s in students_out),
    )


def statement_page(
    session: Session,
    ctx: UserContext,
    sponsor_id: uuid.UUID,
    academic_year_id: uuid.UUID | None = None,
) -> str:
    """The sponsor statement on A4 (print or save as PDF). Audit ``fee.sponsor.statement_printed``:
    printing it is how student names reach the sponsor (docs/08 §22)."""
    out = statement(session, ctx, sponsor_id, academic_year_id)
    tenant = tenancy.get_tenant(session)
    c.record(
        session,
        action="fee.sponsor.statement_printed",
        resource_type="fee_sponsor",
        resource_id=out.sponsor_id,
        summary={
            "academic_year_id": out.academic_year_id,
            "students": len(out.students),
        },
    )
    return templates.render_sponsor_statement(
        school_name=tenant.name,
        sponsor_name=out.sponsor_name,
        sponsor_type=TYPE_LABELS.get(out.sponsor_type, out.sponsor_type),
        pan=out.pan,
        gstin=out.gstin,
        year_label=out.academic_year_label,
        as_of=out.as_of,
        students=[
            (
                s.student_name,
                s.class_section,
                group_indian(s.expected),
                group_indian(s.received),
                group_indian(s.outstanding),
                s.status == "ended",
            )
            for s in out.students
        ],
        payments=[
            (
                templates.format_date(p.payment_date),
                templates.MODE_LABELS.get(p.mode, p.mode),
                ", ".join(p.receipt_numbers),
                group_indian(p.amount),
            )
            for p in out.payments
        ],
        totals=(
            group_indian(out.expected),
            group_indian(out.received),
            group_indian(out.outstanding),
        ),
    )


def utilisation(
    session: Session, ctx: UserContext, academic_year_id: uuid.UUID | None = None
) -> UtilisationOut:
    """Sponsor receivables and utilisation per sponsor for a year (default: current;
    ``finance.read`` or ``fee.manage``): students covered, expected, received, outstanding and
    received / expected. No student names (FR-FEE-216)."""
    c.require_school_wide(ctx, *STATEMENT_READERS)
    return _utilisation(session, ctx, academic_year_id)


def _utilisation(
    session: Session, ctx: UserContext, academic_year_id: uuid.UUID | None
) -> UtilisationOut:
    c.require_on(session, ctx)
    year_id, label = _year(session, academic_year_id)
    rows: list[Sponsorship] = []
    for status in LIVE:
        rows += srepo.list_sponsorships(session, status=status, sponsor_id=None, limit=100_000)
    x = _context(session, ctx, rows)
    rows = _in_year(x, rows, year_id)
    sponsors = srepo.sponsors_by_id(session, {r.sponsor_id for r in rows})
    per: dict[uuid.UUID, list[_Position]] = defaultdict(list)
    covered: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for r in rows:
        per[r.sponsor_id].append(_position(r, x))
        covered[r.sponsor_id].add(r.account_id)
    out_rows = []
    for sid, positions in per.items():
        sponsor = sponsors[sid]
        expected = total(p.expected for p in positions)
        received = total(p.received for p in positions)
        out_rows.append(
            UtilisationRowOut(
                sponsor_id=sid,
                sponsor_name=sponsor.name,
                sponsor_type=sponsor.sponsor_type,
                students=len(covered[sid]),
                expected=expected,
                received=received,
                outstanding=total(p.outstanding for p in positions),
                utilisation_percent=(received * HUNDRED / expected).quantize(Decimal("0.01"))
                if expected > 0
                else ZERO,
            )
        )
    out_rows.sort(key=lambda r: r.sponsor_name.lower())
    return UtilisationOut(
        academic_year_id=year_id,
        academic_year_label=label,
        as_of=c.today(session),
        rows=out_rows,
        expected=total(r.expected for r in out_rows),
        received=total(r.received for r in out_rows),
        outstanding=total(r.outstanding for r in out_rows),
    )


def utilisation_csv(
    session: Session, ctx: UserContext, academic_year_id: uuid.UUID | None = None
) -> tuple[str, str]:
    """:func:`utilisation` as CSV (``fee.report``, recent MFA sign-in; audited like the other fee
    downloads; FR-SHW-044). Sponsors' names, counts and amounts; no student names. Returns
    (filename, text)."""
    c.require_school_wide(ctx, c.REPORT)
    c.require_recent_mfa(ctx)
    out = _utilisation(session, ctx, academic_year_id)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(
        ["sponsor", "type", "students", "expected", "received", "outstanding", "paid_percent"]
    )
    for r in out.rows:
        writer.writerow(
            [
                safe_cell(v)
                for v in (
                    r.sponsor_name,
                    r.sponsor_type,
                    r.students,
                    f"{r.expected:.2f}",
                    f"{r.received:.2f}",
                    f"{r.outstanding:.2f}",
                    f"{r.utilisation_percent:.2f}",
                )
            ]
        )
    writer.writerow([])
    writer.writerow(
        ["total", "", "", f"{out.expected:.2f}", f"{out.received:.2f}", f"{out.outstanding:.2f}"]
    )
    c.record(
        session,
        action="fee.report.downloaded",
        resource_type="fee_report",
        resource_id=None,
        summary={"report": "sponsors", "rows": len(out.rows)},
    )
    year = out.academic_year_label or "no-year"
    return f"fee-sponsors-{year}.csv", buf.getvalue()


# --- other fee code -------------------------------------------------------------------------------


def sponsor_names_of_receipts(
    session: Session, receipt_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """The sponsor who paid each sponsor receipt (day report, FR-FEE-218)."""
    links = srepo.links_of_receipts(session, receipt_ids)
    if not links:
        return {}
    rows = srepo.sponsorships_by_id(session, {x.sponsorship_id for x in links.values()})
    sponsors = srepo.sponsors_by_id(session, {r.sponsor_id for r in rows.values()})
    out: dict[uuid.UUID, str] = {}
    for receipt_id, link in links.items():
        row = rows.get(link.sponsorship_id)
        sponsor = sponsors.get(row.sponsor_id) if row else None
        if sponsor is not None:
            out[receipt_id] = sponsor.name
    return out


__all__ = [
    "AmountExceedsSponsorDue",
    "NothingToSponsor",
    "SponsorInactive",
    "approve_sponsorship",
    "create_sponsor",
    "end_sponsorship",
    "get_payment",
    "get_sponsor",
    "get_sponsorship",
    "key_references",
    "list_for_account",
    "list_payments",
    "list_sponsors",
    "list_sponsorships",
    "record_payment",
    "reencrypt_batch",
    "reject_sponsorship",
    "request_sponsorship",
    "sponsor_names_of_receipts",
    "statement",
    "statement_page",
    "update_sponsor",
    "utilisation",
    "utilisation_csv",
    "withdraw_sponsorship",
]
