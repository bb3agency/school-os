"""Pydantic IO models for the control plane (docs/16 §5, §8).

Inputs forbid unknown fields and NFC-normalise text. Outputs never carry student data: schools
are described by ID, code, public name, plan, status and counts only (BR-09). Money is
``Decimal`` (serialised as a string), INR, two decimal places.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.identity.schemas import CredentialOut, SignInName
from app.platform.meters import StoredFilesBreakdown, UsageMeter


def _nfc(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value).strip()
    return value


_NO_CONTROL = r"^[^\x00-\x1f\x7f]+$"
# Free text: no control characters except tab and line breaks; may be empty (min_length
# decides). A NUL made PostgreSQL refuse the insert (500); others reached operators and the
# banners of every school (audit 2026-10-06 R-12).
_NO_CONTROL_LINES = r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]*$"
_NO_CONTROL_LINE = r"^[^\x00-\x1f\x7f]*$"

Text200 = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(min_length=1, max_length=200, pattern=_NO_CONTROL)
]
Text100 = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(min_length=1, max_length=100, pattern=_NO_CONTROL)
]
Reason = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=10, max_length=500, pattern=_NO_CONTROL),
]
TenantCode = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(pattern=r"^[a-z][a-z0-9-]{1,31}$")
]
# The boards SchoolOS has profiles for (FR-TEN-020), the same codes as the school's own settings
# (tenancy SupportedBoard; pinned by tests/platform/test_provision_boards.py). Any other code hid
# every board check from the school and left it outside the protected exam windows.
SupportedBoard = Literal["BSEAP", "CBSE", "CISCE"]
PlanCode = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,40}$")
]
StateCode = Annotated[str, StringConstraints(pattern=r"^[0-9]{2}$")]
Gstin = Annotated[
    str,
    BeforeValidator(lambda v: v.strip().upper() if isinstance(v, str) else v),
    StringConstraints(pattern=r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"),
]
Pan = Annotated[
    str,
    BeforeValidator(lambda v: v.strip().upper() if isinstance(v, str) else v),
    StringConstraints(pattern=r"^[A-Z]{5}[0-9]{4}[A-Z]$"),
]
# Deliberately simple (no extra dependency): one @, a dot in the domain, no spaces.
EmailStr = Annotated[
    str,
    BeforeValidator(lambda v: v.strip().lower() if isinstance(v, str) else v),
    StringConstraints(max_length=254, pattern=r"^[^@\s]{1,64}@[a-z0-9.-]+\.[a-z]{2,63}$"),
]
Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
# Counts stored in or compared with int4 columns (R-13: a larger number was a 500).
Count = Annotated[int, Field(ge=0, le=2_147_483_647)]
# Billing calendar dates: periods are computed a month or more ahead, so a date at the edge of the
# calendar (year 1 or 9999) overflowed (R-13). The bounds are far outside any real billing date.
_BILLING_YEARS = (2000, 2999)


def _billing_year(value: dt.date) -> dt.date:
    if not _BILLING_YEARS[0] <= value.year <= _BILLING_YEARS[1]:
        raise ValueError(f"must be between the years {_BILLING_YEARS[0]} and {_BILLING_YEARS[1]}")
    return value


BillingDate = Annotated[dt.date, AfterValidator(_billing_year)]
BillingDatetime = Annotated[AwareDatetime, AfterValidator(_billing_year)]
PlanDescription = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=_NO_CONTROL),
]
Version = Annotated[str, StringConstraints(pattern=r"^[0-9A-Za-z][0-9A-Za-z.+-]{0,39}$")]
Domain = Annotated[
    str,
    BeforeValidator(lambda v: v.strip().lower() if isinstance(v, str) else v),
    StringConstraints(min_length=4, max_length=253, pattern=r"^([a-z0-9-]{1,63}\.)+[a-z]{2,63}$"),
]
FlagKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)+$", max_length=100)]
Tier = Literal["shared", "dedicated"]
PlatformRole = Literal[
    "platform_owner", "platform_engineer", "support_agent", "billing_admin", "platform_viewer"
]
TenantStatus = Literal["provisioning", "active", "suspended", "offboarding", "deleted"]
SubscriptionStatus = Literal["trial", "active", "past_due", "suspended", "cancelled"]
InvoiceStatus = Literal["draft", "issued", "paid", "void"]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)


class Page[T](Out):
    """Cursor pagination envelope (docs/09 §2)."""

    data: list[T]
    next_cursor: str | None = None


class Reasoned(In):
    reason: Reason


# --- operators --------------------------------------------------------------------------------


class OperatorOut(Out):
    id: uuid.UUID
    email: str
    display_name: str
    status: Literal["invited", "active", "deactivated"]
    mfa_enrolled: bool
    roles: list[PlatformRole]
    last_login_at: dt.datetime | None
    created_at: dt.datetime | None
    # The row's version, sent back as ``If-Match`` when changing the roles (FR-QA5-120).
    version: int


class OperatorInvite(In):
    """A new SchoolOS operator (ADR-0080). Their account is made here and they get a set-up link by
    e-mail (72 hours): a password, an authenticator, then the first sign-in."""

    email: EmailStr
    display_name: Text200
    roles: list[PlatformRole] = Field(min_length=1, max_length=5)


class OperatorLinkOut(Out):
    purpose: Literal["setup", "reset"]
    expires_at: dt.datetime


class OperatorRolesIn(In):
    roles: list[PlatformRole] = Field(max_length=5)


# --- locked out: two operators help (ADR-0030 D7.7; FR-ACC-084, FR-ACC-092..094) ------------------


class SchoolOwnerOut(Out):
    """An owner of a school, to compare with the person who called. No address, no sign-in name."""

    membership_id: uuid.UUID
    display_name: str
    two_step: bool = Field(description="They have an authenticator.")
    has_password: bool
    email_confirmed: bool = Field(
        description='They can use "Forgot your password?" themselves; only a lost phone needs help.'
    )
    works_elsewhere: bool = Field(
        description="Their sign-in opens another school too: check the person with that school as "
        "well, not only with this one."
    )
    last_sign_in_at: dt.datetime | None


class OwnerRecoveryIn(In):
    """What the first operator asks for, and that they checked the person (docs/10 §11.4)."""

    membership_id: uuid.UUID
    what: Literal["password", "two_step"]
    written_request: Literal[True] = Field(
        description="The school asked in writing from its registered e-mail or address."
    )
    called_back: Literal[True] = Field(
        description="Called the number on the contract and confirmed the person with two facts."
    )


class RecoveryOut(Out):
    id: uuid.UUID
    kind: Literal["operator_two_step", "owner_password", "owner_two_step"]
    status: Literal["requested", "done", "withdrawn", "expired"]
    operator_id: uuid.UUID | None
    operator_name: str | None = None
    tenant_id: uuid.UUID | None
    membership_id: uuid.UUID | None
    owner_name: str | None = Field(
        default=None, description="Read from the school while the request is open; not stored."
    )
    requested_by: uuid.UUID
    requested_by_name: str | None = None
    confirmed_by: uuid.UUID | None
    confirmed_by_name: str | None = None
    confirmed_at: dt.datetime | None
    created_at: dt.datetime
    confirm_by: dt.datetime | None = Field(
        default=None, description="Until when a second operator can confirm an open request."
    )


class OwnerCredentialOut(Out):
    """Shown to the second operator once, to read out to the owner; works once, for 7 days."""

    sign_in_name: str
    one_time_password: str = Field(validation_alias="password")
    expires_at: dt.datetime


class RecoveryDoneOut(Out):
    recovery: RecoveryOut
    credential: OwnerCredentialOut | None = None


class MeOut(Out):
    operator_id: uuid.UUID
    roles: list[str]
    permissions: list[str]
    step_up_fresh: bool


# --- plans ------------------------------------------------------------------------------------


class PlanLimits(In):
    students: Count | None = None
    staff_users: Count | None = None
    storage_gb: Count | None = None
    documents: Count | None = None
    ai_tokens_month: Count | None = None
    ai_budget_inr: Money | None = None


class PlanIn(In):
    code: PlanCode
    name: Text100
    tier: Tier = "shared"
    billing_period: Literal["monthly", "annual"] = "monthly"
    pricing_model: Literal["flat", "per_student"] = "flat"
    base_price_inr: Money
    per_student_price_inr: Money | None = None
    included_students: Count | None = None
    gst_rate: Literal["0", "5", "12", "18", "28"] = "18"
    sac_code: Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")] | None = None
    trial_days: int = Field(default=30, ge=0, le=365)
    limits: PlanLimits = Field(default_factory=PlanLimits)
    features: dict[FlagKey, bool] = Field(default_factory=dict, max_length=50)
    # "Implementation and data verification", ex-GST, on the subscription's first invoice.
    one_time_fee_inr: Money | None = None  # None = 0 (no fee)
    description: PlanDescription | None = None

    @model_validator(mode="after")
    def _pricing(self) -> Self:
        if (self.pricing_model == "per_student") != (self.per_student_price_inr is not None):
            raise ValueError("per_student_price_inr is required exactly for per-student plans")
        return self


class PlanPatch(In):
    name: Text100 | None = None
    base_price_inr: Money | None = None
    per_student_price_inr: Money | None = None
    included_students: Count | None = None
    trial_days: int | None = Field(default=None, ge=0, le=365)
    limits: PlanLimits | None = None
    features: dict[FlagKey, bool] | None = Field(default=None, max_length=50)
    one_time_fee_inr: Money | None = None
    description: PlanDescription | None = None

    @model_validator(mode="after")
    def _no_null_for_required(self) -> Self:
        # R-13: these columns are NOT NULL; an explicit null was written as NULL (500).
        nulls = [
            k
            for k in (
                "name",
                "base_price_inr",
                "trial_days",
                "limits",
                "features",
                "one_time_fee_inr",
            )
            if k in self.model_fields_set and getattr(self, k) is None
        ]
        if nulls:
            raise ValueError(f"{', '.join(nulls)} cannot be empty")
        return self


class PlanOut(Out):
    id: uuid.UUID
    code: str
    version: int
    name: str
    tier: Tier
    billing_period: str
    pricing_model: str
    base_price_inr: Decimal
    per_student_price_inr: Decimal | None
    included_students: int | None
    gst_rate: Decimal
    sac_code: str
    trial_days: int
    limits: dict[str, Any]
    features: dict[str, Any]
    status: Literal["draft", "published", "retired"]
    published_at: dt.datetime | None
    created_at: dt.datetime | None
    one_time_fee_inr: Decimal
    description: str | None
    # Edit counter of the draft, sent as the ETag; PATCH takes it back in If-Match (412 when
    # stale). Not the catalogue ``version`` above.
    row_version: int


class AiBundleOut(Out):
    """An AI answer bundle: a monthly add-on with an included answer quota (never unlimited)."""

    id: uuid.UUID
    code: str
    version: int
    name: str
    included_answers: int
    price_inr: Decimal
    overage_rate_inr: Decimal
    status: Literal["published", "retired"]
    published_at: dt.datetime | None


class SchoolAiBundle(Out):
    """The school's own AI answer bundle on its "Plan and billing" page (FR-PLT-030, ADR-0038).

    Prices are ex-GST INR from the catalogue row. ``month_start`` is the current calendar month
    (IST). ``answers_used`` is the month's billable answers counted so far (whole IST days up to
    ``answers_counted_to``, collected the next morning), or ``null`` while the month does not
    count against the bundle (``counts_from`` is later). ``extra_answers`` is the month's answers
    above ``included_answers`` so far and ``overage_so_far_inr`` their ex-GST amount at
    ``overage_rate_inr`` (billed in arrears on the next invoice, ADR-0038 §3); both ``null``
    with ``answers_used``. No tokens, no cost estimate."""

    code: str
    name: str
    included_answers: int
    price_inr: Decimal
    overage_rate_inr: Decimal
    counts_from: dt.date
    month_start: dt.date
    answers_used: int | None
    answers_counted_to: dt.date | None
    extra_answers: int | None = None
    overage_so_far_inr: Decimal | None = None
    # The highest quota alert (80 or 100 % of ``included_answers``) recorded for this month by
    # the usage collector, or ``null`` (ADR-0038 follow-up, docs/16 §19 Q16). Alert only.
    quota_alert: Literal[80, 100] | None = None


class AiQuotaAlertOut(Out):
    """A school crossed 80 % or 100 % of its AI answer bundle's included answers in a calendar
    month (ADR-0038 follow-up, docs/16 §19 Q16). Counts only: the answers counted when the
    crossing was recorded and the bundle's included answers; never a question or a person.
    Recorded once per school, month and threshold by the usage collector."""

    tenant_id: uuid.UUID
    threshold: Literal[80, 100]
    month_start: dt.date
    answers_used: int
    included_answers: int
    crossed_at: dt.datetime


class TicketReplyNotice(Out):
    """The newest answer of a SchoolOS operator on a school's ticket, for the school's own
    notification (FR-WALK-006): ids, the ticket number and the time, never the subject or text."""

    tenant_id: uuid.UUID
    ticket_id: uuid.UUID
    ticket_no: int
    opened_by_user_id: uuid.UUID | None
    message_id: uuid.UUID
    replied_at: dt.datetime


class PlanLimitAlertOut(Out):
    """A school crossed 80 % or 100 % of one of its plan's limits in a billing period (docs/16
    §5.10, §19 Q16; FR-PLT-021, D57). Counts only: the metric code, the value counted when the
    crossing was recorded and the plan's limit; never a record or a person. Recorded once per
    school, metric, threshold and billing period by the usage collector. Limits never block
    school work: nothing is switched off at 100 %."""

    tenant_id: uuid.UUID
    metric: str
    threshold: Literal[80, 100]
    period_start: dt.date
    usage_value: Decimal
    limit_value: Decimal
    crossed_at: dt.datetime


class TenantAiAnswersOut(Out):
    """A school's AI answers this month against its bundle, for operators (docs/18 R4, FR-PLT-020;
    ADR-0038). Platform data only (``platform.subscriptions``, ``ai_bundles``, ``usage_daily``):
    counts and catalogue prices, never a question, an answer or a person. ``bundle`` is ``null``
    when the school's live subscription has no AI answer bundle."""

    tenant_id: uuid.UUID
    bundle: SchoolAiBundle | None


# --- billing accounts -------------------------------------------------------------------------


class BillingAccountIn(In):
    legal_name: Text200
    gstin: Gstin | None = None
    pan: Pan | None = None
    billing_email: EmailStr
    billing_contact_name: Text200 | None = None
    billing_phone: Annotated[str, StringConstraints(pattern=r"^\+?[0-9]{10,13}$")] | None = None
    address_line1: Text200
    address_line2: Text200 | None = None
    city: Text100
    district: Text100 | None = None
    postal_code: Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{5}$")]
    state_code: StateCode = "37"
    po_reference: Text100 | None = None

    @model_validator(mode="after")
    def _gst(self) -> Self:
        if self.gstin is not None and self.gstin[:2] != self.state_code:
            raise ValueError("GSTIN must start with the state code")
        if self.gstin is not None and self.pan is not None and self.gstin[2:12] != self.pan:
            raise ValueError("GSTIN must contain the PAN")
        return self


class BillingAccountOut(Out):
    """School business contact (not student data; 08 §14)."""

    id: uuid.UUID
    # Exactly one of the two: a school's account or a school group's (ADR-0069).
    tenant_id: uuid.UUID | None
    group_id: uuid.UUID | None = None
    legal_name: str
    gstin: str | None
    pan: str | None
    billing_email: str
    billing_contact_name: str | None
    billing_phone: str | None
    address_line1: str
    address_line2: str | None
    city: str
    district: str | None
    postal_code: str
    state_code: str
    po_reference: str | None
    version: int


# --- subscriptions ----------------------------------------------------------------------------


class SubscriptionOut(Out):
    id: uuid.UUID
    tenant_id: uuid.UUID
    billing_account_id: uuid.UUID
    plan_id: uuid.UUID
    pending_plan_id: uuid.UUID | None
    status: SubscriptionStatus
    trial_ends_at: dt.datetime | None
    current_period_start: dt.date
    current_period_end: dt.date
    price_override_inr: Decimal | None
    # Operator-written reason for the negotiated price (docs/16 §5.3); never student data. Set
    # exactly when ``price_override_inr`` is (DB check). Operators only: the school's own
    # billing page uses its own schema.
    override_reason: str | None
    past_due_since: dt.date | None
    grace_ends_on: dt.date | None
    cancel_at_period_end: bool
    cancelled_at: dt.datetime | None
    # AI answer bundle; answers count from the first day of ``ai_bundle_from`` (a month start).
    ai_bundle_id: uuid.UUID | None = None
    ai_bundle_from: dt.date | None = None
    version: int


class AiBundleIn(In):
    ai_bundle_id: uuid.UUID


class ExtendTrialIn(In):
    trial_ends_at: BillingDatetime


class ChangePlanIn(In):
    plan_id: uuid.UUID


class PriceOverrideIn(In):
    price_override_inr: Money
    reason: Reason


class SuspendSubscriptionIn(Reasoned):
    exam_window_override: bool = False


# --- invoices ---------------------------------------------------------------------------------


InvoiceLineKind = Literal[
    "subscription",
    "per_student",
    "one_time_fee",
    "addon",
    "usage_overage",
    "discount",
    "adjustment",
]


class InvoiceLineIn(In):
    kind: InvoiceLineKind
    description: Text200
    quantity: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=3)] = Decimal("1")
    unit_price_inr: Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
    # The calendar month (its first day) an AI overage line bills; it stops a second charge.
    usage_month: dt.date | None = None

    @model_validator(mode="after")
    def _usage_month(self) -> Self:
        if self.usage_month is not None and (
            self.kind != "usage_overage" or self.usage_month.day != 1
        ):
            raise ValueError("usage_month is the first day of a month, on overage lines only")
        # ADR-0038 §3: a month is billed once; an overage line without its month escapes that.
        if self.kind == "usage_overage" and self.usage_month is None:
            raise ValueError("an overage line names the month it bills (usage_month)")
        # Audit 2026-10-05 hardening: a negative price would hide a discount inside a charge
        # line. Only an ``adjustment`` line may be negative (a credit; there are no credit
        # notes); a ``discount`` is entered as a positive amount and stored as a deduction. The
        # invoice total can still never go below zero (``negative_total``).
        if self.unit_price_inr < 0 and self.kind != "adjustment":
            raise ValueError("unit_price_inr may be negative on adjustment lines only")
        return self


class InvoiceLineOut(Out):
    line_no: int
    kind: str
    description: str
    sac_code: str
    quantity: Decimal
    unit_price_inr: Decimal
    amount_inr: Decimal
    gst_rate: Decimal
    usage_month: dt.date | None = None
    # A consolidated group invoice's line: the school it bills and that school's draft.
    tenant_id: uuid.UUID | None = None
    source_invoice_id: uuid.UUID | None = None


class InvoiceCreate(In):
    subscription_id: uuid.UUID
    period_start: BillingDate


class InvoicePatch(In):
    lines: list[InvoiceLineIn] | None = Field(default=None, min_length=1, max_length=50)
    notes: (
        Annotated[
            str,
            BeforeValidator(_nfc),
            StringConstraints(max_length=1000, pattern=_NO_CONTROL_LINES),
        ]
        | None
    ) = None


class InvoiceOut(Out):
    id: uuid.UUID
    # A school invoice has tenant_id and subscription_id; a group's consolidated invoice has
    # group_id instead (ADR-0069).
    tenant_id: uuid.UUID | None
    subscription_id: uuid.UUID | None
    group_id: uuid.UUID | None = None
    # A school draft billed by this consolidated invoice of its group (it is never issued).
    consolidated_into_id: uuid.UUID | None = None
    status: InvoiceStatus
    invoice_number: str | None
    financial_year: str | None
    period_start: dt.date
    period_end: dt.date
    issue_date: dt.date | None
    due_date: dt.date | None
    supplier_legal_name: str
    supplier_gstin: str
    supplier_state_code: str
    recipient_legal_name: str
    recipient_gstin: str | None
    place_of_supply_state_code: str
    tax_type: Literal["cgst_sgst", "igst"]
    taxable_value_inr: Decimal
    cgst_inr: Decimal
    sgst_inr: Decimal
    igst_inr: Decimal
    total_inr: Decimal
    amount_paid_inr: Decimal
    tds_inr: Decimal
    balance_due_inr: Decimal
    notes: str | None
    void_reason: str | None
    version: int
    lines: list[InvoiceLineOut] = Field(default_factory=list)


class InvoicePdfDownloadOut(Out):
    """A presigned GET (at most 5 minutes, attachment) for an issued invoice's PDF."""

    url: str
    expires_at: dt.datetime
    filename: str
    content_type: Literal["application/pdf"] = "application/pdf"
    template_version: str
    size_bytes: int
    sha256: str


class PaymentIn(In):
    method: Literal["bank_transfer", "upi", "cheque", "other"]
    amount_inr: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
    tds_inr: Money = Decimal("0")
    received_on: dt.date
    reference: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9/_.-]{1,64}$")]
    notes: (
        Annotated[
            str, BeforeValidator(_nfc), StringConstraints(max_length=500, pattern=_NO_CONTROL_LINES)
        ]
        | None
    ) = None


class PaymentOut(Out):
    """One manual payment (docs/16 §5.9). ``reference`` and ``notes`` are operator-entered;
    ``*_by_name`` is the operator's display name (control-plane staff, never school data)."""

    id: uuid.UUID
    invoice_id: uuid.UUID
    provider: str
    method: str
    amount_inr: Decimal
    tds_inr: Decimal
    received_on: dt.date
    reference: str
    notes: str | None = None
    status: Literal["recorded", "reversed"]
    # NULL for an online payment applied from the provider (FA-13, FR-PAY-021).
    recorded_by: uuid.UUID | None = None
    recorded_by_name: str | None = None
    recorded_at: dt.datetime | None
    reversed_by: uuid.UUID | None = None
    reversed_by_name: str | None = None
    reversed_at: dt.datetime | None = None
    reversal_reason: str | None = None


class InvoicePaymentLinkOut(Out):
    """A Razorpay payment link of a SchoolOS invoice (FA-13; FR-PAY-017..024). SchoolOS is the
    merchant. ``needs_review``: paid but not applied (``review_reason``); refund it in
    Razorpay's dashboard. No payer details are kept."""

    id: uuid.UUID
    invoice_id: uuid.UUID
    # Exactly one of the two (a group's consolidated invoice: group_id; ADR-0069).
    tenant_id: uuid.UUID | None
    group_id: uuid.UUID | None = None
    provider: str
    provider_link_id: str
    short_url: str
    amount_inr: Decimal
    status: Literal["active", "paid", "cancelled", "expired", "needs_review"]
    expire_by: dt.datetime
    created_by: uuid.UUID
    created_at: dt.datetime | None
    payment_id: uuid.UUID | None = None
    provider_payment_id: str | None = None
    settled_at: dt.datetime | None = None
    review_reason: (
        Literal["invoice_not_open", "amount_exceeds_balance", "amount_mismatch"] | None
    ) = None
    cancelled_by: uuid.UUID | None = None
    cancelled_at: dt.datetime | None = None
    version: int


class InvoicePaymentLinksOut(Out):
    """An invoice's payment links, newest first; ``enabled`` says whether online payment of
    SchoolOS invoices is set up (``SOS_PLATFORM_PAYMENTS_ENABLED``)."""

    enabled: bool
    data: list[InvoicePaymentLinkOut]


# --- payment reminder e-mails (FR-PLT-019; FR-PLT-061..068; D94) ------------------------------

InvoiceReminderStatus = Literal["sent", "outcome_unknown", "rejected", "scheduled", "not_sent"]


class InvoiceReminderStepOut(Out):
    """One step of ``billing.yaml`` ``billing_emails.invoice_reminders.schedule`` for one
    invoice. ``send_on`` is null for a draft. ``status``: ``sent`` (with ``sent_at``),
    ``outcome_unknown`` (the provider may have sent it; never sent again), ``rejected`` (the
    provider refused the address), ``scheduled`` (still to come for an open invoice) or
    ``not_sent`` (its day passed without a send, or the invoice is settled, void or a draft)."""

    key: str
    offset_days: int
    relative_to: Literal["issue", "due"]
    send_on: dt.date | None
    status: InvoiceReminderStatus
    sent_at: dt.datetime | None = None
    with_payment_link: bool = False


class InvoiceRemindersOut(Out):
    """An invoice's payment reminder e-mails to its billing contact (FR-PLT-019). ``enabled``:
    an e-mail provider is configured (``SOS_EMAIL_PROVIDER``); while it is off nothing is
    sent. ``paused`` with who paused, when and why."""

    enabled: bool
    paused: bool
    paused_at: dt.datetime | None = None
    paused_by: uuid.UUID | None = None
    paused_by_name: str | None = None
    pause_reason: str | None = None
    steps: list[InvoiceReminderStepOut]


# --- school groups (FA-09; ADR-0069; FR-PLT-035..060) -----------------------------------------

SchoolGroupKind = Literal["trust", "society", "company", "other"]
SchoolGroupStatus = Literal["active", "archived"]
BillingMonth = Annotated[str, StringConstraints(pattern=r"^2[0-9]{3}-(0[1-9]|1[0-2])$")]
GroupNotes = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(max_length=1000, pattern=_NO_CONTROL_LINES)
]


class _GroupTax(In):
    @model_validator(mode="after")
    def _pan(self) -> Self:
        gstin = getattr(self, "gstin", None)
        pan = getattr(self, "pan", None)
        if gstin is not None and pan is not None and gstin[2:12] != pan:
            raise ValueError("GSTIN must contain the PAN")
        return self


class SchoolGroupIn(_GroupTax):
    """A trust, society or company that runs several schools. Business data only."""

    name: Text200
    legal_name: Text200
    kind: SchoolGroupKind = "trust"
    gstin: Gstin | None = None
    pan: Pan | None = None
    notes: GroupNotes | None = None


class SchoolGroupPatch(_GroupTax):
    name: Text200 | None = None
    legal_name: Text200 | None = None
    kind: SchoolGroupKind | None = None
    gstin: Gstin | None = None
    pan: Pan | None = None
    notes: GroupNotes | None = None
    status: SchoolGroupStatus | None = None


class SchoolGroupOut(Out):
    id: uuid.UUID
    name: str
    legal_name: str
    kind: SchoolGroupKind
    gstin: str | None
    pan: str | None
    notes: str | None
    status: SchoolGroupStatus
    school_count: int = 0
    # The group has its own billing account, so its schools can be invoiced together.
    has_billing_account: bool = False
    created_at: dt.datetime | None
    version: int


class SchoolGroupSchoolOut(Out):
    """A school attached to a group: platform rows only (deployment and subscription)."""

    tenant_id: uuid.UUID
    tenant_code: str
    school_name: str
    mode: Tier
    tenant_status: TenantStatus
    subscription_status: SubscriptionStatus | None = None
    attached_at: dt.datetime | None


class SchoolGroupDetailOut(SchoolGroupOut):
    schools: list[SchoolGroupSchoolOut] = Field(default_factory=list)


class SchoolGroupAttachIn(In):
    tenant_id: uuid.UUID


class GroupInvoiceIn(In):
    month: BillingMonth


class GroupInvoiceSchoolOut(Out):
    """One school's block on a consolidated invoice (or why it has none this month)."""

    tenant_id: uuid.UUID
    tenant_code: str
    school_name: str
    # 1-based position among the schools billed, in attach order (the discount bands use it).
    position: int | None = None
    # The school's drafts of the month that the invoice bills.
    source_invoice_ids: list[uuid.UUID] = Field(default_factory=list)
    discount_percent: Decimal = Decimal("0.00")
    taxable_value_inr: Decimal = Decimal("0.00")
    # Why the school is not on the invoice: no_draft (nothing drafted for the month),
    # already_billed (its drafts are on another consolidated invoice), closing (offboarding).
    skipped: Literal["no_draft", "already_billed", "closing"] | None = None


class GroupInvoicePreviewOut(Out):
    """What a consolidated invoice for ``month`` would hold now (nothing is written)."""

    group_id: uuid.UUID
    month: str
    recipient_legal_name: str
    recipient_gstin: str | None
    place_of_supply_state_code: str
    tax_type: Literal["cgst_sgst", "igst"]
    period_start: dt.date | None
    period_end: dt.date | None
    schools: list[GroupInvoiceSchoolOut]
    lines: list[InvoiceLineOut]
    taxable_value_inr: Decimal
    cgst_inr: Decimal
    sgst_inr: Decimal
    igst_inr: Decimal
    total_inr: Decimal
    # billing.yaml groups.discount.verified: false until the product owner confirms the rule.
    discount_verified: bool


class InvoiceRunIn(In):
    month: Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]


class JobOut(Out):
    id: uuid.UUID
    task_name: str
    idempotency_key: str
    status: str
    progress: dict[str, Any] | None
    error: str | None
    started_at: dt.datetime | None
    finished_at: dt.datetime | None


# --- tenants ----------------------------------------------------------------------------------


class OwnerIn(In):
    display_name: Text200
    email: EmailStr | None = None
    language: Literal["en", "te"] = "en"
    # FR-ACC-072: a new sign-in (left out: SchoolOS chooses the name), or the one they already use
    # in another school.
    sign_in_name: SignInName | None = Field(default=None, repr=False)
    existing_sign_in_name: SignInName | None = Field(default=None, repr=False)
    delivery: Literal["one_time_password", "email_link"] | None = Field(
        default=None,
        description="How a new owner gets their first password. Left out: a link when there is an "
        "e-mail address and e-mail is on, otherwise a one-time password.",
    )

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if self.existing_sign_in_name is not None and (
            self.sign_in_name is not None or self.delivery is not None
        ):
            raise ValueError("somebody who already has a sign-in keeps their name and password")
        if self.delivery == "email_link" and self.email is None:
            raise ValueError("a link needs an e-mail address")
        return self


class ProvisionIn(In):
    code: TenantCode
    school_name: Text200
    boards: list[SupportedBoard] = Field(default_factory=list, max_length=3)
    tier: Tier = "shared"
    custom_domain: Domain | None = None
    plan_id: uuid.UUID
    start_as: Literal["trial", "active"] = "trial"
    price_override_inr: Money | None = None
    override_reason: Reason | None = None
    owner: OwnerIn | None = None
    billing_account: BillingAccountIn

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.tier == "shared" and self.custom_domain is not None:
            raise ValueError("custom domains are only available on the dedicated tier")
        if self.tier == "shared" and self.owner is None:
            raise ValueError("an owner is required for a shared-tier school")
        if (self.price_override_inr is None) != (self.override_reason is None):
            raise ValueError("a negotiated price needs a reason")
        return self


class SubscriptionStartIn(In):
    """A new subscription for a school whose last one ended (FR-PYR-006)."""

    plan_id: uuid.UUID
    start_as: Literal["trial", "active"] = "active"


class ProvisionOut(Out):
    tenant_id: uuid.UUID
    deployment_id: uuid.UUID
    subscription_id: uuid.UUID
    billing_account_id: uuid.UUID
    tier: Tier
    tenant_status: TenantStatus
    owner_invite: Literal["created", "pending_role", "not_applicable", "existing"]
    # How a new owner signs in, answered ONCE by the request that finished the provisioning
    # (FR-ACC-072). Lost: POST /platform/tenants/{id}/owner-password.
    owner_credential: CredentialOut | None = None
    # Dedicated tier only, returned ONCE at creation for the provisioning runbook (SSM).
    heartbeat_key_id: str | None = None
    heartbeat_key: str | None = None


class TenantSummaryOut(Out):
    """A school as the control plane sees it: IDs, codes, public name, statuses, counts."""

    tenant_id: uuid.UUID
    code: str
    school_name: str
    tier: Tier
    tenant_status: TenantStatus
    deployment_status: str
    plan_code: str | None
    subscription_status: SubscriptionStatus | None
    app_version: str | None
    last_heartbeat_at: dt.datetime | None
    created_at: dt.datetime | None


class UsageCountsOut(Out):
    active_memberships: int
    users: int
    sections: int
    academic_years: int


ProvisioningState = Literal["registered", "initialised", "completed", "failed"]


class ProvisioningOut(Out):
    """Where a school's provisioning stands (FR-PLT-002, docs/16 §5.4). Codes only.

    ``resumable``: not completed and no runner holds it; an operator may resume it
    (``POST /platform/tenants/{id}/provisioning:resume``).
    """

    state: ProvisioningState
    failed_step: Literal["initialise", "owner_invite"] | None
    last_error: str | None
    attempts: int
    in_progress: bool
    resumable: bool
    updated_at: dt.datetime | None


# --- offboarding (FR-PLT-005, ADR-0029) --------------------------------------------------------

# A short reference to the school's written confirmation or our delivery record (e.g. a ticket
# or letter number). Not free text: no personal data (docs/16 §5.5).
OffboardingReference = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._/#:-]{0,79}$"),
]
OffboardingState = Literal[
    "awaiting_export", "scheduled", "deleting", "keys_destroyed", "completed"
]


class ConfirmExportIn(In):
    """The school confirmed it has its data export, or we delivered it (runbook R8)."""

    basis: Literal["school_confirmed", "delivered_by_us"]
    reference: OffboardingReference


class ConfirmTeardownIn(In):
    """Dedicated tier: the host's KMS key is scheduled for deletion and the host destroyed
    (Terraform, docs/16 §13.4); references to those runs."""

    kms_deletion_reference: OffboardingReference
    host_teardown_reference: OffboardingReference


class DeletionCertificateOut(Out):
    id: uuid.UUID
    issued_at: dt.datetime
    template_version: str
    content_sha256: str
    pdf_sha256: str
    size_bytes: int


class CertificateDownloadOut(Out):
    """A presigned GET (at most 5 minutes, attachment) for a certificate of deletion."""

    url: str
    expires_at: dt.datetime
    filename: str
    content_type: Literal["application/pdf"] = "application/pdf"
    size_bytes: int
    sha256: str


class OffboardingOut(Out):
    """Progress of a school's offboarding (docs/16 §5.5). Codes, counts and IDs only.

    ``inventory``: rows per category before deletion; ``remaining``: rows per table still found
    by the last verification (empty when complete). ``overdue``: the 30-day deadline passed
    before the certificate was issued.
    """

    tenant_id: uuid.UUID
    tier: Tier
    state: OffboardingState
    approved_at: dt.datetime
    deadline_at: dt.datetime
    overdue: bool
    due_soon: bool
    export_basis: Literal["school_confirmed", "delivered_by_us"] | None
    export_reference: str | None
    export_confirmed_at: dt.datetime | None
    kms_deletion_reference: str | None
    host_teardown_reference: str | None
    teardown_confirmed_at: dt.datetime | None
    inventory: dict[str, int] | None
    objects_before: int | None
    remaining: dict[str, int] | None
    objects_deleted: int | None
    profiles_cleared: int | None
    keys_destroyed: int | None
    deletion_started_at: dt.datetime | None
    data_deleted_at: dt.datetime | None
    keys_destroyed_at: dt.datetime | None
    completed_at: dt.datetime | None
    audit_delete_after: dt.datetime | None
    audit_deleted_at: dt.datetime | None
    failed_step: Literal["inventory", "purge", "verify", "keys", "certificate", "audit"] | None
    last_error: str | None
    attempts: int
    in_progress: bool
    certificate: DeletionCertificateOut | None
    hold_override_requested_by: uuid.UUID | None = None
    hold_override_requested_at: dt.datetime | None = None
    hold_override_request_expires_at: dt.datetime | None = Field(
        default=None,
        description="A hold override not approved by then has expired (two_person_request_ttl).",
    )
    hold_override_reason: str | None = None
    hold_override_holds: int | None = Field(
        default=None, description="Legal holds in force when the override was asked for."
    )
    hold_override_approved_by: uuid.UUID | None = None
    hold_override_approved_at: dt.datetime | None = None


class LegalHoldsOut(Out):
    """Legal holds in force in a school, as a count only (FR-PLT-031; ADR-0059, ADR-0020
    amendment of D88). No hold, student or reason is ever shown to the control plane."""

    tenant_id: uuid.UUID
    available: bool = Field(
        description="False for a dedicated host: its holds live on the host and are not counted "
        "here (check with the school before the teardown)."
    )
    active: int | None = Field(description="Holds in force (active or awaiting their lift).")
    blocks_deletion: bool = Field(
        description="The deletion job will not start: holds are in force and no override was "
        "approved by two operators."
    )
    checked_at: dt.datetime


class TenantDetailOut(TenantSummaryOut):
    boards: list[str]
    tenant_status_reason: str | None
    # An operator security hold is on (audit 2026-10-06 R-18). It is independent of a billing
    # suspension: the school is active only when neither is set (docs/16 §9).
    security_hold: bool = False
    offboard_requested_at: dt.datetime | None
    # The operator who asked, and when an unapproved request stops being approvable (audit
    # 2026-10-05 A-13: two-person requests expire; roles.yaml two_person_request_ttl_hours).
    offboard_requested_by: uuid.UUID | None = None
    offboard_request_expires_at: dt.datetime | None = None
    offboard_approved_at: dt.datetime | None
    subscription: SubscriptionOut | None
    counts: UsageCountsOut | None
    open_tickets: int
    invoices: list[InvoiceOut]
    flag_overrides: dict[str, bool]
    provisioning: ProvisioningOut | None = None
    offboarding: OffboardingOut | None = None


# --- usage ------------------------------------------------------------------------------------


class UsageDailyOut(Out):
    tenant_id: uuid.UUID
    usage_date: dt.date
    source: str
    active_users: int
    staff_users: int
    students_active: int
    storage_bytes: int
    documents: int
    ai_queries: int
    ai_input_tokens: int
    ai_output_tokens: int
    ai_cost_inr: Decimal
    ai_answers: int = 0
    # The part of storage_bytes that is files SchoolOS generated (certificates, receipts,
    # report cards, exports, print jobs, full data exports; FR-PLT-076). ``None``: not known
    # (days before 0141, older dedicated hosts).
    generated_file_bytes: int | None = None


# --- flags ------------------------------------------------------------------------------------


class FlagIn(In):
    enabled: bool
    rollout_percent: int | None = Field(default=None, ge=0, le=100)
    description: (
        Annotated[
            str, BeforeValidator(_nfc), StringConstraints(max_length=300, pattern=_NO_CONTROL_LINE)
        ]
        | None
    ) = None


class FlagOverrideIn(In):
    enabled: bool


class FlagOut(Out):
    key: str
    tenant_id: uuid.UUID | None
    enabled: bool
    rollout_percent: int | None
    description: str | None
    updated_at: dt.datetime | None
    version: int


# --- fleet ------------------------------------------------------------------------------------


class DeploymentOut(Out):
    id: uuid.UUID
    tenant_id: uuid.UUID
    tenant_code: str
    school_name: str
    mode: Tier
    region: str
    backup_region: str
    host_ref: str | None
    hostname: str | None
    custom_domain: str | None
    tenant_status: TenantStatus
    status: str
    app_version: str | None
    target_version: str | None
    last_heartbeat_at: dt.datetime | None
    heartbeat_key_id: str | None
    heartbeat_next_key_id: str | None
    version: int
    # FR-PLT-130: fields the control plane ignored in the last accepted heartbeat (a newer host);
    # None before the first heartbeat that kept the count. A count only, never names or values.
    ignored_field_count: int | None = Field(default_factory=lambda: None)


class DeploymentPatch(In):
    target_version: Version | None = None
    custom_domain: Domain | None = None
    hostname: Domain | None = None
    host_ref: Annotated[str, StringConstraints(pattern=r"^i-[0-9a-f]{8,17}$")] | None = None


class HeartbeatKeyOut(Out):
    deployment_id: uuid.UUID
    heartbeat_key_id: str
    heartbeat_key: str


class FleetVersionOut(Out):
    version: str
    deployments: int


# --- heartbeat (SEC-028): typed, no free text -------------------------------------------------

HealthValue = Literal["ok", "degraded", "down", "unknown"]
QueueName = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,32}$")]


class _HostIn(BaseModel):
    """What a dedicated host sends (FR-PLT-106..112; ADR-0015 amendment 2026-11-17): a field the
    control plane does not know yet (a host one release newer) is ignored, never stored, and
    never a reason to drop the signed heartbeat. Known fields stay typed and constrained."""

    model_config = ConfigDict(extra="ignore", frozen=True, strict=False)


class HbHealth(_HostIn):
    api: HealthValue
    worker: HealthValue
    beat: HealthValue
    db: HealthValue
    valkey: HealthValue
    s3: HealthValue


class HbQueue(_HostIn):
    depth: int = Field(ge=0, le=10_000_000)
    oldest_s: int = Field(ge=0, le=100_000_000)


class HbHost(_HostIn):
    disk_used_pct: float = Field(ge=0, le=100)
    mem_used_pct: float = Field(ge=0, le=100)
    load_1m: float = Field(ge=0, le=10_000)
    uptime_s: int = Field(ge=0)


class HbDb(_HostIn):
    size_bytes: int = Field(ge=0)
    connections: int = Field(ge=0, le=100_000)


class HbBackup(_HostIn):
    last_base_backup_at: AwareDatetime | None = None
    wal_archive_lag_s: int | None = Field(default=None, ge=0)
    last_pg_dump_at: AwareDatetime | None = None
    status: Literal["ok", "failing", "unknown"] = "unknown"


class HbTls(_HostIn):
    cert_expires_at: AwareDatetime | None = None


class HbAudit(_HostIn):
    last_verified_at: AwareDatetime | None = None
    result: Literal["ok", "broken", "unknown"] = "unknown"


class HbUsage(_HostIn):
    date: dt.date
    active_users: int = Field(ge=0)
    staff_users: int = Field(ge=0)
    students_active: int = Field(ge=0)
    storage_bytes: int = Field(ge=0)
    documents: int = Field(ge=0)
    ai_queries: int = Field(ge=0)
    ai_input_tokens: int = Field(ge=0)
    ai_output_tokens: int = Field(ge=0)
    ai_cost_usd: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=4)]
    # Billable AI answers that day (docs/16 §11); absent from hosts older than 0041 (0).
    ai_answers: int = Field(default=0, ge=0)
    # Generated-file part of storage_bytes (FR-PLT-076); absent from hosts older than 0141.
    generated_file_bytes: int | None = Field(default=None, ge=0)


class HeartbeatIn(_HostIn):
    schema_version: Literal[1]
    deployment_id: uuid.UUID
    tenant_id: uuid.UUID
    sent_at: AwareDatetime
    nonce: uuid.UUID
    app_version: Version
    git_sha: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{7,40}$")] | None = None
    db_revision: Annotated[str, StringConstraints(pattern=r"^[0-9a-z_]{1,64}$")] | None = None
    health: HbHealth
    queues: dict[QueueName, HbQueue] = Field(default_factory=dict, max_length=16)
    errors_5xx_rate_15m: float = Field(default=0.0, ge=0, le=1)
    host: HbHost | None = None
    db: HbDb | None = None
    backup: HbBackup | None = None
    tls: HbTls | None = None
    audit: HbAudit | None = None
    usage: HbUsage | None = None


class AnnouncementBrief(Out):
    id: uuid.UUID
    severity: str
    title_en: str
    title_te: str
    body_en: str
    body_te: str
    starts_at: dt.datetime
    ends_at: dt.datetime


class HbAiAllowance(Out):
    """The AI answer bundle's included answers a month (ADR-0020 B3, ADR-0058); ``None``: no
    bundle, the school's own ``ai_monthly_budget_inr`` applies."""

    included_answers: int | None = Field(default=None, gt=0)


class HbBillingSummary(Out):
    """The school's subscription for its Plan and billing page on a dedicated host (ADR-0058;
    docs/16 §19 Q7). Platform billing data only, never student data."""

    plan_code: str
    plan_name: str
    tier: str
    billing_period: str
    status: str
    current_period_start: dt.date
    current_period_end: dt.date
    trial_ends_at: dt.datetime | None = None
    past_due_since: dt.date | None = None
    grace_ends_on: dt.date | None = None
    cancel_at_period_end: bool = False
    amount_due_inr: Decimal = Decimal("0.00")
    # The next invoice is drafted for the period starting on this day (billing in advance);
    # ``None`` while in trial, when the subscription ends at the period end, or is suspended.
    next_invoice_on: dt.date | None = None
    # Estimate including GST: the plan (or override) and the AI answer bundle. Per-student
    # lines and last month's AI overage are added when the invoice is drafted.
    next_invoice_amount_inr: Decimal | None = None
    # ADR-0076: the latest usage day the control plane holds for this school (the host's own
    # heartbeat counts) against the plan's limits; counts only. Old hosts ignore both fields.
    usage_date: dt.date | None = None
    usage: list[UsageMeter] = Field(default_factory=list, max_length=20)
    # FR-PLT-077: stored bytes split into the school's documents and generated files (counts
    # only; ``None`` while the breakdown is not known). Old hosts ignore it.
    stored_files: StoredFilesBreakdown | None = None


class HeartbeatOut(Out):
    """The heartbeat answer, signed by the control plane with the deployment's key (ADR-0058).

    Old hosts ignore the fields after ``announcements``. A signed answer always carries the
    deployment's effective ``feature_flags`` (the host makes them its per-school overrides),
    ``ai_allowance`` and ``billing`` (``None``: no live subscription). ``request_nonce`` echoes
    the heartbeat it answers."""

    received_at: dt.datetime
    target_version: str | None
    min_supported_version: str
    announcements: list[AnnouncementBrief]
    request_nonce: uuid.UUID | None = None
    feature_flags: dict[FlagKey, bool] = Field(default_factory=dict, max_length=200)
    ai_allowance: HbAiAllowance | None = None
    billing: HbBillingSummary | None = None


# --- announcements ----------------------------------------------------------------------------


class AnnouncementIn(In):
    """``title_te`` and ``body_te`` are optional while Telugu is hidden (ADR-0036): left out or
    empty, the English text is stored in their place (a new announcement) or the stored text is
    kept (an update). While Telugu is shown they are required (422)."""

    title_en: Annotated[
        str,
        BeforeValidator(_nfc),
        StringConstraints(min_length=1, max_length=120, pattern=_NO_CONTROL_LINE),
    ]
    title_te: Annotated[
        str, BeforeValidator(_nfc), StringConstraints(max_length=120, pattern=_NO_CONTROL_LINE)
    ] = ""
    body_en: Annotated[
        str,
        BeforeValidator(_nfc),
        StringConstraints(min_length=1, max_length=1000, pattern=_NO_CONTROL_LINES),
    ]
    body_te: Annotated[
        str, BeforeValidator(_nfc), StringConstraints(max_length=1000, pattern=_NO_CONTROL_LINES)
    ] = ""
    severity: Literal["info", "maintenance", "warning", "critical"] = "info"
    audience: Literal["all", "tier", "tenants"] = "all"
    audience_tier: Tier | None = None
    audience_tenant_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    status: Literal["draft", "scheduled"] = "scheduled"

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        if (self.audience == "tier") != (self.audience_tier is not None):
            raise ValueError("audience_tier is required exactly for audience 'tier'")
        if (self.audience == "tenants") != bool(self.audience_tenant_ids):
            raise ValueError("audience_tenant_ids is required exactly for audience 'tenants'")
        return self


class AnnouncementOut(Out):
    id: uuid.UUID
    title_en: str
    title_te: str
    body_en: str
    body_te: str
    severity: str
    audience: str
    audience_tier: str | None
    audience_tenant_ids: list[uuid.UUID]
    starts_at: dt.datetime
    ends_at: dt.datetime
    # draft, pending_approval (a critical announcement waiting for a second operator; schools
    # do not see it), scheduled, cancelled.
    status: str
    version: int
    created_by: uuid.UUID | None = None
    submitted_by: uuid.UUID | None = None
    submitted_at: dt.datetime | None = None
    approved_by: uuid.UUID | None = None
    approved_at: dt.datetime | None = None
    # When a pending approval stops being approvable (roles.yaml two_person_request_ttl_hours).
    approval_expires_at: dt.datetime | None = None


# --- support ----------------------------------------------------------------------------------

TicketCategory = Literal[
    "access", "import", "data_quality", "exports", "documents", "ask", "billing", "bug", "other"
]
TicketPriority = Literal["p1", "p2", "p3", "p4"]
TicketStatus = Literal["open", "in_progress", "waiting_on_school", "resolved", "closed"]
MessageBody = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=4000, pattern=_NO_CONTROL_LINES),
]


class TicketCreateOperator(In):
    tenant_id: uuid.UUID
    channel: Literal["email", "phone", "whatsapp"]
    category: TicketCategory
    priority: TicketPriority = "p3"
    subject: Text200
    body: MessageBody


class TicketCreateSchool(In):
    category: TicketCategory
    priority: TicketPriority = "p3"
    subject: Text200
    body: MessageBody


class TicketMessageIn(In):
    body: MessageBody
    internal_note: bool = False


class SchoolTicketMessageIn(In):
    body: MessageBody


class TicketPatch(In):
    status: TicketStatus | None = None
    priority: TicketPriority | None = None
    assigned_to: uuid.UUID | None = None
    personal_data_flagged: bool | None = None


class TicketMessageOut(Out):
    id: uuid.UUID
    author_type: str
    author_id: uuid.UUID | None
    body: str
    internal_note: bool
    created_at: dt.datetime | None


class TicketOut(Out):
    id: uuid.UUID
    ticket_no: int
    number: str
    tenant_id: uuid.UUID
    channel: str
    category: str
    priority: str
    subject: str
    status: TicketStatus
    assigned_to: uuid.UUID | None
    assigned_to_name: str | None = Field(
        default=None, description="The assigned operator's name; operators only."
    )
    first_response_due_at: dt.datetime
    resolution_due_at: dt.datetime
    first_responded_at: dt.datetime | None
    resolved_at: dt.datetime | None
    closed_at: dt.datetime | None
    personal_data_flagged: bool
    created_at: dt.datetime | None
    updated_at: dt.datetime | None
    version: int
    messages: list[TicketMessageOut] = Field(default_factory=list)


# --- break-glass ------------------------------------------------------------------------------


BreakGlassScopeKey = Literal["section_id", "class_id"]
EMERGENCY_REASON_CODES = frozenset({"security_incident", "legal_obligation"})


class BreakGlassIn(In):
    tenant_id: uuid.UUID
    reason_code: Literal["support_request", "security_incident", "legal_obligation"]
    reason: Reason
    # Audit DL-10: only keys that really narrow the grant (they become membership scopes in the
    # school, app.breakglass) are accepted; any other key (student, batch, document...) would look
    # narrow to the approver but grant the whole school. Empty = the whole school, shown as such.
    scope: dict[BreakGlassScopeKey, uuid.UUID] = Field(default_factory=dict, max_length=2)
    duration_minutes: int = Field(ge=15, le=480)
    emergency: bool = False

    @model_validator(mode="after")
    def _emergency_reason(self) -> Self:
        # Audit 2026-10-05 A-13: access without the school's approval is only for an active
        # security incident or a legal obligation, never an ordinary support request.
        if self.emergency and self.reason_code not in EMERGENCY_REASON_CODES:
            raise ValueError(
                "emergency access needs reason_code security_incident or legal_obligation"
            )
        return self


class BreakGlassOut(Out):
    id: uuid.UUID
    tenant_id: uuid.UUID
    requested_by: uuid.UUID
    reason_code: str
    reason: str
    scope: dict[str, Any]
    duration_minutes: int
    emergency: bool
    status: str
    emergency_confirmed_by_1: uuid.UUID | None
    emergency_confirmed_by_2: uuid.UUID | None
    created_at: dt.datetime | None
    # When an emergency request still waiting for its two confirmations stops being
    # confirmable (audit 2026-10-05 A-13); null otherwise.
    confirm_by: dt.datetime | None = None
    # ADR-0080 decision 11: the school's host to open it on, for the operator who asked, while the
    # grant can be used; null otherwise.
    open_url: str | None = None


class HandoverIn(In):
    """Open the school of an approved request (ADR-0080 decision 11)."""

    challenge: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")] = Field(
        description="SHA-256 (base64url) of the secret the school's host keeps in this browser."
    )


class HandoverOut(Out):
    """Goes to ``redeem_url`` in the URL fragment, then in one POST: never in a logged address."""

    assertion: str = Field(repr=False)
    redeem_url: str
    expires_in_s: int


# --- dashboard / audit ------------------------------------------------------------------------


class IncidentClockOut(Out):
    """An open incident clock that is due soon or overdue (D49 part 2; FR-DPDP-031): the same
    rules as the beat alerts (:mod:`app.platform.incident_alerts`). Ids, codes and times only:
    never the summary, a school name or a count."""

    incident_id: uuid.UUID
    severity: Literal["P1", "P2", "P3", "P4"]
    clock: Literal["cert_in", "school_notice"]
    stage: Literal["due_soon", "overdue"]
    due_at: dt.datetime
    minutes_left: int = Field(description="Whole minutes to the deadline; negative when overdue.")
    tenant_id: uuid.UUID | None = Field(
        default=None, description="The school of a school-notice clock; null for CERT-In."
    )
    tenant_code: str | None = None


class DashboardOut(Out):
    mrr_inr: Decimal | None = None
    arr_inr: Decimal | None = None
    schools_by_status: dict[str, int] | None = None
    schools_by_tier: dict[str, int] | None = None
    trials_running: int | None = None
    trials_ending_14d: int | None = None
    trials_ended: int | None = Field(
        default=None,
        description="Trials whose end has passed: each waits for an operator to start the paid "
        "plan, extend the trial or cancel it (docs/16 §9.2).",
    )
    schools_without_subscription: int | None = Field(
        default=None,
        description="Schools that are still served (not offboarding or deleted) but have no live "
        "subscription, so nobody bills them (FR-PYR-007).",
    )
    past_due_count: int | None = None
    past_due_amount_inr: Decimal | None = None
    oldest_overdue_due_date: dt.date | None = None
    fleet_by_status: dict[str, int] | None = None
    fleet_versions: dict[str, int] | None = None
    ai_spend_mtd_inr: Decimal | None = None
    ai_spend_top: list[dict[str, Any]] | None = None
    open_tickets_by_priority: dict[str, int] | None = None
    tickets_sla_breached: int | None = None
    incident_clocks: list[IncidentClockOut] | None = Field(
        default=None,
        description="Open incident clocks due soon or overdue, most urgent first; only for "
        "holders of platform.incidents.read (D49 part 2).",
    )
    plan_limit_alerts: dict[str, int] | None = Field(
        default=None,
        description="Schools whose plan-limit crossings this billing period reached 80 or 100 % "
        "at their highest, keyed by that threshold ('80', '100'); only for holders of "
        "platform.usage.read (docs/16 §5.10, D57). Limits never block school work.",
    )


class PlatformAuditEventOut(Out):
    id: uuid.UUID
    seq: int
    occurred_at: dt.datetime
    actor_type: str
    actor_id: uuid.UUID | None
    action: str
    resource_type: str
    resource_id: uuid.UUID | None
    subject_tenant_id: uuid.UUID | None
    summary: dict[str, Any]
    request_id: str | None


class AuditVerifyOut(Out):
    job_id: uuid.UUID
    ok: bool
    checked: int
    first_bad_seq: int | None
    reason: str | None


class OffboardRequestIn(Reasoned):
    pass


class OffboardApproveIn(In):
    """The request the second operator read (``offboard_requested_at`` of the school they saw):
    when it was withdrawn and asked again meanwhile, the approval is refused with 409
    ``request_changed`` instead of approving a request they never saw (FR-QA5-121). The console
    always sends it."""

    requested_at: dt.datetime


class RequestSeenIn(In):
    """The request the second operator read (its ``requested_at``: ``hold_override_requested_at``
    of the offboarding run, ``reopen_requested_at`` of the incident): when it was withdrawn and
    asked again meanwhile, the second step is refused with 409 ``request_changed`` instead of
    approving a request they never saw (FR-QA5-168). The console always sends it."""

    requested_at: dt.datetime


class HoldOverrideIn(Reasoned):
    """Why the school's data may be deleted although legal holds are in force (FR-PLT-033)."""
