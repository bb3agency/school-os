"""Envelope encryption primitives (docs/05 §9, 07 §8, FR-TEN-003, SEC-012).

- Each tenant has a random 256-bit data encryption key (DEK) and a separate 256-bit HMAC key for
  blind indexes. Both are stored only *wrapped* in ``core.tenant_keys``.
- Wrapping uses a :class:`KeyWrapper`: AWS KMS in every deployed environment
  (``EncryptionContext = {"tenant_id": ...}``), or a local-dev AES-256-GCM wrapper that refuses to
  run in staging/prod.
- Machine secrets that belong to one row (a Tally device secret, a dedicated host's heartbeat
  key) are wrapped with :func:`wrap_bound`: the context also names that row
  (``resource = "tally_device/<id>"`` or ``"deployment/<id>"``), so a wrapped secret copied to
  another row of the same school does not unwrap. Such values start with :data:`BOUND_PREFIX`;
  values without it were wrapped before (tenant id only) and still unwrap (data-protection audit
  2026-10-05 H-03). Removing the prefix does not help: the value then fails the tenant-only check.
- Field ciphertext format (fixed now, used from M1):
  ``version(1) | key_version(2, big-endian) | nonce(12) | ciphertext | tag(16)``.
  The GCM associated data is ``header || aad`` where ``aad = tenant_id|table|column|row_id``
  (:func:`field_aad`), so a ciphertext cannot be moved to another row, column or tenant, and its
  header cannot be edited.
- Key rotation (07 §8): a school gets a new key version; new writes use the newest unretired
  version and :func:`reencrypt` moves a value to it. Unwrapped keys are cached for at most
  :data:`KEY_CACHE_MAX_S`, so a process may keep writing under the previous version for that
  long after a rotation; retiring a version waits for that window (``tenancy.service``).

Never log keys, plaintext or ciphertext.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from typing import TYPE_CHECKING, Protocol, runtime_checkable

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import KeyWrapperKind, Settings
from app.core.logging import get_logger
from app.core.redaction import hex_as_letters

if TYPE_CHECKING:
    from mypy_boto3_kms import KMSClient

log = get_logger(__name__)

KEY_BYTES = 32
NONCE_BYTES = 12
TAG_BYTES = 16
CIPHERTEXT_VERSION = 1
MAX_KEY_VERSION = 0xFFFF
_HEADER_BYTES = 1 + 2
KEY_CACHE_MAX_S = 15 * 60
"""Upper bound for caching unwrapped keys in process memory (docs/05 §9: at most 15 minutes)."""
_LOCAL_WRAP_VERSION = 1
_MIN_MASTER_KEY_BYTES = 32


class CryptoError(Exception):
    """Decryption/unwrapping failed (wrong key, wrong context, tampering or bad format).

    The message never contains key material or plaintext.
    """


class KeyServiceUnavailable(Exception):
    """KMS gave no answer about the key: a time-out, throttling, a refusal of this process's role
    (NFR-PRD-001). The stored value may be perfectly good, so this is **not** a
    :class:`CryptoError`: code that treats an unreadable value as lost (a disconnected account,
    an empty note) must not do so because KMS was slow for a moment. The API answers 503 (try
    again), a task fails and is retried. Carries the AWS error code only."""


@runtime_checkable
class KeyWrapper(Protocol):
    """Wraps/unwraps per-tenant key material, bound to the tenant id."""

    @property
    def key_id(self) -> str:
        """Identifier of the wrapping key (stored in ``core.tenant_keys.kms_key_arn``)."""
        ...

    def wrap(self, dek: bytes, *, tenant_id: uuid.UUID, resource: str | None = None) -> bytes: ...

    def unwrap(
        self, wrapped: bytes, *, tenant_id: uuid.UUID, resource: str | None = None
    ) -> bytes: ...


def _tenant_context(tenant_id: uuid.UUID, resource: str | None = None) -> dict[str, str]:
    ctx = {"tenant_id": str(tenant_id)}
    if resource is not None:
        ctx["resource"] = resource
    return ctx


def _local_aad(tenant_id: uuid.UUID, resource: str | None) -> bytes:
    base = str(tenant_id)
    return (base if resource is None else f"{base}|{resource}").encode("ascii")


BOUND_PREFIX = b"SOSb1:"
"""Marks a value wrapped by :func:`wrap_bound` (a KMS blob or local wrap never starts so)."""


def wrap_bound(wrapper: KeyWrapper, secret: bytes, *, tenant_id: uuid.UUID, resource: str) -> bytes:
    """Wrap a secret bound to its tenant AND one row (H-03)."""
    return BOUND_PREFIX + wrapper.wrap(secret, tenant_id=tenant_id, resource=resource)


def unwrap_bound(
    wrapper: KeyWrapper, wrapped: bytes, *, tenant_id: uuid.UUID, resource: str
) -> bytes:
    """Unwrap a :func:`wrap_bound` value for ``resource``; a value without the marker was wrapped
    before rows were bound and is unwrapped with the tenant-only context."""
    if wrapped.startswith(BOUND_PREFIX):
        return wrapper.unwrap(wrapped[len(BOUND_PREFIX) :], tenant_id=tenant_id, resource=resource)
    return wrapper.unwrap(wrapped, tenant_id=tenant_id)


_KMS_ARN_RE = re.compile(r"arn:[a-z-]+:kms:([a-z0-9-]+):[0-9]{12}:((?:key|alias)/.+)")
_MULTI_REGION_KEY_RE = re.compile(r"key/mrk-([0-9a-f]{32})")


def key_reference(key_id: str) -> str:
    """How an audit summary names a wrapping key (``KeyWrapper.key_id``).

    The summary check refuses runs of 10+ digits. A KMS ARN always has one (the AWS account
    number) and the fingerprint of a local key has one now and then, so both are written without
    it: ``kms:ap-south-1:key/<key id>`` and ``local-dev:<letters>``. The exact value stays in
    ``core.tenant_keys.kms_key_arn``.
    """
    arn = _KMS_ARN_RE.fullmatch(key_id)
    if arn is not None:
        region, resource = arn.groups()
        multi = _MULTI_REGION_KEY_RE.fullmatch(resource)
        if multi is not None:
            resource = f"key/mrk-{uuid.UUID(multi[1])}"
        return f"kms:{region}:{resource}"
    provider, sep, fingerprint = key_id.partition(":")
    return f"{provider}{sep}{hex_as_letters(fingerprint)}"


# What KMS answers about the value itself: it was not wrapped by this key for this school.
_KMS_BAD_VALUE: frozenset[str] = frozenset({"InvalidCiphertextException", "IncorrectKeyException"})


def _kms_failure(operation: str, exc: ClientError | BotoCoreError) -> Exception:
    """The error of a failed KMS call: :class:`CryptoError` only when KMS refused the value."""
    if isinstance(exc, ClientError):
        code = str(exc.response.get("Error", {}).get("Code", "")) or "ClientError"
        if code in _KMS_BAD_VALUE:
            return CryptoError(f"KMS {operation} failed")
    else:
        code = type(exc).__name__
    log.error("crypto.kms_unavailable", action=f"kms.{operation}", error_code=code)
    return KeyServiceUnavailable(code)


class KmsKeyWrapper:
    """AWS KMS wrapper: ``Encrypt``/``Decrypt`` with ``EncryptionContext={"tenant_id": ...}``.

    The encryption context is logged by CloudTrail (tenant id only; never personal data) and must
    match on decrypt, binding every wrapped key to its tenant.
    """

    def __init__(self, client: KMSClient, key_arn: str) -> None:
        if not key_arn:
            raise ValueError("a KMS key ARN is required")
        self._client = client
        self._key_arn = key_arn

    @property
    def key_id(self) -> str:
        return self._key_arn

    def wrap(self, dek: bytes, *, tenant_id: uuid.UUID, resource: str | None = None) -> bytes:
        try:
            response = self._client.encrypt(
                KeyId=self._key_arn,
                Plaintext=dek,
                EncryptionContext=_tenant_context(tenant_id, resource),
            )
        except (ClientError, BotoCoreError) as exc:
            raise _kms_failure("encrypt", exc) from exc
        return response["CiphertextBlob"]

    def unwrap(self, wrapped: bytes, *, tenant_id: uuid.UUID, resource: str | None = None) -> bytes:
        try:
            response = self._client.decrypt(
                CiphertextBlob=wrapped,
                KeyId=self._key_arn,
                EncryptionContext=_tenant_context(tenant_id, resource),
            )
        except (ClientError, BotoCoreError) as exc:
            raise _kms_failure("decrypt", exc) from exc
        return response["Plaintext"]


class LocalDevKeyWrapper:
    """AES-256-GCM wrapper for local development and CI only.

    The key-encryption key is derived with HKDF-SHA256 from ``SOS_LOCAL_DEV_MASTER_KEY``; the
    tenant id is the associated data. Wrapped format: ``0x01 | nonce(12) | ciphertext | tag``.
    Construction fails in staging/prod even if settings validation was bypassed.
    """

    def __init__(self, settings: Settings) -> None:
        if settings.is_production_like:
            raise RuntimeError("the local-dev key wrapper is not allowed in staging/prod")
        if settings.local_dev_master_key is None:
            raise ValueError("SOS_LOCAL_DEV_MASTER_KEY is required for the local-dev key wrapper")
        master = settings.local_dev_master_key.get_secret_value().encode("utf-8")
        if len(master) < _MIN_MASTER_KEY_BYTES:
            raise ValueError(
                f"SOS_LOCAL_DEV_MASTER_KEY must be at least {_MIN_MASTER_KEY_BYTES} bytes"
            )
        self._aead = AESGCM(_hkdf(master, b"schoolos/local-dev/tenant-key-wrap/v1"))
        fingerprint = _hkdf(master, b"schoolos/local-dev/key-id/v1")[:8].hex()
        self._key_id = f"local-dev:{fingerprint}"

    @property
    def key_id(self) -> str:
        return self._key_id

    def wrap(self, dek: bytes, *, tenant_id: uuid.UUID, resource: str | None = None) -> bytes:
        nonce = secrets.token_bytes(NONCE_BYTES)
        sealed = self._aead.encrypt(nonce, dek, _local_aad(tenant_id, resource))
        return bytes([_LOCAL_WRAP_VERSION]) + nonce + sealed

    def unwrap(self, wrapped: bytes, *, tenant_id: uuid.UUID, resource: str | None = None) -> bytes:
        if len(wrapped) < 1 + NONCE_BYTES + TAG_BYTES or wrapped[0] != _LOCAL_WRAP_VERSION:
            raise CryptoError("wrapped key has an unknown format")
        nonce, sealed = wrapped[1 : 1 + NONCE_BYTES], wrapped[1 + NONCE_BYTES :]
        try:
            return self._aead.decrypt(nonce, sealed, _local_aad(tenant_id, resource))
        except InvalidTag as exc:
            raise CryptoError("wrapped key failed authentication") from exc


def _hkdf(master: bytes, info: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=KEY_BYTES,
        salt=hashlib.sha256(b"schoolos-local-dev-salt").digest(),
        info=info,
    ).derive(master)


def _kms_client(settings: Settings) -> KMSClient:
    """Keys are unwrapped inside requests and database transactions: a KMS call answers within
    seconds or fails (boto3's defaults are 60 s per attempt, five attempts)."""
    config = Config(
        retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=2, read_timeout=5
    )
    client: KMSClient = boto3.client("kms", region_name=settings.aws_region, config=config)
    return client


def get_key_wrapper(settings: Settings) -> KeyWrapper:
    """Return the configured wrapper (``SOS_KEY_WRAPPER``)."""
    if settings.key_wrapper is KeyWrapperKind.KMS:
        if not settings.kms_data_key_arn:
            raise ValueError("SOS_KMS_DATA_KEY_ARN is required when SOS_KEY_WRAPPER=kms")
        return KmsKeyWrapper(_kms_client(settings), settings.kms_data_key_arn)
    return LocalDevKeyWrapper(settings)


def generate_tenant_keys(tenant_id: uuid.UUID, wrapper: KeyWrapper) -> tuple[bytes, bytes]:
    """Generate a random DEK and HMAC key for ``tenant_id``; return them wrapped.

    The plaintext keys exist only in this function's frame.
    """
    dek = secrets.token_bytes(KEY_BYTES)
    hmac_key = secrets.token_bytes(KEY_BYTES)
    return wrapper.wrap(dek, tenant_id=tenant_id), wrapper.wrap(hmac_key, tenant_id=tenant_id)


# --- field ciphertext format (docs/05 §9) ---------------------------------------------------


def field_aad(tenant_id: uuid.UUID, table: str, column: str, row_id: uuid.UUID) -> bytes:
    """Associated data ``tenant_id|table|column|row_id`` binding a value to its cell."""
    for part in (table, column):
        if not part or "|" in part:
            raise ValueError("table and column must be non-empty and must not contain '|'")
    return f"{tenant_id}|{table}|{column}|{row_id}".encode()


def _header(key_version: int) -> bytes:
    if not 1 <= key_version <= MAX_KEY_VERSION:
        raise ValueError(f"key_version must be between 1 and {MAX_KEY_VERSION}")
    return bytes([CIPHERTEXT_VERSION]) + key_version.to_bytes(2, "big")


def aead_encrypt(dek: bytes, plaintext: bytes, aad: bytes, *, key_version: int = 1) -> bytes:
    """Encrypt with AES-256-GCM into the fixed ciphertext format."""
    if len(dek) != KEY_BYTES:
        raise ValueError("the data encryption key must be 32 bytes")
    header = _header(key_version)
    nonce = secrets.token_bytes(NONCE_BYTES)
    return header + nonce + AESGCM(dek).encrypt(nonce, plaintext, header + aad)


def ciphertext_key_version(blob: bytes) -> int:
    """Read the key version from a ciphertext header (to pick the DEK before decrypting)."""
    if len(blob) < _HEADER_BYTES + NONCE_BYTES + TAG_BYTES:
        raise CryptoError("ciphertext is too short")
    if blob[0] != CIPHERTEXT_VERSION:
        raise CryptoError("unknown ciphertext format version")
    return int.from_bytes(blob[1:_HEADER_BYTES], "big")


def aead_decrypt(dek: bytes, blob: bytes, aad: bytes) -> bytes:
    """Decrypt a value produced by :func:`aead_encrypt`; raise :class:`CryptoError` on failure."""
    ciphertext_key_version(blob)
    if len(dek) != KEY_BYTES:
        raise CryptoError("the data encryption key must be 32 bytes")
    header = blob[:_HEADER_BYTES]
    nonce = blob[_HEADER_BYTES : _HEADER_BYTES + NONCE_BYTES]
    sealed = blob[_HEADER_BYTES + NONCE_BYTES :]
    try:
        return AESGCM(dek).decrypt(nonce, sealed, header + aad)
    except InvalidTag as exc:
        raise CryptoError("ciphertext failed authentication") from exc


def reencrypt(
    old_dek: bytes, new_dek: bytes, blob: bytes, aad: bytes, *, key_version: int
) -> bytes:
    """Decrypt ``blob`` with ``old_dek`` and encrypt it again under ``new_dek`` as ``key_version``.

    The associated data stays the same (same tenant, table, column and row), so a value can only
    be re-encrypted in place. The plaintext exists only in this function's frame.
    """
    return aead_encrypt(new_dek, aead_decrypt(old_dek, blob, aad), aad, key_version=key_version)
