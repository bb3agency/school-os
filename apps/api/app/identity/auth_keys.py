"""Keys of accounts and sign-in (ADR-0080 decisions 1, 4; SEC-056).

**The secret ring.** ``SOS_AUTH_SECRET`` is a comma-separated ring: every entry verifies, the first
is used for new values. Each use has its own key, derived from an entry with HKDF-SHA256 and one
label (``sos-auth/<label>/v1``): the password pepper, the HMAC keys of tickets, links, refresh
tokens, recovery codes and throttle partitions, and the AES key of authenticator secrets. Stored
values name their entry by a short public id (:func:`key_id`), so a retired entry can be removed
once nothing names it.

**Opaque tokens.** A ticket, a link and a refresh token are not stored. Each is
``<kind prefix> base64url(row id | generation | HMAC-SHA256(key of the kind, id | generation |
salt))`` where the salt is random and lives in the row: whoever reads the database cannot make a
token without the secret, and the worker that sends an e-mail can make the link's token again from
its row, so no token ever travels through the queue.

**The signing keys.** ``SOS_AUTH_SIGNING_KEYS`` is a JWK Set of ES256 keys: the first signs access
tokens, every one verifies. Local and CI use a key derived from a fixed dev-only text.

Nothing here logs or raises with key material.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Final, Literal

import jwt
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from jwt.algorithms import ECAlgorithm
from jwt.exceptions import PyJWTError

from app.core.config import Settings, get_settings
from app.core.errors import Unauthenticated

Label = Literal[
    "password-pepper",
    "ticket",
    "link",
    "refresh",
    "support",
    "recovery-code",
    "totp-secret",
    "throttle",
]
# ``support``: the refresh token of a break-glass session (support_access.py).
TokenKind = Literal["ticket", "link", "refresh", "support"]
_PREFIX: Final[dict[TokenKind, str]] = {
    "ticket": "st_",
    "link": "sl_",
    "refresh": "sr_",
    "support": "ss_",
}
_KEY_BYTES: Final = 32
_NONCE_BYTES: Final = 12
_TOKEN_BYTES: Final = 16 + 4 + 32
SALT_BYTES: Final = 32
MAX_TOKEN_CHARS: Final = 100
ALGORITHM: Final = "ES256"


def key_id(entry: str) -> str:
    """Public name of a ring entry: 8 hex characters, stored with what the entry protects."""
    return hashlib.sha256(f"sos-auth-key-id:{entry}".encode()).hexdigest()[:8]


@dataclass(frozen=True, slots=True, repr=False)
class _Entry:
    id: str
    master: bytes

    def key(self, label: Label) -> bytes:
        return _derive(self.master, label)


@lru_cache(maxsize=64)
def _derive(master: bytes, label: Label) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=_KEY_BYTES,
        salt=None,
        info=f"sos-auth/{label}/v1".encode(),
    ).derive(master)


class KeyRing:
    """The entries of one ``SOS_AUTH_SECRET``, newest first."""

    def __init__(self, entries: tuple[str, ...]) -> None:
        self._entries = tuple(_Entry(key_id(e), e.encode()) for e in entries)
        self._by_id = {e.id: e for e in self._entries}

    def __repr__(self) -> str:
        return f"KeyRing({', '.join(e.id for e in self._entries)})"

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(e.id for e in self._entries)

    @property
    def current_id(self) -> str:
        return self._entries[0].id

    def current(self, label: Label) -> bytes:
        return self._entries[0].key(label)

    def by_id(self, kid: str, label: Label) -> bytes | None:
        """The key of the entry ``kid``; ``None`` when the entry left the ring."""
        entry = self._by_id.get(kid)
        return entry.key(label) if entry is not None else None

    def all(self, label: Label) -> tuple[bytes, ...]:
        return tuple(e.key(label) for e in self._entries)


@lru_cache(maxsize=8)
def _ring(entries: tuple[str, ...]) -> KeyRing:
    return KeyRing(entries)


def key_ring() -> KeyRing:
    """The ring of this process (``ValueError`` in staging/prod when the secret is not set)."""
    return _ring(get_settings().checked_auth_secret())


# --- opaque tokens ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, repr=False)
class ParsedToken:
    """A well-formed token of one kind. Nothing in it is trusted before :func:`token_matches`."""

    kind: TokenKind
    id: uuid.UUID
    generation: int
    mac: bytes


def _mac(key: bytes, kind: TokenKind, row: uuid.UUID, generation: int, salt: bytes) -> bytes:
    message = kind.encode() + b"|" + row.bytes + generation.to_bytes(4, "big") + salt
    return hmac.new(key, message, hashlib.sha256).digest()


def make_token(kind: TokenKind, row: uuid.UUID, salt: bytes, generation: int = 0) -> str:
    """The token of a row. The same row always gives the same token (see the module docstring)."""
    mac = _mac(key_ring().current(kind), kind, row, generation, salt)
    raw = row.bytes + generation.to_bytes(4, "big") + mac
    return _PREFIX[kind] + base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def parse_token(kind: TokenKind, token: str) -> ParsedToken | None:
    prefix = _PREFIX[kind]
    if len(token) > MAX_TOKEN_CHARS or not token.startswith(prefix) or not token.isascii():
        return None
    body = token[len(prefix) :]
    try:
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    except (binascii.Error, ValueError):
        return None
    if len(raw) != _TOKEN_BYTES:
        return None
    return ParsedToken(kind, uuid.UUID(bytes=raw[:16]), int.from_bytes(raw[16:20], "big"), raw[20:])


def token_matches(parsed: ParsedToken, salt: bytes) -> bool:
    """Whether SchoolOS made this token for the row with ``salt`` (constant time per ring entry)."""
    ok = False
    for key in key_ring().all(parsed.kind):
        expected = _mac(key, parsed.kind, parsed.id, parsed.generation, salt)
        ok |= hmac.compare_digest(expected, parsed.mac)
    return ok


def partition(kind: str, *parts: str) -> str:
    """Throttle partition of a name, an address or an account: keyed, so Valkey holds no name."""
    message = "|".join((kind, *parts)).encode("utf-8", "surrogatepass")
    return hmac.new(key_ring().current("throttle"), message, hashlib.sha256).hexdigest()[:32]


# --- authenticator secrets ---------------------------------------------------------------------


class SecretUnreadable(Exception):
    """A stored authenticator secret does not open (its ring entry is gone, or it was changed)."""


def _aad(account_id: uuid.UUID, authenticator_id: uuid.UUID) -> bytes:
    return b"auth.authenticators|" + account_id.bytes + authenticator_id.bytes


def seal_secret(
    secret: bytes, nonce: bytes, *, account_id: uuid.UUID, authenticator_id: uuid.UUID
) -> tuple[bytes, str]:
    """``(nonce | ciphertext, key id)``, bound to its account and row."""
    if len(nonce) != _NONCE_BYTES:
        raise ValueError("the nonce must be 12 bytes")
    ring = key_ring()
    sealed = AESGCM(ring.current("totp-secret")).encrypt(
        nonce, secret, _aad(account_id, authenticator_id)
    )
    return nonce + sealed, ring.current_id


def open_secret(
    blob: bytes, kid: str, *, account_id: uuid.UUID, authenticator_id: uuid.UUID
) -> bytes:
    key = key_ring().by_id(kid, "totp-secret")
    if key is None:
        raise SecretUnreadable("key_retired")
    try:
        return AESGCM(key).decrypt(
            blob[:_NONCE_BYTES], blob[_NONCE_BYTES:], _aad(account_id, authenticator_id)
        )
    except InvalidTag:
        raise SecretUnreadable("not_authentic") from None


# --- signing keys ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, repr=False)
class _SigningKey:
    kid: str
    private: ec.EllipticCurvePrivateKey
    public: jwt.PyJWK


def key_thumbprint(jwk: Mapping[str, Any]) -> str:
    """RFC 7638 thumbprint of an EC key."""
    members = {k: jwk[k] for k in ("crv", "kty", "x", "y")}
    canonical = json.dumps(members, separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(hashlib.sha256(canonical).digest()).rstrip(b"=").decode("ascii")


def _signing_key(private: ec.EllipticCurvePrivateKey, kid: str | None) -> _SigningKey:
    public: dict[str, Any] = ECAlgorithm.to_jwk(private.public_key(), as_dict=True)
    name = kid or key_thumbprint(public)
    public.update({"kid": name, "alg": ALGORITHM, "use": "sig"})
    return _SigningKey(name, private, jwt.PyJWK(public))


class SigningKeys:
    """Signs access tokens and is the key source of this process's own ``TokenVerifier``."""

    def __init__(self, keys: tuple[_SigningKey, ...]) -> None:
        if not keys:
            raise ValueError("at least one signing key is needed")
        self._signer = keys[0]
        self._public = {k.kid: k.public for k in keys}
        if len(self._public) != len(keys):
            raise ValueError("two signing keys have the same kid")

    def __repr__(self) -> str:
        return f"SigningKeys({', '.join(self._public)})"

    def sign(self, claims: Mapping[str, Any]) -> str:
        return jwt.encode(
            dict(claims),
            self._signer.private,
            algorithm=ALGORITHM,
            headers={"kid": self._signer.kid, "typ": "at+jwt"},
        )

    def get(self, kid: str) -> jwt.PyJWK:
        """The public key ``kid`` (``tokens.KeySource``); unknown: 401, never a lookup elsewhere."""
        key = self._public.get(kid)
        if key is None:
            raise Unauthenticated("The access token is not valid. Sign in again.")
        return key


def parse_signing_keys(raw: str) -> SigningKeys:
    """The keys of a JWK Set ``ValueError`` names the problem, never a key."""
    try:
        document = json.loads(raw)
        entries = document["keys"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("SOS_AUTH_SIGNING_KEYS must be a JWK Set") from None
    if not isinstance(entries, list) or not entries:
        raise ValueError("SOS_AUTH_SIGNING_KEYS lists no keys")
    keys: list[_SigningKey] = []
    for entry in entries:
        usable = (
            isinstance(entry, dict)
            and entry.get("kty") == "EC"
            and entry.get("crv") == "P-256"
            and entry.get("alg", ALGORITHM) == ALGORITHM
            and isinstance(entry.get("d"), str)
        )
        if not usable:
            raise ValueError("every SOS_AUTH_SIGNING_KEYS entry must be a private P-256 key")
        try:
            private = ECAlgorithm.from_jwk(entry)
        except (PyJWTError, ValueError, TypeError, KeyError):
            raise ValueError("a SOS_AUTH_SIGNING_KEYS entry is not a usable key") from None
        if not isinstance(private, ec.EllipticCurvePrivateKey):  # pragma: no cover - "d" is there
            raise ValueError("every SOS_AUTH_SIGNING_KEYS entry must be a private P-256 key")
        kid = entry.get("kid")
        keys.append(_signing_key(private, kid if isinstance(kid, str) and kid else None))
    return SigningKeys(tuple(keys))


# Order of P-256 (FIPS 186-5, D.1.2.3).
_P256_ORDER: Final = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def dev_private_key(text: bytes) -> tuple[str, ec.EllipticCurvePrivateKey]:
    """``(kid, key)``: the same on every laptop and in CI, made from a fixed dev-only text."""
    scalar = int.from_bytes(hashlib.sha512(text).digest(), "big") % (_P256_ORDER - 1) + 1
    private = ec.derive_private_key(scalar, ec.SECP256R1())
    return key_thumbprint(ECAlgorithm.to_jwk(private.public_key(), as_dict=True)), private


@lru_cache(maxsize=4)
def _signing_keys(raw: str | None) -> SigningKeys:
    if raw is not None:
        return parse_signing_keys(raw)
    kid, private = dev_private_key(b"dev-only signing key of a laptop or CI, refused elsewhere")
    return SigningKeys((_signing_key(private, kid),))


def signing_keys(settings: Settings | None = None) -> SigningKeys:
    """This process's keys (``ValueError`` in staging/prod when they are not set)."""
    return _signing_keys((settings or get_settings()).checked_auth_signing_keys())


__all__ = [
    "MAX_TOKEN_CHARS",
    "SALT_BYTES",
    "KeyRing",
    "ParsedToken",
    "SecretUnreadable",
    "SigningKeys",
    "dev_private_key",
    "key_id",
    "key_ring",
    "key_thumbprint",
    "make_token",
    "open_secret",
    "parse_signing_keys",
    "parse_token",
    "partition",
    "seal_secret",
    "signing_keys",
    "token_matches",
]
