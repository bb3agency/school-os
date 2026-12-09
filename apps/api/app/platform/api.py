"""Control-plane routes ``/api/v1/platform/*`` and the fleet heartbeat (docs/16 §8).

Mounted only when ``SOS_DEPLOYMENT_MODE=shared`` (ADR-0017). Every route declares
``require_platform(...)`` (operators) or ``require_fleet_signature()`` (heartbeat). Handlers are
thin: parse, call a service, shape the response. Creating POSTs honour ``Idempotency-Key``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, BaseModel

from app.authz.kv import kv_store
from app.core.crypto import KeyWrapper
from app.core.errors import BadRequest, ValidationFailed
from app.identity.schemas import CredentialOut
from app.ops.idempotency import (
    IdempotencyRecord,
    IdempotencyStore,
    KVIdempotencyStore,
    check_key,
    request_hash,
    resolve_existing,
)
from app.platform import (
    announcements,
    audit_view,
    billing,
    billing_emails,
    breakglass,
    dashboard,
    drills,
    flags,
    fleet,
    groups,
    incident_alerts,
    incidents,
    invoice_files,
    offboarding,
    operators,
    payment_links,
    provisioning,
    recovery,
    support,
    tenants,
    usage,
)
from app.platform.auth import OperatorContext, require_platform
from app.platform.common import Actor, if_match_required, must, today_ist
from app.platform.permissions import ANY_OPERATOR
from app.platform.schemas import (
    AiBundleIn,
    AiBundleOut,
    AiQuotaAlertOut,
    AnnouncementIn,
    AnnouncementOut,
    AuditVerifyOut,
    BillingAccountIn,
    BillingAccountOut,
    BreakGlassIn,
    BreakGlassOut,
    CertificateDownloadOut,
    ChangePlanIn,
    ConfirmExportIn,
    ConfirmTeardownIn,
    DashboardOut,
    DeploymentOut,
    DeploymentPatch,
    ExtendTrialIn,
    FlagIn,
    FlagKey,
    FlagOut,
    FlagOverrideIn,
    FleetVersionOut,
    GroupInvoiceIn,
    GroupInvoicePreviewOut,
    HandoverIn,
    HandoverOut,
    HeartbeatKeyOut,
    HeartbeatOut,
    HoldOverrideIn,
    IncidentClockOut,
    InvoiceCreate,
    InvoiceOut,
    InvoicePatch,
    InvoicePaymentLinkOut,
    InvoicePaymentLinksOut,
    InvoicePdfDownloadOut,
    InvoiceRemindersOut,
    InvoiceRunIn,
    JobOut,
    LegalHoldsOut,
    MeOut,
    OffboardApproveIn,
    OffboardingOut,
    OffboardRequestIn,
    OperatorInvite,
    OperatorLinkOut,
    OperatorOut,
    OperatorRolesIn,
    OwnerRecoveryIn,
    Page,
    PaymentIn,
    PaymentOut,
    PlanIn,
    PlanLimitAlertOut,
    PlanOut,
    PlanPatch,
    PlatformAuditEventOut,
    PriceOverrideIn,
    ProvisionIn,
    ProvisionOut,
    Reasoned,
    RecoveryDoneOut,
    RecoveryOut,
    RequestSeenIn,
    SchoolGroupAttachIn,
    SchoolGroupDetailOut,
    SchoolGroupIn,
    SchoolGroupOut,
    SchoolGroupPatch,
    SchoolOwnerOut,
    SubscriptionOut,
    SubscriptionStartIn,
    SuspendSubscriptionIn,
    TenantAiAnswersOut,
    TenantDetailOut,
    TenantSummaryOut,
    TicketCreateOperator,
    TicketMessageIn,
    TicketOut,
    TicketPatch,
    UsageDailyOut,
)

router = APIRouter(prefix="/api/v1/platform", tags=["platform"])
fleet_router = APIRouter(prefix="/api/v1/fleet", tags=["fleet"])

Ctx = OperatorContext
Limit = Annotated[int, Query(ge=1, le=200)]
# Query strings are bounded like body strings (docs/09 §2; API4): an opaque cursor and a short
# filter value (status, tier, plan code, priority).
Cursor = Annotated[str | None, Query(max_length=512)]
Filter = Annotated[str | None, Query(max_length=64)]
IdemKey = Annotated[str | None, Header(alias="Idempotency-Key")]
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def _actor(ctx: OperatorContext) -> Actor:
    return Actor(ctx.operator_id, ctx.request_id)


def _optional_version(if_match: str | None) -> int | None:
    """The version in ``If-Match`` when sent. Only for the create-or-replace flag routes, whose
    service requires it once the flag exists (AA-13)."""
    if if_match is None:
        return None
    raw = if_match.removeprefix("W/").strip('"')
    if not raw.isdigit():
        raise BadRequest("If-Match must be an ETag returned by the API.", code="bad_if_match")
    return int(raw)


def _version(if_match: str | None) -> int:
    """The version in the required ``If-Match`` of an update (audit 2026-10-04 AA-13; docs/09
    §2): missing -> 400 ``if_match_required``, the tenant routes' answer; stale -> 412 from the
    service. Two operators editing at once can no longer overwrite each other."""
    version = _optional_version(if_match)
    if version is None:
        raise if_match_required()
    return version


def _etag(response: Response, version: int) -> None:
    response.headers["ETag"] = f'"{version}"'


# --- dependencies that tests override ---------------------------------------------------------


def get_idempotency_store() -> IdempotencyStore:
    """Per-operator Idempotency-Key records in the shared Valkey store (app.authz.kv)."""
    return KVIdempotencyStore(kv_store(), prefix="sos:idem:platform:")


def get_key_wrapper() -> KeyWrapper:
    return fleet.get_fleet_key_wrapper()


Store = Annotated[IdempotencyStore, Depends(get_idempotency_store)]
Wrapper = Annotated[KeyWrapper, Depends(get_key_wrapper)]


def _idempotent(
    *,
    ctx: OperatorContext,
    request: Request,
    response: Response,
    store: IdempotencyStore,
    key: str | None,
    body: BaseModel | None,
    run: Callable[[], tuple[uuid.UUID, BaseModel]],
    replay: Callable[[uuid.UUID], BaseModel],
    resource_type: str,
    location: Callable[[uuid.UUID], str],
    status_code: int = 201,
    required: bool = True,
) -> Any:
    """Run ``run`` once per (operator, Idempotency-Key); replays return the same resource.
    ``required=False`` accepts a request without a key (routes whose callers do not send one
    yet); a key, when sent, is honoured the same way."""
    if key is None and not required:
        rid, result = run()
        response.status_code = status_code
        response.headers["Location"] = location(rid)
        return result
    if key is None:
        raise BadRequest(
            "Send an Idempotency-Key header with this request.", code="idempotency_key_required"
        )
    check_key(key)
    digest = request_hash(
        request.method,
        request.url.path,
        body.model_dump_json().encode() if body is not None else b"",
    )
    scope = f"op:{ctx.operator_id}"
    existing = store.begin(scope, key, digest)
    if existing is not None:
        record = resolve_existing(existing, digest)
        rid = uuid.UUID(must(record.resource_id))
        response.status_code = record.status_code or status_code
        if record.location:
            response.headers["Location"] = record.location
        return replay(rid)
    try:
        rid, result = run()
    except Exception:
        store.abandon(scope, key)
        raise
    loc = location(rid)
    store.complete(
        scope,
        key,
        IdempotencyRecord(digest, "completed", status_code, resource_type, str(rid), loc),
    )
    response.status_code = status_code
    response.headers["Location"] = loc
    return result


# --- operator session / dashboard -------------------------------------------------------------


@router.get("/me", response_model=MeOut)
def me(*, ctx: Annotated[Ctx, Depends(require_platform(ANY_OPERATOR))]) -> MeOut:
    return MeOut(
        operator_id=ctx.operator_id,
        roles=sorted(ctx.roles),
        permissions=sorted(ctx.permissions),
        step_up_fresh=ctx.step_up_fresh,
    )


@router.get("/dashboard", response_model=DashboardOut)
def get_dashboard(*, ctx: Annotated[Ctx, Depends(require_platform(ANY_OPERATOR))]) -> DashboardOut:
    return dashboard.build(ctx.permissions)


# --- tenants ----------------------------------------------------------------------------------


@router.get("/tenants", response_model=Page[TenantSummaryOut])
def list_tenants(
    *,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.read"))],
    status: Filter = None,
    tier: Filter = None,
    plan: Filter = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    trial_ending: bool = False,
    trial_ended: bool = False,
    past_due: bool = False,
    no_subscription: bool = False,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[TenantSummaryOut]:
    """Schools, newest first. ``trial_ending``: the trial ends in the next 14 days;
    ``trial_ended``: it has ended and nobody decided yet; ``no_subscription``: still served but
    without a live subscription."""
    items, nxt = tenants.list_tenants(
        status=status,
        tier=tier,
        plan=plan,
        q=q,
        trial_ending=trial_ending,
        trial_ended=trial_ended,
        past_due=past_due,
        no_subscription=no_subscription,
        limit=limit,
        cursor=cursor,
    )
    return Page[TenantSummaryOut](data=items, next_cursor=nxt)


@router.post("/tenants", response_model=ProvisionOut, status_code=201)
def provision_tenant(
    *,
    request: Request,
    response: Response,
    data: ProvisionIn,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.provision"))],
    store: Store,
    wrapper: Wrapper,
    idempotency_key: IdemKey = None,
) -> Any:
    """Provision a school on the shared tier or register a dedicated host (FR-PLT-002/003).

    Submitting the same request again (any Idempotency-Key) resumes an unfinished provisioning
    or replays the finished one; the same code with a different request is 409 ``duplicate``;
    a provisioning another request is running is 409 ``provisioning_in_progress``. The
    dedicated heartbeat key is returned only in the first response."""

    def run() -> tuple[uuid.UUID, BaseModel]:
        out = provisioning.provision(_actor(ctx), data, wrapper=wrapper)
        return out.tenant_id, out

    def replay(tid: uuid.UUID) -> BaseModel:
        return provisioning.provision_result(tid)

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=replay,
        resource_type="tenant",
        location=lambda t: f"/api/v1/platform/tenants/{t}",
    )


@router.get("/tenants/{tenant_id}", response_model=TenantDetailOut)
def get_tenant(
    *, tenant_id: uuid.UUID, ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.read"))]
) -> TenantDetailOut:
    return tenants.get_tenant(tenant_id)


@router.post("/tenants/{tenant_id}/provisioning:resume", response_model=ProvisionOut)
def resume_provisioning(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.provision"))],
    wrapper: Wrapper,
) -> ProvisionOut:
    """Resume an unfinished or failed provisioning (FR-PLT-002, docs/16 §5.4).

    Idempotent: a finished provisioning is returned as it is. 409 ``provisioning_in_progress``
    while another request holds it; 409 ``resume_needs_request`` for a provisioning started
    before resumable provisioning (submit the same request again)."""
    return provisioning.resume(_actor(ctx), tenant_id, wrapper=wrapper)


@router.post("/tenants/{tenant_id}/activate", response_model=TenantDetailOut)
def activate_tenant(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.provision"))],
) -> TenantDetailOut:
    """Go-live (provisioning -> active). 409 ``provisioning_incomplete`` until provisioning has
    finished; also refused by the database without a data key."""
    return tenants.activate(_actor(ctx), tenant_id)


@router.post("/tenants/{tenant_id}/owner-invite:resend", status_code=202)
def resend_owner_invite(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.provision"))],
) -> dict[str, str]:
    """Queue the school owner's invitation email again (D62, D65). Allowed while the school is
    provisioning, active or suspended; 409 ``invalid_state`` once offboarding or deleted. Only
    queued: the school side sends nothing if the owner already accepted, and keeps the 10-minute
    invitation cool-down."""
    tenants.resend_owner_invite(_actor(ctx), tenant_id)
    return {"status": "queued"}


@router.post("/tenants/{tenant_id}/owner-password", response_model=CredentialOut)
def renew_owner_password(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.provision"))],
) -> CredentialOut:
    """A new one-time password for a school's first owner, answered **once** (FR-ACC-072). Only
    while nobody of the school has ever signed in: 409 ``owner_signed_in`` after that, 409
    ``invalid_state`` for a dedicated or offboarded school."""
    return tenants.renew_owner_password(_actor(ctx), tenant_id)


@router.post("/tenants/{tenant_id}/suspend", response_model=TenantDetailOut)
def suspend_tenant(
    *,
    tenant_id: uuid.UUID,
    data: Reasoned,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.suspend"))],
) -> TenantDetailOut:
    return tenants.suspend(_actor(ctx), tenant_id, data.reason)


@router.post("/tenants/{tenant_id}/reactivate", response_model=TenantDetailOut)
def reactivate_tenant(
    *,
    tenant_id: uuid.UUID,
    data: Reasoned,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.suspend"))],
) -> TenantDetailOut:
    return tenants.reactivate(_actor(ctx), tenant_id, data.reason)


@router.post("/tenants/{tenant_id}/offboarding", response_model=TenantDetailOut, status_code=202)
def request_offboarding(
    *,
    tenant_id: uuid.UUID,
    data: OffboardRequestIn,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.offboard"))],
) -> TenantDetailOut:
    """Two-person rule step 1 (SEC-029)."""
    return tenants.request_offboarding(_actor(ctx), tenant_id, data.reason)


@router.post("/tenants/{tenant_id}/offboarding:approve", response_model=TenantDetailOut)
def approve_offboarding(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.offboard"))],
    data: OffboardApproveIn | None = None,
) -> TenantDetailOut:
    """Two-person rule step 2: a different operator (409 ``same_operator`` otherwise). With
    ``requested_at`` (the request on the approver's screen), a request withdrawn and asked again
    since answers 409 ``request_changed`` (FR-QA5-121)."""
    return tenants.approve_offboarding(
        _actor(ctx), tenant_id, seen_requested_at=None if data is None else data.requested_at
    )


@router.post("/tenants/{tenant_id}/offboarding:withdraw", response_model=TenantDetailOut)
def withdraw_offboarding(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.offboard"))],
) -> TenantDetailOut:
    """Withdraw a pending offboarding request (audit 2026-10-05 A-13). ``409 not_requested``
    when there is none or it was already approved. Requests also expire on their own after
    ``two_person_request_ttl_hours`` (``offboard_request_expires_at``)."""
    return tenants.withdraw_offboarding(_actor(ctx), tenant_id)


@router.get("/tenants/{tenant_id}/offboarding", response_model=OffboardingOut)
def get_offboarding(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.read"))],
) -> OffboardingOut:
    """Offboarding progress (docs/16 §5.5, FR-PLT-005): state, 30-day deadline, counts per
    category before deletion, what verification still finds, keys, certificate. Counts and codes
    only. ``409 not_offboarding`` when offboarding was never approved."""
    del ctx
    return offboarding.get_offboarding(tenant_id)


@router.post("/tenants/{tenant_id}/offboarding:confirm-export", response_model=OffboardingOut)
def confirm_offboarding_export(
    *,
    tenant_id: uuid.UUID,
    data: ConfirmExportIn,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.offboard"))],
) -> OffboardingOut:
    """The export gate: the school confirmed it has its data export (``school_confirmed``) or we
    delivered it (``delivered_by_us``, runbook R8), with a short reference. The deletion job
    starts only after this (``409 export_already_confirmed`` on a second call)."""
    return offboarding.confirm_export(_actor(ctx), tenant_id, data.basis, data.reference)


@router.get("/tenants/{tenant_id}/offboarding/legal-holds", response_model=LegalHoldsOut)
def get_offboarding_legal_holds(
    *,
    tenant_id: uuid.UUID,
    # A count the school's page reads when it opens: no fresh sign-in (FR-LIVE-002). With one, the
    # page sent the operator to sign in again whenever the last sign-in was over 5 minutes old.
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.offboard", step_up=False))],
) -> LegalHoldsOut:
    """How many legal holds the school has in force (FR-PLT-031; ADR-0059): a count only, read
    in the school's own session; never a hold, student or reason. ``blocks_deletion``: the
    deletion job waits until the school lifts them or two operators approve an override.
    ``available`` is false for a dedicated host (its holds live on the host)."""
    del ctx
    return offboarding.legal_holds(tenant_id)


@router.post("/tenants/{tenant_id}/offboarding:hold-override", response_model=OffboardingOut)
def request_offboarding_hold_override(
    *,
    tenant_id: uuid.UUID,
    data: HoldOverrideIn,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.offboard"))],
) -> OffboardingOut:
    """Two-person rule, step 1 (FR-PLT-033): ask to delete the school's data although legal
    holds are in force, with a reason (10-500 characters). Only before the deletion starts.
    409 ``not_offboarding``, ``not_shared``, ``invalid_state``, ``no_legal_holds``,
    ``already_requested``, ``override_already_approved``."""
    return offboarding.request_hold_override(_actor(ctx), tenant_id, data.reason)


@router.post(
    "/tenants/{tenant_id}/offboarding:hold-override:approve", response_model=OffboardingOut
)
def approve_offboarding_hold_override(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.offboard"))],
    data: RequestSeenIn | None = None,
) -> OffboardingOut:
    """Two-person rule, step 2 (FR-PLT-033): a different operator approves the override (409
    ``same_operator``, ``request_expired``, ``requester_not_authorised``,
    ``approver_not_eligible``, ``not_requested``). With ``requested_at`` (the request on the
    approver's screen), a request withdrawn and asked again since answers 409
    ``request_changed`` (FR-QA5-168). Audited on the control plane and in the school's own
    audit chain."""
    return offboarding.approve_hold_override(
        _actor(ctx), tenant_id, seen_requested_at=None if data is None else data.requested_at
    )


@router.post(
    "/tenants/{tenant_id}/offboarding:hold-override:withdraw", response_model=OffboardingOut
)
def withdraw_offboarding_hold_override(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.offboard"))],
) -> OffboardingOut:
    """The operator who asked for the override takes it back, expired or not (FR-PLT-142). 409
    ``not_requester`` for anyone else, ``not_requested`` when none is waiting,
    ``override_already_approved``, ``invalid_state`` once the deletion started."""
    return offboarding.withdraw_hold_override(_actor(ctx), tenant_id)


@router.post("/tenants/{tenant_id}/offboarding:confirm-teardown", response_model=OffboardingOut)
def confirm_offboarding_teardown(
    *,
    tenant_id: uuid.UUID,
    data: ConfirmTeardownIn,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.offboard"))],
) -> OffboardingOut:
    """Dedicated tier: the host's KMS key is scheduled for deletion and the host destroyed
    (Terraform, docs/16 §13.4); the certificate follows. ``409 not_dedicated`` for shared."""
    return offboarding.confirm_teardown(
        _actor(ctx), tenant_id, data.kms_deletion_reference, data.host_teardown_reference
    )


@router.get(
    "/tenants/{tenant_id}/deletion-certificate/download-url",
    response_model=CertificateDownloadOut,
)
def deletion_certificate_download_url(
    *,
    tenant_id: uuid.UUID,
    response: Response,
    ctx: Annotated[Ctx, Depends(require_platform("platform.tenants.read"))],
) -> CertificateDownloadOut:
    """A presigned GET (at most 5 minutes, attachment) for the certificate of deletion (English;
    Telugu too only while Telugu is shown, ADR-0036). ``409 certificate_pending`` until it is
    issued. Audited as ``tenant.deletion_certificate_downloaded``."""
    response.headers["Cache-Control"] = "no-store"
    return offboarding.download_url(_actor(ctx), tenant_id)


# Every school's usage in one unpaged list: at most this many days (audit 2026-11-08 AZ-03).
ALL_SCHOOLS_MAX_DAYS = 31


def _range(
    start: dt.date | None, end: dt.date | None, *, all_schools: bool = False
) -> tuple[dt.date, dt.date]:
    """The inclusive usage range: one school up to 401 days (default the last 90), every
    school up to :data:`ALL_SCHOOLS_MAX_DAYS` (default the last 31; longer: 422
    ``range_too_long`` on ``from``, AZ-03)."""
    end = end or today_ist()
    default_days = ALL_SCHOOLS_MAX_DAYS if all_schools else 90
    start = start or end - dt.timedelta(days=default_days - 1)
    if start > end or (end - start).days > 400:
        raise BadRequest("Choose a range of at most 400 days.", code="bad_range")
    if all_schools and (end - start).days + 1 > ALL_SCHOOLS_MAX_DAYS:
        raise ValidationFailed(
            [
                {
                    "field": "from",
                    "code": "range_too_long",
                    "message_key": "errors.range_too_long",
                }
            ],
            detail=f"Choose at most {ALL_SCHOOLS_MAX_DAYS} days, or pick one school.",
        )
    return start, end


@router.get("/tenants/{tenant_id}/usage", response_model=list[UsageDailyOut])
def tenant_usage(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.usage.read"))],
    start: Annotated[dt.date | None, Query(alias="from")] = None,
    end: Annotated[dt.date | None, Query(alias="to")] = None,
) -> list[UsageDailyOut]:
    return usage.usage_for(tenant_id, *_range(start, end))


@router.get("/tenants/{tenant_id}/ai-answers", response_model=TenantAiAnswersOut)
def tenant_ai_answers(
    *,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.usage.read"))],
) -> TenantAiAnswersOut:
    """This calendar month's billable AI answers against the school's bundle: included answers,
    answers so far (whole IST days collected), extra answers and their ex-GST overage at the
    bundle's price per extra answer, billed on the next invoice (ADR-0038 §3). The same numbers
    the school sees on its Plan and billing page. ``bundle`` is ``null`` without a bundle;
    404 for an unknown school. Counts and catalogue prices only."""
    return billing.tenant_ai_answers(tenant_id)


@router.get("/usage/ai-quota-alerts", response_model=list[AiQuotaAlertOut])
def ai_quota_alerts(
    *,
    ctx: Annotated[Ctx, Depends(require_platform("platform.usage.read"))],
    month: dt.date | None = None,
) -> list[AiQuotaAlertOut]:
    """Schools that used 80 % or 100 % of their AI answer bundle's included answers in a
    calendar month (default: this month, IST), one row per school with its highest alert
    (ADR-0038 follow-up, docs/16 §19 Q16). Recorded once per school, month and threshold by the
    usage collector. Alert only: nothing is switched off. Counts only."""
    return usage.ai_quota_alerts(month)


@router.get("/usage/limit-alerts", response_model=list[PlanLimitAlertOut])
def plan_limit_alerts(
    *,
    ctx: Annotated[Ctx, Depends(require_platform("platform.usage.read"))],
    period: usage.PlanLimitPeriod = "current",
) -> list[PlanLimitAlertOut]:
    """Plan-limit crossings (80 % / 100 % of a plan limit) in each school's current billing
    period (``period=previous``: the one before), newest first: school, metric, threshold, the
    value counted, the limit and when it was recorded (docs/16 §5.10, D57; FR-PLT-021).
    Recorded once per school, metric, threshold and period by the usage collector. Limits never
    block school work. Counts only; reading is not audited."""
    return usage.plan_limit_alerts(period)


@router.get("/usage", response_model=list[UsageDailyOut])
def all_usage(
    *,
    ctx: Annotated[Ctx, Depends(require_platform("platform.usage.read"))],
    start: Annotated[dt.date | None, Query(alias="from")] = None,
    end: Annotated[dt.date | None, Query(alias="to")] = None,
    tenant_id: uuid.UUID | None = None,
) -> list[UsageDailyOut]:
    """Daily usage per school, oldest first. One school (``tenant_id``): up to 401 days
    (default the last 90). Every school: up to 31 days (default the last 31; longer: 422
    ``range_too_long``, audit 2026-11-08 AZ-03), because the list is not paged."""
    return usage.usage_for(tenant_id, *_range(start, end, all_schools=tenant_id is None))


# --- billing accounts -------------------------------------------------------------------------


@router.get("/tenants/{tenant_id}/billing-account", response_model=BillingAccountOut)
def get_billing_account(
    *,
    tenant_id: uuid.UUID,
    response: Response,
    ctx: Annotated[
        Ctx,
        Depends(
            require_platform("platform.subscriptions.read", any_of=("platform.invoices.read",))
        ),
    ],
) -> BillingAccountOut:
    out = billing.get_billing_account(tenant_id)
    _etag(response, out.version)
    return out


@router.put("/tenants/{tenant_id}/billing-account", response_model=BillingAccountOut)
def put_billing_account(
    *,
    tenant_id: uuid.UUID,
    data: BillingAccountIn,
    response: Response,
    ctx: Annotated[Ctx, Depends(require_platform("platform.subscriptions.manage"))],
    if_match: IfMatch = None,
) -> BillingAccountOut:
    out = billing.put_billing_account(
        _actor(ctx), tenant_id, data, expected_version=_version(if_match)
    )
    _etag(response, out.version)
    return out


# --- plans ------------------------------------------------------------------------------------

# F13 (D99, FR-UX-NAV-001): provisioners pick the school's plan, so they read the catalogue too.
PlanRead = Depends(
    require_platform(
        "platform.subscriptions.read",
        any_of=("platform.plans.manage", "platform.tenants.provision"),
    )
)


@router.get("/plans", response_model=Page[PlanOut])
def list_plans(*, ctx: Annotated[Ctx, PlanRead], status: Filter = None) -> Page[PlanOut]:
    return Page[PlanOut](data=billing.list_plans(status))


@router.get("/plans/{plan_id}", response_model=PlanOut)
def get_plan(*, plan_id: uuid.UUID, response: Response, ctx: Annotated[Ctx, PlanRead]) -> PlanOut:
    out = billing.get_plan(plan_id)
    _etag(response, out.row_version)
    return out


@router.post("/plans", response_model=PlanOut, status_code=201)
def create_plan(
    *,
    request: Request,
    response: Response,
    data: PlanIn,
    ctx: Annotated[Ctx, Depends(require_platform("platform.plans.manage"))],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    def run() -> tuple[uuid.UUID, BaseModel]:
        out = billing.create_plan(_actor(ctx), data)
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=billing.get_plan,
        resource_type="plan",
        location=lambda i: f"/api/v1/platform/plans/{i}",
    )


@router.patch("/plans/{plan_id}", response_model=PlanOut)
def update_plan(
    *,
    plan_id: uuid.UUID,
    data: PlanPatch,
    response: Response,
    ctx: Annotated[Ctx, Depends(require_platform("platform.plans.manage"))],
    if_match: IfMatch = None,
) -> PlanOut:
    """Edit a draft plan. If-Match with the ETag (``row_version``) is required (400
    ``if_match_required``); 412 ``precondition_failed`` when stale; 409 ``plan_published`` once
    published."""
    out = billing.update_plan(_actor(ctx), plan_id, data, expected_version=_version(if_match))
    _etag(response, out.row_version)
    return out


@router.post("/plans/{plan_id}/publish", response_model=PlanOut)
def publish_plan(
    *, plan_id: uuid.UUID, ctx: Annotated[Ctx, Depends(require_platform("platform.plans.manage"))]
) -> PlanOut:
    return billing.set_plan_status(_actor(ctx), plan_id, "published")


@router.post("/plans/{plan_id}/retire", response_model=PlanOut)
def retire_plan(
    *, plan_id: uuid.UUID, ctx: Annotated[Ctx, Depends(require_platform("platform.plans.manage"))]
) -> PlanOut:
    return billing.set_plan_status(_actor(ctx), plan_id, "retired")


@router.get("/ai-bundles", response_model=Page[AiBundleOut])
def list_ai_bundles(
    *,
    ctx: Annotated[Ctx, PlanRead],
    status: Annotated[str | None, Query(pattern=r"^(published|retired)$")] = None,
) -> Page[AiBundleOut]:
    """AI answer bundles: a monthly add-on with an included number of answers and a price per
    extra answer (docs/16 §5.6). Seeded by catalogue migrations; never unlimited."""
    return Page[AiBundleOut](data=billing.list_ai_bundles(status))


# --- subscriptions ----------------------------------------------------------------------------

SubManage = Depends(require_platform("platform.subscriptions.manage"))


@router.get("/subscriptions", response_model=Page[SubscriptionOut])
def list_subscriptions(
    *,
    ctx: Annotated[Ctx, Depends(require_platform("platform.subscriptions.read"))],
    status: Filter = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[SubscriptionOut]:
    items, nxt = billing.list_subscriptions(status, limit, cursor)
    return Page[SubscriptionOut](data=items, next_cursor=nxt)


@router.get("/subscriptions/{sub_id}", response_model=SubscriptionOut)
def get_subscription(
    *,
    sub_id: uuid.UUID,
    response: Response,
    ctx: Annotated[Ctx, Depends(require_platform("platform.subscriptions.read"))],
) -> SubscriptionOut:
    out = billing.get_subscription(sub_id)
    _etag(response, out.version)
    return out


@router.post("/subscriptions/{sub_id}/activate", response_model=SubscriptionOut)
def activate_subscription(*, sub_id: uuid.UUID, ctx: Annotated[Ctx, SubManage]) -> SubscriptionOut:
    return billing.activate_subscription(_actor(ctx), sub_id)


@router.post("/subscriptions/{sub_id}/extend-trial", response_model=SubscriptionOut)
def extend_trial(
    *, sub_id: uuid.UUID, data: ExtendTrialIn, ctx: Annotated[Ctx, SubManage]
) -> SubscriptionOut:
    return billing.extend_trial(_actor(ctx), sub_id, data.trial_ends_at)


@router.post("/subscriptions/{sub_id}/change-plan", response_model=SubscriptionOut)
def change_plan(
    *,
    sub_id: uuid.UUID,
    data: ChangePlanIn,
    response: Response,
    ctx: Annotated[Ctx, SubManage],
    if_match: IfMatch = None,
) -> SubscriptionOut:
    """Takes effect at the next period (no proration in M0); immediately for a trial.
    ``If-Match`` with the subscription's ETag is required (400 ``if_match_required``; 412 when
    stale: FR-PLT-140)."""
    out = billing.change_plan(
        _actor(ctx), sub_id, data.plan_id, expected_version=_version(if_match)
    )
    return _sub_etag(response, out)


@router.post("/subscriptions/{sub_id}/cancel", response_model=SubscriptionOut)
def cancel_subscription(
    *, sub_id: uuid.UUID, data: Reasoned, ctx: Annotated[Ctx, SubManage]
) -> SubscriptionOut:
    """Cancels at period end (a trial is cancelled at once)."""
    return billing.cancel_subscription(_actor(ctx), sub_id, data.reason)


@router.post("/subscriptions/{sub_id}/keep", response_model=SubscriptionOut)
def keep_subscription(*, sub_id: uuid.UUID, ctx: Annotated[Ctx, SubManage]) -> SubscriptionOut:
    """Take back a cancellation at period end before it happens (409 ``invalid_state`` when none
    is pending)."""
    return billing.keep_subscription(_actor(ctx), sub_id)


@router.post("/tenants/{tenant_id}/subscription", response_model=SubscriptionOut, status_code=201)
def start_subscription(
    *,
    tenant_id: uuid.UUID,
    request: Request,
    response: Response,
    data: SubscriptionStartIn,
    ctx: Annotated[Ctx, SubManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    """Start a new subscription for a school that has none any more (its trial was ended or its
    plan cancelled). 409 ``subscription_exists``, ``overdue_invoices``, ``tier_change`` or
    ``invalid_state`` (the school is closing). A billing suspension is lifted."""

    def run() -> tuple[uuid.UUID, BaseModel]:
        out = billing.start_subscription(_actor(ctx), tenant_id, data)
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=billing.get_subscription,
        resource_type="subscription",
        location=lambda i: f"/api/v1/platform/subscriptions/{i}",
    )


def _sub_etag(response: Response, out: SubscriptionOut) -> SubscriptionOut:
    _etag(response, out.version)
    return out


@router.put("/subscriptions/{sub_id}/price-override", response_model=SubscriptionOut)
def set_price_override(
    *,
    sub_id: uuid.UUID,
    data: PriceOverrideIn,
    response: Response,
    ctx: Annotated[Ctx, SubManage],
    if_match: IfMatch = None,
) -> SubscriptionOut:
    """Set a negotiated price. ``If-Match`` (the subscription's ETag) is required (400
    ``if_match_required``; 412 when stale), here and on the other price-override and AI-bundle
    routes."""
    out = billing.set_price_override(
        _actor(ctx),
        sub_id,
        data.price_override_inr,
        data.reason,
        expected_version=_version(if_match),
    )
    return _sub_etag(response, out)


@router.delete("/subscriptions/{sub_id}/price-override", response_model=SubscriptionOut)
def clear_price_override(
    *,
    sub_id: uuid.UUID,
    response: Response,
    ctx: Annotated[Ctx, SubManage],
    if_match: IfMatch = None,
) -> SubscriptionOut:
    out = billing.set_price_override(
        _actor(ctx), sub_id, None, None, expected_version=_version(if_match)
    )
    return _sub_etag(response, out)


@router.put("/subscriptions/{sub_id}/ai-bundle", response_model=SubscriptionOut)
def set_ai_bundle(
    *,
    sub_id: uuid.UUID,
    data: AiBundleIn,
    response: Response,
    ctx: Annotated[Ctx, SubManage],
    if_match: IfMatch = None,
) -> SubscriptionOut:
    """Choose or change the AI answer bundle (monthly plans only; ``409
    ai_bundle_needs_monthly_plan``). It counts from the first full calendar month after today
    (a trial's from the month after activation); answers above the quota are billed on the next
    invoice at the bundle's price per extra answer. ``If-Match`` required (412 when stale)."""
    out = billing.set_ai_bundle(
        _actor(ctx), sub_id, data.ai_bundle_id, expected_version=_version(if_match)
    )
    return _sub_etag(response, out)


@router.delete("/subscriptions/{sub_id}/ai-bundle", response_model=SubscriptionOut)
def remove_ai_bundle(
    *,
    sub_id: uuid.UUID,
    response: Response,
    ctx: Annotated[Ctx, SubManage],
    if_match: IfMatch = None,
) -> SubscriptionOut:
    """Remove the AI answer bundle: no bundle line and no overage from the next invoice."""
    out = billing.set_ai_bundle(_actor(ctx), sub_id, None, expected_version=_version(if_match))
    return _sub_etag(response, out)


@router.post("/subscriptions/{sub_id}/suspend", response_model=SubscriptionOut)
def suspend_subscription(
    *, sub_id: uuid.UUID, data: SuspendSubscriptionIn, ctx: Annotated[Ctx, SubManage]
) -> SubscriptionOut:
    """Never automatic: only past_due after the 15-day grace; exam windows need an owner."""
    return billing.suspend_subscription(
        _actor(ctx),
        sub_id,
        data.reason,
        actor_is_owner="platform_owner" in ctx.roles,
        exam_window_override=data.exam_window_override,
    )


@router.post("/subscriptions/{sub_id}/reactivate", response_model=SubscriptionOut)
def reactivate_subscription(
    *, sub_id: uuid.UUID, ctx: Annotated[Ctx, SubManage]
) -> SubscriptionOut:
    return billing.reactivate_subscription(_actor(ctx), sub_id)


# --- invoices and payments --------------------------------------------------------------------

InvRead = Depends(require_platform("platform.invoices.read"))
InvManage = Depends(require_platform("platform.invoices.manage"))


@router.get("/invoices", response_model=Page[InvoiceOut])
def list_invoices(
    *,
    ctx: Annotated[Ctx, InvRead],
    status: Filter = None,
    financial_year: Annotated[str | None, Query(pattern=r"^[0-9]{4}-[0-9]{2}$")] = None,
    tenant_id: uuid.UUID | None = None,
    group_id: uuid.UUID | None = None,
    overdue: bool = False,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[InvoiceOut]:
    """Invoices, newest first. ``group_id``: a school group's consolidated invoices only;
    ``overdue``: issued and past the due date, whatever became of the school."""
    items, nxt = billing.list_invoices(
        status=status,
        fy=financial_year,
        tenant_id=tenant_id,
        group_id=group_id,
        overdue=overdue,
        limit=limit,
        cursor=cursor,
    )
    return Page[InvoiceOut](data=items, next_cursor=nxt)


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut)
def get_invoice(
    *, invoice_id: uuid.UUID, response: Response, ctx: Annotated[Ctx, InvRead]
) -> InvoiceOut:
    out = billing.get_invoice(invoice_id)
    _etag(response, out.version)
    return out


@router.get("/invoices/{invoice_id}/download-url", response_model=InvoicePdfDownloadOut)
def invoice_download_url(
    *, invoice_id: uuid.UUID, response: Response, ctx: Annotated[Ctx, InvRead]
) -> InvoicePdfDownloadOut:
    """A presigned GET (at most 5 minutes, attachment) for an issued invoice's PDF (docs/16
    §5.8). ``409 invoice_draft`` for a draft, ``409 invoice_pdf_pending`` until the worker has
    rendered it (usually within a minute of issue). Audited as ``invoice.pdf_downloaded``."""
    response.headers["Cache-Control"] = "no-store"
    return invoice_files.download_url(_actor(ctx), invoice_id)


@router.post("/invoices", response_model=InvoiceOut, status_code=201)
def create_invoice(
    *,
    request: Request,
    response: Response,
    data: InvoiceCreate,
    ctx: Annotated[Ctx, InvManage],
    store: Store,
    idempotency_key: IdemKey = None,
    if_match: IfMatch = None,
) -> Any:
    """A manual draft for a period of the subscription. ``If-Match`` with the **subscription's**
    ETag is required (400 ``if_match_required``; 412 when stale): the draft is priced from its
    plan, negotiated price and AI bundle (FR-PLT-140)."""
    seen = _version(if_match)

    def run() -> tuple[uuid.UUID, BaseModel]:
        out = billing.create_manual_draft(
            _actor(ctx), data.subscription_id, data.period_start, expected_version=seen
        )
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=billing.get_invoice,
        resource_type="invoice",
        location=lambda i: f"/api/v1/platform/invoices/{i}",
    )


@router.patch("/invoices/{invoice_id}", response_model=InvoiceOut)
def update_invoice(
    *,
    invoice_id: uuid.UUID,
    data: InvoicePatch,
    response: Response,
    ctx: Annotated[Ctx, InvManage],
    if_match: IfMatch = None,
) -> InvoiceOut:
    """Edit a draft. ``If-Match`` with the invoice's ETag is required (400
    ``if_match_required``; 412 when stale)."""
    out = billing.update_draft(
        _actor(ctx),
        invoice_id,
        lines=data.lines,
        notes=data.notes,
        notes_set="notes" in data.model_fields_set,
        expected_version=_version(if_match),
    )
    _etag(response, out.version)
    return out


@router.delete("/invoices/{invoice_id}", status_code=204)
def discard_invoice(
    *, invoice_id: uuid.UUID, ctx: Annotated[Ctx, InvManage], if_match: IfMatch = None
) -> Response:
    """Discard a draft. ``If-Match`` with the invoice's ETag is required (400
    ``if_match_required``; 412 when the draft changed since: FR-PLT-140)."""
    billing.discard_draft(_actor(ctx), invoice_id, expected_version=_version(if_match))
    return Response(status_code=204)


@router.post("/invoices/{invoice_id}/issue", response_model=InvoiceOut)
def issue_invoice(
    *,
    invoice_id: uuid.UUID,
    response: Response,
    ctx: Annotated[Ctx, InvManage],
    if_match: IfMatch = None,
) -> InvoiceOut:
    """Assigns the next gapless number of the financial year (e.g. SOS/26-27/000123).
    ``If-Match`` with the invoice's ETag is required (400 ``if_match_required``; 412 when the
    draft changed since, and no number is used: FR-PLT-140)."""
    out = billing.issue_invoice(_actor(ctx), invoice_id, expected_version=_version(if_match))
    _etag(response, out.version)
    return out


@router.post("/invoices/{invoice_id}/void", response_model=InvoiceOut)
def void_invoice(
    *, invoice_id: uuid.UUID, data: Reasoned, ctx: Annotated[Ctx, InvManage]
) -> InvoiceOut:
    return billing.void_invoice(_actor(ctx), invoice_id, data.reason)


@router.get("/invoices/{invoice_id}/payments", response_model=list[PaymentOut])
def list_invoice_payments(
    *, invoice_id: uuid.UUID, ctx: Annotated[Ctx, InvRead]
) -> list[PaymentOut]:
    """The invoice's payments, newest received first, reversed ones included with who reversed
    them, when and why (docs/16 §5.9). 404 for an unknown invoice."""
    return billing.list_payments(invoice_id)


@router.post("/invoices/{invoice_id}/payments", response_model=PaymentOut, status_code=201)
def record_payment(
    *,
    invoice_id: uuid.UUID,
    request: Request,
    response: Response,
    data: PaymentIn,
    ctx: Annotated[Ctx, InvManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    def run() -> tuple[uuid.UUID, BaseModel]:
        out = billing.record_payment(_actor(ctx), invoice_id, data)
        return out.id, out

    def replay(pid: uuid.UUID) -> BaseModel:
        return billing.get_payment(pid)

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=replay,
        resource_type="payment",
        location=lambda _p: f"/api/v1/platform/invoices/{invoice_id}",
    )


@router.post("/payments/{payment_id}/reverse", response_model=PaymentOut)
def reverse_payment(
    *, payment_id: uuid.UUID, data: Reasoned, ctx: Annotated[Ctx, InvManage]
) -> PaymentOut:
    """Reverse a ``recorded`` payment with a reason (10-500 characters); it is kept, never
    deleted. ``409 invalid_state`` if it is already reversed. The invoice is re-settled, so a
    ``paid`` invoice goes back to ``issued``; read the invoice again for its new status."""
    return billing.reverse_payment(_actor(ctx), payment_id, data.reason)


# --- FA-13 online payment links of SchoolOS invoices (FR-PAY-017..024) ---------------------------


@router.get("/invoices/{invoice_id}/payment-links", response_model=InvoicePaymentLinksOut)
def list_invoice_payment_links(
    *, invoice_id: uuid.UUID, ctx: Annotated[Ctx, InvRead]
) -> InvoicePaymentLinksOut:
    """The invoice's Razorpay payment links, newest first, and whether online payment is set up
    (``enabled``). 404 for an unknown invoice."""
    return payment_links.list_links(invoice_id)


@router.post(
    "/invoices/{invoice_id}/payment-links", response_model=InvoicePaymentLinkOut, status_code=201
)
def create_invoice_payment_link(
    *,
    invoice_id: uuid.UUID,
    request: Request,
    response: Response,
    ctx: Annotated[Ctx, InvManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    """A Razorpay payment link for the balance due of an issued invoice (SchoolOS is the
    merchant). 409 ``online_payments_off``, ``invalid_state``, ``link_exists`` or
    ``invoice_changed``; 502 ``payment_link_failed``; 503 when Razorpay does not answer. Audited
    as ``payment_link.created``."""

    def run() -> tuple[uuid.UUID, BaseModel]:
        out = payment_links.create_link(_actor(ctx), invoice_id)
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=None,
        run=run,
        replay=payment_links.get_link,
        resource_type="invoice_payment_link",
        location=lambda _l: f"/api/v1/platform/invoices/{invoice_id}",
    )


@router.post("/payment-links/{link_id}/cancel", response_model=InvoicePaymentLinkOut)
def cancel_invoice_payment_link(
    *, link_id: uuid.UUID, ctx: Annotated[Ctx, InvManage]
) -> InvoicePaymentLinkOut:
    """Cancel an active link at Razorpay and here. 409 ``invalid_state`` when it is not active,
    ``link_paid`` when Razorpay reports it paid (the payment is then applied). Audited as
    ``payment_link.cancelled``."""
    return payment_links.cancel_link(_actor(ctx), link_id)


@router.post("/payment-links/{link_id}/check", response_model=InvoicePaymentLinkOut)
def check_invoice_payment_link(
    *, link_id: uuid.UUID, ctx: Annotated[Ctx, InvManage]
) -> InvoicePaymentLinkOut:
    """Ask Razorpay about an active link now and apply a captured payment the webhook missed
    (same checks as the webhook; audited as ``payment.online_received``)."""
    return payment_links.check_link(_actor(ctx), link_id)


# --- FR-PLT-019 payment reminder e-mails (FR-PLT-061..068; D94) --------------------------------


@router.get("/invoices/{invoice_id}/reminders", response_model=InvoiceRemindersOut)
def get_invoice_reminders(
    *, invoice_id: uuid.UUID, ctx: Annotated[Ctx, InvRead]
) -> InvoiceRemindersOut:
    """The invoice's payment reminder steps (at issue, before, on and after the due date) with
    what was e-mailed to the billing contact and when, whether e-mail is set up (``enabled``)
    and whether its reminders are paused. 404 for an unknown invoice. Not audited (a read)."""
    return billing_emails.reminder_history(invoice_id)


@router.post("/invoices/{invoice_id}/reminders/pause", response_model=InvoiceRemindersOut)
def pause_invoice_reminders(
    *, invoice_id: uuid.UUID, data: Reasoned, ctx: Annotated[Ctx, InvManage]
) -> InvoiceRemindersOut:
    """Stop the reminder e-mails of one issued invoice, with a reason (10-500 characters).
    409 ``invalid_state`` (draft, paid or void) or ``already_paused``. Audited as
    ``invoice.reminders_paused``."""
    return billing_emails.pause_reminders(_actor(ctx), invoice_id, data.reason)


@router.post("/invoices/{invoice_id}/reminders/resume", response_model=InvoiceRemindersOut)
def resume_invoice_reminders(
    *, invoice_id: uuid.UUID, ctx: Annotated[Ctx, InvManage]
) -> InvoiceRemindersOut:
    """Start the reminder e-mails again. Steps whose day passed while paused are not sent late
    (beyond the catch-up window). 409 ``not_paused``. Audited as ``invoice.reminders_resumed``."""
    return billing_emails.resume_reminders(_actor(ctx), invoice_id)


@router.post("/invoice-runs", response_model=JobOut, status_code=202)
def invoice_run(
    *, data: InvoiceRunIn, response: Response, ctx: Annotated[Ctx, InvManage]
) -> JobOut:
    """Generate drafts for a month now (idempotent per month; the beat job does the same)."""
    job = billing.generate_invoices(data.month, _actor(ctx))
    response.headers["Location"] = f"/api/v1/platform/jobs/{job.id}"
    return job


# --- feature flags ----------------------------------------------------------------------------

FlagManage = Depends(require_platform("platform.flags.manage"))


@router.get("/flags", response_model=Page[FlagOut])
def list_flags(
    *,
    ctx: Annotated[Ctx, Depends(require_platform("platform.flags.read"))],
) -> Page[FlagOut]:
    return Page[FlagOut](data=flags.list_flags())


@router.put("/flags/{key}", response_model=FlagOut)
def put_flag(
    *,
    key: FlagKey,
    data: FlagIn,
    response: Response,
    ctx: Annotated[Ctx, FlagManage],
    if_match: IfMatch = None,
) -> FlagOut:
    """Create or replace the global flag. ``If-Match`` (the flag's ETag) is required once the
    flag exists (400 ``if_match_required``; 412 when stale, or when sent for a flag that does
    not exist yet); a new flag is created without it."""
    out = flags.set_global(_actor(ctx), key, data, expected_version=_optional_version(if_match))
    _etag(response, out.version)
    return out


@router.put("/flags/{key}/tenants/{tenant_id}", response_model=FlagOut)
def put_flag_override(
    *,
    key: FlagKey,
    tenant_id: uuid.UUID,
    data: FlagOverrideIn,
    response: Response,
    ctx: Annotated[Ctx, FlagManage],
    if_match: IfMatch = None,
) -> FlagOut:
    """Set one school's override. ``If-Match`` as for the global flag."""
    out = flags.set_override(
        _actor(ctx), key, tenant_id, data.enabled, expected_version=_optional_version(if_match)
    )
    _etag(response, out.version)
    return out


@router.delete("/flags/{key}/tenants/{tenant_id}", status_code=204)
def delete_flag_override(
    *,
    key: FlagKey,
    tenant_id: uuid.UUID,
    ctx: Annotated[Ctx, FlagManage],
    if_match: IfMatch = None,
) -> Response:
    """Remove one school's override. ``If-Match`` with the override's ETag is required (400
    ``if_match_required``; 412 when stale: FR-PLT-140)."""
    flags.remove_override(_actor(ctx), key, tenant_id, expected_version=_version(if_match))
    return Response(status_code=204)


# --- fleet ------------------------------------------------------------------------------------

FleetRead = Depends(require_platform("platform.fleet.read"))
FleetManage = Depends(require_platform("platform.fleet.manage"))


@router.get("/deployments", response_model=Page[DeploymentOut])
def list_deployments(
    *,
    ctx: Annotated[Ctx, FleetRead],
    status: Filter = None,
    tenant_id: uuid.UUID | None = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[DeploymentOut]:
    """Deployments, newest first, cursor-paged (R-14); ``tenant_id`` for one school's."""
    items, nxt = fleet.list_deployments(status, tenant_id=tenant_id, limit=limit, cursor=cursor)
    return Page[DeploymentOut](data=items, next_cursor=nxt)


@router.get("/deployments/{deployment_id}", response_model=DeploymentOut)
def get_deployment(
    *, deployment_id: uuid.UUID, response: Response, ctx: Annotated[Ctx, FleetRead]
) -> DeploymentOut:
    out = fleet.get_deployment(deployment_id)
    _etag(response, out.version)
    return out


@router.patch("/deployments/{deployment_id}", response_model=DeploymentOut)
def update_deployment(
    *,
    deployment_id: uuid.UUID,
    data: DeploymentPatch,
    response: Response,
    ctx: Annotated[Ctx, FleetManage],
    if_match: IfMatch = None,
) -> DeploymentOut:
    """``If-Match`` with the deployment's ETag is required (400 ``if_match_required``). 409
    ``deployment_decommissioned`` for a decommissioned deployment; 409 ``shared_tier`` when a
    shared-tier one is given a domain, hostname or host (FR-PLT-141)."""
    out = fleet.update_deployment(
        _actor(ctx), deployment_id, data, expected_version=_version(if_match)
    )
    _etag(response, out.version)
    return out


@router.post("/deployments/{deployment_id}/heartbeat-key:rotate", response_model=HeartbeatKeyOut)
def rotate_heartbeat_key(
    *, deployment_id: uuid.UUID, ctx: Annotated[Ctx, FleetManage], wrapper: Wrapper
) -> HeartbeatKeyOut:
    """Returns the new key ONCE for the runbook (SSM Parameter Store). The old key stays valid
    for the overlap (billing.yaml ``fleet.key_rotation_overlap_days``); 409 ``rotation_pending``
    while an earlier rotation is inside it (audit 2026-10-06 R-15)."""
    return fleet.rotate_key(_actor(ctx), deployment_id, wrapper=wrapper)


@router.post("/deployments/{deployment_id}/decommission", response_model=DeploymentOut)
def decommission_deployment(
    *, deployment_id: uuid.UUID, ctx: Annotated[Ctx, FleetManage]
) -> DeploymentOut:
    return fleet.decommission(_actor(ctx), deployment_id)


@router.get("/fleet/versions", response_model=list[FleetVersionOut])
def fleet_versions(*, ctx: Annotated[Ctx, FleetRead]) -> list[FleetVersionOut]:
    return fleet.versions()


# --- announcements ----------------------------------------------------------------------------

AnnManage = Depends(require_platform("platform.announcements.manage"))


@router.get("/announcements", response_model=Page[AnnouncementOut])
def list_announcements(
    *,
    ctx: Annotated[Ctx, Depends(require_platform(ANY_OPERATOR))],
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[AnnouncementOut]:
    """Announcements, newest first, cursor-paged (R-14)."""
    items, nxt = announcements.list_announcements(limit=limit, cursor=cursor)
    return Page[AnnouncementOut](data=items, next_cursor=nxt)


@router.post("/announcements", response_model=AnnouncementOut, status_code=201)
def create_announcement(
    *,
    request: Request,
    response: Response,
    data: AnnouncementIn,
    ctx: Annotated[Ctx, AnnManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    def run() -> tuple[uuid.UUID, BaseModel]:
        out = announcements.create(_actor(ctx), data)
        return out.id, out

    def replay(aid: uuid.UUID) -> BaseModel:
        return announcements.get(aid)

    result = _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=replay,
        resource_type="announcement",
        location=lambda i: f"/api/v1/platform/announcements/{i}",
    )
    announcements.publish()
    return result


@router.patch("/announcements/{announcement_id}", response_model=AnnouncementOut)
def update_announcement(
    *,
    announcement_id: uuid.UUID,
    data: AnnouncementIn,
    response: Response,
    ctx: Annotated[Ctx, AnnManage],
    if_match: IfMatch = None,
) -> AnnouncementOut:
    """``If-Match`` with the announcement's ETag (its ``version``) is required (400
    ``if_match_required``)."""
    out = announcements.update(
        _actor(ctx), announcement_id, data, expected_version=_version(if_match)
    )
    announcements.publish()
    _etag(response, out.version)
    return out


@router.post("/announcements/{announcement_id}/approve", response_model=AnnouncementOut)
def approve_announcement(
    *,
    announcement_id: uuid.UUID,
    response: Response,
    ctx: Annotated[Ctx, AnnManage],
    if_match: IfMatch = None,
) -> AnnouncementOut:
    """A second operator approves a critical announcement (two-person; audit 2026-10-05).
    ``409 same_operator``, ``request_expired``, ``requester_not_authorised``,
    ``approver_not_eligible`` or ``invalid_state``. To withdraw it, cancel it. ``If-Match``
    with the ETag of the announcement as shown to the approver is required (400
    ``if_match_required``): when it changed since, 412 and nothing is approved (audit
    2026-11-09 YI-02). Answers the new ``ETag``."""
    out = announcements.approve(_actor(ctx), announcement_id, expected_version=_version(if_match))
    announcements.publish()
    _etag(response, out.version)
    return out


@router.post("/announcements/{announcement_id}/cancel", response_model=AnnouncementOut)
def cancel_announcement(
    *, announcement_id: uuid.UUID, ctx: Annotated[Ctx, AnnManage]
) -> AnnouncementOut:
    out = announcements.cancel(_actor(ctx), announcement_id)
    announcements.publish()
    return out


# --- support ----------------------------------------------------------------------------------

SupRead = Depends(require_platform("platform.support.read"))
SupManage = Depends(require_platform("platform.support.manage"))


@router.get("/support/tickets", response_model=Page[TicketOut])
def list_tickets(
    *,
    ctx: Annotated[Ctx, SupRead],
    status: Filter = None,
    priority: Filter = None,
    tenant_id: uuid.UUID | None = None,
    assigned_to: uuid.UUID | None = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[TicketOut]:
    items, nxt = support.list_tickets(
        status=status,
        priority=priority,
        tenant_id=tenant_id,
        assigned_to=assigned_to,
        limit=limit,
        cursor=cursor,
    )
    return Page[TicketOut](data=items, next_cursor=nxt)


@router.get("/support/tickets/{ticket_id}", response_model=TicketOut)
def get_ticket(
    *, ticket_id: uuid.UUID, response: Response, ctx: Annotated[Ctx, SupRead]
) -> TicketOut:
    out = support.get_ticket(ticket_id)
    _etag(response, out.version)
    return out


@router.post("/support/tickets", response_model=TicketOut, status_code=201)
def open_ticket(
    *,
    request: Request,
    response: Response,
    data: TicketCreateOperator,
    ctx: Annotated[Ctx, SupManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    def run() -> tuple[uuid.UUID, BaseModel]:
        out = support.open_ticket_by_operator(_actor(ctx), data)
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=support.get_ticket,
        resource_type="support_ticket",
        location=lambda i: f"/api/v1/platform/support/tickets/{i}",
    )


@router.post("/support/tickets/{ticket_id}/messages", response_model=TicketOut, status_code=201)
def add_ticket_message(
    *,
    request: Request,
    response: Response,
    ticket_id: uuid.UUID,
    data: TicketMessageIn,
    ctx: Annotated[Ctx, SupManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    """Reply on a ticket. An ``Idempotency-Key`` is optional; a retry with the same key does not
    post the message twice."""

    def run() -> tuple[uuid.UUID, BaseModel]:
        out = support.add_operator_message(
            _actor(ctx), ticket_id, data.body, internal_note=data.internal_note
        )
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=support.get_ticket,
        resource_type="support_ticket",
        location=lambda i: f"/api/v1/platform/support/tickets/{i}",
        required=False,
    )


@router.patch("/support/tickets/{ticket_id}", response_model=TicketOut)
def update_ticket(
    *,
    ticket_id: uuid.UUID,
    data: TicketPatch,
    response: Response,
    ctx: Annotated[Ctx, SupManage],
    if_match: IfMatch = None,
) -> TicketOut:
    """``If-Match`` with the ticket's ETag is required (400 ``if_match_required``)."""
    out = support.update_ticket(_actor(ctx), ticket_id, data, expected_version=_version(if_match))
    _etag(response, out.version)
    return out


# --- break-glass ------------------------------------------------------------------------------


@router.get("/break-glass-requests", response_model=Page[BreakGlassOut])
def list_breakglass(
    *,
    ctx: Annotated[Ctx, Depends(require_platform(ANY_OPERATOR))],
    tenant_id: uuid.UUID | None = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[BreakGlassOut]:
    """Break-glass requests, newest first, cursor-paged (R-14)."""
    items, nxt = breakglass.list_requests(
        tenant_id, limit=limit, cursor=cursor, viewer=ctx.operator_id
    )
    return Page[BreakGlassOut](data=items, next_cursor=nxt)


@router.post("/break-glass-requests", response_model=BreakGlassOut, status_code=201)
def create_breakglass(
    *,
    request: Request,
    response: Response,
    data: BreakGlassIn,
    ctx: Annotated[Ctx, Depends(require_platform("platform.breakglass.request"))],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    """Request break-glass access. An ``Idempotency-Key`` is optional; a retry with the same key
    answers with the same request instead of opening a second one."""

    def run() -> tuple[uuid.UUID, BaseModel]:
        out = breakglass.create_request(_actor(ctx), data)
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=breakglass.get_request,
        resource_type="breakglass_request",
        location=lambda i: f"/api/v1/platform/break-glass-requests/{i}",
        required=False,
    )


@router.post("/break-glass-requests/{request_id}/emergency-confirm", response_model=BreakGlassOut)
def confirm_breakglass(
    *,
    request_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.breakglass.emergency"))],
) -> BreakGlassOut:
    """Two different operators must confirm emergency access (SEC-029), within
    ``two_person_request_ttl_hours`` of the request (``confirm_by``; audit 2026-10-05 A-13).
    ``409 same_operator``, ``request_expired``, ``requester_not_authorised``,
    ``approver_not_eligible`` or ``invalid_state``."""
    return breakglass.emergency_confirm(_actor(ctx), request_id)


@router.post("/break-glass-requests/{request_id}/withdraw", response_model=BreakGlassOut)
def withdraw_breakglass(
    *,
    request_id: uuid.UUID,
    ctx: Annotated[Ctx, Depends(require_platform("platform.breakglass.request"))],
) -> BreakGlassOut:
    """Withdraw a request that is still waiting (audit 2026-10-05 A-13). It ends as
    ``revoked``; ``409 invalid_state`` once approved, denied or ended. Only the operator who
    made the request may withdraw it; ``404`` for anyone else."""
    return breakglass.withdraw(_actor(ctx), request_id)


@router.post("/break-glass-requests/{request_id}/handover", response_model=HandoverOut)
def hand_over_breakglass(
    *,
    request_id: uuid.UUID,
    data: HandoverIn,
    response: Response,
    ctx: Annotated[Ctx, Depends(require_platform("platform.breakglass.request", step_up=True))],
) -> HandoverOut:
    """Open the school of an active request (ADR-0080 decision 11; FR-ACC-086): a signed hand-over
    to the school's own host, for this browser, 60 seconds, once. Always needs a sign-in within 5
    minutes (428). Only the operator who asked (404 otherwise); ``409 breakglass_grant_inactive``,
    ``support_handover_off``, ``no_host_address``."""
    response.headers["Cache-Control"] = "no-store"
    return breakglass.hand_over(_actor(ctx), request_id, data, ctx.subject)


# --- incidents (R3-1B; ADR-0050; FR-DPDP-030, FR-DPDP-031) -------------------------------------

IncidentsRead = Depends(require_platform("platform.incidents.read"))
IncidentsManage = Depends(require_platform("platform.incidents.manage"))


@router.get("/incidents", response_model=Page[incidents.IncidentOut])
def list_incidents(
    *,
    ctx: Annotated[Ctx, IncidentsRead],
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[incidents.IncidentOut]:
    """SchoolOS incident records, newest first, with the CERT-In clock (T0 + 6 h) and how many
    affected schools were notified."""
    items, nxt = incidents.list_incidents(limit=limit, cursor=cursor)
    return Page[incidents.IncidentOut](data=items, next_cursor=nxt)


@router.get("/incidents/clocks", response_model=list[IncidentClockOut])
def list_incident_clocks(*, ctx: Annotated[Ctx, IncidentsRead]) -> list[IncidentClockOut]:
    """Open incident clocks due soon (``incident_alerts.due_soon_minutes``) or overdue, most
    urgent first: the CERT-In clock (T0 + 6 h) and each school-notice clock (confirmation +
    24 h), with the school's tenant code. The same rules as the beat alerts (D49 part 2)."""
    return incident_alerts.open_clocks()


@router.post("/incidents", response_model=incidents.IncidentDetailOut, status_code=201)
def create_incident(
    *,
    request: Request,
    response: Response,
    data: incidents.IncidentIn,
    ctx: Annotated[Ctx, IncidentsManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    """Open an incident record (step-up). The summary holds categories and counts only: a run of
    6 or more digits or an e-mail address is refused (422). ``Idempotency-Key`` optional."""

    def run() -> tuple[uuid.UUID, BaseModel]:
        out = incidents.create_incident(_actor(ctx), data)
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=incidents.get_incident,
        resource_type="incident",
        location=lambda i: f"/api/v1/platform/incidents/{i}",
        required=False,
    )


@router.get("/incidents/{incident_id}", response_model=incidents.IncidentDetailOut)
def get_incident(
    *, incident_id: uuid.UUID, response: Response, ctx: Annotated[Ctx, IncidentsRead]
) -> incidents.IncidentDetailOut:
    """One incident with its affected schools and their school-notice clocks (confirmation +
    24 h). ``ETag`` for ``If-Match`` on PATCH."""
    out = incidents.get_incident(incident_id)
    _etag(response, out.version)
    return out


@router.patch("/incidents/{incident_id}", response_model=incidents.IncidentDetailOut)
def update_incident(
    *,
    incident_id: uuid.UUID,
    data: incidents.IncidentPatch,
    response: Response,
    ctx: Annotated[Ctx, IncidentsManage],
    if_match: IfMatch = None,
) -> incidents.IncidentDetailOut:
    """Status, severity, summary, CERT-In report time, lead operator, and schools told by phone
    or e-mail (dedicated hosts). ``If-Match`` required (400 ``if_match_required``, 412 stale)."""
    out = incidents.update_incident(
        _actor(ctx), incident_id, data, expected_version=_version(if_match)
    )
    _etag(response, out.version)
    return out


@router.post("/incidents/{incident_id}/schools", response_model=incidents.IncidentDetailOut)
def add_incident_school(
    *,
    incident_id: uuid.UUID,
    data: incidents.IncidentSchoolIn,
    ctx: Annotated[Ctx, IncidentsManage],
) -> incidents.IncidentDetailOut:
    """Mark a school as affected: category codes, approximate number of people, window. Clears
    a first confirmation; ``409 incident_confirmed`` after the second."""
    return incidents.add_school(_actor(ctx), incident_id, data)


@router.post("/incidents/{incident_id}/confirm", response_model=incidents.IncidentDetailOut)
def confirm_incident(
    *,
    incident_id: uuid.UUID,
    ctx: Annotated[Ctx, IncidentsManage],
    if_match: IfMatch = None,
) -> incidents.IncidentDetailOut:
    """Two different operators confirm the affected schools (SEC-029) before any school is
    notified. ``409 same_operator``, ``no_schools``, ``incident_confirmed``,
    ``requester_not_authorised`` or ``approver_not_eligible``. A first confirmation past its
    lifetime (``confirm_by``) no longer counts: the next one is a new first confirmation
    (FR-PLT-142). With ``If-Match`` (the incident read), a school added since answers 412
    (FR-QA5-123)."""
    return incidents.confirm(_actor(ctx), incident_id, expected_version=_optional_version(if_match))


@router.post(
    "/incidents/{incident_id}/confirm:withdraw", response_model=incidents.IncidentDetailOut
)
def withdraw_incident_confirmation(
    *, incident_id: uuid.UUID, ctx: Annotated[Ctx, IncidentsManage]
) -> incidents.IncidentDetailOut:
    """The operator who gave the first confirmation takes it back, expired or not (FR-PLT-142).
    ``409 not_requester`` for anyone else, ``no_confirmation`` when none is waiting,
    ``incident_confirmed`` after the second, ``incident_closed``."""
    return incidents.withdraw_confirmation(_actor(ctx), incident_id)


@router.post("/incidents/{incident_id}/reopen", response_model=incidents.IncidentDetailOut)
def request_incident_reopen(
    *,
    incident_id: uuid.UUID,
    data: incidents.IncidentReopenIn,
    ctx: Annotated[Ctx, IncidentsManage],
) -> incidents.IncidentDetailOut:
    """Ask to reopen a closed incident (D48). A closed incident is locked (PATCH answers
    ``409 incident_closed``); it opens again only when a different operator confirms. The reason
    holds categories and counts only (422 otherwise). ``409 incident_not_closed`` or
    ``reopen_requested`` (an expired request is replaced: FR-PLT-142)."""
    return incidents.request_reopen(_actor(ctx), incident_id, data)


@router.post("/incidents/{incident_id}/reopen:confirm", response_model=incidents.IncidentDetailOut)
def confirm_incident_reopen(
    *,
    incident_id: uuid.UUID,
    ctx: Annotated[Ctx, IncidentsManage],
    data: RequestSeenIn | None = None,
) -> incidents.IncidentDetailOut:
    """A second, different operator confirms the reopen (SEC-029); the status goes back to
    ``open``. ``409 no_reopen_request``, ``same_operator``, ``request_expired``,
    ``requester_not_authorised`` or ``approver_not_eligible``. With ``requested_at`` (the
    request on the operator's screen), a request withdrawn and asked again since answers 409
    ``request_changed`` (FR-QA5-168)."""
    return incidents.confirm_reopen(
        _actor(ctx), incident_id, seen_requested_at=None if data is None else data.requested_at
    )


@router.post("/incidents/{incident_id}/reopen:withdraw", response_model=incidents.IncidentDetailOut)
def withdraw_incident_reopen(
    *, incident_id: uuid.UUID, ctx: Annotated[Ctx, IncidentsManage]
) -> incidents.IncidentDetailOut:
    """Withdraw a waiting (or expired) reopen request; the incident stays closed.
    ``409 no_reopen_request``."""
    return incidents.withdraw_reopen(_actor(ctx), incident_id)


@router.post("/incidents/{incident_id}/reopen:told", response_model=incidents.IncidentDetailOut)
def record_incident_reopen_told(
    *,
    incident_id: uuid.UUID,
    data: incidents.IncidentReopenToldIn,
    ctx: Annotated[Ctx, IncidentsManage],
) -> incidents.IncidentDetailOut:
    """Record that a dedicated-host school was told of reopen ``reopen_seq`` (it has no pull;
    D49). ``channel``: ``phone``, ``email`` or ``in_person``; no free-text note (D56; an extra
    ``note`` field answers 422). ``409
    school_pulls`` (shared tier), ``reopen_not_pending`` or ``reopen_changed``."""
    return incidents.record_reopen_told(_actor(ctx), incident_id, data)


@router.get("/incidents/{incident_id}/drill-report", response_model=drills.IncidentDrillReportOut)
def get_incident_drill_report(
    *, incident_id: uuid.UUID, ctx: Annotated[Ctx, IncidentsRead]
) -> drills.IncidentDrillReportOut:
    """The drill report of a drill incident (F11-E): every step with its time, and the minutes
    from T0 (or the second confirmation) to each deadline against the targets of
    ``drills.yaml``, including the CERT-In report at T0 + 6 h. ``409 not_a_drill``."""
    return drills.drill_report(incident_id)


@router.post("/incidents/{incident_id}/drill-steps", response_model=drills.IncidentDrillReportOut)
def record_incident_drill_step(
    *,
    incident_id: uuid.UUID,
    data: drills.DrillStepIn,
    ctx: Annotated[Ctx, IncidentsManage],
) -> drills.IncidentDrillReportOut:
    """Record a hand-kept step of a drill (one of ``manual_steps`` in ``drills.yaml``) with
    when it happened, once. ``409 not_a_drill`` or ``drill_step_recorded``; ``422
    unknown_step``, ``before_t0`` or ``date_in_future``."""
    return drills.record_manual_step(_actor(ctx), incident_id, data)


# --- CERT-In point of contact and restore drills (F11-E; FR-PLT-090..109) ----------------------

DrillsRead = Depends(require_platform("platform.drills.read"))
DrillsManage = Depends(require_platform("platform.drills.manage"))


@router.get("/settings/cert-in-contact", response_model=drills.CertInContactStateOut)
def get_cert_in_contact(
    *, response: Response, ctx: Annotated[Ctx, IncidentsRead]
) -> drills.CertInContactStateOut:
    """SchoolOS's designated CERT-In point of contact (name and role only), or ``null``; the
    ETag is the state's ``version``."""
    out = drills.get_cert_in_contact()
    _etag(response, out.version)
    return out


@router.put("/settings/cert-in-contact", response_model=drills.CertInContactStateOut)
def designate_cert_in_contact(
    *,
    data: drills.CertInContactIn,
    response: Response,
    ctx: Annotated[Ctx, Depends(require_platform("platform.incidents.contact"))],
    if_match: IfMatch = None,
) -> drills.CertInContactStateOut:
    """Designate or replace the CERT-In point of contact (step-up; platform owners). Name and
    role only: a digit or an e-mail address is refused (422). ``If-Match`` with the state's
    ``version`` is required (400 ``if_match_required``; 412 when another owner designated
    someone since the screen was read, FR-QA5-167)."""
    out = drills.designate_cert_in_contact(_actor(ctx), data, expected_version=_version(if_match))
    _etag(response, out.version)
    return out


@router.get("/restore-drills", response_model=Page[drills.RestoreDrillOut])
def list_restore_drills(
    *,
    ctx: Annotated[Ctx, DrillsRead],
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[drills.RestoreDrillOut]:
    """Restore drills, newest first, with the achieved RPO and RTO against their targets."""
    items, nxt = drills.list_restore_drills(limit=limit, cursor=cursor)
    return Page[drills.RestoreDrillOut](data=items, next_cursor=nxt)


@router.post("/restore-drills", response_model=drills.RestoreDrillOut, status_code=201)
def record_restore_drill(
    *,
    request: Request,
    response: Response,
    data: drills.RestoreDrillIn,
    ctx: Annotated[Ctx, DrillsManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    """Record a restore drill (step-up; append-only): environment, backup point, simulated
    failure, restore start and finish, every checklist check and the result. SchoolOS computes
    the RPO (failure - backup point) and RTO (finish - failure) against the targets.
    ``Idempotency-Key`` required."""

    def run() -> tuple[uuid.UUID, BaseModel]:
        out = drills.record_restore_drill(_actor(ctx), data)
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=drills.get_restore_drill,
        resource_type="restore_drill",
        location=lambda i: f"/api/v1/platform/restore-drills/{i}",
    )


@router.get("/restore-drills/{drill_id}", response_model=drills.RestoreDrillOut)
def get_restore_drill(
    *, drill_id: uuid.UUID, ctx: Annotated[Ctx, DrillsRead]
) -> drills.RestoreDrillOut:
    """One restore drill with its achieved RPO and RTO."""
    return drills.get_restore_drill(drill_id)


# --- operators --------------------------------------------------------------------------------

OpManage = Depends(require_platform("platform.operators.manage"))


@router.get("/operators", response_model=Page[OperatorOut])
def list_operators(
    *,
    ctx: Annotated[Ctx, Depends(require_platform("platform.operators.manage", step_up=False))],
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[OperatorOut]:
    items, nxt = operators.list_operators(limit, cursor)
    return Page[OperatorOut](data=items, next_cursor=nxt)


@router.post("/operators", response_model=OperatorOut, status_code=201)
def invite_operator(
    *,
    request: Request,
    response: Response,
    data: OperatorInvite,
    ctx: Annotated[Ctx, OpManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    def run() -> tuple[uuid.UUID, BaseModel]:
        out = operators.invite_operator(_actor(ctx), data)
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=operators.get_operator,
        resource_type="operator",
        location=lambda i: f"/api/v1/platform/operators/{i}",
    )


@router.put("/operators/{operator_id}/roles", response_model=OperatorOut)
def set_operator_roles(
    *,
    operator_id: uuid.UUID,
    data: OperatorRolesIn,
    response: Response,
    ctx: Annotated[Ctx, OpManage],
    if_match: IfMatch = None,
) -> OperatorOut:
    """Replace a colleague's roles. ``If-Match`` with the operator's ``version`` is required (400
    ``if_match_required``; 412 when another operator changed them first, FR-QA5-120)."""
    out = operators.set_roles(
        _actor(ctx), operator_id, data.roles, expected_version=_version(if_match)
    )
    _etag(response, out.version)
    return out


@router.post("/operators/{operator_id}/deactivate", response_model=OperatorOut)
def deactivate_operator(*, operator_id: uuid.UUID, ctx: Annotated[Ctx, OpManage]) -> OperatorOut:
    return operators.deactivate(_actor(ctx), operator_id)


@router.post("/operators/{operator_id}/send-link", response_model=OperatorLinkOut)
def send_operator_link(*, operator_id: uuid.UUID, ctx: Annotated[Ctx, OpManage]) -> OperatorLinkOut:
    """E-mail a colleague a link to their own address: the set-up link again (72 hours) while they
    are invited, otherwise a link to choose a new password (30 minutes; two-step sign-in still
    follows). ``409 email_disabled``, ``own_account``, ``invalid_state``."""
    return operators.send_link(_actor(ctx), operator_id)


@router.post("/operators/{operator_id}/two-step-reset", response_model=RecoveryOut, status_code=201)
def request_operator_two_step_reset(
    *, operator_id: uuid.UUID, ctx: Annotated[Ctx, OpManage]
) -> RecoveryOut:
    """A colleague lost the phone and the recovery codes (FR-ACC-084). Step 1 of 2: a different
    operator confirms it under ``/platform/recoveries``. ``409 own_account``, ``invalid_state``,
    ``recovery_open``."""
    return recovery.request_operator_reset(_actor(ctx), operator_id)


# --- locked out: two operators help -------------------------------------------------------------

Recover = Depends(require_platform("platform.identity.recover"))
# Either kind of recovery: the service checks the permission of the kind.
EitherRecovery = Depends(
    require_platform("platform.identity.recover", any_of=("platform.operators.manage",))
)
RecoveryRead = Depends(
    require_platform(
        "platform.identity.recover", any_of=("platform.operators.manage",), step_up=False
    )
)


@router.get("/recoveries", response_model=Page[RecoveryOut])
def list_recoveries(
    *,
    ctx: Annotated[Ctx, RecoveryRead],
    tenant_id: uuid.UUID | None = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[RecoveryOut]:
    """Requests to help somebody who is locked out, newest first; only the kinds the operator may
    act on."""
    items, nxt = recovery.list_recoveries(
        ctx.permissions, tenant_id=tenant_id, limit=limit, cursor=cursor
    )
    return Page[RecoveryOut](data=items, next_cursor=nxt)


@router.get("/tenants/{tenant_id}/owners", response_model=Page[SchoolOwnerOut])
def list_school_owners(
    *, tenant_id: uuid.UUID, ctx: Annotated[Ctx, Recover]
) -> Page[SchoolOwnerOut]:
    """The school's active owners: name and whether each can sign in, to compare with the person who
    called. No address and no student data. ``409 dedicated_host`` for a school with its own
    server."""
    return Page[SchoolOwnerOut](data=recovery.school_owners(tenant_id), next_cursor=None)


@router.post("/tenants/{tenant_id}/owner-recoveries", response_model=RecoveryOut, status_code=201)
def request_owner_recovery(
    *, tenant_id: uuid.UUID, data: OwnerRecoveryIn, ctx: Annotated[Ctx, Recover]
) -> RecoveryOut:
    """An owner is locked out and this operator checked the person by the written procedure (docs/10
    §11.4). Step 1 of 2; the school is told. ``404 owner_not_found``, ``409 recovery_open``,
    ``two_step_off``, ``dedicated_host``."""
    return recovery.request_owner_recovery(_actor(ctx), tenant_id, data)


@router.post("/recoveries/{recovery_id}/confirm", response_model=RecoveryDoneOut)
def confirm_recovery(
    *, recovery_id: uuid.UUID, response: Response, ctx: Annotated[Ctx, EitherRecovery]
) -> RecoveryDoneOut:
    """Step 2 of 2, by a different operator (SEC-029): the authenticator goes, or the owner gets a
    one-time password, shown here once. The person's sessions end and the school (or the platform
    chain) has the record. ``409 same_operator``, ``own_account``, ``request_expired``,
    ``requester_not_authorised``, ``approver_not_eligible``, ``invalid_state``."""
    response.headers["Cache-Control"] = "no-store"
    return recovery.confirm(ctx, recovery_id)


@router.post("/recoveries/{recovery_id}/withdraw", response_model=RecoveryOut)
def withdraw_recovery(
    *, recovery_id: uuid.UUID, ctx: Annotated[Ctx, EitherRecovery]
) -> RecoveryOut:
    """The operator who asked takes the request back (404 for anyone else)."""
    return recovery.withdraw(ctx, recovery_id)


# --- platform audit and jobs ------------------------------------------------------------------

AuditRead = Depends(require_platform("platform.audit.read"))


@router.get("/audit/events", response_model=Page[PlatformAuditEventOut])
def list_audit_events(
    *,
    request: Request,
    ctx: Annotated[Ctx, AuditRead],
    actor: uuid.UUID | None = None,
    action: Annotated[str | None, Query(max_length=100)] = None,
    tenant_id: uuid.UUID | None = None,
    start: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    end: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    limit: Limit = 50,
    cursor: Annotated[int | None, Query(ge=1)] = None,
) -> Any:
    """Filters: actor, action, tenant_id, from, to (``[from, to)``; times need an explicit offset
    such as ``Z`` or ``+05:30``, 422 without one). ``Accept: text/csv`` returns every matching
    event as CSV, newest first: ``limit`` and ``cursor`` do not apply to the file, more than
    200,000 events is 422 ``too_many_events`` (choose a shorter date range), and each export is
    recorded on the platform chain (``audit.exported``; D98)."""
    if "text/csv" in request.headers.get("accept", ""):
        body, rows = audit_view.export_csv(
            _actor(ctx), actor_id=actor, action=action, tenant_id=tenant_id, start=start, end=end
        )
        return StreamingResponse(
            body,
            media_type="text/csv; charset=utf-8",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "X-Audit-Export-Rows": str(rows),
            },
        )
    items, nxt = audit_view.list_events(
        actor_id=actor,
        action=action,
        tenant_id=tenant_id,
        start=start,
        end=end,
        limit=limit,
        cursor=cursor,
    )
    return Page[PlatformAuditEventOut](data=items, next_cursor=nxt)


@router.post("/audit/verify", response_model=AuditVerifyOut, status_code=202)
def verify_audit(*, response: Response, ctx: Annotated[Ctx, AuditRead]) -> AuditVerifyOut:
    out = audit_view.verify(_actor(ctx))
    response.headers["Location"] = f"/api/v1/platform/jobs/{out.job_id}"
    return out


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(
    *, job_id: uuid.UUID, ctx: Annotated[Ctx, Depends(require_platform(ANY_OPERATOR))]
) -> JobOut:
    return audit_view.get_job(
        job_id, operator_id=ctx.operator_id, can_read_all=ctx.has("platform.audit.read")
    )


# --- school groups (FA-09; ADR-0069; FR-PLT-035..060) -----------------------------------------

GroupRead = Depends(require_platform("platform.groups.read"))
GroupManage = Depends(require_platform("platform.groups.manage"))
GroupMonth = Annotated[str, Query(pattern=r"^2[0-9]{3}-(0[1-9]|1[0-2])$")]


@router.get("/groups", response_model=Page[SchoolGroupOut])
def list_groups(
    *,
    ctx: Annotated[Ctx, GroupRead],
    status: Filter = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[SchoolGroupOut]:
    """Trusts, societies and companies that run several schools (FR-PLT-035), newest first."""
    items, nxt = groups.list_groups(status=status, limit=limit, cursor=cursor)
    return Page[SchoolGroupOut](data=items, next_cursor=nxt)


@router.post("/groups", response_model=SchoolGroupDetailOut, status_code=201)
def create_group(
    *,
    request: Request,
    response: Response,
    data: SchoolGroupIn,
    ctx: Annotated[Ctx, GroupManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    """Create a school group (FR-PLT-036). 409 ``duplicate`` when the name is taken."""

    def run() -> tuple[uuid.UUID, BaseModel]:
        out = groups.create_group(_actor(ctx), data)
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=groups.get_group,
        resource_type="school_group",
        location=lambda i: f"/api/v1/platform/groups/{i}",
    )


@router.get("/groups/{group_id}", response_model=SchoolGroupDetailOut)
def get_group(
    *, group_id: uuid.UUID, response: Response, ctx: Annotated[Ctx, GroupRead]
) -> SchoolGroupDetailOut:
    """The group and its schools in attach order (platform rows only: the school's
    deployment and live subscription status; FR-PLT-037)."""
    out = groups.get_group(group_id)
    _etag(response, out.version)
    return out


@router.patch("/groups/{group_id}", response_model=SchoolGroupDetailOut)
def update_group(
    *,
    group_id: uuid.UUID,
    data: SchoolGroupPatch,
    response: Response,
    ctx: Annotated[Ctx, GroupManage],
    if_match: IfMatch = None,
) -> SchoolGroupDetailOut:
    """Edit or archive the group. ``If-Match`` required (400 ``if_match_required``; 412 when
    stale); 409 ``group_has_schools`` when archiving a group that still has schools."""
    out = groups.update_group(_actor(ctx), group_id, data, expected_version=_version(if_match))
    _etag(response, out.version)
    return out


@router.get("/groups/{group_id}/billing-account", response_model=BillingAccountOut)
def get_group_billing_account(
    *,
    group_id: uuid.UUID,
    response: Response,
    ctx: Annotated[
        Ctx, Depends(require_platform("platform.groups.read", any_of=("platform.invoices.read",)))
    ],
) -> BillingAccountOut:
    out = groups.get_group_billing_account(group_id)
    _etag(response, out.version)
    return out


@router.put("/groups/{group_id}/billing-account", response_model=BillingAccountOut)
def put_group_billing_account(
    *,
    group_id: uuid.UUID,
    data: BillingAccountIn,
    response: Response,
    ctx: Annotated[Ctx, GroupManage],
    if_match: IfMatch = None,
) -> BillingAccountOut:
    """Create the group's billing account (201) or replace it (``If-Match`` required once it
    exists: 400 ``if_match_required``; 412 when stale). The recipient of its consolidated
    invoices (FR-PLT-040); issued invoices keep their snapshot."""
    out, created = groups.put_group_billing_account(
        _actor(ctx), group_id, data, expected_version=_optional_version(if_match)
    )
    response.status_code = 201 if created else 200
    _etag(response, out.version)
    return out


@router.post("/groups/{group_id}/schools", response_model=SchoolGroupDetailOut)
def attach_group_school(
    *, group_id: uuid.UUID, data: SchoolGroupAttachIn, ctx: Annotated[Ctx, GroupManage]
) -> SchoolGroupDetailOut:
    """Attach a school (FR-PLT-038). 404 unknown school; 409 ``already_in_group``,
    ``group_archived``, ``school_closing`` or ``group_full``."""
    return groups.attach_school(_actor(ctx), group_id, data.tenant_id)


@router.delete("/groups/{group_id}/schools/{tenant_id}", response_model=SchoolGroupDetailOut)
def detach_group_school(
    *, group_id: uuid.UUID, tenant_id: uuid.UUID, ctx: Annotated[Ctx, GroupManage]
) -> SchoolGroupDetailOut:
    """Detach a school (FR-PLT-039). 409 ``group_draft_open`` while a consolidated draft bills
    one of its drafts."""
    return groups.detach_school(_actor(ctx), group_id, tenant_id)


@router.get("/groups/{group_id}/invoice-preview", response_model=GroupInvoicePreviewOut)
def preview_group_invoice(
    *, group_id: uuid.UUID, month: GroupMonth, ctx: Annotated[Ctx, InvRead]
) -> GroupInvoicePreviewOut:
    """The consolidated invoice ``month`` (YYYY-MM) would get now: one block of lines per
    school, the group discount and GST on the whole (FR-PLT-045). Writes nothing. 409
    ``no_group_billing_account``."""
    return groups.preview_invoice(group_id, month)


@router.post("/groups/{group_id}/invoices", response_model=InvoiceOut, status_code=201)
def create_group_invoice(
    *,
    group_id: uuid.UUID,
    request: Request,
    response: Response,
    data: GroupInvoiceIn,
    ctx: Annotated[Ctx, InvManage],
    store: Store,
    idempotency_key: IdemKey = None,
) -> Any:
    """One consolidated draft for the month's school drafts (FR-PLT-046); issue it with
    ``POST /invoices/{id}/issue``. 409 ``no_group_billing_account``, ``group_archived``,
    ``nothing_to_consolidate`` or ``empty_invoice``."""

    def run() -> tuple[uuid.UUID, BaseModel]:
        out = groups.create_group_invoice(_actor(ctx), group_id, data.month)
        return out.id, out

    return _idempotent(
        ctx=ctx,
        request=request,
        response=response,
        store=store,
        key=idempotency_key,
        body=data,
        run=run,
        replay=billing.get_invoice,
        resource_type="invoice",
        location=lambda i: f"/api/v1/platform/invoices/{i}",
    )


# --- fleet heartbeat (machine to machine) -----------------------------------------------------


@fleet_router.post("/heartbeat", response_model=HeartbeatOut)
def heartbeat(
    *,
    verified: Annotated[fleet.VerifiedHeartbeat, Depends(fleet.require_fleet_signature())],
) -> Response:
    """HMAC-authenticated heartbeat from a dedicated host (SEC-028; docs/16 §12). The answer
    is signed with the same deployment key (``X-SOS-Key-Id``, ``X-SOS-Timestamp``,
    ``X-SOS-Signature`` and the direction-labelled ``X-SOS-Signature-V2``; ADR-0058 and its
    CP-03 amendment) and carries the school's flags, AI answer allowance and
    billing summary."""
    body, headers = fleet.signed_answer(verified, fleet.accept_heartbeat(verified))
    return Response(content=body, media_type="application/json", headers=headers)
