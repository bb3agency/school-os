"""Password hashing (ADR-0080 decision 4; FR-ACC-003; SEC-056).

``Argon2id(base64(HMAC-SHA-256(pepper, NFC(password))))``, stored as a PHC string together with the
id of the ``SOS_AUTH_SECRET`` entry that made the pepper. Numbers: ``auth.yaml`` ``hashing``.

- **One check per attempt, whoever it is.** :func:`check_password` runs exactly one Argon2
  computation, also when there is no such account, no password or a retired pepper (against a
  fixed hash made with the current numbers), so the answer's time says nothing.
- **Bounded.** Each computation holds 19 MiB and a CPU for tens of milliseconds. At most
  ``at_once`` run in a process and ``waiting`` more queue for ``wait_s``; beyond that the caller
  gets 503 ``busy`` before anything was looked at.
- A row made with other numbers or an older pepper is reported as ``stale``: the caller, who just
  saw the right password, stores a new hash.

No password is logged, returned or put in an exception message.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import threading
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from typing import Final

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from app.core.errors import ServiceUnavailable
from app.core.logging import get_logger
from app.identity.auth_config import auth_config
from app.identity.auth_keys import key_ring

log = get_logger(__name__)

SALT_BYTES: Final = 16
HASH_BYTES: Final = 32


@dataclass(frozen=True, slots=True, repr=False)
class StoredPassword:
    phc: str
    key_id: str


@dataclass(frozen=True, slots=True)
class PasswordCheck:
    ok: bool
    stale: bool = False
    """Right password, old numbers or pepper: hash it again."""


class HashGate:
    """At most ``at_once`` computations, ``waiting`` in the queue; otherwise 503 ``busy``."""

    def __init__(self, *, at_once: int, waiting: int, wait_s: float) -> None:
        self._slots = threading.BoundedSemaphore(at_once)
        self._places = threading.BoundedSemaphore(at_once + waiting)
        self._wait_s = wait_s

    @contextmanager
    def slot(self) -> Iterator[None]:
        if not self._places.acquire(blocking=False):
            raise _busy()
        try:
            if not self._slots.acquire(timeout=self._wait_s):
                raise _busy()
            try:
                yield
            finally:
                self._slots.release()
        finally:
            self._places.release()


def _busy() -> ServiceUnavailable:
    log.warning("security.auth.busy", outcome="refused")
    return ServiceUnavailable(
        "Many people are signing in. Try again in a few seconds.", code="busy"
    )


@lru_cache(maxsize=1)
def gate() -> HashGate:
    numbers = auth_config().hashing
    return HashGate(at_once=numbers.at_once, waiting=numbers.waiting, wait_s=numbers.wait_s)


def _peppered(password: str, pepper: bytes) -> bytes:
    text = unicodedata.normalize("NFC", password).encode("utf-8", "surrogatepass")
    return base64.b64encode(hmac.new(pepper, text, hashlib.sha256).digest())


def _prefix() -> str:
    n = auth_config().hashing
    return f"$argon2id$v=19$m={n.memory_kib},t={n.passes},p={n.lanes}$"


def _compute(material: bytes) -> str:
    n = auth_config().hashing
    return Argon2id(
        salt=os.urandom(SALT_BYTES),
        length=HASH_BYTES,
        iterations=n.passes,
        lanes=n.lanes,
        memory_cost=n.memory_kib,
    ).derive_phc_encoded(material)


def _verify(material: bytes, phc: str) -> bool:
    """One Argon2 computation (tests count the calls of this function)."""
    try:
        Argon2id.verify_phc_encoded(material, phc)
    except (InvalidKey, ValueError):
        return False
    return True


@lru_cache(maxsize=2)
def _nobody(prefix: str) -> str:
    """The hash checked when there is nothing to check (made once with the current numbers)."""
    del prefix  # part of the cache key only
    return _compute(base64.b64encode(os.urandom(32)))


def hash_password(password: str) -> StoredPassword:
    ring = key_ring()
    material = _peppered(password, ring.current("password-pepper"))
    with gate().slot():
        return StoredPassword(_compute(material), ring.current_id)


def check_password(password: str, stored: StoredPassword | None) -> PasswordCheck:
    """Whether ``password`` is the stored one; ``None`` (no such account) costs the same."""
    ring = key_ring()
    pepper = ring.by_id(stored.key_id, "password-pepper") if stored is not None else None
    if stored is not None and pepper is None:
        log.error("identity.password.key_retired", action=stored.key_id)
    known = stored is not None and pepper is not None
    phc = stored.phc if stored is not None and known else _nobody(_prefix())
    material = _peppered(password, pepper or ring.current("password-pepper"))
    with gate().slot():
        ok = _verify(material, phc)
    if not ok or stored is None or not known:
        return PasswordCheck(ok=False)
    stale = stored.key_id != ring.current_id or not stored.phc.startswith(_prefix())
    return PasswordCheck(ok=True, stale=stale)


__all__ = [
    "HashGate",
    "PasswordCheck",
    "StoredPassword",
    "check_password",
    "gate",
    "hash_password",
]
