"""Request and response bodies of the public routes (docs/09 §4 "Public"; ADR-0046).

Responses are explicit allowlists of fields (FR-PUB-009): nothing about a student, guardian,
phone, address or another school.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.public.config import ParentKind

ParentLanguage = Literal["en", "te"]
Rupees = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
OptinCategory = Literal["notices", "attendance", "fees"]
LanguageChoice = Literal["en", "te", "school"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LinkExchangeIn(_In):
    """The token from ``/p/{token}`` (the BFF's exchange-and-redirect handler sends it here)."""

    token: str = Field(min_length=1, max_length=128)


class LinkExchangeOut(_Out):
    """What the BFF needs to set the ``__Host-sos_parent`` cookie (max-age = until
    ``expires_at``). Exchanging does not count as a view."""

    kind: ParentKind
    expires_at: dt.datetime


class ParentNoticeOut(_Out):
    """ADR-0046 decision 2 "Notice": the approved notice's title, body and date, and whether its
    PDF can be opened now (``GET /public/links/current/document``)."""

    title: str
    body: str
    date: dt.date | None
    has_pdf: bool


class ParentClosureOut(_Out):
    """FP-02 follow-up (FR-PUB-013, FR-MSG-057): the closure message's page, read-only: the
    closure dates, the reason phrase in the page's language, the order text the principal typed
    (``None`` when none) and the reopening date once a "school reopens" message was sent.
    Nothing about a child or a guardian (the school name is on the envelope)."""

    closed_from: dt.date
    closed_to: dt.date
    reason: str
    notice_text: str | None
    reopens_on: dt.date | None


class ParentReceiptLineOut(_Out):
    label: str
    head_name: str
    amount: Rupees


class ParentTaxCertificateOut(_Out):
    """FM-06 (FR-FEE-057): the "Tax certificate FY <financial_year>" button, shown from 1 January
    of the year's last quarter. ``issued``: the school has issued it (the button opens the PDF);
    otherwise the page asks the parent to request it from the office."""

    financial_year: str
    issued: bool


class ParentReceiptOut(_Out):
    """ADR-0046 decision 2 "Receipt" (owner decision D22): the receipt card as printed."""

    receipt_number: str
    receipt_date: dt.date
    student_name: str
    class_section: str
    admission_no: str
    lines: list[ParentReceiptLineOut]
    amount: Rupees
    amount_in_words: str
    mode: str
    cancelled_on: dt.date | None
    has_pdf: bool
    tax_certificate: ParentTaxCertificateOut | None = None
    financing_partner: str | None = Field(
        default=None,
        description="FR-FEE-177: the fee financing partner the fee was paid through (the parent "
        "repays the partner in EMIs; the schedule is the partner's)",
    )


class ParentDueInstalmentOut(_Out):
    instalment_no: int
    label: str
    due_on: dt.date | None
    due: Rupees
    late_fee: Rupees
    overdue: bool


class ParentEarlierYearOut(_Out):
    """What one earlier academic year still owes (FM-01, FR-FEE-039): its label and amount."""

    label: str
    due: Rupees


class ParentUpiOut(_Out):
    """The school's static UPI QR (SVG, no amount) and payee, when set (R2-2E)."""

    payee_name: str
    upi_id: str
    qr_svg: str


class ParentDuesOut(_Out):
    """ADR-0046 decision 2 "Dues": the child's first name and class only, what is due now per
    instalment (late fee shown separately), "Pay online" when the school takes online payments,
    the UPI QR when set and the office phone."""

    child_first_name: str
    class_name: str | None
    as_of: dt.date
    # FM-01 (FR-FEE-039): the same child's earlier-year dues, oldest first, shown before this
    # year's; paid at the school office ("Pay online" covers this year's account only).
    earlier_years: list[ParentEarlierYearOut]
    instalments: list[ParentDueInstalmentOut]
    total_due: Rupees
    late_fee_total: Rupees
    pay_online: bool
    upi: ParentUpiOut | None
    office_phone: str | None
    tax_certificate: ParentTaxCertificateOut | None = None
    sponsored_total: Rupees = Field(
        default=Decimal("0.00"),
        description="FM-11 (FR-FEE-222): what a sponsor pays on this year's fees (not asked of "
        "the family; the sponsor is not named)",
    )


class ParentOptinCategoryOut(_Out):
    category: OptinCategory
    status: Literal["opted_in", "opted_out", "not_asked"]
    stopped_by_parent: bool


class ParentOptinOut(_Out):
    """ADR-0046 decision 2 "Opt-in": the categories with the choice made and the guardian's
    message language (``school`` = the school's choice)."""

    categories: list[ParentOptinCategoryOut]
    language_choice: LanguageChoice
    school_language: ParentLanguage


class ParentAutopayInstalmentOut(_Out):
    """One upcoming instalment Autopay would take: its label, due date and amount (the fee
    heads it still owes, never a late fee; capped at the limit)."""

    instalment_no: int
    label: str
    due_on: dt.date
    amount: Rupees


class ParentAutopayOut(_Out):
    """ADR-0064 (amends ADR-0046 decision 2): the UPI Autopay page of a fee account: the child's
    first name and class, the mandate's status (``none`` before one is started), the most one
    debit may take, the notice the bank sends before each debit, the upcoming instalments and
    whether the parent may start or stop Autopay now. No UPI ID, bank or amount history."""

    child_first_name: str
    class_name: str | None
    status: Literal["none", "created", "active", "paused", "cancelled", "rejected", "expired"]
    limit: Rupees
    notice_hours: int
    notify_days_before_due: int
    upcoming: list[ParentAutopayInstalmentOut]
    can_start: bool
    can_stop: bool
    office_phone: str | None


class ParentAutopayStartOut(_Out):
    """Where to send the parent: the provider's hosted mandate page (FR-PUB-010 host list)."""

    redirect_url: str
    reused: bool


class ParentAutopayStopOut(_Out):
    status: Literal["cancelled"]


class ParentReportCardColumnOut(_Out):
    """One marks column of the card (an exam type or a scheme component) and its maximum."""

    key: str
    label: str
    max: str | None


class ParentReportCardSubjectOut(_Out):
    name: str
    cells: list[str]
    percent: Decimal | None
    grade: str | None


class ParentReportCardAttendanceOut(_Out):
    present: int
    working_days: int | None


class ParentReportCardGradeOut(_Out):
    grade: str
    min: int
    max: int


class ParentReportCardOut(_Out):
    """ADR-0046 amendment of 2026-11-15 (FR-PUB-018, FR-PUB-021): one approved report card,
    read-only: what is printed on it (the child's name, class, roll number, subjects, marks
    columns, grades, attendance, the class teacher's remark, the grade key) and whether its
    PDF can be opened (``GET /public/links/current/document``). Never a rank or the size of
    the class, never the admission number, a guardian or another child."""

    title: str
    period_name: str
    year_label: str
    class_label: str
    student_name: str
    roll_no: str
    columns: list[ParentReportCardColumnOut]
    subjects: list[ParentReportCardSubjectOut]
    overall_percent: Decimal | None
    overall_grade: str | None
    attendance: ParentReportCardAttendanceOut | None
    remark: str | None
    grades: list[ParentReportCardGradeOut]
    approved_on: dt.date | None
    has_pdf: bool


class LinkEnvelopeOut(_Out):
    """The parent page for the cookie's link (``/p/view``): which page it is, until when it
    works, its language (the guardian's choice, else the school's parent language, else English:
    ADR-0044), the school's name, and exactly one content block for its kind (R2-3H)."""

    kind: ParentKind
    expires_at: dt.datetime
    language: ParentLanguage
    school_name: str
    office_phone: str | None = Field(
        default=None,
        description="The school office's own phone from its WhatsApp settings (FR-FIT-090), so a "
        "parent with a question can call from any page; null when the school gave none",
    )
    notice: ParentNoticeOut | None = None
    receipt: ParentReceiptOut | None = None
    dues: ParentDuesOut | None = None
    optin: ParentOptinOut | None = None
    closure: ParentClosureOut | None = None
    autopay: ParentAutopayOut | None = None
    report_card: ParentReportCardOut | None = None


class ParentDocumentLinkOut(_Out):
    """A presigned GET of the notice or receipt PDF, valid at most 5 minutes; the BFF redirects
    the parent to it (303) and never shows the address."""

    url: str
    expires_at: dt.datetime


class ParentDocumentPreparingOut(_Out):
    """D71 (FR-PUB-009): the notice's PDF is being made again by the worker (its stored render
    expired); the page asks the parent to try again after ``retry_after_s`` (also the
    ``Retry-After`` header of the 202)."""

    status: Literal["preparing"]
    retry_after_s: int


class ParentPayIn(_In):
    """The instalments the parent ticked on the dues page."""

    instalments: list[int] = Field(min_length=1, max_length=24)


class ParentPayOut(_Out):
    """Where to send the parent: the school's own Razorpay payment page (FR-PUB-010)."""

    redirect_url: str
    amount: Rupees
    reused: bool


class ParentPaymentStatusOut(_Out):
    """The return page's status of one payment link (``created`` = not paid yet)."""

    status: Literal["created", "paid", "expired", "cancelled", "failed"]
    amount: Rupees
    receipt_issued: bool


class ParentOptinIn(_In):
    """The parent's message language from the opt-in page (ADR-0044 decision 4)."""

    language: LanguageChoice


__all__ = [
    "LinkEnvelopeOut",
    "LinkExchangeIn",
    "LinkExchangeOut",
    "ParentAutopayInstalmentOut",
    "ParentAutopayOut",
    "ParentAutopayStartOut",
    "ParentAutopayStopOut",
    "ParentClosureOut",
    "ParentDocumentLinkOut",
    "ParentDocumentPreparingOut",
    "ParentDueInstalmentOut",
    "ParentDuesOut",
    "ParentLanguage",
    "ParentNoticeOut",
    "ParentOptinCategoryOut",
    "ParentOptinIn",
    "ParentOptinOut",
    "ParentPayIn",
    "ParentPayOut",
    "ParentPaymentStatusOut",
    "ParentReceiptLineOut",
    "ParentReceiptOut",
    "ParentReportCardAttendanceOut",
    "ParentReportCardColumnOut",
    "ParentReportCardGradeOut",
    "ParentReportCardOut",
    "ParentReportCardSubjectOut",
    "ParentTaxCertificateOut",
    "ParentUpiOut",
]
