"""Identity routes: ``/me``, staff accounts, roles, scopes and the permission catalog.

US-101, US-102; FR-IAM-010..014. Each route declares its permission with ``require()``;
state-changing user and role routes need step-up MFA (428 ``step_up_required``).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.authz import service as authz_service
from app.authz.catalog import AUTHENTICATED
from app.authz.context import UserContext
from app.authz.dependencies import (
    TenantDB,
    get_resolver,
    request_id_of,
    require,
    require_any,
    require_principal,
    tenant_hint,
)
from app.authz.http import (
    Cursor,
    IdempotencyDep,
    IfMatch,
    Limit,
    OptionalIfMatch,
    Page,
    decode_cursor,
    encode_cursor,
    etag,
    paginate,
)
from app.authz.resolver import AuthzResolver
from app.core import ratelimit
from app.core.errors import DomainError, Forbidden, ValidationFailed
from app.identity import people, throttle
from app.identity import service as identity
from app.identity.principal import Principal, get_principal
from app.identity.schemas import (
    AcceptedInvitationsOut,
    ActiveTenantIn,
    CredentialOut,
    InvitationAnswerOut,
    InvitationsOut,
    LoginEventOut,
    MeOut,
    PasswordResetIn,
    PeopleBatchIn,
    PeopleBatchOut,
    PermissionOut,
    PersonIn,
    PersonOut,
    RoleOut,
    RolesIn,
    SchoolChoicesOut,
    ScopesIn,
    SignedOutOut,
    SignInNameIn,
    SignInNameOut,
    SignInStatusOut,
    SignInUnlockOut,
    StaffMemberOut,
    TwoStepResetOut,
    UserOut,
    UserUpdateIn,
)

router = APIRouter(prefix="/api/v1", tags=["identity"])

Member = Annotated[UserContext, Depends(require(AUTHENTICATED))]
Caller = Annotated[Principal, Depends(require_principal())]
Resolver = Annotated[AuthzResolver, Depends(get_resolver)]
UserManager = Annotated[UserContext, Depends(require("user.manage"))]
UserManagerStepUp = Annotated[UserContext, Depends(require("user.manage", step_up=True))]
RoleAssigner = Annotated[UserContext, Depends(require("role.assign", step_up=True))]
DirectoryReader = Annotated[UserContext, Depends(require_any(*identity.DIRECTORY_PERMISSIONS))]


def _user_headers(user: UserOut) -> dict[str, str]:
    return {"Location": f"/api/v1/users/{user.id}", "ETag": etag(user.version)}


# --- me ---------------------------------------------------------------------------------------


@router.get("/me", response_model=MeOut)
def get_me(
    ctx: Member,
    db: TenantDB,
    principal: Annotated[Principal, Depends(get_principal)],
    resolver: Resolver,
) -> MeOut:
    """The signed-in user in the active school: roles, effective permissions, scopes, language,
    the schools they can switch to and the school's session settings (idle timeout, date format,
    languages) the web applies (permission: any active member)."""
    tenant_ids = [c.tenant_id for c in resolver.choices(principal)]
    return identity.me(db, ctx, tenant_ids=tenant_ids)


@router.post("/me/accept-invitations", response_model=AcceptedInvitationsOut)
def accept_my_invitations(
    principal: Caller, resolver: Resolver, request: Request
) -> AcceptedInvitationsOut:
    """Sign-in acceptance (ADR-0019): accepts a **brand-new account's only invitation**; an
    invitation to a person who already has a SchoolOS account waits for their explicit answer
    on ``/me/invitations`` (audit DL-09). The BFF calls this after sign-in, before
    ``/me/login-event``. Works without ``X-Active-Tenant``; a privileged active membership
    without MFA gets 403 ``mfa_required`` (FR-IAM-002). SchoolOS support sign-ins never accept
    invitations (403 ``breakglass_only``, ADR-0023)."""
    _staff_sign_in_with_mfa_if_needed(principal, resolver)
    accepted = identity.accept_invitations(
        principal.subject, issuer=identity.staff_issuer(), request_id=request_id_of(request)
    )
    return AcceptedInvitationsOut(accepted=accepted)


def _staff_sign_in_with_mfa_if_needed(principal: Principal, resolver: AuthzResolver) -> None:
    """Staff sign-ins only (their tokens carry the staff issuer, which the invitation functions
    match: ADR-0023); support sign-ins are 403 ``breakglass_only``."""
    if principal.kind == "support":
        raise Forbidden(
            "SchoolOS support sign-in works only with the school's approved support access.",
            code="breakglass_only",
        )
    choices = resolver.choices(principal)
    if not principal.mfa and any(resolver.snapshot(c).mfa_required for c in choices):
        raise Forbidden(
            "Your role needs two-step verification (MFA). Set it up, then sign in again.",
            code="mfa_required",
        )


@router.get("/me/invitations", response_model=InvitationsOut)
def list_my_invitations(principal: Caller, resolver: Resolver) -> InvitationsOut:
    """The signed-in person's own open invitations (school name, roles, until when), to accept
    or decline (audit DL-09, ADR-0023 amendment; permission: authenticated, no school needed).
    Support sign-ins get 403 ``breakglass_only``."""
    _staff_sign_in_with_mfa_if_needed(principal, resolver)
    return identity.list_invitations(principal.subject, issuer=identity.staff_issuer())


@router.post("/me/invitations/{membership_id}/accept", response_model=InvitationAnswerOut)
def accept_my_invitation(
    membership_id: uuid.UUID, principal: Caller, resolver: Resolver, request: Request
) -> InvitationAnswerOut:
    """Accept one of your own open invitations: you become a member of that school (audit
    ``membership.invitation_accepted`` in its chain; DL-09). Not yours, already answered or
    expired: 404 ``invitation_not_found``. Support sign-ins: 403 ``breakglass_only``."""
    _staff_sign_in_with_mfa_if_needed(principal, resolver)
    return identity.respond_to_invitation(
        principal.subject,
        issuer=identity.staff_issuer(),
        membership_id=membership_id,
        accept=True,
        request_id=request_id_of(request),
    )


@router.post("/me/invitations/{membership_id}/decline", response_model=InvitationAnswerOut)
def decline_my_invitation(
    membership_id: uuid.UUID, principal: Caller, resolver: Resolver, request: Request
) -> InvitationAnswerOut:
    """Decline one of your own open invitations: the school's membership is removed and it never
    sees your contact details (audit ``membership.invitation_declined`` in its chain; DL-09).
    Not yours, already answered or expired: 404 ``invitation_not_found``."""
    _staff_sign_in_with_mfa_if_needed(principal, resolver)
    return identity.respond_to_invitation(
        principal.subject,
        issuer=identity.staff_issuer(),
        membership_id=membership_id,
        accept=False,
        request_id=request_id_of(request),
    )


@router.get("/me/schools", response_model=SchoolChoicesOut)
def list_my_schools(principal: Caller, resolver: Resolver) -> SchoolChoicesOut:
    """Schools the signed-in user can work in, for the school picker. Works without
    ``X-Active-Tenant`` (FR-IAM-013; permission: authenticated). A privileged membership
    without MFA gets 403 ``mfa_required``, as on every other route (FR-IAM-002)."""
    choices = resolver.choices(principal)
    if not principal.mfa and any(resolver.snapshot(c).mfa_required for c in choices):
        raise Forbidden(
            "Your role needs two-step verification (MFA). Set it up, then sign in again.",
            code="mfa_required",
        )
    return identity.school_choices(choices)


@router.post("/me/active-tenant", response_model=MeOut)
def set_active_tenant(
    body: ActiveTenantIn, principal: Caller, resolver: Resolver, request: Request
) -> MeOut:
    """Check that the user may work in ``tenant_id`` and return their context there
    (FR-IAM-013; permission: authenticated). The BFF then sends ``X-Active-Tenant``."""
    ctx, tenant_ids = authz_service.switch_active_tenant(
        resolver, principal, body.tenant_id, request_id=request_id_of(request)
    )
    return identity.me_in_tenant(ctx, tenant_ids=tenant_ids)


@router.post("/me/login-event", response_model=LoginEventOut)
def record_login_event(principal: Caller, resolver: Resolver, request: Request) -> LoginEventOut:
    """Called once by the BFF after sign-in: audits ``auth.login.succeeded`` (or
    ``auth.login.denied`` with the reason) in the school's log (permission: authenticated;
    rate-limited per user, policy ``login_event``). A refused sign-in also counts against this
    person from this address (``security.auth.failed``); after a few, sign-in waits with an
    exponential delay (429 ``rate_limited`` with ``Retry-After``; ASVS 2.2.1 soft lockout). A
    successful sign-in clears the count."""
    key = ratelimit.principal_key(principal.kind, principal.issuer, principal.subject)
    counted: list[ratelimit.SignInFailure] = []

    def count_refusal(code: str) -> ratelimit.SignInFailure:
        # The school is known: counted here, so the lockout is audited with the denial in one
        # transaction (auth.login.locked; FR-IAM-016, ADR-0075).
        failure = ratelimit.record_sign_in_failure(request, reason=code, principal=key)
        counted.append(failure)
        return failure

    try:
        ctx = authz_service.record_login(
            resolver,
            principal,
            tenant_hint=tenant_hint(request),
            request_id=request_id_of(request),
            on_refused=count_refusal,
        )
    except DomainError as refused:
        if refused.status in (401, 403, 404) and not counted:
            # No school to audit in (no membership): counted and logged only.
            ratelimit.record_sign_in_failure(request, reason=refused.code, principal=key)
        raise
    ratelimit.clear_auth_failures(request, principal=key)
    return LoginEventOut(recorded=True, tenant_id=ctx.tenant_id)


# --- users ------------------------------------------------------------------------------------


@router.get("/users", response_model=Page[UserOut])
def list_users(
    ctx: UserManager, db: TenantDB, limit: Limit = 50, cursor: Cursor = None
) -> Page[UserOut]:
    """Staff accounts of this school (permission ``user.manage``)."""
    after = decode_cursor(cursor)
    after_id: uuid.UUID | None = None
    if after is not None:
        try:
            after_id = uuid.UUID(str(after.get("m")))
        except ValueError as exc:
            raise ValidationFailed(
                [{"field": "cursor", "code": "invalid", "message_key": "errors.invalid_cursor"}]
            ) from exc
    users, last = identity.list_users(db, limit=limit, after=after_id)
    users = people.with_sign_in_names(db, users)
    return Page[UserOut](data=users, next_cursor=encode_cursor({"m": str(last)}) if last else None)


@router.get("/users/{user_id}", response_model=UserOut)
def get_user(ctx: UserManager, db: TenantDB, user_id: uuid.UUID, response: Response) -> UserOut:
    """One staff account (permission ``user.manage``). Returns an ``ETag``."""
    (user,) = people.with_sign_in_names(db, [identity.get_user(db, user_id)])
    response.headers["ETag"] = etag(user.version)
    return user


@router.post("/users/{user_id}/sign-in-unlock", response_model=SignInUnlockOut)
def unlock_sign_in(
    ctx: UserManagerStepUp, db: TenantDB, user_id: uuid.UUID, request: Request
) -> SignInUnlockOut:
    """Clear a staff member's SchoolOS sign-in lockout (FR-IAM-017; permission ``user.manage``,
    step-up). Clears their count from any address and from this office's address; audits
    ``auth.login.unlocked``. Also ends the wait after wrong passwords (ADR-0080). Another school's
    member: 404. As for suspending them, a member with more access than you: 403
    ``role_not_grantable``; yourself: 409 ``own_account``; a removed member: 409 ``invalid_state``
    (FR-IAM-032). At most 5 times a day for one person, whoever asks: 429
    ``sign_in_unlock_limit`` (FR-ACC-077)."""
    return identity.unlock_sign_in(
        db,
        ctx,
        user_id,
        spend=throttle.spend_unlock,
        clear=lambda key: ratelimit.clear_sign_in_lock(request, principal=key),
        clear_password=lambda keys: throttle.clear_password_waits(request, keys),
    )


@router.get("/users/{user_id}/sign-in", response_model=SignInStatusOut)
def get_sign_in_status(ctx: UserManager, db: TenantDB, user_id: uuid.UUID) -> SignInStatusOut:
    """How a person of this school signs in, and whether you may change it or why not (permission
    ``user.manage``; FR-ACC-066). Another school's member: 404."""
    return people.sign_in_status(db, ctx, user_id)


@router.post("/users/sign-in-name-suggestion", response_model=SignInNameOut)
def suggest_sign_in_name(ctx: UserManager, db: TenantDB, body: SignInNameIn) -> SignInNameOut:
    """A free sign-in name for a new person, and whether the school already has someone with that
    name (permission ``user.manage``; FR-ACC-060). A POST: names never travel in an address."""
    del ctx
    return people.suggest_sign_in_name(db, body.display_name)


@router.post("/users", response_model=PersonOut, status_code=201)
def add_person(
    ctx: UserManagerStepUp, db: TenantDB, body: PersonIn, idem: IdempotencyDep
) -> Response:
    """Add a person with roles and scopes (permission ``user.manage``, step-up; FR-ACC-060..062).

    A new sign-in is made with a one-time password (``credential``, answered **once**) or a link
    by e-mail; ``existing_sign_in_name`` adds someone who has one: they accept it themselves.
    Roles carrying permissions you lack: 403 ``role_not_grantable``. Others: 404
    ``sign_in_not_found``; 409 ``sign_in_name_taken``, ``duplicate``, ``was_removed``,
    ``sign_in_not_set_up``, ``email_disabled``, ``login_already_linked``; 422
    ``sign_in_name_suffix``, ``sign_in_name_invalid``, ``email_missing``. Accepts
    ``Idempotency-Key``; a repeated request answers without the password.
    """
    return idem.run(
        db,
        body,
        lambda: people.create_person(db, ctx, body),
        headers=_user_headers,
        keep=lambda person: person.model_copy(update={"credential": None}),
    )


@router.post("/users/batch", response_model=PeopleBatchOut)
def add_people(ctx: UserManagerStepUp, body: PeopleBatchIn) -> PeopleBatchOut:
    """Add up to 10 new people, each with a one-time password (permission ``user.manage``, step-up;
    FR-ACC-064). One person's refusal does not stop the others: ``code`` says why. A name the school
    already has is refused (``name_in_use``), so a list can be sent again after a lost answer."""
    return people.create_people(ctx, body.people)


@router.post("/users/{user_id}/password-reset", response_model=CredentialOut)
def reset_password(
    ctx: UserManagerStepUp, db: TenantDB, user_id: uuid.UUID, body: PasswordResetIn
) -> CredentialOut:
    """Give a person a new one-time password (answered **once**; the old password and every session
    end) or send a link to their e-mail (permission ``user.manage``, step-up; FR-ACC-067). Only for
    a person you may suspend and whose sign-in opens this school alone: 409 ``works_elsewhere``,
    ``own_account``, ``invitation_needs_consent``, ``invalid_state``, ``breakglass_membership``,
    ``no_sign_in``, ``account_disabled``; 403 ``role_not_grantable``. Audited; the person and the
    owners get a notice."""
    return people.reset_password(db, ctx, user_id, body.delivery)


@router.post("/users/{user_id}/mfa-reset", response_model=TwoStepResetOut)
def reset_two_step(ctx: UserManagerStepUp, db: TenantDB, user_id: uuid.UUID) -> TwoStepResetOut:
    """Remove a lost phone from a person's two-step sign-in, after checking in person who they are
    (permission ``user.manage``, step-up; FR-ACC-068). Every session ends. Same refusals, audit and
    notices as a new password."""
    return people.reset_two_step(db, ctx, user_id)


@router.post("/users/{user_id}/sign-out", response_model=SignedOutOut)
def sign_out_everywhere(ctx: UserManagerStepUp, db: TenantDB, user_id: uuid.UUID) -> SignedOutOut:
    """Sign a person out on every computer and phone (permission ``user.manage``, step-up;
    FR-ACC-069). Same refusals as a new password."""
    return people.sign_out(db, ctx, user_id)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    *,
    ctx: UserManagerStepUp,
    db: TenantDB,
    user_id: uuid.UUID,
    body: UserUpdateIn,
    version: IfMatch,
    response: Response,
) -> UserOut:
    """Activate, suspend or remove a staff member, and/or change their display name, email or
    language (permission ``user.manage``, step-up; ``If-Match`` required). The last active
    owner cannot be suspended (409 ``last_owner``); a removed member's profile cannot be
    edited (409 ``invalid_state``). Audited with the changed field names only."""
    user = identity.update_user(db, ctx, user_id, body, expected_version=version)
    response.headers["ETag"] = etag(user.version)
    return user


@router.put("/users/{user_id}/roles", response_model=UserOut)
def replace_user_roles(
    ctx: RoleAssigner,
    db: TenantDB,
    *,
    user_id: uuid.UUID,
    body: RolesIn,
    version: OptionalIfMatch,
    response: Response,
) -> UserOut:
    """Replace a staff member's roles (permission ``role.assign``, step-up). Effective within
    60 s (FR-IAM-014). An empty list answers 422 ``roles_required``: suspend or remove the
    member instead. ``If-Match`` is optional; when sent it is checked (412 when stale). Every
    replacement moves the user's ``version`` (the ETag) on."""
    user = identity.set_roles(db, ctx, user_id, body.roles, expected_version=version)
    response.headers["ETag"] = etag(user.version)
    return user


@router.put("/users/{user_id}/scopes", response_model=UserOut)
def replace_user_scopes(
    ctx: RoleAssigner,
    db: TenantDB,
    *,
    user_id: uuid.UUID,
    body: ScopesIn,
    version: OptionalIfMatch,
    response: Response,
) -> UserOut:
    """Replace a staff member's class/section scopes (permission ``role.assign``, step-up). You
    give and take away only classes you reach with each permission (403
    ``role_not_grantable``, FR-IAM-033).
    ``If-Match`` is optional; when sent it is checked (412 when stale)."""
    user = identity.set_scopes(db, ctx, user_id, body.scopes, expected_version=version)
    response.headers["ETag"] = etag(user.version)
    return user


# --- roles and permissions ----------------------------------------------------------------------


@router.get("/roles", response_model=Page[RoleOut])
def list_roles(
    ctx: UserManager, db: TenantDB, limit: Limit = 50, cursor: Cursor = None
) -> Page[RoleOut]:
    """Roles of this school with their permissions, whether you may give each one
    (``grantable``) and whether it is limited to classes/sections (``scoped``) (permission
    ``user.manage``)."""
    roles = identity.list_roles(db, ctx)
    return paginate(roles, key=lambda r: r.key, cursor=cursor, limit=limit)


@router.get("/permissions", response_model=Page[PermissionOut])
def list_permissions(
    ctx: UserManager, db: TenantDB, limit: Limit = 200, cursor: Cursor = None
) -> Page[PermissionOut]:
    """The grantable permission catalog (permission ``user.manage``)."""
    return paginate(identity.list_permissions(db), key=lambda p: p.key, cursor=cursor, limit=limit)


# --- staff directory ------------------------------------------------------------------------------


@router.get("/staff", response_model=Page[StaffMemberOut])
def list_staff(
    ctx: DirectoryReader, db: TenantDB, limit: Limit = 200, cursor: Cursor = None
) -> Page[StaffMemberOut]:
    """Active and invited staff with display name and role keys only, e.g. to choose a class
    teacher (permission ``tenant.structure.manage`` or ``user.manage``, school-wide; no
    step-up). No emails, phone numbers or sign-in details."""
    staff = identity.staff_directory(db, ctx)
    return paginate(staff, key=lambda m: str(m.membership_id), cursor=cursor, limit=limit)
