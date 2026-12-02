"""A financing partner's settlement report: upload, matching, review queue (US-2120;
FR-FEE-167..171; ADR-0063). Internal: other modules use ``app.fees.service``.

- **Read, then delete.** The uploaded ``import_file`` (CSV or XLSX, at most 2 MB and 5,000
  lines, the caller's own upload) is read and deleted in its own transaction (retention reason
  ``financing_settlement_read``); the parse is :mod:`app.fees.financing_parse` (formula cells and
  printed Aadhaar numbers refused, unreadable rows refused with their row numbers).
- **Idempotent.** Each settlement reference of a partner is stored once
  (``UNIQUE (tenant_id, partner_id, reference)``): uploading the same report again, or an
  overlapping one, posts nothing twice; repeated lines are counted as ``duplicate``.
- **Matching, never forcing.** A line settles the one awaiting financed payment of the same
  partner with the partner's id for the student (``partner_ref``) or, failing that, of the
  student with the line's admission number; the settled amount plus the partner's fee must equal
  the financed amount and every line must still be due. Anything else goes to the review queue
  with its reason (no student, several, no financed payment, amount differs, no longer due,
  ...). A person then matches a line to a financed payment (the same checks) or ignores it with
  a reason; nothing is posted on a guess.
- **Audit**: ``fee.financing.settlement_read`` (document id, kind, size),
  ``fee.financing.settlements_imported`` (counts), ``fee.financing.settled`` per posted line,
  ``fee.financing.line_ignored`` (reason code).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_logger
from app.core.spreadsheet import CSV_MIME, XLSX_MIME, FileKind, SpreadsheetError, raw_rows
from app.documents import service as documents
from app.fees import _common as c
from app.fees import financing as fin
from app.fees import financing_repository as frepo
from app.fees import ledger
from app.fees import repository as repo
from app.fees.financing_models import (
    FinancedPayment,
    FinancingPartner,
    SettlementImport,
    SettlementLine,
)
from app.fees.financing_parse import ParsedSettlement, SettlementRefused, parse_settlements
from app.fees.financing_schemas import (
    CandidateOut,
    LineIgnoreIn,
    LineMatchIn,
    SettlementImportDetailOut,
    SettlementImportIn,
    SettlementImportOut,
    SettlementLineOut,
    SettlementReviewOut,
)
from app.fees.money import ZERO, total
from app.identity import service as identity
from app.students import service as students
from app.students.schemas import SearchFilters, StudentSummary

log = get_logger(__name__)

RETENTION_REASON: Final = "financing_settlement_read"
_MIME_KINDS: Final[dict[str, FileKind]] = {XLSX_MIME: "xlsx", CSV_MIME: "csv"}
_CANDIDATES_MAX: Final = 10
_REFUSED_DETAIL: Final = {
    "aadhaar_in_file": "Don't put Aadhaar numbers in the settlement report. Remove them and "
    "upload it again.",
    "formula_cell": "The report has formulas. Download it again from the partner and upload that "
    "file without changing it.",
    "too_many_lines": "The report has more than 5,000 settlements. Upload it in parts.",
    "no_header": "SchoolOS could not find the report's column headings (settlement date, "
    "reference and settled amount). Download it again from the partner as CSV or Excel.",
    "no_lines": "The report has no settlements.",
    "rows_unreadable": "Some rows cannot be read (dates, references or amounts). Fix them in the "
    "partner's report and upload it again; nothing was recorded.",
}


def _refused(code: str, issues: Sequence[tuple[int, str, str]] = ()) -> ValidationFailed:
    errors = [c.error("document_id", code)] + [
        {"field": f"row {row} {col}", "code": icode, "message_key": f"errors.{icode}"}
        for row, col, icode in issues
    ]
    detail = _REFUSED_DETAIL.get(
        code, "This settlement report cannot be read. Download it again and upload it."
    )
    return ValidationFailed(errors, detail=detail)


# --- outputs --------------------------------------------------------------------------------------


def _import_out(
    row: SettlementImport, partners: dict[uuid.UUID, FinancingPartner], names: dict[uuid.UUID, str]
) -> SettlementImportOut:
    partner = partners.get(row.partner_id)
    return SettlementImportOut(
        id=row.id,
        partner_id=row.partner_id,
        partner_name=partner.display_name if partner else "",
        source="manual" if row.source == "manual" else "csv",
        line_count=row.line_count,
        posted_count=row.posted_count,
        review_count=row.review_count,
        duplicate_count=row.duplicate_count,
        imported_by_name=names.get(row.imported_by),
        imported_at=row.imported_at,
    )


def _imports_out(session: Session, rows: Sequence[SettlementImport]) -> list[SettlementImportOut]:
    partners = frepo.partners_by_id(session, {r.partner_id for r in rows})
    names = identity.member_display_names(session, {r.imported_by for r in rows})
    return [_import_out(r, partners, names) for r in rows]


def _same(a: str | None, b: str | None) -> bool:
    return bool(a and b and a.strip().casefold() == b.strip().casefold())


def _lines_out(
    session: Session, ctx: UserContext, rows: Sequence[SettlementLine]
) -> list[SettlementLineOut]:
    partners = frepo.partners_by_id(session, {r.partner_id for r in rows})
    numbers = {
        r.id: r.receipt_number
        for r in repo.receipts_by_id(
            session, {x.receipt_id for x in rows if x.receipt_id is not None}
        ).values()
    }
    review = [r for r in rows if r.status == "needs_review"]
    awaiting: dict[uuid.UUID, list[FinancedPayment]] = {}
    for pid in {r.partner_id for r in review}:
        awaiting[pid] = frepo.awaiting_of_partner(session, pid)
    accounts = repo.accounts_by_id(
        session, {f.account_id for rows_ in awaiting.values() for f in rows_}
    )
    summaries = students.summaries(session, ctx, {a.student_id for a in accounts.values()})

    def who(f: FinancedPayment) -> StudentSummary | None:
        account = accounts.get(f.account_id)
        return summaries.get(account.student_id) if account else None

    def candidates(line: SettlementLine) -> list[CandidateOut]:
        pool = awaiting.get(line.partner_id, [])
        picked = [
            f
            for f in pool
            if _same(f.partner_ref, line.partner_student_ref)
            or _same((who(f) or _NO_ONE).admission_no, line.admission_no)
        ]
        if not picked:
            picked = [f for f in pool if f.amount == line.gross_amount]
        out = []
        for f in picked[:_CANDIDATES_MAX]:
            s = who(f)
            out.append(
                CandidateOut(
                    financed_payment_id=f.id,
                    student_name=s.display_name if s else None,
                    admission_no=s.admission_no if s else None,
                    class_section=s.class_section if s else None,
                    partner_ref=f.partner_ref,
                    amount=f.amount,
                )
            )
        return out

    out: list[SettlementLineOut] = []
    for r in rows:
        partner = partners.get(r.partner_id)
        out.append(
            SettlementLineOut(
                id=r.id,
                import_id=r.import_id,
                partner_id=r.partner_id,
                partner_name=partner.display_name if partner else "",
                line_no=r.line_no,
                settlement_date=r.settlement_date,
                reference=r.reference,
                admission_no=r.admission_no,
                partner_student_ref=r.partner_student_ref,
                amount=r.amount,
                deduction=r.deduction,
                gross_amount=r.gross_amount,
                status=r.status,
                review_reason=r.review_reason,
                financed_payment_id=r.financed_payment_id,
                receipt_id=r.receipt_id,
                receipt_number=numbers.get(r.receipt_id) if r.receipt_id else None,
                ignore_reason=r.ignore_reason,
                candidates=candidates(r) if r.status == "needs_review" else [],
                version=r.version,
            )
        )
    return out


class _NoOne:
    admission_no: str | None = None


_NO_ONE: Final = _NoOne()


# --- upload ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Read:
    data: bytes
    kind: FileKind
    deleted_at: dt.datetime
    today: dt.date


def _consume(ctx: UserContext, document_id: uuid.UUID) -> _Read:
    """Read the caller's own ``import_file`` and delete it, committed in its own transaction.
    404 when not visible or uploaded by someone else; 409 ``document_not_ready`` while the virus
    check runs; 415/413 for other types or sizes."""
    spec = fin.config().settlement_file
    with tenant_session(ctx.tenant_id, ctx.user_id) as session:
        fin.require_enabled(session, ctx)
        c.require_school_wide(ctx, c.RECONCILE)
        if not documents.is_own_upload(session, ctx, document_id):
            raise NotFound("Document not found")
        obj = documents.document_object(session, document_id)
        if obj.purpose != "import_file":
            raise ValidationFailed([c.error("document_id", "not_an_import_file")])
        kind = _MIME_KINDS.get(obj.mime_type)
        if kind is None:
            raise documents.UnsupportedFileType("Upload the settlement report as CSV or XLSX.")
        if obj.size_bytes > spec.max_file_bytes:
            raise documents.FileTooLarge("A settlement report can be at most 2 MB.")
        data = documents.read_document_object(session, obj)
        documents.delete_for_retention(session, document_id, reason=RETENTION_REASON)
        c.record(
            session,
            action="fee.financing.settlement_read",
            resource_type="document",
            resource_id=document_id,
            summary={"file_kind": kind, "size_bytes": len(data)},
        )
        return _Read(data=data, kind=kind, deleted_at=c.now(session), today=c.today(session))


@dataclass(slots=True)
class _Plan:
    parsed: ParsedSettlement
    financed: FinancedPayment | None
    reason: str | None
    fitted: fin.Fit | None = None


class _Matcher:
    """Finds the financed payment of each line (one partner, one upload)."""

    def __init__(self, session: Session, ctx: UserContext, partner_id: uuid.UUID) -> None:
        self.session = session
        self.ctx = ctx
        self.pool = frepo.awaiting_of_partner(session, partner_id, lock=True)
        self.accounts = repo.accounts_by_id(session, {f.account_id for f in self.pool})
        self.used: set[uuid.UUID] = set()

    def _students(self, admission_no: str) -> list[StudentSummary]:
        page = students.search(
            self.session, self.ctx, SearchFilters(admission_no=admission_no), limit=5
        )
        return [s for s in page.data if _same(s.admission_no, admission_no)]

    def match(self, p: ParsedSettlement) -> tuple[FinancedPayment | None, str | None]:
        free = [f for f in self.pool if f.id not in self.used]
        cands: list[FinancedPayment] = []
        if p.partner_student_ref:
            cands = [f for f in free if _same(f.partner_ref, p.partner_student_ref)]
        if not cands and p.admission_no:
            found = self._students(p.admission_no)
            if not found:
                return None, "no_student"
            if len(found) > 1:
                return None, "several_students"
            sid = found[0].id
            cands = [
                f for f in free if (a := self.accounts.get(f.account_id)) and a.student_id == sid
            ]
            if not cands:
                has_account = bool(repo.accounts_of_students(self.session, [sid]))
                return None, "no_financed_payment" if has_account else "no_account"
        if not cands:
            return None, "no_financed_payment"
        gross = p.amount + p.deduction
        if len(cands) > 1:
            exact = [f for f in cands if f.amount == gross]
            if len(exact) != 1:
                return None, "several_financed_payments"
            cands = exact
        return cands[0], None


def import_settlements(ctx: UserContext, data: SettlementImportIn) -> SettlementImportDetailOut:
    """Read a partner's settlement report (``fee.reconcile``): the file is deleted once read;
    each new settlement either posts its receipt (an exact match) or waits for review. 422 with
    row numbers when the report cannot be read; 409 ``partner_inactive``, ``day_closed``,
    ``document_not_ready``; 404 ``financing_off``."""
    read = _consume(ctx, data.document_id)
    spec = fin.config().settlement_file
    try:
        parsed = parse_settlements(raw_rows(read.data, read.kind, spec), spec, today=read.today)
    except SpreadsheetError as exc:
        raise _refused(exc.code) from None
    except SettlementRefused as exc:
        raise _refused(exc.code, [(i.row, i.column, i.code) for i in exc.issues]) from None
    sha = hashlib.sha256(read.data).digest()
    with tenant_session(ctx.tenant_id, ctx.user_id) as session:
        fin.require_enabled(session, ctx)
        c.require_school_wide(ctx, c.RECONCILE)
        frepo.lock_settlements(session)
        partner = fin.active_partner(session, data.partner_id)
        today = c.today(session)
        known = frepo.known_references(session, partner.id, [p.reference for p in parsed])
        fresh = [p for p in parsed if p.reference not in known]
        matcher = _Matcher(session, ctx, partner.id)
        # Lock order (FR-FEE-282): every account a line may settle, by id, then the day.
        repo.lock_accounts(session, {f.account_id for f in matcher.pool})
        c.ensure_day_open(session, today)
        plans: list[_Plan] = []
        for p in fresh:
            financed, reason = matcher.match(p)
            plan = _Plan(parsed=p, financed=financed, reason=reason)
            if financed is not None:
                fitted = fin.fit(session, financed, p.amount + p.deduction, today)
                if fitted.reason is not None:
                    plan.reason = fitted.reason
                else:
                    plan.fitted = fitted
                    matcher.used.add(financed.id)
            plans.append(plan)
        posted = sum(1 for x in plans if x.fitted is not None)
        with fin.db_errors():
            imported = frepo.insert_import(
                session,
                {
                    "id": new_id(),
                    "partner_id": partner.id,
                    "source": "csv",
                    "file_sha256": sha,
                    "line_count": len(parsed),
                    "posted_count": posted,
                    "review_count": len(plans) - posted,
                    "duplicate_count": len(parsed) - len(fresh),
                    "imported_by": ctx.membership_id,
                    "file_deleted_at": read.deleted_at,
                },
            )
        for plan in plans:
            if plan.fitted is not None and plan.financed is not None:
                fin.close_links(session, ctx, plan.financed)
        for plan in plans:
            _write_line(session, ctx, imported, partner, plan, today)
        c.record(
            session,
            action="fee.financing.settlements_imported",
            resource_type="fee_financing_settlement",
            resource_id=imported.id,
            summary={
                "partner_id": partner.id,
                "file_kind": read.kind,
                "lines": imported.line_count,
                "posted": imported.posted_count,
                "review": imported.review_count,
                "duplicates": imported.duplicate_count,
            },
        )
        log.info("fees.financing_imported", resource_id=imported.id, count=imported.line_count)
        return _detail(session, ctx, imported)


def _write_line(  # noqa: PLR0917 - one call site
    session: Session,
    ctx: UserContext,
    imported: SettlementImport,
    partner: FinancingPartner,
    plan: _Plan,
    today: dt.date,
) -> None:
    p = plan.parsed
    receipt = None
    if plan.fitted is not None and plan.financed is not None:
        receipt = fin.post(
            session,
            ctx,
            financed=plan.financed,
            partner=partner,
            fitted=plan.fitted,
            settlement_date=p.settlement_date,
            reference=p.reference,
            today=today,
        )
    with fin.db_errors():
        line = frepo.insert_line(
            session,
            {
                "id": new_id(),
                "import_id": imported.id,
                "partner_id": partner.id,
                "line_no": p.line_no,
                "settlement_date": p.settlement_date,
                "reference": p.reference,
                "admission_no": p.admission_no,
                "partner_student_ref": p.partner_student_ref,
                "amount": p.amount,
                "deduction": p.deduction,
                "status": "posted" if receipt is not None else "needs_review",
                "review_reason": None if receipt is not None else plan.reason,
                "financed_payment_id": plan.financed.id if receipt and plan.financed else None,
                "receipt_id": receipt.id if receipt is not None else None,
            },
        )
    if receipt is not None and plan.financed is not None:
        fin.record_cost(session, ctx, line, receipt, today)
        fin.audit_settled(session, line, receipt, plan.financed)


# --- reads ----------------------------------------------------------------------------------------


def _detail(session: Session, ctx: UserContext, row: SettlementImport) -> SettlementImportDetailOut:
    return SettlementImportDetailOut(
        settlement=_imports_out(session, [row])[0],
        lines=_lines_out(session, ctx, frepo.lines_of_import(session, row.id)),
    )


def list_imports(session: Session, ctx: UserContext, *, limit: int) -> list[SettlementImportOut]:
    """Settlement uploads and manual entries, newest first (``fee.reconcile``)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.RECONCILE)
    return _imports_out(session, frepo.list_imports(session, limit))


def get_import(
    session: Session, ctx: UserContext, import_id: uuid.UUID
) -> SettlementImportDetailOut:
    """One upload with its lines (``fee.reconcile``)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.RECONCILE)
    row = frepo.get_import(session, import_id)
    if row is None:
        raise NotFound("Settlement upload not found")
    return _detail(session, ctx, row)


def review_queue(session: Session, ctx: UserContext) -> SettlementReviewOut:
    """Settlement lines waiting for a person, oldest first, with the financed payments each may
    settle (``fee.reconcile``)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.RECONCILE)
    limit = fin.config().limits.review_page_max
    rows = frepo.lines_by_status(session, "needs_review", limit)
    return SettlementReviewOut(
        lines=_lines_out(session, ctx, rows), total=frepo.count_lines(session, "needs_review")
    )


def review_totals(session: Session) -> tuple[int, Decimal]:
    rows = frepo.lines_by_status(session, "needs_review", 100000)
    return len(rows), total(r.gross_amount for r in rows) if rows else ZERO


# --- decisions ------------------------------------------------------------------------------------


def _line_for_decision(session: Session, line_id: uuid.UUID) -> SettlementLine:
    line = frepo.get_line(session, line_id, lock=True)
    if line is None:
        raise NotFound("Settlement line not found")
    if line.status != "needs_review":
        raise Conflict(
            "Someone already decided this settlement line. Reload to see it.", code="line_decided"
        )
    return line


def match_line(
    session: Session, ctx: UserContext, line_id: uuid.UUID, data: LineMatchIn
) -> SettlementLineOut:
    """Settle the chosen financed payment with this line (``fee.reconcile``): the same partner,
    the settled amount plus the partner's fee equal to the financed amount, every line still due
    (409 ``partner_differs``, ``amount_differs``, ``exceeds_due``, ``not_collectable``,
    ``account_closed``; never forced), and the day open. 409 ``line_decided``,
    ``financed_payment_decided``. The receipt is posted in the same transaction."""
    fin.require_enabled(session, ctx)
    c.require_school_wide(ctx, c.RECONCILE)
    frepo.lock_settlements(session)
    line = _line_for_decision(session, line_id)
    financed = frepo.get_financed(session, data.financed_payment_id, lock=True)
    if financed is None:
        raise NotFound("Financed payment not found")
    if financed.status != "awaiting":
        raise Conflict(
            "This financed payment is already settled or withdrawn. Reload to see it.",
            code="financed_payment_decided",
        )
    if financed.partner_id != line.partner_id:
        raise fin.SettlementMismatch("partner_differs")
    partner = fin.active_partner(session, line.partner_id)
    today = c.today(session)
    ledger.load_account(session, financed.account_id, lock=True)  # before the day (FR-FEE-282)
    c.ensure_day_open(session, today)
    fitted = fin.fit(session, financed, line.gross_amount, today)
    if fitted.reason is not None:
        raise fin.SettlementMismatch(fitted.reason)
    fin.close_links(session, ctx, financed)
    receipt = fin.post(
        session,
        ctx,
        financed=financed,
        partner=partner,
        fitted=fitted,
        settlement_date=line.settlement_date,
        reference=line.reference,
        today=today,
    )
    with fin.db_errors():
        line = frepo.update_line(
            session,
            line.id,
            {
                "status": "posted",
                "financed_payment_id": financed.id,
                "receipt_id": receipt.id,
                "decided_by": ctx.membership_id,
                "decided_at": c.now(session),
            },
        )
    fin.record_cost(session, ctx, line, receipt, today)
    fin.audit_settled(session, line, receipt, financed)
    return _lines_out(session, ctx, [line])[0]


def ignore_line(
    session: Session, ctx: UserContext, line_id: uuid.UUID, data: LineIgnoreIn
) -> SettlementLineOut:
    """Mark a settlement line as not for a fee financed here, with a reason code
    (``fee.reconcile``). 409 ``line_decided``. Audited."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.RECONCILE)
    line = _line_for_decision(session, line_id)
    with fin.db_errors():
        line = frepo.update_line(
            session,
            line.id,
            {
                "status": "ignored",
                "ignore_reason": data.reason,
                "decided_by": ctx.membership_id,
                "decided_at": c.now(session),
            },
        )
    c.record(
        session,
        action="fee.financing.line_ignored",
        resource_type="fee_financing_settlement_line",
        resource_id=line.id,
        summary={"reason": data.reason, "partner_id": line.partner_id},
    )
    return _lines_out(session, ctx, [line])[0]


__all__ = [
    "RETENTION_REASON",
    "get_import",
    "ignore_line",
    "import_settlements",
    "list_imports",
    "match_line",
    "review_queue",
    "review_totals",
]
