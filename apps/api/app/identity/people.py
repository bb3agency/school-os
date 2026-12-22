"""People of a school and how they sign in (ADR-0080 decisions 6 to 8; FR-ACC-060..079; SEC-003).

The office adds a person here and nobody ever types an id: the account (schema ``auth``) and the
membership (``core``) are made together, and the first password is answered once.

**One rule decides who may change how somebody signs in**, :func:`_manageable`: a new password, a
lost phone and "sign out everywhere" all start there. It holds until the caller's transaction ends,
so a second school that adds the person at the same moment waits, and then sees the result:

- the person is locked (``FOR UPDATE``), and a new membership's foreign key needs that row;
- the membership is locked, and so is every change of its roles.

An invitation from another school that nobody has answered is no hold on the person (FR-ACC-074): it
ends in the same transaction as the new password or the lost phone (:func:`_this_school_alone`).

Adding somebody who already has an account looks the other way round: the membership is written
first, and then :func:`accounts.check_ready_for_another_school` refuses a password or link that the
first school handed out and that nobody has used yet. What was handed out after the invitation is
looked at again when it is accepted (``service.respond_to_invitation``, FR-ACC-075).

The account lives under another database role, so it commits before the membership does. When the
membership does not commit, the account is deleted again (:func:`_undo_with`).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Final

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.errors import Conflict, DomainError, NotFound, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_logger
from app.identity import accounts, service
from app.identity import repository as repo
from app.identity.accounts import AccountInfo, Actor
from app.identity.models import Membership
from app.identity.schemas import (
    BatchRowOut,
    CredentialOut,
    Delivery,
    InviteIn,
    NewPersonIn,
    PeopleBatchOut,
    PersonIn,
    PersonOut,
    SignedOutOut,
    SignInNameOut,
    SignInStatusOut,
    TwoStepResetOut,
    UserOut,
)
from app.tenancy import service as tenancy

log = get_logger(__name__)

StaffLink = Callable[[Session, UserContext, uuid.UUID, uuid.UUID], object]
STAFF_LINKS: list[StaffLink] = []
"""``link(session, ctx, staff_id, membership_id)``: the staff register notes whose sign-in this is,
in the same transaction (``app.staff`` registers it; it checks its own permission and switch)."""

INVITATION_DAYS: Final = 30
"""An invitation can be answered this long (``core.accept_invitations``, migration 0078)."""
_TRIES: Final = 4


def _actor(ctx: UserContext) -> Actor:
    return Actor("admin", ctx.user_id, ctx.tenant_id, ctx.request_id)


def _suffix(session: Session) -> str:
    return accounts.school_suffix(tenancy.get_tenant(session).code)


def _invalid(field: str, code: str, detail: str) -> ValidationFailed:
    return ValidationFailed(
        [{"field": field, "code": code, "message_key": f"errors.{code}"}], detail=detail
    )


# --- adding ---------------------------------------------------------------------------------------


def suggest_sign_in_name(session: Session, display_name: str) -> SignInNameOut:
    """A free sign-in name for a new person, and whether the school already has someone called that
    (``user.manage``). It only ever offers this school's names, so it says nothing about others."""
    code = tenancy.get_tenant(session).code
    return SignInNameOut(
        sign_in_name=accounts.suggest_sign_in_name(display_name, code),
        suffix=accounts.school_suffix(code),
        same_name=repo.name_in_use(session, display_name),
        email_enabled=get_settings().email_enabled,
    )


def create_person(session: Session, ctx: UserContext, data: PersonIn) -> PersonOut:
    """``POST /users``: US-102, FR-ACC-060..062. Role rules: :func:`service.invite_user`."""
    if data.existing_sign_in_name is not None:
        return _add_existing(session, ctx, data, data.existing_sign_in_name)
    if data.delivery == "email_link":
        _check_email_link(data.email)
    user, credential = _add_new(session, ctx, data, email=data.email, delivery=data.delivery)
    return PersonOut(**user.model_dump(), credential=credential)


def _check_email_link(email: str | None) -> None:
    if not email:
        raise _invalid("email", "email_missing", "A link needs an e-mail address.")
    if not get_settings().email_enabled:
        raise Conflict("E-mail is not switched on.", code="email_disabled")


def _invitation(data: NewPersonIn, subject: str, email: str | None) -> InviteIn:
    return InviteIn(
        idp_subject=subject,
        display_name=data.display_name,
        email=email,
        preferred_language=data.preferred_language if isinstance(data, PersonIn) else "en",
        roles=data.roles,
        scopes=data.scopes,
    )


def _link_staff(
    session: Session, ctx: UserContext, data: NewPersonIn, membership_id: uuid.UUID
) -> None:
    if data.staff_id is not None:
        for link in STAFF_LINKS:
            link(session, ctx, data.staff_id, membership_id)


def _add_new(
    session: Session,
    ctx: UserContext,
    data: NewPersonIn,
    *,
    email: str | None,
    delivery: Delivery,
) -> tuple[UserOut, CredentialOut]:
    suffix = _suffix(session)
    if data.sign_in_name is not None and not data.sign_in_name.endswith(suffix):
        raise _invalid(
            "sign_in_name",
            "sign_in_name_suffix",
            f"Sign-in names of this school end in {suffix}",
        )
    account_id, actor = new_id(), _actor(ctx)
    # First everything that may be refused (roles, classes, the staff register), then the account.
    user = service.invite_user(
        session,
        ctx,
        _invitation(data, str(account_id), email),
        notify=delivery != "email_link",  # the set-up link is their invitation
    )
    _link_staff(session, ctx, data, user.membership_id)
    _undo_with(session, account_id, actor)
    name = make_account(
        account_id,
        display_name=data.display_name,
        school_code=tenancy.get_tenant(session).code,
        sign_in_name=data.sign_in_name,
        email=email,
        actor=actor,
    )
    credential = first_credential(account_id, delivery, actor, name)
    return user.model_copy(update={"sign_in_name": name}), credential


def _undo_with(session: Session, account_id: uuid.UUID, actor: Actor) -> None:
    """Delete the account when the caller's transaction does not commit. A savepoint that is rolled
    back or released on the way decides nothing."""
    settled = False

    def committed(of: Session) -> None:
        nonlocal settled
        settled = settled or not of.in_nested_transaction()

    def undo(of: Session) -> None:
        nonlocal settled
        if settled or of.in_nested_transaction():
            return
        settled = True
        try:
            accounts.delete_account(account_id, actor=actor)
        except Exception as exc:  # the refusal itself is what the caller must hear
            log.error("identity.account.undo_failed", error_type=type(exc).__name__)

    event.listen(session, "after_commit", committed)
    event.listen(session, "after_rollback", undo)


def make_account(
    account_id: uuid.UUID,
    *,
    display_name: str,
    school_code: str,
    sign_in_name: str | None,
    email: str | None,
    actor: Actor,
) -> str:
    """A staff account under an id the caller already used for the membership. Returns its sign-in
    name: the one asked for (409 ``sign_in_name_taken``), or a free one."""
    tries = 1 if sign_in_name is not None else _TRIES
    while True:
        tries -= 1
        name = sign_in_name or accounts.suggest_sign_in_name(display_name, school_code)
        try:
            accounts.create_account(
                realm="staff",
                display_name=display_name,
                actor=actor,
                sign_in_name=name,
                email=email,
                account_id=account_id,
            )
        except Conflict as exc:
            if exc.code != "sign_in_name_taken" or tries == 0:
                raise
            continue  # somebody took the suggestion a moment ago
        return name


def _given(name: str, password: str | None, until: dt.datetime) -> CredentialOut:
    return CredentialOut(
        sign_in_name=name,
        one_time_password=password,
        expires_at=until,
        sign_in_url=f"{get_settings().app_origin}/sign-in",
    )


def first_credential(
    account_id: uuid.UUID, delivery: Delivery, actor: Actor, sign_in_name: str
) -> CredentialOut:
    """A one-time password, answered once, or a set-up link to the account's address."""
    if delivery == "email_link":
        until = accounts.send_setup_link(account_id, actor=actor)
        return _given(sign_in_name, None, until)
    issued = accounts.issue_one_time_password(account_id, actor=actor)
    return _given(issued.sign_in_name, issued.password, issued.expires_at)


def existing_account(sign_in_name: str, *, own_password: bool = False) -> AccountInfo:
    """The account somebody already uses (404 ``sign_in_not_found``; also a switched-off one).
    With ``own_password``, for a caller that must say no before it writes anything (provisioning a
    school, FR-DDA-225): also 409 ``sign_in_not_set_up``."""
    found = accounts.account_by_sign_in_name(sign_in_name)
    if found is None or found.realm != "staff" or found.status != "active":
        raise NotFound(
            "No SchoolOS sign-in has this name. Check the spelling with the person.",
            code="sign_in_not_found",
        )
    if own_password:
        accounts.check_has_own_password(found.id)
    return found


def _add_existing(
    session: Session, ctx: UserContext, data: PersonIn, sign_in_name: str
) -> PersonOut:
    """Somebody who already works in another school keeps their sign-in and answers the invitation
    themselves (audit DL-09). The answer is the same whatever schools they have, and shows only what
    this office typed."""
    found = existing_account(sign_in_name)
    user = service.invite_user(session, ctx, _invitation(data, found.subject, None))
    _link_staff(session, ctx, data, user.membership_id)
    accounts.check_ready_for_another_school(found.id)
    return PersonOut(**user.model_dump())


def reopen_owner_invitation(session: Session) -> bool:
    """The owner of a school nobody has joined yet, whose invitation ended because another school
    gave them a new password: the operator's "send again" opens it again, once they have chosen a
    password of their own (FR-ACC-074)."""
    try:
        with session.begin_nested():
            reopened = service.reopen_owner_invitation(session)
            if reopened is None:
                return False
            subject = repo.subjects_of(session, [reopened.user_id], issuer=service.staff_issuer())
            join_existing(subject.get(reopened.user_id, ""))
    except Conflict as waiting:
        log.info("identity.owner_invitation.not_reopened", error_code=waiting.code)
        return False
    return True


def join_existing(subject: str) -> None:
    """A new school's owner who already has a sign-in (their invitation is written in the caller's
    open transaction): the same check as for anybody who joins a second school."""
    account_id = accounts.subject_id(subject)
    if account_id is not None:
        accounts.check_ready_for_another_school(account_id)


def create_people(ctx: UserContext, people: Sequence[NewPersonIn]) -> PeopleBatchOut:
    """``POST /users/batch`` (FR-ACC-064): each person in their own transaction, so one refusal does
    not undo the others. Somebody whose name the school already has is refused (``name_in_use``):
    that also makes it safe to send a list again after a lost answer."""
    return PeopleBatchOut(results=[_batch_row(ctx, person) for person in people])


def _batch_row(ctx: UserContext, person: NewPersonIn) -> BatchRowOut:
    try:
        with tenant_session(ctx.tenant_id, ctx.user_id) as session:
            if repo.name_in_use(session, person.display_name):
                raise Conflict("The school already has this name.", code="name_in_use")
            user, credential = _add_new(
                session, ctx, person, email=None, delivery="one_time_password"
            )
    except ValidationFailed as exc:
        code = str(exc.errors[0]["code"]) if exc.errors else exc.code
    except DomainError as exc:
        code = exc.code
    except Exception as exc:  # the people already added must reach the office with their passwords
        log.error("identity.people.batch_row_failed", error_type=type(exc).__name__)
        code = "failed"
    else:
        return BatchRowOut(display_name=person.display_name, user=user, credential=credential)
    return BatchRowOut(display_name=person.display_name, user=None, code=code)


# --- names for the lists --------------------------------------------------------------------------


def with_sign_in_names(session: Session, users: Sequence[UserOut]) -> list[UserOut]:
    """Add the sign-in names this school made. One made elsewhere ends in another school's code, and
    a school never learns where else somebody works (ADR-0028)."""
    subjects = repo.subjects_of(session, [u.id for u in users], issuer=service.staff_issuer())
    names = accounts.sign_in_names(subjects.values())
    suffix = _suffix(session)

    def shown(user: UserOut) -> str | None:
        name = names.get(subjects.get(user.id, ""))
        return name if name is not None and name.endswith(suffix) else None

    return [u.model_copy(update={"sign_in_name": shown(u)}) for u in users]


# --- changing how somebody signs in ---------------------------------------------------------------


def _manageable(
    session: Session, ctx: UserContext, user_id: uuid.UUID, *, lock: bool = True
) -> tuple[Membership, AccountInfo]:
    """ADR-0080 decision 8, the one place: whether the caller may change how this person signs in.

    404 not of this school; 409 ``own_account`` (one's own: Your account), ``invalid_state``
    (removed), ``breakglass_membership`` (SchoolOS support); 403 ``role_not_grantable`` (more access
    than the caller may give; FR-IAM-032); 409 ``invitation_needs_consent`` (has another school and
    has not accepted this one), ``works_elsewhere`` (a member of another school too, having
    accepted; an open invitation elsewhere is no reason),
    ``no_sign_in``, ``account_disabled``. Step-up and ``user.manage`` are the route's."""
    membership: Membership | None = service.membership_for_user(session, user_id)
    service.guard_not_own(ctx, user_id)
    visible = True
    if lock and membership is not None:
        visible = repo.lock_person(session, user_id)
        membership = repo.lock_membership(session, membership.id)
    if membership is None:  # pragma: no cover - one membership is never deleted alone
        raise NotFound("User not found")
    if membership.status == "removed":
        raise Conflict("This user has been removed.", code="invalid_state")
    service.guard_not_breakglass(session, membership)
    service.guard_status_reach(session, ctx, membership)
    shared = (repo.user_membership_count(session, user_id) or 0) > 1
    if service.contact_hidden(membership, shared) or not visible:
        raise Conflict(
            "This person already had a SchoolOS sign-in, so only they can change it. They will see "
            "your invitation when they sign in.",
            code="invitation_needs_consent",
        )
    _guard_alone(session, user_id)
    subject = repo.subjects_of(session, [user_id], issuer=service.staff_issuer()).get(user_id)
    account = accounts.account_for_subject(subject) if subject is not None else None
    if account is None or account.realm != "staff":
        raise Conflict("This person has no SchoolOS sign-in.", code="no_sign_in")
    if account.status != "active":
        raise Conflict("This sign-in is switched off by SchoolOS.", code="account_disabled")
    return membership, account


def _guard_alone(session: Session, user_id: uuid.UUID) -> None:
    if repo.open_membership_count(session, user_id) != 1:
        raise Conflict(
            "This person also works at another school on SchoolOS, so one school cannot change how "
            "they sign in. They can use 'Forgot your password?' with their e-mail, or you can ask "
            "SchoolOS support.",
            code="works_elsewhere",
        )


@contextmanager
def _this_school_alone(session: Session, ctx: UserContext, user_id: uuid.UUID) -> Iterator[None]:
    """After :func:`_manageable`, around the change itself: unanswered invitations elsewhere end
    with it. One that was being accepted at this moment is a membership now, and refuses it."""
    with service.invitations_elsewhere_end(session, ctx.tenant_id, user_id, ctx):
        _guard_alone(session, user_id)
        yield


def sign_in_status(session: Session, ctx: UserContext, user_id: uuid.UUID) -> SignInStatusOut:
    """``GET /users/{id}/sign-in`` (FR-ACC-066): for the person's page, with the reason when nothing
    may be changed. No facts about somebody who works elsewhere or has not accepted."""
    service.membership_for_user(session, user_id)  # 404
    try:
        _, account = _manageable(session, ctx, user_id, lock=False)
    except DomainError as refused:
        return SignInStatusOut(
            password=None,
            one_time_until=None,
            two_step=None,
            can_change=False,
            reason=refused.code,
            email_link=False,
        )
    waiting = account.one_time_until
    user = repo.get_user(session, user_id)
    shown = (user.email if user is not None else None) or ""
    return SignInStatusOut(
        password="own" if account.has_password else "one_time" if waiting else "none",
        one_time_until=waiting,
        two_step=account.two_step,
        can_change=True,
        reason=None,
        email_link=account.email is not None and get_settings().email_enabled,
        email_shown=(account.email or "").casefold() == shown.casefold(),
    )


def reset_password(
    session: Session, ctx: UserContext, user_id: uuid.UUID, delivery: Delivery
) -> CredentialOut:
    """A new one-time password (the old password stops at once), or a link to the person's e-mail
    (the old one works until it is used). FR-ACC-067. ``auth.events`` carries it to the school's
    audit chain and the notices to the person and the owners (FR-ACC-017, FR-ACC-019)."""
    membership, account = _manageable(session, ctx, user_id)
    actor, name = _actor(ctx), account.sign_in_name or ""
    if delivery == "email_link":
        _check_email_link(account.email)
    with _this_school_alone(session, ctx, user_id):
        if delivery == "email_link":
            until = accounts.send_setup_link(
                account.id, actor=actor, purpose="reset" if account.has_password else "setup"
            )
            credential = _given(name, None, until)
        else:
            credential = first_credential(account.id, delivery, actor, name)
    _keep_open(session, ctx, membership, credential.expires_at)
    return credential


def _keep_open(
    session: Session, ctx: UserContext | None, membership: Membership, until: dt.datetime
) -> None:
    """A new password for somebody who never came in: their invitation must not end before it does,
    or it opens no school. Activating by hand is ADR-0019's way for new accounts."""
    ends = membership.created_at + dt.timedelta(days=INVITATION_DAYS)
    if membership.status == "invited" and ends <= until:
        service.activate_invited(session, ctx, membership)


def reset_two_step(session: Session, ctx: UserContext, user_id: uuid.UUID) -> TwoStepResetOut:
    """A lost phone: the authenticator and recovery codes go, every session ends, and somebody whose
    role needs two-step sign-in sets it up again at the next one. FR-ACC-068."""
    _, account = _manageable(session, ctx, user_id)
    with _this_school_alone(session, ctx, user_id):
        was_on = accounts.reset_two_step(account.id, actor=_actor(ctx))
    return TwoStepResetOut(was_on=was_on)


def sign_out(session: Session, ctx: UserContext, user_id: uuid.UUID) -> SignedOutOut:
    """Sign the person out everywhere. FR-ACC-069."""
    _, account = _manageable(session, ctx, user_id)
    return SignedOutOut(sessions_ended=accounts.end_sessions(account.id, actor=_actor(ctx)))


# --- a school's first owner (control plane; FR-ACC-072) ------------------------------------------


def make_first_owner(
    session: Session,
    account_id: uuid.UUID,
    *,
    school_code: str,
    display_name: str,
    email: str | None,
    sign_in_name: str | None,
    delivery: Delivery,
    actor: Actor,
) -> CredentialOut:
    """The account of a new school's owner, under the id their invitation already carries.

    ``session`` is the provisioning transaction: when it does not commit, the account goes again. A
    chosen name that somebody took meanwhile becomes a free one, and a link without e-mail a
    one-time password: the answer says what it is, so a resumed provisioning is never stuck."""
    _undo_with(session, account_id, actor)

    def make(name: str | None) -> str:
        return make_account(
            account_id,
            display_name=display_name,
            school_code=school_code,
            sign_in_name=name,
            email=email,
            actor=actor,
        )

    try:
        name = make(sign_in_name)
    except Conflict as exc:
        if sign_in_name is None or exc.code != "sign_in_name_taken":
            raise
        name = make(None)
    if email is None or not get_settings().email_enabled:
        delivery = "one_time_password"
    return first_credential(account_id, delivery, actor, name)


def check_new_name(sign_in_name: str, school_code: str) -> None:
    """Refuse a name before a school is made for it: 422 ``sign_in_name_suffix`` /
    ``sign_in_name_invalid``, 409 ``sign_in_name_taken``."""
    suffix = accounts.school_suffix(school_code)
    if not sign_in_name.endswith(suffix):
        raise _invalid(
            "sign_in_name", "sign_in_name_suffix", f"Sign-in names of this school end in {suffix}"
        )
    if accounts.SIGN_IN_NAME.fullmatch(sign_in_name) is None:
        raise _invalid(
            "sign_in_name", "sign_in_name_invalid", "Use small letters, digits, dots and dashes."
        )
    if accounts.account_by_sign_in_name(sign_in_name) is not None:
        raise Conflict("This sign-in name is already used.", code="sign_in_name_taken")


def _waiting_owner(session: Session, tenant_id: uuid.UUID) -> tuple[Membership, AccountInfo]:
    """The owner SchoolOS invited, while nobody of the school has ever signed in. After that, nobody
    outside the school hands out its passwords (409 ``owner_signed_in``)."""
    signed_in = Conflict(
        "Somebody of this school has already signed in, so SchoolOS cannot make a new password for "
        "the owner here. The owner can use 'Forgot your password?'.",
        code="owner_signed_in",
    )
    members = [m for m in repo.list_memberships(session) if m.status != "removed"]
    keys = repo.role_keys_by_membership(session, [m.id for m in members])
    owners = [m for m in members if service.OWNER_ROLE in keys.get(m.id, set())]
    if len(members) != 1 or len(owners) != 1 or repo.anybody_signed_in(session):
        raise signed_in
    owner = owners[0]
    if (
        not repo.lock_person(session, owner.user_id)
        or repo.open_membership_count(session, owner.user_id) != 1
    ):
        raise signed_in
    subject = repo.subjects_of(session, [owner.user_id], issuer=service.staff_issuer())
    account = accounts.account_for_subject(subject.get(owner.user_id, ""))
    if account is None or account.has_password or account.last_sign_in_at is not None:
        raise signed_in
    log.info("identity.first_owner.renewed", tenant_id=str(tenant_id), membership_id=str(owner.id))
    return owner, account


def renew_first_owner(
    tenant_id: uuid.UUID, *, actor: Actor, delivery: Delivery = "one_time_password"
) -> CredentialOut:
    """A new one-time password or link for an owner who has not signed in yet (lost slip, expired
    password). Opens the school's own transaction; the caller audits in the platform chain."""
    with tenant_session(tenant_id) as session:
        owner, account = _waiting_owner(session, tenant_id)
        if delivery == "email_link":
            _check_email_link(account.email)
        credential = first_credential(account.id, delivery, actor, account.sign_in_name or "")
        _keep_open(session, None, owner, credential.expires_at)
    return credential


def resend_setup_link(session: Session, user_id: uuid.UUID) -> bool:
    """For somebody invited who has no password of their own yet: the set-up link again (the owner's
    invitation, sent again by an operator). ``False``: they have one, or no address."""
    subject = repo.subjects_of(session, [user_id], issuer=service.staff_issuer()).get(user_id)
    account = accounts.account_for_subject(subject) if subject is not None else None
    if account is None or account.has_password or account.email is None:
        return False
    if account.status != "active" or not get_settings().email_enabled:
        return False
    tenant = repo.current_tenant_id(session)
    accounts.send_setup_link(account.id, actor=Actor("system", tenant_id=tenant))
    return True


__all__ = [
    "INVITATION_DAYS",
    "STAFF_LINKS",
    "check_new_name",
    "create_people",
    "create_person",
    "existing_account",
    "first_credential",
    "join_existing",
    "make_account",
    "make_first_owner",
    "renew_first_owner",
    "reopen_owner_invitation",
    "resend_setup_link",
    "reset_password",
    "reset_two_step",
    "sign_in_status",
    "sign_out",
    "suggest_sign_in_name",
    "with_sign_in_names",
]
