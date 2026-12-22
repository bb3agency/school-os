"""Fee ledger and receipts public API (R2-1B; ADR-0042; US-2101..US-2106, US-2110;
FR-FEE-001..014, FR-FEE-018..030). Other modules call only this module.

- **Gate (FR-FEE-001).** Fees are on for a school only when the platform flag ``fees.enabled``
  is on for it AND the school's own setting ``fees_enabled`` is true (the alongside mode lists
  ``fees`` as hidden and the setting is how the owner turns it on, ADR-0041). Otherwise every
  route answers 404 ``module_hidden``.
- **Permissions (docs/07 §6.2).** School-wide only (FR-FEE-024); teachers have none.
- **Money (FR-FEE-028).** ``Decimal`` rupees, ``numeric(14,2)``; no float anywhere, no paise.
- **Ledger (FR-FEE-006).** Append-only; balances are sums of entries.
- **Receipts (FR-FEE-010/011).** One gap-free series per school and financial year; content
  frozen with a SHA-256; never edited (cancellation is a new record).
- **Never on a TC (FR-FEE-030).** Nothing here is called by the certificate flow to block or
  print anything; :func:`account_summary` is information for holders of ``finance.read``.

Internal modules: ``setup`` (settings, heads, plans), ``ledger`` (accounts and dues),
``receipts``, ``approvals`` (maker-checker requests), ``late_fees``, ``reports``; R2-2E:
``upi`` (UPI settings, QR, UTR check, report) and ``statements`` (bank statements, proposals,
UPI confirmations, exceptions).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core import purge as purging
from app.core.records import RecordTable
from app.fees import _common as c
from app.fees import (
    addons,
    approvals,
    arrears,
    ask,
    autopay,
    bank_matching,
    exam_dues,
    family,
    financing,
    financing_reports,
    financing_settlements,
    followups,
    ledger,
    online,
    papers,
    parent_pages,
    period_reports,
    receipts,
    refund_hooks,
    reports,
    setup,
    siblings,
    sponsors,
    statements,
    structure_notice,
    tally_feed,
    tax_certificates,
    upi,
)
from app.fees import addons_repository as addon_repo
from app.fees import autopay_repository as autopay_repo
from app.fees import bank_matching_repository as bm_repo
from app.fees import financing_repository as fin_repo
from app.fees import late_fees as late
from app.fees import online_repository as orepo
from app.fees import repository as repo
from app.fees import sibling_repository as sibling_repo
from app.fees import sponsor_repository as sponsor_repo
from app.fees import tax_repository as trepo
from app.fees import upi_repository as upi_repo
from app.fees._common import (
    COLLECT,
    CONCESSION_APPROVE,
    CONCESSION_REQUEST,
    FOLLOWUP,
    MANAGE,
    READ,
    RECEIPT_CANCEL,
    RECONCILE,
    REFUND_APPROVE,
    REFUND_REQUEST,
    REPORT,
    DayClosed,
    ModuleHidden,
    SelfApprovalForbidden,
    fees_on,
)
from app.fees.money import ZERO
from app.fees.online_schemas import PaymentLinkInfo
from app.fees.receipts import MESSAGE_EVENT, RENDER_EVENT, RENDER_TASK
from app.fees.schemas import (
    DueLine,
    FeeAccountSummary,
    InstalmentDue,
    ModeDetailsIn,
    ReceiptCreate,
    StudentDues,
)
from app.fees.subjects import fee_targets_of_student, subject_report
from app.tenancy import service as tenancy

# --- routes' operations (re-exported for app.fees.api) --------------------------------------------

status = setup.status
get_settings = setup.get_settings
put_settings = setup.put_settings
list_heads = setup.list_heads
create_head = setup.create_head
update_head = setup.update_head
list_plans = setup.list_plans
get_plan = setup.get_plan
create_plan = setup.create_plan
update_plan = setup.update_plan
activate_plan = setup.activate_plan
new_version = setup.new_version
apply_plan = setup.apply_plan
plan_differences = setup.plan_differences
propose_adjustments = setup.propose_adjustments

search_accounts = ledger.search_accounts
get_account = ledger.get_account
statement = ledger.statement
accounts_of_student = ledger.accounts_of_student

issue_receipt = receipts.issue_receipt
get_receipt = receipts.get_receipt
list_receipts = receipts.list_receipts
print_page = receipts.print_page
due_slips_page = papers.slips_page
fee_statement_page = papers.statement_page
download_url = receipts.download_url
retry_render = receipts.retry_render
render_pdf = receipts.render_pdf
mark_pdf_failed = receipts.mark_pdf_failed

list_concessions = approvals.list_concessions
request_concession = approvals.request_concession
approve_concession = approvals.approve_concession
reject_concession = approvals.reject_concession
withdraw_concession = approvals.withdraw_concession
list_adjustments = approvals.list_adjustments
request_adjustment = approvals.request_adjustment
approve_adjustment = approvals.approve_adjustment
reject_adjustment = approvals.reject_adjustment
withdraw_adjustment = approvals.withdraw_adjustment
request_cancellation = approvals.request_cancellation
approve_cancellation = approvals.approve_cancellation
reject_cancellation = approvals.reject_cancellation
withdraw_cancellation = approvals.withdraw_cancellation
request_refund = approvals.request_refund
approve_refund = approvals.approve_refund
reject_refund = approvals.reject_refund
withdraw_refund = approvals.withdraw_refund
approvals_inbox = approvals.approvals
voucher_page = approvals.voucher_page

daily_report = reports.daily_report
daily_print = reports.daily_print
daily_csv = reports.daily_csv
close_day = reports.close_day
dues_list = reports.dues_list
dues_csv = reports.dues_csv
# FM-01 earlier-year dues (FR-FEE-031..045; D84)
student_years = arrears.student_years
left_with_dues = arrears.left_with_dues
left_with_dues_csv = reports.left_with_dues_csv
# R2-3J: the accounts of a manual WhatsApp fee reminder (FR-MSG-025; messaging.sends)
ReminderAccount = reports.ReminderAccount
reminder_accounts = reports.reminder_accounts
# FM-04 accountant and management reports (FR-FEE-061..075)
collection_register = period_reports.collection_register
collection_print = period_reports.collection_print
collection_download = period_reports.collection_download
dcb = period_reports.dcb
dcb_download = period_reports.dcb_download
registers = period_reports.registers
register_download = period_reports.register_download
ageing = period_reports.ageing
# FR-FEE-143..159: the "before exams" dues picture, its prints and the wave's audience (D89)
exam_choices = exam_dues.exam_choices
exam_dues_view = exam_dues.exam_dues
exam_dues_list_page = exam_dues.dues_list_page
exam_dues_summary_page = exam_dues.count_summary_page
ExamWaveAudience = exam_dues.WaveAudience
ExamWaveStudent = exam_dues.WaveStudent
exam_wave_students = exam_dues.wave_students
ageing_download = period_reports.ageing_download
series_check = period_reports.series_check
year_end_pack = period_reports.year_end_pack

post_late_fees = late.post_for_school

# FM-07 family counter (FR-FEE-101..112) and FM-10 fee structure notice (FR-FEE-113..125); D86
family_counter = family.family_counter
issue_family_payment = family.issue_family_payment
family_slip = family.slip_page
family_receipts = family.receipts_page
fee_structure_notice = structure_notice.structure_notice
fee_structure_notice_print = structure_notice.notice_print
fee_structure_changes = structure_notice.structure_changes

# R2-2E UPI and bank statements (ADR-0042 decision 9; FR-FEE-014..017)
get_upi_settings = upi.get_settings
put_upi_settings = upi.put_settings
upi_qr_svg = upi.qr_image
check_utr = upi.check_utr
upi_report = upi.report
upi_exception_counts = upi.exception_counts
statement_presets = statements.presets
import_statement = statements.import_statement
list_statements = statements.list_statements
get_statement = statements.get_statement
confirm_statement = statements.confirm
match_line = statements.match
ignore_line = statements.ignore
rematch = statements.rematch
upi_exceptions = statements.exceptions
erase_statement_narrations = statements.erase_old_narrations

# FM-08 cheque status and the deposit list (FR-FEE-131..140; app.fees.api_bank_matching)
list_cheques = bank_matching.list_cheques
mark_cheques_deposited = bank_matching.mark_deposited
mark_cheque_returned = bank_matching.mark_returned
cheque_deposit_slip_page = bank_matching.deposit_slip_page

# Fee financing partners: settlement recording only (FR-FEE-160..179; ADR-0063;
# app.fees.api_financing)
get_financing_settings = financing.get_settings
put_financing_settings = financing.put_settings
list_financing_partners = financing.list_partners
create_financing_partner = financing.create_partner
update_financing_partner = financing.update_partner
list_account_financed_payments = financing.list_for_account
list_financed_payments = financing.list_financed
get_financed_payment = financing.get_financed
create_financed_payment = financing.create_financed
withdraw_financed_payment = financing.withdraw_financed
settle_financed_payment = financing.settle_manually
clawback_financed_payment = financing.clawback
import_financing_settlements = financing_settlements.import_settlements
list_financing_settlements = financing_settlements.list_imports
get_financing_settlement = financing_settlements.get_import
financing_review_queue = financing_settlements.review_queue
match_financing_line = financing_settlements.match_line
ignore_financing_line = financing_settlements.ignore_line
financing_report = financing_reports.report
financing_report_csv = financing_reports.report_csv

# FM-11 sponsor and scheme payers (FR-FEE-200..225; app.fees.api_sponsors)
list_sponsors = sponsors.list_sponsors
get_sponsor = sponsors.get_sponsor
create_sponsor = sponsors.create_sponsor
update_sponsor = sponsors.update_sponsor
list_sponsorships = sponsors.list_sponsorships
list_account_sponsorships = sponsors.list_for_account
get_sponsorship = sponsors.get_sponsorship
request_sponsorship = sponsors.request_sponsorship
approve_sponsorship = sponsors.approve_sponsorship
reject_sponsorship = sponsors.reject_sponsorship
withdraw_sponsorship = sponsors.withdraw_sponsorship
end_sponsorship = sponsors.end_sponsorship
record_sponsor_payment = sponsors.record_payment
list_sponsor_payments = sponsors.list_payments
get_sponsor_payment = sponsors.get_payment
sponsor_statement = sponsors.statement
sponsor_statement_page = sponsors.statement_page
sponsor_utilisation = sponsors.utilisation
sponsor_utilisation_csv = sponsors.utilisation_csv

# Sibling concessions (FR-FEE-226..245; app.fees.api_siblings)
get_sibling_rule = siblings.get_rule
save_sibling_rule = siblings.save_rule
sibling_suggestions = siblings.suggestions
request_sibling_concessions = siblings.request_concessions
request_sibling_concession_ends = siblings.request_ends
sibling_concession_report = siblings.report
# Wave F10 (FR-FEE-266..275): tell concession requesters about new suggestions (counts).
notify_new_sibling_suggestions = siblings.notify_new_suggestions

# FM-09 fee follow-up log (FR-FEE-246..265; ADR-0073; app.fees.api_followups)
followup_log = followups.account_log
record_followup = followups.record
fee_promises = followups.promises
FOLLOWUP_PAUSED_REASON = followups.PAUSED_REASON
PausedReminders = followups.PausedReminders
# Reminder sends skip accounts paused on the send day (FR-FEE-251; messaging.sends).
reminders_paused_on = followups.paused_on
# The weekly management brief's follow-up counts (FR-FEE-258; app.brief).
followup_counts_between = followups.school_counts
# Retention (FR-FEE-260; beat fees.purge_followups, catalogued in app/privacy/holds.yaml).
FOLLOWUP_PURGE_JOB = followups.PURGE_JOB
purge_followups = followups.purge_expired


# --- data contract for other modules (R2-2F Ask, R2-3G sending, R2-3H parent pages) -------------

# R2-4: Ask's get_fee_dues on the fee ledger (FR-KB-044, US-2112): finance.read school-wide,
# 404 module_hidden while fees are off; amounts and display fields only.
AskStudentFees = ask.AskStudentFees
AskSchoolFees = ask.AskSchoolFees
AskClassFees = ask.AskClassFees
AskInstalment = ask.AskInstalment
ask_student_fees = ask.student_fees
ask_school_fees = ask.school_fees
earlier_years_overdue = arrears.earlier_years_overdue  # FR-FYR-007 (app.brief)


def enabled(session: Session, tenant_id: uuid.UUID) -> bool:
    """Whether fees are on for the school of ``session`` (flag and school setting)."""
    return fees_on(session, tenant_id)


def opened(session: Session, tenant_id: uuid.UUID) -> bool:
    """Whether SchoolOS opened fees for the school, whatever the school's own switch says (the
    go-live checklist, FR-WALK-014)."""
    return c.opened(session, tenant_id)


def account_summary(
    session: Session,
    student_ids: Collection[uuid.UUID],
    *,
    academic_year_id: uuid.UUID | None = None,
) -> dict[uuid.UUID, FeeAccountSummary]:
    """Balance, overdue amount, oldest due date and last payment of each student's fee account
    for the year (current unless given). IDs and amounts only; no permission check: callers
    decide who may see fee data (``finance.read``, FR-FEE-024) and never print it on a
    certificate or block one with it (FR-FEE-030)."""
    year_id = academic_year_id
    if year_id is None:
        current = tenancy.get_current_academic_year(session)
        if current is None:
            return {}
        year_id = current.id
    accounts = repo.accounts_for_year(session, year_id, list(student_ids))
    dues = ledger.dues_of(session, accounts, c.today(session))
    last = repo.last_payment_dates(session, [a.id for a in accounts])
    return {
        a.student_id: FeeAccountSummary(
            student_id=a.student_id,
            account_id=a.id,
            academic_year_id=a.academic_year_id,
            balance=dues[a.id].balance,
            overdue=dues[a.id].overdue,
            oldest_due_on=dues[a.id].oldest_due_on,
            last_payment_on=last.get(a.id),
        )
        for a in accounts
    }


def student_position(session: Session, student_id: uuid.UUID) -> FeeAccountSummary | None:
    """What one student owes over the current and every earlier year together (the note beside a
    transfer certificate, FR-FYR-006): a child who leaves after the new year began owes last
    year's fees on last year's account. The account is the oldest one with a balance. ``None``
    without a fee account. No permission check, as :func:`account_summary`."""
    years = arrears.years_in_view(session)
    if years is None:
        return None
    accounts = arrears.accounts_of(session, years, [student_id])
    if not accounts:
        return None
    accounts.sort(key=lambda a: years.order(a.academic_year_id))
    dues = ledger.dues_of(session, accounts, c.today(session))
    last = repo.last_payment_dates(session, [a.id for a in accounts])
    main = next((a for a in accounts if dues[a.id].balance > 0), accounts[-1])
    oldest = [d for a in accounts if (d := dues[a.id].oldest_due_on) is not None]
    return FeeAccountSummary(
        student_id=student_id,
        account_id=main.id,
        academic_year_id=main.academic_year_id,
        balance=sum((dues[a.id].balance for a in accounts), ZERO),
        overdue=sum((dues[a.id].overdue for a in accounts), ZERO),
        oldest_due_on=min(oldest) if oldest else None,
        last_payment_on=max(last.values()) if last else None,
    )


@dataclass(frozen=True, slots=True)
class FeeStructureHead:
    name: str
    annual_amount: Decimal


@dataclass(frozen=True, slots=True)
class FeeStructureRow:
    """One class's general fee plan (no category) as published: heads and annual amounts."""

    class_id: uuid.UUID
    heads: tuple[FeeStructureHead, ...]
    annual_total: Decimal


def fee_structure(session: Session, academic_year_id: uuid.UUID) -> list[FeeStructureRow]:
    """The school's fee structure for a year (R3-1C CBSE disclosure, ADR-0051; FR-DISC-003):
    the active general plan (no category) of each class, its heads and annual amounts. Plans
    only: no account, student or payment data. No permission check: the caller
    (``disclosure.edit``) decides; callers check :func:`enabled` first."""
    plans = [
        p
        for p in repo.list_plans(session, academic_year_id=academic_year_id, status="active")
        if p.category_code is None
    ]
    lines = repo.plan_lines(session, [p.id for p in plans])
    heads = repo.heads_by_id(session)
    by_plan: dict[uuid.UUID, list[FeeStructureHead]] = {}
    for line in lines:
        head = heads.get(line.head_id)
        by_plan.setdefault(line.plan_id, []).append(
            FeeStructureHead(name=head.name if head else "", annual_amount=line.annual_amount)
        )
    out: list[FeeStructureRow] = []
    for plan in plans:
        items = tuple(by_plan.get(plan.id, ()))
        total = sum((h.annual_amount for h in items), ZERO)
        out.append(FeeStructureRow(class_id=plan.class_id, heads=items, annual_total=total))
    return out


def dues_for_student(
    session: Session, student_id: uuid.UUID, *, academic_year_id: uuid.UUID | None = None
) -> StudentDues | None:
    """What a student owes per instalment now (the parent dues page and fee reminders; no
    permission check, the caller decides who sees it). ``None`` without an account."""
    summary = account_summary(session, [student_id], academic_year_id=academic_year_id)
    found = summary.get(student_id)
    if found is None:
        return None
    account = ledger.load_account(session, found.account_id)
    today = c.today(session)
    dues = ledger.dues_for(session, account, today)
    per: dict[int, list[DueLine]] = {}
    for _, line in dues.lines:
        # Positive dues only, as the counter and the payment link (FR-PAY-006).
        if line.collectable and line.due > 0:
            per.setdefault(line.instalment_no, []).append(line)
    instalments = []
    for no in sorted(per):
        lines = per[no]
        due = sum((x.due for x in lines), ZERO)
        if due <= 0:
            continue
        first = lines[0]
        instalments.append(
            InstalmentDue(
                instalment_no=no,
                label=first.label,
                due_on=first.due_on,
                due=due,
                overdue=any(x.overdue for x in lines),
            )
        )
    return StudentDues(
        student_id=student_id,
        account_id=account.id,
        instalments=instalments,
        total_due=sum((i.due for i in instalments), ZERO),
        as_of=today,
    )


PaymentsNotConnected = online.PaymentsNotConnected


def create_payment_intent(
    session: Session,
    account_id: uuid.UUID,
    instalments: Collection[int],
    *,
    created_via: str,
    public_handle_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """A payment link on the school's own Razorpay account for the given instalments of the
    account (R2-2D; FR-PAY-005/006): the amount is what is due on them now; an open link for the
    same instalments and amount is reused. ``created_via`` is ``parent_page`` (with the dues
    page's ``public_handle_id``) or ``reminder``; the caller decided who may ask (the parent
    page's per-handle budget ``public_pay``, FR-PUB-009). Errors: 404 ``module_hidden`` while
    fees are off; 409 ``payments_not_connected``, ``nothing_due``, ``account_closed``,
    ``too_many_links``; 502 ``payment_link_failed``. Audit ``fee.payment_link.created``
    (system). Returns the intent id; :func:`payment_link` gives its URL."""
    if not fees_on(session, repo.current_tenant_id(session)):
        raise ModuleHidden()
    if created_via not in ("parent_page", "reminder"):
        raise ValueError("staff links are made through the fee routes")
    intent, _ = online.create_intent(
        session,
        account_id=account_id,
        instalments=instalments,
        created_via=created_via,
        created_by=None,
        public_handle_id=public_handle_id,
    )
    return intent.id


def public_handle_ids_in_use(session: Session) -> set[uuid.UUID]:
    """Public handle ids (ids only) that the current school's payment intents still reference, so
    the expired-handle purge leaves them (FR-PUB-006): intents are append-only and their
    ``public_handle_id`` has no ON DELETE action (0059). No permission check: a system job."""
    return orepo.handle_ids_with_intents(session)


def payment_link(session: Session, intent_id: uuid.UUID) -> PaymentLinkInfo | None:
    """The hosted payment page of an intent (short URL, expiry, status, amount) for the parent
    page's redirect (R2-3H); ``None`` for an unknown intent. No permission check."""
    return online.link_info(session, intent_id)


def setup_counts(session: Session) -> tuple[int, int]:
    """``(fee heads, active fee plans)`` of the school, for the go-live checklist (FR-ONB-009).
    Counts only; no permission check (the caller decides who sees them)."""
    return repo.count_heads(session), len(repo.list_plans(session, status="active"))


def payments_connected(session: Session) -> bool:
    """Whether the school can take online payments now (the parent page's "Pay online")."""
    return refund_hooks.can_refund_online(session)


def upi_payee(session: Session) -> tuple[str, str, str] | None:
    """The school's ``(payee name, UPI ID, upi:// URI)`` for the parent dues page (R2-3H) or
    ``None`` when not set. No permission check: the caller decides. The QR encodes the URI."""
    return upi.payee(session)


# R2-3H parent pages (ADR-0046 decisions 2 and 9; FR-PUB-009): allowlisted reads and the pay
# step for app.public.pages; no permission check (the caller holds a live parent link).
ParentReceipt = parent_pages.ParentReceipt
ParentDues = parent_pages.ParentDues
ParentPayment = parent_pages.ParentPayment
ParentPaymentStatus = parent_pages.ParentPaymentStatus
parent_receipt = parent_pages.receipt
parent_receipt_pdf = parent_pages.receipt_pdf
parent_account_student = parent_pages.account_student
parent_dues = parent_pages.dues
parent_pay = parent_pages.pay
parent_payment = parent_pages.payment
parent_upi_qr = upi.payee_qr

# --- ADR-0064 UPI Autopay (FR-FEE-180..199; app.fees.api_autopay, app.public.pages) ------------

get_autopay_settings = autopay.get_settings
put_autopay_settings = autopay.put_settings
set_autopay_plan = autopay.set_plan
list_autopay_mandates = autopay.list_mandates
get_autopay_mandate = autopay.get_mandate
account_autopay = autopay.account_autopay
invite_autopay = autopay.invite
pause_autopay = autopay.pause
resume_autopay = autopay.resume
cancel_autopay = autopay.cancel
ParentAutopay = autopay.ParentAutopay
ParentAutopayStart = autopay.ParentAutopayStart
parent_autopay = autopay.parent_view
parent_autopay_start = autopay.parent_start
parent_autopay_stop = autopay.parent_stop


def receipt_issued_event() -> str:
    """Outbox event written in the issuing transaction (payload: ``receipt_id``,
    ``account_id``, ``user_id``); the PDF render consumes it today, the receipt message later."""
    return RENDER_EVENT


def receipt_message_event() -> str:
    """Outbox event written next to :func:`receipt_issued_event` in the issuing transaction
    (payload: ``receipt_id``, ``account_id``); the WhatsApp receipt message consumes it (R2-3G,
    FR-MSG-015)."""
    return MESSAGE_EVENT


@dataclass(frozen=True, slots=True)
class ReceiptForMessage:
    """What a receipt message carries (FR-MSG-015): ids, number, amount and date only."""

    receipt_id: uuid.UUID
    account_id: uuid.UUID
    student_id: uuid.UUID
    receipt_number: str
    amount: Decimal
    receipt_date: dt.date
    cancelled: bool


def receipt_for_message(session: Session, receipt_id: uuid.UUID) -> ReceiptForMessage | None:
    """The receipt of the current school for its WhatsApp message (system read; R2-3G).
    ``None`` while fees are off or for an unknown receipt."""
    if not fees_on(session, repo.current_tenant_id(session)):
        return None
    row = repo.get_receipt(session, receipt_id)
    if row is None:
        return None
    account = repo.get_account(session, row.account_id)
    if account is None:  # pragma: no cover - composite FK
        return None
    return ReceiptForMessage(
        receipt_id=row.id,
        account_id=row.account_id,
        student_id=account.student_id,
        receipt_number=row.receipt_number,
        amount=row.amount,
        receipt_date=row.receipt_date,
        cancelled=row.status != "issued",
    )


@dataclass(frozen=True, slots=True)
class ReminderDue:
    """One instalment of one fee account due for a reminder today (FR-MSG-014)."""

    account_id: uuid.UUID
    student_id: uuid.UUID
    instalment_no: int
    due_on: dt.date
    amount: Decimal
    offset_days: int


def reminder_dues(session: Session, today: dt.date) -> list[ReminderDue]:
    """Instalments of the current year's open accounts whose collectable amount still due is
    above zero and at least the school's minimum, and whose due date is ``today`` minus one of
    the school's reminder offsets (default -3, 0, +7 days; ``fin.fee_settings``). System read for
    the daily fee reminders (R2-3G; FR-MSG-014, US-2205); an instalment already paid is never
    listed. Empty while fees are off. Earlier-year accounts and students who left (record status
    ``left`` or ``graduated``) are never listed: automatic reminders cover the current year of
    students still at the school only (FM-01, FR-FEE-034; D84)."""
    if not fees_on(session, repo.current_tenant_id(session)):
        return []
    current = tenancy.get_current_academic_year(session)
    if current is None:
        return []
    row = repo.get_settings(session)
    offsets = sorted(set(row.reminder_offsets)) if row is not None else [-3, 0, 7]
    minimum = row.min_reminder_amount if row is not None else ZERO
    wanted = {today - dt.timedelta(days=o): o for o in offsets}
    accounts = [a for a in repo.accounts_for_year(session, current.id) if a.status == "open"]
    live = arrears.live_student_ids(session, {a.student_id for a in accounts})
    accounts = [a for a in accounts if a.student_id in live]
    out: list[ReminderDue] = []
    for account_id, dues in ledger.dues_of(session, accounts, today).items():
        per: dict[int, list[DueLine]] = {}
        for _, line in dues.lines:
            if line.collectable and line.due > 0 and line.due_on is not None:
                per.setdefault(line.instalment_no, []).append(line)
        for no, lines in sorted(per.items()):
            due_on = lines[0].due_on
            amount = sum((x.due for x in lines), ZERO)
            if due_on is None or due_on not in wanted or amount <= 0 or amount < minimum:
                continue
            out.append(
                ReminderDue(
                    account_id=account_id,
                    student_id=dues.account.student_id,
                    instalment_no=no,
                    due_on=due_on,
                    amount=amount,
                    offset_days=wanted[due_on],
                )
            )
    return out


@dataclass(frozen=True, slots=True)
class ReminderNow:
    """What a fee account owes now, for a reminder that waited to be sent (FR-MSG-123): collectable
    amounts only, as in :class:`ReminderDue` and :class:`ReminderAccount`."""

    account: Decimal  # overdue on this account
    student: Decimal  # overdue on every open account of the student, earlier years included
    instalments: Mapping[int, Decimal]  # still due per instalment, overdue or not


def reminder_now(session: Session, account_id: uuid.UUID, today: dt.date) -> ReminderNow | None:
    """System read for the sender of a queued fee reminder (FR-MSG-123): the account's figures at
    the moment of sending. ``None`` while fees are off and for an account that is gone or closed
    with nothing else open for the student."""
    if not fees_on(session, repo.current_tenant_id(session)):
        return None
    account = repo.get_account(session, account_id)
    years = arrears.years_in_view(session)
    if account is None or years is None:
        return None
    every = {
        a.id: a
        for a in arrears.accounts_of(session, years, [account.student_id])
        if a.status == "open"
    }
    if not every:
        return None
    dues = ledger.dues_of(session, list(every.values()), today)
    per: dict[int, Decimal] = {}
    if account_id in dues:
        for _, line in dues[account_id].lines:
            if line.collectable and line.due > 0 and line.due_on is not None:
                per[line.instalment_no] = per.get(line.instalment_no, ZERO) + line.due
    return ReminderNow(
        account=dues[account_id].overdue if account_id in dues else ZERO,
        student=sum((d.overdue for d in dues.values()), ZERO),
        instalments=per,
    )


# --- full data export and offboarding ------------------------------------------------------------


def export_records(session: Session) -> list[RecordTable]:
    """Worker only: every fees table of the current school for its full data export
    (FR-FEE-027; the caller checked ``tenant.export_all`` and audits the export)."""
    return [
        *repo.export_tables(session),
        *orepo.export_tables(session),
        *upi_repo.export_tables(session),
        *trepo.export_tables(session),
        *addon_repo.export_tables(session),
        *bm_repo.export_tables(session),
        *autopay_repo.export_tables(session),
        *fin_repo.export_tables(session),
        *sponsor_repo.export_tables(session),
        *sibling_repo.export_tables(session),
        *followups.export_tables(session),
    ]


# Children before parents (migrations 0058_fees_core, 0059_payments_online). Registered with
# app.tenancy at import; purged before students, documents, the academic structure, the members
# and the public handles they reference. Receipts reference payment intents, so intents go after
# receipts; the online rows that reference receipts go first.
_PURGE = purging.PurgeTables(
    deleted=(
        # ADR-0064 (0112_upi_autopay): debits reference receipts and mandates; mandates
        # reference accounts, connections, guardians and parent links; plans reference plans.
        "fin.autopay_debits",
        "fin.autopay_mandates",
        "fin.autopay_plans",
        "fin.autopay_settings",
        # FM-09 (0136_fee_followups): entries reference accounts, students, members and
        # (corrections) each other; deleted in one statement
        "fin.fee_followups",
        # Sibling concessions (0131_sibling_concessions): ends reference links and adjustments;
        # links reference concessions, accounts, students and the rule
        "fin.sibling_concession_ends",
        "fin.sibling_concession_links",
        # 0135_f9_followups: notices reference the rule, the year and a student
        "fin.sibling_suggestion_notices",
        "fin.sibling_rules",
        # FM-11 (0125_fee_sponsors): payment links reference receipts, payments and
        # sponsorships; payments and sponsorships reference sponsors; sponsorships accounts
        "fin.sponsor_payment_receipts",
        "fin.sponsor_payments",
        "fin.fee_sponsorships",
        "fin.fee_sponsors",
        # ADR-0063 (0115_fee_financing): cost entries reference lines, receipts and
        # cancellations; lines reference financed payments and receipts; financed payments
        # reference accounts and partners
        "fin.financing_cost_entries",
        "fin.financing_settlement_lines",
        "fin.financing_settlement_imports",
        "fin.financed_payments",
        "fin.financing_partners",
        "fin.financing_settings",
        # FM-06 (0083_fee_tax_cert): certificates reference students, members and documents
        "fin.tax_certificates",
        # FM-08 (0103_bank_matching): cheque events reference receipts, lines, cancellations
        "fin.cheque_status_events",
        # R2-2E (0060_fees_upi): confirmations and statement lines reference receipts
        "fin.upi_confirmations",
        "fin.bank_statement_lines",
        "fin.bank_statement_imports",
        "fin.upi_settings",
        "fin.reconciliation_items",
        "fin.reconciliation_runs",
        "fin.provider_payments",
        "fin.provider_events",
        "fin.day_closes",
        "fin.ledger_entries",
        "fin.refunds",
        "fin.receipt_cancellations",
        "fin.receipt_allocations",
        "fin.receipts",
        "fin.receipt_counters",
        "fin.payment_intents",
        "fin.payment_connections",
        "fin.adjustments",
        "fin.concessions",
        # FM-02 (0088_fee_addons): ledger entries and adjustments reference assignments
        "fin.fee_addon_assignments",
        "fin.fee_addons",
        "fin.student_fee_accounts",
        "fin.fee_plan_instalments",
        "fin.fee_plan_lines",
        "fin.fee_plans",
        "fin.fee_heads",
        "fin.fee_settings",
    )
)


def tenant_data_counts(session: Session) -> dict[str, int]:
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name="fees", count=tenant_data_counts, purge=purge_tenant_data)
)


def today(session: Session) -> dt.date:
    return c.today(session)


# --- FM-06 tuition fee certificates (FR-FEE-046..060; app.fees.api_tax, app.public.pages) ------

issue_tax_certificate = tax_certificates.issue
issue_tax_certificates_bulk = tax_certificates.issue_bulk
get_tax_certificate = tax_certificates.get
list_tax_certificates = tax_certificates.list_certificates
tax_certificate_print_page = tax_certificates.print_page
tax_certificate_download_url = tax_certificates.download_url
retry_tax_certificate_render = tax_certificates.retry_render
render_tax_certificate_pdf = tax_certificates.render_pdf
mark_tax_certificate_pdf_failed = tax_certificates.mark_pdf_failed
TAX_CERTIFICATE_RENDER_TASK = tax_certificates.RENDER_TASK
TAX_CERTIFICATE_PREPARING = tax_certificates.PDF_PREPARING
ParentTaxCertificate = tax_certificates.ParentTaxCertificate
parent_tax_certificate = tax_certificates.parent_tax_certificate
parent_tax_certificate_pdf = tax_certificates.parent_tax_certificate_pdf

# --- FM-03 Tally voucher export and ledger-vs-Tally check (FR-TALLY-011..030; app.tally) --------

TALLY_MODES = tally_feed.MODES
TallyFeed = tally_feed.TallyFeed
TallyFeedCash = tally_feed.FeedCash
TallyFeedDemand = tally_feed.FeedDemand
TallyFeedHead = tally_feed.FeedHead
tally_feed_heads = tally_feed.heads
# Wave F9 (FR-TALLY-031..035): sponsors for the ledger mapping of sponsor receipts.
TallyFeedSponsor = tally_feed.FeedSponsor
tally_feed_sponsors = tally_feed.sponsors
tally_feed_for = tally_feed.tally_feed
balances_as_of = tally_feed.balances_as_of
# Wave F10 (FR-TALLY-036..045): what sponsor receipts moved, for the ledger-vs-Tally check.
sponsor_shares_as_of = tally_feed.sponsor_shares_as_of
SponsorShare = tally_feed.SponsorShare


# --- FM-02 add-on fees (FR-FEE-081..100; app.fees.api_addons) -----------------------------------

ADDON_READ = addons.ADDON_READ
list_addons = addons.list_addons
create_addon = addons.create_addon
update_addon = addons.update_addon
assign_addon = addons.assign
unassign_addon = addons.unassign
addon_students = addons.students_of


def collected_between(session: Session, first: dt.date, last: dt.date) -> tuple[int, int, Decimal]:
    """(receipts, cancelled, net amount collected) over the receipt days ``first``..``last``: the
    sum of the day books (receipts less the cancellations and refunds dated that day, as
    ``GET /fees/reports/daily`` computes ``net_total``). The receipts are the ones the amount
    covers: issued and not cancelled in these days; ``cancelled`` is every cancellation of these
    days, also of an older receipt, which the amount goes down by (FR-WALK-007). Totals only, for
    the weekly management brief (FR-BRF-007); the caller (``app.brief``) checks ``brief.read`` and
    that fees are on."""
    issued: set[uuid.UUID] = set()
    gone: set[uuid.UUID] = set()
    net = ZERO
    day = first
    while day <= last:
        rows = repo.receipts_on(session, day)
        cancelled = repo.receipts_by_id(
            session, {x.receipt_id for x in repo.cancellations_on(session, day)}
        )
        issued |= {r.id for r in rows}
        gone |= set(cancelled)
        net += (
            sum((r.amount for r in rows), ZERO)
            - sum((r.amount for r in cancelled.values()), ZERO)
            - sum((x.amount for x in repo.refunds_on(session, day)), ZERO)
        )
        day += dt.timedelta(days=1)
    return len(issued - gone), len(gone), net


# --- ADR-0061 admissions desk: the admission fee at the counter (FR-ENQ-029, FR-ENQ-030) ---------


@dataclass(frozen=True, slots=True)
class AdmissionPlan:
    plan_id: uuid.UUID
    name: str
    category_code: str | None


def admission_plans(
    session: Session, academic_year_id: uuid.UUID, class_id: uuid.UUID
) -> list[AdmissionPlan]:
    """The active fee plans of one class and year (the admit form's plan choice). Names and
    codes only; callers check :func:`enabled` first."""
    return [
        AdmissionPlan(plan_id=p.id, name=p.name, category_code=p.category_code)
        for p in repo.list_plans(session, academic_year_id=academic_year_id, status="active")
        if p.class_id == class_id
    ]


def can_collect(ctx: UserContext) -> bool:
    """Whether the caller may take money at the counter (``fee.collect`` school-wide)."""
    return ctx.has(COLLECT) and ctx.scope_for(COLLECT).school_wide


@dataclass(frozen=True, slots=True)
class AdmissionReceipt:
    receipt_id: uuid.UUID
    receipt_number: str
    amount: Decimal


def lock_for_admission_fee(session: Session, ctx: UserContext, plan_id: uuid.UUID) -> None:
    """Take the locks of :func:`collect_admission_fee` before the admission writes anything: the
    plan, the day and the receipt number, then the audit chain, as everywhere (FR-FEE-282).
    Creating the student audits first, and an admission that asked for them afterwards could end
    a counter receipt or the closing of the day with a deadlock. Errors: 404 ``module_hidden`` or
    the plan, 403, 409 ``day_closed``."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, COLLECT)
    setup._load_plan(session, plan_id, lock=True)
    today = c.today(session)
    c.ensure_day_open(session, today)
    setup.settings_row(session)  # the school's first receipt creates it, before its number
    repo.lock_counter(session, c.settings().numbering.receipt.series, c.fy(today))


def collect_admission_fee(
    session: Session,
    ctx: UserContext,
    *,
    student_id: uuid.UUID,
    plan_id: uuid.UUID,
    amount: Decimal,
    mode: str,
    mode_details: ModeDetailsIn,
    utr: str | None,
    include_past_instalments: bool,
) -> AdmissionReceipt:
    """Open the admitted student's fee account on ``plan_id`` and issue the admission fee
    receipt, in the caller's transaction (``fee.collect``; 404 ``module_hidden`` when fees are
    off). Every rule of a counter receipt applies (FR-FEE-010: at most what is due now, the day
    must be open, UTR checks). The admissions module calls this from its admit flow."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, COLLECT)
    account = setup.open_account_for_admission(
        session, ctx, plan_id, student_id, include_past_instalments=include_past_instalments
    )
    receipt = receipts.issue_receipt(
        session,
        ctx,
        ReceiptCreate(
            account_id=account.id,
            amount=amount,
            mode=mode,
            mode_details=mode_details,
            utr=utr,
        ),
    )
    return AdmissionReceipt(
        receipt_id=receipt.id, receipt_number=receipt.receipt_number, amount=receipt.amount
    )


__all__ = [
    "ADDON_READ",
    "COLLECT",
    "CONCESSION_APPROVE",
    "CONCESSION_REQUEST",
    "FOLLOWUP",
    "FOLLOWUP_PAUSED_REASON",
    "FOLLOWUP_PURGE_JOB",
    "MANAGE",
    "MESSAGE_EVENT",
    "READ",
    "RECEIPT_CANCEL",
    "RECONCILE",
    "REFUND_APPROVE",
    "REFUND_REQUEST",
    "RENDER_EVENT",
    "RENDER_TASK",
    "REPORT",
    "TALLY_MODES",
    "TAX_CERTIFICATE_PREPARING",
    "TAX_CERTIFICATE_RENDER_TASK",
    "AdmissionPlan",
    "AdmissionReceipt",
    "AskClassFees",
    "AskInstalment",
    "AskSchoolFees",
    "AskStudentFees",
    "DayClosed",
    "ExamWaveAudience",
    "ExamWaveStudent",
    "FeeStructureHead",
    "FeeStructureRow",
    "ModuleHidden",
    "ParentAutopay",
    "ParentAutopayStart",
    "ParentDues",
    "ParentPayment",
    "ParentPaymentStatus",
    "ParentReceipt",
    "ParentTaxCertificate",
    "PausedReminders",
    "PaymentsNotConnected",
    "ReceiptForMessage",
    "ReminderAccount",
    "ReminderDue",
    "ReminderNow",
    "SelfApprovalForbidden",
    "SponsorShare",
    "TallyFeed",
    "TallyFeedCash",
    "TallyFeedDemand",
    "TallyFeedHead",
    "TallyFeedSponsor",
    "account_summary",
    "addon_students",
    "admission_plans",
    "approve_sponsorship",
    "ask_school_fees",
    "ask_student_fees",
    "assign_addon",
    "balances_as_of",
    "can_collect",
    "clawback_financed_payment",
    "collect_admission_fee",
    "collected_between",
    "create_addon",
    "create_financed_payment",
    "create_financing_partner",
    "create_payment_intent",
    "create_sponsor",
    "dues_for_student",
    "enabled",
    "end_sponsorship",
    "exam_choices",
    "exam_dues_list_page",
    "exam_dues_summary_page",
    "exam_dues_view",
    "exam_wave_students",
    "export_records",
    "fee_promises",
    "fee_structure",
    "fee_targets_of_student",
    "financing_report",
    "financing_report_csv",
    "financing_review_queue",
    "followup_counts_between",
    "followup_log",
    "get_financed_payment",
    "get_financing_settings",
    "get_financing_settlement",
    "get_sibling_rule",
    "get_sponsor",
    "get_sponsor_payment",
    "get_sponsorship",
    "get_tax_certificate",
    "ignore_financing_line",
    "import_financing_settlements",
    "issue_tax_certificate",
    "issue_tax_certificates_bulk",
    "left_with_dues",
    "left_with_dues_csv",
    "list_account_financed_payments",
    "list_account_sponsorships",
    "list_addons",
    "list_financed_payments",
    "list_financing_partners",
    "list_financing_settlements",
    "list_sponsor_payments",
    "list_sponsors",
    "list_sponsorships",
    "list_tax_certificates",
    "lock_for_admission_fee",
    "mark_tax_certificate_pdf_failed",
    "match_financing_line",
    "notify_new_sibling_suggestions",
    "opened",
    "parent_account_student",
    "parent_autopay",
    "parent_autopay_start",
    "parent_autopay_stop",
    "parent_dues",
    "parent_pay",
    "parent_payment",
    "parent_receipt",
    "parent_receipt_pdf",
    "parent_tax_certificate",
    "parent_tax_certificate_pdf",
    "parent_upi_qr",
    "payment_link",
    "payments_connected",
    "public_handle_ids_in_use",
    "purge_followups",
    "purge_tenant_data",
    "put_financing_settings",
    "receipt_for_message",
    "receipt_message_event",
    "record_followup",
    "record_sponsor_payment",
    "reject_sponsorship",
    "reminder_accounts",
    "reminder_dues",
    "reminder_now",
    "reminders_paused_on",
    "render_tax_certificate_pdf",
    "request_sibling_concession_ends",
    "request_sibling_concessions",
    "request_sponsorship",
    "retry_tax_certificate_render",
    "save_sibling_rule",
    "settle_financed_payment",
    "setup_counts",
    "sibling_concession_report",
    "sibling_suggestions",
    "sponsor_shares_as_of",
    "sponsor_statement",
    "sponsor_statement_page",
    "sponsor_utilisation",
    "sponsor_utilisation_csv",
    "student_years",
    "subject_report",
    "tally_feed_for",
    "tally_feed_heads",
    "tally_feed_sponsors",
    "tax_certificate_download_url",
    "tax_certificate_print_page",
    "tenant_data_counts",
    "unassign_addon",
    "update_addon",
    "update_financing_partner",
    "update_sponsor",
    "upi_payee",
    "withdraw_financed_payment",
    "withdraw_sponsorship",
]
