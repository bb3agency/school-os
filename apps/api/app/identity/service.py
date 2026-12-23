"""Identity public API: login resolution inputs, me, staff invites, status, roles and scopes.

Other modules (authz, routes) call only these functions, never ``identity.repository``.
Every mutation writes its audit events with ``audit.record`` in the caller's transaction
(CLAUDE.md §6.7) and schedules a permission-cache invalidation for after the commit
(FR-IAM-014). Sessions: login lookups use ``context_free_session``; everything else runs in the
caller's ``tenant_session(ctx.tenant_id, ctx.user_id)``.

Requirements: FR-IAM-010..014, FR-IAM-002 (mfa flag on privileged memberships), US-102.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from functools import lru_cache
from importlib import resources
from typing import Any, cast

import yaml
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.authz import cache
from app.authz.catalog import (
    BREAKGLASS_ROLE,
    CatalogError,
    PermissionDef,
    RoleDef,
    assign_any_roles,
    breakglass_role,
    implicit_permissions,
    mfa_roles,
    permission_catalog,
    system_roles,
)
from app.authz.context import ScopeGrant, UserContext
from app.core import purge as purging
from app.core import ratelimit
from app.core.config import get_settings
from app.core.db import context_free_session, tenant_session
from app.core.errors import Conflict, Forbidden, NotFound, PreconditionFailed, ValidationFailed
from app.core.languages import output_language, telugu_text
from app.core.logging import get_context, get_logger
from app.core.ratelimit import SignInFailure
from app.identity import accounts
from app.identity import repository as repo
from app.identity.auth_config import (
    LockoutSource,
)
from app.identity.auth_config import (
    lockout_notice_key as lockout_notice_key,  # noqa: PLC0414 - re-export (notifications)
)
from app.identity.models import Membership, Role
from app.identity.schemas import (
    InvitationAnswerOut,
    InvitationOut,
    InvitationsOut,
    InviteIn,
    LoginChoice,
    MembershipAccess,
    MembershipStatus,
    MeOut,
    PermissionOut,
    PrivacyContactOut,
    RoleAccess,
    RoleOut,
    SchoolChoiceOut,
    SchoolChoicesOut,
    ScopeIn,
    ScopeOut,
    SessionSettingsOut,
    SignInUnlockOut,
    StaffMemberOut,
    UserOut,
    UserUpdateIn,
)
from app.identity.subjects import subject_report as subject_report  # noqa: PLC0414 - re-export
from app.tenancy import service as tenancy

log = get_logger(__name__)

OWNER_ROLE = "owner"
PROFILE_FIELDS = ("display_name", "email", "preferred_language")
# Permissions that open the staff directory (GET /staff); either must reach the whole school.
DIRECTORY_PERMISSIONS = ("tenant.structure.manage", "user.manage")

InvitedHook = Callable[[Session, uuid.UUID, uuid.UUID], None]
INVITED_HOOKS: list[InvitedHook] = []
"""``hook(session, tenant_id, user_id)`` after :func:`invite_user` created the membership and
its audit events, in the same transaction (notifications: queue the invitation email)."""
LockedHook = Callable[[Session, uuid.UUID, uuid.UUID, uuid.UUID, LockoutSource], object]
LOCKED_HOOKS: list[LockedHook] = []
"""``hook(session, tenant_id, user_id, membership_id, source)`` after ``auth.login.locked`` was
audited in a school's chain, in the same transaction (FR-IAM-026, ADR-0077; notifications: the
in-app lockout notices). ``source``: ``schoolos`` (ADR-0075) or ``password`` (ADR-0080)."""
AccountHook = Callable[[Session, uuid.UUID, uuid.UUID, uuid.UUID, str, uuid.UUID], object]
ACCOUNT_HOOKS: list[AccountHook] = []
"""``hook(session, tenant_id, user_id, membership_id, action, event_id)`` after a change to a
member's account (``auth.*``, not a lock) was copied into a school's chain, in the same transaction
(FR-ACC-019, ADR-0080; notifications: the notices to the person and, for a reset, the owners)."""
AcceptedHook = Callable[[Session, uuid.UUID, uuid.UUID, uuid.UUID], object]
ACCEPTED_HOOKS: list[AcceptedHook] = []
"""``hook(session, tenant_id, user_id, membership_id)`` after ``membership.invitation_accepted``
was audited in the inviting school's chain (sign-in acceptance or the person's explicit answer),
in the same transaction and that school's context (FR-IAM-031; notifications: the user admins'
in-app notice)."""
# Allowed membership status transitions (PATCH /users/{id}).
_TRANSITIONS: Mapping[str, frozenset[str]] = {
    "invited": frozenset({"active", "removed"}),
    "active": frozenset({"suspended", "removed"}),
    "suspended": frozenset({"active", "removed"}),
    "removed": frozenset(),
}


# --- helpers ---------------------------------------------------------------------------------


# One audit summary list holds at most this many items (app.audit.schemas.MAX_LIST_LEN).
_AUDIT_LIST_LIMIT = 100


def permissions_summary(keys: Iterable[str]) -> dict[str, list[str]]:
    """A role's permission keys for an audit summary, sorted, in lists of at most the audit
    list limit: ``permissions``, then ``permissions_2``, ``permissions_3`` ... (the principal
    holds more than 100 grants since ADR-0066), so the role is still audited in full."""
    ordered = sorted(keys)
    chunks = [
        ordered[i : i + _AUDIT_LIST_LIMIT] for i in range(0, len(ordered), _AUDIT_LIST_LIMIT)
    ] or [[]]
    return {
        ("permissions" if n == 0 else f"permissions_{n + 1}"): chunk
        for n, chunk in enumerate(chunks)
    }


def _request_id(ctx: UserContext | None = None) -> str | None:
    if ctx is not None and ctx.request_id:
        return ctx.request_id
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


@contextmanager
def _db_errors(field: str = "body") -> Iterator[None]:
    try:
        yield
    except DBAPIError as exc:
        state = getattr(exc.orig, "sqlstate", None)
        if state == "23505":
            raise Conflict("This already exists.", code="duplicate") from exc
        if state == "23503":
            raise ValidationFailed(
                [{"field": field, "code": "not_found", "message_key": "errors.not_found"}]
            ) from exc
        if state in ("23514", "22P02"):
            raise ValidationFailed(
                [{"field": field, "code": "invalid", "message_key": "errors.invalid"}]
            ) from exc
        if state == "42501":
            raise Forbidden() from exc
        raise


def _record(
    session: Session,
    ctx: UserContext | None,
    *,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    summary: Mapping[str, Any],
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=summary,
        actor_type="user" if ctx is not None else "system",
        actor_id=ctx.user_id if ctx is not None else None,
        request_id=_request_id(ctx),
    )


def membership_for_user(session: Session, user_id: uuid.UUID) -> Membership:
    rows = repo.list_memberships_for_user(session, user_id)
    if not rows:
        raise NotFound("User not found")
    return rows[0]


def _scope_out(scopes: Iterable[Any]) -> list[ScopeOut]:
    return [ScopeOut(type=s.scope_type, ref=s.scope_ref) for s in scopes]


def contact_hidden(membership: Membership, shared: bool) -> bool:
    """Audit DL-09: a school sees the email and the last sign-in time (audit 2026-10-05 A-03) of
    a person who also belongs to another school only while they are its member (active or
    suspended), i.e. after they accepted. An open or declined invitation, or a removed
    membership, shows neither."""
    return shared and membership.status not in ("active", "suspended")


def _guard_consent(session: Session, membership: Membership, previous: str, status: str) -> None:
    """Audit DL-09: an invitation to a person who already has a SchoolOS account (they belong to
    another school) is accepted only by that person (``/me/invitations``), never activated by the
    inviting school (409 ``invitation_needs_consent``). A brand-new account's invitation may still
    be activated by hand (ADR-0019)."""
    if (
        previous == "invited"
        and status == "active"
        and (repo.user_membership_count(session, membership.user_id) or 0) > 1
    ):
        raise Conflict(
            "This person already has a SchoolOS account, so only they can accept the "
            "invitation. They will see it when they sign in.",
            code="invitation_needs_consent",
        )


def _user_out(session: Session, membership: Membership) -> UserOut:
    user = repo.get_user(session, membership.user_id)
    if user is None:  # pragma: no cover - RLS shows users with a membership here
        raise NotFound("User not found")
    shared = (repo.user_membership_count(session, user.id) or 0) > 1
    hidden = contact_hidden(membership, shared)
    # Audit A-18: while hidden, show the name this school typed (older invitations without one
    # keep the account's name) and do not say the profile is shared with another school.
    name = (membership.invited_display_name or user.display_name) if hidden else user.display_name
    return UserOut(
        id=user.id,
        membership_id=membership.id,
        display_name=name,
        email=None if hidden else user.email,
        contact_hidden=hidden,
        preferred_language=output_language(user.preferred_language),  # ADR-0036
        status=membership.status,
        expires_at=membership.expires_at,
        roles=[r.key for r in repo.list_roles_for_membership(session, membership.id)],
        scopes=_scope_out(repo.list_membership_scopes(session, membership.id)),
        last_login_at=None if hidden else user.last_login_at,
        created_at=membership.created_at,
        version=membership.version,
        profile_shared=shared and not hidden,
        invitation_withdrawn=membership.invitation_withdrawn_at is not None,
    )


def _roles_by_key(session: Session, keys: Sequence[str]) -> dict[str, Role]:
    if BREAKGLASS_ROLE in keys:
        # 07 §6.4: support access is granted only through the break-glass approval.
        raise Forbidden(
            "SchoolOS support access is given only from the Support access page.",
            code="role_not_grantable",
        )
    roles = {r.key: r for r in repo.list_roles(session)}
    missing = [k for k in keys if k not in roles]
    if missing:
        raise ValidationFailed(
            [{"field": "roles", "code": "unknown_role", "message_key": "errors.unknown_role"}]
        )
    return {k: roles[k] for k in keys}


class RolesRequired(ValidationFailed):
    """PUT roles with an empty list: a member keeps at least one role (use suspend/remove)."""

    code = "roles_required"


def _not_grantable() -> Forbidden:
    return Forbidden(
        "You cannot give or take away a role with more access than your own.",
        code="role_not_grantable",
    )


ScopeKey = tuple[str, uuid.UUID | None]
"""(scope_type, scope_ref) of a membership scope."""


def _grant_school_wide(role: Role, permission: str) -> bool:
    """Whether the role grants ``permission`` school-wide, exactly as the resolver decides it
    (``authz.resolver.build_snapshot``): only when roles.yaml grants it unscoped to that system
    role. Custom roles and extra grants reach the membership's scopes only."""
    template = system_roles().get(role.key) if role.is_system else None
    grant = template.grant(permission) if template is not None else None
    return grant is not None and not grant.scoped


def _membership_scope_keys(session: Session, membership_id: uuid.UUID) -> list[ScopeKey]:
    return [
        (s.scope_type, s.scope_ref) for s in repo.list_membership_scopes(session, membership_id)
    ]


def _within(session: Session, held: ScopeGrant, scopes: Iterable[ScopeKey]) -> bool:
    """Whether a grant reaching ``held`` covers every one of ``scopes`` (the school, a class, a
    section or a section of a held class)."""
    if held.school_wide:
        return True
    for scope_type, ref in scopes:
        if scope_type == "class" and ref in held.class_ids:
            continue
        if scope_type == "section" and ref is not None:
            if ref in held.section_ids:
                continue
            try:
                if tenancy.get_section(session, ref).class_id in held.class_ids:
                    continue
            except NotFound:
                pass
        return False
    return True


def _guard_width(
    session: Session,
    ctx: UserContext,
    role: Role,
    perms: Iterable[str],
    scopes: Collection[ScopeKey],
    *,
    via: str | None = None,
) -> None:
    """Nobody gives or takes away access at a wider scope than they hold it (FR-IAM-033,
    SEC-003): each permission the role grants school-wide must be held school-wide, and each
    scoped one must cover the member's ``scopes``. The caller's own reach is that of the
    permission itself, or of ``via``: the permission that lets them act (``role.assign``,
    ``user.manage``), which reaches no further than its own scope either."""
    for perm in perms:
        held = ctx.scope_for(via or perm)
        if held.school_wide:
            continue
        if _grant_school_wide(role, perm) or not _within(session, held, scopes):
            raise _not_grantable()


def _guard_grantable(
    session: Session, ctx: UserContext, roles: Iterable[Role], scopes: Collection[ScopeKey]
) -> None:
    """``role.assign``: nobody may grant or take away a role carrying permissions they do not
    hold, or hold for fewer classes than ``scopes`` (the scopes of the member concerned;
    :func:`_guard_width`), except holders of an ``assign_any_role`` role (the owner,
    roles.yaml)."""
    if ctx.roles & assign_any_roles():
        return
    role_list = list(roles)
    perms = repo.role_permission_keys(session, [r.id for r in role_list])
    for role in role_list:
        keys = perms.get(role.id, set())
        if not keys <= ctx.permissions:
            raise _not_grantable()
        _guard_width(session, ctx, role, keys, scopes, via="role.assign")
        _guard_width(session, ctx, role, keys, scopes)


def _decides_more(ctx: UserContext, role: Role) -> bool:
    """A system role with a step-up permission the caller does not hold: approving a fee
    concession, a receipt cancellation or a refund (accountant), or the fee reports (read-only
    auditor). Whoever could make such an account, or give it a new password, could be the second
    person of their own request (FR-DDA-413), so it takes ``role.assign`` as a privileged role
    does."""
    template = system_roles().get(role.key) if role.is_system else None
    return template is not None and any(
        g.step_up and g.permission not in ctx.permissions for g in template.grants
    )


def _guard_invite_roles(
    session: Session, ctx: UserContext, roles: Iterable[Role], scopes: Collection[ScopeKey]
) -> None:
    """``user.manage`` invites (US-102 AC1): any non-privileged system role may be given,
    except one that approves what the caller cannot (:func:`_decides_more`). Privileged roles
    (MFA roles: owner, principal, office_admin) and custom roles additionally need
    ``role.assign`` and pass the :func:`_guard_grantable` rule. Someone whose ``user.manage``
    is limited to classes gives nothing wider than those (FR-IAM-033)."""
    if ctx.roles & assign_any_roles():
        return
    role_list = list(roles)
    if not ctx.has("role.assign") and any(_decides_more(ctx, r) for r in role_list):
        raise _not_grantable()
    privileged = mfa_roles()
    sensitive = [r for r in role_list if not r.is_system or r.key in privileged]
    if sensitive:
        if not ctx.has("role.assign"):
            raise _not_grantable()
        _guard_grantable(session, ctx, sensitive, scopes)
    if not ctx.scope_for("user.manage").school_wide:
        perms = repo.role_permission_keys(session, [r.id for r in role_list])
        for role in role_list:
            keys = perms.get(role.id, set())
            _guard_width(session, ctx, role, keys, scopes, via="user.manage")


def _guard_invite_school_scope(
    session: Session, ctx: UserContext, data: InviteIn, roles: Iterable[Role]
) -> None:
    """A-19: a ``school`` scope on a role whose grants are scoped (class teacher, teacher) gives
    school-wide reach; it needs ``role.assign`` and, as changing scopes later does, the role's
    permissions held school-wide (FR-IAM-033; 403 ``role_not_grantable``). Section and class
    scopes stay with ``user.manage``."""
    if not any(s.type == "school" for s in data.scopes) or ctx.roles & assign_any_roles():
        return
    role_list = list(roles)
    perms = repo.role_permission_keys(session, [r.id for r in role_list])
    scoped = [r for r in role_list if _role_scoped(r, perms.get(r.id, set()))]
    if not scoped:
        return
    if not ctx.has("role.assign"):
        raise _not_grantable()
    _guard_grantable(session, ctx, scoped, [(s.type, s.ref) for s in data.scopes])


def guard_status_reach(session: Session, ctx: UserContext, membership: Membership) -> None:
    """Suspending, removing or reactivating a member takes away or gives back every role they
    hold, so it follows the invite rule (SEC-003): a member with a privileged or custom role is
    reached only with ``role.assign`` and roles whose permissions the caller holds (the owner
    reaches everyone). 403 ``role_not_grantable``."""
    _guard_invite_roles(
        session,
        ctx,
        repo.list_roles_for_membership(session, membership.id),
        _membership_scope_keys(session, membership.id),
    )


def guard_not_breakglass(session: Session, membership: Membership) -> None:
    """Temporary support memberships change only through the break-glass workflow."""
    roles = repo.list_roles_for_membership(session, membership.id)
    if any(r.key == BREAKGLASS_ROLE for r in roles):
        raise Conflict(
            "This is temporary SchoolOS support access. End it from the Support access page.",
            code="breakglass_membership",
        )


def guard_not_own(ctx: UserContext, user_id: uuid.UUID) -> None:
    """Nobody suspends or removes their own membership (as ``own_account`` for operators)."""
    if user_id == ctx.user_id:
        raise Conflict(
            "You cannot change your own access. Ask another administrator to do it.",
            code="own_account",
        )


def _guard_profile_not_shared(session: Session, user_id: uuid.UUID) -> None:
    """ADR-0028: a profile is shared by every school the person belongs to; a school may edit
    it only when the person belongs to that school alone. The person is locked first, so a school
    adding them at this moment waits and the count stays true (a name or e-mail changed here could
    otherwise reach their account after they joined the other school)."""
    repo.lock_person(session, user_id)
    count = repo.user_membership_count(session, user_id)
    if count is None:  # pragma: no cover - the membership was read in this transaction
        raise NotFound("User not found")
    if count > 1:
        raise Conflict(
            "This person also works at another school on SchoolOS, so their name, email and "
            "language are shared. Ask them to update their profile, or contact SchoolOS support.",
            code="profile_shared",
        )


def _guard_last_owner(session: Session, membership: Membership) -> None:
    """409 ``last_owner`` when nobody else stays owner. Somebody whose access ends by itself (a
    time-bound role) does not count: after that day the school would have none (FR-QA5-010)."""
    owner = repo.get_role_by_key(session, OWNER_ROLE)
    if owner is None:
        return
    holders = repo.active_membership_ids_with_role(session, owner.id)
    if membership.id not in holders:
        return
    # YI-01: two owners taking each other's access at once both counted two owners. Changes
    # that may remove an owner are serialised per school, and the owners are counted again
    # once the lock is held (READ COMMITTED: this statement sees the other change committed).
    repo.lock_owner_set(session)
    holders = repo.active_membership_ids_with_role(session, owner.id)
    lasting = repo.active_membership_ids_with_role(session, owner.id, lasting=True)
    if membership.id in holders and not set(lasting) - {membership.id}:
        raise Conflict(
            "The school must keep at least one active owner. Add another owner first.",
            code="last_owner",
        )


# --- login and permission resolution (used by authz) ------------------------------------------


def staff_issuer() -> str:
    """Issuer of school staff identities (``SOS_AUTH_STAFF_ISSUER``; the tenant token verifier
    accepts only this issuer for staff tokens). ``core.users`` = (this, the account's id)."""
    return get_settings().staff_issuer


def operator_issuer() -> str:
    """Issuer of SchoolOS operator identities, also inside a school during break-glass (ADR-0023).
    On a school's own server it names the control plane."""
    return get_settings().operator_issuer


def needs_two_step(subject: str) -> bool:
    """FR-IAM-002 at sign-in (ADR-0080): whether one of the person's schools will ask for two-step.
    The same rule as the resolver (a privileged system role, or the membership's flag), plus open
    invitations to a privileged role: the person must be able to set it up before they can accept.
    No audit, IDs in and a yes or no out."""
    privileged = mfa_roles()
    with context_free_session() as session:
        active = repo.resolve_login(session, subject, issuer=staff_issuer())
        if any(
            privileged.intersection(i.role_keys)
            for i in repo.pending_invitations(session, subject, issuer=staff_issuer())
        ):
            return True
    for member in active:
        access = membership_access(member.tenant_id, member.user_id, member.membership_id)
        if access.mfa_required or any(r.is_system and r.key in privileged for r in access.roles):
            return True
    return False


@dataclass(frozen=True, slots=True)
class AccountSchool:
    """A school whose audit chain gets an account's events. Without a membership: the school an
    admin acted in, for someone who is not (or no longer) an active member there."""

    tenant_id: uuid.UUID
    user_id: uuid.UUID | None
    membership_id: uuid.UUID | None


def schools_of_account(subject: str, *, acted_in: uuid.UUID | None = None) -> list[AccountSchool]:
    """Where an account's events belong (FR-ACC-017): every school where the person is an active
    member; for someone who is in none yet, the one school whose invitation they have not answered
    (a school they have not accepted learns nothing while they have another one, DL-09); and the
    school the actor acted in. Schools that are gone are left out."""
    with context_free_session() as session:
        found = [
            AccountSchool(m.tenant_id, m.user_id, m.membership_id)
            for m in repo.resolve_login(session, subject, issuer=staff_issuer())
            if m.tenant_status in ("active", "suspended")
        ]
        if not found:
            waiting = repo.pending_invitations(session, subject, issuer=staff_issuer())
            user_id = repo.find_user_id_by_subject(session, subject, issuer=staff_issuer())
            if len(waiting) == 1:
                found = [AccountSchool(waiting[0].tenant_id, user_id, waiting[0].membership_id)]
    if acted_in is not None and acted_in not in {f.tenant_id for f in found}:
        with tenant_session(acted_in) as session, suppress(NotFound):
            tenancy.get_tenant(session)
            found.append(AccountSchool(acted_in, None, None))
    return found


def school_names_of(subject: str) -> list[str]:
    """Names and codes of the person's schools and of those that invited them, as words a new
    password may not contain (ADR-0075; never shown or logged)."""
    with context_free_session() as session:
        active = repo.resolve_login(session, subject, issuer=staff_issuer())
        names = [
            i.school_name for i in repo.pending_invitations(session, subject, issuer=staff_issuer())
        ]
    for member in active:
        with tenant_session(member.tenant_id, member.user_id) as session:
            tenant = tenancy.get_tenant(session)
            names += [tenant.name, tenant.code]
    return names


def login_memberships(subject: str, *, support: bool = False) -> list[LoginChoice]:
    """Active, unexpired memberships of the active user ``(issuer, subject)`` (FR-IAM-013).

    Staff principals (``support=False``) resolve in the staff issuer and never reach a
    ``platform_support`` membership. Support principals (ADR-0023) resolve in the operator
    issuer and reach ONLY unexpired memberships holding exactly ``platform_support``
    (``core.resolve_login`` filters; the authz resolver checks again)."""
    issuer = operator_issuer() if support else staff_issuer()
    with context_free_session() as session:
        return [
            LoginChoice(
                user_id=m.user_id,
                tenant_id=m.tenant_id,
                membership_id=m.membership_id,
                tenant_status=m.tenant_status,
            )
            for m in repo.resolve_login(session, subject, issuer=issuer, support_only=support)
        ]


def membership_access(
    tenant_id: uuid.UUID, user_id: uuid.UUID, membership_id: uuid.UUID
) -> MembershipAccess:
    """Roles (with their permissions), scopes and MFA flag of one membership; nothing unless it
    is active and unexpired (as ``repo.permission_keys_for_membership`` and sign-in)."""
    with tenant_session(tenant_id, user_id) as session:
        membership = repo.get_membership(session, membership_id)
        if (
            membership is None
            or membership.status != "active"
            or (
                membership.expires_at is not None
                and membership.expires_at <= dt.datetime.now(dt.UTC)
            )
        ):
            return MembershipAccess(roles=(), scopes=(), mfa_required=False)
        roles = repo.list_roles_for_membership(session, membership_id)
        perms = repo.role_permission_keys(session, [r.id for r in roles])
        return MembershipAccess(
            roles=tuple(
                RoleAccess(key=r.key, is_system=r.is_system, permissions=frozenset(perms[r.id]))
                for r in roles
            ),
            scopes=tuple(
                (s.scope_type, s.scope_ref)
                for s in repo.list_membership_scopes(session, membership_id)
            ),
            mfa_required=membership.mfa_required,
        )


def record_login_event(
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    membership_id: uuid.UUID,
    *,
    succeeded: bool,
    reason: str | None = None,
    request_id: str | None = None,
    session_id_present: bool = False,
    issuer_kind: str | None = None,
    lockout: SignInFailure | None = None,
) -> None:
    """Audit ``auth.login.succeeded`` / ``auth.login.denied`` in the school's own chain.

    ``issuer_kind`` = ``operator_support`` for SchoolOS support sign-ins (ADR-0023). A refusal
    that starts a sign-in lockout (``lockout.locked``) also writes ``auth.login.locked`` in the
    same transaction (FR-IAM-016, ADR-0075): codes and counts only."""
    with tenant_session(tenant_id, user_id) as session:
        summary: dict[str, Any] = {"membership_id": membership_id, "session": session_id_present}
        if reason:
            summary["reason"] = reason
        if issuer_kind:
            summary["issuer_kind"] = issuer_kind
        audit.record(
            session,
            action="auth.login.succeeded" if succeeded else "auth.login.denied",
            resource_type="membership",
            resource_id=membership_id,
            summary=summary,
            actor_type="user",
            actor_id=user_id,
            request_id=request_id or _request_id(),
        )
        if lockout is not None and lockout.locked is not None and not succeeded:
            audit.record(
                session,
                action="auth.login.locked",
                resource_type="membership",
                resource_id=membership_id,
                summary={
                    "membership_id": membership_id,
                    "scope": lockout.locked,
                    "failures": lockout.failures,
                    "retry_after_s": lockout.delay_s,
                    "reason": reason or "refused",
                },
                actor_type="user",
                actor_id=user_id,
                request_id=request_id or _request_id(),
            )
            for hook in LOCKED_HOOKS:
                hook(session, tenant_id, user_id, membership_id, "schoolos")
        if succeeded:
            repo.record_login(session, user_id)


def _set_context(session: Session, tenant_id: uuid.UUID | None, user_id: uuid.UUID | None) -> None:
    """Work in another school's context in this transaction (transaction-local ``set_config``,
    invariants 1 and 7); ``None, None`` ends it. What is pending belongs to the context before."""
    session.flush()
    session.execute(
        text("SELECT set_config('app.tenant_id', :t, true), set_config('app.user_id', :u, true)"),
        {"t": str(tenant_id or ""), "u": str(user_id or "")},
    )


def _audit_invitation(
    session: Session,
    action: str,
    membership_id: uuid.UUID,
    *,
    user_id: uuid.UUID | None,
    request_id: str | None,
) -> None:
    """What became of an invitation, in the inviting school's chain (the context is already that
    school's). ``user_id``: the invited person answered; without one SchoolOS ended it, and nothing
    says why or where."""
    audit.record(
        session,
        action=action,
        resource_type="membership",
        resource_id=membership_id,
        summary={"membership_id": membership_id},
        actor_type="user" if user_id is not None else "system",
        actor_id=user_id,
        request_id=request_id or _request_id(),
    )


@contextmanager
def invitations_elsewhere_end(
    session: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, ctx: UserContext | None = None
) -> Iterator[None]:
    """Around a new password, link or lost phone that this school gives a person of its own
    (FR-ACC-074): their unanswered invitations to other schools end in the same transaction, so
    whoever learns the new password cannot accept one with it. The person is locked already.

    On entering, an answer on its way is finished first: look at
    :func:`repository.open_membership_count` inside. The audit events in the other schools' chains
    come last, so their chains are held only for a moment."""
    ended = repo.withdraw_other_invitations(session, user_id)
    yield
    for other_school, membership_id in sorted(ended):
        _set_context(session, other_school, None)
        _audit_invitation(
            session,
            "membership.invitation_withdrawn",
            membership_id,
            user_id=None,
            request_id=_request_id(ctx),
        )
    if ended:
        _set_context(session, tenant_id, ctx.user_id if ctx is not None else None)


def accept_invitations(
    subject: str, *, issuer: str, request_id: str | None = None
) -> list[uuid.UUID]:
    """Sign-in acceptance (ADR-0019), narrowed by audit DL-09 (owner decision 2026-10-04).

    Only a **brand-new account's only invitation** is accepted here (the account was made by that
    invitation, e.g. a new school's owner); an invitation to an existing account waits for the
    person's explicit answer (:func:`respond_to_invitation`). ``subject`` and ``issuer`` MUST come
    from a verified access token; only the identity ``(issuer, subject)`` is involved (ADR-0023).
    Activation and the ``membership.invitation_accepted`` events share one transaction, each event
    in that school's own chain. Returns the school IDs.
    """
    accepted: list[uuid.UUID] = []
    with context_free_session() as session:
        for tenant_id, membership_id, user_id in repo.accept_invitations(
            session, subject, issuer=issuer
        ):
            _set_context(session, tenant_id, user_id)
            _audit_invitation(
                session,
                "membership.invitation_accepted",
                membership_id,
                user_id=user_id,
                request_id=request_id,
            )
            for hook in ACCEPTED_HOOKS:
                hook(session, tenant_id, user_id, membership_id)
            accepted.append(tenant_id)
        _set_context(session, None, None)
    return accepted


def list_invitations(subject: str, *, issuer: str) -> InvitationsOut:
    """The signed-in person's own open invitations, to accept or decline (DL-09). Only the
    school's name and the invited roles are shown; no audit event (a read of their own data)."""
    with context_free_session() as session:
        rows = repo.pending_invitations(session, subject, issuer=issuer)
    return InvitationsOut(
        data=[
            InvitationOut(
                membership_id=r.membership_id,
                tenant_id=r.tenant_id,
                school_name=r.school_name,
                roles=list(r.role_keys),
                invited_at=r.invited_at,
                expires_at=r.expires_at,
            )
            for r in rows
        ]
    )


def _invitation_gone() -> NotFound:
    return NotFound(
        "This invitation is no longer open. Ask the school to invite you again.",
        code="invitation_not_found",
    )


def respond_to_invitation(
    subject: str,
    *,
    issuer: str,
    membership_id: uuid.UUID,
    accept: bool,
    request_id: str | None = None,
) -> InvitationAnswerOut:
    """Accept or decline one of the signed-in person's own open invitations (DL-09, ADR-0023
    amendment). Anything else (someone else's, already answered, expired, school not active, or
    suspended and the invitation is not for the owner or principal: D67, ADR-0056) is
    404 ``invitation_not_found``. Audit, in the inviting school's chain and the same transaction:
    ``membership.invitation_accepted`` or ``membership.invitation_declined``.

    An invitation from before another school (or SchoolOS) gave this account a new password or took
    its authenticator off is never accepted (FR-ACC-075): it was withdrawn with that change, and if
    that half was lost it is withdrawn here. The row is held from the answer on, so a change that
    starts now waits for it and then sees a member."""
    with context_free_session() as session:
        row = repo.respond_to_invitation(
            session, subject, issuer=issuer, membership_id=membership_id, accept=accept
        )
        if row is None:
            raise _invitation_gone()
        tenant_id, answered, user_id = row
        _set_context(session, tenant_id, user_id)
        invited = repo.get_membership(session, answered)
        stale = (
            accept
            and invited is not None
            and accounts.handed_over_since(subject, invited.created_at, school=tenant_id)
        )
        if stale:
            repo.withdraw_invitation(session, answered)
        outcome = "withdrawn" if stale else "accepted" if accept else "declined"
        _audit_invitation(
            session,
            f"membership.invitation_{outcome}",
            answered,
            user_id=None if stale else user_id,
            request_id=request_id,
        )
        if accept and not stale:
            for hook in ACCEPTED_HOOKS:
                hook(session, tenant_id, user_id, answered)
        _set_context(session, None, None)
    if stale:
        raise _invitation_gone()
    return InvitationAnswerOut(
        tenant_id=tenant_id,
        membership_id=answered,
        status="active" if accept else "removed",
    )


# --- me ---------------------------------------------------------------------------------------


def school_choices(choices: Iterable[LoginChoice]) -> SchoolChoicesOut:
    """Schools the principal holds an active membership in (FR-IAM-013).

    Works before a school is chosen. Each school is read in its own ``tenant_session`` (RLS
    ``own_tenant``), so only schools the user belongs to are ever touched. No audit event:
    this is a read of the caller's own memberships.
    """
    out: list[SchoolChoiceOut] = []
    for choice in choices:
        with tenant_session(choice.tenant_id, choice.user_id) as session:
            tenant = tenancy.get_tenant(session)
        out.append(
            SchoolChoiceOut(
                tenant_id=tenant.id, code=tenant.code, name=tenant.name, status=choice.tenant_status
            )
        )
    return SchoolChoicesOut(data=sorted(out, key=lambda s: s.name))


def me(session: Session, ctx: UserContext, *, tenant_ids: Sequence[uuid.UUID]) -> MeOut:
    user = repo.get_user(session, ctx.user_id)
    if user is None:
        raise NotFound("User not found")
    scopes = [ScopeOut(type="school", ref=None)] if ctx.scopes.school else []
    scopes += [ScopeOut(type="class", ref=c) for c in sorted(ctx.scopes.class_ids, key=str)]
    scopes += [ScopeOut(type="section", ref=s) for s in sorted(ctx.scopes.section_ids, key=str)]
    settings = tenancy.session_settings(session)
    return MeOut(
        user_id=ctx.user_id,
        tenant_id=ctx.tenant_id,
        membership_id=ctx.membership_id,
        display_name=user.display_name,
        preferred_language=output_language(user.preferred_language),  # ADR-0036
        roles=sorted(ctx.roles),
        permissions=sorted(ctx.permissions),
        scoped_permissions=[] if ctx.scopes.school else sorted(ctx.scoped_permissions),
        scopes=scopes,
        mfa=ctx.mfa,
        tenant_ids=sorted(set(tenant_ids), key=str),
        tenant_status=ctx.tenant_status,
        settings=SessionSettingsOut(
            idle_timeout_minutes=settings.idle_timeout_minutes,
            date_format=settings.date_format,
            languages=list(settings.languages),
            privacy_contact=(
                PrivacyContactOut(
                    name=settings.privacy_contact.name,
                    phone=settings.privacy_contact.phone,
                    email=settings.privacy_contact.email,
                )
                if settings.privacy_contact is not None
                else None
            ),
        ),
    )


def me_in_tenant(ctx: UserContext, *, tenant_ids: Sequence[uuid.UUID]) -> MeOut:
    """:func:`me` in its own transaction (used right after switching the active school)."""
    with tenant_session(ctx.tenant_id, ctx.user_id) as session:
        return me(session, ctx, tenant_ids=tenant_ids)


# --- users (user.manage) ------------------------------------------------------------------------


def list_users(
    session: Session, *, limit: int, after: uuid.UUID | None = None
) -> tuple[list[UserOut], uuid.UUID | None]:
    """Staff of this school ordered by invite time; returns (page, cursor of the last item)."""
    memberships = sorted(repo.list_memberships(session), key=lambda m: (m.created_at, str(m.id)))
    if after is not None:
        ids = [m.id for m in memberships]
        if after not in ids:
            raise ValidationFailed(
                [{"field": "cursor", "code": "invalid", "message_key": "errors.invalid"}]
            )
        memberships = memberships[ids.index(after) + 1 :]
    page = memberships[:limit]
    more = len(memberships) > limit
    return [_user_out(session, m) for m in page], (page[-1].id if more and page else None)


def member_display_names(
    session: Session, membership_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Display names of this school's members, for showing who did something (e.g. who
    requested an export). Unknown ids are left out. No permission check: callers show names
    only next to records the caller may already see."""
    return repo.display_names(session, sorted(set(membership_ids)))


def is_active_member(session: Session, membership_id: uuid.UUID) -> bool:
    """Whether ``membership_id`` is an active, unexpired member of this school (e.g. the maker of
    a request waiting for approval, who may have left since; audit 2026-10-05). No permission
    check: IDs in, a yes or no out."""
    membership = repo.get_membership(session, membership_id)
    if membership is None or membership.status != "active":
        return False
    return membership.expires_at is None or membership.expires_at > dt.datetime.now(dt.UTC)


def member_statuses(
    session: Session, membership_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, MembershipStatus]:
    """Membership id -> status, of this school's members (RLS). No permission check: the staff
    register shows whether a linked sign-in has been used."""
    return {
        m.id: cast(MembershipStatus, m.status)
        for m in repo.list_memberships(session)
        if m.id in set(membership_ids)
    }


def members_for_users(
    session: Session, user_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, tuple[uuid.UUID, str]]:
    """User id -> (membership id, display name) of this school's members, for showing who did
    something (e.g. who uploaded a document). Unknown ids are left out. No permission check and
    no contact details: callers show them only next to records the caller may already see."""
    return repo.members_by_user(session, sorted(set(user_ids)))


def user_id_for_membership(session: Session, membership_id: uuid.UUID) -> uuid.UUID | None:
    """The user (account) id behind a membership of this school, or ``None`` when the
    membership is not this school's (RLS). For modules whose rows are keyed by user id that
    report on or erase a staff member's data (R3-1A, FR-DPDP-009). No permission check."""
    membership = repo.get_membership(session, membership_id)
    return membership.user_id if membership is not None else None


def get_user(session: Session, user_id: uuid.UUID) -> UserOut:
    return _user_out(session, membership_for_user(session, user_id))


def unlock_sign_in(
    session: Session,
    ctx: UserContext,
    user_id: uuid.UUID,
    *,
    spend: Callable[[str], None],
    clear: Callable[[str], bool],
    clear_password: Callable[[list[str]], bool] = lambda _: False,
) -> SignInUnlockOut:
    """FR-IAM-017 (ADR-0075): an office admin clears a colleague's SchoolOS sign-in lockout.

    The member must belong to this school (RLS; another school's member is 404) and be within
    the caller's reach, as for suspending them (FR-IAM-032, :func:`guard_status_reach`: an
    office admin does not unlock an owner, a principal or another office admin; 403
    ``role_not_grantable``). Nobody unlocks themselves (409 ``own_account``), a removed member
    (409 ``invalid_state``) or a person of another school who has not accepted the invitation
    (409 ``invitation_needs_consent``; DL-09: ``was_locked`` would tell this school about their
    sign-ins). A school is never shut out: a wait ends by itself, after at most
    ``auth_failures.subject.max_delay_s`` (30 minutes). What does not end by itself, and not here:
    100 wrong passwords in a row (FR-ACC-023); a new password does.

    ``spend`` raises when this person's waits were ended too often today (FR-ACC-077): it counts
    also when nothing was locked, because the counts start again from zero either way. ``clear``
    takes the person's rate-limit partition (:func:`app.core.ratelimit.principal_key`, a hash
    of the identity, never the subject itself) and returns whether a lockout was active.
    ``clear_password`` does the same for the wait after wrong passwords (ADR-0080): it takes the
    partitions of the names the person signs in with (keyed hashes).
    Audit ``auth.login.unlocked`` in the same transaction, IDs only."""
    membership = membership_for_user(session, user_id)
    user = repo.get_user(session, membership.user_id)
    if user is None:  # pragma: no cover - RLS shows users with a membership here
        raise NotFound("User not found")
    issuer = user.idp_issuer or staff_issuer()
    kind = "support" if issuer != staff_issuer() and issuer == operator_issuer() else "user"
    if membership.status == "removed":
        raise Conflict("This user has been removed.", code="invalid_state")
    guard_not_own(ctx, user_id)
    guard_status_reach(session, ctx, membership)
    if contact_hidden(membership, (repo.user_membership_count(session, user.id) or 0) > 1):
        raise Conflict(
            "This person has not accepted the invitation yet, so this school cannot unlock "
            "their sign-in.",
            code="invitation_needs_consent",
        )
    person = ratelimit.principal_key(kind, issuer, user.idp_subject)
    spend(person)
    was_locked = clear(person)
    was_locked = clear_password(accounts.sign_in_lock_partitions(user.idp_subject)) or was_locked
    audit.record(
        session,
        action="auth.login.unlocked",
        resource_type="membership",
        resource_id=membership.id,
        summary={"membership_id": membership.id, "was_locked": was_locked, "by": "office_admin"},
        actor_type="user",
        actor_id=ctx.user_id,
        request_id=_request_id(ctx),
    )
    return SignInUnlockOut(user_id=user.id, was_locked=was_locked)


def invite_user(
    session: Session, ctx: UserContext, data: InviteIn, *, notify: bool = True
) -> UserOut:
    """US-102: an ``invited`` membership with roles and scopes for a known account.

    Internal: the office adds people through ``people.create_person``, which makes or finds
    the account. ``notify=False`` queues no invitation e-mail.

    Roles must exist in this school; privileged roles need ``role.assign`` (see
    :func:`_guard_invite_roles`). Memberships with
    a time-bound role (``auditor_readonly``) expire after the role's TTL (07 §6.2); privileged
    roles set ``mfa_required`` (FR-IAM-002). Audit: ``user.invited``, ``membership.created``,
    ``membership.role_granted`` per role and ``membership.scope_added`` per scope.

    Somebody whose invitation SchoolOS withdrew is invited again in the same row (FR-ACC-074), with
    the new roles and classes only: ``membership.status_changed`` instead of ``created``.
    """
    roles = _roles_by_key(session, data.roles)
    _guard_invite_roles(session, ctx, roles.values(), [(s.type, s.ref) for s in data.scopes])
    _guard_invite_school_scope(session, ctx, data, roles.values())
    templates: Mapping[str, RoleDef] = system_roles()
    defs = [templates[k] for k in data.roles if k in templates and roles[k].is_system]
    ttls = [d.membership_ttl for d in defs if d.membership_ttl is not None]
    expires_at = dt.datetime.now(dt.UTC) + min(ttls) if ttls else None
    with _db_errors():
        user_id = repo.create_user_for_invite(
            session,
            subject=data.idp_subject,
            issuer=staff_issuer(),
            display_name=data.display_name,
            email=data.email,
            language=data.preferred_language,
        )
        had = repo.list_memberships_for_user(session, user_id)
        again = bool(had) and had[0].invitation_withdrawn_at is not None
        if had and not again and had[0].status == "removed":
            raise Conflict(
                "This person was removed from this school. Add them as a new person.",
                code="was_removed",
            )
        invitation: dict[str, Any] = {
            "expires_at": expires_at,
            "created_by": ctx.user_id,
            "mfa_required": any(d.mfa_required for d in defs),
            "invited_display_name": data.display_name,
        }
        membership = (
            repo.reopen_invitation(session, had[0].id, **invitation)
            if again
            else repo.create_membership(session, user_id=user_id, status="invited", **invitation)
            if not had
            else None
        )
        if membership is None:  # also when a colleague invited them again a moment ago
            raise Conflict("This person already has access to this school.", code="duplicate")
    _record(
        session,
        ctx,
        action="user.invited",
        resource_type="user",
        resource_id=user_id,
        summary={"membership_id": membership.id, "roles": list(data.roles)},
    )
    if again:
        _clear_access(session, membership.id)
        _record_reopened(session, ctx, membership)
    else:
        _record(
            session,
            ctx,
            action="membership.created",
            resource_type="membership",
            resource_id=membership.id,
            summary={"user_id": user_id, "status": "invited", "time_bound": expires_at is not None},
        )
    for key, role in roles.items():
        repo.add_membership_role(session, membership.id, role.id, granted_by=ctx.user_id)
        _record(
            session,
            ctx,
            action="membership.role_granted",
            resource_type="membership",
            resource_id=membership.id,
            summary={"role_key": key, "role_id": role.id},
        )
    _add_scopes(session, ctx, membership.id, data.scopes)
    cache.invalidate_on_commit(session, ctx.tenant_id, membership.id)
    if notify:
        for hook in INVITED_HOOKS:
            hook(session, ctx.tenant_id, user_id)
    return _user_out(session, membership)


def _clear_access(session: Session, membership_id: uuid.UUID) -> None:
    """Roles and classes of an invitation that ended unanswered: they never gave any access."""
    for role in repo.list_roles_for_membership(session, membership_id):
        repo.remove_membership_role(session, membership_id, role.id)
    for scope in repo.list_membership_scopes(session, membership_id):
        repo.remove_membership_scope(session, scope.id)


def _record_reopened(session: Session, ctx: UserContext | None, membership: Membership) -> None:
    _record(
        session,
        ctx,
        action="membership.status_changed",
        resource_type="membership",
        resource_id=membership.id,
        summary={"user_id": membership.user_id, "from": "removed", "to": "invited"},
    )


def reopen_owner_invitation(session: Session) -> Membership | None:
    """Open the first owner's withdrawn invitation again, for an operator's "send again"
    (FR-ACC-074): a school nobody has joined has nobody who could invite them. ``None``: there is
    none, or the school has somebody. The caller checks the account (:mod:`app.identity.people`)."""
    members = repo.list_memberships(session)
    if any(m.status != "removed" for m in members):
        return None
    keys = repo.role_keys_by_membership(session, [m.id for m in members])
    for member in members:
        if member.invitation_withdrawn_at is None or OWNER_ROLE not in keys.get(member.id, set()):
            continue
        reopened = repo.reopen_invitation(session, member.id)
        if reopened is not None:
            _record_reopened(session, None, reopened)
            return reopened
    return None


def activate_invited(session: Session, ctx: UserContext | None, membership: Membership) -> None:
    """Activate a new person's invitation by hand (ADR-0019), without their answer. The caller
    checked that no other school has a say. Audit: ``membership.status_changed``."""
    repo.set_membership_status(
        session, membership.id, status="active", expected_version=membership.version
    )
    _record(
        session,
        ctx,
        action="membership.status_changed",
        resource_type="membership",
        resource_id=membership.id,
        summary={"user_id": membership.user_id, "from": "invited", "to": "active"},
    )
    cache.invalidate_on_commit(session, membership.tenant_id, membership.id)


def set_membership_status(
    session: Session, ctx: UserContext, user_id: uuid.UUID, *, status: str, expected_version: int
) -> UserOut:
    """Activate, suspend or remove (FR-IAM-014). Audit: ``membership.status_changed``."""
    membership = membership_for_user(session, user_id)
    guard_not_breakglass(session, membership)
    if membership.version != expected_version:
        raise PreconditionFailed("This user was changed by someone else. Reload and try again.")
    previous = membership.status
    if status == previous:
        return _user_out(session, membership)
    if status not in _TRANSITIONS[previous]:
        raise Conflict(f"A {previous} user cannot be made {status}.", code="invalid_state")
    _guard_consent(session, membership, previous, status)
    if previous == "active":
        _guard_last_owner(session, membership)
    guard_not_own(ctx, user_id)
    guard_status_reach(session, ctx, membership)
    updated = repo.set_membership_status(
        session, membership.id, status=status, expected_version=expected_version
    )
    _record(
        session,
        ctx,
        action="membership.status_changed",
        resource_type="membership",
        resource_id=membership.id,
        summary={"user_id": user_id, "from": previous, "to": status},
    )
    _membership_ended(session, membership.id, status)
    cache.invalidate_on_commit(session, ctx.tenant_id, membership.id)
    return _user_out(session, updated)


def _membership_ended(session: Session, membership_id: uuid.UUID, status: str) -> None:
    """FR-TEN-014 (D96): a removed member is no longer anyone's class teacher (same
    transaction, audited by tenancy). A suspension keeps the link; readers skip inactive
    members."""
    if status == "removed":
        tenancy.clear_class_teacher(session, membership_id)


def _sync_account_on_commit(session: Session, subject: str, profile: Mapping[str, Any]) -> None:
    """The sign-in account keeps the same name and address (ADR-0080; a changed address is
    unconfirmed). After the commit: it is another role's transaction. A failure is logged and the
    next profile edit repeats it."""
    account_id = accounts.subject_id(subject)
    if account_id is None or not {"display_name", "email"} & set(profile):
        return

    def sync(_session: Session) -> None:
        try:
            accounts.set_profile(
                account_id,
                display_name=profile.get("display_name"),
                email=profile.get("email"),
                change_email="email" in profile,
            )
        except Exception as exc:
            log.error("identity.account.sync_failed", error_type=type(exc).__name__)

    event.listen(session, "after_commit", sync, once=True)


def _same(field: str, old: object, new: object) -> bool:
    if field == "email" and isinstance(old, str) and isinstance(new, str):
        return old.casefold() == new.casefold()  # citext: case-insensitive
    return old == new


def update_user(
    session: Session,
    ctx: UserContext,
    user_id: uuid.UUID,
    data: UserUpdateIn,
    *,
    expected_version: int,
) -> UserOut:
    """``PATCH /users/{id}`` (``user.manage``, step-up, ``If-Match`` on the membership version).

    ``status`` follows :func:`set_membership_status` (transitions, last owner). Profile fields
    (display name, email, language) change the person's account (visible only through their
    membership here, RLS ``users_in_tenant_update``); a removed member's profile is not edited
    (409 ``invalid_state``), and a profile shared with another school is not edited either
    (409 ``profile_shared``, ADR-0028; the whole request is refused). Nobody changes the status
    of their own membership (409 ``own_account``). Unchanged values are ignored; with nothing
    to change the member is returned as is. Editing another member's profile follows the status
    reach rule (403 ``role_not_grantable``, R-07). Otherwise the membership version is bumped once
    (the ETag changes).
    Audit: ``user.profile_updated`` with the changed field NAMES only (never values) and
    ``membership.status_changed`` {from, to}.
    """
    membership = membership_for_user(session, user_id)
    guard_not_breakglass(session, membership)
    if membership.version != expected_version:
        raise PreconditionFailed("This user was changed by someone else. Reload and try again.")
    user = repo.get_user(session, user_id)
    if user is None:  # pragma: no cover - RLS shows users with a membership here
        raise NotFound("User not found")
    fields = data.model_fields_set
    profile = {
        k: getattr(data, k)
        for k in PROFILE_FIELDS
        if k in fields and not _same(k, getattr(user, k), getattr(data, k))
    }
    previous = membership.status
    status = data.status if data.status is not None else previous
    if not profile and status == previous:
        return _user_out(session, membership)
    if profile and previous == "removed":
        raise Conflict("This user has been removed.", code="invalid_state")
    if status != previous:
        if status not in _TRANSITIONS[previous]:
            raise Conflict(f"A {previous} user cannot be made {status}.", code="invalid_state")
        _guard_consent(session, membership, previous, status)
        if previous == "active":
            _guard_last_owner(session, membership)
        guard_not_own(ctx, user_id)
        guard_status_reach(session, ctx, membership)
    if profile:
        if user_id != ctx.user_id:
            # R-07 (SEC-003): the email and name of a member outside the caller's reach
            # (owner, principal, office admin, custom roles) follow the status rule.
            guard_status_reach(session, ctx, membership)
        _guard_profile_not_shared(session, user_id)
        with _db_errors():
            repo.update_user_profile(
                session, user_id, expected_version=user.version, values=profile
            )
        _sync_account_on_commit(session, user.idp_subject, profile)
        _record(
            session,
            ctx,
            action="user.profile_updated",
            resource_type="user",
            resource_id=user_id,
            summary={"membership_id": membership.id, "fields": sorted(profile)},
        )
    updated = repo.set_membership_status(
        session, membership.id, status=status, expected_version=expected_version
    )
    if status != previous:
        _record(
            session,
            ctx,
            action="membership.status_changed",
            resource_type="membership",
            resource_id=membership.id,
            summary={"user_id": user_id, "from": previous, "to": status},
        )
        _membership_ended(session, membership.id, status)
        cache.invalidate_on_commit(session, ctx.tenant_id, membership.id)
    return _user_out(session, updated)


def set_roles(
    session: Session,
    ctx: UserContext,
    user_id: uuid.UUID,
    role_keys: Sequence[str],
    *,
    expected_version: int | None = None,
) -> UserOut:
    """Replace a member's roles (``role.assign``, step-up). Audit per granted/revoked role.

    An empty list is refused (422 ``roles_required``): suspend or remove the member instead.
    ``expected_version`` is the optional ``If-Match`` (412 when stale); the membership row is
    locked and its version moves on, so a stale list cannot restore a revoked role (A-17).
    """
    if not role_keys:
        raise RolesRequired(
            [{"field": "roles", "code": "roles_required", "message_key": "errors.roles_required"}],
            detail="A staff member needs at least one role. To stop their access, suspend or "
            "remove them instead.",
        )
    membership = membership_for_user(session, user_id)
    guard_not_breakglass(session, membership)
    if membership.status == "removed":
        raise Conflict("This user has been removed.", code="invalid_state")
    membership = repo.bump_membership_version(
        session, membership.id, expected_version=expected_version
    )
    wanted = _roles_by_key(session, role_keys)
    current = {r.key: r for r in repo.list_roles_for_membership(session, membership.id)}
    added = [wanted[k] for k in wanted if k not in current]
    revoked = [current[k] for k in current if k not in wanted]
    _guard_grantable(
        session, ctx, [*added, *revoked], _membership_scope_keys(session, membership.id)
    )
    if any(r.key == OWNER_ROLE for r in revoked):
        _guard_last_owner(session, membership)
    for role in added:
        repo.add_membership_role(session, membership.id, role.id, granted_by=ctx.user_id)
        _record(
            session,
            ctx,
            action="membership.role_granted",
            resource_type="membership",
            resource_id=membership.id,
            summary={"user_id": user_id, "role_key": role.key, "role_id": role.id},
        )
    for role in revoked:
        repo.remove_membership_role(session, membership.id, role.id)
        _record(
            session,
            ctx,
            action="membership.role_revoked",
            resource_type="membership",
            resource_id=membership.id,
            summary={"user_id": user_id, "role_key": role.key, "role_id": role.id},
        )
    membership = _start_time_bound_window(session, ctx, membership, added)
    membership = _end_time_bound_window(session, ctx, membership, revoked)
    if added or revoked:
        cache.invalidate_on_commit(session, ctx.tenant_id, membership.id)
    return _user_out(session, membership)


def _start_time_bound_window(
    session: Session, ctx: UserContext, membership: Membership, added: Sequence[Role]
) -> Membership:
    """A role with a membership TTL (``auditor_readonly``, docs/07 §6.2) is time-bound however it
    is given: adding it caps the membership's expiry at now + TTL, as an invitation does. An
    earlier expiry is kept; nothing is ever extended (audit 2026-10-05 A-02)."""
    templates = system_roles()
    ttls = [
        d.membership_ttl
        for r in added
        if r.is_system and (d := templates.get(r.key)) is not None and d.membership_ttl
    ]
    if not ttls:
        return membership
    ends = dt.datetime.now(dt.UTC) + min(ttls)
    if membership.expires_at is not None and membership.expires_at <= ends:
        return membership
    roles = repo.list_roles_for_membership(session, membership.id)
    if any(r.is_system and r.key == OWNER_ROLE for r in roles):
        _guard_last_owner(session, membership)
    return _set_expiry(session, ctx, membership, ends)


def _set_expiry(
    session: Session, ctx: UserContext, membership: Membership, ends: dt.datetime | None
) -> Membership:
    updated = repo.set_membership_expiry(session, membership.id, expires_at=ends)
    _record(
        session,
        ctx,
        action="membership.expiry_set",
        resource_type="membership",
        resource_id=membership.id,
        summary={
            "user_id": membership.user_id,
            "expires_at": ends.isoformat() if ends is not None else None,
        },
    )
    return updated


def _end_time_bound_window(
    session: Session, ctx: UserContext, membership: Membership, revoked: Sequence[Role]
) -> Membership:
    """The end date belongs to the time-bound role: it goes with the last one, or a wrong tick that
    was taken back at once would still shut the person out two weeks later, with no way to undo it
    (FR-QA5-011). While such a role is held, the date never moves."""
    templates = system_roles()

    def timed(role: Role) -> bool:
        template = templates.get(role.key) if role.is_system else None
        return template is not None and template.membership_ttl is not None

    if membership.expires_at is None or not any(timed(r) for r in revoked):
        return membership
    if any(timed(r) for r in repo.list_roles_for_membership(session, membership.id)):
        return membership
    return _set_expiry(session, ctx, membership, None)


def _add_scopes(
    session: Session, ctx: UserContext, membership_id: uuid.UUID, scopes: Iterable[ScopeIn]
) -> None:
    for scope in scopes:
        with _db_errors("scopes"):
            row = repo.add_membership_scope(session, membership_id, scope.type, scope.ref)
        _record(
            session,
            ctx,
            action="membership.scope_added",
            resource_type="membership",
            resource_id=membership_id,
            summary={"scope_id": row.id, "scope_type": scope.type, "scope_ref": scope.ref},
        )


def set_scopes(
    session: Session,
    ctx: UserContext,
    user_id: uuid.UUID,
    scopes: Sequence[ScopeIn],
    *,
    expected_version: int | None = None,
) -> UserOut:
    """Replace a member's class/section scopes (``role.assign``, step-up; FR-IAM-012).
    ``expected_version`` is the optional ``If-Match``, as for :func:`set_roles`.

    Scopes set the reach of every scoped grant the member holds, so changing them follows the
    :func:`set_roles` rule (SEC-003): the caller must hold every permission of every role the
    member has, for every class and section the member had or gets (FR-IAM-033; the owner
    reaches everyone); otherwise 403 ``role_not_grantable``."""
    membership = membership_for_user(session, user_id)
    guard_not_breakglass(session, membership)
    if membership.status == "removed":
        raise Conflict("This user has been removed.", code="invalid_state")
    membership = repo.bump_membership_version(
        session, membership.id, expected_version=expected_version
    )
    current = {
        (s.scope_type, s.scope_ref): s for s in repo.list_membership_scopes(session, membership.id)
    }
    wanted = {(s.type, s.ref): s for s in scopes}
    if current.keys() != wanted.keys():
        _guard_grantable(
            session,
            ctx,
            repo.list_roles_for_membership(session, membership.id),
            current.keys() | wanted.keys(),
        )
    for key, row in current.items():
        if key not in wanted:
            repo.remove_membership_scope(session, row.id)
            _record(
                session,
                ctx,
                action="membership.scope_removed",
                resource_type="membership",
                resource_id=membership.id,
                summary={"scope_id": row.id, "scope_type": key[0], "scope_ref": key[1]},
            )
    _add_scopes(session, ctx, membership.id, [s for k, s in wanted.items() if k not in current])
    if current.keys() != wanted.keys():
        cache.invalidate_on_commit(session, ctx.tenant_id, membership.id)
    return _user_out(session, membership)


# --- roles and permissions ----------------------------------------------------------------------


def _role_grantable(ctx: UserContext, role: Role, perms: Collection[str]) -> bool:
    """Whether ``ctx`` may give this role: the rules of :func:`_guard_invite_roles` and, for
    ``role.assign`` holders, :func:`_guard_grantable` (which implies the invite rule)."""
    if ctx.roles & assign_any_roles():
        return True
    wide = [p for p in perms if _grant_school_wide(role, p)]
    if ctx.has("role.assign"):
        if not set(perms) <= ctx.permissions:
            return False
        # FR-IAM-033: what the role grants school-wide is given only by a school-wide holder.
        return not wide or all(ctx.scope_for(p).school_wide for p in ("role.assign", *wide))
    if not role.is_system or role.key in mfa_roles() or _decides_more(ctx, role):
        return False
    return not wide or ctx.scope_for("user.manage").school_wide


def _role_scoped(role: Role, perms: Collection[str]) -> bool:
    """True when some permission of the role reaches only the member's scopes: the resolver
    treats a grant as school-wide only when roles.yaml grants it school-wide to that system
    role (``build_snapshot``); custom roles and extra grants are scoped."""
    return any(not _grant_school_wide(role, perm) for perm in perms)


def list_roles(session: Session, ctx: UserContext | None = None) -> list[RoleOut]:
    """Assignable roles; the break-glass ``platform_support`` role is never offered.

    ``grantable`` is computed for ``ctx`` (always False without a caller); ``scoped`` says
    whether the role's grants are limited to classes/sections.
    """
    roles = [r for r in repo.list_roles(session) if r.key != BREAKGLASS_ROLE]
    perms = repo.role_permission_keys(session, [r.id for r in roles])
    privileged = mfa_roles()
    return [
        RoleOut(
            id=r.id,
            key=r.key,
            name_en=r.name_en,
            name_te=telugu_text(r.name_te) or "",  # empty while Telugu is hidden (ADR-0036)
            is_system=r.is_system,
            permissions=sorted(perms[r.id]),
            grantable=ctx is not None and _role_grantable(ctx, r, perms[r.id]),
            scoped=_role_scoped(r, perms[r.id]),
            needs_mfa=r.is_system and r.key in privileged,
        )
        for r in roles
    ]


def staff_directory(session: Session, ctx: UserContext) -> list[StaffMemberOut]:
    """Staff who can be picked for a job such as class teacher: active or invited, unexpired
    members of this school with their display name and role keys only (no email, phone or
    sign-in details). Temporary support (break-glass) memberships are left out.

    Permission: ``tenant.structure.manage`` or ``user.manage`` reaching the whole school
    (a scoped grant of either is refused, 403). No step-up, no audit (a read of names staff
    already see next to records).
    """
    if not any(ctx.has(p) and ctx.scope_for(p).school_wide for p in DIRECTORY_PERMISSIONS):
        raise Forbidden()
    now = dt.datetime.now(dt.UTC)
    members = [
        m
        for m in repo.list_memberships(session)
        if m.status in ("active", "invited") and (m.expires_at is None or m.expires_at > now)
    ]
    ids = [m.id for m in members]
    names = repo.display_names(session, ids)
    roles = repo.role_keys_by_membership(session, ids)
    return [
        StaffMemberOut(
            membership_id=m.id,
            display_name=names[m.id],
            roles=sorted(roles.get(m.id, ())),
            status="invited" if m.status == "invited" else "active",
        )
        for m in members
        if m.id in names and BREAKGLASS_ROLE not in roles.get(m.id, ())
    ]


def active_members(session: Session) -> list[StaffMemberOut]:
    """Active, unexpired members of this school (display name and role keys only), without the
    break-glass support memberships: the people work can be assigned to (M4 task owners,
    FR-TASK-001). No permission check: the caller has checked its own (``task.manage`` or
    ``circular.review``); no contact or sign-in details are returned."""
    now = dt.datetime.now(dt.UTC)
    members = [
        m
        for m in repo.list_memberships(session)
        if m.status == "active" and (m.expires_at is None or m.expires_at > now)
    ]
    ids = [m.id for m in members]
    names = repo.display_names(session, ids)
    roles = repo.role_keys_by_membership(session, ids)
    return [
        StaffMemberOut(
            membership_id=m.id,
            display_name=names[m.id],
            roles=sorted(roles.get(m.id, ())),
            status="active",
        )
        for m in members
        if m.id in names and BREAKGLASS_ROLE not in roles.get(m.id, ())
    ]


def active_holders(session: Session, permission: str) -> list[uuid.UUID]:
    """Membership ids of this school's active, unexpired members whose roles grant
    ``permission`` (any scope), without break-glass support memberships: the people who could
    do a piece of work instead of the caller (e.g. a second reviewer of a verified answer,
    FR-KB-030). No permission check: a permission key in, membership ids out."""
    now = dt.datetime.now(dt.UTC)
    roles = repo.list_roles(session)
    perms = repo.role_permission_keys(session, [r.id for r in roles])
    granting = {r.key for r in roles if r.key != BREAKGLASS_ROLE and permission in perms[r.id]}
    if not granting:
        return []
    members = [
        m
        for m in repo.list_memberships(session, status="active")
        if m.expires_at is None or m.expires_at > now
    ]
    keys = repo.role_keys_by_membership(session, [m.id for m in members])
    return [
        m.id
        for m in members
        if BREAKGLASS_ROLE not in keys.get(m.id, set()) and granting & keys.get(m.id, set())
    ]


@dataclass(frozen=True, slots=True)
class StaffCounts:
    """School-level staff counts for the go-live checklist (FR-ONB-006): counts only."""

    active: int
    invited: int
    without_role: int


def staff_counts(session: Session) -> StaffCounts:
    """Active and invited (not yet accepted) members of this school, and how many of them hold
    no role yet; break-glass support memberships and expired ones are not counted. No
    permission check: counts only, never who."""
    now = dt.datetime.now(dt.UTC)
    members = [
        m
        for m in repo.list_memberships(session)
        if m.status in ("active", "invited") and (m.expires_at is None or m.expires_at > now)
    ]
    keys = repo.role_keys_by_membership(session, [m.id for m in members])
    staff = [m for m in members if BREAKGLASS_ROLE not in keys.get(m.id, set())]
    return StaffCounts(
        active=sum(1 for m in staff if m.status == "active"),
        invited=sum(1 for m in staff if m.status == "invited"),
        without_role=sum(1 for m in staff if not keys.get(m.id)),
    )


def list_permissions(session: Session) -> list[PermissionOut]:
    """The grantable tenant catalog (no platform or implicit permissions)."""
    implicit = implicit_permissions()
    return [
        PermissionOut(
            key=p.key, description=p.description, sensitivity=p.sensitivity, step_up=p.step_up
        )
        for p in repo.list_permissions(session)
        if not p.is_platform and p.key not in implicit
    ]


# --- break-glass support memberships (docs/07 §6.4, FR-OPS-004) ------------------------------


class BreakglassIdentityMissing(Conflict):
    """Emergency access without a school approver: the operator has no SchoolOS sign-in yet."""


def _ensure_breakglass_role(session: Session) -> Role:
    """The school's ``platform_support`` role, created from roles.yaml on first use."""
    template = breakglass_role()
    role = repo.get_role_by_key(session, BREAKGLASS_ROLE)
    if role is None:
        role = repo.create_role(
            session,
            key=BREAKGLASS_ROLE,
            name_en=template.name_en,
            name_te=template.name_te,
            is_system=True,
        )
        _record(
            session,
            None,
            action="role.created",
            resource_type="role",
            resource_id=role.id,
            summary={
                "role_key": BREAKGLASS_ROLE,
                "is_system": True,
                **permissions_summary(template.permission_keys),
            },
        )
    have = repo.role_permission_keys(session, [role.id])[role.id]
    for perm in sorted(template.permission_keys - have):
        repo.grant_role_permission(session, role.id, perm)
        _record(
            session,
            None,
            action="role.permission_granted",
            resource_type="role",
            resource_id=role.id,
            summary={"role_key": BREAKGLASS_ROLE, "permission": perm},
        )
    return role


def open_breakglass_membership(
    session: Session,
    ctx: UserContext | None,
    *,
    subject: str,
    issuer: str,
    display_name: str,
    email: str | None,
    expires_at: dt.datetime,
    scopes: Sequence[tuple[str, uuid.UUID | None]],
) -> tuple[uuid.UUID, uuid.UUID]:
    """Give an operator temporary, read-only ``platform_support`` access until ``expires_at``.

    ``ctx`` is the approving owner/principal (``breakglass.approve``, step-up). The operator's
    identity ``(issuer, subject)`` (operator pool, ADR-0023) is created or found with
    ``core.create_user_for_invite`` (the approver is the inviter), so no new definer function is
    needed. A staff account that happens to use the same subject is a different identity and
    is never given the membership: while the subject is taken by another issuer the approval
    fails with 409 ``breakglass_identity_conflict`` (fail closed). ``ctx=None`` is the emergency
    path (two operators confirmed, no school approver): only an existing identity of that
    operator can be used, else :class:`BreakglassIdentityMissing` (fail closed).

    Refuses self-approval and people who already hold ordinary access to this school. A past
    support membership of the same person is reopened (one membership per person and school).
    The membership holds only ``platform_support``, requires MFA, expires with the grant and
    carries ``scopes`` (the request scope). Audit: ``membership.breakglass_opened``.
    Returns (user_id, membership_id).
    """
    if ctx is not None:
        try:
            with _db_errors():
                user_id = repo.create_user_for_invite(
                    session,
                    subject=subject,
                    issuer=issuer,
                    display_name=display_name,
                    email=email,
                    language="en",
                )
        except Conflict as exc:
            raise Conflict(
                "SchoolOS support cannot be given access with this sign-in. "
                "Deny this request and ask SchoolOS support to contact you.",
                code="breakglass_identity_conflict",
            ) from exc
        if user_id == ctx.user_id:
            raise Forbidden("You cannot approve support access for yourself.", code="self_approval")
    else:
        found = repo.find_user_id_by_subject(session, subject, issuer=issuer)
        if found is None:
            raise BreakglassIdentityMissing(
                "The SchoolOS support person has no sign-in for schools yet.",
                code="breakglass_identity_missing",
            )
        user_id = found
    role = _ensure_breakglass_role(session)
    existing = repo.list_memberships_for_user(session, user_id)
    if existing:
        membership = existing[0]
        held = {r.key for r in repo.list_roles_for_membership(session, membership.id)}
        if held != {BREAKGLASS_ROLE}:
            raise Conflict(
                "This person already has access to this school; support access is not needed.",
                code="already_member",
            )
        membership = repo.set_membership_window(
            session, membership.id, status="active", expires_at=expires_at
        )
        for old in repo.list_membership_scopes(session, membership.id):
            repo.remove_membership_scope(session, old.id)
    else:
        with _db_errors():
            membership = repo.create_membership(
                session,
                user_id=user_id,
                status="active",
                expires_at=expires_at,
                created_by=ctx.user_id if ctx is not None else None,
                mfa_required=True,
            )
    granted_by = ctx.user_id if ctx is not None else None
    repo.add_membership_role(session, membership.id, role.id, granted_by=granted_by)
    for scope_type, ref in scopes:
        with _db_errors("scope"):
            repo.add_membership_scope(session, membership.id, scope_type, ref)
    _record(
        session,
        ctx,
        action="membership.breakglass_opened",
        resource_type="membership",
        resource_id=membership.id,
        summary={
            "user_id": user_id,
            "role_key": BREAKGLASS_ROLE,
            "via_breakglass": True,
            "scopes": [{"scope_type": t, "scope_ref": r} for t, r in scopes],
            "approved": ctx is not None,
        },
    )
    cache.invalidate_on_commit(session, membership.tenant_id, membership.id)
    return user_id, membership.id


def close_breakglass_membership(
    session: Session, ctx: UserContext | None, membership_id: uuid.UUID, *, reason: str
) -> None:
    """End a ``platform_support`` membership now (``reason``: revoked | expired).

    The membership is marked removed with ``expires_at`` no later than now, so sign-in
    resolution (``core.resolve_login``) refuses it immediately; the permission cache is dropped
    after commit. Audit: ``membership.breakglass_closed``. ``ctx=None`` for the expiry job.
    """
    membership = repo.get_membership(session, membership_id)
    if membership is None:
        raise NotFound("Membership not found")
    held = {r.key for r in repo.list_roles_for_membership(session, membership_id)}
    if held != {BREAKGLASS_ROLE}:
        raise Conflict("Only support access can be ended here.", code="not_breakglass")
    now = dt.datetime.now(dt.UTC)
    ends = min(membership.expires_at, now) if membership.expires_at is not None else now
    ends = max(ends, membership.created_at + dt.timedelta(microseconds=1))
    repo.set_membership_window(session, membership_id, status="removed", expires_at=ends)
    _record(
        session,
        ctx,
        action="membership.breakglass_closed",
        resource_type="membership",
        resource_id=membership_id,
        summary={"user_id": membership.user_id, "reason": reason, "via_breakglass": True},
    )
    cache.invalidate_on_commit(session, membership.tenant_id, membership_id)


# --- provisioning hook: clone system roles (FR-IAM-011) ---------------------------------------


def clone_system_roles(session: Session, tenant_id: uuid.UUID) -> None:
    """Create the 9 system roles and their permissions in a new school (idempotent).

    Runs inside the new tenant's ``tenant_session`` as ``sos_app`` (``POST_PROVISION_HOOKS``).
    Audit (actor system): ``role.created`` per new role (with its permission keys) and
    ``role.permission_granted`` for grants added to an existing system role on a retry.
    """
    catalog = permission_catalog()
    existing = {r.key: r for r in repo.list_roles(session)}
    for key, template in system_roles().items():
        wanted = sorted(template.permission_keys)
        if any(catalog[p].is_platform for p in wanted):  # pragma: no cover - catalog validated
            raise RuntimeError("platform permission in a system role template")
        role = existing.get(key)
        if role is None:
            role = repo.create_role(
                session, key=key, name_en=template.name_en, name_te=template.name_te, is_system=True
            )
            for perm in wanted:
                repo.grant_role_permission(session, role.id, perm)
            _record(
                session,
                None,
                action="role.created",
                resource_type="role",
                resource_id=role.id,
                summary={"role_key": key, "is_system": True, **permissions_summary(wanted)},
            )
            continue
        have = repo.role_permission_keys(session, [role.id])[role.id]
        for perm in wanted:
            if perm not in have:
                repo.grant_role_permission(session, role.id, perm)
                _record(
                    session,
                    None,
                    action="role.permission_granted",
                    resource_type="role",
                    resource_id=role.id,
                    summary={"role_key": key, "permission": perm},
                )
    cache.invalidate_on_commit(session, tenant_id)


# --- system-role sync for existing schools (ADR-0022; FR-IAM-011, SEC-003, SEC-007) ----------

SYSTEM_ROLE_SYNC_VIA = "system_role_sync"
PROTECTED_GRANTS_FILE = "protected_grants.yaml"
"""Versioned list of system-role grants ``--prune`` never removes (``app/authz``, next to
roles.yaml; ADR-0022 amendment 2026-09-27)."""


def parse_protected_grants(
    raw: Any, templates: Mapping[str, RoleDef], catalog: Mapping[str, PermissionDef]
) -> frozenset[tuple[str, str]]:
    """Validate ``protected_grants.yaml``: version 1, system roles, tenant permissions."""
    name = PROTECTED_GRANTS_FILE
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise CatalogError(f"{name}: expected a mapping with version: 1")
    section = raw.get("protected_grants")
    if not isinstance(section, dict) or not section:
        raise CatalogError(f"{name}: 'protected_grants' must be a non-empty mapping")
    pairs: set[tuple[str, str]] = set()
    for role_key, perms in section.items():
        if role_key not in templates:
            raise CatalogError(f"{name}: {role_key!r} is not a system role in roles.yaml")
        if not isinstance(perms, list) or not perms:
            raise CatalogError(f"{name}: {role_key} must list at least one permission")
        for perm in perms:
            pdef = catalog.get(perm) if isinstance(perm, str) else None
            if pdef is None or pdef.is_platform or pdef.implicit:
                raise CatalogError(f"{name}: {role_key} lists {perm!r}, not a tenant permission")
            pairs.add((role_key, perm))
    return frozenset(pairs)


@lru_cache(maxsize=1)
def protected_system_grants() -> frozenset[tuple[str, str]]:
    """(role key, permission) pairs the system-role sync never removes, even with prune.

    Removing one would lock a school out of administering itself (ADR-0022 amendment
    2026-09-27; FR-IAM-011, SEC-003).
    """
    text_ = resources.files("app.authz").joinpath(PROTECTED_GRANTS_FILE).read_text("utf-8")
    return parse_protected_grants(yaml.safe_load(text_), system_roles(), permission_catalog())


@dataclass(frozen=True, slots=True)
class SystemRoleSyncPlan:
    """What bringing one school's system roles in line with ``roles.yaml`` does (keys only).

    ``create_roles``: (role key, permission keys) for system roles missing in the school;
    ``add_grants`` / ``remove_grants``: (role key, permission key) pairs (removals only with
    prune); ``extra_grants``: grants roles.yaml no longer lists that are kept (no prune);
    ``protected_grants``: grants prune would remove but ``protected_grants.yaml`` protects
    (kept; a conflict, like ``conflicts``);
    ``update_names``: system roles whose display names differ from roles.yaml;
    ``conflicts``: roles.yaml keys held by a school's custom role (never touched);
    ``unknown_system_roles``: system roles roles.yaml no longer defines (never deleted).
    """

    tenant_id: uuid.UUID
    applied: bool
    prune: bool
    create_roles: tuple[tuple[str, tuple[str, ...]], ...] = ()
    add_grants: tuple[tuple[str, str], ...] = ()
    remove_grants: tuple[tuple[str, str], ...] = ()
    extra_grants: tuple[tuple[str, str], ...] = ()
    protected_grants: tuple[tuple[str, str], ...] = ()
    update_names: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    unknown_system_roles: tuple[str, ...] = ()

    @property
    def has_conflicts(self) -> bool:
        """True when something needs a person: a custom role on a system key, or a protected
        grant that prune was asked to remove."""
        return bool(self.conflicts or self.protected_grants)

    @property
    def pending(self) -> bool:
        """True when the school differs from roles.yaml in a way this run would change."""
        return bool(self.create_roles or self.add_grants or self.remove_grants or self.update_names)


def missing_catalog_permissions(*, engine: Engine | None = None) -> list[str]:
    """System-role grants in roles.yaml that ``core.permissions`` lacks (migration not applied).

    Reads only the global catalog (no tenant rows) in a ``context_free_session``.
    """
    wanted = {p for r in system_roles().values() for p in r.permission_keys}
    with context_free_session(engine=engine) as session:
        have = {p.key for p in repo.list_permissions(session)}
    return sorted(wanted - have)


def database_role(*, engine: Engine | None = None) -> repo.DatabaseRole:
    """The database role the app engine connects as, with its RLS-relevant attributes."""
    with context_free_session(engine=engine) as session:
        return repo.database_role(session)


def sync_system_roles(
    session: Session, tenant_id: uuid.UUID, *, apply: bool, prune: bool = False
) -> SystemRoleSyncPlan:
    """Bring one school's SYSTEM roles in line with ``roles.yaml`` (ADR-0022).

    Runs in that school's own ``tenant_session`` as ``sos_app`` (RLS applies; no definer
    function). Only roles with ``is_system`` whose key roles.yaml defines are touched: missing
    roles are created, missing grants added and display names updated; grants roles.yaml no
    longer lists are removed only with ``prune``, and never those in ``protected_grants.yaml``
    (the lockout guard: they are reported in ``protected_grants`` as a conflict and kept).
    Custom roles, the break-glass ``platform_support`` role and system roles roles.yaml no
    longer defines are never changed. Scope (school/scoped) and step-up are not stored per
    grant: the resolver reads them from roles.yaml and ``core.permissions`` at request time, so
    they need no reconciliation here.

    ``apply=False`` (dry run) makes the transaction read-only and writes nothing. With
    ``apply=True`` every change is audited in this transaction (actor ``system``, keys only):
    ``role.created``, ``role.permission_granted``, ``role.permission_revoked``, ``role.updated``,
    then one ``role.system_sync_applied`` with the counts. A school already in line gets no
    events (idempotent). Concurrent runs for one school are serialised by an advisory lock.
    """
    if repo.current_tenant_id(session) != tenant_id:
        raise RuntimeError("sync_system_roles needs the school's own tenant_session")
    if apply:
        repo.lock_system_role_sync(session, tenant_id)
    else:
        repo.set_transaction_read_only(session)
    templates = system_roles()
    catalog = permission_catalog()
    roles = repo.list_roles(session)
    by_key = {r.key: r for r in roles}
    grants = repo.role_permission_keys(session, [r.id for r in roles])

    create: list[tuple[str, tuple[str, ...]]] = []
    add: list[tuple[str, str]] = []
    extra: list[tuple[str, str]] = []
    names: list[str] = []
    conflicts: list[str] = []
    for key in sorted(templates):
        template = templates[key]
        wanted = sorted(template.permission_keys)
        if any(catalog[p].is_platform for p in wanted):  # pragma: no cover - catalog validated
            raise RuntimeError("platform permission in a system role template")
        role = by_key.get(key)
        if role is None:
            create.append((key, tuple(wanted)))
            continue
        if not role.is_system:
            conflicts.append(key)
            continue
        have = grants.get(role.id, set())
        add.extend((key, p) for p in wanted if p not in have)
        extra.extend((key, p) for p in sorted(have - template.permission_keys))
        if (role.name_en, role.name_te) != (template.name_en, template.name_te):
            names.append(key)
    unknown = sorted(
        r.key for r in roles if r.is_system and r.key not in templates and r.key != BREAKGLASS_ROLE
    )
    guarded = protected_system_grants()
    plan = SystemRoleSyncPlan(
        tenant_id=tenant_id,
        applied=False,
        prune=prune,
        create_roles=tuple(create),
        add_grants=tuple(add),
        remove_grants=tuple(g for g in extra if g not in guarded) if prune else (),
        extra_grants=() if prune else tuple(extra),
        protected_grants=tuple(g for g in extra if g in guarded) if prune else (),
        update_names=tuple(names),
        conflicts=tuple(conflicts),
        unknown_system_roles=tuple(unknown),
    )
    if not apply or not plan.pending:
        return plan
    _apply_system_role_plan(session, plan, by_key)
    cache.invalidate_on_commit(session, tenant_id)
    return replace(plan, applied=True)


def _apply_system_role_plan(
    session: Session, plan: SystemRoleSyncPlan, by_key: Mapping[str, Role]
) -> None:
    """Write ``plan`` with one audit event per change, then the per-school summary event."""
    templates = system_roles()
    tenant_id, prune = plan.tenant_id, plan.prune
    via = SYSTEM_ROLE_SYNC_VIA
    for key, perms in plan.create_roles:
        template = templates[key]
        role = repo.create_role(
            session, key=key, name_en=template.name_en, name_te=template.name_te, is_system=True
        )
        for perm in perms:
            repo.grant_role_permission(session, role.id, perm)
        _record(
            session,
            None,
            action="role.created",
            resource_type="role",
            resource_id=role.id,
            summary={
                "role_key": key,
                "is_system": True,
                **permissions_summary(perms),
                "via": via,
            },
        )
    for key, perm in plan.add_grants:
        role_id = by_key[key].id
        repo.grant_role_permission(session, role_id, perm)
        _record(
            session,
            None,
            action="role.permission_granted",
            resource_type="role",
            resource_id=role_id,
            summary={"role_key": key, "permission": perm, "via": via},
        )
    for key, perm in plan.remove_grants:
        role_id = by_key[key].id
        if repo.revoke_role_permission(session, role_id, perm):
            _record(
                session,
                None,
                action="role.permission_revoked",
                resource_type="role",
                resource_id=role_id,
                summary={"role_key": key, "permission": perm, "via": via},
            )
    for key in plan.update_names:
        template = templates[key]
        role_id = by_key[key].id
        repo.update_role_names(session, role_id, name_en=template.name_en, name_te=template.name_te)
        _record(
            session,
            None,
            action="role.updated",
            resource_type="role",
            resource_id=role_id,
            summary={"role_key": key, "fields": ["name_en", "name_te"], "via": via},
        )
    _record(
        session,
        None,
        action="role.system_sync_applied",
        resource_type="tenant",
        resource_id=tenant_id,
        summary={
            "roles_created": len(plan.create_roles),
            "grants_added": len(plan.add_grants),
            "grants_removed": len(plan.remove_grants),
            "grants_protected": len(plan.protected_grants),
            "roles_updated": len(plan.update_names),
            "prune": prune,
            "via": via,
        },
    )


def _register_hooks() -> None:
    if clone_system_roles not in tenancy.POST_PROVISION_HOOKS:
        tenancy.POST_PROVISION_HOOKS.append(clone_system_roles)


_register_hooks()


# --- offboarding purge (FR-PLT-005, ADR-0029) ------------------------------------------------

FORMER_STAFF_DISPLAY_NAME = "Former staff member"
"""Profile name left on a person whose only school was offboarded (ADR-0029)."""


def clear_sole_profiles(session: Session) -> int:
    """Offboarding prepare step (as ``sos_app``, before memberships go): clear the profile
    (name, email, phone, last sign-in) of each person whose ONLY membership is the current school
    (``core.user_membership_count``, ADR-0028). People who also work at another school keep their
    shared profile. Returns the number of profiles cleared. No audit here: the purge records
    ``tenant.data_purged`` with this count in the same transaction.

    Their sign-in account (password, authenticator, sessions, links; schema ``auth``, another role
    and transaction) is deleted first (ADR-0080; FR-ACC-020). Idempotent: when the purge is rolled
    back and tried again, the same people are found again."""
    for subject in repo.sole_member_subjects(session, issuer=staff_issuer()):
        account_id = accounts.subject_id(subject)
        if account_id is not None:
            accounts.delete_account(account_id, actor=accounts.SYSTEM)
    return repo.clear_sole_profiles(session, placeholder=FORMER_STAFF_DISPLAY_NAME)


# Memberships with their roles and scopes, the school's roles (profiles: prepare step).
# Registered with app.tenancy at import; the offboarding job counts them as sos_app and deletes
# them as sos_purger (children before parents) inside the school's tenant_session.
_PURGE = purging.PurgeTables(
    deleted=(
        "core.membership_scopes",
        "core.membership_roles",
        "core.memberships",
        "core.role_permissions",
        "core.roles",
    ),
)


def tenant_data_counts(session: Session) -> dict[str, int]:
    """Rows of the current school in this module's tables (offboarding inventory)."""
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    """Delete the current school's rows of this module (offboarding only: the database allows it
    only as ``sos_purger`` for a school in ``offboarding``)."""
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(
        name="identity",
        count=tenant_data_counts,
        purge=purge_tenant_data,
        prepare=clear_sole_profiles,
    )
)
