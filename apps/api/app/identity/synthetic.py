"""Accounts of the made-up people of ``make seed-synthetic`` and ``make seed-demo`` (ADR-0080;
FR-DEMO-046..048). Local and CI only. NEVER real people.

They are ordinary accounts, made through :mod:`app.identity.accounts` and checked by the same
sign-in as everyone's, so a demo shows the product as it is. What is different, and why it lives
here and not in the seeders: everybody has the same documented password (``SOS_DEMO_PASSWORD``,
default :data:`DEFAULT_PASSWORD`) and an e-mail address that counts as confirmed, so "forgot
password" can be shown.

- **Refused** (``Forbidden``) unless ``SOS_ENV`` is ``local`` or ``ci``, and for any address
  outside ``example.invalid`` (RFC 2606: nobody's): a real person's account is never touched.
- **Hashing** is the real one, one salt and one Argon2 computation per person, a few at a time
  (``hashing.at_once``; Argon2 frees the interpreter lock): 200 people take about two seconds on a
  laptop instead of seven.
- **Idempotent.** Each run leaves the documented password working again, whatever was tried with
  the account (another password, a one-time password, a phone for two-step sign-in, a pause after
  wrong passwords); an account that is right already is not written.
- **People seeded before ADR-0080** have an identity of the old sign-in stub. No application role
  may change ``core.users.idp_subject``, so :func:`relink_staff` does it as the migrator, the way
  migration 0027 did.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy import create_engine, or_, select, text, update
from sqlalchemy.orm import Session

from app.core import ratelimit
from app.core.config import Environment, Settings, get_settings
from app.core.db import auth_session
from app.core.errors import Forbidden
from app.identity import accounts
from app.identity import auth_repository as repo
from app.identity.auth_config import auth_config
from app.identity.auth_models import Account, Authenticator, Credential, Realm
from app.identity.hashing import StoredPassword, check_password, hash_password
from app.identity.password_screen import screen_password

ALLOWED_ENVS: Final = frozenset({Environment.LOCAL, Environment.CI})
DEFAULT_PASSWORD: Final = "green-mango-tree"  # noqa: S105 - documented, made-up people only
MADE_UP_DOMAIN: Final = "example.invalid"


class SyntheticAccountError(RuntimeError):
    """The accounts cannot be made (message without personal data)."""


@dataclass(frozen=True, slots=True)
class MadeUpPerson:
    """Who should be able to sign in. ``subject``: the identity this person has today, if any."""

    realm: Realm
    email: str = field(repr=False)
    display_name: str = field(repr=False)
    sign_in_name: str | None = None
    """Staff only: operators sign in with their e-mail."""
    subject: str | None = None


def _require_local() -> Settings:
    settings = get_settings()
    if settings.env not in ALLOWED_ENVS:
        raise Forbidden("Made-up people exist only in local and CI.", code="not_local")
    return settings


def demo_password() -> str:
    """The password of every made-up person. A value the sign-in screens would refuse is refused
    here too, so a demo never shows a password the product does not accept."""
    given = _require_local().demo_password
    password = (given.get_secret_value() if given is not None else "") or DEFAULT_PASSWORD
    if not screen_password(password).accepted:
        raise SyntheticAccountError(
            "SOS_DEMO_PASSWORD is too easy to guess for SchoolOS: use 12 characters or more, for "
            "example a few unrelated words"
        )
    return password


def is_made_up(address: str | None) -> bool:
    domain = (address or "").lower().rpartition("@")[2]
    return domain == MADE_UP_DOMAIN or domain.endswith(f".{MADE_UP_DOMAIN}")


def ensure_accounts(people: Sequence[MadeUpPerson]) -> dict[str, str]:
    """An account with the documented password for each person. Returns ``{e-mail: subject}``: the
    subject to store in ``core.users`` (:func:`relink_staff` for a person who has another one) or
    ``platform.operators``.

    A name or address held by a made-up account of somebody else is taken from it: the short names
    belong to the newest demo school (FR-DEMO-047). Held by anyone else: refused."""
    password = demo_password()
    if not all(is_made_up(p.email) for p in people):
        raise SyntheticAccountError("a made-up person needs an address under example.invalid")
    kept = _existing(people)
    _start_afresh(list(kept.values()))
    ids = {p.email: kept[p.email] if p.email in kept else _create(p) for p in people}
    _ensure_password(list(ids.values()), password)
    return {email: str(account_id) for email, account_id in ids.items()}


def _start_afresh(ids: Sequence[uuid.UUID]) -> None:
    """No phone that only one demonstration had, and no pause after wrong passwords."""
    with auth_session() as session:
        phones = session.scalars(
            select(Authenticator.account_id).where(
                Authenticator.account_id.in_(ids), Authenticator.status == "active"
            )
        ).all()
        paused = session.scalars(
            update(Account)
            .where(Account.id.in_(ids), Account.consecutive_failures > 0)
            .values(consecutive_failures=0)
            .returning(Account.id)
        ).all()
    for account_id in phones:
        accounts.reset_two_step(account_id, actor=accounts.SYSTEM)
    limiter = ratelimit.get_rate_limiter()
    for account_id in paused if limiter.enabled else ():
        for partition in accounts.sign_in_lock_partitions(str(account_id)):
            limiter.clear_failures("password", partition)
            for here in ("127.0.0.1", "::1"):
                address = limiter.ip_hash(here)
                limiter.clear_failures("password_address", f"{partition}:{address}")


def _create(person: MadeUpPerson) -> uuid.UUID:
    created = accounts.create_account(
        realm=person.realm,
        display_name=person.display_name,
        actor=accounts.SYSTEM,
        sign_in_name=person.sign_in_name,
        email=person.email,
    )
    with auth_session() as session:
        row = repo.lock_account(session, created.id)
        if row is not None:
            row.email_confirmed_at = repo.now()
    return created.id


def _existing(people: Sequence[MadeUpPerson]) -> dict[str, uuid.UUID]:
    """``{e-mail: account}`` of those who have one, with its name, address and status put right and
    nobody else holding them. One read for everybody; nothing is written when all is right."""
    own = {p.email: accounts.subject_id(p.subject) if p.subject else None for p in people}
    own_ids = [i for i in own.values() if i is not None]
    with auth_session() as session:
        rows = session.scalars(
            select(Account).where(
                or_(
                    Account.id.in_(own_ids),
                    Account.sign_in_name.in_([p.sign_in_name for p in people if p.sign_in_name]),
                    Account.email.in_([p.email for p in people]),
                )
            )
        ).all()
    others = [r for r in rows if r.id not in own_ids]
    if not all(is_made_up(r.email) for r in others):
        raise SyntheticAccountError(
            "a sign-in name of the made-up people is used by an account that the seeders did not "
            "make: give that account another name"
        )
    for other in others:
        accounts.delete_account(other.id, actor=accounts.SYSTEM)
    by_id = {r.id: r for r in rows if r.id in own_ids}
    kept = {email: i for email, i in own.items() if i is not None and i in by_id}
    wrong = [p for p in people if p.email in kept and not _is_right(by_id[kept[p.email]], p)]
    if wrong:
        _put_right([(kept[p.email], p) for p in wrong])
    return kept


def _put_right(changes: Sequence[tuple[uuid.UUID, MadeUpPerson]]) -> None:
    with auth_session() as session:
        found = [(repo.lock_account(session, account_id), p) for account_id, p in changes]
        for row, person in found:
            if row is None:
                raise SyntheticAccountError("a made-up account went away while it was prepared")
            row.sign_in_name, row.email, row.status = person.sign_in_name, person.email, "active"
            row.email_confirmed_at = row.email_confirmed_at or repo.now()


def _is_right(row: Account, person: MadeUpPerson) -> bool:
    return (
        row.sign_in_name == person.sign_in_name
        and row.email == person.email
        and row.email_confirmed_at is not None
        and row.status == "active"
    )


def _ensure_password(ids: Sequence[uuid.UUID], password: str) -> None:
    with auth_session() as session:
        rows = session.scalars(select(Credential).where(Credential.account_id.in_(ids))).all()
    had = {r.account_id for r in rows}
    stored = {
        r.account_id: StoredPassword(r.password_hash, r.key_id) for r in rows if not r.one_time
    }

    def new_hash(account_id: uuid.UUID) -> StoredPassword | None:
        """The hash to store, or ``None`` when the documented password works as it is."""
        known = stored.get(account_id)
        if known is not None:
            check = check_password(password, known)
            if check.ok and not check.stale:
                return None
        return hash_password(password)

    with ThreadPoolExecutor(max_workers=auth_config().hashing.at_once) as pool:
        hashes = dict(zip(ids, pool.map(new_hash, ids), strict=True))
    changed = {k: v for k, v in hashes.items() if v is not None}
    if not changed:
        return
    with auth_session() as session:
        for account_id, value in sorted(changed.items()):
            account = repo.lock_account(session, account_id)
            if account is None:
                raise SyntheticAccountError("a made-up account went away while it was prepared")
            if account_id in had:  # somebody changed the password: what it opened ends with it
                accounts.cut_off(session, account_id, "password_reset")
            repo.set_credential(session, account_id, value)


# --- identities in a school ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Member:
    user_id: uuid.UUID
    issuer: str | None
    subject: str = field(repr=False)
    email: str = field(repr=False)
    display_name: str = field(repr=False)


def members(session: Session) -> list[Member]:
    """The current school's people with an address and the identity they have today."""
    _require_local()
    rows = session.execute(
        text(
            "SELECT u.id, u.idp_issuer, u.idp_subject, u.email::text, u.display_name "
            "FROM core.users AS u "
            "JOIN core.memberships AS m ON m.user_id = u.id "
            "WHERE m.tenant_id = core.current_tenant() AND u.email IS NOT NULL"
        )
    )
    return [Member(r[0], r[1], str(r[2]), str(r[3]).lower(), str(r[4])) for r in rows]


def relink_staff(subjects: Iterable[tuple[uuid.UUID, str]]) -> int:
    """Point made-up people (``core.users.id``) at their accounts. Returns how many moved.

    As the migrator, through ``sos_definer`` and its policy, with a column grant that exists only
    inside this transaction (the same steps as migration 0027). Only rows with a made-up address."""
    settings = _require_local()
    pairs = [{"u": user_id, "s": subject} for user_id, subject in subjects]
    if not pairs:
        return 0
    engine = create_engine(settings.migrator_database_url.get_secret_value(), pool_size=1)
    moved = 0
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL ROLE sos_owner"))
            conn.execute(
                text(
                    "GRANT UPDATE (idp_issuer, idp_subject, updated_at) ON core.users "
                    "TO sos_definer"
                )
            )
            conn.execute(text("SET LOCAL ROLE sos_definer"))
            for pair in pairs:
                moved += conn.execute(
                    text(
                        "UPDATE core.users SET idp_issuer = :i, idp_subject = :s, "
                        "updated_at = now() WHERE id = :u AND email ILIKE :made_up"
                    ),
                    {**pair, "i": settings.staff_issuer, "made_up": f"%.{MADE_UP_DOMAIN}"},
                ).rowcount
            conn.execute(text("SET LOCAL ROLE sos_owner"))
            conn.execute(
                text(
                    "REVOKE UPDATE (idp_issuer, idp_subject, updated_at) ON core.users "
                    "FROM sos_definer"
                )
            )
    finally:
        engine.dispose()
    return moved


__all__ = [
    "DEFAULT_PASSWORD",
    "MADE_UP_DOMAIN",
    "MadeUpPerson",
    "Member",
    "SyntheticAccountError",
    "demo_password",
    "ensure_accounts",
    "is_made_up",
    "members",
    "relink_staff",
]
