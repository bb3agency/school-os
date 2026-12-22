"""Accounts: the functions other code calls to make and manage them (ADR-0080; FR-ACC-001..029).

People management (school admins), operators, offboarding and the devtools call these; sign-in
itself is ``app/identity/sign_in.py``. Each function opens its own ``auth_session()`` transaction:
the account lives in another schema under another role, so it never shares a transaction with a
school's tables. Callers therefore create the account first and the membership second, and use
:func:`new_account`, which removes the account again when the second part fails.

**Who may do what is the caller's rule**, checked before the call: the reach over the person
(FR-IAM-032), step-up, and for :func:`issue_one_time_password` and :func:`reset_two_step` that the
account belongs to the caller's school alone (ADR-0080 decision 8; ``core.user_membership_count``).

Every change writes ``auth.events`` in its own transaction (invariant 7), delivered to the person's
schools or the platform chain by ``auth_delivery.py``. One-time passwords leave a function once, in
a value whose ``repr`` is empty; nothing here logs a name, an address, a password or a token.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Final, Literal, get_args

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.schemas import AuditEventInput
from app.core.config import get_settings
from app.core.db import auth_session
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_logger
from app.identity import auth_repository as repo
from app.identity import ended_sessions, two_step
from app.identity.auth_config import auth_config
from app.identity.auth_keys import make_token, partition
from app.identity.auth_models import Account, AuthEvent, Link, LinkPurpose, Realm
from app.identity.hashing import hash_password

log = get_logger(__name__)

ActorKind = Literal["self", "admin", "operator", "system"]
SIGN_IN_NAME: Final = re.compile(r"[a-z0-9][a-z0-9.-]{1,62}[a-z0-9]")
EVENT_RESOURCE: Final = "account"
_DEMO_CODE: Final = re.compile(r"demo-g[0-9]+-a")
_NOT_NAME: Final = re.compile(r"[^a-z0-9]+")
_SUGGESTIONS: Final = 50
LINK_PURPOSES: Final[tuple[LinkPurpose, ...]] = get_args(LinkPurpose)
SET_PASSWORD_PATH: Final = "/set-password"  # noqa: S105 (a page)


@dataclass(frozen=True, slots=True)
class Actor:
    """Who did it: the person, a school admin (``core.users.id``), an operator
    (``platform.operators.id``) or SchoolOS itself. ``tenant_id``: the school the admin acted in."""

    kind: ActorKind
    id: uuid.UUID | None = None
    tenant_id: uuid.UUID | None = None
    request_id: str | None = None

    def __post_init__(self) -> None:
        if (self.kind in ("self", "system")) != (self.id is None):
            raise ValueError("an admin or operator actor has an id, the others have none")


SYSTEM: Final = Actor("system")


@dataclass(frozen=True, slots=True)
class AccountInfo:
    """An account without anything secret. ``id`` is ``core.users.idp_subject``."""

    id: uuid.UUID
    realm: Realm
    status: Literal["active", "disabled"]
    sign_in_name: str | None = field(repr=False)
    display_name: str = field(repr=False)
    email: str | None = field(repr=False)
    email_confirmed: bool
    two_step: bool
    has_password: bool
    """A password the person chose (a one-time password does not count)."""
    one_time_until: dt.datetime | None
    """Until when an unused one-time password works."""
    last_sign_in_at: dt.datetime | None
    open_sessions: int

    @property
    def subject(self) -> str:
        return str(self.id)


@dataclass(frozen=True, slots=True)
class OneTimePassword:
    """Shown once to the admin. Never stored, logged or audited."""

    sign_in_name: str = field(repr=False)
    password: str = field(repr=False)
    expires_at: dt.datetime


# --- names ---------------------------------------------------------------------------------------


def normalise_identifier(value: str) -> str:
    """A typed sign-in name or e-mail as it is looked up: no outer spaces, NFKC, lower case."""
    return unicodedata.normalize("NFKC", value).strip().lower()


def _ascii(value: str) -> list[str]:
    folded = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii").lower()
    return [w for w in _NOT_NAME.split(folded) if w]


def school_suffix(school_code: str) -> str:
    """``.sunrise``: how every sign-in name a school makes ends. The demo school gets a new code
    with every reset (``demo-g7-a``) and keeps its ending, ``.demo`` (FR-DEMO-047)."""
    if _DEMO_CODE.fullmatch(school_code):
        return ".demo"
    return "." + ("-".join(_ascii(school_code))[:40] or "school")


def _candidates(display_name: str, school_code: str) -> Iterator[str]:
    words = [w for w in _ascii(display_name) if len(w) > 1] or _ascii(display_name) or ["staff"]
    suffix = school_suffix(school_code)
    bases = [words[0], "".join(words[:2]), "".join(words)]
    for base in dict.fromkeys(b[:20] for b in bases):
        yield f"{base}{suffix}"
    for n in range(2, _SUGGESTIONS):
        yield f"{words[0][:20]}{n}{suffix}"


def suggest_sign_in_name(display_name: str, school_code: str) -> str:
    """A free sign-in name ``<name>.<school code>`` (``lakshmi.sunrise``, then
    ``lakshmidevi.sunrise``, ``lakshmi2.sunrise``). A name written in another script gives
    ``staff.<code>``. Only a suggestion: :func:`create_account` decides."""
    names = [n for n in _candidates(display_name, school_code) if SIGN_IN_NAME.fullmatch(n)]
    with auth_session() as session:
        taken = repo.taken_names(session, names)
    free = next((n for n in names if n not in taken), None)
    return free or f"{names[0][:50]}-{new_id().hex[-6:]}"


# --- events ---------------------------------------------------------------------------------------


def record_event(
    session: Session,
    account: Account,
    action: str,
    actor: Actor,
    summary: Mapping[str, Any] | None = None,
) -> None:
    """One ``auth.events`` row in the caller's transaction. The summary is checked now exactly as
    the audit chain will check it at delivery (IDs, codes and counts only)."""
    data = AuditEventInput(
        action=action,
        resource_type=EVENT_RESOURCE,
        resource_id=account.id,
        summary=dict(summary or {}),
        actor_type="system",
        actor_id=None,
        request_id=actor.request_id,
    )
    session.add(
        AuthEvent(
            id=new_id(),
            realm=account.realm,
            account_id=account.id,
            action=data.action,
            summary=data.summary,
            actor_type=actor.kind,
            actor_id=actor.id,
            tenant_id=actor.tenant_id,
            request_id=data.request_id,
        )
    )
    session.flush()


# --- reading --------------------------------------------------------------------------------------


def _info(session: Session, account: Account) -> AccountInfo:
    credential = repo.get_credential(session, account.id)
    return AccountInfo(
        id=account.id,
        realm="staff" if account.realm == "staff" else "operator",
        status="active" if account.status == "active" else "disabled",
        sign_in_name=account.sign_in_name,
        display_name=account.display_name,
        email=account.email,
        email_confirmed=account.email_confirmed_at is not None,
        two_step=repo.authenticator(session, account.id, "active") is not None,
        has_password=credential is not None and not credential.one_time,
        one_time_until=credential.expires_at if credential is not None else None,
        last_sign_in_at=account.last_sign_in_at,
        open_sessions=repo.open_sessions(session, account.id),
    )


def get_account(account_id: uuid.UUID) -> AccountInfo | None:
    with auth_session() as session:
        account = repo.get_account(session, account_id)
        return _info(session, account) if account is not None else None


def account_for_subject(subject: str) -> AccountInfo | None:
    """The account behind ``core.users.idp_subject`` (``None`` for an identity without one)."""
    account_id = subject_id(subject)
    return get_account(account_id) if account_id is not None else None


def subject_id(subject: str) -> uuid.UUID | None:
    try:
        value = uuid.UUID(subject)
    except ValueError:
        return None
    return value if str(value) == subject else None


def account_by_sign_in_name(sign_in_name: str) -> AccountInfo | None:
    """For adding someone who already has an account. Says nothing about their schools; the caller
    limits how often it is asked (the route's budget)."""
    with auth_session() as session:
        account = repo.account_by_name(session, normalise_identifier(sign_in_name))
        return _info(session, account) if account is not None else None


def sign_in_names(subjects: Iterable[str]) -> dict[str, str]:
    """Account id (as text) -> sign-in name, for a school's list of its people."""
    ids = [i for i in map(subject_id, subjects) if i is not None]
    if not ids:
        return {}
    with auth_session() as session:
        return {str(k): v for k, v in repo.names_by_id(session, ids).items()}


def check_ready_for_another_school(account_id: uuid.UUID) -> None:
    """Before somebody's account joins a second school (the membership is already written in the
    caller's open transaction, so no reset can start): the person must have chosen their own
    password (409 ``sign_in_not_set_up``), and links somebody else may hold stop working. Otherwise
    the first school's admin, who made the one-time password or chose the address of a link, could
    use it to enter the second school as this person, or make a mailbox of theirs the account's
    (FR-ACC-025)."""
    with auth_session() as session:
        account = _locked(session, account_id)
        _require_own_password(session, account.id)
        repo.void_links(session, account.id, "setup", "reset", "verify_email")


def _require_own_password(session: Session, account_id: uuid.UUID) -> None:
    credential = repo.get_credential(session, account_id)
    if credential is None or credential.one_time:
        raise Conflict(
            "This person has not chosen their own password yet. Ask them to sign in once, then "
            "add them.",
            code="sign_in_not_set_up",
        )


def check_has_own_password(account_id: uuid.UUID) -> None:
    """The same refusal as :func:`check_ready_for_another_school`, changing nothing: for a caller
    that must say no before it writes anything (provisioning a school, FR-DDA-225). The real check
    still runs where the membership is written."""
    with auth_session() as session:
        _require_own_password(session, account_id)


_HANDED_OVER: Final = (
    "auth.password.one_time_issued",
    "auth.password.reset_requested",
    "auth.password.setup_link_sent",
    "auth.two_step.reset",
)


def handed_over_since(subject: str, since: dt.datetime, *, school: uuid.UUID) -> bool:
    """Whether somebody other than the person, and not for ``school``, gave this account a new
    password or link or took its authenticator off after ``since``: an invitation to ``school``
    from before that must open nothing (FR-ACC-075)."""
    account_id = subject_id(subject)
    if account_id is None:
        return False
    with auth_session() as session:
        return repo.others_event_since(session, account_id, _HANDED_OVER, since, school)


def sign_in_lock_partitions(subject: str) -> list[str]:
    """Throttle partitions of the names that sign this person in (an admin's unlock clears them, a
    finished sign-in makes the address known for them). Never an unconfirmed address: it may be
    someone else's."""
    account_id = subject_id(subject)
    if account_id is None:
        return []
    with auth_session() as session:
        account = repo.get_account(session, account_id)
        if account is None:
            return []
        proven = account.realm == "operator" or account.email_confirmed_at is not None
        names = [account.sign_in_name, account.email if proven else None]
        return [identifier_partition(account.realm, n) for n in names if n]


def identifier_partition(realm: str, identifier: str) -> str:
    return partition("identifier", realm, normalise_identifier(identifier))


# --- creating -------------------------------------------------------------------------------------


def _invalid(field_name: str, code: str, detail: str) -> ValidationFailed:
    return ValidationFailed(
        [{"field": field_name, "code": code, "message_key": f"errors.{code}"}], detail=detail
    )


def create_account(
    *,
    realm: Realm,
    display_name: str,
    actor: Actor,
    sign_in_name: str | None = None,
    email: str | None = None,
    account_id: uuid.UUID | None = None,
) -> AccountInfo:
    """A new account without a password: give it one with :func:`issue_one_time_password` or
    :func:`send_setup_link`. Staff need a ``sign_in_name`` (409 ``sign_in_name_taken``), operators
    an ``email`` (409 ``email_taken``); a staff e-mail is unconfirmed until the person opens a link
    sent to it."""
    name = normalise_identifier(sign_in_name) if sign_in_name is not None else None
    if realm == "staff" and (name is None or not SIGN_IN_NAME.fullmatch(name)):
        raise _invalid(
            "sign_in_name",
            "sign_in_name_invalid",
            "Use 3 to 64 small letters, digits, dots and dashes, starting and ending with a "
            "letter or digit.",
        )
    address = normalise_identifier(email) if email else None
    if realm == "operator" and address is None:
        raise _invalid("email", "missing", "An operator account needs an e-mail address.")
    account = Account(
        id=account_id or new_id(),
        realm=realm,
        sign_in_name=name if realm == "staff" else None,
        email=address,
        display_name=unicodedata.normalize("NFC", display_name).strip()[:200],
        status="active",
    )
    try:
        with auth_session() as session:
            session.add(account)
            session.flush()
            record_event(session, account, "auth.account.created", actor)
            return _info(session, account)
    except IntegrityError as exc:
        raise _taken(exc) from None


def _taken(exc: IntegrityError) -> Exception:
    constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if constraint == "accounts_sign_in_name_key":
        return Conflict(
            "This sign-in name is already used. Choose another one.", code="sign_in_name_taken"
        )
    if constraint in ("accounts_operator_email_key", "accounts_staff_email_key"):
        return Conflict("This e-mail address is already used.", code="email_taken")
    return exc


@contextmanager
def new_account(
    *,
    realm: Realm,
    display_name: str,
    actor: Actor,
    sign_in_name: str | None = None,
    email: str | None = None,
) -> Iterator[AccountInfo]:
    """:func:`create_account`, taken back when the body raises (the membership was refused)."""
    created = create_account(
        realm=realm, display_name=display_name, actor=actor, sign_in_name=sign_in_name, email=email
    )
    try:
        yield created
    except BaseException:
        delete_account(created.id, actor=actor)
        raise


# --- passwords and links by someone else ----------------------------------------------------------


def _locked(session: Session, account_id: uuid.UUID) -> Account:
    account = repo.lock_account(session, account_id)
    if account is None:
        raise NotFound("This account does not exist.", code="account_not_found")
    return account


def end_open_sessions(
    session: Session, account_id: uuid.UUID, reason: str, *, keep: uuid.UUID | None = None
) -> int:
    """End the open sessions (but ``keep``), also for the access tokens already given
    (``ended_sessions.py``). The one way to end sessions. Returns how many."""
    ended = repo.end_sessions(session, account_id, reason, keep=keep)
    # An operator's open break-glass sessions go with their own (a new password, switched off).
    ended += repo.end_support_sessions(session, account_id, reason)
    ended_sessions.mark(ended)
    return len(ended)


def cut_off(
    session: Session, account_id: uuid.UUID, reason: str, *, keep: uuid.UUID | None = None
) -> int:
    """End the open sessions (but ``keep``), half-finished sign-ins and unused links, after
    something changed that they relied on. Links that confirm an address too: whoever asked for one
    may be who is being shut out, and a confirmed address gets new passwords (FR-ACC-025). Returns
    the number of sessions ended."""
    ended = end_open_sessions(session, account_id, reason, keep=keep)
    repo.void_tickets(session, account_id)
    repo.void_links(session, account_id, "setup", "reset", "verify_email")
    return ended


def issue_one_time_password(account_id: uuid.UUID, *, actor: Actor) -> OneTimePassword:
    """A new one-time password for a staff account: shown once, valid 7 days, changed at the next
    sign-in. Ends every session and unused link; an authenticator stays (the person still needs
    it). Event ``auth.password.one_time_issued``.

    The account is handed over, so its e-mail address counts as unconfirmed until the person
    confirms it themselves (FR-ACC-026): whoever used the account before may have confirmed a
    mailbox of their own, and could have a new password sent there later, also after the person
    joined another school."""
    password = two_step.new_one_time_password()
    stored = hash_password(two_step.clean(password))
    until = repo.now() + dt.timedelta(days=auth_config().one_time_password.valid_days)
    with auth_session() as session:
        account = _locked(session, account_id)
        if account.sign_in_name is None:
            raise Conflict("This account is set up with a link.", code="not_available")
        if account.status != "active":
            raise Conflict("This account is switched off.", code="account_disabled")
        ended = cut_off(session, account.id, "password_reset")
        repo.set_credential(session, account.id, stored, one_time_until=until)
        notify_old_address(session, account)
        account.email_confirmed_at = None
        record_event(
            session, account, "auth.password.one_time_issued", actor, {"sessions_ended": ended}
        )
        return OneTimePassword(account.sign_in_name, password, until)


def reset_password_by_admin(account_id: uuid.UUID, *, actor: Actor) -> OneTimePassword:
    """The admin's reset (ADR-0080 decision 8); see the module docstring for the caller's checks."""
    return issue_one_time_password(account_id, actor=actor)


_LINK_EVENTS: Final[Mapping[LinkPurpose, str]] = {
    "setup": "auth.password.setup_link_sent",
    "reset": "auth.password.reset_requested",
    "verify_email": "auth.email.confirmation_sent",
}


def link_lifetime(purpose: LinkPurpose) -> dt.timedelta:
    numbers = auth_config().links
    if purpose == "setup":
        return dt.timedelta(hours=numbers.setup_hours)
    if purpose == "reset":
        return dt.timedelta(minutes=numbers.reset_minutes)
    return dt.timedelta(hours=numbers.verify_email_hours)


def add_link(
    session: Session,
    account: Account,
    purpose: LinkPurpose,
    actor: Actor,
    *,
    email: str | None,
    send: bool,
) -> Link:
    link = repo.add_link(
        session, account.id, purpose, email=email, lifetime=link_lifetime(purpose), send=send
    )
    record_event(session, account, _LINK_EVENTS[purpose], actor, {"emailed": send})
    return link


def send_setup_link(
    account_id: uuid.UUID, *, actor: Actor, purpose: Literal["setup", "reset"] = "setup"
) -> dt.datetime:
    """E-mail a set-up link (72 hours) or an admin's reset link to the account's address, confirmed
    or not: opening it proves the address. 409 ``email_disabled`` / ``email_missing``. Returns when
    the link ends. The password and sessions stay as they are until it is used."""
    if not get_settings().email_enabled:
        raise Conflict("E-mail is not switched on.", code="email_disabled")
    with auth_session() as session:
        account = _locked(session, account_id)
        if account.status != "active":
            raise Conflict("This account is switched off.", code="account_disabled")
        if account.email is None:
            raise Conflict("Add an e-mail address first.", code="email_missing")
        return add_link(session, account, purpose, actor, email=account.email, send=True).expires_at


def make_setup_link(account_id: uuid.UUID, *, actor: Actor) -> tuple[str, dt.datetime]:
    """A set-up link to hand over in person (the first operator, from the admin shell): the URL and
    when it ends. It proves no e-mail address."""
    with auth_session() as session:
        account = _locked(session, account_id)
        link = add_link(session, account, "setup", actor, email=None, send=False)
        return link_url(link), link.expires_at


def notify_old_address(session: Session, account: Account) -> None:
    """Tell a confirmed address that the account stops using it (before it is replaced or no longer
    confirmed): the one who reads it hears of a change they did not make (ADR-0030 D7.9)."""
    if account.email is not None and account.email_confirmed_at is not None:
        send = get_settings().email_enabled
        repo.add_link(
            session,
            account.id,
            "email_changed",
            email=account.email,
            lifetime=link_lifetime("email_changed"),
            send=send,
        )


def purpose_of(link: Link) -> LinkPurpose:
    return next(p for p in LINK_PURPOSES if p == link.purpose)


def link_url(link: Link) -> str:
    """The page that redeems a link. The token is in the fragment: no server log ever has it."""
    token = make_token("link", link.id, link.salt)
    return f"{get_settings().app_origin}{SET_PASSWORD_PATH}#token={token}"


# --- two-step, status, sessions -------------------------------------------------------------------


def reset_two_step(account_id: uuid.UUID, *, actor: Actor) -> bool:
    """Remove a lost authenticator and the recovery codes (the person sets up a new one at the next
    sign-in when their role needs it). Ends every session. ``False``: there was none. Event
    ``auth.two_step.reset``."""
    with auth_session() as session:
        account = _locked(session, account_id)
        had = repo.remove_authenticators(session, account.id, "active", "pending") > 0
        repo.replace_recovery_codes(session, account.id, [], "00000000")
        ended = cut_off(session, account.id, "two_step_reset")
        record_event(
            session, account, "auth.two_step.reset", actor, {"was_on": had, "sessions_ended": ended}
        )
        return had


reset_mfa_by_admin = reset_two_step


def set_enabled(account_id: uuid.UUID, enabled: bool, *, actor: Actor) -> None:
    """Switch an account off (no sign-in anywhere; sessions, links and half-finished sign-ins end)
    or on again. A suspension in one school does not need this: that is the membership's status."""
    status = "active" if enabled else "disabled"
    with auth_session() as session:
        account = _locked(session, account_id)
        if account.status == status:
            return
        account.status = status
        account.updated_at = repo.now()
        ended = 0 if enabled else cut_off(session, account.id, "account_disabled")
        record_event(
            session,
            account,
            "auth.account.enabled" if enabled else "auth.account.disabled",
            actor,
            {} if enabled else {"sessions_ended": ended},
        )


def disable_account(account_id: uuid.UUID, *, actor: Actor) -> None:
    set_enabled(account_id, False, actor=actor)


def enable_account(account_id: uuid.UUID, *, actor: Actor) -> None:
    set_enabled(account_id, True, actor=actor)


def end_sessions(account_id: uuid.UUID, *, actor: Actor, keep: uuid.UUID | None = None) -> int:
    """Sign the person out everywhere from the next request on. Event ``auth.sessions.ended``."""
    with auth_session() as session:
        account = _locked(session, account_id)
        ended = end_open_sessions(session, account.id, "signed_out_everywhere", keep=keep)
        repo.void_tickets(session, account.id)
        repo.void_links(session, account.id, "verify_email")  # as in cut_off
        record_event(session, account, "auth.sessions.ended", actor, {"sessions_ended": ended})
        return ended


def set_profile(
    account_id: uuid.UUID,
    *,
    display_name: str | None = None,
    email: str | None = None,
    change_email: bool = False,
) -> None:
    """Keep the account's name and address like the person's profile. A changed address is
    unconfirmed again: it signs nobody in and gets no reset link until the person confirms it."""
    with auth_session() as session:
        account = repo.lock_account(session, account_id)
        if account is None:
            return
        if display_name is not None:
            account.display_name = unicodedata.normalize("NFC", display_name).strip()[:200]
        address = normalise_identifier(email) if email else None
        if change_email and (account.email or "").lower() != (address or ""):
            notify_old_address(session, account)
            account.email = address
            account.email_confirmed_at = None
            repo.void_links(session, account.id, "setup", "reset", "verify_email")
        account.updated_at = repo.now()


def delete_account(account_id: uuid.UUID, *, actor: Actor) -> bool:
    """Delete an account with its password, authenticator, codes, sessions and links (offboarding,
    or an account nobody came to use). ``auth.events`` keeps the id only. Idempotent."""
    with auth_session() as session:
        account = repo.lock_account(session, account_id)
        if account is None:
            return False
        end_open_sessions(session, account.id, "account_deleted")
        record_event(session, account, "auth.account.deleted", actor)
        session.delete(account)
        session.flush()
        return True


__all__ = [
    "SYSTEM",
    "AccountInfo",
    "Actor",
    "OneTimePassword",
    "account_by_sign_in_name",
    "account_for_subject",
    "check_ready_for_another_school",
    "create_account",
    "delete_account",
    "disable_account",
    "enable_account",
    "end_sessions",
    "get_account",
    "handed_over_since",
    "identifier_partition",
    "issue_one_time_password",
    "make_setup_link",
    "new_account",
    "normalise_identifier",
    "reset_mfa_by_admin",
    "reset_password_by_admin",
    "reset_two_step",
    "school_suffix",
    "send_setup_link",
    "set_profile",
    "sign_in_lock_partitions",
    "sign_in_names",
    "suggest_sign_in_name",
]
