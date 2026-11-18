"""Sealed envelopes: encryption to a recipient's public key that the sender cannot undo
(ADR-0070 decision 3; FR-MSG-093; SEC-053).

The WhatsApp relay of the shared deployment seals each Meta delivery for one dedicated host to
that host's X25519 public key and keeps only the sealed bytes. The control plane never holds
the matching private key, so what it stores cannot be read by it, by an operator, or by anyone
who reads the platform database or its backups.

Format (version 1), all lengths fixed except the ciphertext::

    0x01 | ephemeral X25519 public key (32) | AES-GCM nonce (12) | ciphertext + tag (16)

The AES-256-GCM key is HKDF-SHA256 over the X25519 shared secret, with the ephemeral and the
recipient public keys as salt and ``INFO`` as info. A fresh ephemeral key per envelope means
one envelope's key reveals nothing about another. ``aad`` (associated data the caller chooses,
for the relay ``deployment id | envelope id``) binds an envelope to its place: moved to another
host or row, it no longer opens.

Pure module: no database, no settings, no logging of any key or plaintext.
"""

from __future__ import annotations

import base64
import hashlib
import os
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

VERSION: Final = b"\x01"
INFO: Final = b"sos-sealed-v1"
KEY_BYTES: Final = 32
NONCE_BYTES: Final = 12
TAG_BYTES: Final = 16
HEADER_BYTES: Final = 1 + KEY_BYTES + NONCE_BYTES


class SealedError(Exception):
    """An envelope that does not open (wrong key, wrong ``aad``, tampered or malformed) or a
    key that is not a 32-byte X25519 key. The message is a code, never content."""


def _raw_public(key: X25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _derive(shared: bytes, ephemeral: bytes, recipient: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=ephemeral + recipient, info=INFO).derive(
        shared
    )


def b64encode(raw: bytes) -> str:
    """URL-safe base64 without padding (keys in settings and on the wire)."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64decode(value: str) -> bytes:
    try:
        return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (ValueError, TypeError):
        raise SealedError("bad_base64") from None


def generate_private_key() -> bytes:
    """32 random bytes: an X25519 private key (the dedicated host's relay key)."""
    return X25519PrivateKey.generate().private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )


def _private(raw: bytes) -> X25519PrivateKey:
    if len(raw) != KEY_BYTES:
        raise SealedError("bad_private_key")
    return X25519PrivateKey.from_private_bytes(raw)


def _public(raw: bytes) -> X25519PublicKey:
    if len(raw) != KEY_BYTES:
        raise SealedError("bad_public_key")
    try:
        return X25519PublicKey.from_public_bytes(raw)
    except ValueError:
        raise SealedError("bad_public_key") from None


def public_key_of(private_raw: bytes) -> bytes:
    """The raw 32-byte public key of a raw private key."""
    return _raw_public(_private(private_raw).public_key())


def fingerprint(public_raw: bytes) -> str:
    """Short, stable name of a public key for audit lines and the operator screen."""
    digest = hashlib.sha256(b"sos-sealed-fp|" + public_raw).hexdigest()[:16]
    # Grouped by four. This hex form is what the database stores and compares (CHECK in
    # 0127_whatsapp_relay); people and audit lines see :func:`display_fingerprint`.
    return "-".join(digest[i : i + 4] for i in range(0, 16, 4))


# One lower-case consonant per hex nibble: no digits and no vowels.
_DISPLAY_TABLE = str.maketrans("0123456789abcdef", "bcdfghjkmnpqrstv")


def display_fingerprint(stored: str) -> str:
    """The stored hex fingerprint as shown in audit summaries, the operator screen and the
    host's answer: four groups of four letters (``"4f27-3263-5119-8613"`` is shown as
    ``"gvdk-fdjf-hccn-mjcf"``).

    Hex groups read as digit groups often enough (about 0.8% of keys) that ``core.redaction``
    took them for an Aadhaar or mobile number and the audit summary check refused the key
    registration with a 500 (NFR-SEC-013). Letters never match those patterns.
    """
    return stored.translate(_DISPLAY_TABLE)


def seal(public_raw: bytes, plaintext: bytes, aad: bytes) -> bytes:
    """Encrypt ``plaintext`` to the holder of the private key of ``public_raw``."""
    recipient = _public(public_raw)
    ephemeral = X25519PrivateKey.generate()
    ephemeral_raw = _raw_public(ephemeral.public_key())
    key = _derive(ephemeral.exchange(recipient), ephemeral_raw, _raw_public(recipient))
    nonce = os.urandom(NONCE_BYTES)
    return VERSION + ephemeral_raw + nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def open_sealed(private_raw: bytes, blob: bytes, aad: bytes) -> bytes:
    """Decrypt an envelope made by :func:`seal`; :class:`SealedError` when it does not open."""
    if len(blob) < HEADER_BYTES + TAG_BYTES or blob[:1] != VERSION:
        raise SealedError("malformed")
    private = _private(private_raw)
    ephemeral_raw = blob[1 : 1 + KEY_BYTES]
    nonce = blob[1 + KEY_BYTES : HEADER_BYTES]
    try:
        shared = private.exchange(_public(ephemeral_raw))
    except ValueError:  # an all-zero shared secret (low-order point)
        raise SealedError("malformed") from None
    key = _derive(shared, ephemeral_raw, _raw_public(private.public_key()))
    try:
        return AESGCM(key).decrypt(nonce, blob[HEADER_BYTES:], aad)
    except InvalidTag:
        raise SealedError("does_not_open") from None


__all__ = [
    "SealedError",
    "b64decode",
    "b64encode",
    "fingerprint",
    "generate_private_key",
    "open_sealed",
    "public_key_of",
    "seal",
]
