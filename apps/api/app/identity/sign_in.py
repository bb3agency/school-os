"""Signing in, keeping a session and managing your own account (ADR-0080; FR-ACC-001..029; SEC-056).

**The steps of a sign-in.** Password, then (when an authenticator is on) its code, then (after a
one-time password) a password of your own, then (when a role needs two-step and there is none) the
authenticator's set-up, then a session. Between two steps the caller holds a **ticket**: 10
minutes, one step, bound to the account, dead once used or once anything it relied on changed
(password, two-step, status). No step can be skipped by another route: a reset or set-up link only
replaces the password step.

**Same answer, same time.** Unknown name, wrong password, switched-off account and expired one-time
password give one error, after one Argon2 check and the same reads; the wait after too many
attempts is counted per typed name, known or not. "Forgot password" answers before anything is
looked up.

**Locking.** Argon2 runs outside transactions. Every change then locks the account row and reads
again what it decided on, so a password changed in between, a second use of a ticket or link and a
code typed twice lose.

Nothing here logs, audits, returns or raises with a password, code, token, name or address.
"""

from __future__ import annotations

import datetime as dt
import os
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Final, Literal

from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import OPERATOR_AUDIENCE, STAFF_AUDIENCE, get_settings
from app.core.db import auth_session
from app.core.errors import (
    Conflict,
    DomainError,
    NotFound,
    StepUpRequired,
    Unauthenticated,
    ValidationFailed,
)
from app.core.ids import new_id
from app.core.logging import get_logger
from app.identity import accounts, ended_sessions, throttle, two_step
from app.identity import auth_repository as repo
from app.identity import service as identity
from app.identity.accounts import Actor
from app.identity.auth_config import auth_config
from app.identity.auth_keys import (
    SecretUnreadable,
    key_ring,
    make_token,
    open_secret,
    parse_token,
    seal_secret,
    signing_keys,
    token_matches,
)
from app.identity.auth_models import (
    Account,
    Authenticator,
    AuthSession,
    Credential,
    Link,
    LinkPurpose,
    Realm,
    Ticket,
    TicketStep,
)
from app.identity.ended_sessions import SessionEnded
from app.identity.hashing import StoredPassword, check_password, hash_password
from app.identity.password_screen import screen_password
from app.identity.principal import STEP_UP_MAX_AGE, Principal
from app.identity.throttle import Lockout

log = get_logger(__name__)

PendingStatus = Literal["mfa_required", "mfa_setup_required", "password_change_required"]
_STATUS: Final[dict[TicketStep, PendingStatus]] = {
    "mfa": "mfa_required",
    "mfa_setup": "mfa_setup_required",
    "password_first": "password_change_required",
}
_NO_ONE: Final = uuid.UUID(int=0)


@dataclass(frozen=True, slots=True)
class Tokens:
    access_token: str = field(repr=False)
    access_expires_at: dt.datetime
    refresh_token: str = field(repr=False)
    subject: str
    display_name: str = field(repr=False)
    auth_time: dt.datetime
    mfa: bool


@dataclass(frozen=True, slots=True)
class SignedIn:
    tokens: Tokens


@dataclass(frozen=True, slots=True)
class NextStep:
    status: PendingStatus
    ticket: str = field(repr=False)


Outcome = SignedIn | NextStep


@dataclass(frozen=True, slots=True)
class AuthenticatorSetup:
    secret: str = field(repr=False)
    otpauth_uri: str = field(repr=False)
    qr_svg: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class LinkInfo:
    purpose: LinkPurpose
    realm: Realm
    sign_in_name: str | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class OwnSecurity:
    realm: Realm
    sign_in_name: str | None = field(repr=False)
    email: str | None = field(repr=False)
    email_verified: bool
    mfa_enabled: bool
    mfa_required: bool
    recovery_codes_left: int
    password_changed_at: dt.datetime | None


# --- errors ---------------------------------------------------------------------------------------


class InvalidCredentials(Unauthenticated):
    """The one answer to every sign-in that fails. ``after`` runs once the answer is sent (a known
    account's lock is recorded then, so recording it costs no time anyone can measure)."""

    code, title = "invalid_credentials", "Sign-in failed"
    after: Callable[[], None] | None = None

    def __init__(self, detail: str | None = None) -> None:
        super().__init__(detail or "The sign-in name or password is not right.")


class InvalidCode(Unauthenticated):
    code, title = "invalid_code", "The code is not right"

    def __init__(self) -> None:
        super().__init__(
            "The code is not right or was already used. Wait for the next code in your "
            "authenticator app, or use a recovery code."
        )


class TicketInvalid(Unauthenticated):
    code, title = "ticket_invalid", "Sign in again"

    def __init__(self) -> None:
        super().__init__("This step took too long or was already done. Sign in again.")


class LinkInvalid(NotFound):
    code, title = "link_invalid", "This link does not work"

    def __init__(self) -> None:
        super().__init__("This link has expired or was already used. Ask for a new one.")


class CodeRequired(DomainError):
    status, code, title = 422, "code_required", "Enter the code from your authenticator app"


class PasswordNotAllowed(DomainError):
    status, code, title = 422, "password_not_allowed", "Choose another password"

    def __init__(self, reasons: Iterable[str]) -> None:
        super().__init__(
            "This password is too easy to guess. Use 12 characters or more, for example a few "
            "unrelated words.",
            extensions={"reasons": list(reasons)},
        )


# --- who needs two-step ---------------------------------------------------------------------------


def _mfa_assumed() -> bool:
    """``SOS_AUTH_LOCAL_MFA=assumed`` (settings refuse it outside local and CI)."""
    settings = get_settings()
    return settings.auth_local_mfa == "assumed" and not settings.is_production_like


def two_step_required(realm: str, account_id: uuid.UUID) -> bool:
    """FR-IAM-002: every operator; staff by the roles of their schools, invitations included."""
    return realm == "operator" or identity.needs_two_step(str(account_id))


# --- tokens and sessions --------------------------------------------------------------------------


def _tokens(account: Account, row: AuthSession, moment: dt.datetime) -> Tokens:
    settings = get_settings()
    staff = account.realm == "staff"
    issued = int(moment.timestamp())
    expires = min(issued + auth_config().tokens.access_s, int(row.expires_at.timestamp()))
    access = signing_keys(settings).sign(
        {
            "iss": settings.staff_issuer if staff else settings.operator_issuer,
            "aud": STAFF_AUDIENCE if staff else OPERATOR_AUDIENCE,
            "sub": str(account.id),
            "sid": str(row.id),
            "auth_time": int(row.auth_time.timestamp()),
            "iat": issued,
            "exp": expires,
            "token_use": "access",
            "sos:mfa": row.mfa,
        }
    )
    return Tokens(
        access_token=access,
        access_expires_at=dt.datetime.fromtimestamp(expires, tz=dt.UTC),
        refresh_token=make_token("refresh", row.id, row.salt, row.generation),
        subject=str(account.id),
        display_name=account.display_name,
        auth_time=row.auth_time,
        mfa=row.mfa,
    )


def _ticket(session: Session, account: Account, step: TicketStep, *, mfa_done: bool) -> NextStep:
    row = repo.add_ticket(
        session, account.id, step, mfa_done=mfa_done, minutes=auth_config().tokens.ticket_minutes
    )
    return NextStep(_STATUS[step], make_token("ticket", row.id, row.salt))


def _next(
    session: Session,
    account: Account,
    credential: Credential | None,
    *,
    mfa_done: bool,
    required: bool,
    request_id: str | None,
) -> Outcome:
    """What comes after the factors proven so far (see the module docstring). The account is locked
    and active."""
    assumed = _mfa_assumed()
    enrolled = repo.authenticator(session, account.id, "active") is not None
    if enrolled and not mfa_done and not assumed:
        return _ticket(session, account, "mfa", mfa_done=False)
    if credential is None or credential.one_time:
        return _ticket(session, account, "password_first", mfa_done=mfa_done)
    if required and not enrolled and not assumed:
        return _ticket(session, account, "mfa_setup", mfa_done=False)
    moment = repo.now()
    limits = auth_config().tokens
    most = limits.sessions_operator if account.realm == "operator" else limits.sessions_staff
    for old in repo.oldest_open_sessions(session, account.id, most - 1):
        old.ended_at, old.end_reason = moment, "too_many_sessions"
        ended_sessions.mark([old.id])
    row = repo.add_session(
        session,
        account.id,
        mfa=mfa_done or assumed,
        hours=auth_config().tokens.session_hours,
        moment=moment,
    )
    account.last_sign_in_at = moment
    if account.realm == "operator":
        # Staff sign-ins are audited in the school by POST /me/login-event, as before.
        accounts.record_event(
            session, account, "auth.signed_in", Actor("self", request_id=request_id)
        )
    session.flush()
    return SignedIn(_tokens(account, row, moment))


# --- password -------------------------------------------------------------------------------------


def _stored(credential: Credential | None) -> StoredPassword | None:
    if credential is None:
        return None
    return StoredPassword(credential.password_hash, credential.key_id)


def _record_lock(
    account_id: uuid.UUID, lockout: Lockout, reason: str, request_id: str | None
) -> None:
    """``auth.login.locked`` in the person's schools (and the notices), from their own event."""
    with auth_session() as session:
        account = repo.get_account(session, account_id)
        if account is not None:
            accounts.record_event(
                session,
                account,
                "auth.login.locked",
                Actor("system", request_id=request_id),
                {
                    "scope": lockout.scope,
                    "failures": lockout.failures,
                    "retry_after_s": lockout.retry_after_s,
                    "reason": reason,
                },
            )


def sign_in(
    request: Request,
    *,
    realm: Realm,
    identifier: str,
    password: str,
    address_wait_s: int = 0,
    request_id: str | None = None,
) -> Outcome:
    name = accounts.normalise_identifier(identifier)
    key = accounts.identifier_partition(realm, name)
    throttle.before_password(request, key, address_wait_s=address_wait_s)
    with auth_session() as session:
        account = repo.account_by_identifier(session, realm, name)
        credential = repo.get_credential(session, account.id if account else _NO_ONE)
    one_time = credential is not None and credential.one_time
    # A one-time password is typed from a slip: dashes, spaces and capitals do not count.
    typed = two_step.clean(password) if one_time else password
    check = check_password(typed, _stored(credential))
    capped = account is not None and _capped(request, key, account)
    if (
        account is None
        or credential is None
        or not check.ok
        or capped
        or not _usable(account, credential)
    ):
        raise _refused(request, key, account, request_id)
    throttle.password_right(request, key)
    required = two_step_required(account.realm, account.id)
    fresh = hash_password(password) if check.stale and not one_time else None
    with auth_session() as session:
        locked = repo.lock_account(session, account.id)
        current = repo.get_credential(session, account.id)
        if (
            locked is None
            or current is None
            or current.password_hash != credential.password_hash
            or not _usable(locked, current)
        ):
            raise InvalidCredentials()  # changed while we were checking
        if fresh is not None:
            current.password_hash, current.key_id = fresh.phc, fresh.key_id
        locked.consecutive_failures = 0
        outcome = _next(
            session, locked, current, mfa_done=False, required=required, request_id=request_id
        )
    if isinstance(outcome, SignedIn):
        throttle.remember_address(request, key)
    return outcome


def _capped(request: Request, key: str, account: Account) -> bool:
    """100 wrong passwords in a row (``sign_in.failure_cap``): the password alone is no longer
    enough from an address the person never signed in from. This does not end by itself, and an
    admin's unlock does not end it either: signing in from a known address, a reset by e-mail or an
    admin's new password does."""
    over = account.consecutive_failures >= auth_config().sign_in.failure_cap
    return over and not throttle.is_known_address(request, key)


def _usable(account: Account, credential: Credential) -> bool:
    if account.status != "active":
        return False
    return credential.expires_at is None or credential.expires_at > repo.now()


def _refused(
    request: Request, key: str, account: Account | None, request_id: str | None
) -> InvalidCredentials:
    lockout = throttle.password_failed(request, key, reason="invalid_credentials")
    error = InvalidCredentials()
    if account is not None:
        account_id = account.id
        error.after = lambda: _count_failure(account_id, lockout, request_id)
    return error


def _count_failure(account_id: uuid.UUID, lockout: Lockout | None, request_id: str | None) -> None:
    """After the answer: one more in a row for a known account, and the lock it started."""
    cap = auth_config().sign_in.failure_cap
    with auth_session() as session:
        in_a_row = repo.password_failed(session, account_id)
    if in_a_row == cap:
        _record_lock(account_id, Lockout("until_reset", in_a_row, 0), "password", request_id)
    elif lockout is not None and lockout.scope != "address":
        _record_lock(account_id, lockout, "password", request_id)


# --- tickets --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Peek:
    account_id: uuid.UUID
    ticket_id: uuid.UUID


def _peek_ticket(token: str, step: TicketStep) -> _Peek:
    """The account of a live ticket, before anything costly (``TicketInvalid`` otherwise)."""
    parsed = parse_token("ticket", token)
    if parsed is None:
        raise TicketInvalid()
    with auth_session() as session:
        row = repo.get_ticket(session, parsed.id)
        if row is None or not token_matches(parsed, row.salt) or not _alive(row, step):
            raise TicketInvalid()
        return _Peek(row.account_id, row.id)


def _alive(row: Ticket, step: TicketStep) -> bool:
    return (
        row.step == step
        and row.used_at is None
        and row.expires_at > repo.now()
        and row.failures < auth_config().tokens.ticket_wrong_codes
    )


def _take_ticket(session: Session, peek: _Peek, step: TicketStep) -> tuple[Account, Ticket]:
    """The same ticket with its account locked; still alive, or ``TicketInvalid``."""
    account = repo.lock_account(session, peek.account_id)
    row = repo.get_ticket(session, peek.ticket_id)
    if account is None or account.status != "active" or row is None or not _alive(row, step):
        raise TicketInvalid()
    return account, row


def _spend(
    session: Session, account: Account, typed: str, request_id: str | None
) -> Literal["app", "recovery"] | None:
    """Check and spend a code of the account's active authenticator, or a recovery code."""
    active = repo.authenticator(session, account.id, "active")
    if active is None:
        return None
    code = two_step.clean(typed)
    if two_step.is_app_code(code):
        cap = auth_config().sign_in.failure_cap
        step = _app_step(active, code) if active.consecutive_failures < cap else None
        if step is None:
            active.consecutive_failures += 1
            session.flush()
            return None
        active.last_step, active.consecutive_failures = step, 0
        session.flush()
        return "app"
    if not repo.spend_recovery_code(session, account.id, two_step.recovery_digests_of(code)):
        return None
    active.consecutive_failures = 0
    accounts.record_event(
        session,
        account,
        "auth.recovery_code.used",
        Actor("self", request_id=request_id),
        {"left": repo.recovery_codes_left(session, account.id)},
    )
    return "recovery"


def _app_step(row: Authenticator, code: str) -> int | None:
    try:
        secret = open_secret(
            row.secret_ciphertext, row.key_id, account_id=row.account_id, authenticator_id=row.id
        )
    except SecretUnreadable as exc:
        log.error("identity.authenticator.unreadable", resource_id=row.id, error_code=str(exc))
        return None
    step = two_step.spend_code(secret, code, row.last_step)
    if step is not None and row.key_id != key_ring().current_id:
        # Right code, older secret entry: sealed again, so the old entry can leave the ring.
        row.secret_ciphertext, row.key_id = seal_secret(
            secret, os.urandom(12), account_id=row.account_id, authenticator_id=row.id
        )
    return step


def _wrong_code(
    request: Request, account_id: uuid.UUID, request_id: str | None, *, reason: str = "invalid_code"
) -> None:
    lockout = throttle.code_failed(request, str(account_id), reason=reason)
    if lockout is not None:
        _record_lock(account_id, lockout, "code", request_id)


def answer_code(request: Request, token: str, code: str, *, request_id: str | None) -> Outcome:
    """``POST /auth/mfa``: an authenticator code or a recovery code."""
    peek = _peek_ticket(token, "mfa")
    throttle.before_code(request, str(peek.account_id))
    outcome: Outcome | None = None
    with auth_session() as session:
        account, ticket = _take_ticket(session, peek, "mfa")
        if _spend(session, account, code, request_id) is None:
            ticket.failures += 1
        else:
            ticket.used_at = repo.now()
            outcome = _next(
                session,
                account,
                repo.get_credential(session, account.id),
                mfa_done=True,
                required=False,  # it is on
                request_id=request_id,
            )
    if outcome is None:
        _wrong_code(request, peek.account_id, request_id)
        raise InvalidCode()
    throttle.code_right(str(peek.account_id))
    _remember(request, peek.account_id, outcome)
    return outcome


def _remember(request: Request, account_id: uuid.UUID, outcome: Outcome) -> None:
    if isinstance(outcome, SignedIn):
        for key in accounts.sign_in_lock_partitions(str(account_id)):
            throttle.remember_address(request, key)


# --- setting up an authenticator ------------------------------------------------------------------


def _new_authenticator(session: Session, account: Account, ref: uuid.UUID) -> AuthenticatorSetup:
    """An unconfirmed authenticator for ``ref`` (a ticket or a session). A second call replaces the
    first: only the QR code shown last works, and only for who asked for it."""
    repo.remove_authenticators(session, account.id, "pending")
    secret = two_step.new_secret()
    row_id = new_id()
    sealed, key_id = seal_secret(
        secret, os.urandom(12), account_id=account.id, authenticator_id=row_id
    )
    session.add(
        Authenticator(
            id=row_id,
            account_id=account.id,
            status="pending",
            secret_ciphertext=sealed,
            key_id=key_id,
            setup_ref=ref,
            last_step=0,
        )
    )
    session.flush()
    label = account.sign_in_name or account.email or "SchoolOS"
    return AuthenticatorSetup(*two_step.provisioning(secret, label))


def _confirm_authenticator(
    session: Session, account: Account, ref: uuid.UUID, code: str, request_id: str | None
) -> list[str] | None:
    """Switch the unconfirmed authenticator on when the code is right: new recovery codes; an
    authenticator that was on before is replaced."""
    pending = repo.authenticator(session, account.id, "pending")
    typed = two_step.clean(code)
    if pending is None or pending.setup_ref != ref or not two_step.is_app_code(typed):
        return None
    step = _app_step(pending, typed)
    if step is None:
        return None
    replaced = repo.remove_authenticators(session, account.id, "active") > 0
    pending.status = "active"
    pending.confirmed_at = repo.now()
    pending.last_step = step
    session.flush()
    codes = _new_recovery_codes(session, account)
    accounts.record_event(
        session,
        account,
        "auth.two_step.enabled",
        Actor("self", request_id=request_id),
        {"replaced": replaced},
    )
    return codes


def _new_recovery_codes(session: Session, account: Account) -> list[str]:
    codes = two_step.new_recovery_codes()
    repo.replace_recovery_codes(session, account.id, *two_step.new_recovery_digests(codes))
    return codes


def start_required_setup(token: str) -> AuthenticatorSetup:
    """``POST /auth/mfa/setup``. Dead once the account has an authenticator (a ticket from before
    must not replace it)."""
    peek = _peek_ticket(token, "mfa_setup")
    with auth_session() as session:
        account, ticket = _take_ticket(session, peek, "mfa_setup")
        if repo.authenticator(session, account.id, "active") is not None:
            raise TicketInvalid()
        return _new_authenticator(session, account, ticket.id)


def confirm_required_setup(
    request: Request, token: str, code: str, *, request_id: str | None
) -> tuple[list[str], Outcome]:
    """``POST /auth/mfa/setup/confirm``: the recovery codes (shown once) and what comes next."""
    peek = _peek_ticket(token, "mfa_setup")
    throttle.before_code(request, str(peek.account_id))
    done: tuple[list[str], Outcome] | None = None
    with auth_session() as session:
        account, ticket = _take_ticket(session, peek, "mfa_setup")
        if repo.authenticator(session, account.id, "active") is not None:
            raise TicketInvalid()
        codes = _confirm_authenticator(session, account, ticket.id, code, request_id)
        if codes is None:
            ticket.failures += 1
        else:
            ticket.used_at = repo.now()
            credential = repo.get_credential(session, account.id)
            outcome = _next(
                session, account, credential, mfa_done=True, required=True, request_id=request_id
            )
            done = codes, outcome
    if done is None:
        _wrong_code(request, peek.account_id, request_id)
        raise InvalidCode()
    throttle.code_right(str(peek.account_id))
    _remember(request, peek.account_id, done[1])
    return done


# --- a password of your own -----------------------------------------------------------------------


def _screen(account: Account, password: str) -> None:
    """NIST SP 800-63B: length and known or guessable passwords, no composition rules. Context: the
    person's and their schools' names."""
    words = [account.display_name, account.sign_in_name or "", account.email or ""]
    if account.realm == "staff":
        words += identity.school_names_of(str(account.id))
    result = screen_password(password, context=[w for w in words if w])
    if not result.accepted:
        raise PasswordNotAllowed(result.reasons)


def choose_first_password(
    request: Request, token: str, new_password: str, *, request_id: str | None
) -> Outcome:
    """``POST /auth/password/first``: after a one-time password. A refused password leaves the
    ticket usable."""
    peek = _peek_ticket(token, "password_first")
    with auth_session() as session:
        account = repo.get_account(session, peek.account_id)
        before = repo.get_credential(session, peek.account_id)
    if account is None or before is None:
        raise TicketInvalid()
    _screen(account, new_password)
    if check_password(two_step.clean(new_password), _stored(before)).ok:
        raise PasswordNotAllowed(["same_as_before"])
    stored = hash_password(new_password)
    required = two_step_required(account.realm, account.id)
    with auth_session() as session:
        account, ticket = _take_ticket(session, peek, "password_first")
        mfa_done = ticket.mfa_done
        credential = repo.get_credential(session, account.id)
        if credential is None or credential.password_hash != before.password_hash:
            raise TicketInvalid()  # the admin gave another one meanwhile
        accounts.cut_off(session, account.id, "password_changed")  # this ticket too
        repo.set_credential(session, account.id, stored)
        accounts.record_event(
            session, account, "auth.password.changed", Actor("self", request_id=request_id)
        )
        outcome = _next(
            session,
            account,
            repo.get_credential(session, account.id),
            mfa_done=mfa_done,
            required=required,
            request_id=request_id,
        )
    _remember(request, peek.account_id, outcome)
    return outcome


# --- links ----------------------------------------------------------------------------------------


def request_reset(realm: Realm, identifier: str, *, request_id: str | None) -> None:
    """``POST /auth/password/forgot``, after the answer was sent: a 30-minute link to the confirmed
    address of a known, active account; nothing for anyone else."""
    if not get_settings().email_enabled:
        return
    with auth_session() as session:
        name = accounts.normalise_identifier(identifier)
        found = repo.account_by_identifier(session, realm, name)
        account = repo.lock_account(session, found.id) if found is not None else None
        if account is None or account.status != "active" or account.email is None:
            return
        if account.realm == "staff" and account.email_confirmed_at is None:
            return
        actor = Actor("self", request_id=request_id)
        accounts.add_link(session, account, "reset", actor, email=account.email, send=True)


def _live_link(token: str) -> tuple[Account, Link]:
    parsed = parse_token("link", token)
    if parsed is None:
        raise LinkInvalid()
    with auth_session() as session:
        link = repo.get_link(session, parsed.id)
        if (
            link is None
            or not token_matches(parsed, link.salt)
            or link.used_at is not None
            or link.purpose == "email_changed"  # a notice, not a link
            or link.expires_at <= repo.now()
        ):
            raise LinkInvalid()
        account = repo.get_account(session, link.account_id)
        if account is None or account.status != "active":
            raise LinkInvalid()
        return account, link


def inspect_link(token: str) -> LinkInfo:
    """What a link is for, without using it (mail scanners open links)."""
    account, link = _live_link(token)
    return LinkInfo(
        purpose=accounts.purpose_of(link),
        realm="staff" if account.realm == "staff" else "operator",
        sign_in_name=account.sign_in_name,
    )


def redeem_link(
    request: Request, token: str, new_password: str | None, *, request_id: str | None
) -> Outcome | None:
    """``POST /auth/links/redeem``: once. ``None``: an e-mail address was confirmed (nobody is
    signed in by opening an e-mail). A password link replaces the password step and nothing else."""
    account, link = _live_link(token)
    if link.purpose == "verify_email":
        _confirm_email(account.id, link, request_id)
        return None
    if new_password is None:
        raise ValidationFailed(
            [{"field": "new_password", "code": "missing", "message_key": "errors.missing"}]
        )
    _screen(account, new_password)
    stored = hash_password(new_password)
    required = two_step_required(account.realm, account.id)
    with auth_session() as session:
        locked = repo.lock_account(session, account.id)
        if locked is None or locked.status != "active" or not repo.spend_link(session, link.id):
            raise LinkInvalid()
        ended = accounts.cut_off(session, locked.id, "password_reset")
        repo.set_credential(session, locked.id, stored)
        accounts.record_event(
            session,
            locked,
            "auth.password.set" if link.purpose == "setup" else "auth.password.reset",
            Actor("self", request_id=request_id),
            {"sessions_ended": ended},
        )
        if link.delivery != "none" and _same_address(locked.email, link.email):
            _mark_confirmed(session, locked, request_id)
        outcome = _next(
            session,
            locked,
            repo.get_credential(session, locked.id),
            mfa_done=False,
            required=required,
            request_id=request_id,
        )
    for key in accounts.sign_in_lock_partitions(str(account.id)):
        throttle.password_right(request, key)
    _remember(request, account.id, outcome)
    return outcome


def _same_address(a: str | None, b: str | None) -> bool:
    return a is not None and b is not None and a.lower() == b.lower()


def _mark_confirmed(session: Session, account: Account, request_id: str | None) -> bool:
    """Confirm the account's address; ``False`` when another account confirmed it before."""
    if account.email_confirmed_at is not None:
        return True
    try:
        with session.begin_nested():
            account.email_confirmed_at = repo.now()
            session.flush()
    except IntegrityError:
        session.refresh(account)
        return False
    accounts.record_event(
        session, account, "auth.email.confirmed", Actor("self", request_id=request_id)
    )
    return True


def _confirm_email(account_id: uuid.UUID, link: Link, request_id: str | None) -> None:
    with auth_session() as session:
        account = repo.lock_account(session, account_id)
        if account is None or account.status != "active" or not repo.spend_link(session, link.id):
            raise LinkInvalid()
        if not _same_address(account.email, link.email):
            accounts.notify_old_address(session, account)
            account.email = link.email
            account.email_confirmed_at = None
            # A reset link to the old address must not outlive the change.
            repo.void_links(session, account.id, "setup", "reset")
        if not _mark_confirmed(session, account, request_id):
            raise Conflict(
                "Another SchoolOS account already uses this e-mail address.", code="email_in_use"
            )


# --- sessions -------------------------------------------------------------------------------------


def refresh(token: str, *, request_id: str | None) -> Tokens:
    """``POST /auth/refresh``. The token is replaced every time; one that was replaced more than a
    few seconds ago is a copy, and the session (the family) ends (FR-ACC-012)."""
    parsed = parse_token("refresh", token)
    if parsed is None:
        raise SessionEnded()
    reused = False
    result: Tokens | None = None
    with auth_session() as session:
        row = repo.lock_session(session, parsed.id)
        moment = repo.now()
        if row is None or not token_matches(parsed, row.salt) or not _open(row, moment):
            raise SessionEnded()
        account = repo.get_account(session, row.account_id)
        if account is None or account.status != "active":
            raise SessionEnded()
        grace = dt.timedelta(seconds=auth_config().tokens.refresh_grace_s)
        if parsed.generation == row.generation:
            row.generation += 1
            row.rotated_at = moment
            session.flush()
            result = _tokens(account, row, moment)
        elif parsed.generation == row.generation - 1 and moment - row.rotated_at <= grace:
            result = _tokens(account, row, moment)  # the answer was lost: the same token again
        else:
            reused = True
            row.ended_at, row.end_reason = moment, "refresh_reuse"
            ended_sessions.mark([row.id], required=False)
            accounts.record_event(
                session,
                account,
                "auth.session.reuse_detected",
                Actor("system", request_id=request_id),
            )
            session.flush()
    if reused or result is None:
        log.warning("security.auth.refresh_reuse", resource_id=parsed.id)
        raise SessionEnded()
    return result


def _open(row: AuthSession, moment: dt.datetime) -> bool:
    return row.ended_at is None and row.expires_at > moment


def revoke(token: str) -> None:
    """``POST /auth/revoke`` (sign out). Any token of the session will do; nothing is told."""
    parsed = parse_token("refresh", token)
    if parsed is None:
        return
    with auth_session() as session:
        row = repo.lock_session(session, parsed.id)
        if row is not None and token_matches(parsed, row.salt) and row.ended_at is None:
            row.ended_at, row.end_reason = repo.now(), "signed_out"
            ended_sessions.mark([row.id])


# --- your own account -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Own:
    account_id: uuid.UUID
    session_id: uuid.UUID


def _own(principal: Principal) -> _Own:
    account_id = accounts.subject_id(principal.subject)
    session_id = accounts.subject_id(principal.session_id or "")
    if account_id is None or session_id is None:
        raise SessionEnded()
    return _Own(account_id, session_id)


def _take_own(session: Session, own: _Own) -> tuple[Account, AuthSession]:
    """The caller's account (locked) and open session. An access token outlives its session by up to
    10 minutes; it changes nothing here."""
    account = repo.lock_account(session, own.account_id)
    row = repo.lock_session(session, own.session_id)
    if (
        account is None
        or account.status != "active"
        or row is None
        or row.account_id != account.id
        or not _open(row, repo.now())
    ):
        raise SessionEnded()
    return account, row


def _confirmed_recently(session: Session, account: Account, row: AuthSession) -> None:
    """428 unless the person confirmed it's them within 5 minutes, with the authenticator when they
    have one. Read from the session row, so a fresh step-up counts at once and an old token does
    not. (Unlike ``require_recent_auth`` it does not ask two-step of someone who has none: they
    must be able to switch it on.)"""
    if repo.now() - row.auth_time > STEP_UP_MAX_AGE:
        raise StepUpRequired()
    if not row.mfa and repo.authenticator(session, account.id, "active") is not None:
        raise StepUpRequired()


def own_security(principal: Principal) -> OwnSecurity:
    own = _own(principal)
    required = two_step_required(_realm(principal), own.account_id)
    with auth_session() as session:
        account, _row = _take_own(session, own)
        credential = repo.get_credential(session, account.id)
        return OwnSecurity(
            realm="staff" if account.realm == "staff" else "operator",
            sign_in_name=account.sign_in_name,
            email=account.email,
            email_verified=account.email_confirmed_at is not None,
            mfa_enabled=repo.authenticator(session, account.id, "active") is not None,
            mfa_required=required,
            recovery_codes_left=repo.recovery_codes_left(session, account.id),
            password_changed_at=credential.set_at if credential is not None else None,
        )


def _realm(principal: Principal) -> Realm:
    return "operator" if principal.kind == "operator" else "staff"


def _own_key(account_id: uuid.UUID) -> str:
    """Wrong passwords by someone already signed in wait apart from the sign-in page (a stolen
    session must not lock its owner out, nor guess freely)."""
    return f"own:{account_id}"


def _check_own_password(
    request: Request, own: _Own, password: str, request_id: str | None
) -> Credential:
    with auth_session() as session:
        _take_own(session, own)
        credential = repo.get_credential(session, own.account_id)
    if credential is None or not check_password(password, _stored(credential)).ok:
        lockout = throttle.code_failed(
            request, _own_key(own.account_id), reason="invalid_credentials"
        )
        if lockout is not None:
            _record_lock(own.account_id, lockout, "password", request_id)
        raise InvalidCredentials("The password is not right.")
    return credential


def step_up(
    request: Request,
    principal: Principal,
    *,
    password: str,
    code: str | None,
    request_id: str | None,
) -> Tokens:
    """``POST /auth/step-up`` ("confirm it's you"): the password, and the code when two-step is on,
    give the same session a fresh ``auth_time`` and new tokens."""
    own = _own(principal)
    throttle.before_code(request, _own_key(own.account_id))
    with auth_session() as session:
        _take_own(session, own)
        enrolled = repo.authenticator(session, own.account_id, "active") is not None
    needs_code = enrolled and not _mfa_assumed()
    if needs_code and not code:
        # Before the password is looked at: asking without a code is not a way to test one.
        raise CodeRequired()
    if needs_code:
        throttle.before_code(request, str(own.account_id))
    before = _check_own_password(request, own, password, request_id)
    result: Tokens | None = None
    with auth_session() as session:
        account, row = _take_own(session, own)
        credential = repo.get_credential(session, account.id)
        if credential is None or credential.password_hash != before.password_hash:
            raise InvalidCredentials("The password is not right.")
        still = repo.authenticator(session, account.id, "active") is not None
        if still and not needs_code and not _mfa_assumed():
            raise CodeRequired()  # switched on meanwhile
        if not needs_code or _spend(session, account, code or "", request_id) is not None:
            moment = repo.now()
            row.auth_time = moment
            row.mfa = needs_code or _mfa_assumed()
            row.generation += 1
            row.rotated_at = moment
            session.flush()
            result = _tokens(account, row, moment)
    if result is None:
        _wrong_code(request, own.account_id, request_id)
        raise InvalidCode()
    throttle.code_right(_own_key(own.account_id))
    if needs_code:
        throttle.code_right(str(own.account_id))
    return result


def change_password(
    request: Request, principal: Principal, *, current: str, new: str, request_id: str | None
) -> None:
    """``POST /me/password``: ends every other session, half-finished sign-in and unused link."""
    own = _own(principal)
    throttle.before_code(request, _own_key(own.account_id))
    with auth_session() as session:
        account, row = _take_own(session, own)
        _confirmed_recently(session, account, row)
    before = _check_own_password(request, own, current, request_id)
    _screen(account, new)
    if check_password(new, _stored(before)).ok:
        raise PasswordNotAllowed(["same_as_before"])
    stored = hash_password(new)
    with auth_session() as session:
        account, _row = _take_own(session, own)
        credential = repo.get_credential(session, account.id)
        if credential is None or credential.password_hash != before.password_hash:
            raise InvalidCredentials("The password is not right.")
        ended = accounts.cut_off(session, account.id, "password_changed", keep=own.session_id)
        repo.set_credential(session, account.id, stored)
        accounts.record_event(
            session,
            account,
            "auth.password.changed",
            Actor("self", request_id=request_id),
            {"sessions_ended": ended},
        )
    throttle.code_right(_own_key(own.account_id))


def start_own_setup(principal: Principal) -> AuthenticatorSetup:
    """``POST /me/mfa/setup``: a first authenticator, or a new phone. The old one works until the
    new one is confirmed."""
    own = _own(principal)
    with auth_session() as session:
        account, row = _take_own(session, own)
        _confirmed_recently(session, account, row)
        return _new_authenticator(session, account, row.id)


def confirm_own_setup(
    request: Request, principal: Principal, code: str, *, request_id: str | None
) -> list[str]:
    own = _own(principal)
    throttle.before_code(request, str(own.account_id))
    with auth_session() as session:
        account, row = _take_own(session, own)
        _confirmed_recently(session, account, row)
        codes = _confirm_authenticator(session, account, row.id, code, request_id)
        if codes is not None:
            row.mfa = True  # a code of this account was just given in this session
            repo.void_tickets(session, account.id)
    if codes is None:
        _wrong_code(request, own.account_id, request_id)
        raise InvalidCode()
    throttle.code_right(str(own.account_id))
    return codes


def switch_off_two_step(principal: Principal, *, request_id: str | None) -> None:
    """``DELETE /me/mfa``: not for roles that need it. Ends the other sessions."""
    own = _own(principal)
    if two_step_required(_realm(principal), own.account_id):
        raise Conflict(
            "Your role needs two-step sign-in. You can set up a new authenticator, but not switch "
            "it off.",
            code="two_step_required",
        )
    with auth_session() as session:
        account, row = _take_own(session, own)
        _confirmed_recently(session, account, row)
        if repo.remove_authenticators(session, account.id, "active", "pending") == 0:
            return
        repo.replace_recovery_codes(session, account.id, [], "00000000")
        ended = accounts.cut_off(session, account.id, "two_step_off", keep=row.id)
        row.mfa = _mfa_assumed()
        accounts.record_event(
            session,
            account,
            "auth.two_step.disabled",
            Actor("self", request_id=request_id),
            {"sessions_ended": ended},
        )


def renew_recovery_codes(principal: Principal, *, request_id: str | None) -> list[str]:
    """``POST /me/mfa/recovery-codes``: ten new ones; the old ones stop working."""
    own = _own(principal)
    with auth_session() as session:
        account, row = _take_own(session, own)
        _confirmed_recently(session, account, row)
        if repo.authenticator(session, account.id, "active") is None:
            raise Conflict("Switch on two-step sign-in first.", code="two_step_off")
        codes = _new_recovery_codes(session, account)
        accounts.record_event(
            session, account, "auth.recovery_codes.renewed", Actor("self", request_id=request_id)
        )
        return codes


def send_email_confirmation(principal: Principal, email: str, *, request_id: str | None) -> None:
    """``POST /me/email/verify``: a link to the address. The account changes when it is opened, so
    nobody can claim an address they do not read. Operators confirm their own address only."""
    own = _own(principal)
    if not get_settings().email_enabled:
        raise Conflict("E-mail is not switched on.", code="email_disabled")
    address = accounts.normalise_identifier(email)
    with auth_session() as session:
        account, row = _take_own(session, own)
        _confirmed_recently(session, account, row)
        if account.realm == "operator" and not _same_address(account.email, address):
            raise Conflict(
                "An operator's e-mail address is changed by another operator.", code="not_available"
            )
        actor = Actor("self", request_id=request_id)
        accounts.add_link(session, account, "verify_email", actor, email=address, send=True)


def sign_out_everywhere(principal: Principal, *, request_id: str | None) -> int:
    """``POST /me/sign-out-everywhere``: every session, this one too."""
    own = _own(principal)
    with auth_session() as session:
        account, _row = _take_own(session, own)
        ended = accounts.end_open_sessions(session, account.id, "signed_out_everywhere")
        repo.void_tickets(session, account.id)
        repo.void_links(session, account.id, "verify_email")  # accounts.cut_off says why
        accounts.record_event(
            session,
            account,
            "auth.sessions.ended",
            Actor("self", request_id=request_id),
            {"sessions_ended": ended},
        )
        return ended


__all__ = [
    "AuthenticatorSetup",
    "CodeRequired",
    "InvalidCode",
    "InvalidCredentials",
    "LinkInfo",
    "LinkInvalid",
    "NextStep",
    "Outcome",
    "OwnSecurity",
    "PasswordNotAllowed",
    "SessionEnded",
    "SignedIn",
    "TicketInvalid",
    "Tokens",
    "answer_code",
    "change_password",
    "choose_first_password",
    "confirm_own_setup",
    "confirm_required_setup",
    "inspect_link",
    "own_security",
    "redeem_link",
    "refresh",
    "renew_recovery_codes",
    "request_reset",
    "revoke",
    "send_email_confirmation",
    "sign_in",
    "sign_out_everywhere",
    "start_own_setup",
    "start_required_setup",
    "step_up",
    "switch_off_two_step",
]
