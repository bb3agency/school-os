"""Authenticator app codes, recovery codes and one-time passwords (ADR-0080 decisions 5, 7).

TOTP (RFC 6238, SHA-1, 6 digits, 30 seconds: what every authenticator app reads from a QR code),
one step of drift either way, and a code is spent once: :func:`spend_code` accepts only steps
after ``last_step`` (the caller stores the returned step under the account's lock). Pure module:
no database, nothing logged.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from typing import Final
from urllib.parse import quote, urlencode

from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP

from app.core import qr
from app.identity.auth_config import auth_config
from app.identity.auth_keys import key_ring

STEP_S: Final = 30
DIGITS: Final = 6
DRIFT_STEPS: Final = 1
SECRET_BYTES: Final = 20
ISSUER: Final = "SchoolOS"
# No 0, 1, i, l, o: read from paper and typed by hand.
ALPHABET: Final = "23456789abcdefghjkmnpqrstuvwxyz"
_CODE: Final = re.compile(r"[0-9]{6}")
_SEPARATORS: Final = re.compile(r"[\s\-]+")


def new_secret() -> bytes:
    return secrets.token_bytes(SECRET_BYTES)


def _totp(secret: bytes) -> TOTP:
    return TOTP(secret, DIGITS, SHA1(), STEP_S, enforce_key_length=True)  # noqa: S303


def code_at(secret: bytes, moment: float) -> str:
    """The code an authenticator app shows at ``moment`` (unix seconds)."""
    return _totp(secret).generate(int(moment)).decode("ascii")


def spend_code(secret: bytes, code: str, last_step: int, *, now: float | None = None) -> int | None:
    """The time step of a right, unspent code; ``None`` otherwise. Always compares every step."""
    current = int(now if now is not None else time.time()) // STEP_S
    given = code.encode("ascii", "replace")
    found: int | None = None
    for step in range(current - DRIFT_STEPS, current + DRIFT_STEPS + 1):
        expected = _totp(secret).generate(step * STEP_S)
        if hmac.compare_digest(expected, given) and step > last_step:
            found = step
    return found


def is_app_code(code: str) -> bool:
    """Six digits (an authenticator code); anything else can only be a recovery code."""
    return _CODE.fullmatch(code) is not None


def clean(code: str) -> str:
    """As typed from paper or an app: spaces and dashes do not count, nor does upper case."""
    return _SEPARATORS.sub("", code).lower()


def provisioning(secret: bytes, label: str) -> tuple[str, str, str]:
    """``(secret to type, otpauth URI, QR as inline SVG)`` for the set-up screen."""
    text = base64.b32encode(secret).decode("ascii").rstrip("=")
    query = urlencode(
        {"secret": text, "issuer": ISSUER, "algorithm": "SHA1", "digits": DIGITS, "period": STEP_S}
    )
    uri = f"otpauth://totp/{ISSUER}:{quote(label, safe='')}?{query}"
    return text, uri, qr.svg(uri, label="QR code to add SchoolOS to your authenticator app")


def _random(characters: int) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(characters))


def _grouped(value: str, size: int) -> str:
    return "-".join(value[i : i + size] for i in range(0, len(value), size))


def new_recovery_codes() -> list[str]:
    numbers = auth_config().two_step
    return [
        _grouped(_random(numbers.recovery_code_characters), 5)
        for _ in range(numbers.recovery_codes)
    ]


def recovery_digest(code: str, key: bytes) -> bytes:
    return hmac.new(key, clean(code).encode("utf-8", "surrogatepass"), hashlib.sha256).digest()


def new_recovery_digests(codes: list[str]) -> tuple[list[bytes], str]:
    ring = key_ring()
    return [recovery_digest(c, ring.current("recovery-code")) for c in codes], ring.current_id


def recovery_digests_of(code: str) -> list[tuple[str, bytes]]:
    """``(key id, digest)`` of a typed recovery code under every ring entry."""
    ring = key_ring()
    return [
        (kid, recovery_digest(code, key))
        for kid, key in zip(ring.ids, ring.all("recovery-code"), strict=True)
    ]


def new_one_time_password() -> str:
    """Shown once to the admin, printed on a slip: groups of 4, hashed and compared without the
    dashes (:func:`clean`)."""
    numbers = auth_config().one_time_password
    return _grouped(_random(numbers.characters), numbers.group)


__all__ = [
    "clean",
    "code_at",
    "is_app_code",
    "new_one_time_password",
    "new_recovery_codes",
    "new_recovery_digests",
    "new_secret",
    "provisioning",
    "recovery_digests_of",
    "spend_code",
]
