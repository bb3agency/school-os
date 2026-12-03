"""Waits after wrong passwords and codes (FR-ACC-009; ADR-0080 decision 10; ADR-0075 base).

Built on ``app.core.ratelimit`` (Valkey, atomic, per-process fallback while it is down: these
fail closed). Numbers: ``core/rate_limits.yaml`` ``auth_failures`` and policy ``sign_in_attempts``.

Passwords, counted per **typed name** (a keyed hash: the same for a name that does not exist, so a
wait says nothing), per name and address, per address, and overall (an alarm, never a wait):

- ``password_address``: this name from this address;
- ``password``: this name from any address. Not applied to an address the person signed in from
  before (30 days): otherwise an outsider could keep someone out of their own office;
- ``sign_in_address``: any names from this address. A whole school office is often one address, so
  somebody there could stop everybody by typing wrong names. A **known pair** (this name finished a
  sign-in from this address in the last 30 days) with no failure of its own in the last hour still
  passes, 5 times in 15 minutes (``sign_in_known_address``; FR-ACC-076). Everybody else waits;
- ``sign_in_attempts``: at most 10 checks a minute per name, taken before the check, so a burst of
  parallel guesses cannot pass while none has been counted yet.

Codes are counted per **account** (``code``): only someone who typed the right password gets there.

Every wait ends by itself (the rule of 100 failures in a row is no wait: ``sign_in._capped``). An
admin may end one person's waits, a few times a day. IDs, codes and hashes only in log lines.

**What the known pair tells.** From another address: nothing, no pair is known there. From the same
address, while it waits: a name that passes gets the usual answer (401) instead of 429, so whoever
types a name learns that this person signed in from this network before. Once per name and hour: the
wrong password they typed is a failure of the pair, and from then on it waits like any other. Every
name, known or not, costs the same reads (``tests/identity/test_auth_same_network.py`` counts them
and compares the answers).
"""

from __future__ import annotations

from typing import Final, Literal

from fastapi import Request

from app.authz.kv import KVUnavailable, kv_store
from app.core import ratelimit
from app.core.errors import RateLimited
from app.core.logging import get_logger
from app.core.ratelimit import Bucket, RateLimiter
from app.identity.auth_config import auth_config

log = get_logger(__name__)

ATTEMPTS: Final = "sign_in_attempts"
KNOWN_PASSES: Final = "sign_in_known_address"
UNLOCKS: Final = "sign_in_unlocks"
_OVERALL: Final = "all"
Scope = Literal["account", "account_address", "address", "until_reset"]


class TooManyAttempts(RateLimited):
    """429 ``too_many_attempts`` with how long to wait (the same for everyone)."""

    code, title = "too_many_attempts", "Too many attempts"

    def __init__(self, retry_after_s: int) -> None:
        seconds = max(1, retry_after_s)
        wait = f"{seconds} seconds" if seconds < 120 else f"{-(-seconds // 60)} minutes"
        super().__init__(f"Too many attempts. Wait {wait} and try again.", retry_after_s=seconds)
        self.extensions = {"retry_after_s": seconds}


class UnlockLimit(RateLimited):
    """429 ``sign_in_unlock_limit``: this person's wait was ended too often today (FR-ACC-077)."""

    code, title = "sign_in_unlock_limit", "Unlocked too often today"

    def __init__(self, times: int, retry_after_s: int) -> None:
        super().__init__(
            f"This person's wait was already ended {times} times in the last day. Let it end by "
            "itself: it takes at most 30 minutes. If they forgot their password, give them a new "
            "one-time password.",
            retry_after_s=retry_after_s,
        )


class Lockout:
    """The failure that started a wait (the first past the free ones)."""

    __slots__ = ("failures", "retry_after_s", "scope")

    def __init__(self, scope: Scope, failures: int, retry_after_s: int) -> None:
        self.scope = scope
        self.failures = failures
        self.retry_after_s = retry_after_s


def _refuse(request: Request, retry_after_s: int, reason: str, ip: str) -> TooManyAttempts:
    log.warning(
        "security.auth.refused",
        error_code=reason,
        route=f"{request.method.upper()} {_template(request)}",
        ip_hash=ip,
        retry_after_s=retry_after_s,
    )
    return TooManyAttempts(retry_after_s)


def _template(request: Request) -> str:
    path = getattr(request.scope.get("route"), "path", None)
    return path if isinstance(path, str) else "unmatched"


def _address(limiter: RateLimiter, request: Request) -> str:
    return limiter.ip_hash(ratelimit.client_ip_of(request))


def _known_key(partition: str, ip: str) -> str:
    return f"sos:auth:known:{partition}:{ip}"


def _is_known(partition: str, ip: str) -> bool:
    try:
        return kv_store().get(_known_key(partition, ip)) is not None
    except KVUnavailable:
        return False


def is_known_address(request: Request, partition: str) -> bool:
    """Whether the person signed in with this name from this address in the last 30 days."""
    return _is_known(partition, _address(ratelimit.get_rate_limiter(), request))


def before_password(request: Request, partition: str, *, address_wait_s: int = 0) -> None:
    """Before the password is checked: refuse while this name, this address or both wait.

    ``address_wait_s``: how long the web server itself still makes this address wait. It counts as
    the address's own wait, so one rule decides who passes (module docstring)."""
    limiter = ratelimit.get_rate_limiter()
    if not limiter.enabled:
        return
    ip = _address(limiter, request)
    pair = f"{partition}:{ip}"
    # The same reads for every name; nothing here is looked up in the database.
    known = _is_known(partition, ip)
    clean = limiter.failures("password_address", pair) == 0
    waits = max(address_wait_s, limiter.blocked_for("sign_in_address", ip))
    blocks = [limiter.block_key("password_address", pair)]
    if not known:
        blocks.append(limiter.block_key("password", partition))
    # A known address has its own budget too: what others spend on this name is not taken from it.
    buckets = [Bucket(limiter.config.policy(ATTEMPTS), pair if known else partition)]
    passes = known and clean
    if waits and passes:
        buckets.append(Bucket(limiter.config.policy(KNOWN_PASSES), pair))
    else:
        blocks.append(limiter.block_key("sign_in_address", ip))
    stays_out = waits > 0 and not passes
    decision = limiter.check([] if stays_out else buckets, blocks)
    if stays_out or not decision.allowed:
        raise _refuse(request, max(decision.retry_after_s, waits), "password_wait", ip)


def spend_unlock(person: str) -> None:
    """One more of the few times a day that admins may end this person's waits (FR-ACC-077).
    ``person``: a keyed hash of the identity, so two schools of one person share the number."""
    limiter = ratelimit.get_rate_limiter()
    policy = limiter.config.policy(UNLOCKS)
    decision = limiter.check([Bucket(policy, person)])
    if not decision.allowed:
        raise UnlockLimit(policy.quota, decision.retry_after_s)


def password_failed(request: Request, partition: str, *, reason: str) -> Lockout | None:
    """Count a wrong password (or an unknown name, counted alike)."""
    limiter = ratelimit.get_rate_limiter()
    ip = _address(limiter, request)
    if not limiter.enabled:
        return None
    n_here, d_here = limiter.count_failure("password_address", f"{partition}:{ip}")
    n_all, d_all = limiter.count_failure("password", partition)
    n_ip, d_ip = limiter.count_failure("sign_in_address", ip)
    total, _ = limiter.count_failure("sign_in_overall", _OVERALL)
    numbers = limiter.config.auth_failures
    lockout: Lockout | None = None
    if n_all == numbers.password.free_failures + 1:
        lockout = Lockout("account", n_all, d_all)
    elif n_here == numbers.password_address.free_failures + 1:
        lockout = Lockout("account_address", n_here, d_here)
    elif n_ip == numbers.sign_in_address.free_failures + 1:
        lockout = Lockout("address", n_ip, d_ip)
    _log_failure(request, reason, ip, max(d_here, d_all, d_ip), lockout)
    if total == numbers.sign_in_overall.free_failures + 1:
        log.error("security.auth.sign_in_failures_high", count=total)
    return lockout


def password_right(request: Request, partition: str) -> None:
    """The right password: this name's counts go, and this address is known for it."""
    limiter = ratelimit.get_rate_limiter()
    if not limiter.enabled:
        return
    ip = _address(limiter, request)
    limiter.clear_failures("password_address", f"{partition}:{ip}")
    limiter.clear_failures("password", partition)


def remember_address(request: Request, partition: str) -> None:
    """A finished sign-in from this address (password and, where needed, code)."""
    limiter = ratelimit.get_rate_limiter()
    days = auth_config().sign_in.known_address_days
    try:
        kv_store().set(
            _known_key(partition, _address(limiter, request)), b"1", ttl_s=days * 24 * 3600
        )
    except KVUnavailable:
        log.info("identity.sign_in.address_not_remembered")


def clear_password_waits(request: Request, partitions: list[str]) -> bool:
    """An admin's unlock (FR-IAM-017): the waits on this person's names from any address and from
    the admin's own address. Returns whether one was active."""
    limiter = ratelimit.get_rate_limiter()
    if not limiter.enabled:
        return False
    ip = _address(limiter, request)
    was = False
    for partition in partitions:
        was = limiter.blocked_for("password", partition) > 0 or was
        was = limiter.blocked_for("password_address", f"{partition}:{ip}") > 0 or was
        limiter.clear_failures("password", partition)
        limiter.clear_failures("password_address", f"{partition}:{ip}")
    return was


def may_email(partition: str) -> bool:
    """Room for one more reset e-mail for this typed name (known or not). Over the limit nothing is
    sent and the answer stays the same."""
    limiter = ratelimit.get_rate_limiter()
    if not limiter.enabled:
        return True
    policy = limiter.config.policy("account_emails")
    return limiter.check([Bucket(policy, partition)]).allowed


def before_code(request: Request, account: str) -> None:
    limiter = ratelimit.get_rate_limiter()
    if not limiter.enabled:
        return
    bucket = Bucket(limiter.config.policy(ATTEMPTS), f"code:{account}")
    decision = limiter.check([bucket], [limiter.block_key("code", account)])
    if not decision.allowed:
        raise _refuse(request, decision.retry_after_s, "code_wait", _address(limiter, request))


def code_failed(request: Request, account: str, *, reason: str = "invalid_code") -> Lockout | None:
    limiter = ratelimit.get_rate_limiter()
    if not limiter.enabled:
        return None
    count, delay = limiter.count_failure("code", account)
    lockout = (
        Lockout("account", count, delay)
        if count == limiter.config.auth_failures.code.free_failures + 1
        else None
    )
    _log_failure(request, reason, _address(limiter, request), delay, lockout)
    return lockout


def code_right(account: str) -> None:
    limiter = ratelimit.get_rate_limiter()
    if limiter.enabled:
        limiter.clear_failures("code", account)


def _log_failure(
    request: Request, reason: str, ip: str, delay_s: int, lockout: Lockout | None
) -> None:
    route = f"{request.method.upper()} {_template(request)}"
    log.warning(
        "security.auth.failed", error_code=reason, route=route, ip_hash=ip, retry_after_s=delay_s
    )
    if lockout is not None:
        log.warning(
            "security.auth.locked",
            outcome=lockout.scope,
            count=lockout.failures,
            route=route,
            ip_hash=ip,
            retry_after_s=lockout.retry_after_s,
        )


__all__ = [
    "Lockout",
    "TooManyAttempts",
    "UnlockLimit",
    "before_code",
    "before_password",
    "clear_password_waits",
    "code_failed",
    "code_right",
    "is_known_address",
    "may_email",
    "password_failed",
    "password_right",
    "remember_address",
    "spend_unlock",
]
